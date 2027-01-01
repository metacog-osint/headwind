"""What the page says when a source could not be read: plain words, never the error as Python states it."""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SITE = ROOT / "site_src"
APP = (SITE / "app.js").read_text(encoding="utf-8")
RAW = re.compile(r"Errno|urlopen|Traceback|\w+Error\b|Exception|has no attribute")

CASES = {
    "<urlopen error [Errno 110] Connection timed out>": "the site did not answer in time",
    "TimeoutError: The read operation timed out": "the site did not answer in time",
    "LaneTimeout: the lane ran past its time limit": "the site did not answer in time",
    "<urlopen error [Errno 111] Connection refused>": "the site refused the connection",
    "<urlopen error [Errno -2] Name or service not known>": "the site's address could not be found",
    "ConnectionResetError: [Errno 104] Connection reset by peer": "the connection was lost",
    "RemoteDisconnected: Remote end closed connection without response": "the connection was lost",
    "URLError: <urlopen error [SSL: CERTIFICATE_VERIFY_FAILED] certificate verify failed (_ssl.c:1000)>":
        "the site's security certificate could not be checked",
    "HTTP Error 503: Service Unavailable": "the site answered with error 503",
    "docket 24-1287: HTTPError: HTTP Error 404: Not Found": "docket 24-1287: the site answered with error 404",
    "not read: petroleum/pri/spt (brent, wti): OSError: HTTPError: HTTP Error 500: ":
        "not read: petroleum/pri/spt (brent, wti): the site answered with error 500",
    "ScienceBase did not answer (URLError: <urlopen error [Errno 110] Connection timed out>); the figures are read from "
    "Headwind's stored copy": "ScienceBase did not answer (the site did not answer in time); the figures are read from "
                              "Headwind's stored copy",
    "AttributeError: 'NoneType' object has no attribute 'text'": "the reply was not in the form Headwind expects",
    "'NoneType' object has no attribute 'text'": "the reply was not in the form Headwind expects",
    "KeyError: 'entries'": "the reply was not in the form Headwind expects",
    "'entries'": "the reply was not in the form Headwind expects",
    # Headwind's own sentences stay as they are.
    "ValueError: 120 entries against 8,419 before: held": "120 entries against 8,419 before: held",
    "120 entries against 8,419 before: held": "120 entries against 8,419 before: held",
    "the publisher's file is dated 2026-12-16, 16 days ago": "the publisher's file is dated 2026-12-16, 16 days ago",
}


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class FailedSources(unittest.TestCase):
    def test_each_error_has_plain_words(self):
        part = APP[APP.index("  var ERROR_TEXT ="):APP.index("  function rate(v)")]
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "run.js"
            f.write_text(part + f"console.log(JSON.stringify({json.dumps(list(CASES))}.map(plainError)));\n", encoding="utf-8")
            out = subprocess.run(["node", str(f)], capture_output=True, text=True, check=True, encoding="utf-8").stdout
        for (raw, plain), got in zip(CASES.items(), json.loads(out)):
            self.assertEqual(got, plain, raw)
            self.assertNotRegex(got, RAW)

    def page(self, snap):
        """Everything the page draws from a snapshot, as one text."""
        harness = (ROOT / "tests" / "unusual_harness.js").read_text(encoding="utf-8")
        printed = 'fx: els["fx-table"] && els["fx-table"].innerHTML'
        self.assertIn(printed, harness)
        with tempfile.TemporaryDirectory() as tmp:
            h, f = Path(tmp) / "h.js", Path(tmp) / "s.json"
            h.write_text(harness.replace(printed, "all: Object.keys(els).map(function (k) { return String(els[k].innerHTML || '') "
                                                  "+ String(els[k].textContent || ''); }).join(' ')"), encoding="utf-8")
            f.write_text(json.dumps(snap), encoding="utf-8")
            out = subprocess.run(["node", str(h), str(SITE / "app.js"), str(f)], capture_output=True, text=True,
                                 check=True, encoding="utf-8", timeout=60).stdout
        return json.loads(out)["all"]

    def test_no_raw_error_is_drawn_and_the_last_good_reading_is_dated(self):
        err = "<urlopen error [Errno 110] Connection timed out>"
        text = self.page({
            "generated_at": "2027-01-01T15:50:56Z",
            "sanctions_lists": [{"id": "france-gels", "name": "France: register", "url": "https://example.org", "total": 8419,
                                 "checked_at": "2026-12-10T03:50:39Z", "baseline_set_at": "2026-11-16T14:24:00Z",
                                 "error": err, "failed_at": "2027-01-01T15:50:56Z"}],
            "scotus_tracked": [{"docket": "24-1287", "error": "HTTPError: HTTP Error 503: Service Unavailable"}],
            "scotus_opinions": [{"title": "A v. B", "docket": "25-1", "decided": "2026-12-01", "term": "26"}],
            "scotus_errors": ["term 26 feed: URLError: " + err],
            "uksc_errors": ["case page uksc-2025-0001: URLError: " + err],
            "minerals": {"import_sources": [{"commodity": "Gallium"}], "world": {"status": "failed", "error": "URLError: " + err}},
            "lanes": {"sanctions": {"status": "ok", "fetched_at": "2027-01-01T15:50:56Z"}},
            "health": {"dgtresor-gels": {"state": "failing", "lane": "sanctions", "last_ok": "2026-12-10T03:50:39Z",
                                         "failures": 132, "detail": "8419 entries", "error": err,
                                         "warnings": ["not read: docket 25-1: URLError: " + err]}}})
        self.assertNotRegex(text, RAW)
        self.assertIn("could not read this list: the site did not answer in time. These figures are from the last good "
                      "reading, ", text)
        last_good = text.split("the last good reading, ")[1][:20]
        self.assertRegex(last_good, r"2026")                                # the day the list was last read
        self.assertIn("No. 24-1287", text)
        self.assertIn("the site answered with error 503", text)
        self.assertIn("term 26 feed: the site did not answer in time", text)
        self.assertIn("not read on the last run: the site did not answer in time.", text)
        self.assertIn("(132 runs), because the site did not answer in time", text)


    def test_rows_say_where_they_come_from(self):
        text = self.page({
            "generated_at": "2027-01-01T15:50:56Z",
            "fx": [{"currency": "MXN", "country": "MX", "per_usd": 19.2, "date": "2026-12-31", "change_pct": 3.69, "z": 4.36,
                    "flag_rate": 0.04, "anomaly": True, "direction": "weaker"}],
            "sanctions": [{"list_name": "EU list", "added": 2, "removed": 0, "detected_at": "2026-12-16T21:16:26Z"}],
            "scotus_opinions": [{"title": "A v. B", "docket": "25-1", "decided": "2026-12-01", "term": "26"}],
            "controls": [{"agency": "BIS", "title": "Out", "published_date": "2026-12-30"},
                         {"agency": "BIS", "title": "Coming", "published_date": "2027-01-04"}],
            "signed_actions": [{"title": "An Order", "date": "2026-12-30"}],
            "events": [{"id": "e", "date": "2027-01-27", "title": "A rate decision"}]})
        text = re.sub(r"<[^>]+>", "", text)
        for row in ("Measured MXN (MXN): 3.7% weaker", "Official list EU list: 2 added", "Official record A v. B",
                    "Official record BIS: Out", "Filed, not yet published BIS: Coming",
                    "Signed, not yet published The White House: An Order", "Scheduled A rate decision"):
            self.assertIn(row, text)
        self.assertIn("How unusual (z)", text)
        self.assertIn("How often flagged", text)


class UkNames(unittest.TestCase):
    def test_the_page_says_where_uk_names_are_shown_and_where_they_are_left_out(self):
        html = " ".join((SITE / "index.html").read_text(encoding="utf-8").split())
        self.assertIn("The change list shows names as the UK publishes them, for 30 days. The downloadable export leaves "
                      "UK individuals out, because the Open Government Licence does not cover personal data.", html)


class Layout(unittest.TestCase):
    def test_each_cell_carries_its_columns_name(self):
        self.assertIn("data-label", APP)
        self.assertIn("attr(data-label)", (SITE / "style.css").read_text(encoding="utf-8"))

    def test_the_footer_keeps_the_side_padding(self):
        css = (SITE / "style.css").read_text(encoding="utf-8")
        self.assertRegex(css, r"\.foot \{ padding: 24px 18px;")


if __name__ == "__main__":
    unittest.main()
