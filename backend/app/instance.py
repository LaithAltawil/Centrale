"""One process per database.

Opening the database marks running work as interrupted, so a second process
would damage a live run. The operating system drops the lock when its process
ends, however it ends, so a crash never leaves the database locked.
"""

import errno
import os
import threading
from contextlib import contextmanager
from pathlib import Path

_BUSY = {errno.EACCES, errno.EAGAIN, errno.EDEADLK}
_guard = threading.Lock()
_held: dict[str, list[int]] = {}  # database -> [descriptor, holders in this process]


class InUse(RuntimeError):
    """Another process already holds this database."""


def _lock(descriptor: int) -> None:
    if os.name == "nt":
        import msvcrt

        msvcrt.locking(descriptor, msvcrt.LK_NBLCK, 1)
    else:
        import fcntl

        fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)


@contextmanager
def hold(db_path):
    """Keep other processes off db_path. Nested holds in one process are allowed."""
    real = os.path.realpath(db_path)
    key = os.path.normcase(real)
    with _guard:
        if key in _held:
            _held[key][1] += 1
        else:
            Path(real).parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            descriptor = os.open(real + ".lock", os.O_RDWR | os.O_CREAT, 0o600)
            try:
                _lock(descriptor)
            except OSError as exc:
                os.close(descriptor)
                if exc.errno not in _BUSY:
                    raise
                raise InUse(
                    f"Centrale is already using {real}. Close the Centrale app or "
                    "the other command, then try again."
                ) from None
            _held[key] = [descriptor, 1]
    try:
        yield
    finally:
        with _guard:
            _held[key][1] -= 1
            if not _held[key][1]:
                # Closing releases the lock. The file stays: deleting it would race.
                os.close(_held.pop(key)[0])
