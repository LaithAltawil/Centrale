"""Keep one version number in every file that carries it.

    python scripts/set_version.py 1.0.0-beta.1   # set it everywhere
    python scripts/set_version.py --check        # fail if the files disagree
    python scripts/set_version.py --check 1.0.0  # ... or differ from this one
"""

import argparse
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
# X.Y.Z with an optional -alpha.N, -beta.N or -rc.N.
VERSION = re.compile(
    r"(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)(-(alpha|beta|rc)\.(0|[1-9]\d*))?"
)
_LOCK_HEAD = r'(?m)^(\{\r?\n  "name": "centrale-ui",\r?\n  "version": ")'
# (file, pattern): the text between group 1 and group 2 is the version.
PLACES = (
    ("backend/app/main.py", r'(?m)^(_VERSION = ")[^"]*(")'),
    ("frontend/package.json", r'(?m)^(  "version": ")[^"]*(")'),
    ("frontend/package-lock.json", _LOCK_HEAD + r'[^"]*(")'),
    (
        "frontend/package-lock.json",
        r'("": \{\s+"name": "centrale-ui",\s+"version": ")[^"]*(")',
    ),
    ("desktop/src-tauri/tauri.conf.json", r'(?m)^(  "version": ")[^"]*(")'),
    (
        "desktop/src-tauri/Cargo.toml",
        r'(?m)^(\[package\]\r?\n(?:(?!\[).*\n)*?version = ")[^"]*(")',
    ),
    (
        "desktop/src-tauri/Cargo.lock",
        r'(?m)^(name = "centrale-desktop"\r?\nversion = ")[^"]*(")',
    ),
)


def apply(root: Path, version: str | None) -> tuple[list[tuple[str, str]], dict]:
    """(versions found, new file contents). Writes nothing."""
    texts: dict[str, str] = {}
    found = []
    for name, pattern in PLACES:
        if name not in texts:
            texts[name] = (root / name).read_bytes().decode("utf-8")
        matches = list(re.finditer(pattern, texts[name]))
        if len(matches) != 1:
            raise SystemExit(f"{name}: expected one version, found {len(matches)}.")
        match = matches[0]
        start, end = match.end(1), match.start(2)
        found.append((name, texts[name][start:end]))
        if version:
            texts[name] = texts[name][:start] + version + texts[name][end:]
    return found, texts


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("version", nargs="?")
    parser.add_argument("--check", action="store_true", help="change nothing")
    parser.add_argument("--root", type=Path, default=ROOT, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    if args.version and not VERSION.fullmatch(args.version):
        parser.error("use X.Y.Z or X.Y.Z-beta.N (also alpha or rc), without a leading v")
    if not args.check and not args.version:
        parser.error("give a version, or --check")

    found, texts = apply(args.root, None if args.check else args.version)
    if args.check:
        wanted = args.version or found[0][1]
        if all(value == wanted for _, value in found):
            print(wanted)
            return 0
        print(f"Versions do not match {wanted}:")
        for name, value in found:
            print(f"  {value}  {name}")
        return 1
    for name, text in texts.items():
        (args.root / name).write_bytes(text.encode("utf-8"))
    print(f"Set {args.version} in {len(texts)} files.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
