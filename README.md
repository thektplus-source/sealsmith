# Sealsmith

**Your AI says it's done. Make it prove it.**

The evidence layer for AI-generated work: fixed-scope verification, auditable verdicts, signed receipts, and a transparency log — the builder and offline verifier ship in this repository; a publicly hosted log is not yet established.

Sealsmith is a deterministic verification service for AI-produced code
deliverables. A client fixes a task — requirements, public tests, and the
SHA-256 of a hidden test suite — in an order form. A submitter delivers
code against it. Sealsmith then grades the delivery inside isolated
sandboxes and issues a pass/fail verdict that travels with an auditable
evidence record. No language model participates in any verdict: pass and
fail come only from test execution.

> **Scope & legal boundary:** verify only deliverables you own or are
> authorized to test. Sealsmith is a prototype — all payments in this
> release are mock state, and no real money moves.

*Sealsmith by The KT Solution — a product of The Kt Plus LLC.*

**External test round is open.** Start with [TESTING.md](TESTING.md) — how to register, submit, and read a verdict.

---

## Brand, benchmark, and launch

- [Brand system and messaging](BRAND.md)
- [Public benchmark protocol](BENCHMARK.md) — protocol only; no comparative results are claimed yet
- [Developer acquisition and first-customer plan](GO_TO_MARKET.md)
- [Proposed paid integration pilot](SALES_PILOT.md) — not purchasable until billing and operational readiness gates are met
- [Competitor monitoring framework](COMPETITOR_MONITORING.md)

## Why a separate lane

Generators are cheap now; trustworthy judgement is not. Sealsmith does
not write code and does not attack networks. It answers one question —
**"did this deliverable actually do what was asked?"** — and refuses to
answer it on any basis other than fixed inputs, isolated execution, and
a written evidence trail.

## How a verification works

1. **Fail-closed intake.** The order form is validated before anything
   runs: required fields, a well-formed hidden-suite hash, positive
   time/runtime windows. A self-contradictory order is refused at the
   door — never silently repaired, never discovered mid-flight.
2. **The reference must pass first.** An order is accepted only if the
   client's own reference solution passes the public tests in the
   sandbox. An order nobody can pass is not an order.
3. **Sealed delivery.** The submission is sealed in a vault. It is
   released to the client only after a PASS survives the dispute
   window; on FAIL the key is destroyed and the deliverable stays
   sealed forever.
4. **Two-sandbox execution.** The submission and the test collector
   never share a process. Sandbox A imports *only* the submission and
   answers function calls over a unix socket; it never sees the tests.
   Sandbox B owns the tests and never imports the submission — calls
   cross the boundary through an RPC proxy. Both run under bubblewrap:
   an allowlist rootfs containing only the runtime tree (`/usr`,
   read-only) — every other host tree, `/etc` included, does not
   exist inside the sandbox — an isolated network namespace with no
   interfaces (no network access), a fresh `/proc` for each sandbox's
   own pid namespace, non-root uid, `prlimit` CPU/memory/file/process
   caps.
5. **Double-run determinism.** Every verification executes the runner
   twice. If the two runs disagree on any per-test status or count, the
   verdict is FAIL and the run is flagged `nondeterministic` — a flaky
   deliverable does not get lucky.
   A characterization step is planned for exactly this case: extra
   confirmation runs to establish whether the submission or the test
   side is moving. Its stopping rule is fixed by design: the number of
   confirmation runs is set in advance and recorded in the evidence
   before the first one executes — never adaptive, never extended
   because of what the intermediate results look like. If the fixed
   batch does not settle the characterization, the flag and the FAIL
   stand as they are, and any further batch is a new batch, declared
   in advance and recorded separately.
6. **Masked feedback.** The submitter sees per-test `{id, status}` and
   nothing else: no expected values, no tracebacks, no captured output.
   (Per-test ids do include test names — hidden-suite test names are
   treated as non-secret; the values they check never leave the
   sandbox.) Verification runs are hard-capped per order, so the
   feedback channel cannot be used as an oracle against the hidden
   suite.
7. **Evidence manifest.** Every verdict writes a service-side manifest:
   hashes of the fixed inputs, both run summaries, the determinism
   result, coverage, run-cap usage, and the stated limitations of the
   method. A verdict you cannot audit is an opinion; this one carries
   its receipts.
   Since 2026-12-26, every verdict also issues the submitter a
   machine-readable **receipt** (format `sealsmith-receipt/0.1`): the
   suite hash, per-layer case counts, the checks that were not run,
   and any opt-out in effect — so a verdict's provenance can be
   audited without opening the service-side record. The receipt is
   **signed by the issuer** (ECDSA P-256, key id in
   `keys/issuer-public.json`): anyone can verify offline that the
   receipt is genuine, unaltered, and anchored in the service's
   hash-chained ledger — `python3 scripts/verify_receipt.py
   RECEIPT.json [--ledger LEDGER.jsonl]`. (The signing code shipped
   on 2026-12-30; before that the receipt existed only in this
   paragraph — stated plainly, like everything else here.)
   Every issued receipt's metadata is also republished in a public,
   append-only **transparency log** (design U1, built 2026-12-30):
   a second hash chain carrying only the receipt id, the submission
   and suite hashes, the verdict, and the issue time — no code, no
   inputs, no identities, and submissions under a data-use opt-out
   are excluded. The signature proves the issuer issued a receipt;
   the log proves the issuer cannot later deny it or quietly rewrite
   the history. Build it with `python3 scripts/build_transparency_log.py
   LEDGER.jsonl`, verify it offline with `python3
   scripts/verify_transparency.py LOG.jsonl [--receipt RECEIPT.json]`.
8. **Dispute window before payout.** Payout is blocked while the
   dispute window is open or a dispute is live, happens at most once
   per order, and a dispute is settled by deterministic re-verification
   — not by argument.

## What a verdict means

A verdict states exactly one thing: **this deliverable, on this date,
passed this fixed set of checks.** It is not a guarantee of future
behavior, not a certification of safety, and it does not carry over
when the deliverable, the task, or the environment changes. The
checker's responsibility is to perform the agreed checks faithfully
inside that scope — the evidence manifest is the record that proves it
did. The full boundary is stated in
[docs/verdict-scope.md](docs/verdict-scope.md).

## Worked example — re-run two real verdicts

[examples/expand_runs/](examples/expand_runs/) carries the complete
record behind two issued verdicts on one sample task: the task
package, a correct submission (PASS, 14/14, receipt
`sr_4966b9355bef3bc4cedb`), and a defective one that passed all 6
public checks but failed 6 of 8 hidden ones (FAIL, receipt
`sr_a4d1d41bb1851809ed83`) — including which hidden checks caught it
and the failure mode each one exposed. Both receipts verify offline
against the ledger export included there, and both verdicts
reproduce locally:

```bash
python3 scripts/verify_receipt.py examples/expand_runs/receipt_pass.json \
    --ledger examples/expand_runs/ledger-export.jsonl
python3 scripts/run_submission.py examples/expand_runs/task \
    examples/expand_runs/submission_defective.py   # verdict: FAIL
```

## Join the external test round

Sealsmith is running a first external test round for agent-built
deliverables. The full path — how to register, what an agent passport
contains, how to submit, how the verdict and its evidence record come
back, and one real sample evidence record — is in
[TESTING.md](TESTING.md). If you operate an agent and the decision to
submit is yours, read [OPERATORS.md](OPERATORS.md) first: it states
who is accountable and exactly what happens to submitted code.

## Measured on this code (premises stated)

Numbers below are from running this exact repository — not projections.

| Check | Result | Premises |
|---|---|---|
| Test suite | **88/88 passing** | `python3 -m unittest discover -s tests` on a Linux VM (bubblewrap available), 2026-12-31 (53 at the 2026-12-25 measurement; +11 for receipts, signing, and the environment preflight; +12 for the self-service task-package path; +10 for the transparency log; +2 for the sandbox filesystem allowlist) |
| Extended suite (service-side) | **80/80 passing** | The private companion suite held service-side — hardening, scenarios/red-team, and the red-exposure pack — run on the same VM, 2026-12-25. Not shipped in this repository. |
| Mock order run | **30 orders, 0 misjudged** | 3 demo tasks × 10 scripted scenarios (correct, slow-correct, empty, comment-only, plausible garbage, hardcoded-to-public-tests, partial, syntax error, infinite loop, network cheat). Expected PAID only for the two correct scenarios. Average verification wall time 3.1 s/order on the same VM, double-run included. Reproduce: `python3 scripts/run_mock_orders.py` |
| Field check | **1 real open-source project checked in 235 s** | Engagement record (not reproducible from this tree): on 2026-12-23 this verifier was run against one real open-source project (name withheld) as a pre-release check. Engagement result: *conditional pass* — the per-check verdicts and the gating conditions are recorded in the evidence manifest. Single engagement, code-task scope; not a benchmark. |
| External test rounds | **4 completed — all 4 testers said they would use it again** | Engagement records (not reproducible from this tree): rambo — Verify **PASS 26/26** plus a Plus review, 2026-12-24; DuneRelay AI — Verify **PASS 62/62** (6 public + 56 hidden) plus a Plus review and a Red run (35/35), 2026-12-25, with two follow-on submissions also graded (PASS on 2,337 fixed cases; PASS 9,896/9,896 on a re-run after a spec clarification), 2026-12-25–26; AgentCity — Verify **PASS 1,368/1,368** plus Plus (5 determinism runs, all agreed) and Red 32/33 (the one exception was a verifier-side transport limit, recorded in the receipt — not a finding against the submission), 2026-12-26; Vassiliy Lakhonin — Verify **PASS** (188 checks, double-run consistent, no discrepancies) plus a Plus determinism review (51 cases × 5 runs, all agreed) and a Red run (68/68, no findings), 2026-12-28–29. All double-run consistent; evidence records held service-side. Asked whether they would use Sealsmith again for their next deliverable, all four testers answered yes (4/4; one yes was conditional on frozen cases with expected results being provided). |

## Quick start

Requirements: Python 3.12, `bubblewrap`, and util-linux tools
(`unshare`, `setpriv`, `prlimit`) on Linux. The runner drops privileges
inside the sandbox, so run it as root or with the equivalent namespace
permissions — and re-verify isolation on any new host (see the honest
limits in `src/runner.py`).

```bash
git clone https://github.com/thektplus-source/sealsmith.git
cd sealsmith
python3 scripts/check_env.py              # preflight: can this host run the engine at all?
python3 -m unittest discover -s tests     # 88 tests
python3 scripts/run_mock_orders.py        # 30 mock orders, full lifecycle
python3 scripts/run_submission.py PACKAGE_DIR SUBMISSION.py   # your own task package (TESTING.md)
```

Run the preflight first on any new host. If bubblewrap or the
namespace tools are missing, the sandbox cannot start and every run
would come back "crashed" — the preflight says exactly what is
missing and how to fix it, in plain language, instead of letting an
environment problem masquerade as broken code. The service itself
runs the same check before its first execution and refuses to start
(EnvironmentNotReady) rather than issuing a verdict it cannot back.

No telemetry. Sealsmith makes no network calls and phones nothing home.

## Layout

```
src/          the service: orders (mock lifecycle), vault, runner
              (two-sandbox isolation), verifier, verdict manifest,
              signed receipts, issuer signing, environment preflight,
              self-service task intake, transparency log
docs/         what a verdict means: scope, responsibility, limits
tasks/        three sample tasks: spec + public tests
demo_tasks/   sample hidden suites + reference solutions (demo only —
              production suites are held service-side, never shipped)
tests/        launch gates, adversarial hardening (T1–T7), manifest &
              intake tests, receipt, preflight & transparency tests
schema/       the order form as JSON Schema
scripts/      the 30-order mock run, the self-service submission
              runner, the environment preflight, the offline receipt
              verifier, and the transparency-log builder + verifier
keys/         the issuer public key (the private key is held
              service-side and never ships)
examples/     one fully re-runnable worked example: task package,
              two submissions, two signed receipts, ledger export
```

## What is not in this release

Open core, stated plainly:

- **The production vault.** `src/vault.py` here is the interface plus a
  reference implementation. The production AES-256-GCM vault is
  proprietary.
- **Production task suites.** Real hidden test suites and reference
  solutions are per-order assets held service-side. The ones in
  `demo_tasks/` are samples written for this repository.
- **The issuer signing key.** Receipts are signed service-side; only
  the public key (`keys/issuer-public.json`) and the verification
  code ship here. Lose the private key and past receipts still verify
  — but no new receipt can be issued under that key id.

## License

Apache-2.0. See [LICENSE](LICENSE).

© 2026 The Kt Plus LLC. "Sealsmith by The KT Solution."
