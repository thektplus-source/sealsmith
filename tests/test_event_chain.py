"""Regression tests: the per-order internal event log is hash-chained.

Before this round the service ledger was chained but Order.events was a
plain list — an edit, deletion, or reordering of an order's internal
record was undetectable. These tests pin the chain behaviour:
intact after a full lifecycle, and broken by modify / delete / reorder.
"""

import copy
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.orders import Clock, Order, verify_event_chain

_FORM = {
    "task_id": "t",
    "title": "t",
    "requirements": "r",
    "entry_point": "f",
    "public_tests": "x",
    "hidden_tests_sha256": "0" * 64,
    "runtime": {"language": "python", "version": "3", "timeout_s": 5, "memory_mb": 256},
    "submit_window_s": 100,
    "verify_allowance_s": 100,
    "dispute_window_s": 100,
    "mock_price_usd": 10,
}


def _paid_order() -> Order:
    clock = Clock(start=1000.0)
    order = Order(_FORM, clock)
    order.accept()
    order.escrow()
    order.mark_submitted()
    order.mark_verifying()
    order.record_verdict(True, {})
    clock.advance(101)
    order.pay()
    return order


class TestOrderEventChain(unittest.TestCase):
    def test_full_lifecycle_chain_intact(self):
        order = _paid_order()
        self.assertGreater(len(order.events), 3)
        self.assertTrue(order.verify_events())
        self.assertTrue(verify_event_chain(order.events))
        self.assertEqual(order.events[0]["prev_hash"], "0" * 64)
        for prev, cur in zip(order.events, order.events[1:]):
            self.assertEqual(cur["prev_hash"], prev["record_hash"])

    def test_modified_event_detected(self):
        order = _paid_order()
        forged = copy.deepcopy(order.events)
        forged[1]["kind"] = "forged"
        self.assertFalse(verify_event_chain(forged))
        forged = copy.deepcopy(order.events)
        forged[2]["amount"] = 999999
        self.assertFalse(verify_event_chain(forged))

    def test_deleted_event_detected(self):
        order = _paid_order()
        trimmed = copy.deepcopy(order.events)
        del trimmed[1]
        self.assertFalse(verify_event_chain(trimmed))

    def test_reordered_events_detected(self):
        order = _paid_order()
        swapped = copy.deepcopy(order.events)
        swapped[1], swapped[2] = swapped[2], swapped[1]
        self.assertFalse(verify_event_chain(swapped))

    def test_chain_survives_json_roundtrip(self):
        order = _paid_order()
        exported = json.loads(json.dumps(order.events))
        self.assertTrue(verify_event_chain(exported))


if __name__ == "__main__":
    unittest.main()
