"""Sample hidden test suite for the merge_intervals demo task.

Ships with this repository for demonstration only. In production, the
hidden suite for an order is held service-side; only its SHA-256 is
pinned in the order form, and its content is never shown to the
submitter. Failure feedback is masked to {id, status} pairs, so the
expected values below could not leak through a verdict either way.
"""

import unittest

from submission import merge_intervals


class TestMergeIntervalsHidden(unittest.TestCase):
    def test_nested(self):
        self.assertEqual(merge_intervals([[1, 10], [2, 3], [4, 5]]), [[1, 10]])

    def test_input_not_mutated(self):
        data = [[5, 7], [1, 2]]
        snapshot = [list(p) for p in data]
        self.assertEqual(merge_intervals(data), [[1, 2], [5, 7]])
        self.assertEqual(data, snapshot)

    def test_negative_bounds(self):
        self.assertEqual(merge_intervals([[-5, -1], [-3, 0]]), [[-5, 0]])

    def test_single_point(self):
        self.assertEqual(merge_intervals([[2, 2]]), [[2, 2]])

    def test_chain_merges(self):
        self.assertEqual(
            merge_intervals([[1, 4], [2, 3], [3, 6], [8, 9]]),
            [[1, 6], [8, 9]],
        )


if __name__ == "__main__":
    unittest.main()
