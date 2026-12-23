# Skill rules

## Development

[AGENTS.md](../AGENTS.md) routes project work to focused workflows in [.agents/skills](../.agents/skills). Codex discovers these in a trusted checkout. The default bounded subagent model is GPT-6 Luna. The builder and reviewer profiles use Sol for more complex work. The Astra profile is opt-in. Delegation depth is one with four concurrent threads. The project configuration does not modify account settings.

| Source | Installed workflows |
| --- | --- |
| [Superpowers](https://github.com/obra/superpowers) | using-git-worktrees, subagent-driven-development, finishing-a-development-branch, systematic-debugging |
| [101-percent-of-astra-6.3](https://github.com/51bodila/101-percent-of-astra-6.3) | astra-code-review, astra-security |
| Project instructions | worktree-parallel-dev, astra-token-routing, phase-verification-gate |
| Locally written guidance | agent-deployment, codex-subagent |

The local guidance covers authorization, completion-driven handoffs and the restricted CLI adapter. The upstream MIT license files are in .agents. For a new clone enable the local commit message hook with `git config --local core.hooksPath .githooks`. This applies to linked worktrees. The hook strips generated and co-author lines. Review the hook before enabling it.

## Runtime

Runtime skills live in SQLite. The 20 starter skills include Evidence and Review checks. Review checks depends on Evidence. A project development workflow is never automatically promoted into a subscription prompt by the resolver.

Import a SKILL.md in Skills or edit the Markdown body in the form. Import accepts plain YAML metadata and instructions. Scripts, anchors and reference bundles are not loaded. Inspect imported instructions before assignment. Export uses the stable skill ID as the name.

- Required assignments load at their configured scope. A broken required dependency blocks dispatch.
- Automatic assignments match any configured keyword in the objective, ignoring case.
- On-demand skills activate when explicitly selected for a task, a saved project or the app-wide defaults. Dependencies of active skills load first.
- Disabled skills cannot be explicitly requested or required by other skills.

Global, provider and exact project path matches are additive. Model, role, agent and team assignments add more candidates. Explicit selections apply to all tasks in that submission. The resolver deduplicates dependencies and rejects cycles, conflicts and mandatory exclusions. A manifest records the supplied versions. It cannot confirm whether the model followed an instruction.

Use POST /api/preview with a target ID and objective to inspect prompts before execution. Full schemas are available at [local API docs](http://127.0.0.1:8000/docs).
