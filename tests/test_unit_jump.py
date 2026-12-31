"""A new unit or currency in a source's file is held back, never published as a price or rate move (stats.UNIT_JUMP)."""
from __future__ import annotations

import importlib.util
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "doctrine" / "kit"))
from headwind import feed, food, markets, stats  # noqa: E402

spec = importlib.util.spec_from_file_location("headwind_cli_unit", ROOT / "tools" / "headwind.py")
cli = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cli)

MONTHS = [f"{2020 + i // 12}-{i % 12 + 1:02d}" for i in range(72)]
HEAD = "date,market_id,market,commodity_id,commodity,unit,pricetype,currency,price,priceflag"


def wfp(food_levels=None, fx_levels=None, series=6) -> str:
    rows = [HEAD]
    for p, v in zip(MONTHS, food_levels or []):
        rows += [f"{p}-15,{s},M{s},1,Sorghum,KG,Retail,XXX,{v * (s + 1):.6f},actual" for s in range(series)]
    for p, v in zip(MONTHS, fx_levels or []):
        rows.append(f"{p}-15,1,M1,473,Exchange rate (unofficial),USD/LCU,Retail,XXX,{v:.8f},actual")
    return "\n".join(rows) + "\n"


def steady(n, start=100.0):
    """A level that wobbles by a percent or two, so the baseline has a spread."""
    return [start * (1.0 + 0.01 * (i % 3)) for i in range(n)]


def snapshot(**rows):
    base = {k: ([] if v == [] else v) for k, v in cli.EMPTY.items()}
    lanes = {k: {"status": "ok", "fetched_at": "2026-01-10T00:00:00Z"} for k in ("wfp", "gem")}
    return {**base, "generated_at": "2026-01-10T00:00:00Z", "lanes": lanes, **rows}


class TestFood(unittest.TestCase):
    def test_a_jump_is_held_back_both_ways_and_an_ordinary_rise_is_not(self):
        for factor in (10.0, 0.1, 1000.0, 0.001, 5.2):
            levels = steady(48)
            levels[-1] = levels[-4] * factor
            m = food.measure_wfp(wfp(levels), "2024-01")
            self.assertIsNone(m["median_change_pct"], factor)
            self.assertAlmostEqual(m["held"]["ratio"], factor, places=4)
            self.assertEqual((m["anomaly"], m["rules"], m["z"], m["fao_ifpa"]), (False, [], None, None), factor)
        for factor in (4.5, 0.25):
            levels = steady(48)
            levels[-1] = levels[-4] * factor
            m = food.measure_wfp(wfp(levels), "2024-01")
            self.assertIsNone(m["held"])
            self.assertAlmostEqual(m["median_change_pct"], (factor - 1) * 100, places=1)
            self.assertTrue(m["anomaly"])

    def test_a_lasting_new_unit_is_held_for_three_months_and_then_measured(self):
        levels = steady(48) + [v * 10 for v in steady(4)]
        for n, is_held in ((49, True), (50, True), (51, True), (52, False)):
            m = food.measure_wfp(wfp(levels[:n]), "2024-06")
            self.assertEqual(m["held"] is not None, is_held, n)
            self.assertFalse(m["anomaly"], n)
        self.assertLess(abs(m["median_change_pct"]), 3.0)

    def test_a_past_jump_leaves_the_baseline_the_run_and_the_fao_indicator(self):
        plain = [100.0 * 1.01 ** i * (1 + 0.004 * (i % 5)) for i in range(72)]
        jumped = plain[:66] + [v * 10 for v in plain[66:]]
        a, b = food.measure_wfp(wfp(plain), "2025-12"), food.measure_wfp(wfp(jumped), "2025-12")
        self.assertEqual(a["median_change_pct"], b["median_change_pct"])
        self.assertAlmostEqual(a["z"], b["z"], delta=0.3)
        self.assertLessEqual(b["rise_run"], 5)          # the count starts over at the new unit
        self.assertIsNotNone(a["fao_ifpa"])
        self.assertIsNone(b["fao_ifpa"])                # the yearly growth would compare two units
        # A wrong unit for one month long ago cancels out: only the growth rates that touch it are dropped.
        spike = list(plain)
        spike[30] *= 10
        self.assertIsNotNone(food.measure_wfp(wfp(spike), "2025-12"))

    def test_the_item_says_it_is_held_back_and_is_routine(self):
        levels = steady(48)
        levels[-1] = levels[-4] * 10
        row = {"country": "SD", "iso3": "SDN", "dataset": "https://data.humdata.org/dataset/x",
               "hdx_last_modified": None, **food.measure_wfp(wfp(levels), "2024-01")}
        p = feed.live_features(snapshot(local_food=[row]))[0]["properties"]
        self.assertEqual((p["tier"], p["title"]), ("routine", "Sudan: local food price change held back for 2023-12"))
        self.assertIn("is 10 times its level 3 months before", p["summary"])
        self.assertIsNone(p["measures"]["median_change_pct"])
        self.assertEqual(p["measures"]["held_ratio"], 10.0)
        self.assertNotIn("None", p["summary"])
        view = {r["country"]: r for r in feed.country_view(snapshot(local_food=[row]))}["SD"]
        self.assertEqual((view["indicators_present"], view["local_food"]["held"]["ratio"]), ([], 10.0))


class TestMarketRates(unittest.TestCase):
    def test_a_fall_is_held_back_and_a_rise_is_marked(self):
        down, up = steady(48), steady(48)
        down[-1], up[-1] = down[-2] / 1000, up[-2] * 8
        m = food.measure_wfp_fx(wfp(steady(48), down), "2024-01")
        self.assertEqual((m["median_change_pct"], m["direction"], m["anomaly"]), (None, None, False))
        self.assertAlmostEqual(m["held"]["ratio"], 0.001)
        m = food.measure_wfp_fx(wfp(steady(48), up), "2024-01")
        self.assertIsNone(m["held"])
        self.assertEqual((m["median_change_pct"], m["direction"], m["anomaly"]), (700.0, "weaker", True))

    def test_a_rise_with_food_prices_jumping_the_same_month_is_held_back(self):
        levels, up = steady(48), steady(48)
        levels[-1], up[-1] = levels[-2] * 10, up[-2] * 10
        self.assertAlmostEqual(food.measure_wfp_fx(wfp(levels, up), "2024-01")["held"]["ratio"], 10.0)

    def test_the_item_and_no_comparison_with_the_official_rate(self):
        down = steady(48)
        down[-1] = down[-2] / 100
        fx = {"country": "SD", "iso3": "SDN", "dataset": "https://data.humdata.org/dataset/x",
              **food.measure_wfp_fx(wfp(steady(48), down), "2024-01")}
        gem = markets.measure_gem({"SDN": list(zip(MONTHS, steady(48)))}, {"SDN": "SD"}, "2024-01")
        snap = snapshot(market_fx=[fx], fx_official=gem)
        p = {f["properties"]["id"]: f["properties"] for f in feed.live_features(snap)}["headwind:fxmarket:SD"]
        self.assertEqual((p["tier"], p["title"]),
                         ("routine", "Sudan: unofficial market exchange rate change held back for 2023-12"))
        self.assertIn("about 1/100 of the month before", p["summary"])
        self.assertIn("Exchange rates in 1 market as WFP collected them", p["summary"])
        self.assertNotIn("None", p["summary"])
        row = {r["country"]: r for r in feed.country_view(snap)}["SD"]
        self.assertIsNone(row["market_vs_official"])


class TestOfficialRates(unittest.TestCase):
    def _gem(self, levels):
        return markets.measure_gem({"LBN": list(zip(MONTHS, levels))}, {"LBN": "LB"}, "2024-01")[0]

    def test_zeros_cut_are_held_back_and_a_devaluation_is_marked(self):
        cut, fell = steady(48), steady(48)
        cut[-1], fell[-1] = cut[-2] / 1e6, fell[-2] * 9.9     # Lebanon, February 2023
        o = self._gem(cut)
        self.assertEqual((o["change_pct"], o["direction"], o["anomaly"]), (None, None, False))
        p = feed.live_features(snapshot(fx_official=[o]))[0]["properties"]
        self.assertEqual(p["title"], "Lebanon: official exchange rate change held back for 2023-12")
        self.assertIn("about 1/1,000,000 of the month before", p["summary"])
        o = self._gem(fell)
        self.assertEqual((o["held"], o["direction"], o["anomaly"]), (None, "weaker", True))
        self.assertAlmostEqual(o["change_pct"], 890.0, places=1)

    def test_a_past_cut_leaves_the_baseline(self):
        plain = steady(72)
        cut = [v * 100 for v in plain[:40]] + plain[40:]
        a, b = self._gem(plain), self._gem(cut)
        self.assertEqual((a["z"], a["baseline_n"] - 1), (b["z"], b["baseline_n"]))


class TestGuards(unittest.TestCase):
    def test_the_build_check_refuses_a_published_jump(self):
        def item(family, **m):
            return {"id": f"headwind:{family}:SD", "tier": "anomaly", "measures": m}
        self.assertTrue(cli.unit_errors(item("localfood", median_change_pct=900.0)))
        self.assertTrue(cli.unit_errors(item("localfood", median_change_pct=-90.0)))
        self.assertTrue(cli.unit_errors(item("fxofficial", change_pct=-90.0)))
        self.assertTrue(cli.unit_errors(item("fxmarket", median_change_pct=None, held_ratio=0.01)))
        self.assertEqual(cli.unit_errors(item("fxofficial", change_pct=890.0)), [])
        self.assertEqual(cli.unit_errors(item("localfood", median_change_pct=75.7)), [])
        self.assertEqual(cli.unit_errors(item("food", change_pct=900.0)), [])

    def test_limits(self):
        self.assertTrue(stats.unit_jump(4.0) and stats.unit_jump(-0.8) and stats.unit_fall(-0.8))
        self.assertFalse(stats.unit_jump(3.99) or stats.unit_jump(-0.79) or stats.unit_fall(8.9))


if __name__ == "__main__":
    unittest.main()
