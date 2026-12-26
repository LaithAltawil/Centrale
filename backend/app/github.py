"""GitHub issues and draft pull requests, using the user's own git and gh.

Centrale never reads a GitHub login: gh and git's credential helper keep it.
Issue text is written by other people. It is returned as data and nothing here
acts on it.
"""

import asyncio
import json
import os
import re
import subprocess
from pathlib import Path

from . import providers, workspace

_TIMEOUT = 90
_MAX_OUTPUT = 8 * 1024 * 1024
_MAX_ITEMS = 50
_MAX_ISSUE_BODY = 20000
_MAX_TITLE = 200
_MAX_BODY = 60000

_RISKY_KEY = re.compile(
    r"core\.(sshcommand|askpass|gitproxy|alternaterefscommand)"
    r"|credential\.(.*\.)?helper|hook\..*\.command"
    r"|remote\..*\.(uploadpack|receivepack|vcs|proxy)"
    r"|http\.(.*\.)?(proxy|sslverify|sslcainfo|sslcapath)"
    r"|url\..*\.(insteadof|pushinsteadof)",
    re.IGNORECASE,
)
_REMOTE = re.compile(
    r"(?:https://(?:[^@/\s]+@)?github\.com/|git@github\.com:"
    r"|ssh://git@github\.com(?::22)?/|ssh://git@ssh\.github\.com:443/)"
    r"(?P<owner>[A-Za-z0-9][A-Za-z0-9-]*)/(?P<name>[A-Za-z0-9._-]+?)(?:\.git)?/?",
    re.IGNORECASE,
)
_BRANCH = re.compile(r"[A-Za-z0-9._/-]{1,80}")

_NO_GH = "GitHub CLI (gh) was not found. Install it, run 'gh auth login' and try again."
_NO_LOGIN = "GitHub CLI is not signed in. Run 'gh auth login' and try again."
_NO_REMOTE = "This project has no GitHub remote named origin. Add one and try again."
_UNREADABLE = "GitHub CLI gave an unreadable answer. Update gh and try again."

_CHECK_PASSED = {"SUCCESS", "NEUTRAL", "SKIPPED"}
_CHECK_FAILED = {
    "FAILURE",
    "ERROR",
    "TIMED_OUT",
    "CANCELLED",
    "ACTION_REQUIRED",
    "STARTUP_FAILURE",
}
_CHECK_RUNNING = {"QUEUED", "IN_PROGRESS", "WAITING", "PENDING", "REQUESTED"}


class GitHubError(ValueError):
    """A GitHub step failed. The message is safe to show."""


def _find_program(name: str, root: Path) -> str | None:
    """Look on PATH only, never in the repository or a relative folder.

    shutil.which would search the current folder first on Windows.
    """
    filename = f"{name}.exe" if os.name == "nt" else name
    try:
        repo = Path(root).resolve()
    except OSError:
        return None
    for entry in os.environ.get("PATH", "").split(os.pathsep):
        folder = Path(entry.strip('"'))
        if not folder.is_absolute():
            continue
        candidate = folder / filename
        try:
            if not candidate.is_file() or not os.access(candidate, os.X_OK):
                continue
            if candidate.resolve().is_relative_to(repo):
                continue
        except OSError:
            continue
        return str(candidate)
    return None


def _gh_command(root: Path) -> list[str] | None:
    gh = _find_program("gh", root)
    return [gh] if gh else None


def _git_command(root: Path) -> list[str]:
    git = _find_program("git", root)
    if not git:
        raise GitHubError("Git was not found. Install it and try again.")
    return [
        git,
        "-c",
        f"core.hooksPath={os.devnull}",
        "-c",
        "core.fsmonitor=false",
        "-c",
        "protocol.ext.allow=never",
    ]


def _environment() -> dict[str, str]:
    """The user's own environment, so their saved git and gh logins keep working.

    workspace._git_env hides the user's git config, which would also hide the
    credential helper a push needs.
    """
    keep = {"GIT_SSH", "GIT_SSH_COMMAND", "GIT_ASKPASS"}
    env = {
        k: v
        for k, v in workspace.without_private(os.environ).items()
        if not k.upper().startswith("GIT_") or k.upper() in keep
    }
    # These also reach the git commands that gh starts by itself.
    safe = {"core.hooksPath": os.devnull, "core.fsmonitor": "false"}
    env["GIT_CONFIG_COUNT"] = str(len(safe))
    for i, (key, value) in enumerate(safe.items()):
        env[f"GIT_CONFIG_KEY_{i}"], env[f"GIT_CONFIG_VALUE_{i}"] = key, value
    env.update(
        GIT_TERMINAL_PROMPT="0",
        GCM_INTERACTIVE="never",
        GH_PROMPT_DISABLED="1",
        GH_NO_UPDATE_NOTIFIER="1",
        NO_COLOR="1",
    )
    return env


async def _read(stream: asyncio.StreamReader) -> tuple[bytes, bool]:
    data = bytearray()
    truncated = False
    while chunk := await stream.read(65536):
        room = _MAX_OUTPUT - len(data)
        data += chunk[:room]
        truncated = truncated or len(chunk) > room
    return bytes(data), truncated


async def _run(argv: list[str], cwd: Path, stdin: str | None = None) -> tuple[int, str, str]:
    """Run an argument array with a time limit. Output past the limit is an error."""
    options: dict = (
        {"creationflags": subprocess.CREATE_NO_WINDOW}
        if os.name == "nt"
        else {"start_new_session": True}
    )
    try:
        proc = await asyncio.create_subprocess_exec(
            *argv,
            cwd=cwd,
            env=_environment(),
            stdin=asyncio.subprocess.DEVNULL if stdin is None else asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            **options,
        )
    except OSError as exc:
        raise GitHubError("Could not start git or gh. Check the installation.") from exc

    async def feed():
        if stdin is None:
            return
        try:
            proc.stdin.write(stdin.encode("utf-8"))
            await proc.stdin.drain()
        except (BrokenPipeError, ConnectionResetError):
            pass
        proc.stdin.close()

    try:
        out, err, _, _ = await asyncio.wait_for(
            asyncio.gather(_read(proc.stdout), _read(proc.stderr), feed(), proc.wait()),
            _TIMEOUT,
        )
    except TimeoutError as exc:
        raise GitHubError("GitHub did not answer in time. Try again.") from exc
    finally:
        if proc.returncode is None:
            workspace._kill_process_tree(proc)
    if out[1]:
        raise GitHubError("The answer from git or gh was too large.")
    return (
        proc.returncode,
        out[0].decode("utf-8", errors="replace"),
        err[0].decode("utf-8", errors="replace"),
    )


def _why(stderr: str) -> str:
    text = providers.redact(stderr).strip()
    return text[-600:] or "No reason was given."


async def _refuse_risky_config(root: Path) -> None:
    """Stop when the repository's own settings pick programs or addresses.

    The same settings in the user's own Git configuration stay allowed.
    """
    code, out, _ = await _run(
        [*_git_command(root), "config", "--list", "--show-scope", "--name-only", "-z"], root
    )
    if code != 0:
        raise GitHubError("The repository's Git settings could not be read.")
    parts = out.split("\0")
    for scope, key in zip(parts[::2], parts[1::2], strict=False):
        if scope not in ("system", "global", "command") and _RISKY_KEY.fullmatch(key):
            raise GitHubError(
                f"This repository's own Git settings contain {_text(key, 100)}, which can "
                "run a program or change where code is sent. Remove it, or move it to "
                "your global Git settings if it is yours."
            )


async def _repository(root: Path) -> str:
    """Return "owner/name" of origin, or an empty string if it is not on GitHub."""
    git = _git_command(root)
    # The saved address first: a user's url.insteadOf may rewrite it into an alias.
    for args in (("config", "--get", "remote.origin.url"), ("remote", "get-url", "origin")):
        code, out, _ = await _run([*git, *args], root)
        match = _REMOTE.fullmatch(out.strip()) if code == 0 else None
        if match and match["name"] not in (".", ".."):
            return f"{match['owner']}/{match['name']}"
    return ""


def _unavailable(reason: str) -> dict:
    return {"available": False, "reason": reason, "issues": []}


def _github_url(value, repository: str, kind: str) -> str:
    pattern = rf"https://github\.com/{re.escape(repository)}/{kind}/[1-9][0-9]*"
    if isinstance(value, str) and re.fullmatch(pattern, value, re.IGNORECASE):
        return value
    return ""


def _text(value, limit: int) -> str:
    return providers.redact(value)[:limit] if isinstance(value, str) else ""


async def _open_items(root: Path, command: str, what: str, fields: str) -> tuple[str, list]:
    """Ask the user's gh for open issues or pull requests: (repository, items)."""
    if not root.is_dir():
        raise GitHubError("The project folder was not found. Check the project.")
    gh = _gh_command(root)
    if not gh:
        raise GitHubError(_NO_GH)
    repository = await _repository(root)
    if not repository:
        raise GitHubError(_NO_REMOTE)
    code, out, err = await _run(
        [
            *gh,
            command,
            "list",
            "--repo",
            f"github.com/{repository}",
            "--state",
            "open",
            "--limit",
            str(_MAX_ITEMS),
            "--json",
            fields,
        ],
        root,
    )
    if code != 0:
        if code == 4 or "gh auth login" in err:
            raise GitHubError(_NO_LOGIN)
        raise GitHubError(f"Could not load {what}: {_why(err)}")
    return repository, json.loads(out)[:_MAX_ITEMS]


async def list_issues(root: Path) -> dict:
    """Open issues of origin: {available, reason, issues}. Never raises for setup."""
    try:
        repository, items = await _open_items(
            Path(root), "issue", "issues", "number,title,body,url,labels"
        )
        issues = [
            {
                "number": int(item["number"]),
                "title": _text(item.get("title"), 500),
                "body": _text(item.get("body"), _MAX_ISSUE_BODY),
                "url": _github_url(item.get("url"), repository, "issues"),
                "labels": [
                    _text(label.get("name"), 100) for label in item.get("labels") or []
                ],
            }
            for item in items
        ]
    except GitHubError as exc:
        return _unavailable(str(exc))
    except (ValueError, TypeError, KeyError, AttributeError):
        return _unavailable(_UNREADABLE)
    return {"available": True, "reason": "", "issues": issues}


def _review(item: dict) -> str:
    """approved, changes, pending or none. Only a clear approval counts as one."""
    decision = item.get("reviewDecision") or ""
    if not decision:
        # Without a review rule GitHub gives no decision, so look at the reviews.
        states = {review.get("state") for review in item.get("latestReviews") or []}
        if "CHANGES_REQUESTED" in states:
            return "changes"
        if "APPROVED" in states:
            return "approved"
        return "pending" if item.get("reviewRequests") else "none"
    return {"APPROVED": "approved", "CHANGES_REQUESTED": "changes"}.get(decision, "pending")


def _checks(rollup: list | None) -> str:
    """passed, failed, running, unknown or none. A state we do not know never passes."""
    seen = set()
    for check in rollup or []:
        status = check.get("status")
        state = check.get("state") if status is None else check.get("conclusion")
        if status in _CHECK_RUNNING or state in ("PENDING", "EXPECTED"):
            seen.add("running")
        elif state in _CHECK_FAILED:
            seen.add("failed")
        elif state in _CHECK_PASSED and status in (None, "COMPLETED"):
            seen.add("passed")
        else:
            seen.add("unknown")
    return next((s for s in ("failed", "running", "unknown", "passed") if s in seen), "none")


async def list_pulls(root: Path, runs: dict | None = None) -> dict:
    """Open pull requests of origin: {available, reason, pulls}. Never raises for setup.

    `runs` maps a branch Centrale made to {run_id, objective}.
    """
    try:
        repository, items = await _open_items(
            Path(root),
            "pr",
            "pull requests",
            "number,title,url,headRefName,baseRefName,isDraft,isCrossRepository,author,"
            "reviewDecision,latestReviews,reviewRequests,statusCheckRollup,updatedAt",
        )
        pulls = []
        for item in items:
            branch = item.get("headRefName")
            fork = item.get("isCrossRepository") is not False
            pull = {
                "number": int(item["number"]),
                "title": _text(item.get("title"), 500),
                "url": _github_url(item.get("url"), repository, "pull"),
                "branch": _text(branch, 250),
                "base": _text(item.get("baseRefName"), 250),
                "draft": item.get("isDraft") is True,
                "fork": fork,
                "author": _text((item.get("author") or {}).get("login"), 100),
                "review": _review(item),
                "checks": _checks(item.get("statusCheckRollup")),
                "updated": _text(item.get("updatedAt"), 40),
            }
            # A fork may use the name of one of our branches.
            info = (runs or {}).get(branch) if not fork else None
            if info:
                pull["run"] = {"id": info["run_id"], "objective": info["objective"]}
            pulls.append(pull)
    except GitHubError as exc:
        return {"available": False, "reason": str(exc), "pulls": []}
    except (ValueError, TypeError, KeyError, AttributeError):
        return {"available": False, "reason": _UNREADABLE, "pulls": []}
    return {"available": True, "reason": "", "pulls": pulls}


async def fetch_origin(root: Path) -> None:
    """Update refs/remotes/origin from GitHub and nothing else.

    The refspec is fixed: a configured one could write to local branches.
    """
    root = Path(root)
    if not root.is_dir():
        raise GitHubError("The project folder was not found. Check the project.")
    await _refuse_risky_config(root)
    if not await _repository(root):
        raise GitHubError(_NO_REMOTE)
    code, _, err = await _run(
        [
            *_git_command(root),
            "-c",
            "gc.auto=0",
            "-c",
            "maintenance.auto=false",
            "fetch",
            "--quiet",
            "--no-tags",
            "--no-prune",
            "--no-prune-tags",
            "--no-write-fetch-head",
            "--recurse-submodules=no",
            "--refmap=",
            "origin",
            "+refs/heads/*:refs/remotes/origin/*",
        ],
        root,
    )
    if code != 0:
        raise GitHubError(f"Could not fetch from GitHub. {_why(err)}")


def _check_request(branch, title, body, issue) -> None:
    if (
        not isinstance(branch, str)
        or not _BRANCH.fullmatch(branch)
        or branch.startswith(("-", "/"))
        or branch.endswith(("/", "."))
        or ".." in branch
        or any(not p or p.startswith(".") or p.endswith(".lock") for p in branch.split("/"))
        or branch == "HEAD"
        or branch.startswith("refs/")
    ):
        raise GitHubError("Invalid branch name. Use letters, numbers, '.', '_', '-' and '/'.")
    if (
        not isinstance(title, str)
        or not title.strip()
        or len(title) > _MAX_TITLE
        or any(ord(c) < 32 or ord(c) == 127 for c in title)
    ):
        raise GitHubError(f"Enter a one-line title of 1 to {_MAX_TITLE} characters.")
    if not isinstance(body, str) or len(body) > _MAX_BODY or "\0" in body:
        raise GitHubError(f"Shorten the description to {_MAX_BODY} characters or less.")
    if issue is not None and (type(issue) is not int or issue < 1):
        raise GitHubError("Invalid issue number.")


async def open_draft(
    root: Path, branch: str, title: str, body: str, issue: int | None = None
) -> dict:
    """Push one new branch to origin and open a draft pull request for it.

    Nothing is forced or merged. Returns {url, branch}.
    """
    _check_request(branch, title, body, issue)
    root = Path(root)
    if not root.is_dir():
        raise GitHubError("The project folder was not found. Check the project.")
    gh = _gh_command(root)
    if not gh:
        raise GitHubError(_NO_GH)
    await _refuse_risky_config(root)
    repository = await _repository(root)
    if not repository:
        raise GitHubError(_NO_REMOTE)
    # Check the login before pushing, so a signed-out user leaves nothing behind.
    code, _, err = await _run([*gh, "auth", "status", "--hostname", "github.com"], root)
    if code != 0:
        raise GitHubError(_NO_LOGIN)

    git = _git_command(root)
    ref = f"refs/heads/{branch}"
    code, _, _ = await _run([*git, "show-ref", "--verify", "--quiet", ref], root)
    if code != 0:
        raise GitHubError(f"Branch {branch} does not exist here. Export it first.")
    # A separate push address could send the code somewhere the user was not shown.
    _, separate, _ = await _run([*git, "config", "--get-all", "remote.origin.pushurl"], root)
    for address in separate.splitlines():
        match = _REMOTE.fullmatch(address.strip())
        if not match or f"{match['owner']}/{match['name']}".lower() != repository.lower():
            raise GitHubError(
                "origin pushes to a different address than it reads from. "
                "Nothing was pushed. Push the branch yourself."
            )
    # Git pushes to every address it lists. Only one can be the one shown.
    code, target, err = await _run(
        [*git, "remote", "get-url", "--push", "--all", "origin"], root
    )
    if code != 0:
        raise GitHubError(_NO_REMOTE)
    if len(target.splitlines()) != 1:
        raise GitHubError(
            "origin has more than one push address. Nothing was pushed. "
            "Keep one, or push the branch yourself."
        )
    code, out, err = await _run(
        [*git, "ls-remote", "--heads", "--", target.strip(), ref], root
    )
    if code != 0:
        raise GitHubError(f"Could not reach origin. Nothing was pushed. {_why(err)}")
    if any(line.split("\t")[-1] == ref for line in out.splitlines()):
        raise GitHubError(
            f"Branch {branch} already exists on GitHub. Choose another branch name."
        )
    code, _, err = await _run(
        [
            *git,
            "push",
            "--no-follow-tags",
            "--no-signed",
            "--recurse-submodules=no",
            "origin",
            f"{ref}:{ref}",
        ],
        root,
    )
    if code != 0:
        raise GitHubError(f"Push failed. No pull request was opened. {_why(err)}")

    if issue is not None:
        body = f"{body.rstrip()}\n\nCloses #{issue}".lstrip()
    failed = (
        f"Branch {branch} was pushed to GitHub, but the pull request was not opened. "
        "Open it on GitHub."
    )
    try:
        code, out, err = await _run(
            [
                *gh,
                "pr",
                "create",
                "--repo",
                f"github.com/{repository}",
                "--draft",
                f"--head={branch}",
                f"--title={title.strip()}",
                "--body-file",
                "-",
            ],
            root,
            stdin=body,
        )
    except GitHubError as exc:
        raise GitHubError(f"{failed} {exc}") from exc
    if code != 0:
        raise GitHubError(f"{failed} {_why(err)}")
    lines = out.strip().splitlines()
    url = _github_url(lines[-1].strip() if lines else "", repository, "pull")
    if not url:
        raise GitHubError(
            f"Branch {branch} was pushed, but gh returned no pull request link. "
            "Check GitHub."
        )
    return {"url": url, "branch": branch}
