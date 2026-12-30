"""Tests for the signed submitter receipt (sealsmith-receipt/0.1).

README §7 promised this artifact; these tests pin that it now exists:
every verdict issues a receipt, the receipt is signed by the issuer
key, a third party can verify it offline, and any alteration breaks
verification. Also pins the signing primitive itself (deterministic
RFC 6979 ECDSA P-256, stdlib only).

Run:  python3 -m unittest discover -s tests -v     (from the project root)
"""

import copy
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src import receipt as receipt_mod
from src import signing
from src.orders import Clock
from src.taskdata import load_task
from src.verifier import VerificationService

TASK = "task_a_merge_intervals"
DEFECTIVE = "def merge_intervals(intervals):\n    return [[1, 2]] if intervals else []\n"


def make_service(signer):
    return VerificationService(clock=Clock(start=1_000_000.0), signer=signer)


def run_order(svc, code):
    data = load_task(TASK)
    order = svc.create_order(data["form"], data["reference_code"], data["hidden_tests_code"])
    svc.accept(order)
    svc.escrow(order)
    svc.submit(order, code)
    svc.verify(order)
    return order


class TestSigning(unittest.TestCase):
    def test_roundtrip_and_tamper(self):
        keypair = signing.Keypair.generate()
        sig = keypair.sign(b"a verdict")
        self.assertTrue(signing.verify(keypair.public_point, b"a verdict", sig))
        self.assertFalse(signing.verify(keypair.public_point, b"a verdict!", sig))
        other = signing.Keypair.generate()
        self.assertFalse(signing.verify(other.public_point, b"a verdict", sig))

    def test_deterministic_signatures(self):
        keypair = signing.Keypair.generate()
        self.assertEqual(keypair.sign(b"same"), keypair.sign(b"same"))

    def test_keypair_file_roundtrip_and_no_overwrite(self):
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "key.json")
            keypair = signing.Keypair.create_at(path)
            self.assertEqual(oct(os.stat(path).st_mode & 0o777), "0o600")
            loaded = signing.Keypair.load(path)
            self.assertEqual(loaded.key_id, keypair.key_id)
            with self.assertRaises(FileExistsError):
                signing.Keypair.create_at(path)


class TestReceiptIssuance(unittest.TestCase):
    def setUp(self):
        self.keypair = signing.Keypair.generate()

    def test_pass_receipt_issued_and_verifies(self):
        svc = make_service(self.keypair)
        data = load_task(TASK)
        order = run_order(svc, data["reference_code"])
        receipt = svc.supplier_receipt(order)
        self.assertEqual(receipt["receipt_version"], "sealsmith-receipt/0.1")
        self.assertEqual(receipt["verdict"], "PASS")
        self.assertEqual(receipt["issuer_key_id"], self.keypair.key_id)

        layers = receipt["suite"]["layers"]
        self.assertGreater(layers["public"]["cases"], 0)
        self.assertGreater(layers["hidden"]["cases"], 0)
        self.assertEqual(
            receipt["suite"]["total_cases"],
            order.verdict_manifest["coverage"]["tests_run"],
        )
        self.assertEqual(
            receipt["suite"]["hidden_tests_sha256"],
            data["form"]["hidden_tests_sha256"],
        )
        self.assertTrue(receipt["not_run"])

        problems = receipt_mod.verify_receipt(
            receipt, self.keypair.public_point, self.keypair.key_id
        )
        self.assertEqual(problems, [])

        # The receipt is anchored: its ledger link points at the entry
        # carrying this verdict's manifest, and issuance was recorded.
        entry = next(
            e for e in svc.ledger if e["record_hash"] == receipt["ledger"]["entry_record_hash"]
        )
        self.assertEqual(entry["kind"], "verdict_manifest")
        issued = [e for e in svc.ledger if e["kind"] == "receipt_issued"]
        self.assertEqual(len(issued), 1)
        self.assertEqual(issued[0]["receipt_id"], receipt["receipt_id"])
        self.assertEqual(issued[0]["receipt_sha256"], receipt_mod.receipt_sha256(receipt))

    def test_fail_receipt_issued_and_verifies(self):
        svc = make_service(self.keypair)
        order = run_order(svc, DEFECTIVE)
        receipt = svc.supplier_receipt(order)
        self.assertEqual(receipt["verdict"], "FAIL")
        failed = sum(
            b["failed"] + b["errors"] for b in receipt["suite"]["layers"].values()
        )
        self.assertGreater(failed, 0)
        problems = receipt_mod.verify_receipt(
            receipt, self.keypair.public_point, self.keypair.key_id
        )
        self.assertEqual(problems, [])

    def test_tampered_receipt_fails_verification(self):
        svc = make_service(self.keypair)
        order = run_order(svc, DEFECTIVE)
        receipt = svc.supplier_receipt(order)
        forged = copy.deepcopy(receipt)
        forged["verdict"] = "PASS"
        problems = receipt_mod.verify_receipt(
            forged, self.keypair.public_point, self.keypair.key_id
        )
        self.assertTrue(any("signature" in p for p in problems))

    def test_no_signer_no_receipt(self):
        svc = VerificationService(clock=Clock(start=1_000_000.0))
        data = load_task(TASK)
        order = run_order(svc, data["reference_code"])
        self.assertIsNone(order.receipt)
        with self.assertRaises(ValueError):
            svc.supplier_receipt(order)


if __name__ == "__main__":
    unittest.main()
