<p align="center">
  <img src="frontend/public/centrale.png" width="88" alt="Centrale logo">
</p>

<h1 align="center">Centrale</h1>
<p align="center"><strong>Build an AI coding team for each project.</strong><br>
Choose specialists, share rules and review the work from one desktop window.</p>

<p align="center">
  <a href="https://github.com/LaithAltawil/Centrale/actions/workflows/ci.yml"><img alt="Build and test" src="https://github.com/LaithAltawil/Centrale/actions/workflows/ci.yml/badge.svg"></a>
  <a href="#quick-start">Quick start</a> ·
  <a href="#build-your-team">Team setup</a> ·
  <a href="docs/providers.md">Providers</a> ·
  <a href="SECURITY.md">Security</a>
</p>

![Centrale command screen with project selection, objective editor and provider status](docs/screenshots/command.png)

Centrale runs locally and coordinates coding tools through their official CLIs. Start with **38 editable roles**, **20 reusable skills** and **7 preset teams**. A typical review brings together a developer, a test specialist and an independent reviewer. You can change every model assignment before running.

## Quick start

Install Git, Python 3.12+, Node.js 22.14+ with npm, and Edge, Chrome or Chromium. The first setup downloads dependencies and builds the interface. Later desktop launches reuse that build.

```sh
git clone https://github.com/LaithAltawil/Centrale.git
cd Centrale
```

| Platform | First setup | Later launches |
| --- | --- | --- |
| Windows x64 · PowerShell | `.\start.ps1 -Desktop` | Open the Centrale shortcut or `desktop.cmd` |
| Ubuntu x64 · Bash | `bash start.sh --desktop` | `bash desktop.sh` |

For a browser tab, omit the desktop option and open [localhost](http://127.0.0.1:8000). Run only one instance per database. See [installation](docs/installation.md) and [desktop lifecycle](desktop/README.md).

### Connect a provider

Open **Providers → Install locally**. No global provider CLI installation is required. Sign in through each provider's official interface. Account eligibility, subscription limits and network access still apply.

| Provider | Setup | Supported use |
| --- | --- | --- |
| OpenAI Codex | Managed download or system CLI | Read-only tasks, review and team advice |
| Google Antigravity | Managed download or system CLI | Plan-mode tasks, review and team advice |
| Deep Code | Managed download | Interactive terminal and Plus setup |
| Claude Code | System detection | Availability check only |

Deep Code stays interactive because the verified CLI does not expose an enforced read-only mode for unattended work.

## Build your team

1. **Set shared rules.** Open Projects → App-wide defaults. Add recurring instructions and skills such as requiring evidence for repository claims.
2. **Create a project.** Save an objective, optional repository path, rules and skills. Restrict the roster by role or agent, or leave the lists empty to allow all eligible profiles.
3. **Suggest a team.** Local matching ranks candidates by role and task coverage without spending tokens. For model advice, select an available advisor such as Astra or an Antigravity model. Review the proposed responsibilities, independent reviewer and individual provider assignments.
4. **Preview the run.** Inspect the pinned commit, instructions, skill versions and token budget. Confirm before sharing data with providers. A changed plan requires a fresh preview.
5. **Review results.** Sessions shows task dependencies, events and outputs. Approve or reject the result locally. Approval does not merge changes.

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

## Runtime and privacy

The desktop launcher uses the system browser in app mode with a dedicated local profile. It starts one loopback server and shuts it down when the app closes. The task graph and charts load on demand. WebSockets trigger refreshes, and the session list fetches 50 compact summaries at a time.

Centrale stores configuration, prompts and results in local SQLite. Providers can send data to remote services. Use trusted, nonsensitive repositories. Git worktrees share metadata, and provider controls do not guarantee isolation from other files on the computer. Read the [threat model](docs/security/threat-model.md) before using a real workspace.

## Development

With the virtual environment active, run the backend checks from `backend` and frontend checks from `frontend`.

```sh
cd backend
python -m pytest -q
python -m ruff check .
cd ../frontend
npm ci
npm run typecheck
npm run build
```

Live provider tests are opt-in and may use quota. See [architecture and limitations](docs/architecture.md), [skills](docs/skills.md), [provider integration](docs/providers.md) and [contribution rules](AGENTS.md).
