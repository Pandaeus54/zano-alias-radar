"""Unit tests for the Zano Alias Radar (stdlib only, no live calls).

Fixtures come from the spike (7 Dec 2026): real record shapes from
the explorer API, the real premium list, and the real 255-character
aliases. Live behaviour is verified separately in VERIFIKASI.md.
"""

import http.client
import io
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from zano_alias_radar import fetch as fetch_mod
from zano_alias_radar import score as score_mod
from zano_alias_radar.cli import main as cli_main
from zano_alias_radar.report import write_report
from zano_alias_radar.snapshot import (
    SnapshotError,
    compact_record,
    diff_snapshots,
    latest_diff,
    load_history,
    load_snapshot,
    take_snapshot,
)

# Real record shape from the spike (raw/r3/page-0-20.json, first record).
RECORD_AARON = {
    "id": 1, "alias": "aaron",
    "address": "ZxCn8fKmvenQRNdoFFsDinWMfucfC5H9Abb71HjUFbPcEgaCk1fdjqSe4ZDskYgLQtRUFYDH1AqUAWDHjmu84hSG394mceDgb",
    "comment": "Coolest username", "tracking_key": "",
    "block": None, "transaction": None,
    "enabled": True, "hasMatrixConnection": False,
}
RECORD_JUNK = dict(RECORD_AARON, id=2, alias="------", comment="")
RECORD_ZERO = dict(RECORD_AARON, id=3, alias="000000000000", comment="")

PREMIUM_38 = ["aaron", "andre", "bear", "bri", "cake", "cj", "coco",
              "dara1", "davee", "dev", "gary", "gino", "jason", "jesse",
              "kwibs", "lina", "matt", "mikey", "ran", "rees", "reese",
              "rick", "roger", "ronne", "ross", "royal", "sega", "slice",
              "sowle", "test1", "thies", "tracy", "umar", "usdz", "vik",
              "vlad", "zero", "zeus"]

LONG_255_A = ("zano-born-2019-from-the-author-of-cryptonote-andrey-"
              "sabelnikov-private-money-by-default-hidden-amounts-"
              "hidden-senders-zarcanum-the-first-private-proof-of-"
              "stake-confidential-assets-ionic-swaps-aliases-hf6-"
              "gateways-2026-everything-private-always------------")
LONG_255_B = ("easter-egg-the-first-5-zano-aliases-to-message-tazzie-"
              "on-zano-matrix-get-1-zano-each-one-prize-per-alias-"
              "proof-you-actua")


class FakeResponse:
    """Minimal urlopen stand-in: context manager with read/headers."""

    def __init__(self, body, headers=None):
        self._body = body
        self.headers = headers or {}

    def read(self):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def fake_urlopen_factory(routes):
    """routes: list of (body_bytes, headers) or exceptions, in order."""
    calls = {"n": 0}

    def fake_urlopen(request, timeout=30):
        item = routes[min(calls["n"], len(routes) - 1)]
        calls["n"] += 1
        if isinstance(item, Exception):
            raise item
        body, headers = item
        return FakeResponse(body, headers)

    fake_urlopen.calls = calls
    return fake_urlopen


def json_bytes(obj):
    return json.dumps(obj).encode("utf-8")


class FetchTests(unittest.TestCase):
    def test_page_size_is_20(self):
        # Spike: page 100 fails 6/6 through urllib from this VM.
        self.assertEqual(fetch_mod.PAGE_SIZE, 20)

    def test_get_aliases_count(self):
        body = json_bytes({"aliasesAmount": 16594, "premiumAliasesAmount": 38})
        with mock.patch.object(fetch_mod.urllib.request, "urlopen",
                               fake_urlopen_factory([(body, {})])):
            self.assertEqual(fetch_mod.get_aliases_count(), (16594, 38))

    def test_get_aliases_page_records_and_total(self):
        records = [RECORD_AARON, RECORD_JUNK]
        with mock.patch.object(
                fetch_mod.urllib.request, "urlopen",
                fake_urlopen_factory([(json_bytes(records),
                                       {"X-Total-Count": "16594"})])):
            got, total = fetch_mod.get_aliases_page(0)
        self.assertEqual(total, 16594)
        self.assertEqual(len(got), 2)
        self.assertEqual(got[0]["alias"], "aaron")
        self.assertEqual(sorted(got[0].keys()), [
            "address", "alias", "block", "comment", "enabled",
            "hasMatrixConnection", "id", "tracking_key", "transaction"])

    def test_search_empty_means_zero(self):
        with mock.patch.object(
                fetch_mod.urllib.request, "urlopen",
                fake_urlopen_factory([(b"[]", {"X-Total-Count": "0"})])):
            records, total = fetch_mod.search_aliases("valkyraqx7znonexistent")
        self.assertEqual(records, [])
        self.assertEqual(total, 0)

    def test_check_availability_exact_vs_substring(self):
        # Search "aar" returns substring matches, none of them exact.
        page = [dict(RECORD_AARON, alias="aaron"),
                dict(RECORD_AARON, alias="aaronday"),
                dict(RECORD_AARON, alias="aaronrday")]
        body = json_bytes(page)
        with mock.patch.object(
                fetch_mod.urllib.request, "urlopen",
                fake_urlopen_factory([(body, {"X-Total-Count": "3"})])):
            verdict, matched, _cands, total = fetch_mod.check_availability("aar")
        self.assertEqual(verdict, "AVAILABLE")
        self.assertIsNone(matched)
        self.assertEqual(total, 3)

    def test_check_availability_taken(self):
        page = [dict(RECORD_AARON, alias="aaron"),
                dict(RECORD_AARON, alias="aaronday")]
        body = json_bytes(page)
        with mock.patch.object(
                fetch_mod.urllib.request, "urlopen",
                fake_urlopen_factory([(body, {"X-Total-Count": "2"})])):
            verdict, matched, _cands, _total = fetch_mod.check_availability("AARON")
        self.assertEqual(verdict, "TAKEN")
        self.assertEqual(matched["alias"], "aaron")

    def test_filter_premium_in_url(self):
        seen = {}

        def spy(request, timeout=30):
            seen["url"] = request.full_url
            return FakeResponse(b"[]", {"X-Total-Count": "0"})

        with mock.patch.object(fetch_mod.urllib.request, "urlopen", spy):
            fetch_mod.get_aliases_page(0, filter="premium")
        self.assertIn("filter=premium", seen["url"])
        self.assertIn("/get_aliases/0/20", seen["url"])

    def test_retry_after_incomplete_read(self):
        # Spike: IncompleteRead is the live failure mode from this VM.
        fail = http.client.IncompleteRead(b"partial", 100)
        body = json_bytes({"aliasesAmount": 16594, "premiumAliasesAmount": 38})
        fake = fake_urlopen_factory([fail, fail, (body, {})])
        with mock.patch.object(fetch_mod.urllib.request, "urlopen", fake):
            with mock.patch.object(fetch_mod.time, "sleep"):
                self.assertEqual(fetch_mod.get_aliases_count(), (16594, 38))
        self.assertEqual(fake.calls["n"], 3)

    def test_retry_exhausted_raises(self):
        fail = http.client.RemoteDisconnected("remote end closed")
        fake = fake_urlopen_factory([fail])
        with mock.patch.object(fetch_mod.urllib.request, "urlopen", fake):
            with mock.patch.object(fetch_mod.time, "sleep"):
                with self.assertRaises(fetch_mod.FetchError):
                    fetch_mod.get_aliases_count()
        self.assertEqual(fake.calls["n"], fetch_mod.MAX_RETRIES)

    def test_offset_beyond_total_returns_empty(self):
        with mock.patch.object(
                fetch_mod.urllib.request, "urlopen",
                fake_urlopen_factory([(b"[]", {"X-Total-Count": "16594"})])):
            records, total = fetch_mod.get_aliases_page(999999)
        self.assertEqual(records, [])
        self.assertEqual(total, 16594)

    def test_get_info_parses_result(self):
        body = json_bytes({"result": {"height": 3936029,
                                      "alias_count": 16594,
                                      "default_fee": 100000000}})
        with mock.patch.object(fetch_mod.urllib.request, "urlopen",
                               fake_urlopen_factory([(body, {})])):
            result = fetch_mod.get_info()
        self.assertEqual(result["height"], 3936029)

    def test_health_check_ok(self):
        count_body = json_bytes({"aliasesAmount": 16594,
                                 "premiumAliasesAmount": 38})
        info_body = json_bytes({"result": {"height": 3936029}})
        fake = fake_urlopen_factory([(count_body, {}), (info_body, {})])
        with mock.patch.object(fetch_mod.urllib.request, "urlopen", fake):
            status = fetch_mod.health_check()
        self.assertTrue(status["ok"])
        self.assertTrue(status["aliases_count"])
        self.assertTrue(status["get_info"])

    def test_health_check_degraded(self):
        fail = http.client.RemoteDisconnected("remote end closed")
        fake = fake_urlopen_factory([fail])
        with mock.patch.object(fetch_mod.urllib.request, "urlopen", fake):
            with mock.patch.object(fetch_mod.time, "sleep"):
                status = fetch_mod.health_check()
        self.assertFalse(status["ok"])
        self.assertFalse(status["aliases_count"])
        self.assertFalse(status["get_info"])

    def test_html_fallback_parses_next_data(self):
        page_props = {
            "aliases": [RECORD_AARON],
            "aliasesAmount": 16594,
            "premiumAliasesAmount": 38,
            "totalAmount": 16594,
        }
        next_data = {"props": {"pageProps": page_props}}
        page = ('<html><head></head><body><script id="__NEXT_DATA__" '
                'type="application/json">' + json.dumps(next_data) +
                '</script></body></html>').encode("utf-8")
        with mock.patch.object(fetch_mod.urllib.request, "urlopen",
                               fake_urlopen_factory([(page, {})])):
            records, total, premium = fetch_mod.fetch_aliases_html_fallback()
        self.assertEqual(total, 16594)
        self.assertEqual(premium, 38)
        self.assertEqual(records[0]["alias"], "aaron")

    def test_html_fallback_missing_next_data(self):
        page = b"<html><body>no data here</body></html>"
        with mock.patch.object(fetch_mod.urllib.request, "urlopen",
                               fake_urlopen_factory([(page, {})])):
            with self.assertRaises(fetch_mod.FetchError):
                fetch_mod.fetch_aliases_html_fallback()


class ScoreTests(unittest.TestCase):
    def test_validate_ok(self):
        valid, issues = score_mod.validate_name("valkyra")
        self.assertTrue(valid)
        self.assertEqual(issues, [])

    def test_validate_uppercase_rejected(self):
        valid, issues = score_mod.validate_name("Aaron")
        self.assertFalse(valid)
        self.assertTrue(any(sev == "error" for sev, _t in issues))

    def test_validate_bad_character(self):
        valid, issues = score_mod.validate_name("aaron@x")
        self.assertFalse(valid)
        self.assertTrue(any("@" in text for _sev, text in issues))

    def test_validate_empty(self):
        valid, issues = score_mod.validate_name("")
        self.assertFalse(valid)

    def test_validate_too_long(self):
        valid, _issues = score_mod.validate_name("x" * 256)
        self.assertFalse(valid)

    def test_validate_255_is_valid(self):
        # Docs say 25 max; the chain accepts 255 (two live aliases).
        self.assertEqual(len(LONG_255_A), 255)
        valid, issues = score_mod.validate_name(LONG_255_A)
        self.assertTrue(valid)
        self.assertTrue(any(sev == "warning" for sev, _t in issues))

    def test_validate_short_warns_premium(self):
        valid, issues = score_mod.validate_name("zeus")
        self.assertTrue(valid)
        self.assertTrue(any("premium" in text.lower() or "short" in text.lower()
                            for _sev, text in issues))

    def test_validate_over_docs_max_warns(self):
        _valid, issues = score_mod.validate_name("x" * 30)
        self.assertTrue(any("255" in text for _sev, text in issues))

    def test_levenshtein(self):
        self.assertEqual(score_mod.levenshtein("", ""), 0)
        self.assertEqual(score_mod.levenshtein("aaron", "aaron"), 0)
        self.assertEqual(score_mod.levenshtein("aaron", "aron"), 1)
        self.assertEqual(score_mod.levenshtein("kitten", "sitting"), 3)
        self.assertEqual(score_mod.levenshtein("", "abc"), 3)

    def test_score_bounds(self):
        for name in ["a", "valkyra", "------", "x" * 255, "bitcoin"]:
            total, _bd = score_mod.score_alias(name, ["aaron"])
            self.assertGreaterEqual(total, 0)
            self.assertLessEqual(total, 100)

    def test_score_short_premium_gets_full_length(self):
        total, bd = score_mod.score_alias("zeus", [], wordlist=set())
        self.assertEqual(bd["length"], 30)

    def test_score_long_gets_min_length(self):
        _total, bd = score_mod.score_alias("x" * 255, [], wordlist=set())
        self.assertEqual(bd["length"], 2)

    def test_score_dictionary_word(self):
        total, bd = score_mod.score_alias(
            "grace", [], wordlist={"grace", "harbor"})
        self.assertEqual(bd["word"], 25)
        _total2, bd2 = score_mod.score_alias(
            "graceful", [], wordlist={"grace", "harbor"})
        self.assertEqual(bd2["word"], 12)

    def test_score_junk_all_digits(self):
        _total, bd = score_mod.score_alias("000000000000", [], wordlist=set())
        self.assertLessEqual(bd["junk"], 10)
        self.assertTrue(score_mod.is_junk("000000000000"))

    def test_score_junk_dashes(self):
        self.assertTrue(score_mod.is_junk("------"))
        _total, bd = score_mod.score_alias("------", [], wordlist=set())
        self.assertLessEqual(bd["junk"], 8)

    def test_score_confusable_distance_one(self):
        _total, bd = score_mod.score_alias("aarom", ["aaron", "zeus"],
                                           wordlist=set())
        self.assertEqual(bd["confusable"], 0)
        self.assertEqual(bd["closest"], "aaron")
        self.assertEqual(bd["closest_distance"], 1)

    def test_score_confusable_distance_two(self):
        _total, bd = score_mod.score_alias("aaromx", ["aaron"],
                                           wordlist=set())
        self.assertEqual(bd["confusable"], 7)

    def test_score_brand_collision(self):
        _total, bd = score_mod.score_alias("bitcoin", [], wordlist=set())
        self.assertEqual(bd["brand"], 0)
        _total2, bd2 = score_mod.score_alias("bitcoin-pay", [], wordlist=set())
        self.assertEqual(bd2["brand"], 0)

    def test_score_no_brand(self):
        _total, bd = score_mod.score_alias("valkyra", [], wordlist=set())
        self.assertEqual(bd["brand"], 10)

    def test_premium_list_all_short(self):
        self.assertEqual(len(PREMIUM_38), 38)
        for name in PREMIUM_38:
            self.assertLess(len(name), 6, name)

    def test_wordlist_loads(self):
        words = score_mod.load_wordlist()
        self.assertGreater(len(words), 100)
        self.assertIn("grace", words)
        self.assertNotIn("apple", words)  # apple lives in the brand list


class SnapshotTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.data_dir = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()

    def _snap(self, aliases):
        return {"fetched_at": "2026-12-07T09:00:00Z", "total": len(aliases),
                "premium": 0,
                "aliases": [compact_record(a) for a in aliases]}

    def test_compact_record_drops_null_fields(self):
        compact = compact_record(RECORD_AARON)
        self.assertEqual(sorted(compact.keys()), [
            "address", "alias", "comment", "enabled", "id", "matrix"])
        self.assertNotIn("block", compact)
        self.assertNotIn("transaction", compact)
        self.assertNotIn("tracking_key", compact)

    def test_diff_new_changed_removed(self):
        prev = self._snap([RECORD_AARON, RECORD_JUNK])
        curr = self._snap([
            dict(RECORD_AARON, comment="new comment"),
            dict(RECORD_AARON, id=9, alias="freshname"),
        ])
        diff = diff_snapshots(prev, curr)
        self.assertEqual([i["alias"] for i in diff["new"]], ["freshname"])
        self.assertEqual([i["alias"] for i in diff["changed"]], ["aaron"])
        self.assertEqual([i["alias"] for i in diff["removed"]], ["------"])

    def test_diff_ignores_record_id(self):
        # id is NOT a time order; same aliases, different ids: no diff.
        prev = self._snap([RECORD_AARON])
        curr = self._snap([dict(RECORD_AARON, id=891902)])
        diff = diff_snapshots(prev, curr)
        self.assertEqual(diff["new"], [])
        self.assertEqual(diff["changed"], [])
        self.assertEqual(diff["removed"], [])

    def test_diff_detects_address_change(self):
        prev = self._snap([RECORD_AARON])
        curr = self._snap([dict(RECORD_AARON, address="ZxNewAddress")])
        diff = diff_snapshots(prev, curr)
        self.assertEqual([i["alias"] for i in diff["changed"]], ["aaron"])

    def test_take_snapshot_writes_files(self):
        records = [dict(RECORD_AARON, id=i, alias="user%d" % i)
                   for i in range(40)]
        pages = {}

        def fake_count():
            return 40, 0

        def fake_page(offset, count=20, search="all", filter="all", base=None):
            return records[offset:offset + count], 40

        with mock.patch.object(fetch_mod, "get_aliases_count", fake_count), \
                mock.patch.object(fetch_mod, "get_aliases_page", fake_page):
            snapshot, diff = take_snapshot(self.data_dir)
        self.assertEqual(snapshot["total"], 40)
        self.assertEqual(len(snapshot["aliases"]), 40)
        self.assertIsNone(diff)  # first snapshot: baseline, no diff
        self.assertTrue(os.path.exists(
            os.path.join(self.data_dir, "snapshot.json")))
        entries = load_history(self.data_dir)
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0]["new_count"], 0)

    def test_take_snapshot_second_run_diffs(self):
        first = [dict(RECORD_AARON, id=i, alias="user%d" % i)
                 for i in range(40)]
        second = first + [dict(RECORD_AARON, id=99, alias="brandnew")]

        state = {"records": first}

        def fake_count():
            return len(state["records"]), 0

        def fake_page(offset, count=20, search="all", filter="all", base=None):
            return state["records"][offset:offset + count], len(state["records"])

        with mock.patch.object(fetch_mod, "get_aliases_count", fake_count), \
                mock.patch.object(fetch_mod, "get_aliases_page", fake_page):
            take_snapshot(self.data_dir)
            state["records"] = second
            _snap2, diff = take_snapshot(self.data_dir)
        self.assertEqual([i["alias"] for i in diff["new"]], ["brandnew"])
        entries = load_history(self.data_dir)
        self.assertEqual(len(entries), 2)
        self.assertEqual(entries[1]["new"], ["brandnew"])

    def test_take_snapshot_retries_failed_offsets_in_later_rounds(self):
        # The VM transport fails in correlated windows: a page can
        # fail a whole round and answer fine in the next one.
        import zano_alias_radar.snapshot as snap_mod
        records = [dict(RECORD_AARON, id=i, alias="user%d" % i)
                   for i in range(40)]
        attempts = {"20": 0}

        def fake_count():
            return 40, 0

        def fake_page(offset, count=20, search="all", filter="all", base=None):
            if offset == 20:
                attempts["20"] += 1
                if attempts["20"] == 1:
                    raise fetch_mod.FetchError("Remote end closed")
            return records[offset:offset + count], 40

        with mock.patch.object(fetch_mod, "get_aliases_count", fake_count), \
                mock.patch.object(fetch_mod, "get_aliases_page", fake_page), \
                mock.patch.object(snap_mod, "ROUND_PAUSE_S", 0), \
                mock.patch.object(snap_mod.time, "sleep"):
            snapshot, _diff = take_snapshot(self.data_dir)
        self.assertEqual(snapshot["total"], 40)
        self.assertEqual(len(snapshot["aliases"]), 40)
        self.assertEqual(attempts["20"], 2)

    def test_take_snapshot_gives_up_honestly_after_all_rounds(self):
        import zano_alias_radar.snapshot as snap_mod

        def fake_count():
            return 40, 0

        def fake_page(offset, count=20, search="all", filter="all", base=None):
            if offset == 20:
                raise fetch_mod.FetchError("Remote end closed")
            return [RECORD_AARON], 40

        with mock.patch.object(fetch_mod, "get_aliases_count", fake_count), \
                mock.patch.object(fetch_mod, "get_aliases_page", fake_page), \
                mock.patch.object(snap_mod, "ROUND_PAUSE_S", 0), \
                mock.patch.object(snap_mod.time, "sleep"):
            with self.assertRaises(SnapshotError) as ctx:
                take_snapshot(self.data_dir)
        self.assertIn("20", str(ctx.exception))
        self.assertIsNone(load_snapshot(self.data_dir))

    def test_take_snapshot_incomplete_raises_and_saves_nothing(self):
        def fake_count():
            return 40, 0

        def fake_page(offset, count=20, search="all", filter="all", base=None):
            return [RECORD_AARON], 40  # always 1 record: short

        with mock.patch.object(fetch_mod, "get_aliases_count", fake_count), \
                mock.patch.object(fetch_mod, "get_aliases_page", fake_page):
            with self.assertRaises(SnapshotError):
                take_snapshot(self.data_dir)
        self.assertIsNone(load_snapshot(self.data_dir))
        self.assertEqual(load_history(self.data_dir), [])

    def test_latest_diff_single_baseline(self):
        entries = [{"ts": "2026-12-07T09:00:00Z", "total": 10,
                    "new_count": 0, "changed_count": 0, "removed_count": 0,
                    "new": [], "changed": [], "removed": []}]
        path = os.path.join(self.data_dir, "history.jsonl")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(json.dumps(entries[0]) + "\n")
        diff, prev, latest = latest_diff(self.data_dir)
        self.assertIsNone(diff)
        self.assertIsNone(prev)
        self.assertEqual(latest["total"], 10)

    def test_latest_diff_none_without_history(self):
        diff, prev, latest = latest_diff(self.data_dir)
        self.assertIsNone(diff)
        self.assertIsNone(prev)
        self.assertIsNone(latest)


class ReportTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.data_dir = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()

    def _write_snapshot(self):
        aliases = [compact_record(dict(RECORD_AARON, id=i, alias=name))
                   for i, name in enumerate(
                       ["aaron", "zeus", "grace", "------", "valkyra"])]
        snapshot = {"fetched_at": "2026-12-07T09:00:00Z", "total": 5,
                    "premium": 2, "aliases": aliases}
        with open(os.path.join(self.data_dir, "snapshot.json"),
                  "w", encoding="utf-8") as handle:
            json.dump(snapshot, handle)
        return snapshot

    def test_report_without_snapshot_raises(self):
        with self.assertRaises(FileNotFoundError):
            write_report(self.data_dir)

    def test_report_contains_search_box_and_data(self):
        self._write_snapshot()
        path = write_report(self.data_dir)
        page = open(path, encoding="utf-8").read()
        self.assertIn('id="q"', page)
        self.assertIn("window.ALIAS_SNAPSHOT", page)
        self.assertIn('"alias": "aaron"', page)
        self.assertIn("Premium aliases", page)
        self.assertIn("Shortest aliases", page)
        self.assertIn("first seen in a snapshot", page)

    def test_report_escapes_html_in_comment(self):
        aliases = [compact_record(dict(
            RECORD_AARON, alias="evil",
            comment="<script>alert(1)</script>"))]
        snapshot = {"fetched_at": "2026-12-07T09:00:00Z", "total": 1,
                    "premium": 0, "aliases": aliases}
        with open(os.path.join(self.data_dir, "snapshot.json"),
                  "w", encoding="utf-8") as handle:
            json.dump(snapshot, handle)
        path = write_report(self.data_dir)
        page = open(path, encoding="utf-8").read()
        self.assertNotIn("<script>alert(1)</script>", page)
        self.assertIn("&lt;script&gt;", page)


class CliTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.data_dir = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()

    def _run(self, argv):
        with mock.patch.object(sys, "argv", ["alias"] + argv):
            with mock.patch.object(sys, "stdout", new_callable=io.StringIO) as out:
                code = cli_main()
        return code, out.getvalue()

    def test_check_taken(self):
        page = [dict(RECORD_AARON, alias="aaron")]
        with mock.patch.object(
                fetch_mod, "check_availability",
                return_value=("TAKEN", page[0], page, 1)):
            code, out = self._run(["--data-dir", self.data_dir,
                                   "check", "aaron"])
        self.assertEqual(code, 0)
        self.assertIn("verdict: TAKEN", out)
        self.assertIn("score:", out)

    def test_check_available(self):
        with mock.patch.object(
                fetch_mod, "check_availability",
                return_value=("AVAILABLE", None, [], 0)):
            code, out = self._run(["--data-dir", self.data_dir,
                                   "check", "valkyraqx7"])
        self.assertEqual(code, 0)
        self.assertIn("verdict: AVAILABLE", out)

    def test_check_invalid_charset_exits_1(self):
        code, out = self._run(["--data-dir", self.data_dir,
                               "check", "aaron@x"])
        self.assertEqual(code, 1)
        self.assertIn("ERROR", out)

    def test_check_api_dead_exits_1_degraded(self):
        with mock.patch.object(
                fetch_mod, "check_availability",
                side_effect=fetch_mod.FetchError("boom")):
            code, out = self._run(["--data-dir", self.data_dir,
                                   "check", "valkyra"])
        self.assertEqual(code, 1)
        self.assertIn("DEGRADED", out)

    def test_new_single_baseline_honest(self):
        path = os.path.join(self.data_dir, "history.jsonl")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(json.dumps({
                "ts": "2026-12-07T09:00:00Z", "total": 16594,
                "new_count": 0, "changed_count": 0, "removed_count": 0,
                "new": [], "changed": [], "removed": []}) + "\n")
        code, out = self._run(["--data-dir", self.data_dir, "new"])
        self.assertEqual(code, 0)
        self.assertIn("Baseline made today", out)

    def test_new_no_snapshot_exits_1(self):
        code, out = self._run(["--data-dir", self.data_dir, "new"])
        self.assertEqual(code, 1)
        self.assertIn("no snapshots yet", out)

    def test_history_no_data_exits_1(self):
        code, out = self._run(["--data-dir", self.data_dir, "history"])
        self.assertEqual(code, 1)

    def test_report_no_snapshot_exits_1(self):
        code, out = self._run(["--data-dir", self.data_dir, "report"])
        self.assertEqual(code, 1)


if __name__ == "__main__":
    unittest.main()
