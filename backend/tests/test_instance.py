import os
import signal
import subprocess
import sys
from contextlib import contextmanager
from pathlib import Path

import pytest

from app import instance

BACKEND = Path(__file__).resolve().parents[1]
HOLDER = """
import os, sys
from app import instance
with instance.hold(sys.argv[1]):
    print(os.getpid(), flush=True)
    sys.stdin.readline()
"""


@contextmanager
def held_elsewhere(db):
    """Another process holding the lock; it is killed, never asked to release."""
    proc = subprocess.Popen(
        [sys.executable, "-c", HOLDER, str(db)],
        cwd=BACKEND,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    )
    try:
        # On Windows a venv starts the real interpreter as a child: kill that one.
        holder = int(proc.stdout.readline())
        try:
            yield
        finally:
            os.kill(holder, signal.SIGTERM)
    finally:
        proc.wait(timeout=30)
        proc.stdin.close()
        proc.stdout.close()


def test_second_process_is_refused_until_the_first_dies(tmp_path):
    db = tmp_path / "new" / "data.db"
    with held_elsewhere(db):
        with pytest.raises(instance.InUse, match="already using.*Close"):
            with instance.hold(db):
                pass
    with instance.hold(db):  # the killed holder left nothing locked
        pass
    assert not db.exists()


def test_nested_holds_keep_the_lock_until_the_last_one_ends(tmp_path):
    db = tmp_path / "data.db"
    probe = [sys.executable, "-c", HOLDER, str(db)]
    with instance.hold(db):
        with instance.hold(db):
            pass
        refused = subprocess.run(probe, cwd=BACKEND, input="\n", capture_output=True, text=True)
        assert refused.returncode != 0 and "InUse" in refused.stderr
    released = subprocess.run(probe, cwd=BACKEND, input="\n", capture_output=True, text=True)
    assert released.stdout.strip().isdigit()
    assert not instance._held
