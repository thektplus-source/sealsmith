"""Self-service submission run — your task package, your deliverable,
one command, verdict + signed receipt.

This is the documented self-submission path (TESTING.md, "Bring your
own task"): point it at a task package directory (see src/intake.py
for the five-file format) and a submission file, and it drives the
full service flow — fail-closed intake (the package's reference must
pass its public tests), sealed submission, double-run verification,
masked feedback, and the signed receipt.

Run:
  python3 scripts/run_submission.py PACKAGE_DIR SUBMISSION.py \
      [--receipt-out RECEIPT.json] [--ledger LEDGER.jsonl] \
      [--signer-key PATH]

The issuer signing key comes from --signer-key or $SEALSMITH_SIGNING_KEY.
Without a key the verdict still runs, but no signed receipt is issued
(exactly the service's own rule). All money in the lifecycle is mock
state, as everywhere in this release.

Exit codes: 0 = verdict PASS, 1 = verdict FAIL, 2 = the run was
refused before a verdict (bad package, intake refusal, environment
not ready) — a refusal is never reported as a fail.
"""

import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src import intake, preflight, signing
from src.orders import Clock, OrderRejected
from src.verifier import VerificationService


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Run one submission against one task package through Sealsmith."
    )
    parser.add_argument("package", help="task package directory (spec.md, public_tests.py, hidden_tests.py, reference.py, task.json)")
    parser.add_argument("submission", help="path to the submission .py file")
    parser.add_argument("--receipt-out", default=None, help="write the signed receipt JSON here")
    parser.add_argument("--ledger", default=None, help="write the service ledger export (JSONL) here")
    parser.add_argument("--signer-key", default=None, help="issuer signing key JSON (default: $SEALSMITH_SIGNING_KEY)")
    args = parser.parse_args()

    try:
        preflight.require_environment()
    except preflight.EnvironmentNotReady as e:
        print(f"REFUSED (environment): {e}")
        return 2

    try:
        data = intake.load_task_package(args.package)
    except intake.PackageError as e:
        print(f"REFUSED (task package): {e}")
        return 2

    with open(args.submission, "r", encoding="utf-8") as fh:
        submission_code = fh.read()

    signer = None
    key_path = args.signer_key or os.environ.get("SEALSMITH_SIGNING_KEY")
    if key_path:
        signer = signing.Keypair.load(key_path)

    svc = VerificationService(ledger_export_path=args.ledger, signer=signer)
    try:
        order = svc.create_order(data["form"], data["reference_code"], data["hidden_tests_code"])
    except OrderRejected as e:
        print(f"REFUSED (intake): {e}")
        return 2

    svc.accept(order)
    svc.escrow(order)
    svc.submit(order, submission_code)
    passed = svc.verify(order)

    feedback = svc.supplier_feedback(order)
    print(f"order: {order.id}  task: {data['form']['task_id']}  entry point: {data['form']['entry_point']}")
    print(f"verdict: {'PASS' if passed else 'FAIL'}")
    counts: dict[str, int] = {}
    for t in feedback["per_test"]:
        counts[t["status"]] = counts.get(t["status"], 0) + 1
    print(f"cases: {sum(counts.values())} ({', '.join(f'{k}={v}' for k, v in sorted(counts.items()))})")

    if signer is not None:
        receipt = svc.supplier_receipt(order)
        print(f"receipt: {receipt['receipt_id']} (signed, key {receipt['issuer_key_id']})")
        if args.receipt_out:
            with open(args.receipt_out, "w", encoding="utf-8") as fh:
                json.dump(receipt, fh, indent=2, ensure_ascii=False)
            print(f"receipt written: {args.receipt_out}")
    elif args.receipt_out:
        print("note: --receipt-out given but no signing key configured — no receipt issued")

    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
