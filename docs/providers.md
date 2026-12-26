# Provider setup

Centrale starts the official command-line tool installed on your computer, for one signed-in person. It does not read the tool's saved login. What is allowed and why is in the [provider policy](provider-policy.md).

Your prompts and the code an agent reads go to the provider you choose. Use only folders, tools and extensions you trust.

## Connect

| Provider | Setup |
| --- | --- |
| **Claude Code** | Install it from Anthropic, set `ANTHROPIC_API_KEY`, then restart Centrale. Supported cloud providers also work. Needs version 2.1.358 or newer. |
| **Codex** | Install it from Settings → Providers or use your own. Sign in with `codex login --with-api-key`. |
| **Antigravity** | Install it from Settings → Providers or use your own. Sign in with your Google account when asked. |
| **OpenCode** | Install it from Settings → Providers or use your own (1.19.6 up to, but not including, 2.0). Set at least one of `ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, `GEMINI_API_KEY`, `DEEPSEEK_API_KEY` or `OPENROUTER_API_KEY`, then restart Centrale. |
| **Deep Code** | Install it from Settings → Providers. It opens in a terminal and cannot take part in runs, because it has no verified read-only mode. |

Then choose **Check providers**. Released versions refuse Claude subscriptions and ChatGPT logins.

## How each tool is restricted

| Provider | Read-only step | Editing step |
| --- | --- | --- |
| Claude Code | Only the Read, Glob and Grep tools exist. Project settings, hooks and MCP servers are not loaded | Adds Edit and Write. No shell |
| Codex | Read-only sandbox, approvals set to never, shell tools off | Linux: workspace-write sandbox. Windows: off, because Codex 0.180.0's patch tool wrote outside the project in our test of 2026-12-26 |
| Antigravity | Plan mode, with writes, commands, MCP and URLs denied | Edits allowed, commands denied |
| OpenCode | Only the read, glob and grep tools exist. `.env` files and paths outside the project are denied | Adds edit and write. No shell |

OpenCode runs with an empty temporary home that is deleted afterwards. Its saved logins (such as ChatGPT or Copilot), personal settings, plugins and MCP servers are not used, and no session is kept. Its free hosted models are turned off, because the terms of some of them allow your prompts to be logged. Version 2 is refused for now: it renames the permission settings, so the restrictions have to be tested again first.

These are the tools' own restrictions. They reduce what an agent can do, but they are not a sandbox around the tool itself, and the tools still write their own logs and caches.

## Remaining allowance

| Provider | Source | Cost |
| --- | --- | --- |
| Antigravity | `agy usage --json`, its documented quota command | It reported zero tokens used |
| Claude Code | Limit events the tool sends during a run. They describe subscription limits, so an API key shows none | Nothing extra |
| OpenCode | Not shown. API keys have no allowance to report | |
| Codex | Not shown. Its documented lookup covers ChatGPT logins only | |

Centrale refreshes after each step and every 5 minutes while the app is open. If a lookup fails, the last answer stays, with its age.

## Good to know

- Leave the model empty to use the tool's default.
- Usage is what the tool reports. If it reports nothing, the number is marked as estimated.
- Cancelling stops the tool on your computer. It cannot undo a provider's charge.
- Known credential formats are masked in output, on a best-effort basis. Keep secrets out of prompts.

## Installing from Centrale

Codex, OpenCode and Deep Code come from npm at a fixed version with install scripts disabled. Antigravity comes from Google's official download, checked against its SHA-512 digest. A tool installed this way is used before one on your `PATH`.
