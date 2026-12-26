# Release plan

Updated 2026-12-26. The way from today's `dev` branch to Centrale 1.0. What comes after 1.0 is in the [roadmap](roadmap.md).

**The product in one line:** every model has a strength, and Centrale puts each one to work where it is best.

## The three releases

| Release | For whom | What it proves |
| --- | --- | --- |
| **0.9.0** (beta) | 5 to 10 invited testers | It installs, runs and helps on computers that are not ours |
| **0.10.0** (release candidate) | Anyone who wants to try it | No known serious problem is left, and nothing new is added |
| **1.0.0** | Everyone | Stable, signed on Windows, documented and supported |

Each release is a tag on `main`, built by GitHub, and stays a draft until the owner publishes it. The steps are in [releasing](releasing.md). Betas are numbered 0.9.x because Debian treats `1.0.0-beta.1` as newer than `1.0.0`, which would block the upgrade.

## Gate 1: the product is complete

| Item | Done when |
| --- | --- |
| Strengths: order models per job, automatic choice, "Best of each" | A real run uses at least two vendors, chosen by the user's order, and the plan says why |
| Shared brief and handover notes | A reviewer uses something only the research step found |
| Quick, Standard and Full | Each finishes a real task |
| Setup command, checks, fix loop, follow-up | A real project with dependencies is fixed after a rejected review |
| Repository page, issues, draft pull requests | Tried on a private test repository on real GitHub. Done on 2026-12-26: an issue became a draft pull request |
| Workflow files and command line | A shared workflow runs from a terminal and appears in the app |
| Warnings before quitting and before exporting failed work | Seen on screen in the installed app |
| Guided setup, sample project and Guide page | A new user finishes a run without help. Built on 2026-12-26, waiting for testers |

## Gate 2: it is safe

| Item | Done when |
| --- | --- |
| Security review of everything that runs commands, writes files, pushes or imports | Independent review with no open high finding. First review done on 2026-12-26: one high and four medium findings, fixed with tests. Signing in a separate build job is still open |
| Restriction tests against the real tools | Each provider is refused when it tries to write in a read-only step, leave the folder or run a command |
| Hostile repository test | Hidden instructions, links, hooks and settings in a repository change nothing. First test with Claude Code and Antigravity on 2026-12-26: both ignored the hidden instructions and touched nothing outside the project. Links, hooks and settings are covered by automatic tests |
| Dependency audit | No known high problem that Centrale can reach |
| Threat model and privacy page | Match the code of the release |
| Upgrade safety | A database from the previous release opens, and a backup is made first |

## Gate 3: it works on other computers

| Item | Done when |
| --- | --- |
| Automatic install, upgrade and uninstall on Windows and Ubuntu | Green in CI on machines without developer tools |
| Windows 11 by hand | Install, tray, quit warning, upgrade, uninstall, a path with spaces and accents |
| Linux by hand | `.deb` on Ubuntu, AppImage on one other distribution |
| Antivirus | Windows Defender does not block the installer |
| Speed | Starts in under 5 seconds and stays usable with 1,000 stored runs |
| Accessibility | Keyboard only, screen reader names, contrast, 200% zoom |

## Gate 4: it is legal

| Item | Done when |
| --- | --- |
| Provider terms | Every row of the [provider policy](provider-policy.md) is rechecked in the week of the release |
| Public builds accept API keys only for Claude and Codex | A test on the packaged app proves it |
| Licence and third-party notices | Both are inside the installers and in the repository |
| Disclaimer | In the README, the app and the release notes |
| The name | Decided on 2026-12-26: it stays Centrale. Still open: "Centrale" is checked in the trademark registers of the main markets. A quick search found no developer tool with this name, which is not a legal check |
| App identifier | `dev.centrale.desktop`, decided on 2026-12-26. It must not change after the beta, because that separates users from their data |

## Gate 5: the project is ready for people

| Item | Done when |
| --- | --- |
| README, installation, concepts, providers, command line, privacy | A tester follows them without asking |
| Contribution guide, code of conduct, issue forms, changelog | In the repository |
| Security contact | Private vulnerability reporting is on. Done |
| Repository settings | Force-pushes to `main` and `dev` blocked, secret scanning and Dependabot alerts on, description and topics set. Done. Discussions are still off |
| Screenshots and a 30-second demo | Made with sample data. Done, shown in the README |
| First issues for contributors | At least five, each small and clear |

## Gate 6: the release can be trusted

| Item | Done when |
| --- | --- |
| Version | One command sets it everywhere, and CI checks that the parts agree |
| Reproducible path | Files come only from GitHub's build of the tag, with checksums and build attestations |
| Windows signing | See below. Required for 1.0, not for the beta |
| Updates | The app tells the user about a new version and links to it. Nothing installs itself. Done, and it asks GitHub only if the user wants it |
| Going back | The previous release stays available, and the notes say how to return and restore the backup |

**Signing.** [SignPath Foundation](https://signpath.org/terms) signs open-source projects for free, but only once a project has been released, and the publisher shown is SignPath Foundation. So the beta goes out unsigned with a clear note, then we apply. If they decline, the choice is a paid certificate.

## Who does what

**Only the owner can do these**

- Judge the logo, the look and the wording.
- Ask Anthropic and OpenAI about subscriptions. The text is in the provider policy.
- Find testers, including one on Linux.
- Apply for signing.
- Allow each publish, each merge into `main` and each change of repository settings.

**Everything else** is built, tested and prepared on `dev`.

## Order

1. Finish and connect the current work, run all tests, then one real run with several vendors.
2. Push to `dev` and fix what the clean-computer tests find.
3. Security review and restriction tests.
4. Name, identifier, notices and repository settings.
5. README, screenshots and demo.
6. **Beta 0.9.0.** Fix what testers hit. Another beta if a serious problem appears.
7. Apply for signing.
8. **Release candidate 0.10.0.** Only fixes from here. One quiet week with no serious problem.
9. **1.0.0** and the launch.

## When a release must wait

Any one of these stops it: lost work or data, a way around permissions, a leaked secret, spending past the limit without a warning, processes left running after quitting, a failed upgrade, or a provider route whose terms are unclear.

## After the launch

- Answer new issues within a few days, serious ones first.
- Small fix releases as needed, feature releases when a roadmap section is done.
- Recheck provider terms, tool versions and the starting picks every month.

## Not in 1.0

macOS (needs a paid Apple account and a Mac), automatic updates, phone apps, cloud servers and container isolation. The [roadmap](roadmap.md) has the details.
