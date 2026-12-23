"""Sample reference solution for the top_words demo task.

Ships with this repository for demonstration only. In production, the
reference solution for an order is held service-side and never published.
"""

import re


def top_words(text, k):
    if k <= 0:
        return []
    counts = {}
    for tok in re.findall(r"[a-z0-9]+", text.lower()):
        counts[tok] = counts.get(tok, 0) + 1
    items = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))
    return [[w, c] for w, c in items[:k]]
