"""Verdict evidence manifest.

Design principle: a verdict that moves money must travel with an
auditable evidence record —
what was tested, against which fixed inputs, how the runs agreed, what
was NOT covered, and the known limits of the method. The manifest is
service-side only: it never enters the supplier view, and it contains
hashes of the test suites, never their content.

The feedback channel to the submitter stays masked ({id, status} only);
this manifest is the service's own audit trail, kept in the ledger and
on the order.
"""

from __future__ import annotations

import hashlib
import platform
import sys

MANIFEST_SCHEMA = "sealsmith.verdict-manifest/1"

# Stated plainly on every manifest so a reader never over-trusts a verdict.
LIMITATIONS = [
    "call contract is JSON values only; object identity does not cross the sandbox boundary",
    "feedback to the submitter is masked to {id, status}; expected values and tracebacks are never released",
    "determinism is checked by executing the runner twice and comparing per-test status",
    "sandbox shares the host kernel (bubblewrap namespaces, not a microVM); no seccomp filter yet",
    "verdict covers only the submitted entry point against the fixed public+hidden suites; nothing else was tested",
    "per-test ids include test names; hidden-suite test names are treated as non-secret, expected values are never released",
    "test discovery covers direct unittest.TestCase subclasses; suites built on inheritance or load_tests fail closed as crashed",
]


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _run_summary(result: dict) -> dict:
    return {
        "status": result.get("status"),
        "tests_run": result.get("tests_run", 0),
        "passed": result.get("passed", 0),
        "failed": result.get("failed", 0),
        "errors": result.get("errors", 0),
        "import_error": bool(result.get("import_error")),
        "wall_s": round(float(result.get("wall_s", 0.0)), 3),
    }


def build_verdict_manifest(
    *,
    order_id: str,
    task_id: str,
    verdict: bool,
    run_index: int,
    submission_code: str,
    public_tests_code: str,
    hidden_tests_sha256: str,
    first: dict,
    second: dict,
    verification_runs_used: int,
    verification_runs_cap: int,
    test_set_integrity: dict | None = None,
) -> dict:
    """Assemble the evidence record for one verification (which itself is
    two runner executions). `first`/`second` are the raw runner results."""
    map_first = {t["id"]: t["status"] for t in first.get("per_test", [])}
    map_second = {t["id"]: t["status"] for t in second.get("per_test", [])}
    runs_agreed = (
        map_first == map_second
        and first.get("status") == second.get("status")
        and first.get("tests_run") == second.get("tests_run")
        and first.get("failed") == second.get("failed")
        and first.get("errors") == second.get("errors")
    )
    return {
        "schema": MANIFEST_SCHEMA,
        "environment": {
            # There is no container image in this design: runs execute in
            # bubblewrap sandboxes on the host. So instead of an image
            # digest, the record carries the runtime fingerprint of the
            # environment the runs actually executed in — a rebuild or a
            # different host shows up here, never silently.
            "sandbox": "bubblewrap (host kernel, no container image)",
            "image_digest": None,
            "platform": platform.platform(),
            "python_implementation": platform.python_implementation(),
            "python_version": ".".join(str(v) for v in sys.version_info[:3]),
        },
        "order_id": order_id,
        "task_id": task_id,
        "verdict": "pass" if verdict else "fail",
        "run_index": run_index,
        "inputs_fixed": {
            "submission_sha256": _sha256(submission_code),
            "public_tests_sha256": _sha256(public_tests_code),
            "hidden_tests_sha256": hidden_tests_sha256,
            # Digests of the test code as executed, re-hashed at verdict
            # time and checked against the intake pin before the run.
            "test_set_integrity": test_set_integrity,
        },
        "runs": [_run_summary(first), _run_summary(second)],
        "determinism": {
            "executions": 2,
            "runs_agreed": runs_agreed,
            "nondeterministic": not runs_agreed,
        },
        "coverage": {
            "test_files": 2,  # the fixed public suite + the fixed hidden suite
            "tests_run": first.get("tests_run", 0),
            "untested": "everything outside the submitted entry point and the two fixed suites",
        },
        "oracle_caps": {
            "verification_runs_used": verification_runs_used,
            "verification_runs_cap": verification_runs_cap,
        },
        "limitations": list(LIMITATIONS),
    }
