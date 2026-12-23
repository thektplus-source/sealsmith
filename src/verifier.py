"""Verification service — glues orders, the vault, and the isolated runner.

Judgement is DETERMINISTIC ONLY: pass/fail comes from test results produced
by the isolated runner. No language model participates in any verdict.

Mock stage: all money movement is the in-memory state machine in orders.py.
This service never touches a real payment or escrow.
"""

from __future__ import annotations

import hashlib

from . import runner
from .manifest import build_verdict_manifest
from .orders import Clock, InvalidTransition, Order, OrderRejected
from .vault import Vault

_REQUIRED_FORM_FIELDS = {
    "task_id", "title", "requirements", "entry_point", "public_tests",
    "hidden_tests_sha256", "runtime", "submit_window_s",
    "verify_allowance_s", "dispute_window_s", "mock_price_usd",
}


class ServiceHalted(Exception):
    """Simulates a stalled verifier (launch test 6)."""


# Oracle-defence caps: every verification run reveals
# per-test pass/fail, which is an oracle channel against the hidden tests.
# The number of runs per order is therefore hard-capped; feedback itself
# is masked to {id, status} pairs by the runner (no expected values, no
# tracebacks).
MAX_VERIFICATION_RUNS = 3
MAX_SUBMISSIONS = 3


class VerificationService:
    def __init__(self, clock: Clock | None = None, verifier_down: bool = False) -> None:
        self.clock = clock or Clock()
        self.verifier_down = verifier_down
        self.orders: dict[str, Order] = {}
        self._hidden_tests: dict[str, str] = {}   # service-side only, never leaves
        self._vault = Vault()
        self.ledger: list[dict] = []              # append-only global record

    # -- intake -----------------------------------------------------------
    def _validate_form(self, form: dict) -> None:
        """Presence check PLUS contradiction check: a self-contradictory
        basis must be refused at intake, fail-closed — never repaired
        silently and never discovered mid-flight."""
        missing = _REQUIRED_FORM_FIELDS - set(form)
        if missing:
            raise OrderRejected(f"order form missing fields: {sorted(missing)}")
        runtime = form["runtime"]
        for key in ("language", "version", "timeout_s", "memory_mb"):
            if key not in runtime:
                raise OrderRejected(f"runtime missing field: {key}")

        digest = form["hidden_tests_sha256"]
        if (
            not isinstance(digest, str)
            or len(digest) != 64
            or any(c not in "0123456789abcdef" for c in digest)
        ):
            raise OrderRejected("hidden_tests_sha256 is not a sha256 hex digest")

        def _positive_number(key: str) -> float:
            value = form[key]
            if not isinstance(value, (int, float)) or isinstance(value, bool) or value <= 0:
                raise OrderRejected(f"{key} must be a positive number, got {value!r}")
            return float(value)

        # Every window feeds the expiry horizon; a zero/negative window
        # would make the order expire before it can be fulfilled.
        _positive_number("submit_window_s")
        _positive_number("verify_allowance_s")
        _positive_number("dispute_window_s")
        for key in ("timeout_s", "memory_mb"):
            value = runtime[key]
            if not isinstance(value, (int, float)) or isinstance(value, bool) or value <= 0:
                raise OrderRejected(f"runtime.{key} must be a positive number, got {value!r}")
        price = form["mock_price_usd"]
        if not isinstance(price, (int, float)) or isinstance(price, bool) or price < 0:
            raise OrderRejected(f"mock_price_usd must be a non-negative number, got {price!r}")

    def create_order(self, form: dict, reference_code: str, hidden_tests_code: str) -> Order:
        """Intake gate: the hidden-tests hash must match what the service
        received out-of-band, and the reference solution MUST pass the
        public tests in the sandbox — an order nobody can pass is refused."""
        self._validate_form(form)
        digest = hashlib.sha256(hidden_tests_code.encode("utf-8")).hexdigest()
        if digest != form["hidden_tests_sha256"]:
            raise OrderRejected("hidden tests hash mismatch — order basis is not fixed")

        result = runner.run_tests(
            reference_code,
            [form["public_tests"]],
            timeout_s=float(form["runtime"]["timeout_s"]) + 5.0,
            memory_mb=int(form["runtime"]["memory_mb"]),
        )
        if (
            result["status"] != "completed"
            or result["import_error"]
            or result["tests_run"] == 0
            or result["failed"] or result["errors"]
        ):
            raise OrderRejected(
                "reference solution does not pass the public tests — order refused "
                f"(detail: status={result['status']}, run={result['tests_run']}, "
                f"failed={result['failed']}, errors={result['errors']})"
            )

        order = Order(form, self.clock)
        self.orders[order.id] = order
        self._hidden_tests[order.id] = hidden_tests_code
        self._record(order, "order_created")
        return order

    def supplier_view(self, order: Order) -> dict:
        """Everything a supplier may see. Hidden tests and their content
        are absent by construction."""
        form = order.form
        return {
            "order_id": order.id,
            "task_id": form["task_id"],
            "title": form["title"],
            "requirements": form["requirements"],
            "entry_point": form["entry_point"],
            "public_tests": form["public_tests"],
            "runtime": form["runtime"],
            "state": order.state,
        }

    # -- lifecycle ----------------------------------------------------------
    def _record(self, order: Order, kind: str) -> None:
        self.ledger.append({"order_id": order.id, "t": self.clock.now(), "kind": kind})

    def accept(self, order: Order) -> None:
        order.accept()
        self._record(order, "accepted")

    def escrow(self, order: Order) -> None:
        order.escrow()
        self._record(order, "escrowed")

    def cancel(self, order: Order, by: str = "client") -> None:
        order.cancel(by)
        self._record(order, "cancelled")

    def submit(self, order: Order, code: str) -> None:
        if order.submission_count >= MAX_SUBMISSIONS:
            raise InvalidTransition(
                f"{order.id}: submission cap ({MAX_SUBMISSIONS}) reached"
            )
        if order.state == "PROVISIONAL_FAIL":
            order.resubmit()
        else:
            order.mark_submitted()
        self._vault.seal(order.id, code.encode("utf-8"))
        order.submission_count += 1
        self._record(order, "submitted")

    def supplier_feedback(self, order: Order) -> dict:
        """Masked feedback for the submitter: the verdict plus per-test
        {id, status} pairs — never expected values, tracebacks, or
        captured output (see the runner's masking contract)."""
        detail = order.verdict_detail or {}
        return {
            "order_id": order.id,
            "state": order.state,
            "verdict": None if order.verdict is None else ("pass" if order.verdict else "fail"),
            "per_test": [
                {"id": t["id"], "status": t["status"]}
                for t in detail.get("per_test", [])
            ],
        }

    def _run_checked(self, order: Order, code: str) -> tuple[bool, dict]:
        """One verification run = the isolated runner executed TWICE.

        Flakiness defence: if the two executions disagree on any
        per-test status (nondeterministic submission — random/time/hash
        dependent), the verdict is FAIL with nondeterministic=True,
        however good either single run looked."""
        if order.verification_runs >= MAX_VERIFICATION_RUNS:
            raise InvalidTransition(
                f"{order.id}: verification-run cap ({MAX_VERIFICATION_RUNS}) reached"
            )
        order.verification_runs += 1
        test_codes = [order.form["public_tests"], self._hidden_tests[order.id]]
        kwargs = dict(
            timeout_s=float(order.form["runtime"]["timeout_s"]) + 5.0,
            memory_mb=int(order.form["runtime"]["memory_mb"]),
        )
        first = runner.run_tests(code, test_codes, **kwargs)
        second = runner.run_tests(code, test_codes, **kwargs)
        map_first = {t["id"]: t["status"] for t in first["per_test"]}
        map_second = {t["id"]: t["status"] for t in second["per_test"]}
        nondeterministic = (
            map_first != map_second
            or first["status"] != second["status"]
            or first["tests_run"] != second["tests_run"]
            or first["failed"] != second["failed"]
            or first["errors"] != second["errors"]
        )
        passed = (
            not nondeterministic
            and first["status"] == "completed"
            and not first["import_error"]
            and first["tests_run"] > 0
            and first["failed"] == 0
            and first["errors"] == 0
        )
        detail = dict(first)
        detail["wall_s"] = first["wall_s"] + second["wall_s"]
        detail["runs"] = 2
        detail["nondeterministic"] = nondeterministic
        detail["manifest"] = build_verdict_manifest(
            order_id=order.id,
            task_id=order.form["task_id"],
            verdict=passed,
            run_index=order.verification_runs,
            submission_code=code,
            public_tests_code=order.form["public_tests"],
            hidden_tests_sha256=order.form["hidden_tests_sha256"],
            first=first,
            second=second,
            verification_runs_used=order.verification_runs,
            verification_runs_cap=MAX_VERIFICATION_RUNS,
        )
        return passed, detail

    def _record_manifest(self, order: Order, detail: dict) -> None:
        """The evidence manifest joins the append-only ledger, service-side
        only. It carries hashes and coverage, never test content."""
        manifest = detail.get("manifest")
        if manifest is not None:
            self.ledger.append(
                {
                    "order_id": order.id,
                    "t": self.clock.now(),
                    "kind": "verdict_manifest",
                    "manifest": manifest,
                }
            )

    def verify(self, order: Order) -> bool:
        if self.verifier_down:
            raise ServiceHalted("verifier is down (simulated)")
        order.mark_verifying()
        code = self._vault.open_for_service(order.id).decode("utf-8")
        passed, result = self._run_checked(order, code)
        order.record_verdict(passed, result)
        self._record(order, "verdict_pass" if passed else "verdict_fail")
        self._record_manifest(order, result)
        return passed

    def file_dispute(self, order: Order, by: str, grounds: str) -> None:
        order.file_dispute(by, grounds)
        self._record(order, "disputed")

    def resolve_dispute(self, order: Order) -> bool:
        """Deterministic re-verification decides the dispute. Counts
        toward the per-order verification-run cap (oracle defence)."""
        order._require("DISPUTED")
        code = self._vault.open_for_service(order.id).decode("utf-8")
        passed, result = self._run_checked(order, code)
        order.resolve_dispute_with_verdict(passed, result)
        self._record(order, "dispute_resolved")
        self._record_manifest(order, result)
        return passed

    def pay(self, order: Order) -> str:
        outcome = order.pay()
        if outcome == "paid":
            self._record(order, "paid")
        return outcome

    def finalize_fail(self, order: Order) -> str:
        outcome = order.finalize_fail()
        if outcome == "refunded":
            self._vault.destroy_key(order.id)
            self._record(order, "refunded")
        return outcome

    def read_deliverable(self, order: Order, actor: str) -> str:
        """The deliverable is readable only after PAID, only by the client.
        FAIL / REFUNDED / in-flight states raise PermissionError."""
        if order.state != "PAID":
            raise PermissionError(
                f"deliverable is sealed while order is {order.state}"
            )
        if actor != "client":
            raise PermissionError("only the client may open a paid deliverable")
        code = self._vault.release_to_client(order.id).decode("utf-8")
        order.deliverable_released = True
        self._record(order, "deliverable_released")
        return code

    def tick(self) -> None:
        for order in self.orders.values():
            before = order.state
            order.tick()
            if before != order.state and order.state == "REFUNDED":
                self._vault.destroy_key(order.id)
                self._record(order, "refunded_expired")
