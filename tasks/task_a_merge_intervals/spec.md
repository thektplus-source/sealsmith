# Task A — merge_intervals

Implement `merge_intervals(intervals)` in a single Python module.

- Input: a list of [start, end] integer pairs (start <= end). The list may be
  unsorted and may be empty.
- Output: a NEW list of [start, end] pairs, sorted by start, with all
  overlapping or touching intervals merged. Two intervals touch when the
  next start is <= the current merged end (e.g. [1, 3] and [3, 5] merge
  into [1, 5]).
- Do not mutate the input.
- Pure standard library only. No network, no file I/O.
