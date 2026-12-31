# Design memo — receipt trust layer, next steps (2026-12-30)

Status: **partially superseded (2026-12-31).** The receipt (`sealsmith-receipt/0.1`), environment preflight, transparency-log builder, and offline transparency verifier are now implemented in the repository. This memo remains current for the operational/publication gaps below: the repository does not establish that a log is hosted publicly, that chain heads are independently anchored, or that revocation states and dual-authority countersignatures are implemented.

## 1. Verdict Transparency Log (design U1)

Every issued receipt's metadata (receipt id, submission hash, suite
hash, verdict, issued-at) can be built into a metadata-only log from
a service ledger export using `scripts/build_transparency_log.py`.
The remaining operational work is:

- hosting and publication of an append-only view of receipt metadata (metadata only —
  no code, no inputs, no identities; the SealLedger data terms,
  opt-out, and suppression list apply; nothing retroactive);
- an inclusion proof per receipt: the receipt's `ledger` link plus
  the chain segment, so a holder can prove "this verdict was recorded
  at this position in the chain" without trusting the issuer's say-so;
- periodic publication of the chain head (a single hash) somewhere
  the issuer cannot quietly rewrite, so a rebuilt chain is detectable.

Why it matters: the signature proves the issuer issued *this
receipt*; the log proves the issuer cannot later deny or silently
replace it. Do not build before there is a public surface decision
(hosting, what metadata is public by default, opt-out mechanics).

## 2. Receipt validity & revocation states

A PASS is a statement about one artifact, one suite, one moment —
but today a receipt is silent about its own later life. States to
add when this is built (as a signed status record referencing the
receipt id, never by editing the receipt):

- `VALID` — issued and not superseded.
- `SUPERSEDED` — a later verdict on the same order replaces it
  (dispute re-verification already produces a new run_index and a new
  receipt; the link old → new should be explicit).
- `REVOKED` — issued in error or under a compromised key; requires a
  signed revocation record stating the reason class.
- `STALE` — the artifact or suite has changed since issuance (the
  hashes in the receipt already make this checkable; the state makes
  it explicit).
- `DISPUTED` — a dispute is open against this verdict.

Key compromise handling belongs here too: publish a successor key,
revoke the old key id, and state which receipts remain verifiable
(all of them — verification needs only the public key — but new
issuance under a revoked key must be rejected by verifiers).

## 3. Dual-Authority Seal

For deliverables with two principals (the client who commissioned the
work and the submitter who delivered it): both parties countersign
the *basis* before execution — requirements hash, suite hash,
submission hash — and the receipt gains a `countersignatures` block
so the verdict record shows the basis was agreed by both sides, not
merely received by the service. Builds on the existing signature
block; the open design questions are identity (what a countersignature
claims about the signer) and flow (how a basis is proposed/accepted
before intake). Not scheduled.

## Sequencing note

Order when these are picked up: (2) SUPERSEDED linking is nearly free
and dispute flow already needs it; (1) waits on a public-surface
decision; (3) waits on a two-party engagement that asks for it. None
of them change the verdict engine.
