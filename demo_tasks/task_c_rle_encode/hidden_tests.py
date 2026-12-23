"""Sample hidden test suite for the rle_encode demo task.

Ships with this repository for demonstration only. In production, the
hidden suite for an order is held service-side; only its SHA-256 is
pinned in the order form, and its content is never shown to the
submitter.
"""

import unittest

from submission import rle_encode


class TestRleEncodeHidden(unittest.TestCase):
    def test_multi_digit_run_length(self):
        self.assertEqual(rle_encode("a" * 12), "a12")

    def test_mixed_runs(self):
        self.assertEqual(rle_encode("aaabbbbc"), "a3b4c")

    def test_space_runs(self):
        self.assertEqual(rle_encode("  a"), " 2a")

    def test_separated_same_char(self):
        self.assertEqual(rle_encode("aba"), "aba")


if __name__ == "__main__":
    unittest.main()
