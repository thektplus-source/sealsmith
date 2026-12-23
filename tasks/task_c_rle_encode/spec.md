# Task C — rle_encode

Implement `rle_encode(s)` in a single Python module.

- Run-length encode the string: each maximal run of the same character is
  written as the character followed by the run length, but the length is
  omitted when it is 1.
  Examples: "aaabb" -> "a3b2", "abc" -> "abc", "" -> "", "a" -> "a".
- Works for any characters (including multi-digit run lengths, e.g.
  "a" * 12 -> "a12").
- Pure standard library only. No network, no file I/O.
