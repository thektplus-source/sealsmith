"""Sample hidden test suite for the top_words demo task.

Ships with this repository for demonstration only. In production, the
hidden suite for an order is held service-side; only its SHA-256 is
pinned in the order form, and its content is never shown to the
submitter.
"""

import unittest

from submission import top_words


class TestTopWordsHidden(unittest.TestCase):
    def test_apostrophe_splits_tokens(self):
        # "don't" tokenizes to "don" + "t" under the [a-z0-9]+ rule.
        self.assertEqual(
            top_words("don't stop don't", 2),
            [["don", 2], ["t", 2]],
        )

    def test_digits_are_token_characters(self):
        self.assertEqual(top_words("abc123 abc123 x9", 1), [["abc123", 2]])

    def test_case_insensitive(self):
        self.assertEqual(top_words("Dog DOG dog", 1), [["dog", 3]])

    def test_k_zero(self):
        self.assertEqual(top_words("a b", 0), [])


if __name__ == "__main__":
    unittest.main()
