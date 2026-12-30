"""Published figures that an independent rebuild from the same sources found wrong (29 Dec 2026), one class each."""
from __future__ import annotations

import importlib.util
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from headwind import food, sanctions  # noqa: E402

_spec = importlib.util.spec_from_file_location("headwind_cli_recomputed", ROOT / "tools" / "headwind.py")
cli = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(cli)

HEAD = "date,market_id,market,commodity_id,commodity,unit,pricetype,currency,price,priceflag"


class MarketsBehindAFoodReading(unittest.TestCase):
    """The count is of the markets whose prices make the reading, not of every market the file ever held."""
    @staticmethod
    def rows(market, months, price=100.0, foods=5):
        return [f"{m}-15,{market},M{market},{f},Food {f},KG,Retail,SDG,{price + i},actual"
                for i, m in enumerate(months) for f in range(foods)]

    def test_only_markets_priced_in_both_months_count(self):
        months = [f"{y}-{m:02d}" for y in (2024, 2025, 2026) for m in range(1, 13)][:35]     # to 2026-11
        rows = [HEAD, *self.rows(1, months), *self.rows(2, months),
                *self.rows(3, months[:12]),              # stopped reporting in 2024
                *self.rows(4, months[-1:]),              # priced in the latest month only
                *self.rows(5, months[-4:-3])]            # priced three months ago only
        w = food.measure_wfp("\n".join(rows) + "\n", "2026-11")
        self.assertEqual((w["period"], w["series"], w["markets"]), ("2026-11", 10, 2))


    def test_a_reading_kept_from_before_is_made_again_once(self):
        """The collector keeps a country's reading while its file on HDX stays the same."""
        iso, url = "SDN", "https://data.humdata.org/dataset/x/resource/y/download/wfp_food_prices_sdn.csv"
        months = [f"{y}-{m:02d}" for y in (2024, 2025, 2026) for m in range(1, 13)][:35]
        csv = "\n".join([HEAD, *self.rows(1, months), *self.rows(3, months[:12])]) + "\n"
        read = []

        def fake(source, address, *a, **k):
            read.append(source)
            return (b"{}" if source == "hdx-wfp-index" else csv.encode()), {}

        with mock.patch.object(cli, "_watched", return_value={"SD": iso}), mock.patch.object(cli.fetch, "fetch", fake), \
                mock.patch.object(food, "hdx_resources", return_value={iso: {"url": url, "last_modified": "2026-12-01", "dataset": "d"}}):
            first = cli._lane_wfp(None, {}, None)[0]["local_food"]  # noqa: SLF001
            self.assertEqual(first[0]["markets"], 1)
            old = [{**{k: v for k, v in first[0].items() if k != "markets_count"}, "markets": 2}]
            read.clear()
            again = cli._lane_wfp(None, {"local_food": old}, None)[0]["local_food"]  # noqa: SLF001
            self.assertEqual((again[0]["markets"], len(read)), (1, 2))
            read.clear()
            cli._lane_wfp(None, {"local_food": again}, None)  # noqa: SLF001
            self.assertEqual(len(read), 1, "an unchanged file is not read again")


def record(item, last="", given="", entity="", country="Myanmar / Myanmar"):
    return (f"<record><Country-Pays>{country}</Country-Pays><Schedule-Annexe>Part 2</Schedule-Annexe>"
            f"<Item-NumeroDarticle>{item}</Item-NumeroDarticle><LastName-NomDeFamille>{last}</LastName-NomDeFamille>"
            f"<GivenName-Prenom>{given}</GivenName-Prenom><EntityOrShip-EntiteOuNavire>{entity}</EntityOrShip-EntiteOuNavire>"
            "<DateOfListing-DateDinscription>2023-10-27</DateOfListing-DateDinscription></record>")


def parse(*records):
    return sanctions.parse_canada_xml(("<data-set>" + "".join(records) + "</data-set>").encode())[1]


class PeopleWithABlankLastName(unittest.TestCase):
    """Eight people on Canada's list have a single space as the last name and were counted as entities."""
    PERSON = record(98, last=" ", given="Test Person")

    def test_the_given_name_makes_a_person(self):
        [e] = parse(self.PERSON).values()
        self.assertEqual((e[0], e[2]["name"]), ("individual", "Test Person"))

    def test_the_others_read_as_before(self):
        kinds = [e[0] for e in parse(record(1, "Last", "Given"), record(2, "", "Given"), record(3, entity="Company"),
                                     record(4, "Last", "Given", "Company"), record(5, " ", " ")).values()]
        self.assertEqual(kinds, ["individual", "individual", "entity", "entity", "entity"])

    def test_the_corrected_reading_is_not_published_as_a_change(self):
        new = parse(self.PERSON, record(3, entity="Company"))
        key = next(k for k in new if k.endswith("|98"))
        old = {**new, key: ["entity", new[key][1], {"name": None, "countries": []}]}     # as the reading before kept it
        self.assertEqual(sanctions.delta("canada-sema", old, new, "2026-12-30T18:00:00Z", None)["retyped"],
                         {"entity to individual": 1})
        kept = sanctions.canada_unnamed(old, new)
        self.assertIsNone(sanctions.delta("canada-sema", kept, new, "2026-12-30T18:00:00Z", None))
        self.assertIsNone(old[key][2]["name"], "the reading before is not altered")

    def test_a_real_change_of_type_is_still_one(self):
        new = parse(record(3, "Last", "Given"))
        [key] = new
        old = {key: ["entity", new[key][1], {"name": "Company", "countries": []}]}
        self.assertEqual(sanctions.canada_unnamed(old, new), old)

    def test_the_collector_uses_it(self):
        self.assertIn("sanctions.canada_unnamed(", (ROOT / "tools" / "headwind.py").read_text(encoding="utf-8"))


class TheRunRuleOnThePage(unittest.TestCase):
    def test_the_floor_is_stated_with_the_two_extra_rules(self):
        page = (ROOT / "site_src" / "index.html").read_text(encoding="utf-8")
        self.assertIn("rise six months in a row, even with a lower z, when the move is above the lane's floor", page)


if __name__ == "__main__":
    unittest.main()
