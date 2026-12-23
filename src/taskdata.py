"""Loads task fixtures into an order form + parts.

Public fixtures (spec, public tests) live in tasks/<task_dir>/.
Demo fixtures (sample hidden tests, sample reference solution) live in
demo_tasks/<task_dir>/ and ship with this repository so the full flow is
runnable end to end.

PRODUCTION NOTE: in a real deployment the hidden test suite and the
reference solution for an order are held service-side and delivered
out-of-band — they are never distributed with the code and never shown
to the submitter. Only the SHA-256 of the hidden suite is pinned in the
order form. The demo fixtures here are illustrative samples written for
this repository.
"""

from __future__ import annotations

import hashlib
import os

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_TASKS_ROOT = os.path.join(_ROOT, "tasks")
_DEMO_TASKS_ROOT = os.path.join(_ROOT, "demo_tasks")

ENTRY_POINTS = {
    "task_a_merge_intervals": "merge_intervals",
    "task_b_top_words": "top_words",
    "task_c_rle_encode": "rle_encode",
}


def _read(task_dir: str, name: str) -> str:
    with open(os.path.join(_TASKS_ROOT, task_dir, name), "r", encoding="utf-8") as fh:
        return fh.read()


def _read_demo(task_dir: str, name: str) -> str:
    with open(os.path.join(_DEMO_TASKS_ROOT, task_dir, name), "r", encoding="utf-8") as fh:
        return fh.read()


def load_task(task_dir: str) -> dict:
    """Returns {form, reference_code, hidden_tests_code} for a task fixture."""
    spec = _read(task_dir, "spec.md")
    public_tests = _read(task_dir, "public_tests.py")
    hidden_tests = _read_demo(task_dir, "hidden_tests.py")
    reference = _read_demo(task_dir, "reference.py")
    form = {
        "task_id": task_dir,
        "title": spec.splitlines()[0].lstrip("# ").strip(),
        "requirements": spec,
        "entry_point": ENTRY_POINTS[task_dir],
        "public_tests": public_tests,
        "hidden_tests_sha256": hashlib.sha256(hidden_tests.encode("utf-8")).hexdigest(),
        "runtime": {"language": "python", "version": "3.12", "timeout_s": 5, "memory_mb": 512},
        "submit_window_s": 3600,
        "verify_allowance_s": 600,
        "dispute_window_s": 900,
        "mock_price_usd": 10.0,
    }
    return {"form": form, "reference_code": reference, "hidden_tests_code": hidden_tests}
