<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/brand/logo-on-dark.svg">
    <img src="docs/brand/logo.svg" width="300" alt="Centrale">
  </picture>
</p>

<p align="center"><strong>Every model has a strength. Put each one to work where it is best.</strong></p>

<p align="center">
  <a href="https://github.com/LaithAltawil/Centrale/actions/workflows/ci.yml"><img alt="Build and test" src="https://github.com/LaithAltawil/Centrale/actions/workflows/ci.yml/badge.svg?branch=dev"></a>
  <a href="LICENSE"><img alt="MIT licence" src="https://img.shields.io/badge/licence-MIT-0F2B26"></a>
</p>

<p align="center">
  <a href="#why-centrale">Why</a> ·
  <a href="#how-the-harness-works">How it works</a> ·
  <a href="#install">Install</a> ·
  <a href="#providers">Providers</a> ·
  <a href="#safety-and-its-limits">Safety</a> ·
  <a href="docs/roadmap.md">Roadmap</a>
</p>

Centrale is a free desktop app for Windows and Linux. You say which AI model you trust for research, code, review and other work. Centrale sends each step to the right one, gives them all the same context, and checks the result with your own tests.

It works with Claude Code, OpenAI Codex, Google Antigravity and OpenCode, on your computer and your Git repositories.

> **Status:** public beta. [Download 0.9.0](https://github.com/LaithAltawil/Centrale/releases) or [run it from source](docs/installation.md#developer-setup).

![Demo: an objective goes to three models, the reviewer asks for a missing test, the writer adds it, and the change is ready to review](docs/screenshots/demo.gif)

<p align="center"><sub>The real app with a sample project. The AI answers are simulated.</sub></p>

![The Strengths page: an order of models for each kind of work, next to your own results](docs/screenshots/strengths.png)

## Why Centrale

Models are good at different things, and the best one for a job changes every few months. Using several by hand means copying text between tools, and each one starts without knowing what the others found.

| | What Centrale does |
| --- | --- |
| **You choose who does what** | Put models in order for nine kinds of work: research, planning, code, tests, review, docs, design, security and data. Add your reason. The starting order is only a suggestion |
| **The right model gets the step** | Agents set to Auto use your first choice for that work. If it is not available, the next one takes over, and the plan tells you before anything starts |
| **They all know the same things** | Every model gets the same brief and leaves short handover notes for the steps after it. You can read exactly what each one was told |
| **Results are proven** | Your tests decide whether a step passed, not the agent. A second model can review the work and send it back |
| **Your experience counts** | Centrale shows how each model did on your own projects. It may suggest a new order, but never changes yours |

## What a run looks like

1. **Describe the result**, or start from a GitHub issue.
2. **Pick a size.** Quick is one agent and your checks. Standard adds a reviewer. Full is a team, such as **Best of each**: your best researcher, then your best coder, then your best reviewer.
3. **Review the plan.** You see each step, the model and why it was chosen, permissions, checks and the token limit.
4. **Watch it work.** Follow the line map live, answer approval requests and send notes.
5. **Follow up.** Comment on a changed line, and an agent continues from there.
6. **Export** to a new branch or open a draft pull request. Your own branch is never changed.

![A run drawn as a line map, with the steps and the selected step's changes](docs/screenshots/run.png)

## Chat

For questions and small changes, open **Chat** and talk to one agent. It remembers the conversation, and you can bring in another agent for any message. Each message only reads unless you allow editing, your checks run after every change, and your own files stay as they are. When you like the result, open the chat as a run to export it.

## How the harness works

A coding tool on its own is one agent in one folder. The harness is everything Centrale puts around it: who does what, in which order, with which model and permissions, on which copy of the code, at what cost, and what has to be true before the result counts. New to these words? See [concepts](docs/concepts.md).

```mermaid
flowchart TB
    you(["You describe a result"])
    strengths[/"<b>Strengths</b><br/>your order of models<br/>for each kind of work"/]
    library[/"<b>Library</b><br/>roles, skills, teams,<br/>project rules"/]
    planner["<b>Planner</b><br/>builds the steps and picks a model for each"]
    approve{"You approve<br/>the exact plan"}
    copy["<b>Private copy of the code</b><br/>changes so far, then your setup command"]
    brief[/"<b>Shared brief and handover notes</b><br/>the same facts for every model"/]
    tools[["<b>The model you trust for this job</b><br/>Claude Code · Codex · Antigravity · OpenCode"]]
    verify{"<b>Your checks</b><br/>tests, path rules,<br/>secret scan"}
    review{"<b>Review</b><br/>by another agent"}
    result(["You read and comment"])
    branch["New branch or draft pull request<br/>never merged for you"]
    learned[("<b>Your results</b><br/>which model did well<br/>at which work")]

    you --> planner
    strengths --> planner
    library --> planner
    planner --> approve --> copy --> tools
    brief --> tools
    tools --> verify
    verify -->|"failed: try again"| copy
    verify -->|passed| review
    review -->|"asks for changes"| copy
    review -->|approves| result
    result -->|"follow up"| copy
    result -->|"you export"| branch
    review -.-> learned
```

### The parts

| Part | What it does |
| --- | --- |
| **Strengths** | Your order of models for each kind of work, your reason, and the results so far |
| **Library** | Editable roles, skills (short reusable instructions) and preset teams. A project adds its own rules and limits which roles may be used |
| **Planner** | Turns your choice into a graph of up to 64 steps, picks a model for each and refuses permissions you did not grant. The plan gets a fingerprint. If anything changes, you have to review it again |
| **Shared brief** | The same goal, rules, project guide and saved notes for every model. Centrale writes it without using a model |
| **Scheduler** | Starts every step whose earlier steps are finished. Up to 4 runs can be active at once |
| **Budget** | Reserves tokens before a step starts, then replaces the reservation with what the tool reports. Cached input counts as a tenth. A run pauses if it cannot afford the next step. A step already running can go over, because its usage is only known afterwards |
| **Private copies** | Each step gets a temporary Git worktree at the commit you previewed, with the changes of the steps before it. A setup command such as `npm ci` prepares it |
| **Provider adapters** | Turn a step into each tool's official command line with explicit permissions, and its output into one activity feed |
| **Checks** | Your own commands, such as `pytest` or `npm test`, run by Centrale without a shell from a fixed list of allowed programs |
| **Reviews** | End with a clear verdict. "Changes" can send the work back for a limited number of rounds. An unclear answer never counts as approval |
| **Local database** | Saves progress after every step, so an interrupted run can continue |
| **Export** | Rebuilds the change on the original commit as a new branch. Suspected secrets and failed checks each need a second confirmation |

## Your repository as a line map

The Repository page draws your Git history like a railway map: branches are tracks, commits are stations and merges are junctions. Branches made by Centrale are yellow and link to their run. Beside it are the open pull requests and issues.

![The Repository page with the history drawn as a line map](docs/screenshots/repository.png)

The history works without GitHub. Issues and pull requests use GitHub's own `gh` tool with your sign-in, which Centrale never reads.

## Use fewer tokens

- **Quick is the default.** More agents only when you ask for them.
- **Checks cost nothing.** Your tests run on your computer.
- **Shared text comes first** in every prompt, so tools can reuse it from their cache where they support that.
- **You can see it.** Usage shows measured tokens, the share read from cache and, where a tool reports it, what is left of your allowance. Estimates are always marked.

| Provider | Remaining allowance |
| --- | --- |
| Antigravity | 5-hour and weekly limits for each model group |
| Claude Code, Codex and OpenCode with an API key | There is no allowance to show, only the tokens used |

## Install

Download the beta from [Releases](https://github.com/LaithAltawil/Centrale/releases): a Windows installer (`.exe`) or a Linux package (`.deb` or AppImage), all 64-bit. The Windows installer is not signed yet, so Windows may warn you. `SHA256SUMS` lets you check that your download is the file GitHub built.

You need **Git** and **at least one provider** below. The app brings its own Python. Node.js is needed only if Centrale installs Codex, OpenCode or Deep Code for you. See [installation](docs/installation.md).

The first time it opens, Centrale guides you through connecting a tool, choosing a project and preparing a first run. A small sample project is included, so you can try it without touching your own code.

## From a terminal

```bash
python -m app.cli run "Fix the login bug" --project my-app --allow-write --export centrale/login-fix
```

It uses the same engine, limits and database as the app. See [command line](docs/command-line.md).

## Providers

| Provider | Connect with | Read | Edit | Notes |
| --- | --- | --- | --- | --- |
| **Claude Code** | Anthropic API key, or a supported cloud provider | Yes | Yes | Uses your own installation |
| **OpenAI Codex** | OpenAI API key | Yes | Linux only | Centrale can install it |
| **Google Antigravity** | Google account or API key | Yes | Yes | Centrale can install it |
| **OpenCode** | Your API key for Anthropic, OpenAI, Google, DeepSeek or OpenRouter | Yes | Yes | Centrale can install it |
| **Deep Code** | Its own setup | No | No | Opens in a terminal only |

Released versions do not support Claude subscriptions or ChatGPT logins, because the vendors have not confirmed that this use is allowed. The [provider policy](docs/provider-policy.md) explains each decision, and [provider setup](docs/providers.md) covers the details.

## Safety and its limits

- **Read-only by default.** Editing has to be allowed for the run and for the individual step.
- **Path rules.** Limit a step to certain files. A change outside them fails the step.
- **Your sign-ins stay with the tools.** Centrale does not read, store or forward their saved logins.
- **Local only.** The app listens on your computer alone and has no Centrale account or server. Your prompts and code still go to the providers you choose.
- **Nothing lands by itself.** Centrale never merges or edits your checked-out branch. It pushes one new branch only when you confirm a draft pull request.

**This is not a sandbox.** Agents and checks run as your user account. A check runs code that an agent may have just written, so use only repositories you trust. The [threat model](docs/security/threat-model.md) has the details, and [SECURITY.md](SECURITY.md) explains how to report a problem.

## Build from source

You need Python 3.12+, Node.js 22.14+ and Git, plus Rust for the desktop shell. Follow the [developer setup](docs/installation.md#developer-setup).

| Folder | Contents |
| --- | --- |
| `backend/` | The harness: planner, scheduler, workspaces, providers and API (Python, FastAPI, SQLite) |
| `frontend/` | The interface (React, TypeScript) |
| `desktop/` | The desktop shell and installers (Tauri, Rust) |
| `docs/` | [Concepts](docs/concepts.md), [command line](docs/command-line.md), [architecture](docs/architecture.md), [skills](docs/skills.md), [providers](docs/providers.md), [release plan](docs/release-plan.md) and [roadmap](docs/roadmap.md) |

Work happens on `dev`. `main` holds stable releases. Start with [contributing](CONTRIBUTING.md) and see what comes next in the [release plan](docs/release-plan.md).

## Disclaimer

Centrale is an independent open-source project. It is not affiliated with, endorsed by or sponsored by Anthropic, OpenAI, Google, Deep Code or any other provider. Product names belong to their owners.

You are responsible for your own provider accounts, for following each provider's terms, and for any charges, limits or account actions that result from your use. Review everything an agent produces before you rely on it.

Centrale is provided "as is", without warranty of any kind. To the extent the law allows, the authors accept no liability for any claim, damage or loss arising from its use. See the [licence](LICENSE) and the [provider policy](docs/provider-policy.md).
