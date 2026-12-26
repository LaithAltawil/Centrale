"""Read-only view of a project's history: commits, refs and one commit's changes.

Every git call here only reads. The one exception is fetch, which hands over to
github.fetch_origin and moves nothing but refs/remotes/origin.
"""

import asyncio
import os
import re
import subprocess
from pathlib import Path

from . import github, providers, workspace

_TIMEOUT = 30
_MAX_OUTPUT = 8 * 1024 * 1024
_MAX_COMMITS = 500
_MAX_FILES = 300
_MAX_PATCH = 400_000
_MAX_SUBJECT = 500
_MAX_BODY = 20000
_SHA = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")
_DIFF = ("diff-tree", "-r", "-M", "--no-commit-id", "--no-ext-diff", "--no-textconv")
_STATUS = {
    "A": "added",
    "C": "copied",
    "D": "deleted",
    "M": "modified",
    "R": "renamed",
    "T": "type changed",
}


class GitGraphError(ValueError):
    """The history could not be read. The message is safe to show."""


async def _git(root: Path, *args: str, limit: int = _MAX_OUTPUT) -> tuple[int, str, bool, str]:
    """Run one reading git command: (exit code, output, cut short, error text)."""
    env = workspace._git_env()
    env.update(
        # Reading must not refresh the index or download missing objects.
        GIT_OPTIONAL_LOCKS="0",
        GIT_NO_LAZY_FETCH="1",
        GIT_ALLOW_PROTOCOL="none",
    )
    options: dict = (
        {"creationflags": subprocess.CREATE_NO_WINDOW}
        if os.name == "nt"
        else {"start_new_session": True}
    )
    try:
        proc = await asyncio.create_subprocess_exec(
            *workspace._git_cmd("--no-pager", *args),
            cwd=root,
            env=env,
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            **options,
        )
    except (OSError, ValueError) as exc:
        raise GitGraphError("Could not start Git. Check that it is installed.") from exc

    async def read() -> tuple[bytes, bool, bytes]:
        errors = asyncio.create_task(proc.stderr.read(65536))
        data = bytearray()
        while len(data) <= limit and (chunk := await proc.stdout.read(65536)):
            data += chunk
        if len(data) > limit:
            workspace._kill_process_tree(proc)
        await proc.wait()
        return bytes(data[:limit]), len(data) > limit, await errors

    try:
        out, cut, err = await asyncio.wait_for(read(), _TIMEOUT)
    except TimeoutError as exc:
        raise GitGraphError("Git did not answer in time. Try again.") from exc
    finally:
        if proc.returncode is None:
            workspace._kill_process_tree(proc)
    return (
        proc.returncode or 0,
        out.decode("utf-8", errors="replace"),
        cut,
        err.decode("utf-8", errors="replace"),
    )


async def _read(root: Path, *args: str) -> str:
    code, out, cut, _ = await _git(root, *args)
    if cut:
        raise GitGraphError("This history is too large to show.")
    if code != 0:
        raise GitGraphError("Git could not read this repository. Check it and try again.")
    return out


async def _check(root: Path) -> None:
    if not root.is_dir():
        raise GitGraphError("The project folder was not found. Check the project.")
    code, _, _, err = await _git(root, "rev-parse", "--git-dir")
    if code == 0:
        return
    if "dubious ownership" in err:
        raise GitGraphError(
            "Git does not trust this folder because another user owns it. "
            "Change the owner of the folder and try again."
        )
    raise GitGraphError("This project is not a Git repository. Run 'git init' in it first.")


def _text(value: str, limit: int) -> str:
    return providers.redact(value)[:limit]


async def _dirty(root: Path) -> int | None:
    """Number of changed files, or None when it cannot be told safely."""
    try:
        keys = (await _read(root, "config", "--list", "--name-only")).splitlines()
        # status would run these programs on changed files.
        if any(re.fullmatch(r"filter\..*\.(clean|process)", k, re.I) for k in keys):
            return None
        out = await _read(
            root, "status", "--porcelain", "-z", "--no-renames", "--ignore-submodules=all"
        )
    except GitGraphError:
        return None
    return sum(1 for entry in out.split("\0") if entry)


async def _refs(root: Path) -> tuple[dict[str, list[dict]], str]:
    """Refs by commit, and the branch origin calls its default (or "")."""
    out = await _read(
        root,
        "for-each-ref",
        "--format=%(refname)%00%(objectname)%00%(*objectname)%00%(symref)",
        "refs/heads",
        "refs/remotes",
        "refs/tags",
    )
    kinds = {"heads": "branch", "remotes": "remote", "tags": "tag"}
    found: dict[str, list[dict]] = {}
    default = ""
    for line in out.splitlines():
        ref, sha, peeled, target = line.split("\0")
        _, group, name = ref.split("/", 2)
        if target:
            if ref == "refs/remotes/origin/HEAD":
                default = target.removeprefix("refs/remotes/origin/")
            continue
        found.setdefault(peeled or sha, []).append({"name": name, "kind": kinds[group]})
    return found, default


def _default_branch(refs: dict[str, list[dict]], origin: str, current: str | None) -> str:
    names = {r["name"] for at in refs.values() for r in at if r["kind"] == "branch"}
    names |= {
        r["name"].removeprefix("origin/")
        for at in refs.values()
        for r in at
        if r["kind"] == "remote" and r["name"].startswith("origin/")
    }
    return next((n for n in (origin, "main", "master", "trunk") if n in names), current or "")


def _run_of(ref: dict, runs: dict) -> dict | None:
    if ref["kind"] not in ("branch", "remote"):
        return None
    name = ref["name"]
    if ref["kind"] == "remote":
        name = name.removeprefix("origin/")
    info = runs.get(name)
    return {"id": info["run_id"], "objective": info["objective"]} if info else None


async def graph(root: Path | str, limit: int = 200, runs: dict | None = None) -> dict:
    """The newest commits of every branch and tag. Never raises for setup problems.

    `runs` maps a branch Centrale made to {run_id, objective}. An optional
    `commit` in it also marks that commit after the branch is gone.
    """
    root = Path(root)
    runs = runs or {}
    limit = max(1, min(int(limit), _MAX_COMMITS))
    result = {
        "available": False,
        "reason": "",
        "head": {"branch": None, "sha": ""},
        "default_branch": "",
        "dirty": None,
        "shallow": False,
        "repository": "",
        "web_url": "",
        "commits": [],
        "more": False,
    }
    try:
        await _check(root)
        head, branch, shallow, dirty, (refs, origin), repository = await asyncio.gather(
            _git(root, "rev-parse", "--verify", "--quiet", "HEAD^{commit}"),
            _git(root, "symbolic-ref", "--quiet", "--short", "HEAD"),
            _git(root, "rev-parse", "--is-shallow-repository"),
            _dirty(root),
            _refs(root),
            _origin(root),
        )
        sha = head[1].strip() if head[0] == 0 else ""
        current = branch[1].strip() if branch[0] == 0 else None
        out = ""
        if sha or refs:
            out = await _read(
                root,
                "log",
                "-z",
                "--date-order",
                f"--max-count={limit + 1}",
                "--encoding=UTF-8",
                "--no-show-signature",
                "--no-color",
                "--no-decorate",
                "--no-notes",
                "--format=%H%x00%P%x00%an%x00%aI%x00%s",
                *(["HEAD"] if sha else []),
                "--branches",
                "--remotes",
                "--tags",
                "--",
            )
    except GitGraphError as exc:
        return result | {"reason": str(exc)}
    if sha:
        refs.setdefault(sha, []).insert(0, {"name": "HEAD", "kind": "head"})
    made = {info["commit"]: info for info in runs.values() if info.get("commit")}
    fields = out.split("\0")
    commits = []
    for at in range(0, len(fields) - 4, 5):
        key, parents, author, date, subject = fields[at : at + 5]
        commit = {
            "sha": key,
            "parents": parents.split(),
            "author": _text(author, 200),
            "date": date,
            "subject": _text(subject, _MAX_SUBJECT),
            "refs": [],
        }
        for ref in refs.get(key, []):
            run = _run_of(ref, runs)
            commit["refs"].append(ref | ({"run": run} if run else {}))
        if key in made:
            info = made[key]
            commit["run"] = {"id": info["run_id"], "objective": info["objective"]}
        commits.append(commit)
    return result | {
        "available": True,
        "reason": "" if commits else "This repository has no commits yet.",
        "head": {"branch": current, "sha": sha},
        "default_branch": _default_branch(refs, origin, current),
        "dirty": dirty,
        "shallow": shallow[1].strip() == "true",
        "repository": repository,
        "web_url": f"https://github.com/{repository}" if repository else "",
        "commits": commits[:limit],
        "more": len(commits) > limit,
    }


async def _origin(root: Path) -> str:
    try:
        return await github._repository(root)
    except github.GitHubError:
        return ""


async def fetch(root: Path | str, limit: int = 200, runs: dict | None = None) -> dict:
    """Get new commits from GitHub, then return the graph. Raises GitHubError."""
    await github.fetch_origin(Path(root))
    return await graph(root, limit, runs)


def _files(numstat: str, names: str) -> list[dict]:
    """Join `--numstat -z` and `--name-status -z`, which list files in one order."""
    counts = []
    fields = iter(numstat.split("\0"))
    for field in fields:
        if not field:
            continue
        added, removed, path = field.split("\t", 2)
        if not path:  # a rename: the old and new path follow
            next(fields), next(fields)
        counts.append([None if n == "-" else int(n) for n in (added, removed)])
    files = []
    fields = iter(names.split("\0"))
    for letter in fields:
        if not letter:
            continue
        path = next(fields)
        old = ""
        if letter[0] in "RC":
            old, path = path, next(fields)
        files.append({"path": path, "status": _STATUS.get(letter[0], "changed"), "old_path": old})
    if len(files) != len(counts):
        raise GitGraphError("Git gave an unreadable answer for this commit.")
    return [
        f | {"added": added, "removed": removed}
        for f, (added, removed) in zip(files, counts, strict=True)
    ]


def _is_secret(path: str) -> bool:
    return bool(path) and workspace._is_secret_path(path.casefold().split("/"))


async def commit(root: Path | str, sha: str) -> dict:
    """One commit with its files and patch. A merge is compared with its first parent."""
    if not isinstance(sha, str) or not _SHA.fullmatch(sha):
        raise GitGraphError("Invalid commit id.")
    root = Path(root)
    if not root.is_dir():
        await _check(root)
    (code, kind, _, _), (failed, out, cut, _) = await asyncio.gather(
        _git(root, "cat-file", "-t", sha),
        _git(
            root,
            "log",
            "-1",
            "--encoding=UTF-8",
            "--no-show-signature",
            "--no-color",
            "--no-decorate",
            "--no-notes",
            "--no-patch",
            "--format=%P%x00%an%x00%aI%x00%s%x00%b",
            sha,
            "--",
        ),
    )
    if code != 0 or kind.strip() != "commit":
        await _check(root)
        raise GitGraphError("This commit is not in the repository. Reload the page.")
    if failed or cut:
        raise GitGraphError("Git could not read this commit. Check the repository and try again.")
    parents, author, date, subject, body = out.split("\0", 4)
    result = {
        "sha": sha,
        "parents": parents.split(),
        "author": _text(author, 200),
        "date": date,
        "subject": _text(subject, _MAX_SUBJECT),
        "body": _text(body.strip(), _MAX_BODY),
        "files": [],
        "patch": "",
        "truncated": False,
        "note": "",
    }
    if result["parents"]:
        trees = (result["parents"][0], sha)
    else:
        raw = await _read(root, "cat-file", "commit", sha)
        if re.search(r"^parent ", raw.split("\n\n", 1)[0], re.M):
            return result | {
                "note": "This copy of the repository stops here, so the changes are not known."
            }
        trees = ("--root", sha)
    numstat, names = await asyncio.gather(
        _read(root, *_DIFF, "--numstat", "-z", *trees),
        _read(root, *_DIFF, "--name-status", "-z", *trees),
    )
    files = _files(numstat, names)
    hidden = set()
    for item in files:
        if _is_secret(item["path"]) or _is_secret(item["old_path"]):
            hidden |= {p for p in (item["path"], item["old_path"]) if p}
            item["hidden"] = True
    patch, cut = "", False
    if len(hidden) <= 100:
        # Read a little past the limit, so a key on the edge is still recognised.
        _, patch, cut, _ = await _git(
            root,
            "-c",
            "core.quotePath=false",
            *_DIFF,
            "-p",
            "--no-color",
            "--submodule=short",
            *trees,
            "--",
            ":(top)",
            *(f":(top,exclude,literal){path}" for path in sorted(hidden)),
            limit=_MAX_PATCH + 65536,
        )
        patch = providers.redact(patch)
        if len(patch) > _MAX_PATCH:
            patch, cut = patch[:_MAX_PATCH], True
        if cut:
            patch = patch[: patch.rfind("\n") + 1]
    return result | {
        "files": [
            f | {"path": _text(f["path"], 1000), "old_path": _text(f["old_path"], 1000)}
            for f in files[:_MAX_FILES]
        ],
        "patch": patch,
        "truncated": cut or len(files) > _MAX_FILES or len(hidden) > 100,
    }
