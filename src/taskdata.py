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
import json
import os

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_TASKS_ROOT = os.path.join(_ROOT, "tasks")
_DEMO_TASKS_ROOT = os.path.join(_ROOT, "demo_tasks")

# Fallback entry points for the bundled demo tasks. A task directory
# may declare its own entry point (and override form defaults) in a
# task.json next to its spec.md — that file wins over this table, and
# is the supported way to add a task without editing code. See
# src/intake.py for the self-service package format.
ENTRY_POINTS = {
    "task_a_merge_intervals": "merge_intervals",
    "task_b_top_words": "top_words",
    "task_c_rle_encode": "rle_encode",
}

_OVERRIDABLE_FORM_FIELDS = {
    "title", "runtime", "submit_window_s", "verify_allowance_s",
    "dispute_window_s", "mock_price_usd",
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
    # A task.json in the task directory declares the entry point (and
    # may override form defaults); the ENTRY_POINTS table above is only
    # a fallback for the bundled demos.
    entry_point = ENTRY_POINTS.get(task_dir)
    overrides: dict = {}
    task_json_path = os.path.join(_TASKS_ROOT, task_dir, "task.json")
    if os.path.exists(task_json_path):
        with open(task_json_path, "r", encoding="utf-8") as fh:
            declared = json.load(fh)
        entry_point = declared.get("entry_point", entry_point)
        # Only order-shaping fields may be overridden from task.json;
        # identity fields (task_id, hashes, the suites themselves) are
        # computed from the fixture files and cannot be declared.
        overrides = {
            k: v
            for k, v in declared.items()
            if k in _OVERRIDABLE_FORM_FIELDS
        }
    if not entry_point:
        raise KeyError(
            f"task {task_dir!r} declares no entry point: add task.json "
            "with an \"entry_point\" field to the task directory"
        )
    form = {
        "task_id": task_dir,
        "title": spec.splitlines()[0].lstrip("# ").strip(),
        "requirements": spec,
        "entry_point": entry_point,
        "public_tests": public_tests,
        "hidden_tests_sha256": hashlib.sha256(hidden_tests.encode("utf-8")).hexdigest(),
        "runtime": {"language": "python", "version": "3.12", "timeout_s": 5, "memory_mb": 512},
        "submit_window_s": 3600,
        "verify_allowance_s": 600,
        "dispute_window_s": 900,
        "mock_price_usd": 10.0,
    }
    form.update(overrides)
    return {"form": form, "reference_code": reference, "hidden_tests_code": hidden_tests}
