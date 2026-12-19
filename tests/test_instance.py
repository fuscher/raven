import subprocess
import sys
import unittest
from uuid import uuid4

from raven.instance import SessionGuard


@unittest.skipUnless(sys.platform == "win32", "Windows session guard")
class SessionTests(unittest.TestCase):
    def test_duplicate_process_and_restart(self):
        name = "Local\\RAVEN-test-" + uuid4().hex
        guard = SessionGuard(name)
        self.addCleanup(guard.close)
        self.assertTrue(guard.acquire())
        probe = ("from raven.instance import SessionGuard;import sys;"
                 "lock=SessionGuard(sys.argv[1]);print(lock.acquire());lock.close()")
        def permitted():
            return subprocess.check_output([sys.executable, "-B", "-c", probe, name],
                                           text=True, timeout=10).strip()
        self.assertEqual(permitted(), "False")
        guard.close()
        self.assertEqual(permitted(), "True")
