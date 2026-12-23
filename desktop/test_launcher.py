import socket
import unittest
from unittest.mock import patch

import launcher


class LauncherTests(unittest.TestCase):
    def test_ephemeral_socket_is_loopback_and_exclusive(self):
        with launcher.listen(0) as sock:
            host, port = sock.getsockname()
            self.assertEqual(host, "127.0.0.1")
            with self.assertRaises(OSError):
                launcher.listen(port)

    def test_missing_browser_is_actionable(self):
        with (
            patch.object(launcher.shutil, "which", return_value=None),
            patch.object(launcher.Path, "is_file", return_value=False),
            self.assertRaisesRegex(RuntimeError, "Install Microsoft Edge"),
        ):
            launcher.browser_path()

    def test_failed_bind_does_not_leave_socket_open(self):
        with socket.socket() as occupied:
            occupied.bind(("127.0.0.1", 0))
            occupied.listen()
            with self.assertRaises(OSError):
                launcher.listen(occupied.getsockname()[1])


if __name__ == "__main__":
    unittest.main()
