"""The UN Security Council list's entry index stays out of the public run state.

The UN's terms withhold redistribution of its list, and the run state is public (the Actions cache and the release
`state`). So the lane writes that list's index to data/state/private/, keeps only its sha256 in
sanctions_index.json, and update.yml keeps the private folder out of the cache and the public tarball and in the
private archive. These tests fail on the code before the split, which kept the index inline."""
from __future__ import annotations

import importlib.util
import json
import re
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "doctrine" / "kit" / "python"))
sys.path.insert(0, str(ROOT / "tests"))

spec = importlib.util.spec_from_file_location("headwind_cli_private", ROOT / "tools" / "headwind.py")
headwind_cli = importlib.util.module_from_spec(spec)
spec.loader.exec_module(headwind_cli)
from test_headwind import fake_getter  # noqa: E402

UN = "un-consolidated"
WF = (ROOT / ".github" / "workflows" / "update.yml").read_text(encoding="utf-8")


class TestPrivateIndex(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="headwind-private-"))
        self.raw = self.tmp / "data" / "raw"
        self.state_dir = self.tmp / "data" / "state"
        self.public = self.state_dir / "sanctions_index.json"
        self.private = self.state_dir / "private" / f"{UN}_index.json"

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def run_lane(self):
        out, _ = headwind_cli._lane_sanctions(self.raw, {}, fake_getter)
        return out

    def read(self, p):
        return json.loads(p.read_text(encoding="utf-8"))

    def un_rows(self, out):
        return [d for d in out["sanctions"] if d["list"] == UN]

    def test_public_state_holds_no_un_index(self):
        self.run_lane()
        pub = self.read(self.public)
        self.assertNotIn("index", pub[UN])
        self.assertIn("index", pub["ofac-sdn"])                  # the other lists are unchanged
        priv = self.read(self.private)
        self.assertEqual(len(priv["index"]), 14)
        self.assertEqual(pub[UN]["index_sha256"], headwind_cli._index_sha(priv["index"]))
        self.assertNotIn("index_missing", pub[UN])
        # Nothing from the UN entries (their DATAIDs) is anywhere in the public file.
        text = self.public.read_text(encoding="utf-8")
        self.assertEqual([i for i in priv["index"] if f'"{i}"' in text], [])

    def test_second_run_compares_against_the_private_index(self):
        self.run_lane()
        out = self.run_lane()
        self.assertEqual(self.un_rows(out), [])
        un = next(l for l in out["sanctions_lists"] if l["id"] == UN)
        self.assertEqual((un["total"], un.get("error")), (14, None))
        # One entry fewer in the kept baseline reads as one addition.
        priv = self.read(self.private)
        gone = sorted(priv["index"])[0]
        del priv["index"][gone]
        self.private.write_text(json.dumps(priv), encoding="utf-8")
        pub = self.read(self.public)
        pub[UN]["index_sha256"] = headwind_cli._index_sha(priv["index"])
        self.public.write_text(json.dumps(pub), encoding="utf-8")
        (row,) = self.un_rows(self.run_lane())
        self.assertEqual(row["added"], 1)

    def test_state_from_before_the_split_is_used_then_split(self):
        self.run_lane()
        pub = self.read(self.public)
        pub[UN]["index"] = self.read(self.private)["index"]       # the old form: inline
        del pub[UN]["index_sha256"]
        self.private.unlink()
        self.public.write_text(json.dumps(pub), encoding="utf-8")
        out = self.run_lane()
        self.assertEqual(self.un_rows(out), [])
        self.assertNotIn("index", self.read(self.public)[UN])
        self.assertTrue(self.private.exists())

    def test_missing_private_index_holds_the_list(self):
        self.run_lane()
        kept_sha = self.read(self.public)[UN]["index_sha256"]
        self.private.unlink()
        prev = {"sanctions_lists": [{"id": UN, "total": 14}]}
        out, _ = headwind_cli._lane_sanctions(self.raw, prev, fake_getter)
        self.assertEqual(self.un_rows(out), [])                   # no first reading, no change
        un = next(l for l in out["sanctions_lists"] if l["id"] == UN)
        self.assertIn("private index", un["error"])
        self.assertEqual(un["total"], 14)
        pub = self.read(self.public)
        self.assertEqual(pub[UN]["index_sha256"], kept_sha)       # the pointer to the archived baseline stays
        self.assertNotIn("index_missing", pub[UN])
        self.assertFalse(self.private.exists())

    def test_a_private_index_that_does_not_match_holds_the_list(self):
        self.run_lane()
        priv = self.read(self.private)
        priv["index"].pop(sorted(priv["index"])[0])
        self.private.write_text(json.dumps(priv), encoding="utf-8")
        out = self.run_lane()
        un = next((l for l in out["sanctions_lists"] if l["id"] == UN), None)
        self.assertIsNone(un)                                     # no previous row to show: left out, not reset
        self.assertEqual(self.un_rows(out), [])


def step(prefix: str) -> str:
    for chunk in re.split(r"(?m)^      - ", WF.split("\n    steps:\n", 1)[1])[1:]:
        if chunk.startswith("name: " + prefix):
            return chunk
    raise AssertionError(f"no step named {prefix!r}")


def cache_paths(uses: str) -> list[list[str]]:
    out = []
    for chunk in re.split(r"(?m)^      - ", WF)[1:]:
        if f"uses: {uses}" in chunk:
            block = chunk.split("path: |", 1)[1].split("key:", 1)[0]
            out.append([l.strip() for l in block.strip().splitlines()])
    return out


class TestWorkflowKeepsItPrivate(unittest.TestCase):
    def test_cache_leaves_out_the_private_folder(self):
        (restore,) = cache_paths("actions/cache/restore@v6")
        (save,) = cache_paths("actions/cache/save@v6")
        self.assertEqual(restore, save)                           # same paths, or the cache never matches
        self.assertIn("!data/state/private", save)

    def test_public_tarball_leaves_out_the_private_folder(self):
        text = step("Second copy of the state in the release")
        self.assertIn("--exclude=data/state/private", text)
        self.assertLess(text.index("--exclude=data/state/private"), text.index("data/snapshot.json data/state"))

    def test_private_index_goes_to_and_comes_from_the_private_archive(self):
        put = step("UN index to the private archive")
        self.assertIn("python tools/tic_archive.py put --program headwind --lane un-index --src data/state/private",
                      put)
        self.assertIn("secrets.TIC_ARCHIVE_TOKEN", put)
        get = step("UN index from the private archive")
        self.assertIn("python tools/tic_archive.py restore --program headwind --lane un-index", get)
        order = [m.group(1) for m in re.finditer(r"(?m)^      - name: (.+)$", WF)]
        names = {k: next(i for i, n in enumerate(order) if n.startswith(k)) for k in
                 ("No cache entry", "UN index from the private archive", "Live collection", "Feed check",
                  "UN index to the private archive", "Keep this run's state", "Deploy site/")}
        self.assertLess(names["No cache entry"], names["UN index from the private archive"])
        self.assertLess(names["UN index from the private archive"], names["Live collection"])
        self.assertLess(names["Feed check"], names["UN index to the private archive"])
        self.assertLess(names["UN index to the private archive"], names["Deploy site/"])


if __name__ == "__main__":
    unittest.main()
