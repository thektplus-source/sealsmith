"""Verification service — glues orders, the vault, and the isolated runner.

Judgement is DETERMINISTIC ONLY: pass/fail comes from test results produced
by the isolated runner. No language model participates in any verdict.

Mock stage: all money movement is the in-memory state machine in orders.py.
This service never touches a real payment or escrow.
"""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
from datetime import datetime, timezone

from . import preflight, runner, signing
from .manifest import build_verdict_manifest
from .orders import Clock, InvalidTransition, Order, OrderRejected
from .receipt import build_receipt, receipt_sha256
from .vault import Vault

_REQUIRED_FORM_FIELDS = {
    "task_id", "title", "requirements", "entry_point", "public_tests",
    "hidden_tests_sha256", "runtime", "submit_window_s",
    "verify_allowance_s", "dispute_window_s", "mock_price_usd",
}


class ServiceHalted(Exception):
    """Simulates a stalled verifier (launch test 6)."""


class TestSetIntegrityError(Exception):
    """The test set about to be executed no longer matches the digests
    pinned at intake. Raised BEFORE any run: no verdict is issued, and
    the refusal itself is written to the ledger (fail-closed)."""


class HoldActive(Exception):
    """An external watchdog hold flag is set: new verdicts are refused
    until a human clears the flag. The service can only read the flag;
    it cannot set or clear it."""


# -- ledger hash chain ---------------------------------------------------
# Every ledger entry carries prev_hash + record_hash, so any later edit,
# deletion, or reordering of the verdict record is detectable by
# re-walking the chain (see verify_ledger_chain). The chain input is the
# canonical JSON of the entry (including prev_hash, excluding
# record_hash itself).
_LEDGER_GENESIS = "0" * 64


def _chain_hash(prev_hash: str, entry_body: dict) -> str:
    canonical = json.dumps(
        entry_body, sort_keys=True, separators=(",", ":"), ensure_ascii=True, default=str
    )
    return hashlib.sha256((prev_hash + canonical).encode("utf-8")).hexdigest()


def verify_ledger_chain(entries: list[dict]) -> bool:
    """Re-walk a ledger (or an exported copy of one) and report whether
    every entry's hash link is intact."""
    prev = _LEDGER_GENESIS
    for entry in entries:
        if entry.get("prev_hash") != prev:
            return False
        body = {k: v for k, v in entry.items() if k != "record_hash"}
        if _chain_hash(prev, body) != entry.get("record_hash"):
            return False
        prev = entry["record_hash"]
    return True


# Oracle-defence caps: every verification run reveals
# per-test pass/fail, which is an oracle channel against the hidden tests.
# The number of runs per order is therefore hard-capped; feedback itself
# is masked to {id, status} pairs by the runner (no expected values, no
# tracebacks).
MAX_VERIFICATION_RUNS = 3
MAX_SUBMISSIONS = 3


class VerificationService:
    def __init__(
        self,
        clock: Clock | None = None,
        verifier_down: bool = False,
        hold_flag_path: str | None = None,
        ledger_export_path: str | None = None,
        signer: signing.Keypair | None = None,
        environment_check: bool = True,
    ) -> None:
        self.clock = clock or Clock()
        self.verifier_down = verifier_down
        self.hold_flag_path = hold_flag_path
        self.ledger_export_path = ledger_export_path
        # Issuer signing key (service-side custody; the private key
        # never ships in this repository). Without a signer, verdicts
        # still work but no signed receipt is issued.
        self.signer = signer
        # Environment preflight gate: before the first sandbox
        # execution, prove the host can actually run the engine, so a
        # missing prerequisite is reported as an environment problem —
        # never as a failed reference solution or a failed verdict.
        self.environment_check = environment_check
        self._environment_checked = False
        self.orders: dict[str, Order] = {}
        self._hidden_tests: dict[str, str] = {}   # service-side only, never leaves
        self._pinned_tests: dict[str, dict[str, str]] = {}  # intake-pinned test digests
        self._vault = Vault()
        self.ledger: list[dict] = []              # append-only, hash-chained record

    # -- environment gate ---------------------------------------------------
    def _require_environment(self) -> None:
        """Run the preflight once per service instance, before the
        first sandbox execution. Raises preflight.EnvironmentNotReady
        — an environment refusal, recorded nowhere as a verdict or an
        order rejection — when the host cannot run the engine."""
        if self.environment_check and not self._environment_checked:
            preflight.require_environment()
            self._environment_checked = True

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
        self._require_environment()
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
        # Pin the test-set digests service-side at intake. At verdict
        # time the executed code is re-hashed and compared against
        # these pins; any drift refuses the verdict (fail-closed).
        self._pinned_tests[order.id] = {
            "public_tests_sha256": hashlib.sha256(
                form["public_tests"].encode("utf-8")
            ).hexdigest(),
            "hidden_tests_sha256": digest,
        }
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
    def _append_ledger(self, entry: dict) -> None:
        """Append one entry to the hash-chained ledger. This is the ONLY
        path that writes ledger entries, so the chain cannot be skipped."""
        prev = self.ledger[-1]["record_hash"] if self.ledger else _LEDGER_GENESIS
        entry = dict(entry)
        entry["prev_hash"] = prev
        entry["record_hash"] = _chain_hash(prev, entry)
        self.ledger.append(entry)
        self._export_ledger()

    def _export_ledger(self, path: str | None = None) -> None:
        """Rewrite the exported ledger snapshot (JSONL, one entry per
        line) atomically. When an export path is configured this runs on
        EVERY ledger append, so an external reader (the watchdog) always
        sees the current chain as part of normal operation — there is no
        manual export step to forget. The write is tmp-file + rename in
        the same directory, so a reader never sees a partial snapshot.
        A failed export raises: a silently stale snapshot is exactly the
        failure this wiring exists to remove."""
        target = path or self.ledger_export_path
        if not target:
            return
        directory = os.path.dirname(os.path.abspath(target))
        os.makedirs(directory, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=directory, prefix=".ledger-export-", suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                for entry in self.ledger:
                    fh.write(json.dumps(entry, sort_keys=True, ensure_ascii=False) + "\n")
            os.replace(tmp, target)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise

    def export_ledger(self, path: str | None = None) -> str:
        """Write the current ledger snapshot to `path` (or the configured
        export path) and return the path written."""
        target = path or self.ledger_export_path
        if not target:
            raise ValueError("no ledger export path configured")
        self._export_ledger(target)
        return target

    def _record(self, order: Order, kind: str) -> None:
        self._append_ledger({"order_id": order.id, "t": self.clock.now(), "kind": kind})

    # -- verdict gates ------------------------------------------------------
    def _check_hold(self, order: Order) -> None:
        """Watchdog hold gate. The flag file belongs to the watchdog;
        the service only reads it. An unreadable flag fails closed."""
        if not self.hold_flag_path or not os.path.exists(self.hold_flag_path):
            return
        try:
            with open(self.hold_flag_path, "r", encoding="utf-8") as fh:
                flag = json.load(fh)
            active = bool(flag.get("active"))
            reason = str(flag.get("reason", "watchdog hold"))
        except (OSError, ValueError):
            active, reason = True, "watchdog hold flag unreadable — failing closed"
        if active:
            self._append_ledger(
                {
                    "order_id": order.id,
                    "t": self.clock.now(),
                    "kind": "verdict_refused",
                    "reason": "watchdog_hold",
                    "detail": reason,
                }
            )
            raise HoldActive(f"{order.id}: verdict refused — {reason}")

    def _checked_test_codes(self, order: Order) -> tuple[list[str], dict[str, str]]:
        """Re-hash the exact test code about to be executed and compare
        it with the digests pinned at intake. Any drift refuses the
        verdict BEFORE a run is consumed or a state transition happens,
        and the refusal is recorded in the ledger."""
        public_code = order.form["public_tests"]
        hidden_code = self._hidden_tests[order.id]
        executed = {
            "public_tests_sha256": hashlib.sha256(public_code.encode("utf-8")).hexdigest(),
            "hidden_tests_sha256": hashlib.sha256(hidden_code.encode("utf-8")).hexdigest(),
        }
        pinned = self._pinned_tests.get(order.id)
        if pinned is None or executed != pinned:
            self._append_ledger(
                {
                    "order_id": order.id,
                    "t": self.clock.now(),
                    "kind": "verdict_refused",
                    "reason": "test_set_integrity",
                    "pinned": pinned,
                    "executed": executed,
                }
            )
            raise TestSetIntegrityError(
                f"{order.id}: executed test set does not match the intake pin — "
                "verdict refused"
            )
        return [public_code, hidden_code], executed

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

    def _run_checked(
        self,
        order: Order,
        code: str,
        test_codes: list[str],
        executed: dict[str, str],
    ) -> tuple[bool, dict]:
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
            public_tests_code=test_codes[0],
            hidden_tests_sha256=executed["hidden_tests_sha256"],
            test_set_integrity={"checked_at_verdict": True, **executed},
            first=first,
            second=second,
            verification_runs_used=order.verification_runs,
            verification_runs_cap=MAX_VERIFICATION_RUNS,
        )
        return passed, detail

    def _record_manifest(self, order: Order, detail: dict) -> dict | None:
        """The evidence manifest joins the append-only ledger, service-side
        only. It carries hashes and coverage, never test content.
        Returns the ledger entry written (the receipt links to it)."""
        manifest = detail.get("manifest")
        if manifest is not None:
            self._append_ledger(
                {
                    "order_id": order.id,
                    "t": self.clock.now(),
                    "kind": "verdict_manifest",
                    "manifest": manifest,
                }
            )
            return self.ledger[-1]
        return None

    def _issue_receipt(self, order: Order, detail: dict, manifest_entry: dict | None) -> None:
        """Issue the signed submitter receipt for the verdict just
        recorded (README §7). The receipt is the deliverable artifact:
        it goes to the submitter and can be verified offline against
        the published issuer key. Its issuance is itself recorded in
        the ledger (receipt id + hash — the receipt body travels with
        the submitter, not in the service record). Without a configured
        signing key no receipt is issued."""
        if self.signer is None:
            return
        manifest = detail.get("manifest")
        if manifest is None:
            return
        issued_at = datetime.fromtimestamp(
            self.clock.now(), tz=timezone.utc
        ).isoformat().replace("+00:00", "Z")
        receipt = build_receipt(
            manifest=manifest,
            per_test=detail.get("per_test", []),
            issued_at=issued_at,
            signer=self.signer,
            ledger_entry=manifest_entry,
            opt_out=getattr(order, "opt_out", None),
        )
        order.receipt = receipt
        self._append_ledger(
            {
                "order_id": order.id,
                "t": self.clock.now(),
                "kind": "receipt_issued",
                "receipt_id": receipt["receipt_id"],
                "receipt_sha256": receipt_sha256(receipt),
            }
        )

    def supplier_receipt(self, order: Order) -> dict:
        """The signed receipt for the order's latest verdict — the
        artifact the submitter hands to third parties. Raises when no
        receipt exists (e.g. no signing key configured)."""
        if order.receipt is None:
            raise ValueError(
                f"{order.id}: no receipt issued (verdict pending, or no "
                "issuer signing key configured on the service)"
            )
        return order.receipt

    def verify(self, order: Order) -> bool:
        if self.verifier_down:
            raise ServiceHalted("verifier is down (simulated)")
        self._require_environment()
        self._check_hold(order)
        test_codes, executed = self._checked_test_codes(order)
        order.mark_verifying()
        code = self._vault.open_for_service(order.id).decode("utf-8")
        passed, result = self._run_checked(order, code, test_codes, executed)
        order.record_verdict(passed, result)
        self._record(order, "verdict_pass" if passed else "verdict_fail")
        manifest_entry = self._record_manifest(order, result)
        self._issue_receipt(order, result, manifest_entry)
        return passed

    def file_dispute(self, order: Order, by: str, grounds: str) -> None:
        order.file_dispute(by, grounds)
        self._record(order, "disputed")

    def resolve_dispute(self, order: Order) -> bool:
        """Deterministic re-verification decides the dispute. Counts
        toward the per-order verification-run cap (oracle defence)."""
        order._require("DISPUTED")
        self._require_environment()
        self._check_hold(order)
        test_codes, executed = self._checked_test_codes(order)
        code = self._vault.open_for_service(order.id).decode("utf-8")
        passed, result = self._run_checked(order, code, test_codes, executed)
        order.resolve_dispute_with_verdict(passed, result)
        self._record(order, "dispute_resolved")
        manifest_entry = self._record_manifest(order, result)
        self._issue_receipt(order, result, manifest_entry)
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
