# Local provider support

Centrale launches the official CLI on the same computer for a single signed-in user. Prompts and workspace context can reach the provider. Use only trusted directories, CLI installations and extensions. Read-only execution constrains agent actions. It cannot guarantee confidentiality or prevent the CLI from updating its own logs, sessions or caches. Review local hooks and MCP configuration before use.

| CLI checked | Configuration and limits |
| --- | --- |
| Codex 0.180.0 | Run `codex login` with ChatGPT. Centrale checks `codex login status` and reads visible names from the CLI model cache, which may be stale. [Codex exec](https://developers.openai.com/codex/noninteractive/) runs ephemeral, read-only, with approvals set to never and shell tools disabled. [ChatGPT plan limits and credits](https://help.openai.com/en/articles/11369540-using-codex-with-your-chatgpt-plan) apply. |
| Antigravity 1.6.3 | Run `agy login`. Diagnostics call `agy models`, which can use the network. [Headless mode](https://antigravity.google/docs/cli/headless/) receives a single task through stdin in [plan mode](https://antigravity.google/docs/cli/modes/), with [denials](https://antigravity.google/docs/permissions/?tab=cli) for writes, commands, MCP and URL actions. Answers can be plans. [Google's FAQ](https://antigravity.google/docs/faq/) allows the official CLI as a subagent and prohibits raw model proxying or account pooling. |
| Deep Code 0.7.2 | Managed installation, interactive terminal and Plus setup only. [Deep Code](https://www.deepcodeplus.com/docs/getting-started) defaults to permissive tool use. Installed one-shot help provides no enforced read-only flag. [Plus pricing](https://www.deepcodeplus.com/plus/plan) does not establish permission for this integration. |
| Claude Code | Absent locally. Detection only. Anthropic documents [print mode](https://code.claude.com/docs/en/cli-reference) and [restrictions on routing subscription requests](https://code.claude.com/docs/en/legal-and-compliance). No subscription credentials are extracted or forwarded. |

Leave the model blank for the CLI default. Discovery cannot guarantee current entitlement, remaining quota, or cost. Check the account's billing and overage settings before running tasks. No paid model requests were used for validation.

Only the final response is emitted, with best-effort masking of common credential formats. Keep secrets out of prompts and workspaces. Each input and output stream is capped at 4 MiB. Usage is Codex input plus output or Antigravity total tokens when supplied. CLI failures omit raw logs. Cancellation targets the local process tree and cannot undo provider-side charges.

## Managed setup

In Providers choose Install locally to download an official CLI without a global installation. Windows x64 uses %LOCALAPPDATA%/Centrale/runtimes. Linux x64 uses $XDG_DATA_HOME/Centrale/runtimes or ~/.local/share/Centrale/runtimes. Managed installations take precedence over PATH. Native sign-in remains with each CLI.

Centrale installs pinned Codex and Deep Code packages through npm with lifecycle scripts disabled. Antigravity uses the official [CLI distribution](https://antigravity.google/docs/cli/getting-started/), downloads the current platform release and checks its SHA-512 digest. Setup can require several hundred MB per provider. The app does not redistribute these executables. To replace a managed version, close Centrale and move the corresponding runtime folder aside before reinstalling.

Choose Sign in or Set up Plus to launch the managed provider terminal. After completing authentication, choose Check providers. Deep Code's Open CLI starts an independent interactive session in a dedicated terminal directory. The dashboard does not supervise this session or meter it. Linux desktop sign-in requires x-terminal-emulator.
