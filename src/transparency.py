"""Verdict transparency log — design U1, built 2026-12-30.

The signature on a receipt proves the issuer issued *that receipt*.
It does not prove the issuer cannot later deny issuing it, or quietly
issue a different history. This module is the exposure layer the
design memo (docs/design-memo-2026-12-30.md §1) specified: every
issued receipt's METADATA is republished in a second, public,
append-only hash chain that anyone can re-walk offline.

Public entry fields — exactly these, nothing else:

    receipt_id, receipt_sha256,
    submission_sha256, public_tests_sha256, hidden_tests_sha256,
    verdict, issued_at
    (+ the chain links prev_hash / record_hash)

No code, no inputs beyond hashes, no identities, no order ids, no
test content. The SealLedger data terms apply: submissions under a
data-use opt-out are EXCLUDED — the builder takes a suppression list
(receipt ids and/or internal order ids, matched service-side before
anything is emitted; the ids themselves never appear in the output).
Nothing here is retroactive: the log contains only receipts the
builder is handed, and the suppression decision is the operator's,
made before publication.

The chain construction is the same one the service ledger and the
per-order event chains use (canonical JSON, sha256 of prev_hash +
body), so one verifier pattern checks all three.
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone

TRANSPARENCY_SCHEMA = "sealsmith-transparency/0.1"
_GENESIS = "0" * 64

# The complete set of keys a public entry may carry. Tests pin this.
PUBLIC_ENTRY_FIELDS = {
    "schema", "receipt_id", "receipt_sha256", "submission_sha256",
    "public_tests_sha256", "hidden_tests_sha256", "verdict",
    "issued_at", "prev_hash", "record_hash",
}


def _chain_hash(prev_hash: str, entry_body: dict) -> str:
    canonical = json.dumps(
        entry_body, sort_keys=True, separators=(",", ":"), ensure_ascii=True, default=str
    )
    return hashlib.sha256((prev_hash + canonical).encode("utf-8")).hexdigest()


def _iso(epoch: float) -> str:
    return datetime.fromtimestamp(float(epoch), tz=timezone.utc).isoformat().replace("+00:00", "Z")


def build_transparency_log(
    ledger_entries: list[dict],
    suppress: set[str] | None = None,
) -> list[dict]:
    """Build the public transparency entries from a service ledger
    (the in-memory list or an exported JSONL copy).

    A public entry is emitted for each `receipt_issued` ledger record,
    sourced from the verdict manifest recorded immediately before it
    for the same order. `suppress` holds receipt ids and/or order ids
    to exclude entirely (data-use opt-outs and the suppression list);
    suppressed receipts leave no trace in the output — not even a gap
    marker, because the public chain is built from what remains.
    """
    suppress = suppress or set()
    manifests: dict[str, dict] = {}
    public: list[dict] = []
    prev = _GENESIS
    for entry in ledger_entries:
        kind = entry.get("kind")
        if kind == "verdict_manifest":
            manifests[entry.get("order_id")] = entry.get("manifest") or {}
            continue
        if kind != "receipt_issued":
            continue
        order_id = entry.get("order_id")
        receipt_id = entry.get("receipt_id")
        if receipt_id in suppress or order_id in suppress:
            continue
        manifest = manifests.get(order_id)
        if manifest is None:
            raise ValueError(
                f"receipt {receipt_id} was issued with no preceding "
                "verdict manifest in the ledger — refusing to publish "
                "a transparency entry without its basis"
            )
        inputs = manifest.get("inputs_fixed") or {}
        body = {
            "schema": TRANSPARENCY_SCHEMA,
            "receipt_id": receipt_id,
            "receipt_sha256": entry.get("receipt_sha256"),
            "submission_sha256": inputs.get("submission_sha256"),
            "public_tests_sha256": inputs.get("public_tests_sha256"),
            "hidden_tests_sha256": inputs.get("hidden_tests_sha256"),
            "verdict": str(manifest.get("verdict", "")).upper(),
            "issued_at": _iso(entry.get("t", 0)),
            "prev_hash": prev,
        }
        body["record_hash"] = _chain_hash(prev, body)
        prev = body["record_hash"]
        public.append(body)
    return public


def verify_transparency_chain(entries: list[dict]) -> bool:
    """Re-walk a public transparency log and report whether every
    entry's hash link is intact and every entry carries only the
    public field set."""
    prev = _GENESIS
    for entry in entries:
        if set(entry.keys()) != PUBLIC_ENTRY_FIELDS:
            return False
        if entry.get("prev_hash") != prev:
            return False
        body = {k: v for k, v in entry.items() if k != "record_hash"}
        if _chain_hash(prev, body) != entry.get("record_hash"):
            return False
        prev = entry["record_hash"]
    return True


def chain_head(entries: list[dict]) -> str:
    """The current chain head — the single hash a publisher can post
    anywhere uneditable so a later rebuild of history is detectable."""
    return entries[-1]["record_hash"] if entries else _GENESIS


def find_entry(entries: list[dict], receipt_id: str) -> tuple[int, dict] | None:
    """Locate a receipt's public entry: (position, entry) or None.
    Position + the entry + a clean full-chain re-walk is the inclusion
    proof: the entry's record_hash is an input to every later link, so
    a chain whose head matches the published head cannot have quietly
    dropped or replaced it."""
    for i, entry in enumerate(entries):
        if entry.get("receipt_id") == receipt_id:
            return i, entry
    return None
