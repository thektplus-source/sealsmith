"""Sample reference solution for the merge_intervals demo task.

Ships with this repository for demonstration only. In production, the
reference solution for an order is held service-side and never published.
"""


def merge_intervals(intervals):
    pts = sorted((list(p) for p in intervals), key=lambda p: p[0])
    out = []
    for s, e in pts:
        if out and s <= out[-1][1]:
            out[-1][1] = max(out[-1][1], e)
        else:
            out.append([s, e])
    return out
