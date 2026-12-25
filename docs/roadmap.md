# Roadmap

What comes after the current work, in order. The path to 1.0 itself is in the [release plan](release-plan.md). Everything here follows the [provider policy](provider-policy.md).

Each item says what "done" means, so it can be built and checked on its own.

## Before the beta: finish what exists

| Item | Why | Done when |
| --- | --- | --- |
| Warn before quitting | Quitting stops active runs without asking | Quit names the active runs and offers to keep them going |
| Warn when exporting a step whose checks failed | The export only looks for a change, not for a passed check | The dialog names the failed check and needs a second confirmation |
| Clear message when a check's program is missing | On Windows, `python` can be a Microsoft Store placeholder that fails with a confusing message | The placeholder is skipped, or the message says what to install |
| Finish the design of the workflow builder, editors and usage charts | They have the new colours but the old layout | Checked on screen in light and dark, at 1280 and 700 pixels |
| Show the disclaimer during setup | It is only at the bottom of the Providers page | It appears in the first-run guide |
| Test the installers on clean computers | They build, but nobody has installed one | Install, run, upgrade and uninstall pass on Windows 11 and Ubuntu |

## 1.1: Spend less, waste nothing

The live allowance is the start. The next step is to act on it.

| Feature | What you get | Done when |
| --- | --- | --- |
| **Allowance check before a run** | The plan warns when a tool is low, for example "Antigravity has 17% left until tomorrow" | The warning appears in the plan and never blocks without asking |
| **Pause at a reserve** | Keep, say, 20% of a limit for your own work | A run pauses before the next step once the reserve is reached |
| **Continue after reset** | A run paused by a limit offers to resume when the limit resets | It resumes at the reset time, only if you agreed beforehand |
| **Learned step budgets** | Limits based on what similar steps really used, not one fixed number | The suggestion shows the past runs it comes from |
| **Cost in money** | For API keys, an estimated price beside the tokens, plus a spending cap | Always labelled "estimated", with the date of the price list |
| **DeepSeek balance** | DeepSeek documents a balance lookup | Works with a key you enter for this purpose, kept in the system keychain |
| **Codex limits** | The Codex app server documents its rate limits, for ChatGPT logins only | Built only if OpenAI confirms that login route |

## 1.2: Better results from teams

| Feature | What you get | Done when |
| --- | --- | --- |
| **Fix loop** | When a check or reviewer rejects a change, the writer gets the exact failure and tries again | Stops after a set number of rounds or when the budget runs out |
| **Structured reviews** | Reviewers return a verdict and a list of findings with file and line | Findings appear beside the code, and a "reject" stops the steps after it |
| **Side by side** | Two tools attempt the same task, you compare changes, checks and cost, then pick one | Both use the same commit and the same checks |
| **Partial export** | Choose which files go into the branch | Checks run again on exactly what is exported |
| **Follow-up runs** | Continue from a finished run instead of starting over | The new run starts from the earlier run's changes |
| **Pull request draft** | Create a draft from an exported branch, with a summary and check results | Uses your own GitHub CLI and always asks before anything leaves your computer |

## 1.3: Knows your project

| Feature | What you get | Done when |
| --- | --- | --- |
| **Project scan** | Suggested checks and rules from files such as `package.json`, `pyproject.toml` and `AGENTS.md` | Suggestions are shown for approval and never run on their own |
| **Project memory** | Short notes a run learned, such as "tests need the database running" | You approve each note, and can edit or delete it |
| **Skill tests** | See whether a skill improves results or only adds tokens | Compares runs with and without the skill on the same task |
| **Team sharing** | Export and import teams and workflows as one file | Imports are checked and can never contain a program to run |

## Later

- **More providers.** GitHub Copilot is next, for the reasons in the [provider policy](provider-policy.md#candidates).
- **Stronger isolation.** Run steps and checks in a container where one is available. This is the biggest safety gain and the hardest to do well on both systems.
- **OpenCode 2.** Support the new version once its renamed permission settings pass the same restriction tests.
- **Run statistics.** Success rate, time and cost by role and model, from your own history.
- **Automatic updates.** Needs signed releases first.
- **macOS.** Needs a paid Apple developer account and a Mac to test on.

## Not planned

- A Centrale account, cloud service or usage tracking.
- Reading, sharing or pooling provider logins.
- Merging or pushing to your branches automatically.

## Order

Start with the beta list, because it protects people's work. Then **allowance check**, **fix loop** and **structured reviews**: the first builds on what already works, and the other two improve every team at once. Container isolation should start as an experiment on `lab/engine` alongside 1.2.
