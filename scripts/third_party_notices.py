"""Write THIRD_PARTY_NOTICES.md from what the installers really ship.

Run it on Windows with the Python that builds the installer (it needs
backend/requirements-runtime.txt and desktop/requirements-build.txt installed),
after `npm ci` in frontend/ and with cargo on PATH:

    python scripts/third_party_notices.py          # write the file
    python scripts/third_party_notices.py --check  # fail if it is out of date
"""

import hashlib
import json
import re
import shutil
import subprocess
import sys
from importlib import metadata
from pathlib import Path

try:
    from packaging.requirements import Requirement
except ImportError:  # pip carries its own copy.
    from pip._vendor.packaging.requirements import Requirement

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "THIRD_PARTY_NOTICES.md"
CRATE_TARGETS = ("x86_64-pc-windows-msvc", "x86_64-unknown-linux-gnu")
# Not runtime requirements, but PyInstaller puts them (or a part) in the folder.
BUILD_EXTRAS = ("pyinstaller", "setuptools", "packaging")
# Development packages whose output ends up in the built interface.
NPM_EXTRAS = ("node_modules/tailwindcss",)
ACCEPTED = re.compile(
    r"^(MIT(-0|-CMU)?|BSD-[0-4]-Clause.*|0BSD|Apache-2\.0( WITH LLVM-exception)?|ISC|"
    r"Zlib|Unicode-(3\.0|DFS-2016)|MPL-2\.0|OFL-1\.1|PSF-2\.0|Python-2\.0)$"
)
LICENCE_FILE = re.compile(r"^(licen[cs]e|copying|notice|copyright|unlicense)", re.IGNORECASE)
# Some Python packages name their licence only in free text.
PYTHON_NAMES = {
    "mit": "MIT",
    "mit license": "MIT",
    "apache 2.0": "Apache-2.0",
    "apache software license": "Apache-2.0",
    "bsd license": "BSD-3-Clause",
}


def read(path: Path) -> str:
    text = path.read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n")
    return "\n".join(line.rstrip() for line in text.strip().split("\n"))


def texts_in(folder: Path) -> list[str]:
    found = []
    for path in sorted(folder.glob("*"), key=lambda p: p.name.lower()):
        if not LICENCE_FILE.match(path.name):
            continue
        files = sorted(path.rglob("*")) if path.is_dir() else [path]
        found += [read(f) for f in files if f.is_file()]
    return found


def accepted(expression: str) -> bool:
    """True when at least one way to satisfy an SPDX expression is all accepted."""
    expression = expression.replace("/", " OR ")
    tokens = re.findall(r"\(|\)|[^\s()]+", expression)

    def either():
        value = both()
        while tokens and tokens[0] == "OR":
            tokens.pop(0)
            value = both() or value
        return value

    def both():
        value = one()
        while tokens and tokens[0] == "AND":
            tokens.pop(0)
            value = one() and value
        return value

    def one():
        if not tokens:
            return False
        token = tokens.pop(0)
        if token == "(":
            value = either()
            if tokens:
                tokens.pop(0)
            return value
        if tokens and tokens[0] == "WITH":
            tokens.pop(0)
            token += " WITH " + tokens.pop(0)
        return bool(ACCEPTED.match(token))

    return either() and not tokens


def python_licence(meta) -> str:
    if meta.get("License-Expression"):
        return meta["License-Expression"]
    text = (meta.get("License") or "").strip()
    if text and "\n" not in text and len(text) < 60:
        return PYTHON_NAMES.get(text.lower(), text)
    names = [
        c.split(" :: ")[-1]
        for c in meta.get_all("Classifier", [])
        if c.startswith("License ::")
    ]
    return " OR ".join(PYTHON_NAMES.get(n.lower(), n) for n in names) or "UNKNOWN"


def python_packages() -> list[dict]:
    pins = {}
    for name in ("backend/requirements-runtime.txt", "desktop/requirements-build.txt"):
        for line in (ROOT / name).read_text(encoding="utf-8").splitlines():
            line = line.split("#")[0].strip()
            if line:
                requirement = Requirement(line)
                pins[canonical(requirement.name)] = str(requirement.specifier)[2:]
    runtime = (ROOT / "backend/requirements-runtime.txt").read_text(encoding="utf-8")
    queue = [canonical(Requirement(x).name) for x in runtime.split()]
    queue += BUILD_EXTRAS
    found: dict[str, dict] = {}
    while queue:
        name = queue.pop()
        if name in found:
            continue
        try:
            dist = metadata.distribution(name)
        except metadata.PackageNotFoundError:
            raise SystemExit(
                f"{name} is not installed. Install the build requirements."
            ) from None
        if name in pins and dist.version != pins[name]:
            raise SystemExit(
                f"{name} {dist.version} is installed but {pins[name]} is pinned. "
                "Reinstall the build requirements."
            )
        meta = dist.metadata
        texts = [
            read(Path(dist.locate_file(f)))
            for f in sorted(dist.files or [], key=str)
            if ".dist-info" in str(f) and LICENCE_FILE.match(f.name)
        ]
        found[name] = entry(meta["Name"], dist.version, python_licence(meta), texts)
        if name in BUILD_EXTRAS:
            continue  # Their own dependencies only serve the build.
        for raw in dist.requires or []:
            requirement = Requirement(raw)
            if requirement.marker is None or any(
                requirement.marker.evaluate({"sys_platform": s, "platform_system": p, "extra": ""})
                for s, p in (("win32", "Windows"), ("linux", "Linux"))
            ):
                queue.append(canonical(requirement.name))
    found["pyinstaller"]["name"] = "PyInstaller (bootloader and runtime hooks)"
    return [interpreter()] + sorted(found.values(), key=key)


def interpreter() -> dict:
    version = f"{sys.version_info.major}.{sys.version_info.minor}"
    for path in (
        Path(sys.base_prefix) / "LICENSE.txt",
        Path(sys.base_prefix) / "lib" / f"python{version}" / "LICENSE.txt",
    ):
        if path.is_file():
            return entry("CPython", sys.version.split()[0], "PSF-2.0", [read(path)])
    return entry("CPython", sys.version.split()[0], "PSF-2.0", [])


def npm_packages() -> list[dict]:
    frontend = ROOT / "frontend"
    lock = json.loads((frontend / "package-lock.json").read_text(encoding="utf-8"))
    found = {}
    for path, info in lock["packages"].items():
        if not path or (info.get("dev") and path not in NPM_EXTRAS):
            continue
        folder = frontend / path
        if not (folder / "package.json").is_file():
            if info.get("optional"):
                continue
            raise SystemExit(f"{path} is not installed. Run npm ci in frontend/.")
        package = json.loads((folder / "package.json").read_text(encoding="utf-8"))
        if package["version"] != info["version"]:
            raise SystemExit(f"{path} differs from the lock file. Run npm ci.")
        name = path.rsplit("node_modules/", 1)[1]
        found[name, info["version"]] = entry(
            name, info["version"], str(package.get("license", "UNKNOWN")), texts_in(folder)
        )
    return sorted(found.values(), key=key)


def crates() -> list[dict]:
    """Crates linked into the shell: normal dependencies, without macros."""
    cargo = shutil.which("cargo") or str(Path.home() / ".cargo/bin/cargo")
    found = {}
    for target in CRATE_TARGETS:
        out = subprocess.run(
            [cargo, "metadata", "--locked", "--format-version", "1", "--filter-platform", target],
            cwd=ROOT / "desktop/src-tauri",
            capture_output=True,
            check=True,
        ).stdout
        data = json.loads(out)
        packages = {p["id"]: p for p in data["packages"]}
        nodes = {n["id"]: n for n in data["resolve"]["nodes"]}
        seen, queue = set(), [data["resolve"]["root"]]
        while queue:
            ident = queue.pop()
            package = packages[ident]
            if ident in seen or any("proc-macro" in t["kind"] for t in package["targets"]):
                continue
            seen.add(ident)
            queue += [
                d["pkg"]
                for d in nodes[ident]["deps"]
                if any(k["kind"] is None for k in d["dep_kinds"])
            ]
        seen.discard(data["resolve"]["root"])
        for ident in seen:
            p = packages[ident]
            folder = Path(p["manifest_path"]).parent
            licence = p["license"] or f"See file: {p['license_file']}"
            texts = texts_in(folder)
            if p["license_file"] and not texts and (folder / p["license_file"]).is_file():
                texts = [read(folder / p["license_file"])]
            item = entry(p["name"], p["version"], licence, texts)
            item["authors"] = ", ".join(p["authors"])
            found[p["name"], p["version"]] = item
    return sorted(found.values(), key=key)


def canonical(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def key(item: dict):
    return item["name"].lower(), item["version"]


def entry(name, version, licence, texts) -> dict:
    return {"name": name, "version": version, "licence": licence, "texts": texts}


def render() -> str:
    groups = [
        ("Python backend", python_packages()),
        ("Interface (npm)", npm_packages()),
        ("Desktop shell (Rust crates)", crates()),
    ]
    numbers: dict[str, int] = {}
    bodies: list[str] = []
    tables = []
    other, missing = [], []
    for title, items in groups:
        rows = ["| Name | Version | Licence | Texts |", "| --- | --- | --- | --- |"]
        for item in items:
            refs = []
            for text in item["texts"]:
                digest = hashlib.sha256(" ".join(text.split()).encode()).hexdigest()
                if digest not in numbers:
                    bodies.append(text)
                    numbers[digest] = len(bodies)
                refs.append(f"[{numbers[digest]}](#text-{numbers[digest]})")
            label = f"{item['name']} {item['version']}: {item['licence']}"
            if not accepted(item["licence"]):
                other.append(label)
            if not refs:
                authors = item.get("authors")
                missing.append(label + (f" (authors: {authors})" if authors else ""))
            rows.append(
                f"| {item['name']} | {item['version']} | {item['licence']} | "
                f"{', '.join(dict.fromkeys(refs)) or 'none shipped'} |"
            )
        tables.append(f"## {title}\n\n" + "\n".join(rows))

    def listed(values):
        return "\n".join(f"- {v}" for v in values) or "None."

    intro = (
        "Centrale is MIT licensed. Its installers also contain the software below, "
        "which keeps its own licences. This file is written by "
        "`scripts/third_party_notices.py`; do not edit it by hand."
    )
    notes = (
        "The Python licence text (in the CPython row) also covers the libraries Python "
        "is built with on Windows, such as OpenSSL, libffi, SQLite and the Microsoft "
        "C runtime. The PyInstaller bootloader is GPL-2.0 with an exception that lets "
        "programs built with it use any licence. MPL-2.0 crates are used unchanged; "
        "their source is on https://crates.io/. The Linux packages also carry system "
        "libraries from the build machine, under their own licences, which this list "
        "does not name."
    )
    parts = [
        "# Third-party notices",
        intro,
        notes,
        "## Licences to look at\n\nNot in the usual permissive set:\n\n" + listed(other),
        "## Without a licence file\n\nThe package declares a licence but ships no text:\n\n"
        + listed(missing),
        *tables,
        "## Licence texts",
    ]
    for number, body in enumerate(bodies, 1):
        fence = "`" * max([3] + [len(m) + 1 for m in re.findall(r"`{3,}", body)])
        parts.append(f"### Text {number}\n\n{fence}text\n{body}\n{fence}")
    return "\n\n".join(parts) + "\n"


def main() -> int:
    text = render()
    if "--check" in sys.argv[1:]:
        current = OUT.read_text(encoding="utf-8") if OUT.is_file() else ""
        if current != text:
            print(f"{OUT.name} is out of date. Run this script and commit the result.")
            return 1
        return 0
    OUT.write_text(text, encoding="utf-8", newline="\n")
    print(f"Wrote {OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
