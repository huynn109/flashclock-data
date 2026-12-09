"""Tests of the workflow's first check (codes/fresh.py): a run ends early only when the task fetched or tried less than
50 minutes ago, read from the codes files' own time and the task's last commit. Made-up files and a made-up git; no
network. Standard library only. Run from the data repository's root:

    python3 -m unittest discover -s codes -p "test_*.py"
"""
import contextlib
import datetime
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import fresh  # noqa: E402

NOW = datetime.datetime(2026, 12, 9, 21, 0, tzinfo=datetime.timezone.utc)


def ago(minutes):
    return NOW - datetime.timedelta(minutes=minutes)


def codes(minutes):
    """A codes file made [minutes] ago."""
    stamp = ago(minutes).strftime("%Y-%m-%dT%H:%M:%SZ")
    return json.dumps({"version": 1, "updatedAt": stamp, "place": "shopee", "codes": []})


def commit(minutes, subject="Codes tried 2026-12-09T20:00Z"):
    """What "git log -1 --format=%ct %s" says of a commit made [minutes] ago."""
    return f"{int(ago(minutes).timestamp())} {subject}"


class Git:
    """Answers "git log" with [line], or fails as git does outside a repository when [line] is None."""

    def __init__(self, line=None):
        self.line = line

    def __call__(self, args, **_):
        if self.line is None:
            raise subprocess.CalledProcessError(128, args)
        return subprocess.CompletedProcess(args, 0, stdout=self.line + "\n")


def check(files, line=None, output=True, more=()):
    """fresh.main at NOW, with the arguments [more], on a folder holding [files] (name: text) for the markets shopee
    and tiki, the last commit [line]: (its exit code, what it wrote to GITHUB_OUTPUT, what it printed)."""
    folder = tempfile.mkdtemp()
    try:
        for name, text in files.items():
            with open(os.path.join(folder, name), "w", encoding="utf-8") as f:
                f.write(text)
        config = os.path.join(folder, "config.json")
        with open(config, "w", encoding="utf-8") as f:
            json.dump({"markets": [{"file": "codes-shopee.json"}, {"file": "codes-tiki.json"}]}, f)
        target = os.path.join(folder, "output")
        printed = io.StringIO()
        env = {"GITHUB_OUTPUT": target} if output else {}
        with mock.patch.dict(os.environ, env, clear=False), contextlib.redirect_stdout(printed):
            if not output:
                os.environ.pop("GITHUB_OUTPUT", None)
            code = fresh.main(["--dir", folder, "--config", config, *more], now=NOW, run=Git(line))
        written = open(target, encoding="utf-8").read() if os.path.exists(target) else None
        return code, written, printed.getvalue()
    finally:
        shutil.rmtree(folder)


class FreshTest(unittest.TestCase):
    def test_codes_made_less_than_50_minutes_ago_end_the_run_and_older_ones_fetch(self):
        self.assertEqual(check({"codes-shopee.json": codes(49), "codes-tiki.json": codes(49)})[1], "fresh=true\n")
        code, written, printed = check({"codes-shopee.json": codes(50), "codes-tiki.json": codes(50)})
        self.assertEqual((code, written), (0, "fresh=false\n"))
        self.assertIn("50 minutes ago: fetching", printed)

    def test_minutes_sets_how_long_the_codes_count_as_fresh(self):
        self.assertEqual(check({"codes-tiki.json": codes(9)}, more=["--minutes", "10"])[1], "fresh=true\n")
        self.assertEqual(check({"codes-tiki.json": codes(10)}, more=["--minutes", "10"])[1], "fresh=false\n")

    def test_the_newest_marketplace_counts_so_one_failing_does_not_fetch_at_every_slot(self):
        self.assertEqual(check({"codes-shopee.json": codes(900), "codes-tiki.json": codes(10)})[1], "fresh=true\n")

    def test_a_try_that_published_nothing_makes_the_next_slots_wait_as_a_fetch_does(self):
        old = {"codes-shopee.json": codes(900), "codes-tiki.json": codes(900)}
        self.assertEqual(check(old, commit(20))[1], "fresh=true\n")
        self.assertEqual(check(old, commit(20, "Codes 2026-12-09T20:40Z"))[1], "fresh=true\n")
        self.assertEqual(check(old, commit(60))[1], "fresh=false\n")

    def test_only_the_tasks_own_commit_counts(self):
        old = {"codes-shopee.json": codes(900), "codes-tiki.json": codes(900)}
        self.assertEqual(check(old, commit(1, "Raise the codes cap"))[1], "fresh=false\n")
        self.assertEqual(check(old, commit(1, "Codesign the files"))[1], "fresh=false\n")
        self.assertEqual(check(old, commit(1, "Codes file fix"))[1], "fresh=false\n")
        self.assertEqual(check(old, commit(1, "Codes tried 2026-12-09T20:59Z by hand"))[1], "fresh=false\n")

    def test_a_time_that_cannot_be_read_or_is_ahead_of_the_clock_is_left_out_and_with_none_left_the_run_fetches(self):
        unread = {
            "codes-shopee.json": "not json",
            "codes-tiki.json": json.dumps({"version": 1, "updatedAt": "2026-12-09 20:59", "codes": []}),
        }
        code, written, printed = check(unread)
        self.assertEqual((code, written), (0, "fresh=false\n"))
        self.assertIn("could be read: fetching", printed)
        self.assertEqual(check({})[1], "fresh=false\n")
        self.assertEqual(check({"codes-tiki.json": json.dumps(["2026-12-09T20:59:00Z"])})[1], "fresh=false\n")
        self.assertEqual(check({"codes-tiki.json": json.dumps({"updatedAt": 1765314000})})[1], "fresh=false\n")
        self.assertEqual(check({"codes-tiki.json": codes(-10)})[1], "fresh=false\n")
        self.assertEqual(check({"codes-tiki.json": codes(-4)})[1], "fresh=true\n")
        self.assertEqual(check({}, "garbage")[1], "fresh=false\n")
        self.assertEqual(check({}, "")[1], "fresh=false\n")

    def test_without_github_output_it_only_prints(self):
        code, written, printed = check({"codes-tiki.json": codes(5)}, output=False)
        self.assertEqual((code, written), (0, None))
        self.assertIn("5 minutes ago: ending early", printed)


if __name__ == "__main__":
    unittest.main()
