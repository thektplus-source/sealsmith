# Worked example: expand_runs — a PASS and a FAIL you can re-run

This directory is the complete, re-runnable record behind two real
Sealsmith verdicts. Everything a reader needs is here: the task, both
submissions, both signed receipts, and the ledger export the receipts
are anchored in. No service access is required — the receipts verify
offline, and both verdicts reproduce locally with the tools in this
repository.

| | Correct submission | Defective submission |
|---|---|---|
| File | `submission_correct.py` | `submission_defective.py` |
| Public layer (6 cases) | 6 passed | 6 passed |
| Hidden layer (8 cases) | 8 passed | 2 passed, **6 failed** |
| Verdict | **PASS** | **FAIL** |
| Receipt | `receipt_pass.json` — `sr_4966b9355bef3bc4cedb` | `receipt_fail.json` — `sr_a4d1d41bb1851809ed83` |

The task package itself is in `task/` (the five-file self-service
format from [TESTING.md](../../TESTING.md)): `spec.md`,
`public_tests.py`, `hidden_tests.py`, `reference.py`, `task.json`.
The SHA-256 of each submission and each test file matches the hashes
recorded inside the signed receipts, so what you re-run is
byte-for-byte what was graded.

## 1. Verify the receipts (offline, no re-run)

From the repository root:

```bash
python3 scripts/verify_receipt.py examples/expand_runs/receipt_pass.json \
    --ledger examples/expand_runs/ledger-export.jsonl
python3 scripts/verify_receipt.py examples/expand_runs/receipt_fail.json \
    --ledger examples/expand_runs/ledger-export.jsonl
```

Expected: each receipt reports its id and verdict, `OK: signature
verifies and the receipt is internally consistent`, `OK: ledger hash
chain intact`, and a chain-inclusion OK against the included ledger
export — exit code 0. The issuer public key is
`keys/issuer-public.json` (the verifier's default). Change any byte
of a receipt and the same command reports it invalid.

## 2. Re-run the verdicts

From the repository root:

```bash
python3 scripts/run_submission.py examples/expand_runs/task \
    examples/expand_runs/submission_correct.py
# -> verdict: PASS, cases: 14 (pass=14), exit code 0

python3 scripts/run_submission.py examples/expand_runs/task \
    examples/expand_runs/submission_defective.py
# -> verdict: FAIL, cases: 14 (fail=6, pass=8), exit code 1
```

The re-run drives the same fail-closed intake, sandbox execution,
and double-run determinism check the service used; the counts and the
verdict are what reproduce. A fresh *signed* receipt is only issued
with the issuer's signing key, which is not published — that is what
the offline verification in step 1 is for.

## 3. What the hidden checks caught — the failure mode

The defective submission passes all 6 public checks. Its defect is a
single one: **it reads every digit as a complete count of its own**
instead of reading consecutive digits as one multi-digit number. On a
digit `d` it appends `d − 1` extra copies of the previous letter, so
the count `10` is executed as count `1`, then count `0`.

Six of the eight hidden checks exercise exactly that boundary. Each
row below is the actual graded result (input → expected vs. actual):

| Hidden check | Input | Expected | Got | What it caught |
|---|---|---|---|---|
| `test_two_digit_count` | `"a10"` | `"a"` × 10 | `"a"` | A two-digit count collapses to its first digit |
| `test_two_digit_then_letter` | `"a12b"` | `"a"` × 12 + `"b"` | `"aab"` | The split count also corrupts the run before the next letter |
| `test_two_groups_two_digits` | `"x10y10"` | `"x"` × 10 + `"y"` × 10 | `"xy"` | Both groups lose their counts the same way |
| `test_two_digit_and_single` | `"a10b2"` | `"a"` × 10 + `"bb"` | `"abb"` | A two-digit count fails even when a later single-digit count is handled right |
| `test_large_count` | `"m23"` | `"m"` × 23 | `"mmmm"` (4) | The digits act as separate small counts (1 base + 1 extra + 2 extra) instead of one count of 23 |
| `test_count_on_second_letter` | `"ab10"` | `"a"` + `"b"` × 10 | `"ab"` | The defect is not first-letter-only: a two-digit count on a later letter vanishes too |

The two hidden checks that passed are the single-digit controls —
`test_explicit_one` (`"a1"` → `"a"`) and `test_nine` (`"z9"` →
`"z"` × 9). The public suite contains no multi-digit count at all,
which is precisely the gap the hidden layer exists to cover: the
failure mode is invisible to every check the submitter could see.

## Provenance

Both receipts were issued on 2026-12-30 by the production issuer key
(`23740b8a9b87645c`) during the receipt feature's acceptance run,
against the files in this directory. The ledger export is the service
ledger segment those two verdicts were written to (mock orders
`mock-order-0001` / `mock-order-0002`; all money in this release is
mock state).
