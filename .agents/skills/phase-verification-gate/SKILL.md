---
name: phase-verification-gate
description: Use before marking a Centrale phase complete.
---

From backend run python -m pytest -q and python -m ruff check . with the project environment. From frontend run npm run typecheck and npm run build. Inspect the integrated diff and independently review sensitive changes. Document unverified provider capabilities and blockers. Require evidence for every claimed outcome.
