"""Sample reference solution for the rle_encode demo task.

Ships with this repository for demonstration only. In production, the
reference solution for an order is held service-side and never published.
"""

from itertools import groupby


def rle_encode(s):
    out = []
    for ch, grp in groupby(s):
        n = len(list(grp))
        out.append(ch + (str(n) if n > 1 else ""))
    return "".join(out)
