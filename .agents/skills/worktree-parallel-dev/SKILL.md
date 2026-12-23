---
name: worktree-parallel-dev
description: Use for isolated implementation work across independent branches.
---

Check git status and base commit. Use git worktree add -b feat/<task> ../.worktrees/centrale-<task> HEAD. Record exclusive paths and acceptance checks per worker. Review diffs, merge sequentially and retest. Remove only clean, merged worktrees created for the task.
