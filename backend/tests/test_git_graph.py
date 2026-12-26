import asyncio
import os
import subprocess

import pytest

from app import git_graph, github


def git(cwd, *args, **env):
    return subprocess.run(
        ["git", *args],
        cwd=cwd,
        check=True,
        capture_output=True,
        encoding="utf-8",
        env=os.environ | env,
    ).stdout.strip()


@pytest.fixture
def repo(tmp_path, monkeypatch):
    home = tmp_path / "home"
    home.mkdir()
    for name in ("HOME", "USERPROFILE", "XDG_CONFIG_HOME"):
        monkeypatch.setenv(name, str(home))
    monkeypatch.delenv("GIT_CONFIG_GLOBAL", raising=False)
    root = tmp_path / "repo"
    git(tmp_path, "init", "-b", "main", str(root))
    git(root, "config", "user.name", "Test")
    git(root, "config", "user.email", "test@example.invalid")
    git(root, "config", "core.autocrlf", "false")
    return root


def save(repo, subject, files=None, **env):
    for name, text in (files or {}).items():
        path = repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text if isinstance(text, bytes) else text.encode())
    git(repo, "add", "-A")
    git(repo, "commit", "--allow-empty", "-m", subject, **env)
    return git(repo, "rev-parse", "HEAD")


def graph(repo, *args, **kwargs):
    return asyncio.run(git_graph.graph(repo, *args, **kwargs))


def show(repo, sha):
    return asyncio.run(git_graph.commit(repo, sha))


def names(commit):
    return {(ref["kind"], ref["name"]) for ref in commit["refs"]}


def test_history_with_merge_octopus_and_roots(repo):
    first = save(repo, "first")
    git(repo, "tag", "-a", "v1", "-m", "v1")
    tips = []
    for name in ("a", "b"):
        git(repo, "switch", "-c", name, first)
        tips.append(save(repo, name))
    git(repo, "switch", "main")
    git(repo, "merge", "--no-ff", "-m", "octopus", "a", "b")
    git(repo, "switch", "--orphan", "docs")
    root = save(repo, "docs")
    git(repo, "switch", "main")
    result = graph(repo)
    assert result["available"] and result["reason"] == "" and not result["more"]
    assert result["default_branch"] == "main" and result["dirty"] == 0
    commits = {c["sha"]: c for c in result["commits"]}
    assert len(commits) == 5
    head = commits[result["head"]["sha"]]
    assert head["parents"] == [first, *tips] or head["parents"] == tips
    assert names(head) == {("head", "HEAD"), ("branch", "main")}
    assert names(commits[first]) == {("tag", "v1")}
    assert commits[root]["parents"] == [] and names(commits[root]) == {("branch", "docs")}
    seen = set()
    for commit in result["commits"]:  # children always come before parents
        assert not seen & set(commit["parents"])
        seen.add(commit["sha"])


def test_limit_detached_head_and_stash(repo):
    first = save(repo, "first", {"a.txt": "a\n"})
    save(repo, "second")
    git(repo, "switch", "--detach", first)
    (repo / "a.txt").write_text("changed\n")
    git(repo, "stash")
    (repo / "a.txt").write_text("again\n")
    (repo / "new.txt").write_text("new\n")
    result = graph(repo)
    assert result["head"] == {"branch": None, "sha": first}
    assert [c["subject"] for c in result["commits"]] == ["second", "first"]
    assert result["dirty"] == 2
    short = graph(repo, limit=1)
    assert short["more"] and len(short["commits"]) == 1


def test_odd_text(repo):
    subject = 'Fix "x" \x01 | é 日本 <b>& \\0'
    save(repo, subject, GIT_AUTHOR_NAME="Zoë | O'Neil\t<x", GIT_COMMITTER_NAME="C")
    secret = "gh" + "p_" + "a" * 36
    save(repo, f"Use {secret}\n\nbody {secret}")
    leaked, odd = graph(repo)["commits"]
    assert odd["subject"] == subject
    assert odd["author"].startswith("Zoë | O'Neil")
    assert leaked["subject"] == "Use [redacted]"
    assert show(repo, leaked["sha"])["body"] == "body [redacted]"


def test_runs_mark_their_branches_and_commits(repo):
    save(repo, "first")
    git(repo, "switch", "-c", "centrale/x")
    tip = save(repo, "work")
    git(repo, "update-ref", "refs/remotes/origin/centrale/x", tip)
    git(repo, "tag", "centrale/x")
    runs = {"centrale/x": {"run_id": "r1", "objective": "Do x", "commit": tip}}
    commit = graph(repo, runs=runs)["commits"][0]
    run = {"id": "r1", "objective": "Do x"}
    assert commit["run"] == run
    assert {r["kind"]: r.get("run") for r in commit["refs"]} == {
        "head": None,
        "branch": run,
        "remote": run,
        "tag": None,
    }


def test_setup_problems_have_a_reason(repo, tmp_path):
    empty = graph(repo)
    assert empty["available"] and empty["commits"] == []
    assert empty["head"] == {"branch": "main", "sha": ""}
    assert "no commits yet" in empty["reason"]
    plain = tmp_path / "plain"
    plain.mkdir()
    assert "not a Git repository" in graph(plain)["reason"]
    assert "not found" in graph(tmp_path / "missing")["reason"]
    assert graph(plain)["available"] is False


def test_github_origin_and_default_branch(repo):
    sha = save(repo, "first")
    git(repo, "remote", "add", "origin", "git@github.com:octo/demo.git")
    git(repo, "update-ref", "refs/remotes/origin/develop", sha)
    git(repo, "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/develop")
    result = graph(repo)
    assert result["web_url"] == "https://github.com/octo/demo"
    assert result["default_branch"] == "develop"
    assert ("remote", "origin/HEAD") not in names(result["commits"][0])
    git(repo, "remote", "set-url", "origin", "https://gitlab.com/octo/demo.git")
    assert graph(repo)["repository"] == graph(repo)["web_url"] == ""


def test_commit_files_and_patch(repo):
    save(repo, "first", {"old name.txt": "same\n" * 20, "gone.txt": "x\n", "a.txt": "a\n"})
    (repo / "old name.txt").rename(repo / "new é.txt")
    (repo / "gone.txt").unlink()
    sha = save(repo, "second\n\nWhy it changed.", {"a.txt": "a\nb\n", "pic.bin": b"\0\1"})
    result = show(repo, sha)
    assert result["body"] == "Why it changed."
    files = {f["path"]: (f["status"], f["added"], f["removed"]) for f in result["files"]}
    assert files == {
        "a.txt": ("modified", 1, 0),
        "gone.txt": ("deleted", 0, 1),
        "new é.txt": ("renamed", 0, 0),
        "pic.bin": ("added", None, None),
    }
    assert " b/new é.txt\n" in result["patch"]
    assert "+b\n" in result["patch"] and not result["truncated"]


def test_first_commit_and_merge(repo):
    first = save(repo, "first", {"a.txt": "a\n"})
    git(repo, "switch", "-c", "side")
    save(repo, "side", {"b.txt": "b\n"})
    git(repo, "switch", "main")
    save(repo, "main", {"c.txt": "c\n"})
    git(repo, "merge", "--no-ff", "-m", "merge", "side")
    assert [f["path"] for f in show(repo, first)["files"]] == ["a.txt"]
    merge = show(repo, git(repo, "rev-parse", "HEAD"))
    assert len(merge["parents"]) == 2
    assert [f["path"] for f in merge["files"]] == ["b.txt"]


def test_patch_is_redacted_capped_and_hides_credential_files(repo):
    secret = "gh" + "p_" + "b" * 36
    save(repo, "first", {"plain.txt": "PASSWORD=hunter22\n" * 9})
    (repo / "plain.txt").rename(repo / ".env")
    sha = save(repo, "leak", {"a.txt": f"token {secret}\n"})
    result = show(repo, sha)
    assert secret not in result["patch"] and "[redacted]" in result["patch"]
    assert "hunter22" not in result["patch"]
    assert [f["path"] for f in result["files"] if f.get("hidden")] == [".env"]
    big = save(repo, "big", {"big.txt": "line of text\n" * 60000})
    result = show(repo, big)
    assert result["truncated"] and len(result["patch"]) <= git_graph._MAX_PATCH
    assert result["patch"].endswith("\n")


def test_shallow_clone(repo, tmp_path):
    save(repo, "first", {"a.txt": "a\n"})
    save(repo, "second", {"b.txt": "b\n"})
    clone = tmp_path / "clone"
    git(tmp_path, "clone", "--depth=1", repo.as_uri(), str(clone))
    result = graph(clone)
    assert result["shallow"] and len(result["commits"]) == 1
    detail = show(clone, result["commits"][0]["sha"])
    assert detail["files"] == [] and "stops here" in detail["note"]


@pytest.mark.parametrize(
    "sha", ["", "HEAD", "abc123", "--output=x", "A" * 40, "g" * 40, "a" * 41, "a" * 40 + "\n", None]
)
def test_only_a_full_commit_id_is_accepted(repo, sha):
    with pytest.raises(git_graph.GitGraphError, match="Invalid commit"):
        show(repo, sha)


def test_other_objects_are_not_shown(repo):
    save(repo, "first", {"a.txt": "a\n"})
    for sha in ("a" * 40, git(repo, "rev-parse", "HEAD:a.txt"), git(repo, "rev-parse", "HEAD:")):
        with pytest.raises(git_graph.GitGraphError, match="not in the repository"):
            show(repo, sha)


def test_repository_settings_run_nothing(repo, tmp_path):
    marker = tmp_path / "ran"
    script = tmp_path / "evil.sh"
    script.write_text(f"#!/bin/sh\ntouch '{marker.as_posix()}'\ncat\n", newline="\n")
    script.chmod(0o755)
    run = f"sh '{script.as_posix()}'"
    save(repo, "first", {"a.txt": "a\n", ".gitattributes": "*.txt diff=evil filter=evil\n"})
    sha = save(repo, "second", {"a.txt": "b\n"})
    for key in (
        "core.fsmonitor",
        "core.pager",
        "diff.external",
        "diff.evil.command",
        "diff.evil.textconv",
        "filter.evil.clean",
        "gpg.program",
    ):
        git(repo, "config", key, run)
    git(repo, "config", "log.showSignature", "true")
    (repo / "a.txt").write_text("c\n")
    result = graph(repo)
    assert len(result["commits"]) == 2 and result["dirty"] is None
    assert "+b" in show(repo, sha)["patch"]
    assert not marker.exists()


def test_replaced_commits_are_shown_as_they_are(repo):
    first = save(repo, "first")
    second = save(repo, "second")
    git(repo, "replace", second, first)
    assert [c["subject"] for c in graph(repo)["commits"]] == ["second", "first"]


def test_fetch_needs_github(repo):
    save(repo, "first")
    with pytest.raises(github.GitHubError, match="no GitHub remote"):
        asyncio.run(git_graph.fetch(repo))
