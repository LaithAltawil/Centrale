"""Disposable snapshots for trusted local repositories.

A worktree shares Git metadata. The invoking provider must enforce read-only
access and sandboxing. Filename and pattern checks reduce accidental leaks but
cannot detect arbitrary obfuscated secrets.
"""

import asyncio
import os
import re
import shutil
import signal
import subprocess
import tempfile
import time
from contextlib import asynccontextmanager
from pathlib import Path

_MAX_PATCH_BYTES = 2 * 1024 * 1024
_MAX_VERIFIER_STREAM_BYTES = 4 * 1024 * 1024

_SECRET_FILES = frozenset(
    {
        "secrets",
        ".envrc",
        ".git-credentials",
        ".aws",
        "keys",
        ".ssh",
        "id_rsa",
        "id_ed25519",
        "id_ecdsa",
        "id_dsa",
        ".npmrc",
        ".netrc",
        "credentials.json",
        ".pgpass",
        ".pypirc",
        ".htpasswd",
        "terraform.tfstate",
        "secrets.yaml",
        "secrets.json",
        "token.json",
        "auth.json",
    }
)

_SECRET_SUFFIXES = (
    ".env",
    ".pem",
    ".key",
    ".p12",
    ".pfx",
    ".ppk",
    ".tfvars",
    ".jks",
    ".keystore",
    ".kdbx",
)

_TEMPLATE_ENV_FILES = frozenset({".env.example", ".env.sample", ".env.template"})
# Directory names that are common for source code. A *file* with one of these
# names is still treated as a secret, as are data and key files inside them.
_SECRET_DIR_NAMES = frozenset({"keys", "secrets"})
_SECRET_DIR_HARMLESS = frozenset({"readme", "license", ".gitkeep", ".gitignore"})
_SECRET_DIR_SUFFIXES = (
    ".asc",
    ".gpg",
    ".pgp",
    ".der",
    ".p8",
    ".pk8",
    ".json",
    ".yaml",
    ".yml",
    ".toml",
    ".ini",
    ".cfg",
    ".conf",
    ".properties",
    ".xml",
    ".txt",
    "_rsa",
    "_ed25519",
    "_ecdsa",
    "_dsa",
)

_SECRET_SUBPATHS = (
    (".kube", "config"),
    (".docker", "config.json"),
)

_SECRET_PATTERNS = (
    ("api_key", re.compile(r"\bsk-[A-Za-z0-9_-]+")),
    ("aws_access_key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("slack_token", re.compile(r"\bxox[baprs]-[A-Za-z0-9-]+")),
    ("private_key", re.compile(r"-----BEGIN [^\n]*PRIVATE KEY-----")),
    ("bearer_token", re.compile(r"\bBearer\s+\S+")),
    ("url_basic_auth", re.compile(r"://[^/\s:@]+:[^/\s@]+@")),
)

_BRANCH_NAME_RE = re.compile(r"^[A-Za-z0-9._/-]{1,80}$")

_SHELL_EXECUTABLES = frozenset(
    {
        "cmd",
        "powershell",
        "pwsh",
        "bash",
        "sh",
        "zsh",
        "wsl",
        "fish",
        "csh",
        "tcsh",
        "ksh",
        "dash",
    }
)

_ALLOWED_VERIFIER_EXECUTABLES = frozenset(
    {
        "pytest",
        "python",
        "python3",
        "ruff",
        "mypy",
        "pyright",
        "npm",
        "npx",
        "node",
        "cargo",
        "rustc",
        "go",
        "git",
    }
)

_HOME_VARIABLES = {
    "HOME": "home",
    "USERPROFILE": "home",
    "APPDATA": "home/AppData/Roaming",
    "LOCALAPPDATA": "home/AppData/Local",
    "XDG_CONFIG_HOME": "home/.config",
    "XDG_DATA_HOME": "home/.local/share",
    "XDG_CACHE_HOME": "home/.cache",
    "XDG_STATE_HOME": "home/.local/state",
}

_VERIFIER_ENV_KEYS = frozenset(
    {
        "PATH",
        "SYSTEMROOT",
        "COMSPEC",
        "PATHEXT",
        "TEMP",
        "TMP",
        "HOME",
        "USERPROFILE",
        "APPDATA",
        "LOCALAPPDATA",
        "XDG_CONFIG_HOME",
        "XDG_DATA_HOME",
        "XDG_CACHE_HOME",
        "LANG",
        "LC_ALL",
        "TERM",
        "NO_COLOR",
        "VIRTUAL_ENV",
        "CARGO_HOME",
        "RUSTUP_HOME",
        "GOPATH",
        "GOCACHE",
    }
)


def _has_control_chars(value: str) -> bool:
    return any(ord(c) < 32 or ord(c) == 127 for c in value)


def _is_secret_path(parts: list[str]) -> bool:
    for idx, part in enumerate(parts):
        is_dir = idx < len(parts) - 1
        if part in _TEMPLATE_ENV_FILES or (is_dir and part in _SECRET_DIR_NAMES):
            continue
        if (
            part.startswith(".env.")
            or part.endswith(_SECRET_SUFFIXES)
            or part in _SECRET_FILES
            or (part.startswith("service-account") and part.endswith(".json"))
        ):
            return True
    name = parts[-1]
    if _SECRET_DIR_NAMES.intersection(parts[:-1]) and name not in _SECRET_DIR_HARMLESS:
        extensionless = "." not in name.lstrip(".")
        if extensionless or name.endswith(_SECRET_DIR_SUFFIXES) or "private" in name:
            return True
    for idx in range(len(parts) - 1):
        if (parts[idx], parts[idx + 1]) in _SECRET_SUBPATHS:
            return True
    return False


def _git_env() -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("GIT_")}
    env.update(
        GIT_CONFIG_NOSYSTEM="1",
        GIT_CONFIG_GLOBAL=os.devnull,
        GIT_NO_REPLACE_OBJECTS="1",
        GIT_TERMINAL_PROMPT="0",
    )
    return env


def _git_cmd(*args: str) -> list[str]:
    git = shutil.which("git")
    if not git:
        raise ValueError("Git is required for repository workspaces")
    return [
        git,
        "-c",
        f"core.hooksPath={os.devnull}",
        "-c",
        "core.fsmonitor=false",
        "-c",
        "submodule.recurse=false",
        "-c",
        "core.symlinks=false",
        # Patches must carry the exact bytes, whatever the repository prefers.
        "-c",
        "core.autocrlf=false",
        "-c",
        "core.quotePath=true",
        "-c",
        "apply.ignoreWhitespace=no",
        *args,
    ]


def _git_exec(
    root,
    *args: str,
    input_data: bytes | None = None,
    check: bool = True,
    error_message: str = (
        "Git workspace operation failed. Check the repository and its HEAD."
    ),
    index: str = "",
) -> subprocess.CompletedProcess[bytes]:
    cmd = _git_cmd(*args)
    env = _git_env()
    if index:
        env["GIT_INDEX_FILE"] = index
    kwargs: dict = {
        "cwd": root,
        "env": env,
        "check": check,
        "capture_output": True,
        "timeout": 90,
    }
    if input_data is None:
        kwargs["stdin"] = subprocess.DEVNULL
    else:
        kwargs["input"] = input_data
    try:
        return subprocess.run(cmd, **kwargs)  # noqa: S603 - fixed git binary and arg array
    except (OSError, subprocess.SubprocessError) as exc:
        raise ValueError(error_message) from exc


def _git(root, *args, index: str = ""):
    return _git_exec(root, *args, index=index).stdout


def _git_with_input(root, data: bytes, *args) -> bytes:
    return _git_exec(
        root,
        *args,
        input_data=data,
        error_message="Git workspace operation failed. Check the patch and repository state.",
    ).stdout


def _git_exit_code(root, *args) -> int:
    return _git_exec(root, *args, check=False).returncode


def _snapshot(workspace, revision=""):
    if (
        not isinstance(workspace, str)
        or not workspace
        or _has_control_chars(workspace)
        or workspace.startswith(("\\\\", "//"))
    ):
        raise ValueError("Select an absolute local repository root")
    root = Path(workspace)
    if (
        not root.is_absolute()
        or root.drive.startswith("\\\\")
        or root == root.parent
        or ".." in root.parts
    ):
        raise ValueError("Select an absolute local repository root")
    try:
        if not root.is_dir() or root.resolve(strict=True) != root:
            raise ValueError("Workspace must be an existing directory without links")
    except OSError as exc:
        raise ValueError("Cannot access workspace") from exc
    top = _git(root, "rev-parse", "--show-toplevel").decode().rstrip("\r\n")
    if Path(top) != root:
        raise ValueError("Select the repository root, not a subdirectory")
    if revision and not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", revision):
        raise ValueError("Invalid workspace revision")
    revision = (
        _git(root, "rev-parse", "--verify", f"{revision or 'HEAD'}^{{commit}}")
        .decode()
        .strip()
    )
    keys = (
        _git(root, "config", "--list", "--name-only")
        .decode(errors="surrogateescape")
        .splitlines()
    )
    if any(
        re.fullmatch(r"filter\..*\.(clean|smudge|process)", key, re.IGNORECASE)
        for key in keys
    ):
        raise ValueError("Workspace contains configured checkout filters")
    for entry in _git(root, "ls-tree", "-rz", revision).split(b"\0"):
        if not entry:
            continue
        meta, name = entry.split(b"\t", 1)
        if not meta.startswith((b"100644 ", b"100755 ")):
            raise ValueError(
                "Workspaces with tracked links or submodules are unsupported"
            )
        parts = name.decode(errors="surrogateescape").casefold().split("/")
        for part in parts:
            if part in {"", ".", "..", ".git"} or "\\" in part or ":" in part:
                raise ValueError("Unsafe tracked path")
        if _is_secret_path(parts):
            raise ValueError(
                "Workspace contains a tracked environment or credential file"
            )
    return root, revision


async def validate_workspace(workspace: str) -> str:
    if workspace:
        _, revision = await asyncio.to_thread(_snapshot, workspace)
        return revision
    return ""


async def _finish(func, *args):
    """Do not race cancellation against Git registration or temporary cleanup."""
    worker = asyncio.create_task(asyncio.to_thread(func, *args))
    cancelled = False
    while not worker.done():
        try:
            await asyncio.shield(worker)
        except asyncio.CancelledError:
            cancelled = True
    result = worker.result()
    if cancelled:
        raise asyncio.CancelledError
    return result


@asynccontextmanager
async def isolated(workspace: str, revision: str = ""):
    snapshot = (
        await asyncio.to_thread(_snapshot, workspace, revision) if workspace else None
    )
    temp = tempfile.TemporaryDirectory(prefix="centrale-")
    cwd = Path(temp.name) / "checkout"
    try:
        if snapshot:
            root, revision = snapshot
            await _finish(_git, root, "worktree", "add", "--detach", str(cwd), revision)
        else:
            cwd.mkdir()
        yield cwd
    finally:
        try:
            if snapshot and (cwd / ".git").is_file():
                await _finish(
                    _git, snapshot[0], "worktree", "remove", "--force", str(cwd)
                )
        finally:
            await _finish(temp.cleanup)


def _normalize_rel_path(raw: str, cwd_resolved: Path) -> str:
    if not raw or _has_control_chars(raw) or ":" in raw:
        raise ValueError(f"Unsafe changed path: {raw!r}")
    normalized = raw.replace("\\", "/")
    while normalized.startswith("./"):
        normalized = normalized[2:]
    if normalized.startswith("/") or normalized.endswith("/"):
        raise ValueError(f"Unsafe changed path: {raw!r}")
    parts = normalized.split("/")
    if any(part in {"", ".", ".."} for part in parts):
        raise ValueError(f"Path escapes workspace: {raw!r}")
    candidate = cwd_resolved.joinpath(*parts)
    try:
        if candidate.is_symlink():
            raise ValueError(f"Symlink change is not permitted: {normalized}")
        resolved = candidate.resolve(strict=False)
    except OSError as exc:
        raise ValueError(f"Cannot resolve path: {normalized}") from exc
    if not resolved.is_relative_to(cwd_resolved):
        raise ValueError(f"Path escapes workspace: {normalized}")
    return normalized


def _compile_allowed_pattern(pattern: str) -> re.Pattern[str]:
    if not isinstance(pattern, str) or not pattern.strip() or _has_control_chars(pattern):
        raise ValueError(f"Invalid allowed path pattern: {pattern!r}")
    norm = pattern.strip().replace("\\", "/")
    while norm.startswith("./"):
        norm = norm[2:]
    is_dir_prefix = norm.endswith("/")
    norm = norm.rstrip("/")
    if not norm or norm.startswith("/") or ":" in norm:
        raise ValueError(f"Invalid allowed path pattern: {pattern!r}")
    parts = norm.split("/")
    if any(part in {"", ".", ".."} for part in parts):
        raise ValueError(f"Invalid allowed path pattern: {pattern!r}")
    has_glob = any(ch in norm for ch in "*?[")
    if not has_glob:
        escaped = re.escape(norm)
        if is_dir_prefix:
            return re.compile(rf"^{escaped}/.*$")
        return re.compile(rf"^{escaped}(?:/.*)?$")
    out: list[str] = ["^"]
    i = 0
    length = len(norm)
    while i < length:
        if norm[i : i + 3] == "**/":
            out.append("(?:.*/)?")
            i += 3
        elif norm[i : i + 3] == "/**" and i + 3 == length:
            out.append("(?:/.*)?")
            i += 3
        elif norm[i : i + 2] == "**":
            out.append(".*")
            i += 2
        elif norm[i] == "*":
            out.append("[^/]*")
            i += 1
        elif norm[i] == "?":
            out.append("[^/]")
            i += 1
        else:
            out.append(re.escape(norm[i]))
            i += 1
    if is_dir_prefix:
        out.append("/.*")
    out.append("$")
    return re.compile("".join(out))


def scan_patch_secrets(patch_text: str) -> list[str]:
    hits: list[str] = []
    current_file = "<unknown>"
    line_no = 0
    in_hunk = False
    hunk_re = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,\d+)? @@")
    # Only "\n" ends a diff line; splitlines() would also break on form feeds.
    for raw_line in patch_text.split("\n"):
        if raw_line.startswith("diff --git "):
            in_hunk = False
            continue
        hunk_match = hunk_re.match(raw_line)
        if hunk_match:
            line_no = int(hunk_match.group(1))
            in_hunk = True
            continue
        if not in_hunk and raw_line.startswith("+++ "):
            current_file = raw_line[4:].rstrip("\t\r").removeprefix("b/")
            continue
        if raw_line.startswith("+"):
            content = raw_line[1:]
            for label, pattern in _SECRET_PATTERNS:
                if pattern.search(content):
                    hits.append(f"{label} in {current_file}:{line_no}")
            line_no += 1
        elif raw_line.startswith(" "):
            line_no += 1
    return hits


def _diff_index(
    cwd: Path, index: str, base: str, *args: str, pre=(), paths=()
) -> bytes:
    # Plumbing ignores diff.* presentation settings from the repository.
    return _git(
        cwd,
        "--literal-pathspecs",
        *pre,
        "diff-index",
        "--cached",
        "--no-color",
        "--no-ext-diff",
        "--no-textconv",
        "--src-prefix=a/",
        "--dst-prefix=b/",
        *args,
        base,
        "--",
        *paths,
        index=index,
    )


def _patch_text(cwd: Path, index: str, base: str, files: list[str]) -> str:
    """Return a git patch that survives text storage without losing bytes."""
    options = ("-p", "--binary", "--full-index")
    data = _diff_index(cwd, index, base, *options, "-M")
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        pass
    # Re-encode only the non-UTF-8 files as base85 binary patches. A global
    # attributes file is used because it never touches the repository.
    attributes = Path(index).with_name("binary-attributes")
    attributes.write_text("* -diff\n", encoding="ascii")
    as_binary = ("-c", f"core.attributesFile={attributes}")
    chunks = []
    for name in files:
        for pre in ((), as_binary):
            chunk = _diff_index(
                cwd, index, base, *options, "--no-renames", pre=pre, paths=(name,)
            )
            try:
                chunks.append(chunk.decode("utf-8"))
                break
            except UnicodeDecodeError:
                if pre:
                    raise ValueError(f"Cannot encode changes to {name}") from None
    return "".join(chunks)


def _capture_diff_sync(
    cwd: Path, allowed_paths: list[str] | None, baseline: str = ""
) -> dict:
    cwd_path = Path(cwd)
    try:
        cwd_resolved = cwd_path.resolve(strict=True)
    except OSError as exc:
        raise ValueError("Workspace directory does not exist") from exc
    if not cwd_resolved.is_dir():
        raise ValueError("Workspace path is not a directory")
    base = (
        _git(cwd_resolved, "rev-parse", "--verify", f"{baseline or 'HEAD'}^{{commit}}")
        .decode()
        .strip()
    )

    # A private index compares the files on disk with the baseline, so it does not
    # matter what the agent staged or committed.
    with tempfile.TemporaryDirectory(prefix="centrale-index-") as tmp:
        index = str(Path(tmp) / "index")
        _git(cwd_resolved, "read-tree", base, index=index)
        _git(cwd_resolved, "add", "-A", index=index)

        raw = _diff_index(cwd_resolved, index, base, "--raw", "-z", "--no-renames")
        tokens = raw.split(b"\0")
        files: list[str] = []
        for meta, name in zip(tokens[::2], tokens[1::2], strict=False):
            fields = meta.split()
            if len(fields) != 5 or not fields[0].startswith(b":"):
                raise ValueError("Unexpected git diff output")
            raw_path = name.decode("utf-8", errors="surrogateescape")
            rel_path = _normalize_rel_path(raw_path, cwd_resolved)
            if fields[1] == b"120000":
                raise ValueError(f"Symlink change is not permitted: {rel_path}")
            if fields[1] == b"160000":
                raise ValueError(f"Submodule change is not permitted: {rel_path}")
            files.append(rel_path)

        if allowed_paths:
            compiled = [_compile_allowed_pattern(p) for p in allowed_paths]
            disallowed = [
                f for f in files if not any(pat.match(f) for pat in compiled)
            ]
            if disallowed:
                raise ValueError(
                    f"Changes outside allowed paths: {', '.join(disallowed)}"
                )

        patch = _patch_text(cwd_resolved, index, base, files)
        # A cut patch cannot be applied downstream or exported, so fail instead.
        if len(patch.encode("utf-8")) > _MAX_PATCH_BYTES:
            raise ValueError("Changes exceed the 2 MiB patch limit")
        # Scan with every file shown as text so binary content is covered too.
        scanned = _diff_index(cwd_resolved, index, base, "-p", "--text", "--no-renames")

    return {
        "files": files,
        "patch": patch,
        "secret_hits": scan_patch_secrets(scanned.decode("utf-8", errors="replace")),
    }


async def capture_diff(
    cwd: Path, allowed_paths: list[str] | None = None, baseline: str = ""
) -> dict:
    return await _finish(_capture_diff_sync, Path(cwd), allowed_paths, baseline)


class PatchConflict(ValueError):
    """An upstream patch does not apply on top of the ones before it."""

    def __init__(self, task_id: str, applied: list[str]):
        super().__init__(
            f"Upstream changes conflict: the patch from task '{task_id}' does not "
            f"apply after the changes from {', '.join(applied) or 'the base commit'}"
        )
        self.task_id = task_id


def _apply_patch(cwd: Path, patch_text: str) -> None:
    """The only apply point. --index keeps ignored and binary files exact."""
    _git_with_input(
        cwd,
        patch_text.encode("utf-8"),
        "apply",
        "--index",
        "--binary",
        "--whitespace=nowarn",
        "-",
    )


def _apply_baseline_sync(cwd: Path, patches: list[tuple[str, str]]) -> str:
    head = _git(cwd, "rev-parse", "HEAD").decode().strip()
    applied: list[str] = []
    for task_id, patch in patches:
        if not patch:
            continue
        try:
            _apply_patch(cwd, patch)
        except ValueError:
            raise PatchConflict(task_id, applied) from None
        applied.append(task_id)
    if not applied:
        return head
    tree = _git(cwd, "write-tree").decode().strip()
    # An unreferenced commit: no hooks, no signing, and no branch or tag.
    commit = (
        _git(
            cwd,
            "-c",
            "user.name=Centrale",
            "-c",
            "user.email=centrale@local",
            "commit-tree",
            "--no-gpg-sign",
            tree,
            "-p",
            head,
            "-m",
            "Centrale upstream baseline",
        )
        .decode()
        .strip()
    )
    _git(cwd, "update-ref", "--no-deref", "HEAD", commit, head)
    return commit


async def apply_baseline(cwd: Path, patches: list[tuple[str, str]]) -> str:
    """Apply upstream (task_id, patch) pairs and return the commit to diff against."""
    return await _finish(_apply_baseline_sync, Path(cwd), patches)


def _validate_branch_name(branch_name: str) -> str:
    if (
        not isinstance(branch_name, str)
        or not branch_name
        or _has_control_chars(branch_name)
        or not _BRANCH_NAME_RE.fullmatch(branch_name)
        or ".." in branch_name
        or "@{" in branch_name
        or "//" in branch_name
        or branch_name.startswith(("-", "/"))
        or branch_name.endswith(("/", ".", ".lock"))
    ):
        raise ValueError(f"Invalid branch name: {branch_name!r}")
    for segment in branch_name.split("/"):
        if not segment or segment.startswith(".") or segment.endswith(".lock"):
            raise ValueError(f"Invalid branch name: {branch_name!r}")
    return branch_name


def _export_branch_sync(
    repo: str,
    base_revision: str,
    patch_text: str,
    branch_name: str,
    upstream: list[tuple[str, str]],
) -> dict:
    _validate_branch_name(branch_name)
    if not isinstance(patch_text, str) or not patch_text.strip():
        raise ValueError("Patch text must not be empty")
    commits = [
        (patch, f"Centrale exported patch (upstream task {task_id})")
        for task_id, patch in upstream
        if patch
    ]
    commits.append((patch_text, "Centrale exported patch"))
    if any(len(patch.encode("utf-8")) > _MAX_PATCH_BYTES for patch, _ in commits):
        raise ValueError("Patch text exceeds 2 MiB limit")

    root, revision = _snapshot(repo, base_revision)
    ref = f"refs/heads/{branch_name}"
    if _git_exit_code(root, "show-ref", "--verify", "--quiet", ref) == 0:
        raise ValueError(f"Branch already exists: {branch_name}")

    temp = tempfile.TemporaryDirectory(prefix="centrale-export-")
    cwd = Path(temp.name) / "checkout"
    try:
        _git(root, "worktree", "add", "--detach", str(cwd), revision)
        identity: list[str] = []
        if _git_exit_code(cwd, "config", "--local", "--get", "user.name") != 0:
            identity.extend(["-c", "user.name=Centrale"])
        if _git_exit_code(cwd, "config", "--local", "--get", "user.email") != 0:
            identity.extend(["-c", "user.email=centrale@local"])
        for patch, message in commits:
            _apply_patch(cwd, patch)
            _git(cwd, *identity, "commit", "-m", message)
        commit_sha = _git(cwd, "rev-parse", "HEAD").decode().strip()
        zero_oid = "0" * len(commit_sha)
        _git(root, "update-ref", "--no-deref", ref, commit_sha, zero_oid)
        return {
            "branch": branch_name,
            "commit": commit_sha,
            "base_revision": revision,
        }
    finally:
        try:
            if (cwd / ".git").is_file():
                _git(root, "worktree", "remove", "--force", str(cwd))
        finally:
            temp.cleanup()


async def export_branch(
    repo: str,
    base_revision: str,
    patch_text: str,
    branch_name: str,
    upstream: list[tuple[str, str]] | None = None,
) -> dict:
    return await _finish(
        _export_branch_sync,
        repo,
        base_revision,
        patch_text,
        branch_name,
        upstream or [],
    )


def _normalize_exe_name(exe: str) -> str:
    name = Path(exe).name.casefold()
    if os.name == "nt":
        for suffix in (".exe", ".cmd"):
            if name.endswith(suffix):
                name = name[: -len(suffix)]
                break
    return name


def _validate_verifier_argv(argv: list[str], timeout: int) -> list[str]:
    if isinstance(timeout, bool) or not isinstance(timeout, int) or not (1 <= timeout <= 600):
        raise ValueError("Timeout must be an integer between 1 and 600 seconds")
    if not isinstance(argv, list) or not argv:
        raise ValueError("Verifier command must be a non-empty argument list")
    for item in argv:
        if not isinstance(item, str) or _has_control_chars(item):
            raise ValueError("Verifier arguments must be strings without control characters")
    raw_exe = argv[0]
    if not raw_exe:
        raise ValueError("Verifier executable must not be empty")
    base = _normalize_exe_name(raw_exe)
    stem = Path(raw_exe).stem.casefold()
    if base in _SHELL_EXECUTABLES or stem in _SHELL_EXECUTABLES:
        raise ValueError(f"Shell executable is not allowed as verifier: {raw_exe}")
    if base not in _ALLOWED_VERIFIER_EXECUTABLES:
        raise ValueError(f"Verifier executable is not allowed: {raw_exe}")
    resolved = raw_exe if Path(raw_exe).is_absolute() else shutil.which(raw_exe)
    if not resolved:
        raise ValueError(f"Verifier executable not found: {raw_exe}")
    resolved_base = _normalize_exe_name(resolved)
    resolved_stem = Path(resolved).stem.casefold()
    if resolved_base in _SHELL_EXECUTABLES or resolved_stem in _SHELL_EXECUTABLES:
        raise ValueError(f"Resolved verifier is a disallowed shell: {resolved}")
    if resolved_base not in _ALLOWED_VERIFIER_EXECUTABLES:
        raise ValueError(f"Resolved verifier executable is not allowed: {resolved}")
    return [resolved, *argv[1:]]


async def _read_bounded(stream: asyncio.StreamReader | None, limit: int) -> tuple[bytes, bool]:
    if stream is None:
        return b"", False
    chunks: list[bytes] = []
    total = 0
    truncated = False
    while True:
        chunk = await stream.read(65536)
        if not chunk:
            break
        if total < limit:
            remaining = limit - total
            if len(chunk) > remaining:
                chunks.append(chunk[:remaining])
                total += remaining
                truncated = True
            else:
                chunks.append(chunk)
                total += len(chunk)
        else:
            truncated = True
    return b"".join(chunks), truncated


def _kill_process_tree(proc: asyncio.subprocess.Process) -> None:
    if proc.returncode is not None:
        return
    if os.name == "nt":
        taskkill = shutil.which("taskkill")
        if taskkill:
            try:
                subprocess.run(  # noqa: S603 - resolved system taskkill with integer PID
                    [taskkill, "/T", "/F", "/PID", str(int(proc.pid))],
                    check=False,
                    capture_output=True,
                    stdin=subprocess.DEVNULL,
                    timeout=15,
                    creationflags=subprocess.CREATE_NO_WINDOW,
                )
            except (OSError, subprocess.SubprocessError):
                pass
    else:
        try:
            os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
        except (OSError, ProcessLookupError):
            pass
    if proc.returncode is None:
        try:
            proc.kill()
        except ProcessLookupError:
            pass


def _disposable_home_env(home: Path) -> dict[str, str]:
    """Point every per-user location at an empty directory.

    Toolchains installed under the real home are still named explicitly, so that
    rustup, cargo, go and `pip install --user` packages keep working.
    """
    env = {k: v for k, v in os.environ.items() if k.upper() in _VERIFIER_ENV_KEYS}
    env = {k: v for k, v in env.items() if k.upper() not in _HOME_VARIABLES}
    for name, folder in _HOME_VARIABLES.items():
        target = home / folder
        target.mkdir(parents=True, exist_ok=True)
        env[name] = str(target)
    real = Path.home()
    user_base = (
        Path(os.environ.get("APPDATA") or real / "AppData/Roaming") / "Python"
        if os.name == "nt"
        else real / ".local"
    )
    present = {k.upper() for k in env}
    for name, folder in (
        ("RUSTUP_HOME", real / ".rustup"),
        ("CARGO_HOME", real / ".cargo"),
        ("GOPATH", real / "go"),
        ("PYTHONUSERBASE", user_base),
    ):
        if name not in present and folder.is_dir():
            env[name] = str(folder)
    return env


def _decode_stream(data: bytes, truncated: bool) -> str:
    text = data.decode("utf-8", errors="replace")
    if truncated:
        text += "\n... [output truncated at 4 MiB]\n"
    return text


async def run_verifier(cwd: Path, argv: list[str], timeout: int = 120) -> dict:
    """Run an allowlisted command with a disposable home directory.

    This is not a sandbox. The command runs as the current user, with network
    access, and can still read any file that user can read by its real path.
    """
    resolved_argv = _validate_verifier_argv(argv, timeout)
    cwd_path = Path(cwd)
    if not cwd_path.is_dir():
        raise ValueError("Verifier working directory does not exist")
    with tempfile.TemporaryDirectory(
        prefix="centrale-home-", ignore_cleanup_errors=True
    ) as home:
        env = _disposable_home_env(Path(home))
        return await _run_verifier_process(cwd_path, argv, resolved_argv, env, timeout)


async def _run_verifier_process(
    cwd_path: Path,
    argv: list[str],
    resolved_argv: list[str],
    env: dict[str, str],
    timeout: int,
) -> dict:
    options: dict = {}
    if os.name == "nt":
        options["creationflags"] = (
            subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP
        )
    else:
        options["start_new_session"] = True

    start = time.monotonic()
    proc = await asyncio.create_subprocess_exec(
        *resolved_argv,
        cwd=str(cwd_path),
        env=env,
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        **options,
    )
    stdout_task = asyncio.create_task(
        _read_bounded(proc.stdout, _MAX_VERIFIER_STREAM_BYTES)
    )
    stderr_task = asyncio.create_task(
        _read_bounded(proc.stderr, _MAX_VERIFIER_STREAM_BYTES)
    )
    timed_out = False
    try:
        await asyncio.wait_for(proc.wait(), timeout=timeout)
    except TimeoutError:
        timed_out = True
        _kill_process_tree(proc)
        await proc.wait()
    except BaseException:
        _kill_process_tree(proc)
        await proc.wait()
        for task in (stdout_task, stderr_task):
            task.cancel()
        await asyncio.gather(stdout_task, stderr_task, return_exceptions=True)
        raise

    if timed_out:
        for task in (stdout_task, stderr_task):
            if not task.done():
                try:
                    await asyncio.wait_for(asyncio.shield(task), timeout=2)
                except TimeoutError:
                    task.cancel()
    stdout_res, stderr_res = await asyncio.gather(
        stdout_task, stderr_task, return_exceptions=True
    )
    stdout_bytes, stdout_trunc = (
        stdout_res if isinstance(stdout_res, tuple) else (b"", False)
    )
    stderr_bytes, stderr_trunc = (
        stderr_res if isinstance(stderr_res, tuple) else (b"", False)
    )
    duration_ms = int((time.monotonic() - start) * 1000)
    exit_code = -1 if timed_out else (proc.returncode if proc.returncode is not None else -1)
    return {
        "argv": list(argv),
        "exit_code": exit_code,
        "stdout": _decode_stream(stdout_bytes, stdout_trunc),
        "stderr": _decode_stream(stderr_bytes, stderr_trunc),
        "passed": (not timed_out and exit_code == 0),
        "timed_out": timed_out,
        "duration_ms": duration_ms,
    }
