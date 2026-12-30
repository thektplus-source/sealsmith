"""Offline verification of the Sealsmith verdict transparency log.

Given nothing but the public transparency log (JSONL), check that:

  1. the hash chain re-walks clean and every entry carries only the
     public metadata field set (no code, no inputs, no identities);
  2. with --head <hash>: the chain head matches a head published
     earlier — a rebuilt history is detectable;
  3. with --receipt RECEIPT.json: the receipt is recorded in the log —
     its entry exists, the entry's receipt hash equals the hash of
     the receipt file itself, and the entry's submission/suite hashes
     and verdict match the receipt's.

No network, no issuer contact. Exit 0 = every performed check passed,
1 = any failure.

Run:  python3 scripts/verify_transparency.py LOG.jsonl [--receipt RECEIPT.json] [--head HASH]
"""

import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src import receipt as receipt_mod
from src import transparency


def main() -> int:
    parser = argparse.ArgumentParser(description="Verify a Sealsmith transparency log offline.")
    parser.add_argument("log", help="transparency log (JSONL)")
    parser.add_argument("--receipt", default=None, help="optional receipt JSON to check for inclusion")
    parser.add_argument("--head", default=None, help="optional expected chain head (published earlier)")
    args = parser.parse_args()

    failures: list[str] = []
    with open(args.log, "r", encoding="utf-8") as fh:
        entries = [json.loads(line) for line in fh if line.strip()]

    if transparency.verify_transparency_chain(entries):
        print(f"OK: chain intact ({len(entries)} entries, metadata-only field set)")
    else:
        print("FAIL: transparency chain does not re-walk clean, or an entry carries non-public fields")
        failures.append("chain")

    head = transparency.chain_head(entries)
    print(f"chain head: {head}")
    if args.head:
        if args.head == head:
            print("OK: chain head matches the published head")
        else:
            print("FAIL: chain head differs from the published head — the history was rebuilt")
            failures.append("head mismatch")

    if args.receipt:
        with open(args.receipt, "r", encoding="utf-8") as fh:
            receipt = json.load(fh)
        found = transparency.find_entry(entries, receipt.get("receipt_id"))
        if found is None:
            print(f"FAIL: receipt {receipt.get('receipt_id')} is not in the transparency log")
            failures.append("not included")
        else:
            position, entry = found
            checks = [
                ("receipt hash", entry["receipt_sha256"] == receipt_mod.receipt_sha256(receipt)),
                ("submission hash", entry["submission_sha256"] == (receipt.get("submission") or {}).get("sha256")),
                ("public suite hash", entry["public_tests_sha256"] == (receipt.get("suite") or {}).get("public_tests_sha256")),
                ("hidden suite hash", entry["hidden_tests_sha256"] == (receipt.get("suite") or {}).get("hidden_tests_sha256")),
                ("verdict", entry["verdict"] == receipt.get("verdict")),
            ]
            bad = [name for name, ok in checks if not ok]
            if bad:
                print(f"FAIL: log entry at position {position} disagrees with the receipt on: {', '.join(bad)}")
                failures.append("entry mismatch")
            else:
                print(f"OK: receipt is recorded at position {position} and the entry matches it")

    if failures:
        print(f"\nRESULT: INVALID ({len(failures)} problem(s))")
        return 1
    print("\nRESULT: VALID")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
