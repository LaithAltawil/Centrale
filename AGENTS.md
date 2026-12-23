# Centrale
Use Python 3.12+ in backend and TypeScript in frontend. Keep changes on feature branches.
Default to GPT-6 Luna for bounded agents. Reserve Sol for complex implementation or review.
Read only the matching .agents/skills/<name>/SKILL.md when its trigger applies.
- Before splitting authorized work use astra-token-routing and agent-deployment. For independent changes use worktree-parallel-dev, using-git-worktrees and subagent-driven-development. Give each writer exclusive paths.
- For a failing check use systematic-debugging. For CLI integration use codex-subagent.
- Review secrets and permission changes with astra-security. Apply astra-code-review to review rules.
- Before reporting a phase complete use phase-verification-gate and finishing-a-development-branch.
- Run backend tests and Ruff from backend, then npm run typecheck and npm run build from frontend.
- Use the configured Git identity. Omit AI attribution and generated footers.
## Review rules
- Keep scheduling, skill resolution, budget and permission checks in Python. Test rejected requests before allowing new actions.
- Use argument arrays and restricted CLI modes. Never read login secrets, interpolate model output into commands or report estimated usage as measured.
- Bind to loopback. Keep development skills separate from runtime prompts. Never execute imported scripts.
