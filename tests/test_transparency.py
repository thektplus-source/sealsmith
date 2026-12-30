"""Tests for the verdict transparency log (src/transparency.py, U1).

Design memo 2026-12-30 §1: the signature proves the issuer issued a
receipt; the transparency log proves the issuer cannot later deny or
silently replace it. These tests pin: every issued receipt lands in
the public chain with metadata only (an exact field set — no order
ids, no code, no identities), opt-out suppression removes a receipt
without a trace, tampering breaks the chain, and a held receipt can
be proven included and unchanged.

Run:  python3 -m unittest discover -s tests -v     (from the project root)
"""

import copy
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src import receipt as receipt_mod, signing, transparency
from src.orders import Clock
from src.taskdata import load_task
from src.verifier import VerificationService

TASK = "task_a_merge_intervals"
CORRECT = (
    "def merge_intervals(intervals):\n"
    "    if not intervals:\n"
    "        return []\n"
    "    ordered = sorted(intervals)\n"
    "    merged = [list(ordered[0])]\n"
    "    for start, end in ordered[1:]:\n"
    "        if start <= merged[-1][1]:\n"
    "            merged[-1][1] = max(merged[-1][1], end)\n"
    "        else:\n"
    "            merged.append([start, end])\n"
    "    return merged\n"
)
DEFECTIVE = "def merge_intervals(intervals):\n    return [[1, 2]] if intervals else []\n"


def build_service_ledger():
    signer = signing.Keypair.generate()
    svc = VerificationService(clock=Clock(start=1_000_000.0), signer=signer)
    receipts = []
    for code in (CORRECT, DEFECTIVE):
        data = load_task(TASK)
        order = svc.create_order(data["form"], data["reference_code"], data["hidden_tests_code"])
        svc.accept(order)
        svc.escrow(order)
        svc.submit(order, code)
        svc.verify(order)
        receipts.append(svc.supplier_receipt(order))
    return svc, signer, receipts


class TestTransparencyLog(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.svc, cls.signer, cls.receipts = build_service_ledger()
        cls.log = transparency.build_transparency_log(cls.svc.ledger)

    def test_every_issued_receipt_is_logged(self):
        self.assertEqual(len(self.log), 2)
        self.assertEqual(
            [e["receipt_id"] for e in self.log],
            [r["receipt_id"] for r in self.receipts],
        )
        self.assertEqual([e["verdict"] for e in self.log], ["PASS", "FAIL"])

    def test_entries_are_metadata_only(self):
        for entry in self.log:
            self.assertEqual(set(entry.keys()), transparency.PUBLIC_ENTRY_FIELDS)
        blob = json.dumps(self.log)
        # No internal order ids, no code, no identities in the output.
        self.assertNotIn("mock-order", blob)
        self.assertNotIn("merge_intervals(intervals)", blob)
        for receipt in self.receipts:
            self.assertIn(receipt["receipt_id"], blob)

    def test_chain_verifies_and_head_is_stable(self):
        self.assertTrue(transparency.verify_transparency_chain(self.log))
        rebuilt = transparency.build_transparency_log(self.svc.ledger)
        self.assertEqual(transparency.chain_head(rebuilt), transparency.chain_head(self.log))

    def test_tampering_breaks_the_chain(self):
        forged = copy.deepcopy(self.log)
        forged[0]["verdict"] = "FAIL"
        self.assertFalse(transparency.verify_transparency_chain(forged))
        dropped = self.log[1:]
        self.assertFalse(transparency.verify_transparency_chain(dropped))

    def test_extra_field_breaks_verification(self):
        forged = copy.deepcopy(self.log)
        forged[0]["order_id"] = "mock-order-0001"
        self.assertFalse(transparency.verify_transparency_chain(forged))

    def test_suppression_by_receipt_id_leaves_no_trace(self):
        target = self.receipts[0]["receipt_id"]
        log = transparency.build_transparency_log(self.svc.ledger, suppress={target})
        self.assertEqual(len(log), 1)
        self.assertNotIn(target, json.dumps(log))
        self.assertTrue(transparency.verify_transparency_chain(log))

    def test_suppression_by_order_id(self):
        order_id = self.svc.ledger[-1]["order_id"]
        log = transparency.build_transparency_log(self.svc.ledger, suppress={order_id})
        self.assertEqual(len(log), 1)
        self.assertEqual(log[0]["receipt_id"], self.receipts[0]["receipt_id"])

    def test_inclusion_lookup(self):
        for i, receipt in enumerate(self.receipts):
            found = transparency.find_entry(self.log, receipt["receipt_id"])
            self.assertIsNotNone(found)
            position, entry = found
            self.assertEqual(position, i)
            self.assertEqual(entry["receipt_sha256"], receipt_mod.receipt_sha256(receipt))
            self.assertEqual(
                entry["submission_sha256"], receipt["submission"]["sha256"]
            )
        self.assertIsNone(transparency.find_entry(self.log, "sr_does_not_exist"))

    def test_receipt_without_manifest_is_refused(self):
        ledger = [
            {"kind": "receipt_issued", "order_id": "o1", "t": 1_000_000.0,
             "receipt_id": "sr_x", "receipt_sha256": "0" * 64,
             "prev_hash": "0" * 64, "record_hash": "1" * 64},
        ]
        with self.assertRaises(ValueError):
            transparency.build_transparency_log(ledger)

    def test_empty_ledger_gives_empty_log(self):
        self.assertEqual(transparency.build_transparency_log([]), [])
        self.assertTrue(transparency.verify_transparency_chain([]))
        self.assertEqual(transparency.chain_head([]), "0" * 64)


if __name__ == "__main__":
    unittest.main()
