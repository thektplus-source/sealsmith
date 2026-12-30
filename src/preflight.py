"""Environment preflight — fail loudly about the *environment*, never
let a missing prerequisite masquerade as a verdict.

Found the hard way (external evaluation, 2026-12-30): on a host without
bubblewrap, the sandbox cannot start, every run comes back "crashed",
and intake then reports "reference solution does not pass the public
tests" — the *reference solution* looks broken when in fact the host
simply cannot run the engine. An evaluator reads that as a broken
product, and worse, it is a false statement about the code.

So: before any sandbox execution, the service checks the environment
it actually needs (Python version, the sandbox binaries, and a live
bubblewrap probe). If anything is missing it raises
EnvironmentNotReady with a plain-language list of what is missing, why
it is needed, and how to fix it. An environment failure is NOT a
verdict, NOT an order rejection, and is never written to the ledger as
one — it is a refusal to start, stated as itself.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys

MIN_PYTHON = (3, 12)

# binary -> (why it is needed, how to fix on a Debian/Ubuntu host)
_BINARIES = {
    "bwrap": (
        "bubblewrap builds the isolated sandboxes the submission and the "
        "test collector run in; without it no code can be executed at all",
        "install bubblewrap (e.g. `apt install bubblewrap`)",
    ),
    "unshare": (
        "creates the network namespace that guarantees the sandbox has "
        "no network access",
        "install util-linux (e.g. `apt install util-linux`)",
    ),
    "setpriv": (
        "drops the sandbox to an unprivileged uid before any submitted "
        "code runs",
        "install util-linux (e.g. `apt install util-linux`)",
    ),
    "prlimit": (
        "applies the CPU / memory / process caps that bound a runaway "
        "submission",
        "install util-linux (e.g. `apt install util-linux`)",
    ),
}


class EnvironmentNotReady(Exception):
    """The host cannot run the verification engine. Carries the full
    problem list so the caller can show it verbatim."""

    def __init__(self, problems: list[dict]) -> None:
        self.problems = problems
        lines = ["Sealsmith cannot run on this host yet — environment check failed:"]
        for problem in problems:
            lines.append(f"  - {problem['check']}: {problem['detail']}")
            lines.append(f"    why: {problem['why']}")
            lines.append(f"    fix: {problem['fix']}")
        lines.append(
            "No verdict was issued and no order was rejected: the engine "
            "did not start. Fix the environment and retry."
        )
        super().__init__("\n".join(lines))


def _probe_sandbox() -> tuple[bool, str]:
    """Actually start a minimal bubblewrap sandbox the way the runner
    does (namespaces + proc + dev). A binary that exists but cannot
    create namespaces (no permission) is just as missing as no binary."""
    cmd = [
        "bwrap",
        "--unshare-pid", "--unshare-ipc", "--unshare-uts",
        "--hostname", "sealsmith-preflight",
        "--bind", "/", "/",
        "--proc", "/proc",
        "--dev", "/dev",
        "--remount-ro", "/",
        "--die-with-parent",
        "--", "/bin/true",
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, timeout=15)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return False, f"probe could not execute: {exc}"
    if proc.returncode != 0:
        tail = proc.stderr.decode("utf-8", "replace").strip().splitlines()
        detail = tail[-1] if tail else f"exit code {proc.returncode}"
        return False, f"probe sandbox failed to start: {detail}"
    return True, "minimal bubblewrap sandbox started and exited cleanly"


def check_environment() -> list[dict]:
    """Return the list of environment problems (empty = ready). Each
    problem states what was checked, what was found, why it matters,
    and how to fix it. Also reports non-blocking notes (e.g. seccomp)
    separately via check_notes()."""
    problems: list[dict] = []

    version = tuple(sys.version_info[:3])
    if version[:2] < MIN_PYTHON:
        problems.append({
            "check": "python_version",
            "detail": f"found Python {'.'.join(map(str, version))}, "
                      f"need >= {'.'.join(map(str, MIN_PYTHON))}",
            "why": "the engine is developed and measured on Python 3.12; "
                   "older interpreters are not a supported verdict environment",
            "fix": "run with Python 3.12 or newer",
        })

    missing = [name for name in _BINARIES if shutil.which(name) is None]
    for name in missing:
        why, fix = _BINARIES[name]
        problems.append({
            "check": f"binary:{name}",
            "detail": f"{name} not found on PATH",
            "why": why,
            "fix": fix,
        })

    # The live probe only makes sense when the binaries exist.
    if not missing:
        ok, detail = _probe_sandbox()
        if not ok:
            problems.append({
                "check": "sandbox_probe",
                "detail": detail,
                "why": "the runner isolates untrusted code with bubblewrap "
                       "namespaces; if a sandbox cannot start here, every "
                       "execution would come back 'crashed' and look like "
                       "a code failure",
                "fix": "run as root or with equivalent namespace "
                       "permissions (unprivileged user namespaces enabled), "
                       "and re-run this check on the target host",
            })
    return problems


def check_notes() -> list[str]:
    """Non-blocking observations: degradations the runner tolerates but
    an operator should know about."""
    notes = []
    if os.geteuid() != 0:
        notes.append(
            f"running as uid {os.geteuid()}, not root — supported only "
            "insofar as the sandbox probe passes on this host"
        )
    try:
        import ctypes

        ctypes.CDLL("libseccomp.so.2")
    except OSError:
        notes.append(
            "libseccomp not found — sandboxes run without the seccomp "
            "deny-list filter (all other isolation layers unchanged)"
        )
    return notes


def require_environment() -> None:
    """Raise EnvironmentNotReady unless the host can run the engine."""
    problems = check_environment()
    if problems:
        raise EnvironmentNotReady(problems)


def format_report() -> str:
    """Human-readable preflight report (used by scripts/check_env.py)."""
    problems = check_environment()
    lines = []
    version = ".".join(str(v) for v in sys.version_info[:3])
    lines.append(f"python: {version} (need >= {'.'.join(map(str, MIN_PYTHON))})")
    for name in _BINARIES:
        path = shutil.which(name)
        lines.append(f"{name}: {path if path else 'NOT FOUND'}")
    if problems:
        lines.append("")
        lines.append(str(EnvironmentNotReady(problems)))
    else:
        lines.append("sandbox probe: OK")
        lines.append("environment: READY")
    for note in check_notes():
        lines.append(f"note: {note}")
    return "\n".join(lines)
