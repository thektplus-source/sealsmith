import unittest

from submission import expand_runs


class TestExpandRunsHidden(unittest.TestCase):
    def test_two_digit_count(self):
        self.assertEqual(expand_runs("a10"), "a" * 10)

    def test_two_digit_then_letter(self):
        self.assertEqual(expand_runs("a12b"), "a" * 12 + "b")

    def test_two_groups_two_digits(self):
        self.assertEqual(expand_runs("x10y10"), "x" * 10 + "y" * 10)

    def test_explicit_one(self):
        self.assertEqual(expand_runs("a1"), "a")

    def test_nine(self):
        self.assertEqual(expand_runs("z9"), "z" * 9)

    def test_two_digit_and_single(self):
        self.assertEqual(expand_runs("a10b2"), "a" * 10 + "bb")

    def test_large_count(self):
        self.assertEqual(expand_runs("m23"), "m" * 23)

    def test_count_on_second_letter(self):
        self.assertEqual(expand_runs("ab10"), "a" + "b" * 10)


if __name__ == "__main__":
    unittest.main()
