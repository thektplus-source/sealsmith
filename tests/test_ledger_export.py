"""Regression tests: the ledger export refreshes automatically.

Before this round the watchdog's input snapshot was produced by a manual
export step, so the hourly check could silently read a stale chain.
Now the service rewrites the export on every ledger append when an
export path is configured. These tests pin: the file appears without
any manual export call, it tracks the live ledger exactly, its chain
verifies standalone, and the write leaves no temp files behind.
"""

import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.orders import Clock
from src.taskdata import load_task
from src.verifier import VerificationService, verify_ledger_chain

TASK = "task_a_merge_intervals"


def _read_export(path):
    with open(path, "r", encoding="utf-8") as fh:
        return [json.loads(line) for line in fh if line.strip()]


class TestLedgerExport(unittest.TestCase):
    def test_export_refreshes_on_every_append(self):
        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "results", "ledger-export.jsonl")
            svc = VerificationService(
                clock=Clock(start=1_000_000.0), ledger_export_path=path
            )
            data = load_task(TASK)
            order = svc.create_order(
                data["form"], data["reference_code"], data["hidden_tests_code"]
            )
            # No manual export call anywhere: the file must already
            # exist and mirror the in-memory ledger exactly.
            self.assertTrue(os.path.exists(path))
            exported = _read_export(path)
            self.assertEqual(exported, svc.ledger)
            self.assertTrue(verify_ledger_chain(exported))

            svc.accept(order)
            svc.escrow(order)
            exported = _read_export(path)
            self.assertEqual(len(exported), len(svc.ledger))
            self.assertEqual(exported[-1]["record_hash"], svc.ledger[-1]["record_hash"])
            self.assertTrue(verify_ledger_chain(exported))

            # Atomic writes leave no temp files behind.
            leftovers = [
                n for n in os.listdir(os.path.dirname(path)) if n.endswith(".tmp")
            ]
            self.assertEqual(leftovers, [])

    def test_no_export_path_means_no_file(self):
        svc = VerificationService(clock=Clock(start=1_000_000.0))
        data = load_task(TASK)
        svc.create_order(data["form"], data["reference_code"], data["hidden_tests_code"])
        self.assertTrue(svc.ledger)  # ledger works as before, just no export
        with self.assertRaises(ValueError):
            svc.export_ledger()

    def test_explicit_export_to_given_path(self):
        with tempfile.TemporaryDirectory() as td:
            svc = VerificationService(clock=Clock(start=1_000_000.0))
            data = load_task(TASK)
            svc.create_order(
                data["form"], data["reference_code"], data["hidden_tests_code"]
            )
            path = os.path.join(td, "snapshot.jsonl")
            self.assertEqual(svc.export_ledger(path), path)
            self.assertEqual(_read_export(path), svc.ledger)


if __name__ == "__main__":
    unittest.main()
