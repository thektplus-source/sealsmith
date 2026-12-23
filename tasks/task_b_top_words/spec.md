# Task B — top_words

Implement `top_words(text, k)` in a single Python module.

- Tokenize `text` by lowercasing it and taking maximal runs of [a-z0-9]
  as tokens (everything else is a separator).
- Count token frequencies. Rank by count descending; break ties by the
  token itself ascending (alphabetical).
- Return the top `k` entries as a list of [word, count] lists.
- If `k <= 0`, return []. If `k` exceeds the vocabulary, return all of it.
- Pure standard library only. No network, no file I/O.
