# Provider policy

Last checked: 2026-12-25. This is a careful reading of public terms, not legal advice. Recheck before each release.

## Rules

1. Run only the vendor's official, unmodified CLI, on the user's own computer.
2. Never read, store, copy or forward a login or token. Sign-in happens in the vendor's own tool.
3. One person, their own account. No sharing, pooling, reselling or proxying.
4. A route is on in public builds only if the vendor's own text allows it. Unclear routes stay off until the vendor confirms in writing.
5. Use vendor names in plain text to say what Centrale works with. No vendor logos and no implied endorsement.

## Account logins for Claude and Codex

Decided 2026-12-25: released installers do not support running Claude Code on a Claude subscription or Codex on a ChatGPT login. There is no setting to turn it on. This changes only if the vendor confirms in writing that it is allowed.

Developers running Centrale from source have a switch for testing on their own account. Released builds ignore it. `scripts/build_personal.ps1` makes an installer for the developer's own computer with those logins on. It says so in the app, must not be shared, and GitHub's build stops if its marker file is present. Neither changes the vendor's terms: whoever uses them carries the risk.

## Current providers

| Provider | Route | Public build | Basis |
| --- | --- | --- | --- |
| Claude Code | API key or supported cloud provider | On | [Legal page](https://code.claude.com/docs/en/legal-and-compliance): developers "should use API key authentication" |
| Claude Code | Claude subscription | Off, ask Anthropic | Same page: no routing requests "through Free, Pro, Max, or Ultra plan credentials on behalf of their users", though users may sign in to the unmodified binary themselves |
| Codex | API key | On | [Auth docs](https://learn.chatgpt.com/docs/auth): "Use API key authentication for programmatic Codex CLI workflows" |
| Codex | Launching the CLI on a ChatGPT login | Off, ask OpenAI | API keys are "the right default for automation"; nothing covers a third-party launcher |
| Codex | Sign in with ChatGPT for open-source local apps | Candidate | [OpenAI's supported route](https://developers.openai.com/siwc/token-sharing-open-source). Centrale would handle tokens, so it needs its own security design and an exception to rule 2 |
| Antigravity | Google account or API key | On | [Terms](https://antigravity.google/terms): "using the Antigravity CLI in headless mode" and calling it "as a tool or subagent from another harness" is permitted |
| Gemini CLI | Gemini or Vertex API key | On when added | [FAQ](https://geminicli.com/docs/resources/faq): "the supported and secure method" |
| Gemini CLI | Google login | Off | Same FAQ: piggybacking on its OAuth is "a direct violation" |
| OpenCode | The user's own Anthropic, OpenAI, Google, DeepSeek or OpenRouter API key | On | MIT CLI, and [`opencode run`](https://opencode.ai/docs/cli/) is "designed for scripts, CI jobs, and other workflows" |
| OpenCode | ChatGPT, Copilot or other account logins, and the free hosted models | Off | The account vendors' terms apply as above. Some free models log prompts |
| Deep Code | DeepSeek API key | On once a read-only mode is verified | MIT CLI; DeepSeek's platform terms allow integration into applications |
| Deep Code | Plus plan | Off, ask the vendor | Terms are silent on automation |

Do not bundle Claude Code or Antigravity. Link to the vendor's installer. Codex and Gemini CLI (Apache 2.0) and OpenCode and Deep Code (MIT) may be redistributed with their notices.

## Candidates

| CLI | Verdict |
| --- | --- |
| GitHub Copilot | First to add. GitHub [documents](https://docs.github.com/en/copilot/reference/copilot-cli-reference/acp-server) custom frontends and multi-agent use |
| Qwen Code | Possible with a pay-as-you-go key once its API terms are read. Coding Plan keys are prohibited for automation |
| Aider | Allowed with the user's own key, but has no JSON output |
| Cursor, Grok Build, Kimi Code, Amp | Not now. Terms are unclear |
| Mistral Vibe | Not now. Terms restrict combining it with other products |
| Kiro | No. Its [FAQ](https://kiro.dev/faq/) bars third-party automation harnesses |

## Questions to send vendors

> Centrale is a free, open-source desktop app. It starts the user's own installed, unmodified CLI on their own computer, signed in by them. It never accesses credentials. May users run it on their subscription login?

Send to Anthropic, OpenAI and the Deep Code vendor. Record each answer here with its date.
