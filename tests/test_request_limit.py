"""A used-up GitHub request limit, planted: the site still deploys, and the run state and history are kept only when
the UN index they point at reached the private archive."""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.append(str(ROOT / "tools"))
import tic_archive as ta  # noqa: E402

WF = (ROOT / ".github" / "workflows" / "update.yml").read_text(encoding="utf-8")
REFUSED = "gh: API rate limit exceeded for user ID 1. If you reach out to GitHub Support for help (HTTP 403)"


def refused(args: list[str]) -> str:
    """Every call as GitHub answers it with the limit used up and the reset an hour off."""
    if args[:2] == ["api", "rate_limit"]:
        return "0 4102444800\n4000 4102444800\n"
    raise ta.ArchiveError(f"gh {args[0]} {args[1]} failed: {REFUSED}")


def step(prefix: str) -> str:
    (text,) = [c for c in re.split(r"(?m)^      - ", WF) if c.startswith("name: " + prefix)]
    return re.split(r"(?m)^      #", text)[0]


def script(text: str) -> str:
    """A step's `run: |` block as the shell gets it."""
    return "".join(line[10:] if line.startswith(" " * 10) else line.lstrip(" ")
                   for line in text.split("run: |\n", 1)[1].splitlines(keepends=True))


def git(cwd: Path, *args: str) -> str:
    r = subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.org", "-c", "core.autocrlf=false",
                        *args], cwd=cwd, capture_output=True, text=True)
    if r.returncode:
        raise AssertionError(f"git {args[0]}: {r.stderr[-300:]}")
    return r.stdout


def checkout(td: Path, files: dict[str, str]) -> Path:
    """A clone whose origin's main holds `files`."""
    seed, origin, work = td / "seed", td / "origin.git", td / "work"
    seed.mkdir()
    git(seed, "init", "-q", "-b", "main")
    for rel, text in files.items():
        (seed / rel).parent.mkdir(parents=True, exist_ok=True)
        (seed / rel).write_text(text, encoding="utf-8", newline="\n")
    git(seed, "add", "-A", ".")
    git(seed, "commit", "-q", "-m", "base")
    git(td, "clone", "-q", "--bare", str(seed), str(origin))
    git(td, "clone", "-q", str(origin), str(work))
    return work


def run_step(work: Path, text: str, env: dict[str, str]) -> str:
    """The step's own shell in `work`; python does nothing and sleep does not wait."""
    f = work.parent / "step.sh"
    f.write_text(script(text), encoding="utf-8", newline="\n")
    r = subprocess.run(["bash", "-e", "-c", f'python() {{ :; }}; sleep() {{ :; }}; . "{f.as_posix()}"'], cwd=work,
                       env={**os.environ, **env}, capture_output=True, text=True)
    if r.returncode:
        raise AssertionError(r.stdout[-400:] + r.stderr[-400:])
    return r.stdout


class PlantedLimit(unittest.TestCase):
    def test_the_un_index_step_fails_and_the_deploy_still_runs(self):
        with tempfile.TemporaryDirectory() as td:
            (Path(td) / "un.json").write_text("{}", encoding="utf-8")
            with mock.patch.object(ta.GhStore, "_run", staticmethod(refused)):
                self.assertEqual(ta.main(["put", "--program", "headwind", "--lane", "un-index", "--src", td]), 1)
        self.assertIn("\n        continue-on-error: true\n", step("UN index to the private archive"))
        for name in ("History", "Lint the feed", "Deploy site/"):
            self.assertNotIn("\n        if:", step(name), name)

    def test_the_run_state_is_kept_only_with_its_un_index(self):
        for name in ("Keep this run's state", "Second copy of the state"):
            self.assertIn("\n        if: steps.un_index.outcome == 'success'\n", step(name))

    def test_the_run_still_ends_red(self):
        text = step("Private archive (history")
        self.assertIn("UN_INDEX: ${{ steps.un_index.outcome }}", text)
        self.assertRegex(text, r'if \[ "\$UN_INDEX" = "failure" \]; then\n.*::error::.*\n\s+failed=1')

    @unittest.skipUnless(shutil.which("bash"), "needs bash")
    def test_history_is_committed_only_with_its_un_index(self):
        for outcome, kept in (("failure", "old\n"), ("success", "new\n")):
            with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
                work = checkout(Path(td), {"history/state.json": "old\n"})
                # The step takes history/ from main's tip first; the kit then writes this run's copy.
                text = step("History").replace("python doctrine/kit/tic.py history",
                                               "echo new > history/state.json; python doctrine/kit/tic.py history")
                out = run_step(work, text, {"UN_INDEX": outcome})
                self.assertEqual(git(Path(td) / "origin.git", "show", "main:history/state.json"), kept, outcome)
                self.assertEqual("::warning::the UN index did not reach" in out, outcome == "failure")


if __name__ == "__main__":
    unittest.main()
