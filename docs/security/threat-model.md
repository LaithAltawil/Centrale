# Threat model

## Scope and assets

Centrale is a single-user local desktop coding-agent harness (Tauri v2 shell + bundled Python/FastAPI sidecar). Assets include repository contents, objectives, reference knowledge, diffs and agent outputs, SQLite history/traces/checkpoints, provider credentials, and host integrity. Use trusted repositories and review all changes before exporting branches.

## Entry points, authentication and browser hardening

- **Loopback binding & trusted hosts:** Both the sidecar and dev backend bind strictly to `127.0.0.1` (with `SO_EXCLUSIVEADDRUSE` on Windows). `TrustedHostMiddleware` restricts `Host` headers to `localhost` and `127.0.0.1`. Same-origin checks reject cross-site browser requests (`sec-fetch-site: cross-site` or mismatched `Origin`).
- **Per-launch `CENTRALE_TOKEN` auth:** On startup, the Tauri shell generates a 32-byte (64-char hex) random `CENTRALE_TOKEN` via `OsRng` and passes it only to the spawned sidecar environment and to the webview via `get_backend_config` IPC. When `CENTRALE_TOKEN` is set, every `/api/*` request (except `GET /api/health`) must carry a matching `X-Centrale-Token` header verified with `hmac.compare_digest` (returning `401` otherwise). WebSocket connections on `/ws` must pass a matching `?token=` query parameter or are closed with code `1008`.
- **Security headers & CSP:** FastAPI applies `Content-Security-Policy` (`default-src 'self'`, `script-src 'self'`, `object-src 'none'`, `frame-ancestors 'none'`, `base-uri 'self'`, loopback-only `connect-src`), `Referrer-Policy: no-referrer`, `X-Frame-Options: DENY`, and `X-Content-Type-Options: nosniff`. The Tauri shell enforces a matching webview CSP in `tauri.conf.json` restricting `connect-src` to `'self'` and `127.0.0.1`.
- **Mandatory `preview_id`:** `POST /api/runs` requires `approved=true` and a SHA-256 `preview_id` returned by `POST /api/preview` that matches the recomputed plan, workspace and pinned commit. Stale or missing previews are rejected with `409`.
- **Unified concurrency guard:** A shared `state_lock` serializes provider CLI installations, interactive terminal launches, run submissions and resumes so runtime binaries cannot be replaced or mutating operations interleaved while jobs are active (returning `409`).
- **Untrusted content boundary:** Objectives, imported Markdown skills, repository files, patches, prior model outputs and steering notes are treated as untrusted data. Scheduling, schema validation, skill resolution, budgets and permission checks execute in Python. Imported skill scripts are never executed by Centrale.

## Workspace, write mode, verifiers and branch export

- **Detached worktree isolation:** Repositories must be absolute local Git roots (UNC paths and control characters are rejected). Centrale pins a commit and creates disposable detached worktrees, rejecting tracked symlinks, submodules, configured checkout filters and common credential filenames/suffixes/subpaths. Git is invoked with argument arrays, `core.hooksPath` disabled, `core.fsmonitor=false`, `submodule.recurse=false`, `core.symlinks=false`, and sanitized `GIT_*` env vars.
- **Opt-in `workspace-write` mode:** All tasks default to `read-only` (Codex `--sandbox read-only`; Antigravity `--mode=plan` with `write_file(*)` denied). Switching a DAG node to `workspace-write` requires **both** explicit `allow_write=True` on the run request **and** a non-empty repository workspace.
- **`allowed_paths` enforcement & secret scanning:** `capture_diff` rejects any tracked or untracked change outside a task's declared `allowed_paths` patterns and scans the combined patch (capped at 2 MiB) for common secret patterns (`sk-`, `AKIA`, `xox*`, private keys, bearer tokens, URL basic auth).
- **Allowlisted verification gates (no shells):** `run_verifier` runs argument arrays directly (never through a shell) against a strict executable allowlist (`pytest`, `python`, `python3`, `ruff`, `mypy`, `pyright`, `npm`, `npx`, `node`, `cargo`, `rustc`, `go`, `git`). Known shell binaries (`cmd`, `powershell`, `pwsh`, `bash`, `sh`, `zsh`, `wsl`, etc.) are rejected both before and after path resolution. Verifier processes inherit a minimal environment allowlist, have bounded stdout/stderr (4 MiB per stream), and have their full process tree killed on timeout (1–600 s).
- **Explicit branch export (no auto-merge):** `POST /api/runs/{key}/tasks/{task_id}/export-branch` requires `approved=true`, validates the branch name against Git ref rules, refuses to overwrite an existing branch, applies the patch in a temporary detached worktree, commits it, and updates `refs/heads/<branch_name>` atomically with `update-ref`. Centrale never merges into or pushes the user's branch.

## Provider processes and environment isolation

- **Strict environment allowlist:** Both automated provider subprocesses and interactive terminals (`open_terminal`) run with `_safe_env()`, stripping unrelated environment variables and secrets and forwarding only required OS/runtime keys (`PATH`, `SYSTEMROOT`, `COMSPEC`, `PATHEXT`, `TEMP`, `TMP`, `HOME`, `USERPROFILE`, `APPDATA`, `LOCALAPPDATA`, `CODEX_HOME`, `XDG_*`, `LANG`, `LC_ALL`, `TERM`, `NO_COLOR`).
- **Provider controls & blocked CLIs:** Codex disables hooks, plugins, apps, `multi_agent_v2`, web search, user config/rules and subagents (and `shell_tool` in `read-only` mode). Antigravity uses `--no-server`, `--disable-slash-commands`, and explicit deny lists for commands, MCP and URLs (plus `write_file(*)` in `read-only` mode). Deep Code automation and Claude execution remain blocked; the managed Deep Code interactive terminal runs separately under user control.
- **Output redaction & stall limits:** Secrets matching known patterns are redacted from provider output, error messages, traces and steering notes before persistence or broadcast. Idle stall detection (`120 s`) and task timeouts kill the process tree to limit runaway execution.
- **Consent & credential handling:** Native CLI logins manage credentials outside Centrale. Centrale never reads login credential files or captures terminal credentials. Run approval and model-based team advice explicitly acknowledge transmitting context to the selected remote provider.

## Storage, downloads and privileged operations

- **Local SQLite v3 storage:** Stored at `<CENTRALE_DATA_DIR>\data.db` (`%LOCALAPPDATA%\Centrale\data.db` by default) or `CENTRALE_DB`. It contains registry records, runs, event logs, `ledger`, `task_traces` and `checkpoints` without application-level encryption. Protect the OS user account, database, backups and CLI credential stores with OS permissions.
- **Managed CLI downloads:** Opt-in downloads use fixed official endpoints (npm registry with install scripts disabled, or vendor manifest with SHA-512 verification). Interactive terminal setup launches only managed executables; diagnostics and supported execution may fall back to binaries on `PATH`.

## Residual risks

- **No OS-level container/VM boundary:** Detached Git worktrees share `.git` metadata, and CLI sandbox/deny flags depend on vendor CLI versions and correctness. A compromised CLI, malicious repository or prompt injection could exceed application-level guardrails.
- **Same-user local processes:** While `CENTRALE_TOKEN` blocks unauthenticated loopback callers (e.g., other browser tabs or unprivileged scripts without the token), a hostile process running as the same OS user can inspect memory, files, environment variables or IPC.
- **Allowlisted interpreter power:** Verifiers such as `python`, `node`, `pytest` or `npm` execute arbitrary project/test code by design inside the detached worktree. Run only trusted repositories and tests.
- **Secret scanning limits:** Pattern and filename checks reduce accidental leaks but cannot guarantee detection of arbitrary, obfuscated or novel secrets.
- **Provider retention & cost:** Remote providers may retain submitted prompts/context and bill usage beyond local reservations or estimates. Unmetered failures and crashes cannot guarantee exact provider-side spend.
- **Supply chain & unsigned builds:** Locally built or unsigned installers/binaries, vendor CLIs, npm/PyPI packages and `PATH` binaries remain trusted components until OS-level signing and sandboxing are added.
