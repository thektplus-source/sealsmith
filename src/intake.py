"""Self-service task packages — bring your own task, no code edits.

Until now the only way to run a task through the service was one of
the three bundled demos: their entry points were hardcoded in
src/taskdata.py (ENTRY_POINTS) and the fixture files were split
across tasks/ and demo_tasks/. A submitter with their own task had no
documented path in — the gap the 2026-12-30 hands-on review found.

A task package is ONE directory with five files:

    spec.md          the requirements (first line = the task title)
    public_tests.py  the tests the submitter may see
    hidden_tests.py  the grading suite (held service-side in
                     production; in a self-service run it lives in the
                     package and only its SHA-256 enters the order)
    reference.py     a solution that must pass the public tests —
                     intake refuses the order if it does not
    task.json        {"entry_point": "<function name>"} plus optional
                     overrides: title, runtime, submit_window_s,
                     verify_allowance_s, dispute_window_s,
                     mock_price_usd

load_task_package() validates the package and returns exactly the
{form, reference_code, hidden_tests_code} shape VerificationService
.create_order() already accepts, so a package runs through the same
fail-closed intake as a bundled task — including the rule that the
reference must pass the public tests before any order exists.

Package problems raise PackageError with a plain-language message
naming the file and the fix. A malformed package is a documentation
problem, never a verdict.
"""

from __future__ import annotations

import ast
import hashlib
import json
import os

REQUIRED_FILES = ("spec.md", "public_tests.py", "hidden_tests.py", "reference.py", "task.json")

_OVERRIDABLE_FORM_FIELDS = {
    "title", "runtime", "submit_window_s", "verify_allowance_s",
    "dispute_window_s", "mock_price_usd",
}

_DEFAULT_RUNTIME = {"language": "python", "version": "3.12", "timeout_s": 5, "memory_mb": 512}


class PackageError(Exception):
    """The task package is malformed. Raised before anything runs."""


def _read(package_dir: str, name: str) -> str:
    path = os.path.join(package_dir, name)
    if not os.path.isfile(path):
        raise PackageError(
            f"task package {package_dir!r} is missing {name} "
            f"(a package needs: {', '.join(REQUIRED_FILES)})"
        )
    with open(path, "r", encoding="utf-8") as fh:
        return fh.read()


def _defined_functions(code: str, filename: str) -> set[str]:
    try:
        tree = ast.parse(code, filename=filename)
    except SyntaxError as e:
        raise PackageError(f"{filename} does not parse as Python: {e}") from e
    return {
        node.name
        for node in tree.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
    }


def load_task_package(package_dir: str) -> dict:
    """Validate a task package directory and build the order inputs.

    Returns {"form": ..., "reference_code": ..., "hidden_tests_code": ...}
    — the same shape as taskdata.load_task(), ready for
    VerificationService.create_order()."""
    if not os.path.isdir(package_dir):
        raise PackageError(f"task package directory not found: {package_dir!r}")

    spec = _read(package_dir, "spec.md")
    public_tests = _read(package_dir, "public_tests.py")
    hidden_tests = _read(package_dir, "hidden_tests.py")
    reference = _read(package_dir, "reference.py")
    task_json_raw = _read(package_dir, "task.json")

    try:
        declared = json.loads(task_json_raw)
    except json.JSONDecodeError as e:
        raise PackageError(f"task.json is not valid JSON: {e}") from e
    if not isinstance(declared, dict):
        raise PackageError("task.json must be a JSON object, e.g. {\"entry_point\": \"my_function\"}")

    entry_point = declared.get("entry_point")
    if not isinstance(entry_point, str) or not entry_point.isidentifier():
        raise PackageError(
            "task.json must declare \"entry_point\": the name of the "
            "function the submission must implement (a single Python "
            f"identifier), got {entry_point!r}"
        )

    # The entry point must exist in the reference solution — if the
    # reference does not define it, no submission can be graded against
    # this package, and the package (not a submitter) is at fault.
    defined = _defined_functions(reference, "reference.py")
    if entry_point not in defined:
        raise PackageError(
            f"reference.py does not define a top-level function named "
            f"{entry_point!r} (it defines: {sorted(defined) or 'none'}). "
            "Fix task.json's entry_point or add the function to reference.py."
        )
    # The suites must at least parse; a suite that cannot be imported
    # would otherwise surface later as a crashed run.
    _defined_functions(public_tests, "public_tests.py")
    _defined_functions(hidden_tests, "hidden_tests.py")

    if not spec.strip():
        raise PackageError("spec.md is empty — the requirements are the task")

    task_id = os.path.basename(os.path.abspath(package_dir))
    form = {
        "task_id": task_id,
        "title": spec.splitlines()[0].lstrip("# ").strip(),
        "requirements": spec,
        "entry_point": entry_point,
        "public_tests": public_tests,
        "hidden_tests_sha256": hashlib.sha256(hidden_tests.encode("utf-8")).hexdigest(),
        "runtime": dict(_DEFAULT_RUNTIME),
        "submit_window_s": 3600,
        "verify_allowance_s": 600,
        "dispute_window_s": 900,
        "mock_price_usd": 10.0,
    }
    for key in _OVERRIDABLE_FORM_FIELDS:
        if key in declared:
            form[key] = declared[key]
    return {"form": form, "reference_code": reference, "hidden_tests_code": hidden_tests}
