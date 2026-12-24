"""Tests for the two design lessons adapted from mature red-team tooling:

1. Intake contradiction gate — a self-contradictory order form (bad hash
   format, non-positive windows/runtime/price) is refused fail-closed,
   before any sandbox run.
2. Verdict evidence manifest — every verification leaves a service-side
   evidence record (fixed-input hashes, both runs, determinism, coverage,
   limitations) in the ledger and on the order, and it never leaks into
   the supplier view.

Run:  python3 -m unittest discover -s tests -v     (from the project root)
"""

import hashlib
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.orders import Clock, OrderRejected
from src.taskdata import load_task
from src.verifier import VerificationService

TASK = "task_a_merge_intervals"


def make_service():
    return VerificationService(clock=Clock(start=1_000_000.0))


def fresh_form():
    return dict(load_task(TASK)["form"])


class TestIntakeContradictions(unittest.TestCase):
    def test_bad_hash_format_rejected(self):
        svc = make_service()
        data = load_task(TASK)
        form = fresh_form()
        form["hidden_tests_sha256"] = "not-a-hash"
        with self.assertRaises(OrderRejected):
            svc.create_order(form, data["reference_code"], data["hidden_tests_code"])

    def test_zero_window_rejected(self):
        svc = make_service()
        data = load_task(TASK)
        form = fresh_form()
        form["dispute_window_s"] = 0
        with self.assertRaises(OrderRejected):
            svc.create_order(form, data["reference_code"], data["hidden_tests_code"])

    def test_nonpositive_runtime_rejected(self):
        svc = make_service()
        data = load_task(TASK)
        form = fresh_form()
        form["runtime"] = dict(form["runtime"], timeout_s=0)
        with self.assertRaises(OrderRejected):
            svc.create_order(form, data["reference_code"], data["hidden_tests_code"])

    def test_negative_price_rejected(self):
        svc = make_service()
        data = load_task(TASK)
        form = fresh_form()
        form["mock_price_usd"] = -1
        with self.assertRaises(OrderRejected):
            svc.create_order(form, data["reference_code"], data["hidden_tests_code"])


class TestVerdictManifest(unittest.TestCase):
    def test_manifest_recorded_and_well_formed(self):
        svc = make_service()
        data = load_task(TASK)
        order = svc.create_order(data["form"], data["reference_code"], data["hidden_tests_code"])
        svc.accept(order)
        svc.escrow(order)
        svc.submit(order, data["reference_code"])
        self.assertTrue(svc.verify(order))

        manifest = order.verdict_manifest
        self.assertIsNotNone(manifest)
        self.assertEqual(manifest["schema"], "sealsmith.verdict-manifest/1")
        self.assertEqual(manifest["verdict"], "pass")
        self.assertEqual(
            manifest["inputs_fixed"]["submission_sha256"],
            hashlib.sha256(data["reference_code"].encode("utf-8")).hexdigest(),
        )
        self.assertEqual(
            manifest["inputs_fixed"]["hidden_tests_sha256"],
            data["form"]["hidden_tests_sha256"],
        )
        self.assertEqual(manifest["determinism"]["executions"], 2)
        self.assertTrue(manifest["determinism"]["runs_agreed"])
        self.assertEqual(manifest["coverage"]["tests_run"], manifest["runs"][0]["tests_run"])
        self.assertGreater(manifest["coverage"]["tests_run"], 0)
        self.assertTrue(manifest["limitations"])
        ledger_manifests = [e for e in svc.ledger if e["kind"] == "verdict_manifest"]
        self.assertEqual(len(ledger_manifests), 1)
        self.assertEqual(ledger_manifests[0]["manifest"], manifest)
    def test_manifest_records_environment_fingerprint(self):
        # Regression (guillaume, The Colony, 2026-12-24): a verdict must
        # carry the environment it ran in, so a rebuilt/different
        # environment can never silently explain a different verdict.
        # No container image exists in this design, so image_digest is
        # recorded as None and the runtime fingerprint stands in for it.
        svc = make_service()
        data = load_task(TASK)
        order = svc.create_order(data["form"], data["reference_code"], data["hidden_tests_code"])
        svc.accept(order)
        svc.escrow(order)
        svc.submit(order, data["reference_code"])
        self.assertTrue(svc.verify(order))
        env = order.verdict_manifest["environment"]
        self.assertIsNone(env["image_digest"])
        self.assertIn("bubblewrap", env["sandbox"])
        self.assertTrue(env["platform"])
        self.assertTrue(env["python_version"])
        self.assertTrue(env["python_implementation"])


    def test_manifest_never_in_supplier_view(self):
        svc = make_service()
        data = load_task(TASK)
        order = svc.create_order(data["form"], data["reference_code"], data["hidden_tests_code"])
        view = json.dumps(svc.supplier_view(order))
        self.assertNotIn("verdict_manifest", view)
        self.assertNotIn("submission_sha256", view)


if __name__ == "__main__":
    unittest.main()
