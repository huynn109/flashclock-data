#!/usr/bin/env python3
"""
Checks the data files before they are published (plan Phase 6): the rules the app holds a downloaded file to
(core/links DataCheck.kt), so a file that passes here is one the app keeps. Standard library only.

Run from this folder: python3 check.py        (exit 0: all good; 1: a file or the index fails, with the reasons)
"""
import json
import os
import re
import sys

SCHEMA = 1
LIBRARY_KINDS = {"FlashSale", "VoucherWallet", "Vouchers", "HotDeals", "Cart", "Tickets"}
DROP_KINDS = {"VoucherDrop", "Freeship", "MiddaySale", "SitewideDiscount", "DiscountDrop"}
TIME = re.compile(r"([01][0-9]|2[0-3]):[0-5][0-9]")
DAY = re.compile(r"[0-9]{4}-(0[1-9]|1[0-2])-(0[1-9]|[12][0-9]|3[01])")
HOST = re.compile(r"[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+")
MAX_BYTES = 512 * 1024


def https(url):
    return isinstance(url, str) and url.startswith("https://")


def on_hosts(link, domains):
    """Whether [link] opens one of [domains] or a subdomain of one: the app's rule (DataCheck.kt onHosts). Its host,
    from "https://" to the first "/", "?" or "#", is letters, digits, "-" and "." only, in any case: a user ("…@"), a
    port, "\\", "%" or a letter that is not ASCII is refused, so no reader of addresses can find another host in it."""
    if not https(link):
        return False
    host = re.split(r"[/?#]", link[len("https://"):], maxsplit=1)[0]
    if HOST.fullmatch(host) is None:
        return False
    host = host.lower()
    return any(host == d.lower() or host.endswith("." + d.lower()) for d in domains)


def hosts_of(places):
    """Each place's domains in a places.json's data, by the place's key: what a link of the place must open."""
    places = places.get("places") if isinstance(places, dict) else None
    if not isinstance(places, list):
        return {}
    return {p["key"]: [d for d in p["domains"] if isinstance(d, str)] for p in places
            if isinstance(p, dict) and isinstance(p.get("key"), str) and isinstance(p.get("domains"), list)}


def check_places(data):
    places = data.get("places")
    if not isinstance(places, list) or not places:
        return ["places: none"]
    errors, keys = [], set()
    for i, place in enumerate(places):
        key = place.get("key")
        if not isinstance(key, str) or not key.strip():
            errors.append(f"places[{i}]: no key")
        elif key in keys:
            errors.append(f"places[{i}]: key {key} twice")
        keys.add(key)
        if not https(place.get("probeUrl")):
            errors.append(f"places[{i}]: probeUrl is not https")
        domains = place.get("domains")
        if not isinstance(domains, list) or not domains:
            errors.append(f"places[{i}]: no domains")
        elif not all(isinstance(d, str) and HOST.fullmatch(d) for d in domains):
            errors.append(f"places[{i}]: a domain is not a host name like shopee.vn")
        affiliate = place.get("affiliate", "")
        if not isinstance(affiliate, str) or (affiliate and not affiliate.isalnum()):
            errors.append(f"places[{i}]: affiliate is not a campaign id (letters and digits) or blank")
        for field in ("product", "shop", "slug"):
            pattern = place.get(field)
            if pattern is None:
                continue
            try:
                re.compile(pattern)
            except re.error as e:
                errors.append(f"places[{i}].{field}: {e}")
    return errors


def check_library(data, hosts):
    """Thư viện link's links, each opening on its place's domains ([hosts], from places.json)."""
    links = data.get("links")
    if not isinstance(links, list) or not links:
        return ["links: none"]
    errors = []
    for i, link in enumerate(links):
        place = link.get("place")
        if not isinstance(place, str) or not place.strip():
            errors.append(f"links[{i}]: no place")
        elif not on_hosts(link.get("url"), hosts.get(place, [])):
            errors.append(f"links[{i}]: url is not https on a domain of {place} (places.json)")
        if link.get("kind") not in LIBRARY_KINDS:
            errors.append(f"links[{i}]: kind {link.get('kind')} unknown")
    return errors


def check_drops(data):
    drops = data.get("drops")
    if not isinstance(drops, list) or not drops:
        return ["drops: none"]
    errors = []
    for i, drop in enumerate(drops):
        if not isinstance(drop.get("time"), str) or not TIME.fullmatch(drop["time"]):
            errors.append(f"drops[{i}]: time {drop.get('time')} is not HH:MM")
        if not isinstance(drop.get("place"), str) or not drop["place"].strip():
            errors.append(f"drops[{i}]: no place")
        if drop.get("kind") not in DROP_KINDS:
            errors.append(f"drops[{i}]: kind {drop.get('kind')} unknown")
        if not isinstance(drop.get("doubleDaysOnly", False), bool):
            errors.append(f"drops[{i}]: doubleDaysOnly is not true or false")
    return errors


def is_day(value):
    return isinstance(value, str) and DAY.fullmatch(value) is not None


def check_code(code, domains):
    """One code of a codes file: its id, shop, code, last day, a link opening on its place's [domains], and what it
    gives in a form the app reads."""
    errors = []
    for field in ("id", "shop", "code"):
        if not isinstance(code.get(field), str) or not code[field].strip():
            errors.append(f"no {field}")
    if not is_day(code.get("end")):
        errors.append(f"end {code.get('end')} is not YYYY-MM-DD")
    if code.get("start") not in (None, "") and not is_day(code.get("start")):
        errors.append(f"start {code.get('start')} is not YYYY-MM-DD")
    if not on_hosts(code.get("link"), domains):
        errors.append(f"link is not https on {', '.join(domains) or 'a domain of its place'}")
    if not any(k in code for k in ("pct", "cut", "desc")):
        errors.append("says nothing of what it gives (pct, cut or desc)")
    for field, low, high in (("pct", 1, 100), ("cut", 1, None), ("max", 1, None), ("min", 0, None)):
        value = code.get(field)
        if value is not None and (not isinstance(value, int) or value < low or (high and value > high)):
            errors.append(f"{field} {value} is out of range")
    return errors


def check_codes(data, hosts):
    """A marketplace's codes (Mã đang có, plan Phase 7), their links on its domains ([hosts], from places.json); an
    empty list is a file with no codes yet. An older file's "wrap" and each code's "aff" (the network's links, no longer
    written) are left unread, as the app leaves them."""
    errors = []
    place = data.get("place")
    if not isinstance(place, str) or not place.strip():
        errors.append("no place")
    domains = hosts.get(place, []) if isinstance(place, str) else []
    codes = data.get("codes")
    if not isinstance(codes, list):
        return errors + ["codes: not a list"]
    if codes and not isinstance(data.get("updatedAt"), str):
        errors.append("codes with no updatedAt")
    ids = set()
    for i, code in enumerate(codes):
        errors += [f"codes[{i}]: {e}" for e in check_code(code, domains)]
        if code.get("id") in ids:
            errors.append(f"codes[{i}]: id {code.get('id')} twice")
        ids.add(code.get("id"))
    return errors


CHECKS = {"places.json": lambda data, hosts: check_places(data), "library.json": check_library,
          "drops.json": lambda data, hosts: check_drops(data), "codes-shopee.json": check_codes,
          "codes-tiki.json": check_codes}


def read_hosts(folder):
    """The domains of each place in [folder]'s places.json; none when it does not read (its own check says why)."""
    try:
        return hosts_of(json.load(open(os.path.join(folder, "places.json"), encoding="utf-8")))
    except (OSError, ValueError):
        return {}


def main(folder):
    errors = []
    hosts = read_hosts(folder)
    index_path = os.path.join(folder, "index.json")
    index = json.load(open(index_path, encoding="utf-8"))
    if index.get("schema") != SCHEMA:
        errors.append(f"index.json: schema {index.get('schema')}, the app reads {SCHEMA}")
    for name, info in index.get("files", {}).items():
        path = os.path.join(folder, name)
        if name not in CHECKS:
            errors.append(f"index.json: {name} is not a file the app reads (yet)")
            continue
        if not os.path.exists(path):
            errors.append(f"{name}: missing")
            continue
        if os.path.getsize(path) > MAX_BYTES:
            errors.append(f"{name}: larger than {MAX_BYTES} bytes, the app would not take it")
        try:
            data = json.load(open(path, encoding="utf-8"))
        except ValueError as e:
            errors.append(f"{name}: not JSON ({e})")
            continue
        version = data.get("version")
        if not isinstance(version, int) or version < 1:
            errors.append(f"{name}: version {version} is not a whole number from 1")
        elif version != info.get("version"):
            errors.append(f"{name}: version {version}, the index says {info.get('version')}")
        errors += [f"{name}: {e}" for e in CHECKS[name](data, hosts)]
    for e in errors:
        print(e)
    print("all good" if not errors else f"{len(errors)} problem(s)")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(os.path.abspath(__file__)), "v1")))
