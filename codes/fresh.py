#!/usr/bin/env python3
"""
The codes workflow's first check (.github/workflows/codes.yml). GitHub starts scheduled runs late or drops them, so
the workflow has a slot every 15 minutes, and this check ends a run within seconds when the task fetched or tried less
than 50 minutes ago. AccessTrade is then called at most about once an hour, however many slots GitHub runs. The check
keeps the newest of these times: the "updatedAt" of each codes file in v1/ (the time the app shows as "Cập nhật"), and
the time of the last commit when the task made it ("Codes <time>"; a run that publishes nothing commits
"Codes tried <time>"). It leaves out a time it cannot read and one more than 5 minutes ahead of the clock; with none
left, the run fetches. It uses no network, no key, and only the standard library. Run from the data repository's root:

    python3 codes/fresh.py [--dir v1] [--config codes/config.json] [--minutes 50]

It prints how long ago that was and, when GITHUB_OUTPUT is set, writes "fresh=true" or "fresh=false" to that file.
"""
import argparse
import datetime
import json
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
UTC = datetime.timezone.utc
AHEAD = datetime.timedelta(minutes=5)
TASK_COMMIT = re.compile(r"Codes (tried )?\d{4}-\d{2}-\d{2}T\d{2}:\d{2}Z")


def file_time(path):
    """The "updatedAt" of the codes file at [path]; None when the file, its JSON or its time cannot be read."""
    try:
        with open(path, encoding="utf-8") as f:
            value = json.load(f)["updatedAt"]
        return datetime.datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)
    except (OSError, ValueError, KeyError, TypeError):
        return None


def commit_time(folder, run=subprocess.run):
    """The time of the last commit of the repository holding [folder] when the task made it (a subject exactly as the
    workflow writes it, [TASK_COMMIT]); None for another commit, or when git cannot tell."""
    try:
        out = run(["git", "-C", folder, "log", "-1", "--format=%ct %s"], capture_output=True, text=True, timeout=10,
                  check=True).stdout
        seconds, subject = out.strip().split(" ", 1)
        return datetime.datetime.fromtimestamp(int(seconds), UTC) if TASK_COMMIT.fullmatch(subject) else None
    except (OSError, subprocess.SubprocessError, ValueError):
        return None


def age(times, now):
    """How long ago the newest of [times] was, leaving out None and a time more than [AHEAD] after [now]; None when
    no time is left."""
    usable = [t for t in times if t is not None and t <= now + AHEAD]
    return now - max(usable) if usable else None


def main(argv, now=None, run=subprocess.run):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--dir", default=os.path.join(HERE, "..", "v1"), help="the folder of the codes files")
    parser.add_argument("--config", default=os.path.join(HERE, "config.json"))
    parser.add_argument("--minutes", type=int, default=50, help="the run ends early when the task ran less ago")
    args = parser.parse_args(argv)
    now = now or datetime.datetime.now(UTC)
    with open(args.config, encoding="utf-8") as f:
        markets = json.load(f)["markets"]
    times = [file_time(os.path.join(args.dir, m["file"])) for m in markets] + [commit_time(args.dir, run)]
    since = age(times, now)
    fresh = since is not None and since < datetime.timedelta(minutes=args.minutes)
    if since is None:
        print("no time of the last fetch could be read: fetching")
    else:
        minutes = int(since.total_seconds() // 60)
        print(f"the task fetched or tried {minutes} minutes ago: " + ("ending early" if fresh else "fetching"))
    output = os.environ.get("GITHUB_OUTPUT")
    if output:
        with open(output, "a", encoding="utf-8") as f:
            f.write(f"fresh={'true' if fresh else 'false'}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
