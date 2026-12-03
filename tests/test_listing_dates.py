"""National listing dates reach the export; entries past their end date are counted."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from headwind import ftm, screening  # noqa: E402


class ListingDates(unittest.TestCase):
    def test_export_writes_a_national_listing_date(self):
        state = {"eu-fsf": {"checked_at": "2026-12-01T00:00:00Z", "index": {"1": ["entity", ["X"], {"name": "ACME"}]},
                            "listing_dates": {"1": "2019-09-04"}}}
        out, _ = ftm.entities(state, {}, ftm.load_model())
        sanction = next(e for e in out if e["schema"] == "Sanction")
        self.assertEqual(sanction["properties"]["listingDate"], ["2019-09-04"])

    def test_ended_entries_are_counted(self):
        lst = {"name": "DPL", "publisher": "BIS", "url": "u", "index": {"a": [], "b": [], "c": []},
               "end_dates": {"a": "2026-01-01", "b": "2027-01-01", "c": None}}
        self.assertEqual(screening.status("DPL", lst, "2026-12-01T00:00:00Z", "x")["ended"], 1)


if __name__ == "__main__":
    unittest.main()
