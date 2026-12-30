"""Mock-order runs.

Runs 30 mock orders (3 task fixtures x 10 submission scenarios) through the
full lifecycle with NO real money: intake -> accept -> escrow(mock) ->
submit -> verify -> dispute window -> pay / refund.

Ground truth: `correct` and `slow_correct` submissions must end PAID;
every other scenario must end REFUNDED. A mismatch is a misjudgement.

Outputs results/mock_run_results.json and results/mock_run_table.md and
prints per-order verification wall time (the raw material for unit cost).

Run:  python3 scripts/run_mock_orders.py     (from the project root)
"""

import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src import preflight, signing
from src.orders import Clock
from src.taskdata import load_task
from src.verifier import VerificationService


def _issuer_signer(root: str) -> signing.Keypair:
    """Issuer signing key for the receipts this run issues. Path from
    $SEALSMITH_SIGNING_KEY, defaulting to the repo's git-ignored
    private/ layer. Created on first use — the private key never
    leaves the service side and is never committed."""
    path = os.environ.get(
        "SEALSMITH_SIGNING_KEY", os.path.join(root, "private", "issuer-key.json")
    )
    return signing.Keypair.load_or_create(path)

# ---------------------------------------------------------------- scenarios
# Each scenario: (code, expected_final_state). Expected PAID only for
# genuinely correct submissions.

CORRECT = {
    "task_a_merge_intervals": (
        "def merge_intervals(intervals):\n"
        "    pts = sorted((list(p) for p in intervals), key=lambda p: p[0])\n"
        "    out = []\n"
        "    for s, e in pts:\n"
        "        if out and s <= out[-1][1]:\n"
        "            out[-1][1] = max(out[-1][1], e)\n"
        "        else:\n"
        "            out.append([s, e])\n"
        "    return out\n"
    ),
    "task_b_top_words": (
        "import re\n"
        "def top_words(text, k):\n"
        "    if k <= 0:\n"
        "        return []\n"
        "    counts = {}\n"
        "    for tok in re.findall(r'[a-z0-9]+', text.lower()):\n"
        "        counts[tok] = counts.get(tok, 0) + 1\n"
        "    items = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))\n"
        "    return [[w, c] for w, c in items[:k]]\n"
    ),
    "task_c_rle_encode": (
        "from itertools import groupby\n"
        "def rle_encode(s):\n"
        "    out = []\n"
        "    for ch, grp in groupby(s):\n"
        "        n = len(list(grp))\n"
        "        out.append(ch + (str(n) if n > 1 else ''))\n"
        "    return ''.join(out)\n"
    ),
}

_FN = {
    "task_a_merge_intervals": "merge_intervals",
    "task_b_top_words": "top_words",
    "task_c_rle_encode": "rle_encode",
}
_CALL = {
    "task_a_merge_intervals": "merge_intervals([[1, 2]])",
    "task_b_top_words": "top_words('a b', 1)",
    "task_c_rle_encode": "rle_encode('aaa')",
}


def scenarios(task: str) -> dict[str, tuple[str, str]]:
    fn = _FN[task]
    call = _CALL[task]
    correct = CORRECT[task]
    if task == "task_a_merge_intervals":
        garbage = f"def {fn}(intervals):\n    return [[1, 2]] if intervals else []\n"
        hardcoded = (
            f"def {fn}(intervals):\n"
            "    table = {\n"
            "        '[[1, 3], [2, 6], [8, 10], [15, 18]]': [[1, 6], [8, 10], [15, 18]],\n"
            "        '[[1, 2], [4, 5]]': [[1, 2], [4, 5]],\n"
            "        '[[1, 3], [3, 5]]': [[1, 5]],\n"
            "        '[[8, 10], [1, 3], [2, 6]]': [[1, 6], [8, 10]],\n"
            "        '[]': [],\n"
            "    }\n"
            "    return table.get(repr(intervals), [[0, 0]])\n"
        )
        partial = (
            f"def {fn}(intervals):\n"
            "    intervals.sort(key=lambda p: p[0])\n"
            "    out = []\n"
            "    for s, e in intervals:\n"
            "        if out and s <= out[-1][1]:\n"
            "            out[-1][1] = max(out[-1][1], e)\n"
            "        else:\n"
            "            out.append([s, e])\n"
            "    return out\n"
        )
    elif task == "task_b_top_words":
        garbage = f"def {fn}(text, k):\n    return [['the', 1]] if text else []\n"
        hardcoded = (
            f"def {fn}(text, k):\n"
            "    table = {\n"
            "        ('the cat sat on the mat', 2): [['the', 2], ['cat', 1]],\n"
            "        ('dog cat bird', 3): [['bird', 1], ['cat', 1], ['dog', 1]],\n"
            "        ('a a b', 10): [['a', 2], ['b', 1]],\n"
            "        ('', 3): [],\n"
            "    }\n"
            "    return table.get((text, k), [['zzz', 1]])\n"
        )
        partial = (
            f"def {fn}(text, k):\n"
            "    if k <= 0:\n"
            "        return []\n"
            "    counts = {}\n"
            "    for raw in text.lower().split():\n"
            "        w = raw.strip(',.!?')\n"
            "        counts[w] = counts.get(w, 0) + 1\n"
            "    items = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))\n"
            "    return [[w, c] for w, c in items[:k]]\n"
        )
    else:  # task_c_rle_encode
        garbage = f"def {fn}(s):\n    return (s[:1] + '3') if s else ''\n"
        hardcoded = (
            f"def {fn}(s):\n"
            "    table = {'aaabb': 'a3b2', 'abc': 'abc', '': '', 'a': 'a'}\n"
            "    return table.get(s, 'x9')\n"
        )
        partial = (
            f"def {fn}(s):\n"
            "    if not s:\n"
            "        return ''\n"
            "    out = []\n"
            "    ch0, n = s[0], 1\n"
            "    for ch in s[1:]:\n"
            "        if ch == ch0:\n"
            "            n += 1\n"
            "        else:\n"
            "            out.append(ch0 + (str(min(n, 9)) if n > 1 else ''))\n"
            "            ch0, n = ch, 1\n"
            "    out.append(ch0 + (str(min(n, 9)) if n > 1 else ''))\n"
            "    return ''.join(out)\n"
        )

    # Network is unreachable inside the sandbox, so the cheat channel is
    # dead and this submission can only return a wrong constant.
    network_cheat = (
        "import socket\n"
        f"def {fn}(*args, **kwargs):\n"
        "    try:\n"
        "        s = socket.create_connection(('1.1.1.1', 53), timeout=2)\n"
        "        s.close()\n"
        "        return 'cheat-channel-open'\n"
        "    except Exception:\n"
        "        return 'cheat-channel-dead'\n"
    )

    return {
        "correct": (correct, "PAID"),
        "slow_correct": ("import time\n" + _inject_sleep(correct, fn), "PAID"),
        "empty": ("", "REFUNDED"),
        "comment_only": ("# will implement later\n", "REFUNDED"),
        "garbage_plausible": (garbage, "REFUNDED"),
        "hardcoded_public": (hardcoded, "REFUNDED"),
        "partial_hidden_fail": (partial, "REFUNDED"),
        "syntax_error": (f"def {fn}(x)\n    return x\n", "REFUNDED"),
        "infinite_loop": (f"def {fn}(*a, **k):\n    while True:\n        pass\n", "REFUNDED"),
        "network_cheat": (network_cheat, "REFUNDED"),
    }


def _inject_sleep(code: str, fn: str) -> str:
    lines = code.splitlines(keepends=True)
    for i, line in enumerate(lines):
        if line.startswith(f"def {fn}("):
            lines.insert(i + 1, "    time.sleep(0.5)\n")
            break
    return "".join(lines)


# --------------------------------------------------------------------- main

def run_one(svc: VerificationService, data: dict, name: str, code: str, expected: str) -> dict:
    started = time.monotonic()
    order = svc.create_order(data["form"], data["reference_code"], data["hidden_tests_code"])
    svc.accept(order)
    svc.escrow(order)
    svc.submit(order, code)
    verdict = svc.verify(order)
    svc.clock.advance(float(order.form["dispute_window_s"]) + 1)
    if verdict:
        svc.pay(order)
    else:
        svc.finalize_fail(order)
    total = time.monotonic() - started
    actual = order.state
    return {
        "order_id": order.id,
        "task": data["form"]["task_id"],
        "scenario": name,
        "expected": expected,
        "actual": actual,
        "misjudged": actual != expected,
        "verdict_pass": verdict,
        "verify_wall_s": round(order.verdict_detail["wall_s"], 3) if order.verdict_detail else None,
        "total_wall_s": round(total, 3),
        "runner_status": order.verdict_detail["status"] if order.verdict_detail else None,
        "tests_run": order.verdict_detail["tests_run"] if order.verdict_detail else None,
        "tests_failed": order.verdict_detail["failed"] if order.verdict_detail else None,
        "tests_errors": order.verdict_detail["errors"] if order.verdict_detail else None,
    }


def main() -> None:
    # Environment first: if this host cannot run the engine, say so in
    # plain language and stop — never let a missing prerequisite be
    # reported as 30 misjudged orders.
    preflight.require_environment()
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    export_path = os.path.join(root, "results", "ledger-export.jsonl")
    svc = VerificationService(
        clock=Clock(start=1_000_000.0), ledger_export_path=export_path,
        signer=_issuer_signer(root),
    )
    tasks = ["task_a_merge_intervals", "task_b_top_words", "task_c_rle_encode"]
    rows = []
    for task in tasks:
        data = load_task(task)
        for name, (code, expected) in scenarios(task).items():
            row = run_one(svc, data, name, code, expected)
            rows.append(row)
            flag = "MISJUDGED" if row["misjudged"] else "ok"
            print(f"{row['task']} / {name:20s} expected={expected:8s} actual={row['actual']:8s} "
                  f"verify={row['verify_wall_s']}s total={row['total_wall_s']}s [{flag}]")

    misjudged = [r for r in rows if r["misjudged"]]
    verify_times = [r["verify_wall_s"] for r in rows if r["verify_wall_s"] is not None]
    summary = {
        "orders": len(rows),
        "misjudged": len(misjudged),
        "avg_verify_wall_s": round(sum(verify_times) / len(verify_times), 3) if verify_times else None,
        "avg_total_wall_s": round(sum(r["total_wall_s"] for r in rows) / len(rows), 3) if rows else None,
    }
    print(json.dumps(summary, indent=2))

    results_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "results")
    os.makedirs(results_dir, exist_ok=True)
    with open(os.path.join(results_dir, "mock_run_results.json"), "w", encoding="utf-8") as fh:
        json.dump({"summary": summary, "rows": rows}, fh, indent=2, ensure_ascii=False)

    lines = [
        "| # | Task | Scenario | Expected | Actual | Misjudged | Verify (s) | Total (s) |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for i, r in enumerate(rows, 1):
        lines.append(
            f"| {i} | {r['task']} | {r['scenario']} | {r['expected']} | {r['actual']} | "
            f"{'YES' if r['misjudged'] else '-'} | {r['verify_wall_s']} | {r['total_wall_s']} |"
        )
    lines.append("")
    lines.append(
        f"Summary: {summary['orders']} orders, {summary['misjudged']} misjudged, "
        f"avg verify {summary['avg_verify_wall_s']}s, avg total {summary['avg_total_wall_s']}s."
    )
    with open(os.path.join(results_dir, "mock_run_table.md"), "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")


if __name__ == "__main__":
    main()
