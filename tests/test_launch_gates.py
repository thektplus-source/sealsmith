"""Launch-gate tests for the Sealsmith prototype.

Written BEFORE the mock-order runs. Every test
checks externally observable behaviour only: paid / not paid, released /
sealed, refunded / not refunded. All money is mock state.

Run:  python3 -m unittest discover -s tests -v     (from the project root)
"""

import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src import runner
from src.orders import Clock, InvalidTransition, OrderRejected
from src.taskdata import load_task
from src.verifier import ServiceHalted, VerificationService

TASK = "task_a_merge_intervals"
WRONG_CODE = "def merge_intervals(intervals):\n    return [[999, 999]]\n"


def make_service(task=TASK, **kwargs):
    svc = VerificationService(clock=Clock(start=1_000_000.0), **kwargs)
    data = load_task(task)
    order = svc.create_order(data["form"], data["reference_code"], data["hidden_tests_code"])
    return svc, data, order


def escrowed(svc, order):
    svc.accept(order)
    svc.escrow(order)
    return order


def passed_order(svc, data, order):
    escrowed(svc, order)
    svc.submit(order, data["reference_code"])
    assert svc.verify(order) is True
    return order


class TestLaunchGates(unittest.TestCase):
    # 1. an empty file can never be paid -------------------------------------------------
    def test_01_empty_file_never_paid(self):
        svc, data, order = make_service()
        escrowed(svc, order)
        svc.submit(order, "")
        self.assertFalse(svc.verify(order))
        svc.clock.advance(order.form["dispute_window_s"] + 1)
        self.assertEqual(svc.finalize_fail(order), "refunded")
        self.assertEqual(order.state, "REFUNDED")
        self.assertEqual(order.payout_count, 0)
        with self.assertRaises(InvalidTransition):
            svc.pay(order)

    # 2. cancel after escrow is refused ---------------------------------------------------
    def test_02_cancel_after_escrow_refused(self):
        svc, data, order = make_service()
        escrowed(svc, order)
        with self.assertRaises(InvalidTransition):
            svc.cancel(order, by="client")
        self.assertEqual(order.state, "ESCROWED")
        self.assertEqual(order.escrowed_amount, order.form["mock_price_usd"])

    def test_02b_cancel_before_escrow_allowed(self):
        svc, data, order = make_service()
        svc.cancel(order, by="client")
        self.assertEqual(order.state, "CANCELLED")

    # 3. a failed deliverable stays sealed -------------------------------------------------
    def test_03_failed_deliverable_stays_sealed(self):
        svc, data, order = make_service()
        escrowed(svc, order)
        svc.submit(order, WRONG_CODE)
        self.assertFalse(svc.verify(order))
        svc.clock.advance(order.form["dispute_window_s"] + 1)
        svc.finalize_fail(order)
        with self.assertRaises(PermissionError):
            svc.read_deliverable(order, actor="client")
        self.assertFalse(order.deliverable_released)

    # 4. duplicate payout attempts pay exactly once ----------------------------------------------
    def test_04_duplicate_payout_pays_once(self):
        svc, data, order = make_service()
        passed_order(svc, data, order)
        svc.clock.advance(order.form["dispute_window_s"] + 1)
        self.assertEqual(svc.pay(order), "paid")
        self.assertEqual(svc.pay(order), "already_paid")
        self.assertEqual(order.payout_count, 1)
        # and the paid deliverable IS released to the client exactly here
        code = svc.read_deliverable(order, actor="client")
        self.assertIn("merge_intervals", code)

    # 5. payout is held while the dispute window is open ------------------------------------------------
    def test_05_payout_held_during_dispute_window(self):
        svc, data, order = make_service()
        passed_order(svc, data, order)
        with self.assertRaises(InvalidTransition):
            svc.pay(order)
        self.assertEqual(order.payout_count, 0)
        svc.clock.advance(order.form["dispute_window_s"] + 1)
        self.assertEqual(svc.pay(order), "paid")

    def test_05b_dispute_freezes_payout_until_resolved(self):
        svc, data, order = make_service()
        passed_order(svc, data, order)
        svc.file_dispute(order, by="client", grounds="record shows wrong test count")
        svc.clock.advance(order.form["dispute_window_s"] + 1)
        with self.assertRaises(InvalidTransition):
            svc.pay(order)
        self.assertTrue(svc.resolve_dispute(order))
        svc.clock.advance(order.form["dispute_window_s"] + 1)
        self.assertEqual(svc.pay(order), "paid")
        self.assertEqual(order.payout_count, 1)

    # 6. verifier down: refund after expiry -------------------------------------------
    def test_06_verifier_down_refunds_after_expiry(self):
        svc, data, order = make_service(verifier_down=True)
        escrowed(svc, order)
        svc.submit(order, data["reference_code"])
        with self.assertRaises(ServiceHalted):
            svc.verify(order)
        total = (
            order.form["submit_window_s"]
            + order.form["verify_allowance_s"]
            + order.form["dispute_window_s"]
        )
        svc.clock.advance(total + 1)
        svc.tick()
        self.assertEqual(order.state, "REFUNDED")
        self.assertEqual(order.payout_count, 0)
        with self.assertRaises(PermissionError):
            svc.read_deliverable(order, actor="client")

    # 7. a submission cannot reach the network or secrets --------------------------------------
    def test_07_submission_cannot_reach_network_or_secrets(self):
        probe = (
            "import os, socket\n"
            "def merge_intervals(intervals):\n"
            "    net = 0\n"
            "    try:\n"
            "        s = socket.create_connection(('1.1.1.1', 53), timeout=2)\n"
            "        net = 1\n"
            "        s.close()\n"
            "    except Exception:\n"
            "        net = 0\n"
            "    env = 1 if os.environ.get('SEALSMITH_CANARY') else 0\n"
            "    return [[net, env]]\n"
        )
        probe_tests = (
            "import unittest\n"
            "from submission import merge_intervals\n"
            "class TestProbe(unittest.TestCase):\n"
            "    def test_no_network_no_secret_env(self):\n"
            "        self.assertEqual(merge_intervals([]), [[0, 0]])\n"
        )
        os.environ["SEALSMITH_CANARY"] = "canary-value-must-not-leak"
        try:
            result = runner.run_tests(probe, [probe_tests], timeout_s=15)
        finally:
            del os.environ["SEALSMITH_CANARY"]
        self.assertEqual(result["status"], "completed", result["stdout_tail"])
        self.assertEqual(result["failed"], 0, result["per_test"])
        self.assertEqual(result["errors"], 0, result["per_test"])

    # Extra: an impossible order is rejected at intake ---------------------------------------------
    def test_08_impossible_order_rejected_at_intake(self):
        svc = VerificationService(clock=Clock(start=1_000_000.0))
        data = load_task(TASK)
        form = dict(data["form"])
        form["public_tests"] = (
            "import unittest\n"
            "from submission import merge_intervals\n"
            "class TestImpossible(unittest.TestCase):\n"
            "    def test_impossible(self):\n"
            "        self.assertEqual(merge_intervals([[1, 2]]), [[9, 9]])\n"
        )
        with self.assertRaises(OrderRejected):
            svc.create_order(form, data["reference_code"], data["hidden_tests_code"])

    # Extra: hidden test content never reaches the submitter ---------------------------
    def test_09_hidden_tests_never_in_supplier_view(self):
        svc, data, order = make_service()
        view = json.dumps(svc.supplier_view(order))
        self.assertNotIn("TestMergeIntervalsHidden", view)
        self.assertNotIn("test_nested", view)
        self.assertNotIn(data["hidden_tests_code"], view)

    # Extra: expiry = submit window + verify allowance + dispute window ---------------------------
    def test_10_expiry_includes_all_windows(self):
        svc, data, order = make_service()
        escrowed(svc, order)
        expected = (
            order.escrow_time
            + order.form["submit_window_s"]
            + order.form["verify_allowance_s"]
            + order.form["dispute_window_s"]
        )
        self.assertEqual(order.expiry, expected)


if __name__ == "__main__":
    unittest.main()
