import unittest

from submission import top_words


class TestTopWordsPublic(unittest.TestCase):
    def test_basic(self):
        self.assertEqual(
            top_words("the cat sat on the mat", 2),
            [["the", 2], ["cat", 1]],
        )

    def test_tie_break_alphabetical(self):
        self.assertEqual(
            top_words("dog cat bird", 3),
            [["bird", 1], ["cat", 1], ["dog", 1]],
        )

    def test_k_exceeds_vocab(self):
        self.assertEqual(top_words("a a b", 10), [["a", 2], ["b", 1]])

    def test_empty_text(self):
        self.assertEqual(top_words("", 3), [])


if __name__ == "__main__":
    unittest.main()
