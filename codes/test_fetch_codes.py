"""Tests of the codes task with made-up answers of the network: pages, 429, failures that keep the old file, the codes
kept, what a code gives, the plain links kept, the links held to their marketplace's domains (check.py's rule, which
the task uses too), and when a run fails. Standard library only. Run from the data repository's root:

    python3 -m unittest discover -s codes -p "test_*.py"
"""
import contextlib
import datetime
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
import urllib.parse

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))

import check  # noqa: E402
import fetch_codes as fc  # noqa: E402
import fresh  # noqa: E402

NOW = datetime.datetime(2026, 12, 1, 3, 0, tzinfo=datetime.timezone.utc)  # 10:00 in Vietnam
WRAP = "https://go.isclix.com/deep_link/123?url="
PLACES = {"version": 1,
          "places": [{"key": "shopee", "probeUrl": "https://shopee.vn/", "domains": ["shopee.vn", "shp.ee"]}]}
HOSTS = check.hosts_of(PLACES)


def offer(n, end="2026-12-05", shop="Shop", words="Giảm 15%-tối đa 50,000 VNĐ cho đơn tối thiểu 150,000 VNĐ",
          link=None):
    link = link or f"https://shopee.vn/search?promotionId={n}&voucherCode=C{n}"
    return {
        "id": f"shopee-{n}", "name": f"[{shop} {n}]-{words}", "start_time": "2026-11-30", "end_time": end,
        "coupons": [{"coupon_code": f"C{n}", "coupon_desc": words}],
        "link": link, "aff_link": WRAP + urllib.parse.quote(link, safe=""),
    }


class Network:
    """Answers in turn: (status, items or body, headers); remembers what was asked and how long it slept."""

    def __init__(self, answers):
        self.answers, self.asked, self.slept = list(answers), [], []

    def get(self, url, headers):
        self.asked.append((url, headers))
        status, items, extra = self.answers.pop(0)
        body = items if isinstance(items, bytes) else json.dumps({"data": items}).encode()
        return status, body, extra

    def source(self, page_size=3):
        return fc.AccessTrade("key", get=self.get, sleep=self.slept.append, pause=1.5, retry_after=10, retries=2,
                              page_size=page_size)


def config(cap=100):
    return {"utcOffsetHours": 7, "markets": [{"place": "shopee", "merchant": "shopee", "file": "codes-shopee.json",
                                              "cap": cap}]}


class Folder:
    """A data folder like v1/: the index, the places, and one old codes file."""

    def __enter__(self):
        self.path = tempfile.mkdtemp()
        with open(os.path.join(self.path, "index.json"), "w") as f:
            json.dump({"schema": 1, "files": {"codes-shopee.json": {"version": 4}}}, f)
        with open(os.path.join(self.path, "places.json"), "w") as f:
            json.dump(PLACES, f)
        self.old = {"version": 4, "updatedAt": "2026-11-30T00:00:00Z", "place": "shopee", "codes": []}
        with open(os.path.join(self.path, "codes-shopee.json"), "w") as f:
            json.dump(self.old, f)
        return self

    def __exit__(self, *_):
        shutil.rmtree(self.path)

    def read(self, name):
        return json.load(open(os.path.join(self.path, name), encoding="utf-8"))


class FetchTest(unittest.TestCase):
    def test_pages_are_asked_in_turn_until_one_is_not_full(self):
        net = Network([(200, [offer(1), offer(2), offer(3)], {}), (200, [offer(4), offer(5), offer(6)], {}),
                       (200, [offer(7)], {})])
        codes = net.source().codes("shopee")
        self.assertEqual(7, len(codes))
        pages = [urllib.parse.parse_qs(urllib.parse.urlparse(url).query)["page"][0] for url, _ in net.asked]
        self.assertEqual(["1", "2", "3"], pages)
        self.assertEqual([1.5, 1.5], net.slept)
        self.assertEqual("Token key", net.asked[0][1]["Authorization"])

    def test_a_429_waits_then_asks_the_same_page_again(self):
        net = Network([(429, b"", {"Retry-After": "2"}), (429, b"", {}), (200, [offer(1)], {})])
        self.assertEqual(1, len(net.source().codes("shopee")))
        self.assertEqual([2.0, 20], net.slept)
        self.assertEqual(net.asked[0][0], net.asked[2][0])

    def test_429_too_many_times_or_another_error_keeps_the_old_file(self):
        for answers in ([(429, b"", {})] * 3, [(200, [offer(1), offer(2), offer(3)], {}), (500, b"", {})],
                        [(200, b"<html>", {})]):
            with Folder() as folder:
                self.assertEqual((["shopee"], []), fc.run(Network(answers).source(), config(), folder.path, NOW))
                self.assertEqual(folder.old, folder.read("codes-shopee.json"))
                self.assertEqual(4, folder.read("index.json")["files"]["codes-shopee.json"]["version"])

    def test_a_run_writes_the_file_raises_its_version_and_passes_the_check(self):
        with Folder() as folder:
            missed, dropped = fc.run(Network([(200, [offer(1), offer(2)], {})]).source(), config(), folder.path, NOW)
            self.assertEqual(([], []), (missed, dropped))
            self.assertFalse(fc.failed(config(), folder.path, missed, dropped, NOW))
            data = folder.read("codes-shopee.json")
            self.assertEqual(5, data["version"])
            self.assertEqual("2026-12-01T03:00:00Z", data["updatedAt"])
            # The workflow's first check reads the same time back (codes/fresh.py).
            self.assertEqual(NOW, fresh.file_time(os.path.join(folder.path, "codes-shopee.json")))
            self.assertEqual(5, folder.read("index.json")["files"]["codes-shopee.json"]["version"])
            self.assertEqual([], check.check_codes(data, HOSTS))


def stamp(hours):
    """The "updatedAt" of a codes file made [hours] before NOW."""
    return (NOW - datetime.timedelta(hours=hours)).strftime("%Y-%m-%dT%H:%M:%SZ")


class OutcomeTest(unittest.TestCase):
    """When a run fails, which turns the workflow's last step red: after the fetch, a codes file more than a day old or
    without a time that can be read, or dropped codes. A miss that leaves every file younger passes with a warning."""

    def outcome(self, made, missed=(), dropped=()):
        """fc.failed, and what it printed, for codes files made as [made] says (a place's "updatedAt", or None for no
        file). What it prints is caught here: the workflow runs these tests, and a line that starts with "::" would make
        an annotation on every run's page."""
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder)
        for place, updated in made.items():
            if updated is not None:
                with open(os.path.join(folder, f"codes-{place}.json"), "w") as f:
                    json.dump({"version": 1, "updatedAt": updated, "place": place, "codes": []}, f)
        markets = {"markets": [{"place": p, "merchant": p, "file": f"codes-{p}.json", "cap": 100} for p in made]}
        with contextlib.redirect_stdout(io.StringIO()) as out:
            fails = fc.failed(markets, folder, list(missed), list(dropped), NOW)
        return fails, out.getvalue()

    def test_a_miss_that_leaves_every_file_younger_than_a_day_passes_with_a_warning(self):
        # A 500 for Shopee, whose file is 6 h 18 min old, while Tiki is fetched.
        warning = "::warning::shopee: the fetch failed; its codes file stays as it was, made 6 h 18 min ago\n"
        self.assertEqual((False, warning), self.outcome({"shopee": stamp(6.3), "tiki": stamp(0)}, missed=["shopee"]))
        self.assertFalse(self.outcome({"shopee": stamp(24), "tiki": stamp(0)}, missed=["shopee"])[0])

    def test_a_miss_that_leaves_a_file_more_than_a_day_old_fails(self):
        error = "::error::shopee: its codes file was made 24 h 1 min ago, more than 24 h\n"
        made = {"shopee": stamp(24 + 1 / 60), "tiki": stamp(0)}
        self.assertEqual((True, error), self.outcome(made, missed=["shopee"]))

    def test_every_marketplace_fetched_passes_without_a_word(self):
        self.assertEqual((False, ""), self.outcome({"shopee": stamp(0), "tiki": stamp(0)}))

    def test_a_file_missing_or_without_a_time_that_can_be_read_fails(self):
        for updated in (None, "yesterday", stamp(-1)):  # no file, no time, a time an hour ahead of the clock
            fails, out = self.outcome({"shopee": updated, "tiki": stamp(0)}, missed=["shopee"])
            self.assertTrue(fails, updated)
            self.assertTrue(out.startswith("::error::shopee: its codes file has no time"), out)

    def test_dropped_codes_still_fail_the_run(self):
        self.assertTrue(self.outcome({"shopee": stamp(0)}, dropped=["shopee"])[0])


class KeptTest(unittest.TestCase):
    def test_expired_and_twice_seen_codes_go_the_rest_by_last_day_then_shop_up_to_the_cap(self):
        codes = []
        for o in (offer(1, end="2026-12-03", shop="b"), offer(2, end="2026-11-30"), offer(3, end="2026-12-01", shop="z"),
                  offer(1, end="2026-12-03"), offer(4, end="2026-12-03", shop="a"), offer(5, end="2026-12-09")):
            codes += fc.codes_of(o)
        kept = fc.kept(codes, "2026-12-01", cap=3)
        self.assertEqual(["shopee-3", "shopee-4", "shopee-1"], [c["id"] for c in kept])

    def test_an_offer_without_a_code_gives_none_and_several_coupons_give_several(self):
        self.assertEqual([], fc.codes_of({**offer(1), "coupons": []}))
        two = {**offer(1), "coupons": [{"coupon_code": "A"}, {"coupon_code": "B"}]}
        self.assertEqual(["shopee-1:0", "shopee-1:1"], [c["id"] for c in fc.codes_of(two)])


class GivesTest(unittest.TestCase):
    def test_what_a_code_gives_is_read_from_the_shops_words(self):
        self.assertEqual({"pct": 15, "max": 50000, "min": 150000},
                         fc.gives("Giảm 15%-tối đa 50,000 VNĐ cho đơn tối thiểu 150,000 VNĐ"))
        self.assertEqual({"cut": 20000, "min": 499000}, fc.gives("Giảm 20,000 VNĐ cho đơn tối thiểu 499,000 VNĐ"))
        self.assertEqual({"cut": 50000, "min": 300000}, fc.gives("Giảm 50k đơn từ 300k"))
        self.assertEqual({"pct": 10}, fc.gives("Giảm 10% cho mọi đơn"))
        self.assertEqual({"pct": 2, "min": 100000}, fc.gives("Giảm 2%-tối đa 0 VNĐ cho đơn tối thiểu 100,000 VNĐ"))
        self.assertEqual({}, fc.gives("Quà tặng kèm khi mua 2 sản phẩm"))
        self.assertEqual({}, fc.gives("Giảm 0 VNĐ cho đơn tối thiểu 600,000 VNĐ"))

    def test_words_that_cannot_be_read_are_kept_as_they_are(self):
        code = fc.codes_of(offer(1, words="Quà tặng kèm khi mua 2 sản phẩm"))[0]
        self.assertEqual("Quà tặng kèm khi mua 2 sản phẩm", code["desc"])
        self.assertNotIn("pct", code)


class LinkTest(unittest.TestCase):
    def test_a_code_keeps_the_shops_link_as_returned_and_no_link_of_the_network(self):
        with Folder() as folder:
            fc.run(Network([(200, [offer(1)], {})]).source(), config(), folder.path, NOW)
            data = folder.read("codes-shopee.json")
            self.assertNotIn("wrap", data)
            code = data["codes"][0]
            self.assertEqual(offer(1)["link"], code["link"])
            self.assertNotIn("aff", code)

    def test_an_older_file_with_wrap_and_aff_still_passes_the_check(self):
        code = {**fc.codes_of(offer(1))[0], "aff": offer(1)["aff_link"]}
        old = {"version": 3, "updatedAt": "2026-11-30T00:00:00Z", "place": "shopee", "wrap": WRAP, "codes": [code]}
        self.assertEqual([], check.check_codes(old, HOSTS))

    def test_a_code_whose_link_is_off_its_marketplaces_domains_is_dropped_counted_and_fails_the_run(self):
        offers = [offer(1), offer(2, link="https://shopee.vn@evil.example/x"), offer(3, link="https://evilshopee.vn/")]
        with Folder() as folder, contextlib.redirect_stdout(io.StringIO()) as out:
            missed, dropped = fc.run(Network([(200, offers, {}), (200, [], {})]).source(), config(), folder.path, NOW)
            data = folder.read("codes-shopee.json")
            fails = fc.failed(config(), folder.path, missed, dropped, NOW)
        self.assertEqual(([], ["shopee"]), (missed, dropped))
        self.assertTrue(fails)
        self.assertEqual(["shopee-1"], [c["id"] for c in data["codes"]])
        self.assertEqual([], check.check_codes(data, HOSTS))
        self.assertIn("shopee: 3 fetched, 2 dropped", out.getvalue())


class HostTest(unittest.TestCase):
    """The rule check.py and the app (DataCheck.kt) hold every link to: https on a place's domains, a plain host."""

    def test_a_link_opens_its_places_domains_only_through_a_plain_host(self):
        on = ["https://shopee.vn/search?voucherCode=A&ref=sansandeals", "https://s.shopee.vn/abc", "https://shp.ee/abc",
              "https://SHOPEE.VN/x", "https://shopee.vn", "https://shopee.vn?ref=sansandeals"]
        off = ["https://shopee.vn.evil.example/x", "https://evilshopee.vn/x", "https://shopee.vn@evil.example/x",
               "https://shopee.vn\uff20evil.example/x", "https://evil.example\\@shopee.vn/x",
               "https://evil.example\\.shopee.vn/x", "https://shopee.vn:443/x", "https:///evil.example/x",
               "https://shop%65e.vn/x", "https://shopee.vn./x", "http://shopee.vn/x", None]
        for link in on:
            self.assertTrue(check.on_hosts(link, HOSTS["shopee"]), link)
        for link in off:
            self.assertFalse(check.on_hosts(link, HOSTS["shopee"]), link)

    def test_a_file_with_a_link_off_its_places_domains_or_a_domain_that_is_no_host_fails_the_check(self):
        code = fc.codes_of(offer(1, link="https://shopee.vn.evil.example/x"))[0]
        codes = {"version": 2, "updatedAt": "2026-12-01T03:00:00Z", "place": "shopee", "codes": [code]}
        self.assertEqual(["codes[0]: link is not https on shopee.vn, shp.ee"], check.check_codes(codes, HOSTS))
        cart = {"place": "shopee", "kind": "Cart", "url": "https://shopee.vn/cart"}
        self.assertEqual([], check.check_library({"links": [cart]}, HOSTS))
        self.assertEqual(["links[0]: url is not https on a domain of shopee (places.json)"],
                         check.check_library({"links": [{**cart, "url": "https://evilshopee.vn/cart"}]}, HOSTS))
        self.assertEqual(1, len(check.check_library({"links": [{**cart, "place": "tiki"}]}, HOSTS)))
        place = {**PLACES["places"][0], "domains": ["vn"]}
        self.assertEqual(["places[0]: a domain is not a host name like shopee.vn"],
                         check.check_places({"places": [place]}))


if __name__ == "__main__":
    unittest.main()
