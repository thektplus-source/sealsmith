"""Mock order lifecycle state machine.

ALL money here is mock state. No real payment, escrow, or transfer exists
in this module — `escrow` / `pay` / `refund` only move numbers in memory.

State flow (from the spec):

    OPEN -> ACCEPTED -> ESCROWED -> SUBMITTED -> VERIFYING
    VERIFYING -> PROVISIONAL_PASS -> DISPUTE_WINDOW -> PAID
    VERIFYING -> PROVISIONAL_FAIL -> REFUNDED (after dispute window)
    DISPUTE_WINDOW -> DISPUTED -> (re-verify) -> DISPUTE_WINDOW | REFUNDED
    any non-final state -> (clock passes expiry) -> REFUNDED (reason=expired)
    OPEN | ACCEPTED -> CANCELLED   (only before escrow)

Hard rules enforced here:
  * After ESCROWED, the client cannot cancel unilaterally.
  * Payout happens at most once per order, however many times it is asked.
  * Payout is blocked while the dispute window is open or a dispute is live.
  * Expiry = escrow_time + submit_window + verify_allowance + dispute_window.
    Past expiry without a final PASS, the order refunds automatically and
    the deliverable stays sealed.
  * The per-order event record is hash-chained: every event links to the
    previous event's hash, so tampering with the record is detectable.
"""

from __future__ import annotations

import hashlib
import itertools
import json
import time


class OrderError(Exception):
    pass


class InvalidTransition(OrderError):
    pass


class OrderRejected(OrderError):
    pass


class Clock:
    """Injectable clock so tests and mock runs control time deterministically."""

    def __init__(self, start: float | None = None) -> None:
        self._t = time.time() if start is None else start

    def now(self) -> float:
        return self._t

    def advance(self, seconds: float) -> None:
        self._t += seconds


_FINAL_STATES = {"PAID", "REFUNDED", "CANCELLED", "REJECTED"}
_ids = itertools.count(1)


# -- per-order event hash chain -------------------------------------------
# Every event in an order's internal record carries prev_hash +
# record_hash (the same construction as the service ledger chain in
# verifier.py), so a later edit, deletion, or reordering of an order's
# events is detectable by re-walking the chain (verify_event_chain).
# The chain input is the canonical JSON of the event (including
# prev_hash, excluding record_hash itself).
_EVENT_GENESIS = "0" * 64


def _event_chain_hash(prev_hash: str, event_body: dict) -> str:
    canonical = json.dumps(
        event_body, sort_keys=True, separators=(",", ":"), ensure_ascii=True, default=str
    )
    return hashlib.sha256((prev_hash + canonical).encode("utf-8")).hexdigest()


def verify_event_chain(events: list[dict]) -> bool:
    """Re-walk a per-order event list and report whether every event's
    hash link is intact."""
    prev = _EVENT_GENESIS
    for event in events:
        if event.get("prev_hash") != prev:
            return False
        body = {k: v for k, v in event.items() if k != "record_hash"}
        if _event_chain_hash(prev, body) != event.get("record_hash"):
            return False
        prev = event["record_hash"]
    return True


class Order:
    def __init__(self, form: dict, clock: Clock) -> None:
        self.id = f"mock-order-{next(_ids):04d}"
        self.form = form
        self.clock = clock
        self.state = "OPEN"
        self.events: list[dict] = []          # append-only, hash-chained per-order record
        self.payout_count = 0                 # mock payouts actually executed
        self.refund_count = 0
        self.submission_count = 0             # deliveries submitted (oracle cap)
        self.verification_runs = 0            # verify + dispute re-runs (oracle cap)
        self.escrowed_amount = 0.0            # mock funds currently locked
        self.verdict: bool | None = None      # latest verification verdict
        self.verdict_detail: dict | None = None
        self.verdict_manifest: dict | None = None  # latest evidence manifest (service-side)
        self.receipt: dict | None = None  # latest signed submitter receipt (deliverable artifact)
        self.dispute: dict | None = None
        self.escrow_time: float | None = None
        self.expiry: float | None = None
        self.provisional_at: float | None = None
        self.deliverable_released = False
        self._log("created")

    # -- internal ---------------------------------------------------------
    def _log(self, kind: str, **data) -> None:
        """Append one event to this order's hash-chained internal record.
        This is the ONLY path that writes events, so the chain cannot be
        skipped."""
        event = {"t": self.clock.now(), "kind": kind, **data}
        prev = self.events[-1]["record_hash"] if self.events else _EVENT_GENESIS
        event["prev_hash"] = prev
        event["record_hash"] = _event_chain_hash(prev, event)
        self.events.append(event)

    def verify_events(self) -> bool:
        """True iff this order's internal event chain is intact."""
        return verify_event_chain(self.events)

    def _require(self, *states: str) -> None:
        if self.state not in states:
            raise InvalidTransition(f"{self.id}: cannot act from state {self.state} (need {'/'.join(states)})")

    # -- lifecycle --------------------------------------------------------
    def accept(self) -> None:
        self._require("OPEN")
        self.state = "ACCEPTED"
        self._log("accepted")

    def escrow(self) -> None:
        """Mock escrow: locks the mock amount. Sets the expiry horizon."""
        self._require("ACCEPTED")
        self.escrowed_amount = float(self.form["mock_price_usd"])
        self.escrow_time = self.clock.now()
        self.expiry = (
            self.escrow_time
            + float(self.form["submit_window_s"])
            + float(self.form["verify_allowance_s"])
            + float(self.form["dispute_window_s"])
        )
        self.state = "ESCROWED"
        self._log("escrowed", amount=self.escrowed_amount, expiry=self.expiry)

    def cancel(self, by: str) -> None:
        """Client cancellation is allowed only BEFORE escrow. After escrow
        a unilateral cancel is refused — this blocks last-minute free labour."""
        if self.state in ("OPEN", "ACCEPTED"):
            self.state = "CANCELLED"
            self._log("cancelled", by=by)
            return
        raise InvalidTransition(f"{self.id}: cancel refused in state {self.state}")

    def mark_submitted(self) -> None:
        self._require("ESCROWED")
        self.state = "SUBMITTED"
        self._log("submitted")

    def mark_verifying(self) -> None:
        self._require("SUBMITTED")
        self.state = "VERIFYING"
        self._log("verifying")

    def record_verdict(self, passed: bool, detail: dict) -> None:
        self._require("VERIFYING")
        self.verdict = passed
        self.verdict_detail = detail
        self.verdict_manifest = detail.get("manifest")
        self.provisional_at = self.clock.now()
        self.state = "PROVISIONAL_PASS" if passed else "PROVISIONAL_FAIL"
        self._log("verdict", passed=passed)

    def dispute_window_open(self) -> bool:
        if self.state not in ("PROVISIONAL_PASS", "PROVISIONAL_FAIL") or self.provisional_at is None:
            return False
        return self.clock.now() < self.provisional_at + float(self.form["dispute_window_s"])

    def file_dispute(self, by: str, grounds: str) -> None:
        """Disputes are accepted only inside the dispute window and only
        with concrete grounds pointing at the record."""
        if not self.dispute_window_open():
            raise InvalidTransition(f"{self.id}: dispute window is not open (state {self.state})")
        if not grounds or not grounds.strip():
            raise OrderError("dispute requires concrete grounds")
        self.dispute = {"by": by, "grounds": grounds, "at": self.clock.now()}
        self.state = "DISPUTED"
        self._log("disputed", by=by, grounds=grounds)

    def resolve_dispute_with_verdict(self, passed: bool, detail: dict) -> None:
        """Mock dispute resolution = deterministic re-verification.
        The re-run verdict replaces the provisional one; a fresh dispute
        window starts if it passes."""
        self._require("DISPUTED")
        self.verdict = passed
        self.verdict_detail = detail
        self.verdict_manifest = detail.get("manifest")
        self.provisional_at = self.clock.now()
        self.dispute = None
        self.state = "PROVISIONAL_PASS" if passed else "PROVISIONAL_FAIL"
        self._log("dispute_resolved", passed=passed)

    def pay(self) -> str:
        """Mock payout. Idempotent: a second call never pays twice."""
        if self.state == "PAID":
            self._log("pay_attempt_duplicate")
            return "already_paid"
        if self.state == "DISPUTED":
            raise InvalidTransition(f"{self.id}: payout frozen while dispute is open")
        if self.state != "PROVISIONAL_PASS":
            raise InvalidTransition(f"{self.id}: cannot pay from state {self.state}")
        if self.dispute_window_open():
            raise InvalidTransition(f"{self.id}: payout held during dispute window")
        self.payout_count += 1
        self.escrowed_amount = 0.0
        self.state = "PAID"
        self._log("paid", payout_count=self.payout_count)
        return "paid"

    def finalize_fail(self) -> str:
        """After the dispute window, a FAIL verdict refunds (mock)."""
        if self.state == "REFUNDED":
            return "already_refunded"
        self._require("PROVISIONAL_FAIL")
        if self.dispute_window_open():
            raise InvalidTransition(f"{self.id}: refund held during dispute window")
        return self._refund("verdict_fail")

    def _refund(self, reason: str) -> str:
        if self.escrowed_amount > 0:
            self.refund_count += 1
        self.escrowed_amount = 0.0
        self.state = "REFUNDED"
        self._log("refunded", reason=reason)
        return "refunded"

    def resubmit(self) -> None:
        """A failed order may be submitted again (bounded by the
        service-level submission cap): the provisional verdict is
        cleared and the order returns to SUBMITTED for a fresh run."""
        self._require("PROVISIONAL_FAIL")
        self.verdict = None
        self.verdict_detail = None
        self.verdict_manifest = None
        self.receipt = None
        self.provisional_at = None
        self.state = "SUBMITTED"
        self._log("resubmitted")

    def tick(self) -> None:
        """Time-driven transitions: expiry forces a refund so funds and
        deliverables never stay locked when the verifier or a party stalls."""
        if self.state in _FINAL_STATES or self.expiry is None:
            return
        if self.state == "DISPUTED":
            # A live dispute is settled by re-verification, not by the
            # clock: expiry must not refund out from under it.
            return
        if self.clock.now() > self.expiry and self.state != "PROVISIONAL_PASS":
            self._refund("expired")
        elif self.clock.now() > self.expiry and self.state == "PROVISIONAL_PASS" and not self.dispute_window_open():
            # A passed verdict whose dispute window already closed before
            # expiry still pays out via pay(); expiry alone does not refund it.
            pass
