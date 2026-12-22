#!/usr/bin/env python3
"""
The shops' discount codes for "Mã đang có": fetched from AccessTrade's offers API, one file per marketplace in v1/
(codes-shopee.json, codes-tiki.json), each with the time it was made, and v1/index.json's versions raised so the app
takes them. The workflow runs it a few times a day (.github/workflows/codes.yml, which ends a run early when
codes/fresh.py finds the last fetch or try less than 50 minutes old).

Each code keeps: its id, the shop, the code, what it gives (a percentage or an amount, its most, the least order, read
from the shop's words; those words only when they could not be read), the first and last day, and the shop's link as
the API returns it (its "ref=" kept), never the network's aff_link.
A code whose link does not open on its marketplace's domains (places.json, the rule of check.py and the app) is
dropped, the number dropped printed, and the run ends failed so someone looks; the other codes are still written.
Expired codes and a code seen twice are left out; the rest go by their last day, the soonest first, at most "cap" of
them (config.json). A marketplace whose fetch fails keeps its file as it was. The run fails for that only when, after
the fetch, a marketplace's codes file is more than STALE (24 hours) old or has no time that can be read; with every
file younger, it passes with a warning on the run's page naming the marketplace and the file's age.

The key comes from the ACCESSTRADE_KEY environment variable and nowhere else; it is never printed or written.
Standard library only. Run from the data repository's root:

    ACCESSTRADE_KEY=… python3 codes/fetch_codes.py [--dir v1] [--config codes/config.json]
"""
import argparse
import datetime
import json
import os
import re
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)
import check  # noqa: E402  (the repository's file check: one host rule for the task, the check and the app)
import fresh  # noqa: E402  (the codes files' own time, read as the workflow's first check reads it)

API = "https://api.accesstrade.vn/v1/offers_informations"
STALE = datetime.timedelta(hours=24)  # after the fetch, a codes file older than this fails the run


class FetchError(Exception):
    """A marketplace could not be fetched whole: its file stays as it was."""


class CodeSource:
    """Where codes come from. Another network is another subclass: the files the app reads stay the same."""

    def codes(self, merchant):
        """Every code the source has for [merchant], as dicts with the fields of a code (see code_of)."""
        raise NotImplementedError


class AccessTrade(CodeSource):
    """AccessTrade's offers, page by page, [pause] seconds apart, waiting and trying again on 429."""

    def __init__(self, key, get=None, sleep=time.sleep, pause=1.5, retry_after=10, retries=5, page_size=50):
        self.key, self.sleep, self.pause = key, sleep, pause
        self.retry_after, self.retries, self.page_size = retry_after, retries, page_size
        self.get = get or http_get

    def codes(self, merchant):
        out, page = [], 1
        while True:
            query = urllib.parse.urlencode({"merchant": merchant, "status": 1, "limit": self.page_size, "page": page})
            items = self.page(f"{API}?{query}")
            for offer in items:
                out += codes_of(offer)
            if len(items) < self.page_size:
                return out
            page += 1
            self.sleep(self.pause)

    def page(self, url):
        for attempt in range(self.retries + 1):
            status, body, headers = self.get(url, {"Authorization": "Token " + self.key, "Accept": "application/json"})
            if status == 429 and attempt < self.retries:
                wait = headers.get("Retry-After", "")
                self.sleep(float(wait) if wait.replace(".", "", 1).isdigit() else self.retry_after * (attempt + 1))
                continue
            if status != 200:
                raise FetchError(f"{status} for {url.split('?')[0]}")
            try:
                data = json.loads(body)
            except ValueError as e:
                raise FetchError(f"not JSON: {e}")
            items = data.get("data") if isinstance(data, dict) else None
            if not isinstance(items, list):
                raise FetchError("no data list")
            return items
        raise FetchError("429 too many times")


def http_get(url, headers):
    """(status, body, headers) of a GET; the network's own errors become a FetchError."""
    request = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=30) as r:
            return r.status, r.read(), dict(r.headers)
    except urllib.error.HTTPError as e:
        return e.code, e.read(), dict(e.headers or {})
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise FetchError(f"network: {e.__class__.__name__}")


SHOP = re.compile(r"^\s*\[([^\]]+)\]")
NUMBER = r"(\d{1,3}(?:[.,]\d{3})+|\d+(?:[.,]\d+)?)\s*(k|K|tr|triệu|VNĐ|VND|đ|₫)?"
PERCENT = re.compile(r"[Gg]iảm\s+(\d{1,2})\s*%")
AMOUNT = re.compile(r"[Gg]iảm\s+" + NUMBER)
MOST = re.compile(r"[Tt]ối đa\s+" + NUMBER)
LEAST = re.compile(r"(?:[Đđ]ơn (?:hàng )?(?:tối thiểu|từ)|[Tt]ối thiểu)\s+" + NUMBER)


def money(number, unit):
    """"50,000" with "VNĐ" is 50000; "50k" is 50000; "1,5 triệu" is 1500000."""
    if re.fullmatch(r"\d{1,3}(?:[.,]\d{3})+", number):
        value = float(re.sub(r"[.,]", "", number))
    else:
        value = float(number.replace(",", "."))
    if unit in ("k", "K"):
        value *= 1000
    elif unit in ("tr", "triệu"):
        value *= 1_000_000
    return int(round(value))


def gives(words):
    """What a code gives, read from the shop's [words]: {"pct" or "cut", "max", "min"}; {} when it cannot be read."""
    out = {}
    percent = PERCENT.search(words)
    if percent and int(percent.group(1)) > 0:
        out["pct"] = int(percent.group(1))
    else:
        amount = AMOUNT.search(words)
        # "Giảm 0 VNĐ" says nothing a reader can use: the shop's words are kept instead.
        if amount and money(*amount.groups()) > 0:
            out["cut"] = money(*amount.groups())
    most = MOST.search(words)
    if most and "pct" in out and money(*most.groups()) > 0:
        # "tối đa 0" is how some shops write "no most".
        out["max"] = money(*most.groups())
    least = LEAST.search(words)
    if least:
        out["min"] = money(*least.groups())
    return out if ("pct" in out or "cut" in out) else {}


def codes_of(offer):
    """The codes of one AccessTrade offer: one per coupon it carries (a code needs a code, a shop and a last day)."""
    name = str(offer.get("name") or offer.get("content") or "")
    shop = SHOP.search(name)
    shop = shop.group(1).strip() if shop else name.split("-")[0].strip()
    coupons = [c for c in offer.get("coupons") or [] if str(c.get("coupon_code") or "").strip()]
    out = []
    for i, coupon in enumerate(coupons):
        words = str(coupon.get("coupon_desc") or SHOP.sub("", name).strip(" -"))
        code = {
            "id": str(offer.get("id")) + (f":{i}" if len(coupons) > 1 else ""),
            "shop": shop,
            "code": str(coupon["coupon_code"]).strip(),
            "start": str(offer.get("start_time") or "")[:10],
            "end": str(offer.get("end_time") or "")[:10],
            "link": str(offer.get("link") or ""),
        }
        read = gives(words)
        code.update(read if read else {"desc": words})
        if code["shop"] and code["end"] and offer.get("id") is not None:
            out.append(code)
    return out


def kept(codes, today, cap):
    """Without the expired and the ones seen twice, by last day (the soonest first) then shop, at most [cap]."""
    seen, out = set(), []
    for code in codes:
        if code["id"] in seen or code["end"] < today:
            continue
        seen.add(code["id"])
        out.append(code)
    out.sort(key=lambda c: (c["end"], c["shop"].lower(), c["code"]))
    return out[:cap]


def write_json(path, data):
    """[data] to [path] whole or not at all (a temporary file, then renamed)."""
    folder = os.path.dirname(path)
    handle, temp = tempfile.mkstemp(dir=folder, suffix=".tmp")
    with os.fdopen(handle, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, separators=(",", ":"))
        f.write("\n")
    os.chmod(temp, 0o644)
    os.replace(temp, path)


def run(source, config, folder, now=None):
    """Fetches each marketplace and writes its file; returns two lists of marketplaces: those whose fetch failed, so
    they kept their old file, and those that dropped codes whose link is off their domains."""
    now = now or datetime.datetime.now(datetime.timezone.utc)
    today = (now + datetime.timedelta(hours=config.get("utcOffsetHours", 7))).date().isoformat()
    index_path = os.path.join(folder, "index.json")
    index = json.load(open(index_path, encoding="utf-8"))
    hosts = check.hosts_of(json.load(open(os.path.join(folder, "places.json"), encoding="utf-8")))
    missed, dropped = [], []
    for market in config["markets"]:
        try:
            fetched = source.codes(market["merchant"])
        except FetchError as e:
            print(f"{market['place']}: kept the old file ({e})")
            missed.append(market["place"])
            continue
        domains = hosts.get(market["place"], [])
        on_hosts = [c for c in fetched if check.on_hosts(c["link"], domains)]
        off = len(fetched) - len(on_hosts)
        print(f"{market['place']}: {len(fetched)} fetched, {off} dropped (link not on {', '.join(domains)})")
        if off:
            dropped.append(market["place"])
        codes = kept(on_hosts, today, market["cap"])
        version = index["files"].get(market["file"], {}).get("version", 0) + 1
        data = {
            "version": version,
            "updatedAt": now.replace(microsecond=0).isoformat().replace("+00:00", "Z"),
            "place": market["place"],
            "codes": codes,
        }
        write_json(os.path.join(folder, market["file"]), data)
        index["files"][market["file"]] = {"version": version}
        size = os.path.getsize(os.path.join(folder, market["file"]))
        print(f"{market['place']}: {len(codes)} codes, {size} bytes, version {version}")
    write_index(index_path, index)
    return missed, dropped


def failed(config, folder, missed, dropped, now):
    """Whether the run fails, after the fetch: when a marketplace dropped codes, or when its codes file is more than
    [STALE] old or has no time fresh.file_time can read (a time more than fresh.AHEAD after [now] counts as none). A
    marketplace that [missed] and kept a younger file only makes a warning on the run's page. The annotations name a
    marketplace from [config] and an age from the clock, never words from the network."""
    old = False
    for market in config["markets"]:
        place = market["place"]
        made = fresh.file_time(os.path.join(folder, market["file"]))
        if made is None or made > now + fresh.AHEAD:
            print(f"::error::{place}: its codes file has no time that can be read, or one ahead of the clock")
            old = True
        elif now - made > STALE:
            print(f"::error::{place}: its codes file was made {ago(now - made)} ago, more than {ago(STALE)}")
            old = True
        elif place in missed:
            print(f"::warning::{place}: the fetch failed; its codes file stays as it was, made {ago(now - made)} ago")
    return old or bool(dropped)


def ago(span):
    """[span] in hours and minutes, as "6 h 18 min"."""
    hours, minutes = divmod(int(max(span.total_seconds(), 0) // 60), 60)
    return f"{hours} h {minutes} min" if minutes else f"{hours} h"


def write_index(path, index):
    """The index as the other files of the repository write it: one file a line."""
    lines = [f'    "{name}": {{ "version": {info["version"]} }}' for name, info in index["files"].items()]
    text = '{\n  "schema": %d,\n  "files": {\n%s\n  }\n}\n' % (index["schema"], ",\n".join(lines))
    with open(path + ".tmp", "w", encoding="utf-8") as f:
        f.write(text)
    os.replace(path + ".tmp", path)


def main(argv):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--dir", default=os.path.join(HERE, "..", "v1"), help="the folder of index.json")
    parser.add_argument("--config", default=os.path.join(HERE, "config.json"))
    args = parser.parse_args(argv)
    key = os.environ.get("ACCESSTRADE_KEY", "")
    if not key:
        print("ACCESSTRADE_KEY is not set")
        return 2
    config = json.load(open(args.config, encoding="utf-8"))
    source = AccessTrade(key, pause=config["pauseSeconds"], retry_after=config["retryAfterSeconds"],
                         retries=config["retries"], page_size=config["pageSize"])
    missed, dropped = run(source, config, args.dir)
    # The clock after the fetch, which takes minutes: a kept file's age is how old it is once the run publishes.
    return 1 if failed(config, args.dir, missed, dropped, datetime.datetime.now(datetime.timezone.utc)) else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
