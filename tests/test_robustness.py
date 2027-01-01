"""Source health, drift checks, list edits, the fetch retry and the kit copy (14 Nov 2026). Offline."""
from __future__ import annotations

import hashlib
import importlib.util
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
import urllib.error
from datetime import date
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "doctrine" / "kit" / "python"))
sys.path.insert(0, str(ROOT / "tests"))

from headwind import contract21, feed, fetch, health, sanctions, screening  # noqa: E402

spec = importlib.util.spec_from_file_location("headwind_cli", ROOT / "tools" / "headwind.py")
headwind_cli = importlib.util.module_from_spec(spec)
spec.loader.exec_module(headwind_cli)
from test_headwind import fake_getter  # noqa: E402


class TestHealth(unittest.TestCase):
    def test_states_follow_each_sources_own_rhythm(self):
        today = date(2026, 11, 16)                       # a Monday
        self.assertEqual(health._judge("ecb-eurofxref", date(2026, 11, 13), today), "fresh")   # Friday's rates
        self.assertEqual(health._judge("ecb-eurofxref", date(2026, 11, 10), today), "late")
        self.assertEqual(health._judge("ecb-eurofxref", date(2026, 11, 1), today), "stale")
        self.assertEqual(health._judge("fao-ffpi", health._month_end("2026-10"), today), "fresh")
        self.assertEqual(health._judge("fao-ffpi", health._month_end("2026-08"), today), "stale")
        self.assertEqual(health._judge("worldbank-wdi", None, today), "up")
        self.assertEqual(health._month_end("2026-12"), date(2026, 12, 31))

    def test_a_quiet_publisher_is_noted_not_failed(self):
        today = date(2026, 11, 30)
        eu = {"source_generated": "2026-10-23T17:05:43.888+02:00"}
        self.assertEqual(health.quiet_notes("eu-fsf", eu, today),
                         ["the publisher's file is dated 2026-10-23, 38 days ago"])
        self.assertEqual(health.quiet_notes("uk-sanctions-list", {"source_generated": "2026-11-12"}, today), [])
        ofac = {"baseline_set_at": "2026-11-01T00:00:00Z", "last_change_at": None}
        self.assertIn("no change seen since the baseline of 2026-11-01", health.quiet_notes("ofac-sdn", ofac, today)[0])
        ofac["last_change_at"] = "2026-11-25T00:00:00Z"
        self.assertEqual(health.quiet_notes("ofac-sdn", ofac, today), [])


class TestDrift(unittest.TestCase):
    def test_a_short_reading_fails_a_parsed_source_and_warns_on_a_moving_one(self):
        hist = {"fx": [29, 29, 29], "controls": [25, 24, 26]}
        fails, warns = health.drift("fx", {"fx": 10}, hist)
        self.assertEqual(len(fails), 1)
        self.assertIn("10 currencies against a usual 29", fails[0])
        self.assertEqual(health.drift("fx", {"fx": 28}, hist), ([], []))
        fails, warns = health.drift("controls", {"controls": 5}, hist)
        self.assertEqual(fails, [])                      # a window of rules moves on its own: a warning only
        self.assertEqual(warns[0][0], "us-federal-register")
        self.assertEqual(health.drift("fx", {"fx": 1}, {"fx": [29, 29]}), ([], []))   # too little history yet

    def test_history_keeps_the_last_ten(self):
        h = {}
        for n in range(15):
            h = health.remember(h, {"fx": n})
        self.assertEqual(h["fx"], list(range(5, 15)))

    def test_collect_keeps_the_last_good_copy_when_a_page_parses_short(self):
        tmp = Path(tempfile.mkdtemp())
        try:
            shutil.copytree(ROOT / "doctrine", tmp / "doctrine")
            shutil.copytree(ROOT / "site_src", tmp / "site_src")
            (tmp / "config").mkdir()
            shutil.copy(ROOT / "config" / "wfp_countries.json", tmp / "config" / "wfp_countries.json")
            first = headwind_cli.collect(tmp, getter=fake_getter)
            # Pretend the ECB file usually gave four times as many currencies.
            snap_path = tmp / "data" / "snapshot.json"
            snap = json.loads(snap_path.read_text(encoding="utf-8"))
            snap["drift_history"]["fx"] = [len(first["fx"]) * 4] * 3
            snap_path.write_text(json.dumps(snap), encoding="utf-8")
            again = headwind_cli.collect(tmp, getter=fake_getter)
            self.assertEqual(again["lanes"]["fx"]["status"], "failed")
            self.assertIn("usual", again["lanes"]["fx"]["error"])
            self.assertEqual(again["fx"], first["fx"])   # the last good copy, not the short reading
            self.assertEqual(again["health"]["ecb-eurofxref"]["state"], "failing")
            self.assertEqual(again["health"]["ecb-eurofxref"]["failures"], 1)
            self.assertEqual(again["health"]["ecb-eurofxref"]["last_ok"], first["generated_at"])
            self.assertEqual(again["drift_history"]["fx"], [len(first["fx"]) * 4] * 3)   # a failed reading is not kept
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class TestHealthInFeed(unittest.TestCase):
    def test_every_item_source_has_a_health_entry(self):
        tmp = Path(tempfile.mkdtemp())
        try:
            shutil.copytree(ROOT / "doctrine", tmp / "doctrine")
            shutil.copytree(ROOT / "site_src", tmp / "site_src")
            (tmp / "config").mkdir()
            shutil.copy(ROOT / "config" / "wfp_countries.json", tmp / "config" / "wfp_countries.json")
            snap = headwind_cli.collect(tmp, getter=fake_getter)
            h = snap["health"]
            self.assertEqual(set(h), set(health.LANE_OF))
            for key, e in h.items():
                self.assertIn(e["state"], ("fresh", "late", "stale", "up"), key)
                self.assertEqual(e["last_ok"], e["checked_at"])     # read on this run: the history log counts it
                self.assertEqual(e["failures"], 0)
            headwind_cli.build_site(tmp)
            doc = json.loads((tmp / "site" / "data" / "feed.geojson").read_text(encoding="utf-8"))
            self.assertEqual(doc["health"], contract21.published_health(h))     # date-only times as midnight UTC
            sources = {f["properties"]["sources"][0]["id"] for f in doc["features"]}
            self.assertTrue(sources <= set(h), sources - set(h))
            page = json.loads((tmp / "site" / "data" / "snapshot.json").read_text(encoding="utf-8"))
            self.assertEqual(page["health"], h)
            self.assertEqual(headwind_cli.check_all(tmp), [])

            def eu_down(url, timeout=60):
                if "webgate.ec.europa.eu" in url:
                    raise OSError("EU server down")
                return fake_getter(url, timeout)
            partial = headwind_cli.collect(tmp, getter=eu_down)
            self.assertEqual(partial["health"]["eu-fsf"]["state"], "failing")
            self.assertEqual(partial["health"]["ofac-sdn"]["failures"], 0)
            self.assertIn("EU server down", partial["health"]["eu-fsf"]["error"])
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class TestListEdits(unittest.TestCase):
    def test_a_sanctions_entry_that_stays_and_changes_is_reported(self):
        prev = {"1": ["entity", ["IRAN"]], "2": ["vessel", ["IRAN"], {"name": "OLD NAME", "imo": "9000001",
                                                                       "mmsi": None, "flag": "Panama",
                                                                       "vessel_type": "Crude Oil Tanker"}],
                "3": ["individual", ["SDGT"]]}
        new = {"1": ["entity", ["IRAN", "RUSSIA-EO14024"]], "2": ["vessel", ["IRAN"], {"name": "NEW NAME",
                                                                                         "imo": "9000001", "mmsi": None,
                                                                                         "flag": "Cameroon",
                                                                                         "vessel_type": "Crude Oil Tanker"}],
               "3": ["individual", ["SDGT"]]}
        d = sanctions.delta("ofac-sdn", prev, new, "2026-11-15T00:00:00Z", "2026-11-14T00:00:00Z")
        self.assertEqual((d["added"], d["removed"], d["changed"]), (0, 0, 1))
        self.assertEqual(d["programs_gained"], {"RUSSIA-EO14024": 1})
        self.assertEqual(d["vessels_changed"][0]["changed"], {"name": ["OLD NAME", "NEW NAME"],
                                                              "flag": ["Panama", "Cameroon"]})
        self.assertIn("RU", d["countries"])
        self.assertIsNone(sanctions.delta("ofac-sdn", new, new, "2026-11-15T00:00:00Z", None))
        f = feed.list_features({"generated_at": "2026-11-15T00:00:00Z", "sanctions": [d], "lanes": {}})[0]
        p = f["properties"]
        self.assertIn("1 changed", p["title"])
        self.assertIn("programs gained, RUSSIA-EO14024 1", p["summary"])
        self.assertIn("NEW NAME (IMO 9000001): name OLD NAME to NEW NAME, flag Panama to Cameroon", p["summary"])
        self.assertEqual((p["measures"]["changed"], p["measures"]["vessels_changed"]), (1, 1))

    def test_a_screening_entry_under_a_new_id_is_one_entry(self):
        key = screening.name_key("Acme  Trading, Ltd.")
        self.assertEqual(key, screening.name_key("ACME TRADING LTD"))
        prev = {"old": ["entity", ["EAR"], ["CN"], key], "gone": ["entity", [], ["RU"], screening.name_key("Other")]}
        lst = {"name": "Entity List", "publisher": "US BIS", "url": "u",
               "index": {"new": ["entity", ["EAR"], ["HK"], key], "fresh": ["entity", [], ["IR"], screening.name_key("X")]}}
        d = screening.delta("EL", lst, prev, "2026-11-15T00:00:00Z", None)
        self.assertEqual((d["added"], d["removed"], d["rekeyed"], d["changed"]), (1, 1, 1, 1))   # moved CN to HK
        self.assertEqual(d["added_by_country"], {"IR": 1})
        f = feed.list_features({"generated_at": "2026-11-15T00:00:00Z", "screening": [d], "lanes": {}})[0]
        self.assertIn("came back under a new id", f["properties"]["summary"])
        # An index written before name keys were kept still compares: no pairing, no false edits.
        old_format = {"a": ["entity", ["EAR"], ["CN"]]}
        same = {"name": "Entity List", "publisher": "US BIS", "url": "u", "index": {"a": ["entity", ["EAR"], ["CN"], key]}}
        self.assertIsNone(screening.delta("EL", same, old_format, "2026-11-15T00:00:00Z", None))


FIX = ROOT / "tests" / "fixtures"


class TestUkShips(unittest.TestCase):
    """Cut from the UK Sanctions List as published on 1 Oct and 12 Nov 2026 (Wayback copies), checked against
    FCDO's Russia notices of 2 Oct, 8 Oct and 12 Nov 2026."""

    def read(self, day):
        return sanctions.parse_uk_xml((FIX / f"uk_ships_{day}.xml").read_bytes())[1]

    def test_names_come_out_of_fcdos_imo_forms(self):
        idx = self.read("2026-11-12")
        names = {k: (v[2]["name"], v[2]["imo"], v[2].get("name_is_alias", False)) for k, v in idx.items()}
        self.assertEqual(names, {
            "DPR0075": ("Petrel 8", "9562233", False),             # a plain primary name, kept as printed
            "RUS3751": ("GALLE ENERGY", "9344411", False),         # IMO 9344411 ("GALLE ENERGY")
            "RUS3752": ("BEBEK-E", "7808401", False),              # IMO 7808401 (BEBEK-E)
            "RUS3775": ("BELLARIS", "9332614", False),             # IMO 9332614 ("BELLARIS")
            "RUS3805": ("PERLE", "9630028", True),                 # IMO9630028, alias PERLE
            "RUS3810": ("YVIKA", "9252967", True)})                # IMO 9252967, alias YVIKA
        self.assertEqual(sanctions.uk_ship_name("IMO 9000001 (“CURLY”)", []), ("CURLY", False))
        self.assertEqual(sanctions.uk_ship_name("IMO 9000001", ["IMO9000001", "REAL NAME"]), ("REAL NAME", True))
        self.assertEqual(sanctions.uk_ship_name("IMO 9000001", []), (None, False))

    def test_a_ship_remade_under_a_new_id_is_one_entry(self):
        old, new = self.read("2026-10-01"), self.read("2026-11-12")
        d = sanctions.delta("uk-sanctions", old, new, "2026-11-13T00:00:00Z", "2026-10-01T15:38:55Z")
        self.assertEqual((d["added"], d["removed"], d["rekeyed"], d["changed"]), (3, 0, 2, 0))
        self.assertEqual([(v["name"], v["old_id"], v["list_id"]) for v in d["vessels_rekeyed"]],
                         [("BEBEK-E", "RUS3739", "RUS3752"), ("GALLE ENERGY", "RUS3747", "RUS3751")])
        self.assertEqual([v["name"] for v in d["vessels_added"]], ["BELLARIS", "PERLE", "YVIKA"])
        self.assertEqual((d["vessels_removed"], d["vessels_changed"]), ([], []))    # quotes differ; the name does not
        p = feed.list_features({"generated_at": "2026-11-13T00:00:00Z", "sanctions": [d], "lanes": {}})[0]["properties"]
        self.assertEqual(p["title"], "UK Sanctions List: 3 added, 0 removed, 2 under a new id")
        self.assertIn("BEBEK-E (IMO 7808401, RUS3739 to RUS3752)", p["summary"])
        self.assertIn("PERLE (alias, IMO 9630028, flag Oman)", p["summary"])
        self.assertEqual(p["measures"]["rekeyed"], 2)
        # A ship that goes under one regime and comes under another keeps its IMO: one entry, programs moved.
        moved = {k: [v[0], ["Iran"], *v[2:]] if k == "RUS3752" else v for k, v in new.items()}
        d = sanctions.delta("uk-sanctions", old, moved, "2026-11-13T00:00:00Z", None)
        self.assertEqual((d["rekeyed"], d["changed"], d["programs_gained"], d["programs_lost"]),
                         (2, 1, {"Iran": 1}, {"Russia": 1}))

    def test_a_reading_kept_in_the_old_form_is_not_reported_as_renamed(self):
        tmp = Path(tempfile.mkdtemp())
        try:
            raw = tmp / "data" / "raw"
            state = tmp / "data" / "state" / "sanctions_index.json"
            state.parent.mkdir(parents=True)
            idx = sanctions.parse_uk_xml((FIX / "uk_sanctions.xml").read_bytes())[1]
            ship = next(k for k, v in idx.items() if v[0] == "vessel")
            idx[ship][2]["name"] = "IMO 9000001 (OLD FORM)"
            state.write_text(json.dumps({"uk-sanctions": {"checked_at": "2026-11-14T00:00:00Z",
                                                          "baseline_set_at": "2026-11-14T00:00:00Z",
                                                          "index": idx}}), encoding="utf-8")
            out, _ = headwind_cli._lane_sanctions(raw, {}, fake_getter)
            self.assertEqual(out["sanctions"], [])                  # an older form: vessel details not compared
            kept = json.loads(state.read_text(encoding="utf-8"))["uk-sanctions"]
            self.assertEqual(kept["vessel_format"], sanctions.VESSEL_FORMAT["uk-sanctions"])
            kept["index"][ship][2]["name"] = "A REAL OLD NAME"      # same form now: a rename is reported
            state.write_text(json.dumps({"uk-sanctions": kept}), encoding="utf-8")
            out, _ = headwind_cli._lane_sanctions(raw, {}, fake_getter)
            uk = [d for d in out["sanctions"] if d["list"] == "uk-sanctions"]
            self.assertEqual([v["changed"]["name"][0] for v in uk[0]["vessels_changed"]], ["A REAL OLD NAME"])
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class TestListHeldOnFileChange(unittest.TestCase):
    """A publisher that issues its ids anew or renames a field does not turn into a list change: the size checks
    pass on such a file, every entry would read as removed and added, or as changed to "unknown" or "none stated",
    and the false reading would become the baseline."""

    AT = "2026-12-09T00:00:00Z"

    def _uk(self, edit=lambda s: s):
        return sanctions.parse_uk_xml(edit((FIX / "uk_sanctions.xml").read_text(encoding="utf-8")).encode("utf-8"))[1]

    def test_new_ids_or_a_renamed_field_hold_the_list(self):
        old = self._uk()
        cases = {
            "every id issued anew": lambda s: s.replace("<UniqueID>", "<UniqueID>X"),
            "the regime field renamed": lambda s: s.replace("RegimeName>", "Regime>"),
            "the type field renamed": lambda s: s.replace("IndividualEntityShip>", "EntityType>"),
        }
        for what, edit in cases.items():
            new = self._uk(edit)
            self.assertEqual(len(new), len(old), what)                      # the size checks see nothing
            sanctions.check_size("uk-sanctions", new, old)
            d = sanctions.delta("uk-sanctions", old, new, self.AT, None)
            with self.assertRaises(ValueError, msg=what) as held:
                sanctions.check_turnover("uk-sanctions", old, new, d)
            self.assertIn("held as a change in the file", str(held.exception))

    def test_an_ordinary_change_is_not_held(self):
        old = self._uk()
        sanctions.check_turnover("uk-sanctions", old, old, None)                # nothing changed
        new = dict(list(old.items())[1:])                                       # one entry of nine removed
        d = sanctions.delta("uk-sanctions", old, new, self.AT, None)
        sanctions.check_turnover("uk-sanctions", old, new, d)
        self.assertEqual(d["removed"], 1)
        sanctions.check_turnover("uk-sanctions", {}, old, None)                 # a first reading has nothing to turn over

    def _grown(self, kept, removed, added):
        old = {f"a{i}": ["entity", ["Russia"]] for i in range(kept + removed)}
        new = {**{k: v for k, v in list(old.items())[removed:]}, **{f"b{i}": ["entity", ["Russia"]] for i in range(added)}}
        return old, new, sanctions.delta("eu-fsf", old, new, self.AT, None)

    def test_a_large_round_is_not_held_and_new_entry_ids_are(self):
        # The EU's on 16 Dec 2026, to scale: 1,569 added and 3 removed of 6,443.
        for kept, removed, added in ((6440, 3, 1569), (1000, 0, 450)):
            sanctions.check_turnover("eu-fsf", *self._grown(kept, removed, added))
        for kept, removed, added, words in ((1000, 0, 501, "more entries than"), (800, 200, 200, "read as replaced"),
                                            (600, 400, 0, "read as replaced, removed"), (840, 160, 500, "read as replaced")):
            with self.assertRaises(ValueError) as held:
                sanctions.check_turnover("eu-fsf", *self._grown(kept, removed, added))
            self.assertIn(words, str(held.exception))
            self.assertIn("held as a change in the file", str(held.exception))

    def test_entries_losing_their_type_hold_the_list_below_the_turnover_limit(self):
        old = {str(i): ["entity", ["Russia"]] for i in range(100)}
        new = {k: (["unknown", v[1]] if int(k) < 10 else v) for k, v in old.items()}    # a new type word, 10 entries
        d = sanctions.delta("ofac-sdn", old, new, self.AT, None)
        self.assertLess(d["changed"], len(old) * sanctions.TURNOVER_LIMIT)
        with self.assertRaises(ValueError) as held:
            sanctions.check_turnover("ofac-sdn", old, new, d)
        self.assertIn("no type", str(held.exception))

    def test_the_lane_keeps_the_reading_before_and_a_release_by_hand_sets_a_new_baseline(self):
        tmp = Path(tempfile.mkdtemp())
        try:
            raw = tmp / "data" / "raw"
            state = tmp / "data" / "state" / "sanctions_index.json"
            state.parent.mkdir(parents=True)
            before = {"X" + k: v for k, v in self._uk().items()}             # the reading before, under other ids
            kept = {"uk-sanctions": {"checked_at": "2026-12-08T00:00:00Z", "baseline_set_at": "2026-11-14T00:00:00Z",
                                     "vessel_format": sanctions.VESSEL_FORMAT["uk-sanctions"], "index": before}}
            state.write_text(json.dumps(kept), encoding="utf-8")
            prev = {"sanctions_lists": [{"id": "uk-sanctions", "total": len(before)}]}
            out, _ = headwind_cli._lane_sanctions(raw, prev, fake_getter)
            self.assertEqual([d for d in out["sanctions"] if d["list"] == "uk-sanctions"], [])
            row = next(l for l in out["sanctions_lists"] if l["id"] == "uk-sanctions")
            self.assertIn("held as a change in the file", row["error"])
            now = json.loads(state.read_text(encoding="utf-8"))["uk-sanctions"]
            self.assertEqual((now["index"].keys(), now["checked_at"]), (before.keys(), "2026-12-08T00:00:00Z"))
            self.assertIn("ofac-sdn", json.loads(state.read_text(encoding="utf-8")))     # the other lists were read
            state.write_text(json.dumps(kept), encoding="utf-8")
            with mock.patch.dict("os.environ", {"HEADWIND_REBASELINE": "uk-sanctions"}):
                out, _ = headwind_cli._lane_sanctions(raw, prev, fake_getter)
            self.assertEqual([d for d in out["sanctions"] if d["list"] == "uk-sanctions"], [])
            row = next(l for l in out["sanctions_lists"] if l["id"] == "uk-sanctions")
            self.assertNotIn("error", row)
            now = json.loads(state.read_text(encoding="utf-8"))["uk-sanctions"]
            self.assertEqual(now["index"].keys(), self._uk().keys())
            self.assertNotEqual(now["baseline_set_at"], "2026-11-14T00:00:00Z")
            with mock.patch.dict("os.environ", {"HEADWIND_REBASELINE": "uk-sanction"}):
                with self.assertRaises(ValueError):                           # a misspelt list is an error, not a no-op
                    headwind_cli._lane_sanctions(raw, prev, fake_getter)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


def _lst(index):
    return {"name": "Entity List", "publisher": "BIS", "url": "https://example.test/", "index": index}


class TestScreeningListHeldOnFileChange(unittest.TestCase):
    """The screening lists are held as the sanctions lists are: a trade.gov file that issues ids anew or drops a
    field reads as every entry changed, and that is not a change in the list."""

    NOW, LATER = "2026-12-16T15:00:00Z", "2026-12-17T15:00:00Z"

    def setUp(self):
        for name, val in (("TURNOVER_FLOOR", 2),):                  # the fixture's lists hold four entries each
            patcher = mock.patch.object(screening, name, val)
            patcher.start()
            self.addCleanup(patcher.stop)

    def _lists(self):
        return screening.parse((FIX / "trade_gov_csl.json").read_bytes())

    def test_new_ids_hold_the_list_and_the_others_go_on(self):
        _, _, state = screening.compare(self._lists(), {}, self.NOW)
        new = self._lists()
        new["EL"]["index"] = {"X" + k: v for k, v in new["EL"]["index"].items()}      # every id issued anew
        deltas, rows, state2 = screening.compare(new, state, self.LATER)
        self.assertEqual([d for d in deltas if d["list"] == "EL"], [])
        row = next(r for r in rows if r["id"] == "EL")
        self.assertIn("held as a change in the file", row["error"])
        self.assertEqual(row["checked_at"], self.NOW)
        self.assertEqual(state2["lists"]["EL"]["index"].keys(), state["lists"]["EL"]["index"].keys())
        self.assertTrue(all("error" not in r for r in rows if r["id"] != "EL"))

    def test_entries_losing_their_type_or_program_hold_the_list_below_the_turnover_limit(self):
        with mock.patch.object(screening, "TURNOVER_FLOOR", 10):
            old = {str(i): ["entity", ["Export Administration Regulations"], ["CN"]] for i in range(100)}
            for what, edit in (("no type", lambda v: ["not stated", v[1], v[2]]), ("no program", lambda v: [v[0], [], v[2]])):
                new = {k: (edit(v) if int(k) < 12 else v) for k, v in old.items()}      # 12 entries, a new field
                d = screening.delta("EL", _lst(new), old, self.LATER, None)
                self.assertLess(d["changed"], len(old) * screening.TURNOVER_LIMIT)
                with self.assertRaises(ValueError, msg=what) as held:
                    screening.check_turnover("EL", old, new, d)
                self.assertIn(what, str(held.exception))

    def test_an_ordinary_change_and_a_small_list_are_not_held(self):
        old = {str(i): ["entity", ["P"], ["CN"]] for i in range(105)}                    # the size of the ACN
        new = {**{k: v for k, v in old.items() if int(k) >= 6}, **{"n1": ["entity", ["P"], ["RU"]]}}   # 7 of 105
        with mock.patch.object(screening, "TURNOVER_FLOOR", 10):
            screening.check_turnover("ACN", old, new, screening.delta("ACN", _lst(new), old, self.LATER, None))
            tiny_old = {str(i): ["entity", ["P"], ["CN"]] for i in range(4)}
            tiny_new = {"x" + k: v for k, v in tiny_old.items()}                          # all re-issued, under the floor
            screening.check_turnover("X", tiny_old, tiny_new,
                                     screening.delta("X", _lst(tiny_new), tiny_old, self.LATER, None))
            screening.check_turnover("X", {}, old, None)                                  # a first reading

    def test_the_lane_keeps_the_reading_before_and_a_release_by_hand_sets_a_new_baseline(self):
        tmp = Path(tempfile.mkdtemp())
        try:
            raw = tmp / "data" / "raw"
            state_path = tmp / "data" / "state" / "screening_index.json"
            state_path.parent.mkdir(parents=True)
            _, rows, state = screening.compare(self._lists(), {}, self.NOW)
            for entry in state["lists"].values():                                          # the file now reads as new ids
                entry["index"] = {"X" + k: v for k, v in entry["index"].items()}
            kept = json.dumps(state)
            state_path.write_text(kept, encoding="utf-8")
            prev = {"screening_lists": rows}
            out, _ = headwind_cli._lane_screening(raw, prev, fake_getter)
            self.assertEqual(out["screening"], [])
            held = [r for r in out["screening_lists"] if r.get("error")]
            self.assertTrue(held)
            self.assertTrue(all("held as a change in the file" in r["error"] for r in held))
            self.assertEqual(state_path.read_text(encoding="utf-8").count('"X'), kept.count('"X'))
            with mock.patch.dict("os.environ", {"HEADWIND_REBASELINE": "EL"}):
                out, _ = headwind_cli._lane_screening(raw, prev, fake_getter)
            self.assertEqual([d for d in out["screening"] if d["list"] == "EL"], [])
            el = next(r for r in out["screening_lists"] if r["id"] == "EL")
            self.assertNotIn("error", el)
            self.assertEqual(el["baseline_set_at"], json.loads(state_path.read_text(encoding="utf-8"))["lists"]["EL"]["baseline_set_at"])
            self.assertTrue(any(r.get("error") for r in out["screening_lists"] if r["id"] != "EL"))   # only EL was released
            with mock.patch.dict("os.environ", {"HEADWIND_REBASELINE": "EL-"}):
                with self.assertRaises(ValueError):                                        # a misspelt list is an error
                    headwind_cli._lane_screening(raw, prev, fake_getter)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class TestRetry(unittest.TestCase):
    def test_a_timeout_is_tried_once_more_and_a_refusal_is_not(self):
        class Resp:
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def read(self, n=-1):        # the reply is read in pieces: one piece, then the end
                self.sent = getattr(self, "sent", 0) + 1
                return b"ok" if self.sent == 1 else b""
        calls = []

        def flaky(req, timeout):
            calls.append(1)
            if len(calls) == 1:
                raise TimeoutError("The read operation timed out")
            return Resp()
        with mock.patch("urllib.request.urlopen", flaky):
            self.assertEqual(fetch.get("https://example.test/x", wait=0), b"ok")
        self.assertEqual(len(calls), 2)

        calls.clear()

        def refused(req, timeout):
            calls.append(1)
            raise urllib.error.HTTPError(req.full_url, 403, "Forbidden", {}, None)
        with mock.patch("urllib.request.urlopen", refused):
            with self.assertRaises(urllib.error.HTTPError):
                fetch.get("https://example.test/x", wait=0)
        self.assertEqual(len(calls), 1)


class TestWfpCache(unittest.TestCase):
    """A WFP file HDX has not changed is not read again, unless the kept reading predates a rule the lane now
    applies (18 Nov 2026: Sudan's 15 Nov file kept its pre-headwind-1.10 reading, with no rank and run rules)."""

    def _run(self, cached):
        from headwind import food
        res = food.hdx_resources(json.loads((FIX / "hdx.json").read_text(encoding="utf-8")))["SDN"]
        prev = {"local_food": [dict(cached, country="SD", iso3="SDN", dataset="d",
                                    hdx_last_modified=res["last_modified"])]}
        asked = []

        def getter(url, timeout):
            asked.append(url)
            return fake_getter(url, timeout)
        with mock.patch.object(headwind_cli, "_watched", lambda: {"SD": "SDN"}):
            out, _ = headwind_cli._lane_wfp(None, prev, getter)
        return out["local_food"][0], [u for u in asked if "wfp_food_prices_sdn" in u]

    def test_a_reading_from_before_the_rank_and_run_rules_is_read_again(self):
        old = {"period": "2026-10", "median_change_pct": 55.9, "series": 153, "markets": 19, "share_rising": 0.89,
               "z": 2.78, "baseline_n": 60, "flag_rate": 0.0, "months_old": 1, "stale": False, "anomaly": False,
               "market_fx": None}
        got, fetched = self._run(old)
        self.assertEqual(len(fetched), 1)
        self.assertIn("rules", got)
        self.assertIn("rise_run", got)

    def test_a_current_reading_is_kept(self):
        kept = {"period": "2026-10", "median_change_pct": 1.0, "series": 3, "markets": 1, "share_rising": 0.5,
                "z": 0.1, "baseline_n": 60, "flag_rate": 0.0, "months_old": 1, "stale": False, "anomaly": False,
                "rules": [], "rise_run": 0, "rank_share_above": 0.5, "run_counts": "level", "fao_ifpa": None, "markets_count": "series",
                "market_fx": None}
        got, fetched = self._run(kept)
        self.assertEqual((fetched, got["median_change_pct"]), ([], 1.0))

    def test_a_reading_from_before_the_fao_indicator_is_read_again(self):
        old = {"period": "2026-10", "median_change_pct": 1.0, "series": 3, "markets": 1, "share_rising": 0.5,
               "z": 0.1, "baseline_n": 60, "flag_rate": 0.0, "months_old": 1, "stale": False, "anomaly": False,
               "rules": [], "rise_run": 0, "rank_share_above": 0.5, "run_counts": "level", "market_fx": None}
        got, fetched = self._run(old)
        self.assertEqual(len(fetched), 1)
        self.assertIn("fao_ifpa", got)

    def test_a_reading_whose_run_was_counted_over_the_changes_is_read_again(self):
        old = {"period": "2026-10", "median_change_pct": 1.0, "series": 3, "markets": 1, "share_rising": 0.5,
               "z": 0.1, "baseline_n": 60, "flag_rate": 0.0, "months_old": 1, "stale": False, "anomaly": True,
               "rules": ["run"], "rise_run": 7, "rank_share_above": 0.5, "market_fx": None}
        got, fetched = self._run(old)
        self.assertEqual((len(fetched), got["run_counts"]), (1, "level"))

    def test_a_lane_out_of_time_does_not_go_on_to_the_next_country(self):
        def out_of_time(url, timeout):
            if "wfp_food_prices_sdn" in url:
                raise fetch.LaneTimeout("the lane ran past its time limit")
            return fake_getter(url, timeout)
        with mock.patch.object(headwind_cli, "_watched", lambda: {"SD": "SDN"}):
            with self.assertRaises(fetch.LaneTimeout):       # not "fetch failed" on one country and an ok lane
                headwind_cli._lane_wfp(None, {}, out_of_time)


class TestLaneTimeLimit(unittest.TestCase):
    """A collection cannot sit in one download until the job is cancelled (5 Dec 2026, two runs lost): each lane
    has a wall-clock limit, a lane past it fails and keeps its last good copy, and every lane's start and end are
    reported as they happen."""

    class Drip:
        """A reply that sends ten bytes every 30 seconds, for as long as it is read: no single wait times out."""

        def __init__(self, clock, pieces=1000):
            self.clock, self.left = clock, pieces

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self, n=-1):
            if not self.left:
                return b""
            self.left -= 1
            self.clock[0] += 30
            return b"0123456789"

    def test_a_download_that_drips_ends_at_the_lanes_limit(self):
        clock, calls = [1000.0], []

        def urlopen(req, timeout=None):
            calls.append(timeout)
            return self.Drip(clock)
        with mock.patch("urllib.request.urlopen", urlopen), mock.patch("time.monotonic", lambda: clock[0]):
            with fetch.time_limit(100):
                with self.assertRaises(fetch.LaneTimeout):
                    fetch.get("https://example.test/slow", wait=0)
            self.assertEqual(len(calls), 1)                  # out of time is not a passing failure: no second try
            self.assertLessEqual(clock[0] - 1000.0, 130)     # one piece past the limit at most
            self.assertIsNone(fetch.time_left())             # the limit ends with its block

    def test_a_whole_reply_is_returned_in_one_piece_and_no_fetch_starts_after_the_limit(self):
        clock, asked = [0.0], []
        with mock.patch("urllib.request.urlopen", lambda req, timeout=None: self.Drip(clock, pieces=3)), \
                mock.patch("time.monotonic", lambda: clock[0]):
            with fetch.time_limit(300):
                self.assertEqual(fetch.get("https://example.test/x", wait=0), b"0123456789" * 3)
            self.assertEqual(fetch.get("https://example.test/x", wait=0), b"0123456789" * 3)   # no limit set
            with fetch.time_limit(0):
                with self.assertRaises(fetch.LaneTimeout):
                    fetch.fetch("s", "https://example.test/x", None, "txt",
                                getter=lambda url, timeout: asked.append(url) or b"")
        self.assertEqual(asked, [])

    def test_a_lane_past_its_limit_fails_alone_and_keeps_its_last_good_copy(self):
        tmp = Path(tempfile.mkdtemp())
        try:
            shutil.copytree(ROOT / "doctrine", tmp / "doctrine")
            (tmp / "config").mkdir()
            shutil.copy(ROOT / "config" / "wfp_countries.json", tmp / "config" / "wfp_countries.json")
            first = headwind_cli.collect(tmp, getter=fake_getter, only=["fx", "fao"])
            self.assertTrue(first["fx"])

            def fx_out_of_time(raw_dir, prev, getter):
                with self.assertRaises(fetch.LaneTimeout):   # what the lane's next fetch does once its time is up
                    with fetch.time_limit(0):
                        fetch.fetch("ecb-eurofxref", "https://example.test/x", None, "xml", getter=getter)
                raise fetch.LaneTimeout("the lane ran past its time limit")
            said = []
            with mock.patch.dict(headwind_cli.LANES, {"fx": fx_out_of_time}):
                again = headwind_cli.collect(tmp, getter=fake_getter, only=["fx", "fao"], progress=said.append)
            lane = again["lanes"]["fx"]
            self.assertEqual((lane["status"], lane["from_previous"]), ("failed", True))
            self.assertIn("time limit", lane["error"])
            self.assertEqual(again["fx"], first["fx"])                       # the last good copy, not an empty lane
            self.assertEqual(again["lanes"]["fao"]["status"], "ok")          # the lanes after it still run
            self.assertEqual(said[0], "fx: started")
            self.assertRegex(said[1], r"^fx: failed after \d+\.\d s$")
            self.assertRegex(said[-1], r"^fao: ok after \d+\.\d s$")
            with mock.patch.object(headwind_cli, "COLLECT_LIMIT", 0):        # the whole collection's time is used up
                late = headwind_cli.collect(tmp, getter=fake_getter, only=["fx", "fao"])
            self.assertEqual([late["lanes"][k]["status"] for k in ("fx", "fao")], ["failed", "failed"])
            self.assertEqual(late["fx"], first["fx"])
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class TestKitCopy(unittest.TestCase):
    def test_nothing_inside_doctrine_kit_was_edited(self):
        kit = ROOT / "doctrine" / "kit"
        # CRLF read as LF, as the kit's sync.py hashes, so a Windows checkout matches.
        recorded = json.loads((kit / "KIT.json").read_text(encoding="utf-8"))["files"]
        edited = [f for f, sha in recorded.items()
                  if hashlib.sha256((kit / f).read_bytes().replace(b"\r\n", b"\n")).hexdigest() != sha]
        self.assertEqual(edited, [], "edit the kit repo (tic-doctrine) and sync, not doctrine/kit/")

    @unittest.skipUnless((ROOT.parent / "tic-doctrine" / "tools" / "sync.py").exists(),
                         "the kit repo is not beside this checkout (a runner): the edit check above still runs")
    def test_the_kit_copy_is_current(self):
        r = subprocess.run([sys.executable, str(ROOT.parent / "tic-doctrine" / "tools" / "sync.py"), str(ROOT),
                            "--check"], capture_output=True, text=True)
        self.assertIn("kit copy OK", r.stdout, r.stdout + r.stderr)


if __name__ == "__main__":
    unittest.main()
