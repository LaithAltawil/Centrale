<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/brand/logo-on-dark.svg">
    <img src="docs/brand/logo.svg" width="300" alt="Centrale">
  </picture>
</p>

<p align="center"><strong>Run your AI coding tools as one team, on your own computer.</strong></p>

<p align="center">
  <a href="https://github.com/LaithAltawil/Centrale/actions/workflows/ci.yml"><img alt="Build and test" src="https://github.com/LaithAltawil/Centrale/actions/workflows/ci.yml/badge.svg?branch=dev"></a>
  <a href="LICENSE"><img alt="MIT licence" src="https://img.shields.io/badge/licence-MIT-0F2B26"></a>
</p>

<p align="center">
  <a href="#how-the-harness-works">How it works</a> ·
  <a href="#install">Install</a> ·
  <a href="#providers">Providers</a> ·
  <a href="#safety-and-its-limits">Safety</a> ·
  <a href="docs/roadmap.md">Roadmap</a>
</p>

Centrale is a free desktop app for Windows and Linux. You describe a result, and it runs Claude Code, OpenAI Codex, Google Antigravity and OpenCode as a team: one agent writes the change, your tests check it, and another agent reviews it. Each agent works on its own copy of your Git repository. You decide what gets exported, and always to a new branch.

> **Status:** in development. No installer has been published yet, but you can [run it from source](docs/installation.md#developer-setup).

![A Centrale run: the steps on the left, the selected step's code changes on the right](docs/screenshots/run.png)

## What a run looks like

1. **Describe the result** and pick a Git repository.
2. **Choose a team.** Use a preset, let Centrale suggest one, or build your own workflow.
3. **Review the plan.** You see every step, its permissions and the token budget before anything starts.
4. **Watch it work.** Follow the output live, answer approval requests, and send notes to a step.
5. **Export the result** to a new branch. Your checked-out branch is never changed.

## How the harness works

A coding tool on its own is one agent in one folder. The harness is everything Centrale puts around it: who does what, in which order, with which permissions, on which copy of the code, at what cost, and what has to be true before the result counts.

```mermaid
flowchart TB
    you(["You describe a result and pick a Git repository"])
    library[/"Library: roles, skills, teams, project rules"/]
    planner["<b>Planner</b><br/>builds the steps, checks permissions and budget"]
    approve{"You approve<br/>the exact plan"}

    subgraph step ["Every step, in parallel where possible"]
        direction TB
        gate["<b>Scheduler</b><br/>earlier steps done? approval given? budget left?"]
        copy["<b>Private copy of the code</b><br/>pinned commit + changes from earlier steps"]
        adapter["<b>Provider adapter</b><br/>sets read-only or edit permissions"]
        tools[["Claude Code · Codex · Antigravity · OpenCode"]]
        diff["<b>Capture changes</b><br/>path rules and secret scan"]
        verify{"<b>Your checks</b><br/>tests, linters"}
        gate --> copy --> adapter --> tools --> diff --> verify
        verify -->|"failed: try again<br/>if retries are left"| gate
    end

    store[("<b>Local database</b><br/>saves progress, activity and usage,<br/>so a run can resume")]
    review(["You review the changes"])
    branch["New Git branch<br/>never merged or pushed for you"]

    you --> planner
    library --> planner
    planner --> approve --> gate
    verify -->|"passed, all steps done"| review -->|"you export"| branch
    step <-.-> store
```

### The parts

| Part | What it does |
| --- | --- |
| **Library** | 38 editable roles, 20 skills (short reusable instructions) and 7 preset teams. A project adds its own rules and limits which roles may be used. |
| **Planner** | Turns a team into a graph of up to 64 steps and rejects loops, unknown steps and permissions you did not grant. The plan gets a fingerprint. If anything changes, you have to review it again. |
| **Scheduler** | Starts every step whose earlier steps are finished, so independent work runs in parallel. Up to 4 runs can be active at once. |
| **Budget** | Reserves tokens before a step starts, then replaces the reservation with what the tool reports. A run that cannot afford its next step pauses instead of overspending on it. |
| **Private copies** | Each step gets a temporary Git worktree at the commit you previewed, plus the changes from the steps it depends on. That is how a reviewer sees the writer's code. |
| **Provider adapters** | Translate one step into each tool's official command line, with read-only or edit permissions set explicitly, and turn its output into one common activity feed. |
| **Checks** | Your own commands, such as `pytest` or `npm test`, run without a shell from a fixed list of allowed programs. A step fails if its check fails, whatever the agent claims. |
| **Local database** | Stores progress after every step. If a run is interrupted, resume it and finished steps are not paid for again. |
| **Export** | Rebuilds the change on the original commit and saves it as a new branch. Suspected secrets block the export until you confirm. |

### One step, from start to finish

```mermaid
stateDiagram-v2
    state "Needs approval" as Approval
    [*] --> Waiting
    Waiting --> Approval: approval required
    Waiting --> Running: ready
    Waiting --> Paused: budget too low
    Waiting --> Blocked: earlier step failed
    Approval --> Running: you approve
    Approval --> Rejected: you reject
    Running --> Finished: checks passed
    Running --> Retrying: failed, retries left
    Retrying --> Running
    Running --> Paused: provider limit
    Running --> Failed: no retries left
    Finished --> [*]
```

A retry can switch to a fallback model you chose. Paused, failed and cancelled runs can be resumed from the last finished step.

## See what you have left

The sidebar shows the limit closest to running out for each tool. **Settings → Usage** shows all of them, with reset times, next to the tokens used through Centrale.

![The usage page with remaining allowance for each provider](docs/screenshots/usage.png)

| Provider | Remaining allowance | Updated |
| --- | --- | --- |
| Antigravity | 5-hour and weekly limits for each model group | After each step, and every 5 minutes while the app is open |
| Claude Code | No balance is available for an API key | |
| Codex | No balance is available for an API key | |
| OpenCode | No balance is available for an API key | |

Centrale shows only what a tool officially reports. It never guesses a remaining balance.

## Install

There is no published installer yet. Releases will include a Windows installer (`.exe`) and Linux packages (`.deb` and AppImage), all 64-bit.

You need **Git** and **at least one provider** below. The app brings its own Python. Node.js is needed only if Centrale installs Codex, OpenCode or Deep Code for you. See [installation](docs/installation.md).

## Providers

| Provider | Connect with | Read | Edit | Notes |
| --- | --- | --- | --- | --- |
| **Claude Code** | Anthropic API key, or a supported cloud provider | Yes | Yes | Uses your own installation |
| **OpenAI Codex** | OpenAI API key | Yes | Yes | Centrale can install it |
| **Google Antigravity** | Google account or API key | Yes | Yes | Centrale can install it |
| **OpenCode** | Your API key for Anthropic, OpenAI, Google, DeepSeek or OpenRouter | Yes | Yes | Centrale can install it |
| **Deep Code** | Its own setup | No | No | Opens in a terminal only |

Released versions do not support Claude subscriptions or ChatGPT logins, because the vendors have not confirmed that this use is allowed. The [provider policy](docs/provider-policy.md) explains each decision, and [provider setup](docs/providers.md) covers the details.

## Safety and its limits

- **Read-only by default.** Editing has to be allowed for the run and for the individual step.
- **Path rules.** Limit a step to certain files. A change outside them fails the step.
- **Your sign-ins stay with the tools.** Centrale does not read, store or forward their saved logins.
- **Local only.** The app listens on your computer alone and has no Centrale account or server. Your prompts and code still go to the providers you choose.
- **Nothing lands by itself.** Centrale never merges, pushes or edits your checked-out branch.

**This is not a sandbox.** Agents and checks run as your user account. A check runs code that an agent may have just written, so use only repositories you trust. The [threat model](docs/security/threat-model.md) has the details, and [SECURITY.md](SECURITY.md) explains how to report a problem.

## Build from source

You need Python 3.12+, Node.js 22.14+ and Git, plus Rust for the desktop shell. Follow the [developer setup](docs/installation.md#developer-setup).

| Folder | Contents |
| --- | --- |
| `backend/` | The harness: planner, scheduler, workspaces, providers and API (Python, FastAPI, SQLite) |
| `frontend/` | The interface (React, TypeScript) |
| `desktop/` | The desktop shell and installers (Tauri, Rust) |
| `docs/` | [Architecture](docs/architecture.md), [skills](docs/skills.md), [providers](docs/providers.md), [release plan](docs/release-plan.md) and [roadmap](docs/roadmap.md) |

Work happens on `dev`. `main` holds stable releases. See the [contribution rules](AGENTS.md).

## Disclaimer

Centrale is an independent open-source project. It is not affiliated with, endorsed by or sponsored by Anthropic, OpenAI, Google, Deep Code or any other provider. Product names belong to their owners.

You are responsible for your own provider accounts, for following each provider's terms, and for any charges, limits or account actions that result from your use. Review everything an agent produces before you rely on it.

Centrale is provided "as is", without warranty of any kind. To the extent the law allows, the authors accept no liability for any claim, damage or loss arising from its use. See the [licence](LICENSE) and the [provider policy](docs/provider-policy.md).
