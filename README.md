<p align="center">
  <img src="frontend/public/centrale.png" width="88" alt="Centrale logo">
</p>

<h1 align="center">Centrale</h1>
<p align="center"><strong>A native Windows desktop coding-agent harness.</strong><br>
Assemble specialist teams, run verified multi-stage DAGs and keep every edit under explicit control.</p>

<p align="center">
  <a href="https://github.com/LaithAltawil/Centrale/actions/workflows/ci.yml"><img alt="Build and test" src="https://github.com/LaithAltawil/Centrale/actions/workflows/ci.yml/badge.svg"></a>
  <a href="#end-user-installation">Install</a> ·
  <a href="#core-capabilities">Capabilities</a> ·
  <a href="docs/providers.md">Providers</a> ·
  <a href="SECURITY.md">Security</a>
</p>

![Centrale command screen with project selection, objective editor and provider status](docs/screenshots/command.png)

Centrale **v1.0** ships as a **native Windows desktop application** (Tauri v2 shell + bundled PyInstaller Python sidecar) with a full coding-agent orchestration harness. Start with **38 editable roles**, **20 reusable skills** and **7 preset teams**, coordinate official provider CLIs over isolated Git worktrees, and inspect every trace, diff and token cost locally.

## Core capabilities

- **Native Windows desktop shell (Tauri v2 + Python sidecar).** Single-instance window, system tray (Show / Hide / Quit), native file dialogs and desktop notifications backed by an ephemeral loopback FastAPI sidecar secured with a per-launch `CENTRALE_TOKEN`.
- **Read-only by default, opt-in isolated writes.** Tasks run in read-only / plan mode against detached Git worktrees unless you explicitly enable `allow_write` with a non-empty workspace and opt a DAG node into `workspace-write`.
- **Allowed-path ownership enforcement.** Write-enabled nodes can restrict edits to declared `allowed_paths`; diffs touching files outside those patterns are rejected before completion, and captured patches are scanned for common secret patterns.
- **Deterministic verification gates.** Attach allowlisted argument-array `verify_commands` (no shells) to write tasks. Failed or timed-out checks fail the task with bounded stdout/stderr traces and saved checkpoints.
- **Safe Git branch export.** Export any task patch onto a new branch from the pinned commit with explicit confirmation. Centrale never auto-merges or pushes to your checked-out branch.
- **Arbitrary multi-stage DAG editor.** Author teams with custom nodes (up to 64), dependencies, per-node duties, modes, allowed paths, verification commands, approval gates and fallback models—validated deterministically for cycles and schema compliance.
- **Live JSONL streaming & structured traces.** Stream provider events in real time over authenticated WebSockets into persistent SQLite traces, with automatic idle stall detection and error classification.
- **HITL approval & mid-run steering.** Pause tasks at `require_approval` gates to approve, reject or cancel, and send redacted steering notes to active tasks without restarting the run.
- **Checkpoint / resume & smart retries.** Persist task outputs, patches and verifier results in SQLite checkpoints, resume failed/paused/cancelled runs from completed checkpoints, and skip retries on non-retryable errors (`auth`, `invalid_model`, `policy`).
- **Durable SQLite v3 cost & token ledger.** Track historical usage by project, provider, model and role with strict separation between `measured` provider-reported tokens and `estimated` fallback counts.

## End-user installation

No installer has been published yet. Releases will provide a Windows x64 installer (`.exe`) and Linux x64 packages (`.deb` and AppImage).

Centrale itself needs no Python or browser. To do useful work you need Git and at least one provider CLI, signed in. Installing Codex or Deep Code from inside Centrale also needs Node.js and npm. On Windows, data is stored under `%LOCALAPPDATA%\dev.centrale.desktop`.

See [installation](docs/installation.md) for installer details and environment overrides.

### Connect a provider

Open **Providers → Install locally** or use an existing system CLI. Sign in through each provider's official interface; account eligibility, subscription limits and network access still apply.

| Provider | Setup | Supported use |
| --- | --- | --- |
| OpenAI Codex | Managed download or system CLI | Read-only & opt-in `workspace-write`, streaming, measured usage, review & team advice |
| Google Antigravity | Managed download or system CLI | Plan-mode & opt-in `workspace-write`, streaming, measured usage, review & team advice |
| Deep Code | Managed download | Interactive terminal and Plus setup |
| Claude Code | System detection | Availability check only |

Deep Code stays interactive because the verified CLI does not expose an enforced read-only mode for unattended execution.

## Build your team

1. **Set shared rules.** Open Projects → App-wide defaults to define recurring instructions and skills.
2. **Create a project.** Configure an objective, optional local Git workspace path, rules, skills and roster restrictions.
3. **Suggest or design a team.** Use local matching (zero tokens) or a model advisor, or edit a multi-stage DAG directly with per-node duties, modes, `allowed_paths`, `verify_commands` and approval gates.
4. **Preview and confirm.** Run Preview to inspect the pinned commit, resolved skills, modes and token budget, generating a SHA-256 `preview_id` required for submission.
5. **Supervise and export.** Follow live traces and diffs in Sessions, approve/reject/steer gated tasks, resume from checkpoints if interrupted, and explicitly export approved patches to a new Git branch.

![Suggested team with individual assignments across providers](docs/screenshots/team.png)

<details>
<summary><strong>Explore the role library, project editor and provider setup</strong></summary>

### Specialist roles

![Role library with department filters and editable specialist profiles](docs/screenshots/roles.png)

### Project configuration

![Project setup drawer showing rules and specialist access](docs/screenshots/project.png)

### Provider management

![Managed provider installations and available actions](docs/screenshots/providers.png)
</details>

## Developer setup & checks

Developer builds require Python 3.12+, Node.js 22.14+ with npm, Git, Rust stable (for Tauri v2) and PyInstaller (installed into `.venv` by the sidecar script).

```powershell
# Backend checks (with .venv active)
cd backend
python -m pytest -q
python -m ruff check .

# Frontend checks
cd ..\frontend
npm ci
npx eslint .
npx vitest run
npm run typecheck
npm run build

# Bundle Python sidecar for Tauri (from repo root)
cd ..
.\desktop\build-sidecar.ps1

# Run or build the native Tauri v2 desktop app
cd desktop\src-tauri
cargo tauri dev     # or: set CENTRALE_DEV_BACKEND=1 to attach to a running backend
cargo tauri build   # produces an NSIS installer on Windows, .deb and AppImage on Linux
```

Live provider tests are opt-in and may consume quota. For browser-mode scripts (`start.ps1` / `start.sh`), see [installation](docs/installation.md). Read [architecture](docs/architecture.md), [skills](docs/skills.md), [provider integration](docs/providers.md), [threat model](docs/security/threat-model.md) and [contribution rules](AGENTS.md).

## Disclaimer

Centrale is an independent open-source project. It is not affiliated with, endorsed by or sponsored by Anthropic, OpenAI, Google, Deep Code or any other provider. Product names belong to their owners.

You are responsible for your own provider accounts, for following each provider's terms, and for any charges, limits or account actions that result from your use. Review everything an agent produces before you rely on it.

Centrale is provided "as is", without warranty of any kind. To the extent the law allows, the authors accept no liability for any claim, damage or loss arising from its use. See the [licence](LICENSE) and the [provider policy](docs/provider-policy.md).
