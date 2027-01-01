"""The batch rule's back-test: what is counted as a large round, a hit, a miss and a false alarm."""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from headwind import backtest  # noqa: E402


def dates(sizes):
    """Entry id to designation date, for batches of these sizes on days in a row."""
    return {f"{i}-{n}": (date(2020, 1, 1) + timedelta(days=i)).isoformat() for i, size in enumerate(sizes) for n in range(size)}


# 30 batches of 1 to 100 entries in turn, so z needs thousands, then ordinary ones with three large rounds among them.
WIDE = [1, 4, 20, 60, 100, 2] * 5
SIZES = WIDE + [5, 120, 3, 400, 7, 500, 2] + WIDE


class BackTest(unittest.TestCase):
    def test_hits_misses_and_false_alarms(self):
        r = backtest.test_list(dates(SIZES))
        self.assertEqual((r["batches"], r["scored"], r["large"], r["large_from"]), (len(SIZES), len(SIZES) - 24, 3, 120))
        self.assertEqual(r["result"]["z"], {"marked": 0, "hits": 0, "misses": 3, "false_alarms": 0})
        new = r["result"]["z_or_rank"]
        self.assertEqual((new["hits"], new["misses"]), (3, 0))
        self.assertEqual(new["marked"], new["hits"] + new["false_alarms"])
        self.assertTrue(all(b["large"] or b["marked_by"] for b in r["shown"]))

    def test_a_list_with_few_batches_is_not_tested(self):
        r = backtest.test_list(dates([1, 2, 300]))
        self.assertEqual((r["tested"], r["scored"]), (False, 0))

    def test_lists_without_designation_dates_are_left_out(self):
        r = backtest.run({"ofac-sdn": {"vessel_dates": dates(SIZES)}, "france-gels": {"index": {}},
                          "eu-fsf": {"listing_dates": dates(SIZES)}},
                         {"lists": {"EL": {"name": "Entity List", "entry_dates": {k: [d, None] for k, d in dates(SIZES).items()}},
                                    "UVL": {"name": "Unverified List", "entry_dates": {}}}})
        self.assertEqual([l["id"] for l in r["lists"]], ["eu-fsf", "EL"])
        self.assertEqual(r["total"]["large"], 6)
        self.assertEqual(r["total"]["result"]["z_or_rank"]["hits"], 6)
        self.assertTrue(any("removed is missing" in l for l in r["limits"]))
        self.assertNotIn("shown", backtest.summary(r)["lists"][0])

    def test_an_empty_state_gives_an_empty_result(self):
        self.assertEqual(backtest.run({}, {})["total"]["scored"], 0)

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_the_page_prints_both_rules_and_links_the_file(self):
        result = backtest.summary(backtest.run({"eu-fsf": {"listing_dates": dates(SIZES)}}, {}))
        harness = (ROOT / "tests" / "unusual_harness.js").read_text(encoding="utf-8")
        printed = 'fx: els["fx-table"] && els["fx-table"].innerHTML'
        self.assertIn(printed, harness)
        with tempfile.TemporaryDirectory() as tmp:
            h, f = Path(tmp) / "h.js", Path(tmp) / "s.json"
            h.write_text(harness.replace(printed, 'note: els["batch-test-note"].innerHTML, table: els["batch-test-table"]'
                                                  '.innerHTML, limits: els["batch-test-limits"].textContent'), encoding="utf-8")
            f.write_text(json.dumps({"generated_at": "2027-01-01T20:44:39Z", "batch_backtest": result}), encoding="utf-8")
            out = json.loads(subprocess.run(["node", str(h), str(ROOT / "site_src" / "app.js"), str(f)], check=True, text=True,
                                            capture_output=True, encoding="utf-8", timeout=60).stdout)
        self.assertIn('href="data/batch-backtest.json"', out["note"])
        self.assertIn("finds 3 of the 3 largest rounds, where the earlier rule found 0", out["note"])
        self.assertIn("EU financial sanctions list", out["table"])
        self.assertIn("removed is missing", out["limits"])


if __name__ == "__main__":
    unittest.main()
