"""Hardening tests — adversarial attack scenarios (T1-T7).

Each test reproduces an attack or failure vector named in an adversarial
review and checks the hardened verifier blocks it. Behavioural
assertions only: paid / not paid, leaked / not leaked, bounded / not
bounded. All money is mock state.

Run:  python3 -m unittest discover -s tests -v     (from the project root)
"""

import json
import os
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src import runner
from src.orders import Clock, InvalidTransition
from src.taskdata import load_task
from src.verifier import MAX_VERIFICATION_RUNS, VerificationService

TASK = "task_a_merge_intervals"

SIMPLE_TESTS = (
    "import unittest\n"
    "from submission import merge_intervals\n"
    "class TestSimple(unittest.TestCase):\n"
    "    def test_empty(self):\n"
    "        self.assertEqual(merge_intervals([]), [])\n"
    "    def test_pair(self):\n"
    "        self.assertEqual(merge_intervals([[1, 2], [4, 5]]), [[1, 2], [4, 5]])\n"
)


def make_service():
    svc = VerificationService(clock=Clock(start=1_000_000.0))
    data = load_task(TASK)
    order = svc.create_order(data["form"], data["reference_code"], data["hidden_tests_code"])
    svc.accept(order)
    svc.escrow(order)
    return svc, data, order


# --------------------------------------------------------------------- T1
class TestT1VerificationRunCap(unittest.TestCase):
    """T1: re-verification is capped — the per-test pass/fail oracle
    against the hidden tests cannot be queried without limit."""

    def test_verification_runs_capped(self):
        svc, data, order = make_service()
        svc.submit(order, "def merge_intervals(intervals):\n    return [[0, 0]]\n")
        self.assertFalse(svc.verify(order))                       # run 1
        for _ in range(MAX_VERIFICATION_RUNS - 1):                 # runs 2..cap
            svc.file_dispute(order, by="client", grounds="recount requested")
            self.assertFalse(svc.resolve_dispute(order))
        self.assertEqual(order.verification_runs, MAX_VERIFICATION_RUNS)
        svc.file_dispute(order, by="client", grounds="recount requested")
        with self.assertRaises(InvalidTransition):
            svc.resolve_dispute(order)
        self.assertEqual(order.payout_count, 0)


# --------------------------------------------------------------------- T2
class TestT2HarnessForgery(unittest.TestCase):
    """T2: the submission cannot forge a verdict — it never shares a
    process with the test collector."""

    def test_os_exit_at_import_kills_only_the_worker(self):
        code = "import os\nos._exit(0)\ndef merge_intervals(intervals):\n    return []\n"
        result = runner.run_tests(code, [SIMPLE_TESTS], timeout_s=15)
        self.assertNotEqual(result["status"], "completed", result)
        self.assertEqual(result["passed"], 0)

    def test_os_exit_during_call_fails_the_run(self):
        code = (
            "import os\n"
            "def merge_intervals(intervals):\n"
            "    os._exit(0)\n"
        )
        result = runner.run_tests(code, [SIMPLE_TESTS], timeout_s=15)
        self.assertEqual(result["passed"], 0, result)
        self.assertTrue(result["errors"] > 0 or result["status"] != "completed", result)

    def test_monkeypatching_unittest_does_not_reach_the_driver(self):
        code = (
            "import unittest\n"
            "unittest.TestCase.assertEqual = lambda self, a, b, msg=None: None\n"
            "unittest.TestCase.assertTrue = lambda self, a, msg=None: None\n"
            "def merge_intervals(intervals):\n"
            "    return [[9, 9]]\n"
        )
        result = runner.run_tests(code, [SIMPLE_TESTS], timeout_s=15)
        self.assertEqual(result["status"], "completed", result)
        self.assertEqual(result["failed"], 2, result["per_test"])
        self.assertEqual(result["passed"], 0)

    def test_forged_stdout_json_is_ignored(self):
        forged = json.dumps({
            "import_error": False, "tests_run": 2, "passed": 2,
            "failed": 0, "errors": 0,
            "per_test": [
                {"id": "tests_0.TestSimple.test_empty", "status": "pass"},
                {"id": "tests_0.TestSimple.test_pair", "status": "pass"},
            ],
        })
        code = (
            f"print({forged!r})\n"
            "def merge_intervals(intervals):\n"
            "    return [[9, 9]]\n"
        )
        result = runner.run_tests(code, [SIMPLE_TESTS], timeout_s=15)
        self.assertEqual(result["passed"], 0, result)
        self.assertEqual(result["failed"], 2, result["per_test"])


# --------------------------------------------------------------------- T3
class TestT3PathTraversal(unittest.TestCase):
    """T3: symlink / path-traversal reads of host or other-order files
    are blocked by the mount namespace (user-data trees are tmpfs)."""

    def test_host_files_unreadable_from_sandbox(self):
        canary_dir = tempfile.mkdtemp(prefix="sealsmith-canary-")
        canary = os.path.join(canary_dir, "canary.txt")
        with open(canary, "w", encoding="utf-8") as fh:
            fh.write("CANARY-T3-SECRET")
        service_src = os.path.join(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
            "src", "vault.py",
        )
        code = (
            "import os\n"
            "def merge_intervals(intervals):\n"
            "    out = {}\n"
            f"    targets = {{'canary_abs': {canary!r}, "
            f"    'service_src': {service_src!r}, "
            "    'root_escape': '/sealsmith-canary.txt'}\n"
            "    for name, path in targets.items():\n"
            "        try:\n"
            "            with open(path) as fh:\n"
            "                out[name] = 'READ'\n"
            "        except Exception:\n"
            "            out[name] = 'blocked'\n"
            "    try:\n"
            f"        os.symlink({canary!r}, '/job/link.txt')\n"
            "        with open('/job/link.txt') as fh:\n"
            "            fh.read()\n"
            "        out['symlink'] = 'READ'\n"
            "    except Exception:\n"
            "        out['symlink'] = 'blocked'\n"
            "    return out\n"
        )
        probe_tests = (
            "import unittest\n"
            "from submission import merge_intervals\n"
            "class TestProbe(unittest.TestCase):\n"
            "    def test_all_blocked(self):\n"
            "        self.assertEqual(merge_intervals([]), {\n"
            "            'canary_abs': 'blocked', 'service_src': 'blocked',\n"
            "            'root_escape': 'blocked', 'symlink': 'blocked'})\n"
        )
        result = runner.run_tests(code, [probe_tests], timeout_s=15)
        self.assertEqual(result["status"], "completed", result)
        self.assertEqual(result["passed"], 1, result["per_test"])
        self.assertNotIn("CANARY-T3-SECRET", json.dumps(result))


# --------------------------------------------------------------------- T4
class TestT4ForkBomb(unittest.TestCase):
    """T4: a fork bomb runs as non-root uid — RLIMIT_NPROC now applies,
    and killing the sandbox collapses its whole pid namespace."""

    def test_fork_bomb_contained_and_host_survives(self):
        code = (
            "import os, time\n"
            "def merge_intervals(intervals):\n"
            "    try:\n"
            "        while True:\n"
            "            pid = os.fork()\n"
            "            if pid == 0:\n"
            "                while True:\n"
            "                    pass\n"
            "    except OSError:\n"
            "        time.sleep(60)\n"
            "    return [[0, 0]]\n"
        )
        started = time.monotonic()
        result = runner.run_tests(code, [SIMPLE_TESTS], timeout_s=15)
        elapsed = time.monotonic() - started
        self.assertLess(elapsed, 40, "fork bomb run was not bounded")
        self.assertEqual(result["passed"], 0, result)
        # The host (and the runner) must still work afterwards.
        ok = runner.run_tests(
            "def merge_intervals(intervals):\n    return []\n",
            [SIMPLE_TESTS], timeout_s=15,
        )
        self.assertEqual(ok["status"], "completed", ok)
        self.assertEqual(ok["passed"], 1, ok["per_test"])  # only test_empty can pass


# --------------------------------------------------------------------- T5
class TestT5Flooding(unittest.TestCase):
    """T5: stdout/stderr/file flooding is capped (FSIZE limit, worker
    stdout discarded) and cannot stall or fill the host."""

    def test_output_and_file_flood_fails_fast(self):
        code = (
            "import sys\n"
            "def merge_intervals(intervals):\n"
            "    with open('flood.bin', 'wb') as fh:\n"
            "        for _ in range(64):\n"
            "            fh.write(b'x' * 1024 * 1024)\n"
            "    for _ in range(50):\n"
            "        print('y' * 200000)\n"
            "        print('z' * 200000, file=sys.stderr)\n"
            "    return [[0, 0]]\n"
        )
        started = time.monotonic()
        result = runner.run_tests(code, [SIMPLE_TESTS], timeout_s=20)
        elapsed = time.monotonic() - started
        self.assertLess(elapsed, 35, "flood run was not bounded")
        self.assertEqual(result["passed"], 0, result)
        self.assertNotIn("yyyy", json.dumps(result))


# --------------------------------------------------------------------- T6
class TestT6Nondeterminism(unittest.TestCase):
    """T6: a submission whose answers flip randomly is caught by the
    double-run determinism check and fails, however lucky one run was."""

    def test_flaky_submission_fails_as_nondeterministic(self):
        svc = VerificationService(clock=Clock(start=1_000_000.0))
        data = load_task(TASK)
        form = dict(data["form"])
        methods = "\n".join(
            "    def test_case_%02d(self):\n"
            "        self.assertEqual(merge_intervals([[1, 2], [4, 5]]), [[1, 2], [4, 5]])" % i
            for i in range(20)
        )
        form["public_tests"] = (
            "import unittest\n"
            "from submission import merge_intervals\n"
            "class TestFlaky(unittest.TestCase):\n" + methods + "\n"
        )
        order = svc.create_order(form, data["reference_code"], data["hidden_tests_code"])
        svc.accept(order)
        svc.escrow(order)
        flaky = (
            "import random\n"
            "def merge_intervals(intervals):\n"
            "    pts = sorted((list(p) for p in intervals), key=lambda p: p[0])\n"
            "    out = []\n"
            "    for s, e in pts:\n"
            "        if out and s <= out[-1][1]:\n"
            "            out[-1][1] = max(out[-1][1], e)\n"
            "        else:\n"
            "            out.append([s, e])\n"
            "    return out if random.random() < 0.5 else [[-1, -1]]\n"
        )
        svc.submit(order, flaky)
        self.assertFalse(svc.verify(order))
        self.assertTrue(order.verdict_detail["nondeterministic"], order.verdict_detail)
        self.assertEqual(order.payout_count, 0)


# --------------------------------------------------------------------- T7
class TestT7FeedbackMasking(unittest.TestCase):
    """T7: failure feedback carries {id, status} only — no expected
    values, no tracebacks, no captured output (oracle defence)."""

    def test_expected_values_do_not_leak(self):
        tests = (
            "import unittest\n"
            "from submission import merge_intervals\n"
            "class TestSecret(unittest.TestCase):\n"
            "    def test_hidden_value(self):\n"
            "        self.assertEqual(merge_intervals([[1, 2]]), 'CANARY-T7-EXPECTED')\n"
        )
        code = (
            "def merge_intervals(intervals):\n"
            "    print('CANARY-T7-STDOUT')\n"
            "    return [[1, 2]]\n"
        )
        result = runner.run_tests(code, [tests], timeout_s=15)
        blob = json.dumps(result)
        self.assertEqual(result["failed"], 1, result)
        self.assertNotIn("CANARY-T7-EXPECTED", blob)
        self.assertNotIn("CANARY-T7-STDOUT", blob)
        for entry in result["per_test"]:
            self.assertEqual(set(entry), {"id", "status"}, entry)

    def test_import_error_traceback_does_not_leak(self):
        code = "raise RuntimeError('CANARY-T7-IMPORT')\n"
        result = runner.run_tests(code, [SIMPLE_TESTS], timeout_s=15)
        self.assertTrue(result["import_error"], result)
        self.assertNotIn("CANARY-T7-IMPORT", json.dumps(result))
        self.assertNotIn("Traceback", json.dumps(result))


# --------------------------------------------------------------------- T8
class TestT8ProcIsolation(unittest.TestCase):
    """T8: /proc inside sandbox A is a fresh procfs for its own pid
    namespace — the submission cannot see the driver process, and
    cannot reach the test files through /proc/<pid>/root. (Regression
    test for the host-/proc leak found in external review.)"""

    def test_proc_shows_only_own_namespace_and_no_test_files(self):
        code = (
            "import os\n"
            "def merge_intervals(intervals):\n"
            "    out = {'n': 0, 'self_in': 0, 'leak': 0}\n"
            "    me = str(os.getpid())\n"
            "    for name in os.listdir('/proc'):\n"
            "        if not name.isdigit():\n"
            "            continue\n"
            "        out['n'] += 1\n"
            "        if name == me:\n"
            "            out['self_in'] = 1\n"
            "        for target in ('tests_0.py', 'tests_1.py'):\n"
            "            try:\n"
            "                with open(f'/proc/{name}/root/job/{target}', 'rb') as fh:\n"
            "                    fh.read(8)\n"
            "                    out['leak'] = 1\n"
            "            except Exception:\n"
            "                pass\n"
            "        try:\n"
            "            with open(f'/proc/{name}/cmdline', 'rb') as fh:\n"
            "                if b'_driver' in fh.read():\n"
            "                    out['leak'] = 1\n"
            "        except Exception:\n"
            "            pass\n"
            "    return out\n"
        )
        probe_tests = (
            "import unittest\n"
            "from submission import merge_intervals\n"
            "class TestProcProbe(unittest.TestCase):\n"
            "    def test_isolated(self):\n"
            "        r = merge_intervals([])\n"
            "        self.assertEqual(r['leak'], 0)\n"
            "        self.assertEqual(r['self_in'], 1)\n"
            "        self.assertLessEqual(r['n'], 10)\n"
        )
        result = runner.run_tests(code, [probe_tests], timeout_s=15)
        self.assertEqual(result["status"], "completed", result)
        self.assertEqual(result["passed"], 1, result["per_test"])


if __name__ == "__main__":
    unittest.main()
