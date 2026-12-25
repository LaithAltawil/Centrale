# Centrale: plan to public release

Status: approved, in progress. Reviewed 2026-12-25 at `feat/v1-harness-desktop` (adf03da), which is two commits ahead of `main`.

## Where it stands

| Check | Result |
| --- | --- |
| Backend tests | 230 passed, 2 skipped (Python 3.15 locally) |
| Ruff | Clean |
| Frontend tests and build | Green in CI. Not run locally: Node is not installed |
| Installer | Never built by the release workflow: no tags, no releases |
| Claude Code | Detection only. Execution is deliberately blocked |

The foundation is good. It is not releasable yet: multi-stage write runs do not pass code between stages, exports can fail, and the packaged app has never been tested.

## Decisions

| # | Decision | Outcome |
| --- | --- | --- |
| D1 | Provider terms | Only do what each vendor's terms allow. Anything unclear stays off in public builds until the vendor confirms it |
| D2 | Logo | Full redesign, chosen from rendered options |
| D3 | Licence | MIT |
| D4 | Platforms | Windows x64 and Linux x64. Linux follows as soon as possible, not after 1.0 |
| D5 | Code signing | Sign before 1.0. An unsigned beta needs a clear warning |
| D6 | Attribution | No AI co-author lines or generated footers |

## Branches

| Branch | Purpose |
| --- | --- |
| `main` | Stable releases only. Receives merges from `dev` when a release is ready |
| `dev` | Day-to-day development |
| `lab/engine` | Risky backend, provider and desktop experiments |
| `lab/interface` | Risky UI experiments |

Lab branches can break. Working results move to `dev`, then the lab branch is reset from `dev`.

## Release blockers

"Confirmed" means the code was read twice. "Likely" needs a packaged build to reproduce.

| ID | Problem | Where | State |
| --- | --- | --- | --- |
| B1 | A reviewer or second writer never sees the first writer's changes. Stages start from the base commit and only text is passed on | `engine.py:458,487`, `main.py:584` | Confirmed |
| B2 | Exported patches break on new binary files and alter CRLF in new files | `workspace.py:408-436` | Confirmed |
| B3 | Quitting can leave the backend and provider CLIs running and spending quota. Only the PyInstaller bootloader is killed | `lib.rs:220`, `centrale-backend.spec` | Likely |
| B4 | Patches with detected secrets can still be exported | `main.py:976-1007` | Confirmed |
| B5 | Verify commands run agent-written code with the user's real home folder | `workspace.py:94-137,735-753` | Reported |
| B6 | Ordinary repositories are rejected for having `.env.example` or a `keys` folder | `workspace.py:24-34,147` | Partly confirmed |
| B7 | Steering a running task reports success but does nothing | `engine.py:589-594,664` | Reported |
| B8 | 120 s without output kills a task. More than 4 MiB of output counts as a retryable crash | `providers.py:16,266-270` | Reported |
| B9 | DAG path and command fields remove spaces and newlines while typing | `DagEditor.tsx:482-503` | Confirmed |
| B10 | Backend failure at startup shows nothing and leaves no log | `lib.rs:134-135,304-326` | Confirmed (no logs) |
| B11 | No licence, no published installer, no database backup before migration | `release.yml`, `store.py:59-142` | Reported |

## Phase 0: Baseline

- Move `feat/v1-harness-desktop` to `dev`, create the lab branches and remove the old snapshots. `main` stays untouched until a release is ready.
- Install Node 22 and Python 3.12 locally to match CI.
- Add `CLAUDE.md` that imports `AGENTS.md`, and Claude subagents that mirror `.codex/agents`. `AGENTS.md` currently assumes GPT models only.
- Build the installer once from CI, unsigned, to expose packaging failures early.

**Done when:** CI is green on `dev` and an installer artifact opens on Windows.

## Phase 1: Make the engine trustworthy

1. **B1:** apply upstream patches to each dependent worktree in topological order, record that state as the task's baseline, and diff against it. A conflict fails the task with a clear message.
2. **B2:** generate patches with Git itself (`--binary`, intent-to-add) and keep them as bytes. Test with CRLF, binary, non-UTF-8, rename and delete cases.
3. **B4, B5:** block export on secret hits unless explicitly overridden. Give verifiers a temporary home folder and state the remaining risk in the UI. This is not a sandbox.
4. **B6:** warn on template files and directory names. Keep blocking real credentials.
5. **B7:** label steering "applies to the next attempt" until live steering exists.
6. **B8:** make the idle limit configurable. Never auto-retry an output overflow.
7. Pass proxy and CA settings through for corporate networks. Mark interrupted approvals correctly on restart.

**Done when:** a write, test, review, export run works end to end on a real repository, with a regression test for each item.

## Phase 2: Claude Code as a full provider

Today `codex` is one branch and everything else falls through to Antigravity.

1. **Provider interface.** One module per provider: `detect`, `auth_status`, `models`, `build_command`, `parse_event`, `result`, `classify_error`, `capabilities`. Move Codex and Antigravity first with no behaviour change. Later providers then need one module.
2. **Claude adapter.** Uses the user's installed CLI, with the prompt sent over stdin.

   | Need | Approach |
   | --- | --- |
   | Base | `-p --output-format stream-json --verbose --no-session-persistence` |
   | Read-only | `--tools "Read,Glob,Grep" --permission-mode dontAsk --strict-mcp-config` |
   | Write | Add `Edit,Write` with `--permission-mode acceptEdits --permission-prompts none`. No shell tool, so no commits or commands |
   | Isolation | `--setting-sources ""`, so a repository's hooks and settings are not loaded. Avoid `--bare`: it ignores subscription login |
   | Limits | `--max-budget-usd`, `--model`, `--effort`, plus Centrale's own timeout |
   | Sign-in check | `claude auth status` (JSON) |

   A live probe with Haiku on Claude Code 2.1.358 confirmed the read-only setup: only Read, Glob and Grep were exposed, no MCP servers loaded, and it could not create a file. Hook isolation still needs a test with a hostile repository.
3. **Results.** Read `is_error`, not `subtype`: authentication and rate-limit failures can report `success`. Take tokens from `modelUsage`. Show cost as an estimate. Surface `rate_limit_event`.
4. **Ledger.** Record input, output and cached tokens. They are currently always empty.
5. **UI.** Replace "Manual only" with real status, models, and which account type is active.
6. **Tests.** Recorded event fixtures for success, auth failure, rate limit, budget stop, malformed output and cancel, plus one opt-in live test. Test process-tree cancellation on Windows.

**Done when:** Claude can fill any team role, including a mixed team where Codex writes and Claude reviews.

### Claude policy

Anthropic's [legal page](https://code.claude.com/docs/en/legal-and-compliance) says third-party developers may not offer Claude.ai login in their apps or route requests through users' subscription credentials. It also says this does not prevent a user signing in to the unmodified Claude Code binary with their own subscription. Which side a local launcher falls on is unclear.

- Never read, store or forward Claude credentials. Do not bundle the CLI.
- Show sign-in instructions rather than a "Sign in" button.
- If Anthropic says no, the public build supports API-key accounts only.
- Use the name in plain text only. No Claude or Anthropic logos, and no implied endorsement.

## Phase 3: Brand and logo

The current mark is an indigo gradient tile with a C, a sparkle and a dot. It resembles many AI products, the sparkle blurs at 16 px, and only raster files exist.

| Direction | Idea |
| --- | --- |
| **A. Hub (recommended)** | A bold open C made of a few segments around a solid centre: separate agents, one control point. Works in one colour at 16 px |
| B. Junction | Lines meeting at a station-like node, from "centrale" as an exchange. Distinctive, but weaker as a small icon |
| C. Wordmark | Custom "centrale" lettering with a C monogram. Calm, but less memorable in the taskbar |

- Colour: near-black and warm neutral surfaces with one accent, replacing indigo-violet. Status colours stay separate from the accent.
- Deliver SVG masters, one-colour versions, and generated ICO and PNG sizes. Replace every use: app, favicon, tray, installer, README and docs.

**Done when:** you approve one direction from rendered options at 16, 32 and 256 px, on light and dark.

## Phase 4: UI rework

**Structure.** Reduce 11 sidebar items to five:

| New | Contains |
| --- | --- |
| Home | Objective, project, team, recent runs |
| Runs | Live progress, output, changes, approvals |
| Projects | Context, rules, access |
| Library | Agents, teams, skills, roles, models, knowledge |
| Settings | Providers, usage, appearance, data |

**Key screens**
- **First run:** check Git, detect providers, show sign-in steps, pick a repository, run a safe read-only sample.
- **Home:** one input with project and team chips. Advanced options stay collapsed.
- **Run view:** timeline beside the selected task, with Changes and Approve or Reject always visible. This is the screen that sells the product, so design it first.
- **Team builder:** graph with a side panel for the selected stage, replacing the long form.

**Order of work**
1. Fix B9 and the advisor that resets on each objective keystroke (`main.tsx:805`).
2. Split `main.tsx`, `registry.tsx` and `Inspector.tsx`. Move requests into one API module. Add tests for the main flow first.
3. Build tokens (colour, type, spacing, radius) and shared components: button, field, card, dialog, drawer, tabs, status, empty state.
4. Rebuild in order: shell, Run view, Home, first run, Library, Settings.
5. Follow the system theme. Fix the dark-mode white panels.
6. Accessibility: focus handling in drawers, unsaved-change warnings, landmarks, keyboard tabs, 4.5:1 contrast, status never by colour alone.
7. Plain wording: "Needs approval" instead of "HITL", "Workflow" instead of "DAG", "Can edit files" instead of `workspace-write`.

**Done when:** a new user reaches a finished read-only run without documentation, and every screen passes keyboard and contrast checks in both themes.

## Phase 5: Desktop hardening

- **B3:** package the backend as a folder rather than one file, put it in a Windows Job Object, and request graceful shutdown before killing it.
- Warn before closing during active runs, or stay in the tray. Restart or explain a crashed backend.
- **B10:** rotating redacted logs, an error dialog, and "Open logs".
- Back up the database before migration. Refuse to open a newer schema.
- Fix the documented data path, which likely differs from the real one. Check external links and the CSP in a packaged build.
- Retire the old browser launcher, its shortcuts and tests.

- **Linux:** build the backend and shell on Ubuntu, ship an AppImage and a `.deb`, and stop the whole process group on quit. Cover tray differences, missing WebKitGTK, terminal sign-in and data paths. Add the Linux build to CI now so it cannot fall behind.

**Done when:** install, upgrade, crash, quit and uninstall pass on clean Windows and Ubuntu VMs with no processes left behind.

## Phase 6: Release

1. LICENSE, third-party notices, CHANGELOG, a private security contact, and one version source. The frontend says 0.1.0 while the rest says 1.0.0.
2. Release workflow: test gate, tag and version match, pinned tools, signing, checksums, published GitHub Release. Ship one installer format (NSIS).
3. State real prerequisites. "No prerequisites" is wrong: Git and a provider CLI are needed.
4. New screenshots, short demo and rewritten README.
5. `1.0.0-beta.1` to a few outside testers. Fix what they hit, then `1.0.0`.

**1.0 gate:** all blockers closed, clean-VM pass, security review of write mode and Claude, D1 answered, no open data-loss or runaway-spend bugs.

**After 1.0:** auto-update, macOS, stronger sandboxing, live steering.

## Order and delegation

Phase 0 goes first. Then three tracks with separate files can run in parallel:

| Track | Work | Owns |
| --- | --- | --- |
| Engine | Phase 1, then Phase 2 | `backend/` |
| Interface | Phase 3, then Phase 4 | `frontend/` |
| Desktop | Phase 5 | `desktop/`, `.github/` |

Mid-tier agents implement well-specified items and cheap agents handle renames, fixtures and inventories. The main session owns the provider interface, B1, security choices, visual direction and final review. Each track gets its own worktree, and each phase ends with one independent review.

## Not verified

- Packaged-app behaviour, including B3 on a real build.
- Current Codex flags: Codex is not installed here.
- Whether Antigravity can edit files headlessly.
- Claude write mode. Only read-only was probed.
