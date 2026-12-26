"""Remaining account allowance, exactly as each official CLI reports it.

Nothing here reads credentials or calls a vendor endpoint directly.
"""

import math
from datetime import UTC, datetime

_MAX_WINDOWS = 12


def now() -> str:
    return datetime.now(UTC).isoformat()


def timestamp(value) -> str | None:
    """Normalise epoch seconds or an ISO string to an ISO string in UTC."""
    try:
        if type(value) in (int, float):
            return datetime.fromtimestamp(value, UTC).isoformat()
        if isinstance(value, str) and value:
            parsed = datetime.fromisoformat(value)
            if parsed.tzinfo is not None:
                return parsed.astimezone(UTC).isoformat()
    except (ValueError, OverflowError, OSError):
        pass
    return None


def window(group: str, period: str, remaining, resets) -> dict | None:
    if type(remaining) not in (int, float) or not math.isfinite(remaining):
        return None
    return {
        "group": group[:60],
        "period": period,  # "5h" | "weekly"
        "remaining": min(1.0, max(0.0, float(remaining))),
        "resets_at": timestamp(resets),
    }


def report(windows, source: str) -> dict | None:
    """source: "query" was asked just now, "last_run" came with the latest run."""
    kept = [w for w in windows if w][:_MAX_WINDOWS]
    return {"windows": kept, "source": source, "checked": now()} if kept else None
