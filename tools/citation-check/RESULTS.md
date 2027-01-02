# Results — 2027-01-01 public-corpus verification run

All data is public. Datasets: AI Vortex / Charlotin AI Hallucination
Cases Database (CC BY 4.0); LePhantomCite (CC BY 4.0).

## Corpus re-verification — 2,473 records

Each record was re-checked against its original court document
(case name, year, AI-fabrication finding).

- Fetched: 2,398 / 2,473 (97.0%)
- All records: verified 1,109 · partial 219 · failed 1,070 · fetch-fail 75
- **The failed count is mostly a reading limit, not bad records:**
  1,056 of the 1,070 "failed" records point at scanned image PDFs with
  zero extractable text — unverifiable by this method, reported as such.
- Text-bearing documents only (1,330): **verified 1,109 (83.4%)** ·
  partial 217 (16.3%) · failed 4 (0.3%)
- Per-check pass rates on text-bearing documents: case name 96.9% ·
  year 98.3% · AI finding 85.6%
- Known blind spots: non-English documents score near zero under the
  English term list and Latin-name extraction; the year check is weak
  (any matching year string in the document passes).

## Benchmark — LePhantomCite, 82 excerpts / 300 unique citation cores

- Non-existent-citation detection: **31 / 31 (100%)** — all were
  series-mutation fakes (F.5th, S.W.4th, …), caught by the
  series-existence check alone. This says nothing about fakes built on
  real series with invented pages; the dataset contains none.
- Excerpt-level detection: 29 / 39 classifiable (74.4%). Existence
  checking structurally cannot catch wrong-content types.
- False positives: **0** — on only 9 classifiable clean excerpts, so
  the sample is too small to generalize.
- Unverifiable: 121 unique cores (parallel citations, WL/LEXIS forms,
  reporters CourtListener does not carry). A CourtListener API token
  would shrink this; the run used public volume listings instead.

## Receipt

The aggregation code for this run passed Sealsmith's own pipeline
(6 public + 7 hidden fixed tests, double execution). Signed receipt
`sr_413859e68e8eaa89960d`, issuer key `23740b8a9b87645c` — verified
VALID with `scripts/verify_receipt.py`. First issuance failed
verification because of a wrong signing key on our side; it was caught
by the independent verifier, corrected, and re-issued. That failure is
part of this record on purpose.
