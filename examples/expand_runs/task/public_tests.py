import unittest

from submission import expand_runs


class TestExpandRunsPublic(unittest.TestCase):
    def test_empty(self):
        self.assertEqual(expand_runs(""), "")

    def test_single_letter(self):
        self.assertEqual(expand_runs("a"), "a")

    def test_single_count(self):
        self.assertEqual(expand_runs("a3"), "aaa")

    def test_two_runs(self):
        self.assertEqual(expand_runs("a3b2"), "aaabb")

    def test_no_counts(self):
        self.assertEqual(expand_runs("abc"), "abc")

    def test_mixed(self):
        self.assertEqual(expand_runs("a2b3c"), "aabbbc")


if __name__ == "__main__":
    unittest.main()
