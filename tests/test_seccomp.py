"""Regression tests: the seccomp deny-list filter is really applied.

The probe uses personality(0xFFFFFFFF) — a harmless query that any
unprivileged process may make when NO filter denies it (verified on
this host outside the sandbox: it returns the current personality).
Under the runner's filter it must come back EPERM, while ordinary
submission code keeps working. If libseccomp is unavailable on the
host the runner proceeds without the filter and these tests skip —
they must never pass vacuously.
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src import runner

SUBMISSION = (
    "import ctypes\n"
    "_libc = ctypes.CDLL(None, use_errno=True)\n"
    "\n"
    "def personality_errno():\n"
    "    ctypes.set_errno(0)\n"
    "    rc = _libc.syscall(135, 0xFFFFFFFF)  # SYS_personality query\n"
    "    return ctypes.get_errno() if rc == -1 else 0\n"
    "\n"
    "def add(a, b):\n"
    "    return a + b\n"
)

TESTS = (
    "import unittest\n"
    "from submission import add, personality_errno\n"
    "\n"
    "class TestSeccompProbe(unittest.TestCase):\n"
    "    def test_personality_denied_eperm(self):\n"
    "        self.assertEqual(personality_errno(), 1)  # EPERM\n"
    "    def test_normal_call_still_works(self):\n"
    "        self.assertEqual(add(2, 3), 5)\n"
)


@unittest.skipIf(runner.seccomp_state() != "active", "libseccomp unavailable on this host")
class TestSeccompFilter(unittest.TestCase):
    def test_filter_active_and_payload_unaffected(self):
        result = runner.run_tests(SUBMISSION, [TESTS], timeout_s=15.0, memory_mb=256)
        self.assertEqual(result["status"], "completed", result)
        self.assertEqual(result["tests_run"], 2)
        self.assertEqual(result["failed"], 0)
        self.assertEqual(result["errors"], 0)


if __name__ == "__main__":
    unittest.main()
