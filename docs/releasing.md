# Releasing

A checklist for the maintainer. Work from the top; stop at the first failure.

## Once, before the first release

- [ ] **Settings, Advanced Security: turn on private vulnerability reporting.** `SECURITY.md` and the issue forms link to it.
- [ ] Protect `main` and `dev`: require the CI checks, no force pushes. Protect `v*` tags.
- [ ] Check that the default branch (`main`) has the issue forms, `SECURITY.md` and `dependabot.yml`; GitHub reads them from there.
- [ ] Decide on code signing. With `WINDOWS_CERTIFICATE` (base64 `.pfx`) and `WINDOWS_CERTIFICATE_PASSWORD` secrets the Windows build is signed; without them it is not.

## Prepare, on `dev`

- [ ] Recheck each row of the [provider policy](provider-policy.md) against the vendor's text and update the date.
- [ ] Run `npm audit --omit=dev` in `frontend`, `pip-audit -r backend/requirements-runtime.txt` and `cargo audit` in `desktop/src-tauri`.
- [ ] Set the version: `python scripts/set_version.py 1.0.0`, then `python scripts/set_version.py --check`.
- [ ] Regenerate the notices on Windows, with the build requirements installed in Python 3.12.10 and after `npm ci`: `python scripts/third_party_notices.py`. Read "Licences to look at".
- [ ] In `CHANGELOG.md`, rename Unreleased to the version and date and add a new empty Unreleased.
- [ ] Update the README status and install sections and the screenshots.
- [ ] Commit, push and wait for CI, including the installer tests.
- [ ] Rehearse: run the Release workflow by hand (Actions, Release, Run workflow, on `dev`). It builds but publishes nothing.

## Try the installers

On a clean Windows 11 and a clean Ubuntu, using the rehearsal artifacts:

- [ ] Install, first run, one read-only run and one run that edits, then export a branch.
- [ ] Quit during a run: the warning appears and no process stays behind.
- [ ] Install over the previous version: your data is still there.
- [ ] Uninstall.

## Publish

- [ ] Merge `dev` into `main` through a pull request and wait for CI.
- [ ] Tag that commit and push only the tag: `git tag v1.0.0`, `git push origin v1.0.0`.
- [ ] Wait for the Release workflow. It makes a **draft** release with the installers and `SHA256SUMS`.
- [ ] Download the files, check the checksums, and on Windows the signature (file properties, Digital Signatures).
- [ ] Replace the generated notes with the changelog section. For an unsigned build, say that Windows SmartScreen will warn.
- [ ] Publish the draft.

## Pre-releases

The scripts accept versions like `1.0.0-beta.1`, and a tag with a `-` is marked as a pre-release. The Windows installer keeps the full version but shows `1.0.0.0` in the file properties.

**Debian packages do not handle this well.** `dpkg` treats `1.0.0-beta.1` as newer than `1.0.0`, so beta users on `.deb` must remove the beta, or use `sudo apt install --allow-downgrades ./...deb`. Say so in the beta notes, or number betas `0.9.0`, `0.9.1` instead, which upgrades cleanly everywhere. **Centrale uses 0.9.x for betas.**

## If a release is bad

Mark it as a pre-release or delete the release, say why in the notes, and publish a new version. Never replace files under an existing version and never move a published tag.
