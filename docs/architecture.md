# Architecture and limits

## Desktop shell and sidecar runtime

Centrale v1.0 pairs a **Tauri v2** native shell for Windows and Linux (`desktop/src-tauri`) with a **PyInstaller-bundled Python/FastAPI sidecar** (`desktop/backend_entry.py`, `backend/app/main.py`):

- On launch (unless `CENTRALE_DEV_BACKEND=1`), the Rust shell allocates an ephemeral loopback port on `127.0.0.1`, generates a fresh 32-byte (64-character lowercase hex) `CENTRALE_TOKEN` via `OsRng`, creates the per-user app local data directory, and spawns `centrale-backend` with `CENTRALE_PORT`, `CENTRALE_DATA_DIR` and `CENTRALE_TOKEN` (no console window on Windows).
- The sidecar binds exclusively to `127.0.0.1` (`SO_EXCLUSIVEADDRUSE` on Windows), initializes SQLite at `CENTRALE_DB` (or `<CENTRALE_DATA_DIR>/data.db`), and serves the FastAPI API, WebSocket endpoint and compiled frontend assets.
- The Tauri shell polls `GET /api/health` until ready, registers native plugins (`single-instance`, `dialog`, `notification`) and a system tray menu (Show / Hide / Quit), and terminates the sidecar process on exit.
- The React frontend retrieves `{ baseUrl, wsUrl, token }` over the Tauri IPC command `get_backend_config` and attaches `X-Centrale-Token` to `/api/*` requests and `?token=` to `/ws` connections.

## Planning, registry and DAG validation (`registry.py`)

All request and record validation lives in Python with strict Pydantic v2 schemas (`ConfigDict(extra="forbid")`, `StrictBool` for consent flags, bounded string/integer fields, and identifier regexes):

- **Windows path normalization:** `_norm_path` resolves and normalizes workspace paths with `os.path.normcase(str(Path(value).resolve()))`, and `Project` rejects control characters and UNC paths.
- **Arbitrary DAG planner:** Teams and `RunRequest` objects accept an optional `dag` array of up to 64 `DagNode` entries specifying `id`, `agent`, `deps`, `duty`, `mode` (`read-only` or `workspace-write`), `allowed_paths`, `verify_commands`, `require_approval` and `fallback_model`. `_validate_dag` checks uniqueness, self/unknown dependencies and acyclicity with `TopologicalSorter`.
- **Write gating:** If any node requests `workspace-write`, `plan()` requires both `allow_write=True` and a non-empty `workspace`.
- **Preview fingerprint:** `POST /api/preview` validates the Git workspace, builds the resolved task graph and budget, and returns a SHA-256 `preview_id`. `POST /api/runs` requires a matching `preview_id` so any edit forces a fresh preview.
- **Team advice:** Local matching ranks eligible roles with zero tokens. Optional model advice runs in a blank directory, excludes vendor/model identifiers from candidate prompts, and validates returned IDs and duties.

## Execution engine and `RunControl` (`engine.py`)

The scheduler validates the task graph and executes independent tasks concurrently (up to 4 active jobs via a global semaphore in `main.py`, plus per-task and per-provider concurrency limits). `RunControl` provides a thread- and async-safe control plane for each run:

- **HITL approval gates:** Tasks with `require_approval: true` pause in `awaiting_approval` until approved, rejected (with optional reason) or cancelled via API.
- **Live steering:** Active or pending tasks accept redacted steering notes (`steer_task`) that are recorded in `task_traces` and injected into execution context.
- **Checkpoints & resume:** Completed/failed/rejected/cancelled task outputs, patches and verifier results are persisted to SQLite. `POST /api/runs/{key}/resume` hydrates completed checkpoints into `RunControl` so only unfinished tasks execute.
- **Smart retries & fallbacks:** Errors classified as `auth`, `invalid_model` or `policy` are non-retryable (`_NON_RETRYABLE_KINDS`). Transient failures retry with bounded exponential backoff (capped at 16 s) and can switch to a node's `fallback_model`.
- **Budget accounting:** Tokens are reserved before dispatch. Timeouts and unmetered failures conservatively consume the reservation. Usage without a provider-reported integer count is marked `estimated` rather than `measured`.

## Providers and streaming (`providers/`)

Each tool has an adapter (`codex`, `agy`, `claude`, `opencode`, `deepcode`) behind the interface in `base.py`. **Codex**, **Antigravity**, **Claude Code** and **OpenCode** take part in runs. `deepcode` opens in a terminal only. `session()` supplies the variables for one process and cleans up after it; OpenCode uses it for a temporary home. `ensure_policy` checks the sign-in type before anything is spent.

- **Environment allowlist:** Both provider execution and interactive terminals run with `_safe_env()`, passing only an explicit allowlist of OS/runtime variables (`PATH`, `SYSTEMROOT`, `HOME`, `USERPROFILE`, `APPDATA`, `LOCALAPPDATA`, `CODEX_HOME`, `XDG_*`, `LANG`, `TERM`, etc.) and redacting secrets from outputs and error payloads.
- **Live JSONL streaming:** Codex runs with `--json` and Antigravity with `--output-format stream-json`. Each line is parsed into structured trace events emitted in real time over WebSockets and stored in `task_traces`.
- **Stall detection & error taxonomy:** `_run` enforces an idle timeout (`_IDLE_TIMEOUT = 120.0` s) in addition to task timeouts, terminates the entire process tree on timeout/stall/cancel, and classifies failures into `auth`, `invalid_model`, `timeout`, `stall`, `policy`, `quota` or `crash`.
- **Remaining allowance (`quota.py`):** Adapters either ask a documented command that uses no tokens (`agy usage --json`) or read limit events from a normal run (Claude). `watch_quotas` in `main.py` refreshes after each step and every 5 minutes while a client is connected. The result is in memory only and appears as `quota` on each provider in `/api/state`.
- **Capability metadata:** `providers.CAPABILITIES` exposes per-provider flags (`read_only`, `workspace_write`, `streaming`, `reasoning_effort`, `measured_usage`) via `/api/providers/capabilities` and `/api/state`.

## Isolated workspaces, diffs, verifiers and branch export (`workspace.py`)

- **Upstream changes:** `apply_baseline` applies the patches of all earlier steps, in dependency order, before a task starts. Conflicting patches fail the task with a clear error.
- **Detached worktrees:** Each task runs inside a disposable detached Git worktree pinned to the previewed commit. Checks reject links, submodules, checkout filters and credential-like filenames.
- **`capture_diff`:** Collects tracked and untracked changes after a `workspace-write` task, normalizes relative paths, rejects modifications outside `allowed_paths`, scans the combined patch (capped at 2 MiB) for secret patterns (`sk-`, `AKIA`, `xox*`, private keys, bearer tokens, URL basic auth), and returns `{ files, patch, secret_hits }`.
- **`run_verifier`:** Executes each configured verification command directly (no shell) with a restricted environment allowlist, bounded stdout/stderr (4 MiB per stream), process-tree teardown on timeout (1–600 s), and an explicit executable allowlist (`pytest`, `python`, `python3`, `ruff`, `mypy`, `pyright`, `npm`, `npx`, `node`, `cargo`, `rustc`, `go`, `git`). Shell binaries (`cmd`, `powershell`, `pwsh`, `bash`, `sh`, etc.) are rejected even if resolved via symlink/wrapper.
- **`export_branch`:** Validates the branch name, verifies the branch does not already exist, applies the task patch inside a temporary detached worktree, commits it, and atomically creates `refs/heads/<branch_name>` via `update-ref`. It never merges into or modifies the user's checked-out branch.

## Persistence: SQLite schema v4 (`store.py`)

SQLite runs in WAL mode with schema migrations up to `user_version = 4`. The database is backed up before a migration, and a newer schema is refused:

- `records` / `events` / `summaries` (v1–v2): Versioned registry records, run payloads, event history and indexed compact summaries (paginated 50 per page on the UI).
- `ledger` (v3): Durable usage ledger indexed by `created`, `project_id` and `provider`, storing `input_tokens`, `output_tokens`, `total_tokens` and `source` (`measured` vs `estimated`). `usage_summary()` aggregates measured and estimated totals separately.
- `task_traces` (v3): Append-only structured trace log indexed by `(run_id, task_id, seq)` capturing streaming events, diffs, verifier results, steering notes, HITL decisions, exports and errors.
- `checkpoints` (v3): Per-`(run_id, task_id)` durable snapshots of `status`, `output`, `patch`, `verifier_json` and `updated`.

On startup, any runs left in `running` or `queued` are marked `failed` (`interrupted`) so paid calls are never silently replayed; users can explicitly resume them from checkpoints.

## API and WebSocket endpoints (`backend/app/main.py`)

| Endpoint | Purpose |
| --- | --- |
| `GET /api/health` | Unauthenticated liveness probe (`{ ok, version }`) |
| `GET /api/state` | Registry records, provider diagnostics, compact run history and optional selected run |
| `GET /api/providers/capabilities` | Per-provider capability flags |
| `POST /api/refresh` | Re-run provider diagnostics |
| `POST /api/providers/{name}/install` | Opt-in managed CLI download (serialized by concurrency guard) |
| `POST /api/providers/{name}/{operation}` | Opt-in interactive CLI `login` or Deep Code `open` terminal |
| `GET /api/usage` | Aggregated SQLite v3 ledger (`project`, `provider`, `days`) separating measured vs estimated |
| `PUT /api/{kind}/{key}` / `DELETE /api/{kind}/{key}` | Strict schema-validated CRUD for registry resources |
| `POST /api/skills/import` / `GET /api/skills/{key}/export` | Prompt-only `SKILL.md` import/export |
| `POST /api/suggest` | Local or consent-gated model team recommendation |
| `POST /api/preview` | Validate workspace/DAG and return SHA-256 `preview_id` |
| `POST /api/runs` | Submit a run (requires `approved=true` and matching `preview_id`) |
| `GET /api/runs/{key}` / `DELETE /api/runs/{key}` | Fetch or delete an inactive run |
| `GET /api/runs/{key}/events` | Run lifecycle event log |
| `GET /api/runs/{key}/traces` | Structured trace stream (`task_id`, `after_seq`, `limit`) |
| `POST /api/runs/{key}/resume` | Consent-gated resume from saved SQLite checkpoints |
| `POST /api/runs/{key}/tasks/{task_id}/approve` | Approve a task waiting at a HITL gate |
| `POST /api/runs/{key}/tasks/{task_id}/reject` | Reject a gated task with optional reason |
| `POST /api/runs/{key}/tasks/{task_id}/cancel` | Cancel an active or waiting task |
| `POST /api/runs/{key}/tasks/{task_id}/steer` | Append a redacted steering note to a task |
| `POST /api/runs/{key}/tasks/{task_id}/export-branch` | Consent-gated patch export to a new Git branch |
| `POST /api/runs/{key}/{action}` | Run-level `cancel`, `approve` or `reject` (never merges) |
| `WS /ws` | Token-authenticated refresh, `run_update` and live `trace` notifications |

## Known limits

Worktrees and CLI permissions are not an operating-system sandbox, installers are unsigned, and there is no automatic update. Planned work is in the [roadmap](roadmap.md).
