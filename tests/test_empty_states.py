"""The page's empty lists and zeros: "nothing found" is kept apart from "not read" (the kit's docs/empty-results.md)."""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
APP = (ROOT / "site_src" / "app.js").read_text(encoding="utf-8")
KIT_JS = ROOT / "doctrine" / "kit" / "js" / "tic-doctrine.js"
NOW = "2026-12-30T22:00:00Z"


def entry(state="up", last_ok="2026-12-30T21:50:44Z"):
    return {"state": state, "checked_at": "2026-12-30T21:50:44Z", "last_ok": last_ok}


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class EmptyStates(unittest.TestCase):
    def list_changes(self, health):
        """The page's own helpers under node, for a count of zero sanctions list changes."""
        part = APP[APP.index("  var SOURCE = {"):APP.index("  function render(s) {")]
        with tempfile.TemporaryDirectory() as tmp:
            shutil.copy(KIT_JS, Path(tmp) / "kit.mjs")
            (Path(tmp) / "run.mjs").write_text(
                'import * as kit from "./kit.mjs";\n' + part +
                f"Date.now = () => Date.parse({json.dumps(NOW)});\n"
                f'const r = emptyState({{ health: {json.dumps(health)} }}, LISTS, "list changes");\n'
                "console.log(JSON.stringify([r.state, r.sentence, unreadZero(0, r)]));\n", encoding="utf-8")
            out = subprocess.run(["node", str(Path(tmp) / "run.mjs")], capture_output=True, text=True, check=True,
                                 encoding="utf-8")
        return json.loads(out.stdout)

    def health(self):
        block = APP[APP.index("  var LISTS = ["):APP.index("  var PRICES")]
        return {k: entry() for k in re.findall(r'"([a-z0-9-]+)"', block)}

    def test_a_zero_with_every_list_read_is_nothing_found(self):
        state, _, dash = self.list_changes(self.health())
        self.assertEqual((state, dash), ("nothing_found", False))

    def test_a_zero_with_one_list_down_is_not_shown_as_zero(self):
        state, sentence, dash = self.list_changes({**self.health(), "dgtresor-gels": entry("failing", "2026-12-10T03:50:39Z")})
        self.assertEqual((state, dash), ("partly_read", True))
        self.assertIn("no current data from France (last read 10 Dec 2026, 03:50 UTC)", sentence)

    def test_every_source_the_page_names_is_a_health_lane(self):
        from sys import path
        path.insert(0, str(ROOT))
        from headwind import health
        block = APP[APP.index("  var SOURCE = {"):APP.index("  var LISTS = [")]
        named = set(re.findall(r'"([a-z0-9-]+)": "', block))
        self.assertEqual(len(named), 16)
        self.assertEqual(named - set(health.LANE_OF), set())


if __name__ == "__main__":
    unittest.main()
