# Architecture and limits

## From objective to result

The React application uses the FastAPI routes in backend/app/main.py. The registry builds a fixed plan from versioned profiles, model selections and assigned skills. Each team member receives its own responsibility. The optional reviewer receives a bounded excerpt from each worker. A SHA-256 fingerprint ties the UI preview to the plan and pinned Git revision. A changed plan requires a new preview.

The local advisor matches role descriptions and task terms. The optional model advisor runs through the selected CLI in a blank directory, receives the objective, candidate descriptions, applicable rules and skills, and returns validated candidate IDs and duties. Vendor names and model IDs are excluded from the candidate fields passed to the ranker. The interface rotates initial model assignments across available providers, retaining matching profile models where possible. You can edit the model and duty for every member. The separate starter profiles default to Luna.

The scheduler validates the graph and runs independent tasks concurrently. One run executes at a time, with up to eight concurrent tasks and four per provider by default. Teams can have up to 64 worker entries. A run reserves tokens before dispatch. Timeouts and unmetered failures conservatively consume the reservation. Provider usage can exceed it. Counts that lack provider reports use character-based estimates. Paused work needs a fresh submission after checking access.

The workspace adapter creates disposable detached Git worktrees from the same checked commit. Uncommitted files are omitted. Workspace checks reject common credential filenames, links, submodules and checkout filters. Imported skills supply text only.

## Persistence and performance

SQLite uses WAL mode. Schema v2 adds indexed compact summaries and migrates untouched role templates while preserving edited profiles. Full prompts and outputs are read for a selected run. The UI shows the most recent 50 sessions on Usage. Interrupted runs are marked failed after restart to avoid repeating paid calls. Use one process per database and set CENTRALE_DB to override .centrale/data.db.

## Remaining work

The application supports parallel workers with an optional independent review stage. Arbitrary DAG editing, autonomous planning, patch application, full token streaming, session continuation, durable cross-run budgets, stronger OS isolation and additional provider protocols remain future work. Session approval is a recorded decision. It never triggers a merge or push.

For a single live CLI check, set CENTRALE_LIVE to codex or agy and run `python -m pytest tests/test_live.py -q` in backend. The test sends a short request from an empty directory. It can consume subscription quota.

## Desktop performance

In one Windows x64 check, the API became ready in about 1.6 seconds with a fresh database. With the desktop command page open, the Python processes and dedicated Edge profile together used about 152 MiB of unique resident memory and 270 MiB of private committed memory. These were idle samples on one computer. Browser version, active CLI processes, model output and project size affect usage.
