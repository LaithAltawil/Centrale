# Roadmap

What comes after the current work, in order. The path to 1.0 itself is in the [release plan](release-plan.md). Everything here follows the [provider policy](provider-policy.md).

Each item says what "done" means, so it can be built and checked on its own.

## The idea

**Every model has a strength. Centrale puts each one to work where it is best.**

One model may be better at research, another at code, another at review. Which one is best depends on your work and your opinion, and it changes every few months. So Centrale does four things:

1. **You decide.** Put models in order for each kind of work, with your own reason.
2. **Centrale sends each step to the right model**, and says why before the run starts.
3. **Every model works from the same brief** and leaves notes for the next, so changing models does not lose knowledge.
4. **Results are proven, not claimed.** Your own checks run in Centrale, and the outcomes show whether your order holds up on your code.

Many tools run agents in parallel. Good habits are usually given to agents as instructions, which an agent can skip. Centrale controls the steps, the files and the checks, so it can enforce them in code.

## Before the beta: finish what exists

| Item | Why | Done when |
| --- | --- | --- |
| **Setup command per project** | Each step gets a clean copy without installed packages, so tests often cannot run. This is a [known request](https://github.com/smtg-ai/claude-squad/issues/260) in similar tools | A project can name a command such as `npm ci`; it runs before the step and its result is shown |
| Warn before quitting | Quitting stops active runs without asking | Quit names the active runs and offers to keep them going |
| Warn when exporting a step whose checks failed | The export only looks for a change, not for a passed check | The dialog names the failed check and needs a second confirmation |
| Clear message when a check's program is missing | On Windows, `python` can be a Microsoft Store placeholder that fails with a confusing message | The placeholder is skipped, or the message says what to install |
| Finish the design of the workflow builder, editors and usage charts | They have the new colours but the old layout | Checked on screen in light and dark, at 1280 and 700 pixels |
| Show the disclaimer during setup | It is only at the bottom of the Providers page | It appears in the guided setup. Done |
| Test the installers on clean computers | They build, but nobody has installed one | Install, run, upgrade and uninstall pass on Windows 11 and Ubuntu |

## Catch up: level with similar tools

Compared on 2026-12-26 with the public READMEs of [Orca](https://github.com/stablyai/orca), [T3 Code](https://github.com/pingdotgg/t3code), [Archon](https://github.com/coleam00/Archon) and [cezar](https://github.com/open-mercato/cezar). We read what they say they do; we did not test them.

**Already level:** several providers, parallel steps on private copies, live output, approvals, checks that decide whether a step passes, retries that see the last error, resume, remaining allowance, and a visual workflow builder.

In this order:

| Gap | What we have now | Done when |
| --- | --- | --- |
| **Something to download** | Installers that build but are not published | A beta for Windows and Linux is on the releases page |
| **Quick mode** | Teams, with a plan to review | One agent plus your checks is the default for a small job. Standard adds a reviewer, Full a whole team, and the plan says why each agent is there |
| **Follow up on a result** | Notes to a step that is still active | On a finished run, comment on the result or on exact changed lines, and an agent continues from that change |
| **Fix loop after a review** | Only a failed step or check is retried | A rejected review goes back to the writer with the exact problem, for a limited number of rounds and within the budget |
| **Issue to draft pull request** | Export to a local branch | Start from a GitHub issue and finish with a draft. Uses your own GitHub CLI and asks before anything leaves your computer |
| **Workflows as files** | Stored in the local database | Teams and workflows live in a `.centrale` folder. A file from someone else cannot grant itself permissions or run a check until you approve it |
| **Command line** | None | `centrale run` works in a terminal or in CI, and the run appears in the app |
| **macOS** | None | Signed build. Needs a paid Apple developer account and a Mac to test on |

**Left to others for now:** phone apps, cloud servers, a built-in editor or browser, chat bots, Jira and Linear, schedules, and merging without a person.

## 1.1: Prove it

| Feature | What you get | Done when |
| --- | --- | --- |
| **Before-and-after proof** | For a bug fix, one step writes a test. Centrale runs it on the original code, where it must fail, and again after the fix, where it must pass | Both results come from Centrale's own check, never from what an agent says |
| **Locked tests** | The writer cannot change the tests that judge its work. It can stop and report that a test looks wrong | Any change to a locked file fails the step, including deleting or renaming it |
| **Proven findings** | A reviewer attaches a test that shows the problem. Centrale runs it and marks the finding proven or unproven | Proven findings go back to the writer. Unproven ones are shown but block nothing |
| **Proof report** | One page with the goal, changes, check results, findings, approvals and tokens used, exported with the branch | Readable without Centrale, usable as a pull request description, and scanned for secrets |

Why: [poteto's pstack](https://github.com/cursor/plugins/tree/main/pstack) (MIT) sets out these habits as skills, and it inspired this section. [ImpossibleBench](https://arxiv.org/abs/2510.20270) shows that agents do exploit tests. Google found that extra agents [made strictly sequential tasks 39 to 70% worse](https://research.google/blog/towards-a-science-of-scaling-agent-systems-when-and-why-agent-systems-work/).

## 1.2: Learn which model is best for your code

| Feature | What you get | Done when |
| --- | --- | --- |
| **Arena** | cezar can already run a task two or three times and compare the changes. Here your checks and proof help decide. Two or three tools attempt the same task. Your checks rule out failures first, then you compare changes, tokens and time | All start from the same commit with the same checks. An optional AI judge does not see which tool wrote what |
| **Take the best parts** | Start from the winner and bring in chosen parts of the others | The combined change passes all checks again |
| **Your own scoreboard** | Which tool, model and writer-reviewer pair works best on your repository | Shows the number of runs and never ranks on too few |
| **Replay** | Repeat past tasks with a new model or skill to see if it really helps | Same commit, same checks, several attempts |

Why: pairing matters. In [one study](https://arxiv.org/abs/2607.21656), Claude reviewing Codex drafts raised the pass rate from 71.6% to 89.7%, while Codex reviewing Claude drafts lowered it from 91.4% to 82.8%. It used older models on puzzle tasks, so people should be able to measure their own.

## 1.3: Easy to extend

| Feature | What you get | Done when |
| --- | --- | --- |
| **Provider kit** | A documented adapter interface with a ready-made set of restriction tests | A new provider can be added without touching the engine |
| **Lessons inbox** | After repeated failures, Centrale suggests a check or a short rule | You approve each one. Checks are preferred, because [long context files](https://arxiv.org/abs/2602.11988) add cost without generally helping |
| **Spec import** | Use goals and acceptance criteria from Spec Kit, OpenSpec or Kiro files | Each criterion is linked to a check or marked "needs a person" |

## 1.4: Spend less, waste nothing

| Feature | What you get | Done when |
| --- | --- | --- |
| **Continue the same session** | A fix or follow-up picks up the same model's earlier session, so more of its input comes from cache | The same real task uses fewer tokens and the result is as good. It is a visible setting, because the tool then keeps the session on your computer |
| **Allowance check before a run** | A warning in the plan when a tool is low | It never blocks without asking |
| **Pause at a reserve** | Keep part of a limit for your own work | A run pauses before the next step once the reserve is reached |
| **Continue after reset** | A paused run offers to resume when the limit resets | Only if you agreed beforehand |
| **Learned step budgets** | Limits based on what similar steps really used | The suggestion shows the runs it comes from |
| **Cost in money** | For API keys, an estimated price and a spending cap | Always labelled "estimated", with the date of the price list |
| **DeepSeek balance** | DeepSeek documents a balance lookup | Works with a key you enter for this purpose, kept in the system keychain |

## Later

- **More providers.** GitHub Copilot is next, for the reasons in the [provider policy](provider-policy.md#candidates).
- **Stronger isolation.** Run steps and checks in a container where one is available. This is the biggest safety gain and the hardest to do well on both systems.
- **OpenCode 2.** Support the new version once its renamed permission settings pass the same restriction tests.
- **Run statistics.** Success rate, time and cost by role and model, from your own history.
- **Project scan.** Suggested checks from files such as `package.json` and `pyproject.toml`, always for you to approve.
- **Partial export.** Export chosen files after checking them again.
- **Approve from your phone.** Popular in similar tools, but it needs a secure connection design first.
- **Codex limits.** Only if OpenAI confirms the ChatGPT login route.
- **Automatic updates.** Needs signed releases first.

## Not planned

- A Centrale account, cloud service or usage tracking.
- Reading, sharing or pooling provider logins, or switching accounts to get around a limit.
- Merging or pushing to your branches automatically.

## Launch

1. **A headline people remember.** "Every model has a strength. Centrale puts each one to work where it is best."
2. **A 30-second demo.** One goal goes in. One model researches, another writes, another reviews, your tests run, and the page shows who did what and why.
3. **One-line install** through winget and a Linux script, once releases are signed.
4. **Public proof.** Build Centrale with Centrale and publish the proof reports, including the failures.
5. **A welcome for contributors.** Good first issues, the provider kit, a security contact and a code of conduct.

## Order

1. **Beta fixes**, then publish the beta.
2. **Catch up**, in the order of that table. macOS waits for the account and a Mac.
3. **Before-and-after proof**, **locked tests** and the **proof report**. Those three make the demo.
4. **Proven findings**, then the arena.

Container isolation starts as an experiment on `lab/engine`.
