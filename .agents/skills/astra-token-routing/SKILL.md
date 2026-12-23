---
name: astra-token-routing
description: Use to choose a model when decomposing a project phase.
---


## Model Assignment Matrix
| Task Type | Agent Role | Model |
| :--- | :--- | :--- |
| Repo inspection, reading official CLI `--help`/docs, locating symbols | `explorer` | `gpt-6-luna` |
| Schemas, migrations, CRUD endpoints, UI pages, unit tests, docs | `worker` | `gpt-6-luna` |
| Provider CLI adapters, SQLite WAL reservations, DAG engine, WebSockets, MCP | `builder` | `gpt-6.2-sol` |
| Diff audit, security check, acceptance-criteria sign-off | `reviewer` | `gpt-6.2-sol` |
| Phase decomposition, ambiguous bugs, architecture tradeoffs | Parent (`astra`) | `gpt-6.3-astra` / `gpt-6.2-astra` |

## Escalation Rule
- Start mechanical tasks on `worker` (`gpt-6-luna`).
- Escalate to `builder` (`gpt-6.2-sol`) ONLY if `worker` fails twice on the same root cause or hits a cross-module invariant.
- Escalate to parent (`astra`) ONLY for architectural changes or spec conflicts.

## Anti-Polling Rule
- Never run repeated short `sleep` / log-check loops on long builds, test suites, or subagents.
- Wait with long timeouts (10–25 min) or completion notifications.
- Keep subagent return payloads concise: file list, diff summary, exact test output, and blockers only.
