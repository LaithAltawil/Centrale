# Privacy

Centrale has no account, no server of its own, no telemetry, and it looks for a new version only if you ask it to. The app listens only on `127.0.0.1`. It still sends your work to the providers you choose, because that is how they answer.

## What leaves your computer

| To | What | When |
| --- | --- | --- |
| The provider of each step (Anthropic, OpenAI, Google, or the API behind OpenCode) | Your objective and rules, the repository guide (`AGENTS.md`, `CLAUDE.md` or `GEMINI.md`), saved notes and knowledge you attach, the step list, handovers and output of earlier steps (which can include code), your follow-up comments, and whatever repository files the tool reads or edits | When you approve and start a run |
| The tool you chat with | Your message, and the same project context as above. A tool that joins a chat later, or that lost its own history, also gets the earlier messages and answers | When you press Send |
| The provider you pick as team advisor | Your objective, the attached rules and a list of your agents | Only if you choose a model to suggest a team and confirm |
| The providers' tools | Sign-in checks, model lists and remaining allowance. These use no prompt | When the app starts or you refresh providers, and for allowance after steps and every 5 minutes while the window is connected |
| GitHub | A request for open issues and pull requests, through your own `gh` | When you open the Repository page or the issue picker |
| GitHub | A fetch from `origin` | When you ask for it |
| GitHub | One new branch and a draft pull request with the title and text you see | Only after you confirm |
| GitHub | A request for the public list of Centrale releases | Only when you click "Check for a new version", or when the app opens if you turned that on |
| npm registry or Google's download servers | A request for a provider tool | Only when you ask Centrale to install it |

Your setup command and checks are your own programs. They can use the network, for example `npm ci` downloads packages.

Each provider tool is a separate program made by its vendor. It may collect its own telemetry, keep its own history and use your settings for it. The vendor's terms and privacy policy apply, including how long they keep what you send.

Suspected secrets are redacted from tool output and error messages, and block an export until you confirm. This is pattern matching, not a guarantee: a file that a tool reads goes to its provider as it is.

## What is stored on your computer

| What | Where |
| --- | --- |
| Database: projects, library, runs, prompts, output, handovers, code changes, check results, token usage | `data.db` in `%LOCALAPPDATA%\dev.centrale.desktop` (Windows) or `~/.local/share/dev.centrale.desktop` (Linux). From source: `.centrale/data.db` |
| Database copies made before an upgrade | Next to `data.db`, named `data.db.backup-v...` |
| Logs (errors and status, without the access token) | `logs` in the same folder, 1 MiB per file with three older files |
| Tools you asked Centrale to install | `runtimes` in the same folder |
| Theme, whether to look for new versions, and the issue a run started from | The app window's browser storage |
| The sample project, if you ask for it | `sample-project` in the same folder as the database |
| Temporary copies of your repository | The system temporary folder, removed after use |
| The conversations of a chat | In the database, and also in the history of the tool you chat with (such as `.claude` or `.codex` in your user folder). The tool needs its copy to remember. Deleting a chat in Centrale does not delete that copy |
| Exported branches and `.centrale` workflow files | Your repository, only when you ask |

The database is not encrypted. Deleting a run removes its records from the database, but not from earlier database copies, exported branches or anything already sent. Uninstalling may leave the data folder; delete it yourself to remove everything.

## Sign-ins

Sign-ins and keys stay with the provider tools, `git` and `gh`. Centrale does not read or store their saved logins. API keys that you set as environment variables are passed to the tool that needs them.

In a run, Claude Code is asked not to save sessions (`--no-session-persistence`), Codex runs as ephemeral, and OpenCode gets a temporary home folder that is deleted afterwards. Antigravity may keep its own conversation history. In a chat, Claude Code, Codex and Antigravity do save the conversation.
