# Changelog

Changes that users notice. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow [Semantic Versioning](https://semver.org/).

## [Unreleased]

### Added

- Chat: talk to an agent message after message. Claude Code, Codex and Antigravity continue their own conversation, so they remember what was said. Another agent can join for any message and gets the written history. Editing is allowed per message, and your checks run after each change. To remember, the tool keeps a copy of the conversation in its own history on your computer.
- Antigravity's answers appear while it writes them.

## [0.9.0] - 2026-12-26

The first public beta.

### Added

- Claude Code and OpenCode as providers that can read and edit, next to OpenAI Codex and Google Antigravity.
- Strengths: put models in order for each kind of work (research, planning, code, testing, review and more). An agent set to "auto" uses your order, and the plan says which model was picked and why. Your own results are shown per model.
- A shared brief for every step of a run, including the repository's `AGENTS.md`, `CLAUDE.md` or `GEMINI.md`, and short handover notes from one step to the next. You can see what each step was sent, and save lines as project notes.
- Quick, Standard and Full run sizes.
- A second agent can review the work, and what it asks to change can go back to the writer for up to three rounds.
- Follow up on a finished result, with a note or comments on changed lines.
- A setup command and checks per project, so tests can run in each fresh copy.
- Repository page: a map of commits and branches, and your open pull requests and issues.
- Start from a GitHub issue and open a draft pull request, using your own GitHub CLI. Centrale asks first and never merges.
- Share teams and workflows as files in a `.centrale` folder. A file from someone else is shown to you before it can be used.
- Command line: start and inspect runs from a terminal or CI.
- Remaining allowance for the tools that report it, and token usage charts.
- Linux packages (`.deb` and AppImage) next to the Windows installer.
- A guided setup the first time Centrale opens: connect tools, choose a project, pick who is best at what and prepare a first run. It suggests test commands from the project's own files.
- A sample project with one bug on purpose, for trying Centrale without touching your own code.
- A Guide page with a checklist, ready-made starting points and a short word list.
- Look for a new version from Settings, or each time Centrale opens if you turn that on. It only links to the release.
- Logs, with "Open logs folder" in the tray menu.

### Changed

- New logo and a redesigned interface.
- Later steps now see the code changes of the steps before them, so a reviewer reviews the real change.
- Released builds use API keys for Claude Code and Codex. Claude subscriptions and ChatGPT logins are not supported.
- "Best of each" sends rejected work back to the writer once, like Standard.
- Codex no longer edits files on Windows. Its sandbox did not keep its patch tool inside the project, so Centrale picks another tool for those steps.
- After OpenCode is installed, Centrale says that an API key is the last step, and can open the Windows dialog for it.
- When a tool cannot be installed, the message says why.
- A step now learns which of your checks passed or failed in the steps before it.
- A check that cannot start because a Python package is missing says which one.
- The commit in a draft pull request carries the title you gave it.
- Exporting a result with failed or unfinished checks needs a second confirmation.
- Quitting while runs are active asks first.

### Fixed

- Exported branches keep binary files and line endings exactly.
- Quitting no longer leaves agents running in the background.
- Path and command fields in the workflow builder keep spaces and new lines while you type.
- Token usage is kept when a check fails after the agent has answered.
- A missing program in a check gives a message that says what to install.

### Security

- An agent can no longer make Centrale run a program by replacing the Git folder of its private copy.
- Settings inside a repository can no longer start programs during a preview, export, fetch or push, or send a pull request's code to an address you were not shown.
- Resuming a run keeps its token budget. Going past it needs your confirmation.
- Text from agents and project files can no longer imitate Centrale's own check results or a review verdict.
- Suspected secrets block an export until you confirm.
- The database is copied before an upgrade, and a database from a newer version is not opened.
- Licensed under MIT, with a list of third-party notices.
