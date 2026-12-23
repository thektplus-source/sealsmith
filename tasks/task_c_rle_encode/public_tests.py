import unittest

from submission import rle_encode


class TestRleEncodePublic(unittest.TestCase):
    def test_basic(self):
        self.assertEqual(rle_encode("aaabb"), "a3b2")

    def test_no_runs(self):
        self.assertEqual(rle_encode("abc"), "abc")

    def test_empty(self):
        self.assertEqual(rle_encode(""), "")

    def test_single_char(self):
        self.assertEqual(rle_encode("a"), "a")


if __name__ == "__main__":
    unittest.main()
