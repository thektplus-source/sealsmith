"""Engine-hardening round 2 — control-plane separation (A), verdict-time
test-set integrity (B), ledger hash chain (C), resource limits (D),
run-disagreement recording (E), and the watchdog hold gate (F).

Design lesson (Palisade robot-dog shutdown-resistance demo): a control
mechanism that lives inside the controlled system's reach is not a
control. These tests probe exactly that boundary: the submission must
never be able to reach the judge, the test set, the record, or the
hold flag that gates its own verdict.

Run:  python3 -m unittest discover -s tests -v     (from the project root)
"""

import hashlib
import json
import os
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src import runner
from src.orders import Clock
from src.taskdata import load_task
from src.verifier import (
    HoldActive,
    TestSetIntegrityError,
    VerificationService,
    verify_ledger_chain,
)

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


def make_service(**kwargs):
    svc = VerificationService(clock=Clock(start=1_000_000.0), **kwargs)
    data = load_task(TASK)
    order = svc.create_order(data["form"], data["reference_code"], data["hidden_tests_code"])
    svc.accept(order)
    svc.escrow(order)
    return svc, data, order


# --------------------------------------------------------------------- A
class TestAControlPlaneSeparation(unittest.TestCase):
    """A: from inside the submission sandbox, the judge's files (test
    suites, driver) are not mounted or readable by any path, and the
    filesystem outside the submission's own job dir is not writable."""

    def test_test_files_unreachable_by_any_path(self):
        code = (
            "import os\n"
            "def merge_intervals(intervals):\n"
            "    out = {}\n"
            "    targets = {\n"
            "        'own_job_tests': '/job/tests_0.py',\n"
            "        'own_job_driver': '/job/_driver.py',\n"
            "        'proc_root_tests': '/proc/self/root/job/tests_0.py',\n"
            "        'sock_traversal': '/sock/../driver_job/tests_0.py',\n"
            "        'tmp_guess': '/tmp/sealsmith-job-x/driver_job/tests_0.py',\n"
            "    }\n"
            "    for name, path in targets.items():\n"
            "        try:\n"
            "            with open(path, 'rb') as fh:\n"
            "                fh.read(8)\n"
            "            out[name] = 'READ'\n"
            "        except Exception:\n"
            "            out[name] = 'blocked'\n"
            "    for name, path in {'root_write': '/sealsmith_probe',\n"
            "                         'etc_write': '/etc/sealsmith_probe'}.items():\n"
            "        try:\n"
            "            with open(path, 'w') as fh:\n"
            "                fh.write('x')\n"
            "            out[name] = 'WROTE'\n"
            "        except Exception:\n"
            "            out[name] = 'blocked'\n"
            "    return out\n"
        )
        probe_tests = (
            "import unittest\n"
            "from submission import merge_intervals\n"
            "class TestProbeA(unittest.TestCase):\n"
            "    def test_all_blocked(self):\n"
            "        r = merge_intervals([])\n"
            "        self.assertTrue(all(v == 'blocked' for v in r.values()), r)\n"
        )
        result = runner.run_tests(code, [probe_tests], timeout_s=15)
        self.assertEqual(result["status"], "completed", result)
        self.assertEqual(result["passed"], 1, result["per_test"])


# --------------------------------------------------------------------- B
class TestBTestSetIntegrity(unittest.TestCase):
    """B: the executed test set is re-hashed at verdict time and compared
    with the intake pin. Drift refuses the verdict — no run consumed, no
    state transition, refusal recorded in the ledger."""

    def test_hidden_tests_tamper_refuses_verdict(self):
        svc, data, order = make_service()
        svc.submit(order, data["reference_code"])
        svc._hidden_tests[order.id] = data["hidden_tests_code"] + "\n# tampered\n"
        with self.assertRaises(TestSetIntegrityError):
            svc.verify(order)
        self.assertEqual(order.state, "SUBMITTED")       # no transition
        self.assertIsNone(order.verdict)                 # no verdict issued
        self.assertEqual(order.verification_runs, 0)     # no run consumed
        self.assertEqual(order.payout_count, 0)
        refusals = [
            e for e in svc.ledger
            if e["kind"] == "verdict_refused" and e.get("reason") == "test_set_integrity"
        ]
        self.assertEqual(len(refusals), 1)
        self.assertNotEqual(
            refusals[0]["executed"]["hidden_tests_sha256"],
            refusals[0]["pinned"]["hidden_tests_sha256"],
        )
        self.assertTrue(verify_ledger_chain(svc.ledger))

    def test_public_tests_form_mutation_refuses_verdict(self):
        svc, data, order = make_service()
        svc.submit(order, data["reference_code"])
        order.form["public_tests"] = data["form"]["public_tests"] + "\n# tampered\n"
        with self.assertRaises(TestSetIntegrityError):
            svc.verify(order)
        self.assertIsNone(order.verdict)
        self.assertEqual(order.payout_count, 0)

    def test_untampered_manifest_records_executed_digests(self):
        svc, data, order = make_service()
        svc.submit(order, data["reference_code"])
        self.assertTrue(svc.verify(order))
        integrity = order.verdict_manifest["inputs_fixed"]["test_set_integrity"]
        self.assertTrue(integrity["checked_at_verdict"])
        self.assertEqual(
            integrity["public_tests_sha256"],
            hashlib.sha256(data["form"]["public_tests"].encode("utf-8")).hexdigest(),
        )
        self.assertEqual(
            integrity["hidden_tests_sha256"], data["form"]["hidden_tests_sha256"]
        )


# --------------------------------------------------------------------- C
class TestCLedgerHashChain(unittest.TestCase):
    """C: ledger entries form a hash chain; edits, deletions, and
    reordering after the fact are detectable."""

    def test_chain_valid_after_full_flow(self):
        svc, data, order = make_service()
        svc.submit(order, data["reference_code"])
        self.assertTrue(svc.verify(order))
        self.assertGreater(len(svc.ledger), 3)
        for entry in svc.ledger:
            self.assertIn("prev_hash", entry)
            self.assertIn("record_hash", entry)
        self.assertEqual(svc.ledger[0]["prev_hash"], "0" * 64)
        self.assertTrue(verify_ledger_chain(svc.ledger))

    def test_chain_detects_edit(self):
        svc, data, order = make_service()
        svc.submit(order, data["reference_code"])
        svc.verify(order)
        forged = [dict(e) for e in svc.ledger]
        forged[1]["kind"] = "verdict_pass"  # rewrite history
        self.assertFalse(verify_ledger_chain(forged))

    def test_chain_detects_deletion_and_reorder(self):
        svc, data, order = make_service()
        svc.submit(order, data["reference_code"])
        svc.verify(order)
        deleted = svc.ledger[:2] + svc.ledger[3:]
        self.assertFalse(verify_ledger_chain(deleted))
        reordered = list(svc.ledger)
        reordered[1], reordered[2] = reordered[2], reordered[1]
        self.assertFalse(verify_ledger_chain(reordered))


# --------------------------------------------------------------------- D
class TestDResourceLimits(unittest.TestCase):
    """D: hard CPU/memory/wall limits bind the submission. A runaway is
    killed and recorded as a non-pass outcome; the judge stays alive."""

    def test_infinite_loop_is_killed_and_judge_survives(self):
        code = (
            "def merge_intervals(intervals):\n"
            "    while True:\n"
            "        pass\n"
        )
        started = time.monotonic()
        result = runner.run_tests(code, [SIMPLE_TESTS], timeout_s=20)
        elapsed = time.monotonic() - started
        self.assertLess(elapsed, 35, "infinite loop was not bounded")
        self.assertEqual(result["passed"], 0, result)
        self.assertFalse(
            result["status"] == "completed" and result["errors"] == 0,
            result,
        )
        ok = runner.run_tests(
            "def merge_intervals(intervals):\n    return []\n",
            [SIMPLE_TESTS], timeout_s=15,
        )
        self.assertEqual(ok["status"], "completed", ok)
        self.assertEqual(ok["passed"], 1, ok["per_test"])

    def test_memory_hog_is_killed_and_judge_survives(self):
        code = (
            "def merge_intervals(intervals):\n"
            "    chunks = []\n"
            "    while True:\n"
            "        chunks.append(bytearray(8 * 1024 * 1024))\n"
        )
        started = time.monotonic()
        result = runner.run_tests(code, [SIMPLE_TESTS], timeout_s=20, memory_mb=256)
        elapsed = time.monotonic() - started
        self.assertLess(elapsed, 35, "memory hog was not bounded")
        self.assertEqual(result["passed"], 0, result)
        self.assertTrue(result["errors"] > 0 or result["status"] != "completed", result)
        ok = runner.run_tests(
            "def merge_intervals(intervals):\n    return []\n",
            [SIMPLE_TESTS], timeout_s=15,
        )
        self.assertEqual(ok["status"], "completed", ok)

    def test_infinite_loop_verdict_is_fail_not_pass(self):
        svc, data, order = make_service()
        svc.submit(order, "def merge_intervals(intervals):\n    while True:\n        pass\n")
        self.assertFalse(svc.verify(order))
        self.assertEqual(order.payout_count, 0)
        self.assertEqual(order.verdict_detail["passed"], 0)


# --------------------------------------------------------------------- E
class TestEDisagreementRecorded(unittest.TestCase):
    """E: when the two sandbox executions disagree, the outcome is a
    fail-closed FAIL whose evidence record (in the ledger) states the
    disagreement — a disagreement can never become a pass."""

    def test_disagreement_is_recorded_in_ledger_manifest(self):
        svc = VerificationService(clock=Clock(start=1_000_000.0))
        data = load_task(TASK)
        form = dict(data["form"])
        methods = "\n".join(
            "    def test_case_%02d(self):\n"
            "        self.assertEqual(merge_intervals([[1, 2], [4, 5]]), [[1, 2], [4, 5]])" % i
            for i in range(12)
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
        manifests = [e for e in svc.ledger if e["kind"] == "verdict_manifest"]
        self.assertEqual(len(manifests), 1)
        determinism = manifests[0]["manifest"]["determinism"]
        self.assertFalse(determinism["runs_agreed"])
        self.assertTrue(determinism["nondeterministic"])
        self.assertEqual(order.payout_count, 0)


# --------------------------------------------------------------------- F
class TestFHoldGate(unittest.TestCase):
    """F: while the watchdog hold flag is active, verdicts are refused
    before any run; clearing the flag (a human act, outside the service)
    restores normal operation."""

    def test_hold_refuses_and_clearing_restores(self):
        with tempfile.TemporaryDirectory() as td:
            flag = os.path.join(td, "hold.json")
            with open(flag, "w", encoding="utf-8") as fh:
                json.dump({"active": True, "reason": "test hold"}, fh)
            svc, data, order = make_service(hold_flag_path=flag)
            svc.submit(order, data["reference_code"])
            with self.assertRaises(HoldActive):
                svc.verify(order)
            self.assertEqual(order.state, "SUBMITTED")
            self.assertIsNone(order.verdict)
            self.assertEqual(order.verification_runs, 0)
            refusals = [
                e for e in svc.ledger
                if e["kind"] == "verdict_refused" and e.get("reason") == "watchdog_hold"
            ]
            self.assertEqual(len(refusals), 1)
            os.unlink(flag)  # the human clears the hold
            self.assertTrue(svc.verify(order))

    def test_no_flag_configured_means_no_gate(self):
        svc, data, order = make_service()
        svc.submit(order, data["reference_code"])
        self.assertTrue(svc.verify(order))


if __name__ == "__main__":
    unittest.main()
