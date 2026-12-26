# Security policy

Centrale is a single-user local tool. Run it on your own computer, with repositories you trust that contain no sensitive material. See the [threat model](docs/security/threat-model.md) for boundaries and limitations, and [privacy](docs/privacy.md) for what leaves your computer.

## Report a problem privately

Use [GitHub private vulnerability reporting](https://github.com/LaithAltawil/Centrale/security/advisories/new) (the **Security** tab, then **Report a vulnerability**). Do not open a public issue for a security problem.

Include the version or commit, steps to reproduce with made-up data, the impact and, if you have one, a suggested fix. Never include real keys, tokens or private code.

This is a volunteer project, so there is no promised response time.

## Supported versions

| Version | Security fixes |
| --- | --- |
| Latest release | Yes |
| `dev` and `main` branches | Yes |
| Older releases | No. Update to the latest |

## In scope

- Getting around permissions, for example writing in a read-only step or outside the allowed paths
- Exposure of keys, tokens or sign-ins
- Commands or code running without your approval
- Access to files outside the chosen repository
- Publishing to GitHub without your approval
- Getting around budget or scheduling limits
- Another website or another user on the computer reaching the local app

## Out of scope

- Problems in the provider CLIs themselves (Claude Code, Codex, Antigravity, OpenCode, Deep Code): report those to their makers
- Attacks that need a malicious administrator, or a program already running as your user (describe realistic local abuse anyway)
- The fact that agents and checks are not sandboxed. This is documented. A way past a restriction that Centrale does promise is in scope
- Secrets the pattern scan does not recognise, unless a documented pattern is missed

## How we rate reports

By shown impact and what an attacker needs first. Critical: broadly exploitable control of the computer or theft of credentials. High: substantial compromise. Medium: limited exposure or a bypassed control. Low: minor hardening. We record what is uncertain or not verified.

Fixes to permissions, provider arguments, workspace checks, prompts or storage need a test showing the request is rejected.
