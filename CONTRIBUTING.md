# Contributing

Thanks for helping. Please also read the [code of conduct](CODE_OF_CONDUCT.md). Report security problems [privately](SECURITY.md), not in an issue.

## Set up

You need Git, Python 3.12+, Node.js 22.14+ and, for the desktop shell, Rust stable. The full steps are in the [developer setup](docs/installation.md#developer-setup).

```sh
python -m venv .venv
# Windows: .\.venv\Scripts\Activate.ps1   Linux: . .venv/bin/activate
pip install -r backend/requirements.txt
cd frontend && npm ci
```

## Test

Run these before you open a pull request. CI runs them on Windows and Linux.

```sh
cd backend
python -m pytest -q
python -m ruff check .

cd ../frontend
npm run lint
npm test
npm run typecheck
npm run build
```

Tests use temporary folders and fake provider tools. They must never call a real provider, write to GitHub or use real user data.

## Branches and pull requests

- `dev` is for daily work. Branch from it and open your pull request against it.
- `main` is stable. It only receives merges from `dev` for a release.
- Keep each change small and about one thing. Say what you tested.
- Match the style around your change. Avoid new dependencies; if you need one, say why and run `python scripts/third_party_notices.py`.
- Add user-visible changes to the Unreleased section of the [changelog](CHANGELOG.md).
- Do not add AI attribution lines (such as `Co-authored-by` for an AI, or "Generated with") to commits or pull requests.

## Rules that keep Centrale safe

- Scheduling, skill resolution, budget and permission checks stay in Python.
- Test that bad requests are rejected, not only that good ones work.
- Run programs with argument lists, never through a shell. Never put model output into a command.
- Never read a provider's saved sign-in. Redact secrets before showing output from other programs.
- Never show a usage estimate as measured.

## Add a provider

Read the [provider policy](docs/provider-policy.md) first. A provider is only added if its maker's own terms allow this use; open a provider request issue before writing code.

1. Add one module in `backend/app/providers/` with a subclass of `Adapter` (see `base.py`, and `claude.py` or `opencode.py` as examples): sign-in check, models, command, events, result.
2. Register it in `ADAPTERS` in `providers/__init__.py`, and add its name where providers are listed (search for `"opencode"`).
3. Set read-only and edit permissions explicitly on every call. Do not rely on the tool's defaults or on the repository's own settings.
4. Add restriction tests with a fake CLI, as in `tests/test_claude.py`:
   - the exact arguments for each mode;
   - read-only offers no way to write, run commands or reach the network;
   - a tool that reports extra tools, servers or permissions is stopped;
   - repository settings, hooks and plugins are not loaded;
   - only the sign-in routes the policy allows are accepted;
   - keys are not passed to other providers and are redacted from output;
   - cancelling stops the whole process tree.
5. Check the same restrictions once against the real CLI and write the version and date in the pull request.
6. Update `docs/providers.md`, `docs/provider-policy.md` and `docs/privacy.md`.
