"""Submitter receipt — the deliverable evidence artifact of a verdict.

README §7 has promised since 2026-12-26 that every verdict issues the
submitter a machine-readable receipt (format `sealsmith-receipt/0.1`).
Until now that promise existed only in prose: the public tree contained
the service-side manifest and the masked {id, status} feedback, but no
receipt — nothing a submitter could hand to a third party. This module
is the missing code.

A receipt is built from the verdict manifest (fixed-input hashes, both
run summaries, determinism, coverage) plus the per-layer case counts,
and it is SIGNED by the issuer (see src/signing.py). It carries:

  * the suite hashes and per-layer (public / hidden) case counts,
  * the checks that were NOT run (the negative space, stated plainly),
  * any data-use opt-out in effect,
  * the hash of the service-side manifest and the hash-chain link of
    the ledger entry that records it — so the receipt can be tied back
    to the issuer's append-only record,
  * the issuer signature a third party verifies offline with the
    published public key (scripts/verify_receipt.py).

The receipt never contains test content, expected values, or the
submission itself — hashes only, exactly like the manifest.
"""

from __future__ import annotations

import hashlib
import json

from . import signing

RECEIPT_SCHEMA = "sealsmith-receipt/0.1"
ISSUER = "Sealsmith / The KT Solution"


def canonical_bytes(obj) -> bytes:
    """The one canonical JSON form used for every hash and signature in
    this codebase (same construction as the ledger/event chains)."""
    return json.dumps(
        obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True, default=str
    ).encode("utf-8")


def _layer_counts(per_test: list[dict]) -> dict:
    """Per-layer case counts from the runner's per-test records. Test
    ids are namespaced by suite position: tests_0.* is the public
    suite, tests_1.* the hidden suite."""
    layers: dict[str, dict] = {}
    names = {0: "public", 1: "hidden"}
    for record in per_test:
        test_id = str(record.get("id", ""))
        layer = None
        if test_id.startswith("tests_"):
            try:
                layer = names.get(int(test_id.split(".", 1)[0].split("_", 1)[1]))
            except (ValueError, IndexError):
                layer = None
        if layer is None:
            layer = "other"
        bucket = layers.setdefault(
            layer, {"cases": 0, "passed": 0, "failed": 0, "errors": 0}
        )
        bucket["cases"] += 1
        status = record.get("status")
        if status == "pass":
            bucket["passed"] += 1
        elif status == "fail":
            bucket["failed"] += 1
        elif status == "error":
            bucket["errors"] += 1
    return layers


def build_receipt(
    *,
    manifest: dict,
    per_test: list[dict],
    issued_at: str,
    signer,
    ledger_entry: dict | None = None,
    opt_out: str | None = None,
) -> dict:
    """Assemble and sign a receipt for one verdict. `signer` is a
    signing.Keypair (service-side only). `ledger_entry` is the ledger
    record that carries this manifest; its hashes link the receipt
    into the append-only chain."""
    layers = _layer_counts(per_test)
    total_cases = sum(bucket["cases"] for bucket in layers.values())
    manifest_sha256 = hashlib.sha256(canonical_bytes(manifest)).hexdigest()
    receipt_id = "sr_" + hashlib.sha256(
        f"{manifest['order_id']}:{manifest['run_index']}:{manifest_sha256}".encode("utf-8")
    ).hexdigest()[:20]

    body = {
        "receipt_version": RECEIPT_SCHEMA,
        "receipt_id": receipt_id,
        "issued_at": issued_at,
        "issuer": ISSUER,
        "issuer_key_id": signer.key_id,
        "order_id": manifest["order_id"],
        "task_id": manifest["task_id"],
        "run_index": manifest["run_index"],
        "verdict": manifest["verdict"].upper(),
        "submission": {
            "sha256": manifest["inputs_fixed"]["submission_sha256"],
        },
        "suite": {
            "public_tests_sha256": manifest["inputs_fixed"]["public_tests_sha256"],
            "hidden_tests_sha256": manifest["inputs_fixed"]["hidden_tests_sha256"],
            "layers": layers,
            "total_cases": total_cases,
        },
        "determinism": {
            "executions": manifest["determinism"]["executions"],
            "runs_agreed": manifest["determinism"]["runs_agreed"],
        },
        "environment": manifest["environment"],
        "not_run": [manifest["coverage"]["untested"]],
        "opt_out": opt_out,
        "manifest_sha256": manifest_sha256,
        "ledger": (
            {
                "entry_record_hash": ledger_entry["record_hash"],
                "entry_prev_hash": ledger_entry["prev_hash"],
            }
            if ledger_entry is not None
            else None
        ),
    }
    signature = signer.sign(canonical_bytes(body))
    return {
        **body,
        "signature": {
            "alg": signing.ALG,
            "key_id": signer.key_id,
            "value": signature.hex(),
        },
    }


def receipt_sha256(receipt: dict) -> str:
    """Hash of the complete receipt (signature included) — the value
    recorded in the ledger when the receipt is issued."""
    return hashlib.sha256(canonical_bytes(receipt)).hexdigest()


def verify_receipt(receipt: dict, public_point, expected_key_id: str) -> list[str]:
    """Offline verification of a receipt against the issuer public key.
    Returns a list of problems (empty = every check passed). Checks, in
    order: schema, issuer key identity, signature, and the receipt's
    internal consistency (verdict vs. counts, totals, determinism).
    Ledger inclusion is checked separately by the CLI tool, which has
    the ledger export in hand."""
    problems: list[str] = []

    if receipt.get("receipt_version") != RECEIPT_SCHEMA:
        problems.append(
            f"receipt_version is {receipt.get('receipt_version')!r}, expected {RECEIPT_SCHEMA!r}"
        )
    signature = receipt.get("signature")
    if not isinstance(signature, dict):
        problems.append("receipt carries no signature block")
        return problems
    if signature.get("alg") != signing.ALG:
        problems.append(f"signature alg is {signature.get('alg')!r}, expected {signing.ALG!r}")
    if signature.get("key_id") != expected_key_id:
        problems.append(
            f"signature key_id {signature.get('key_id')!r} does not match the "
            f"issuer public key {expected_key_id!r}"
        )
    if receipt.get("issuer_key_id") != expected_key_id:
        problems.append("receipt issuer_key_id does not match the issuer public key")

    body = {k: v for k, v in receipt.items() if k != "signature"}
    try:
        sig_bytes = bytes.fromhex(str(signature.get("value", "")))
    except ValueError:
        sig_bytes = b""
    if not signing.verify(public_point, canonical_bytes(body), sig_bytes):
        problems.append("signature does not verify — the receipt was altered after issuance or was not issued by this key")

    # Internal consistency: the counts must tell the same story as the
    # verdict, whether or not the signature is intact.
    suite = receipt.get("suite") or {}
    layers = suite.get("layers") or {}
    total = sum(int(b.get("cases", 0)) for b in layers.values())
    if suite.get("total_cases") != total:
        problems.append(
            f"suite.total_cases is {suite.get('total_cases')!r} but the layers add up to {total}"
        )
    failed = sum(int(b.get("failed", 0)) + int(b.get("errors", 0)) for b in layers.values())
    determinism = receipt.get("determinism") or {}
    verdict = receipt.get("verdict")
    if verdict == "PASS":
        if failed:
            problems.append(f"verdict is PASS but {failed} case(s) failed or errored")
        if total == 0:
            problems.append("verdict is PASS but no cases were run")
        if determinism.get("runs_agreed") is not True:
            problems.append("verdict is PASS but the double runs did not agree")
    elif verdict == "FAIL":
        if not failed and determinism.get("runs_agreed") is not False:
            problems.append("verdict is FAIL but no case failed and the runs agreed — inconsistent")
    else:
        problems.append(f"verdict is {verdict!r}, expected 'PASS' or 'FAIL'")
    return problems
