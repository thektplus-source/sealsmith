# Task: expand_runs

Implement `expand_runs(s: str) -> str` in a single Python module.

The input is a run-length encoded string: zero or more pairs of
(letter, optional count), where a letter is one lowercase a-z character
and a count is a positive integer written in decimal (the count may
have more than one digit). A letter with no count stands for one
occurrence. Return the expanded string.

Examples: "" -> "", "a" -> "a", "a3" -> "aaa", "a3b2" -> "aaabb",
"a10" -> "aaaaaaaaaa" (ten a's).
