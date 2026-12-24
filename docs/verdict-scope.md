# Verdict scope — what a Sealsmith verdict does and does not say

A Sealsmith verdict is a bounded statement, not a blessing. This page
fixes that boundary in advance, so a verdict can never quietly grow into
something it is not — and so the responsibility attached to a verdict is
exactly as large as the verdict itself, no larger.

## What a verdict states

A verdict states exactly this, and nothing more:

> **This deliverable, on this date, passed this fixed set of checks.**

"Fixed" is literal. At intake, the task is pinned: the requirements,
the public tests, and the SHA-256 of the hidden test suite. The
deliverable is pinned by its own hash. The verdict is a statement about
those pinned inputs, executed in the recorded environment, on the
recorded date. Every word of the sentence above is load-bearing:

- **This deliverable** — the exact bytes that were sealed and run.
- **On this date** — a point-in-time result, not a standing condition.
- **This fixed set of checks** — the tests that were actually executed.
  A requirement no check touches is reported as *not verified*, never
  silently passed.

## What a verdict does not state

- It does **not** guarantee the deliverable's future behavior — not
  under different inputs, different load, or a different environment.
- It does **not** certify safety. A PASS means the fixed checks passed.
  It is not a security audit, not a vulnerability assessment, and not
  a fitness-for-purpose warranty.
- It does **not** extend to anything outside the fixed task: unstated
  requirements, unstated environments, later versions.

If a deliverable needs a stronger claim than the sentence above, the
claim has to come from somewhere else. Sealsmith will not lend its
verdict to one.

## Where the checker's responsibility lies

The checker's responsibility is to the **checks**, not to the outcome.

Whoever runs a Sealsmith verification is responsible for performing
the agreed checks faithfully, inside the stated scope: the pinned
inputs, the isolation, the double run, the masked feedback, the
manifest. The checker is *not* responsible for guaranteeing that the
deliverable will behave correctly in the future — no honest checker
can be, and a verdict that implied otherwise would be a worse product,
not a better one.

This is the same settlement other verification trades reached:
an auditor answers for whether the audit was performed as agreed,
not for whether the audited company prospers.

## The record is the defense

Every verdict writes an evidence manifest: hashes of the fixed inputs,
both run summaries, the determinism result, coverage, and the stated
limitations of the method. The manifest is what proves the checks were
actually performed, as agreed, on the pinned inputs.

That record cuts both ways, deliberately. A client can reproduce the
run and audit the checker. And if a verdict is ever questioned — in a
dispute, in a review, in a courtroom — the checker stands on the
manifest, not on memory or reputation. A checker with clean records is
a witness. A checker without them is a defendant.

## A verdict is pinned to a version, a scope, and an environment

A verdict does not float. It is bound to:

- the **version** of the deliverable (its hash),
- the **scope** of the task (requirements and test suites, by hash),
- the **environment** the runs were executed and recorded in.

Change any of the three — a revised deliverable, an amended task, a
different runtime — and the existing verdict does not carry over.
It is not revoked; it simply does not describe the new thing.
The new thing needs a new verification.

The environment part of the record is a fingerprint, not an image
digest: this design executes in bubblewrap sandboxes on the host, so
there is no container image. The manifest records the runtime
platform and Python version the runs executed under, and records
`image_digest: null` explicitly — so if a second run on a different
environment produces a different verdict, the record shows that the
environment moved, instead of leaving the reader to guess.

## Outcomes that are not verdicts

Pass and fail are the only verdicts, and both require the runs to
have actually executed. Two other outcomes exist and are never
reported as a verdict:

- **not_run** — no deliverable arrived, or the runner refused the
  run (a hold, a test-set hash mismatch at intake). Recorded as
  not_run; a missing or refused submission is not a failure.
- **out_of_scope** — the deliverable is a shape this round does not
  execute. Recorded as out of scope, not passed over in silence and
  not read as a failure.

---

*Sealsmith by The KT Solution — a product of The Kt Plus LLC.*
