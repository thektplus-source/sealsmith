"""Offline receipt verification — the third-party side of a verdict.

Given nothing but a receipt file and the issuer's published public key,
check that the receipt is genuine and untampered:

  1. the signature verifies under the issuer key (ECDSA P-256), and the
     key id in the receipt matches that key;
  2. the receipt is internally consistent (verdict vs. case counts,
     totals, determinism);
  3. with --ledger <export.jsonl>: the receipt is anchored in the
     issuer's hash-chained ledger — the entry it points at exists, the
     whole chain re-walks clean, the manifest inside that entry hashes
     to the digest the receipt carries, and a matching receipt_issued
     record is present.

No network, no issuer contact: if it verifies here, it verifies
anywhere. Exit 0 = every performed check passed, 1 = any failure.

Run:  python3 scripts/verify_receipt.py RECEIPT.json [--pubkey keys/issuer-public.json] [--ledger results/ledger-export.jsonl]
"""

import argparse
import hashlib
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src import receipt as receipt_mod
from src import signing
from src.verifier import verify_ledger_chain


def main() -> int:
    parser = argparse.ArgumentParser(description="Verify a Sealsmith receipt offline.")
    parser.add_argument("receipt", help="path to the receipt JSON file")
    parser.add_argument(
        "--pubkey",
        default=os.path.join(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
            "keys", "issuer-public.json",
        ),
        help="issuer public key file (default: keys/issuer-public.json)",
    )
    parser.add_argument("--ledger", default=None, help="optional ledger export (JSONL) for chain-inclusion checks")
    args = parser.parse_args()

    failures: list[str] = []

    with open(args.receipt, "r", encoding="utf-8") as fh:
        receipt = json.load(fh)
    print(f"receipt: {receipt.get('receipt_id')}  verdict: {receipt.get('verdict')}  issued_at: {receipt.get('issued_at')}")

    point, key_id = signing.load_public_key(args.pubkey)
    print(f"issuer key: {key_id} ({args.pubkey})")

    problems = receipt_mod.verify_receipt(receipt, point, key_id)
    if problems:
        for problem in problems:
            print(f"FAIL: {problem}")
        failures.extend(problems)
    else:
        print("OK: signature verifies and the receipt is internally consistent")

    if args.ledger:
        with open(args.ledger, "r", encoding="utf-8") as fh:
            entries = [json.loads(line) for line in fh if line.strip()]
        if not verify_ledger_chain(entries):
            print("FAIL: ledger hash chain does not re-walk clean")
            failures.append("ledger chain broken")
        else:
            print("OK: ledger hash chain intact")

        link = receipt.get("ledger") or {}
        entry = next(
            (e for e in entries if e.get("record_hash") == link.get("entry_record_hash")),
            None,
        )
        if entry is None:
            print("FAIL: no ledger entry matches the receipt's chain link")
            failures.append("ledger entry missing")
        else:
            manifest = entry.get("manifest") or {}
            digest = hashlib.sha256(receipt_mod.canonical_bytes(manifest)).hexdigest()
            if digest != receipt.get("manifest_sha256"):
                print("FAIL: the manifest in the ledger entry does not hash to the receipt's manifest_sha256")
                failures.append("manifest hash mismatch")
            else:
                print("OK: receipt is anchored to its verdict manifest in the ledger")

        issued = next(
            (
                e for e in entries
                if e.get("kind") == "receipt_issued"
                and e.get("receipt_id") == receipt.get("receipt_id")
            ),
            None,
        )
        if issued is None:
            print("FAIL: no receipt_issued record for this receipt in the ledger")
            failures.append("receipt_issued record missing")
        elif issued.get("receipt_sha256") != receipt_mod.receipt_sha256(receipt):
            print("FAIL: receipt_issued record hash does not match this receipt file")
            failures.append("receipt hash mismatch")
        else:
            print("OK: receipt issuance is recorded in the ledger")

    if failures:
        print(f"\nRESULT: INVALID ({len(failures)} problem(s))")
        return 1
    print("\nRESULT: VALID")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
