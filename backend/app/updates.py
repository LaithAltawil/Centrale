"""Tells the user about a newer release. Nothing is downloaded or installed."""

import json
import re
import urllib.request

_REPOSITORY = "LaithAltawil/Centrale"
_MAX_BYTES = 2 * 1024 * 1024
_VERSION = re.compile(
    r"v?(\d{1,6})\.(\d{1,6})\.(\d{1,6})(?:-(alpha|beta|rc)\.(\d{1,6}))?", re.ASCII
)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise RuntimeError("Unexpected redirect")


def _fetch() -> bytes:
    request = urllib.request.Request(
        f"https://api.github.com/repos/{_REPOSITORY}/releases?per_page=20",
        headers={"Accept": "application/vnd.github+json", "User-Agent": "Centrale"},
    )
    with urllib.request.build_opener(_NoRedirect).open(request, timeout=10) as response:
        data = response.read(_MAX_BYTES + 1)
    if len(data) > _MAX_BYTES:
        raise RuntimeError("Release list is too large")
    return data


def _order(version) -> tuple | None:
    match = _VERSION.fullmatch(version) if isinstance(version, str) else None
    if not match:
        return None
    # "alpha" < "beta" < "rc" < "~", so a final release ranks above its previews.
    return (*map(int, match.group(1, 2, 3)), match[4] or "~", int(match[5] or 0))


def check(current: str) -> dict:
    """Previews are offered only to people who already run one, or a 0.x version."""
    mine = _order(current)
    if mine is None:
        raise ValueError("Unknown version")
    releases = json.loads(_fetch())
    if not isinstance(releases, list):
        raise ValueError("Unexpected answer")
    previews = mine[0] == 0 or mine[3] != "~"
    newest, tag = mine, ""
    for release in releases:
        if not isinstance(release, dict) or release.get("draft"):
            continue
        order = _order(release.get("tag_name"))
        if order is None or order <= newest:
            continue
        if not previews and (release.get("prerelease") or order[3] != "~"):
            continue
        newest, tag = order, release["tag_name"]
    # The link is built here, so an answer can never point somewhere else.
    url = f"https://github.com/{_REPOSITORY}/releases/tag/{tag}" if tag else ""
    return {"current": current, "latest": tag.removeprefix("v") or current, "url": url}
