"""Helps a new user pick a repository. Reads committed files and runs nothing."""

import json
import os
import re
import subprocess
from pathlib import Path

from . import workspace

SAMPLE_ID = "sample-project"
_MAX_FILE = 256 * 1024
_NPM_PLACEHOLDER = "no test specified"

_GUIDE = """# Sample ticket shop
Follow the numbered rules in docs/rules.md.
Every rule needs a test that names it.
"""
_RULES = """# Refund rules
R-1. A ticket returned 7 or more days before the event gets a full refund.
R-2. A ticket returned later than that gets half.
"""
_README = """# Sample ticket shop
A tiny project for trying Centrale. It has one bug on purpose.
Nothing here matters, so let the agents change it.
"""
SAMPLE_OBJECTIVE = (
    "Customers who return a ticket exactly 7 days before the event get half instead "
    "of a full refund. Find the rule, fix the code and add a test that proves it."
)
_PYTHON = {
    "refund.py": '''def refund(price, days_left):
    if days_left > 7:
        return price
    return price / 2
''',
    "test_refund.py": '''import unittest

from refund import refund


class RefundTest(unittest.TestCase):
    def test_early_and_late(self):
        self.assertEqual(refund(40, 30), 40)
        self.assertEqual(refund(40, 1), 20)


if __name__ == "__main__":
    unittest.main()
''',
}
_NODE = {
    "refund.js": '''function refund(price, daysLeft) {
  if (daysLeft > 7) return price;
  return price / 2;
}

module.exports = { refund };
''',
    "refund.test.js": '''const test = require("node:test");
const assert = require("node:assert");
const { refund } = require("./refund");

test("early and late returns", () => {
  assert.equal(refund(40, 30), 40);
  assert.equal(refund(40, 1), 20);
});
''',
}


def _root_files(root: Path, revision: str) -> dict[str, int]:
    """Names and sizes of the files at the top of the commit."""
    files = {}
    for entry in workspace._git(root, "ls-tree", "-lz", revision).split(b"\0"):
        meta, _, name = entry.partition(b"\t")
        parts = meta.split()
        if len(parts) == 4 and parts[1] == b"blob":
            files[name.decode(errors="replace")] = int(parts[3])
    return files


def _suggest(files: dict[str, int], read, has_python_tests: bool) -> tuple[list, list]:
    """(setup command, checks). Only what the project's own files point to."""
    if "package.json" in files:
        try:
            scripts = json.loads(read("package.json")).get("scripts", {})
            script = scripts.get("test", "")
        except (ValueError, AttributeError, RecursionError):
            script = ""
        if isinstance(script, str) and script and _NPM_PLACEHOLDER not in script:
            setup = ["npm", "ci"] if "package-lock.json" in files else []
            return setup, [["npm", "test"]]
    if "Cargo.toml" in files:
        return [], [["cargo", "test"]]
    if "go.mod" in files:
        return [], [["go", "test", "./..."]]
    listed = "\n".join(
        read(name)
        for name in files
        if name in ("pyproject.toml", "setup.cfg", "tox.ini")
        or re.fullmatch(r"requirements[\w.-]*\.txt", name)
    )
    if "pytest.ini" in files or re.search(r"\bpytest\b", listed):
        return [], [["python", "-m", "pytest", "-q"]]
    if has_python_tests:
        return [], [["python", "-m", "unittest"]]
    return [], []


def inspect(folder: str) -> dict:
    """Check that Centrale can use a folder, and suggest how to test it."""
    try:
        root, revision = workspace._snapshot(folder)
    except ValueError:
        # Never touch a network path, not even to explain what is wrong with it.
        if folder.startswith(("\\\\", "//")) or not Path(folder).is_absolute():
            raise
        if not Path(folder).is_dir():
            raise ValueError("This folder does not exist.") from None
        if workspace._git_exit_code(folder, "rev-parse", "--git-dir") != 0:
            raise ValueError(
                "This folder is not a Git repository. Choose one that is, or run "
                "git init in it and make a first commit."
            ) from None
        if workspace._git_exit_code(folder, "rev-parse", "--verify", "HEAD") != 0:
            raise ValueError(
                "This repository has no commits yet. Make a first commit, then try again."
            ) from None
        raise
    files = _root_files(root, revision)

    def read(name: str) -> str:
        if files.get(name, 0) > _MAX_FILE:
            return ""
        return workspace._git(root, "show", f"{revision}:{name}").decode(errors="replace")

    python_tests = any(re.fullmatch(r"test_\w+\.py", name) for name in files)
    setup, checks = _suggest(files, read, python_tests)
    commands = [c for c in [setup, *checks] if c]
    missing = sorted({c[0] for c in commands if not workspace._find_program(c[0], root)})
    return {
        "name": root.name,
        "setup_command": setup,
        "checks": checks,
        "missing": missing,
        "guide": next((g for g in workspace._GUIDES if g in files), ""),
    }


def open_environment_settings() -> None:
    system = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32"
    subprocess.Popen(  # noqa: S603 - fixed Windows program and arguments
        [str(system / "rundll32.exe"), "sysdm.cpl,EditEnvironmentVariables"]
    )


def create_sample(folder: Path) -> dict:
    """Make a small repository with one bug, or reuse the one made earlier."""
    folder.mkdir(parents=True, exist_ok=True)
    folder = folder.resolve()
    if not (folder / ".git").exists():
        if any(folder.iterdir()):
            raise ValueError(f"{folder} already has other files in it.")
        python = next(
            (p for p in ("python", "python3") if workspace._find_program(p)), ""
        )
        node = not python and workspace._find_program("node")
        content = {
            "AGENTS.md": _GUIDE,
            "README.md": _README,
            "docs/rules.md": _RULES,
            **(_NODE if node else _PYTHON),
        }
        for name, text in content.items():
            path = folder / name
            path.parent.mkdir(exist_ok=True)
            path.write_text(text, encoding="utf-8", newline="\n")
        workspace._git(folder, "init", "-q", "-b", "main")
        workspace._git(folder, "add", "--", *content)
        workspace._git(
            folder,
            "-c",
            "user.name=Centrale",
            "-c",
            "user.email=centrale@local",
            "commit",
            "--no-gpg-sign",
            "-qm",
            "Add the sample ticket shop",
        )
    if (folder / "refund.js").exists():
        checks = [["node", "--test"]] if workspace._find_program("node") else []
    else:
        python = next(
            (p for p in ("python", "python3") if workspace._find_program(p)), ""
        )
        checks = [[python, "-m", "unittest"]] if python else []
    return {
        "id": SAMPLE_ID,
        "name": "Sample ticket shop",
        "workspace": str(folder),
        "objective": SAMPLE_OBJECTIVE,
        "checks": checks,
    }
