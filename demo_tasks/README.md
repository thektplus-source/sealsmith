# Demo fixtures

Each directory holds a **sample** hidden test suite and reference
solution for one of the sample tasks in `../tasks/`. They exist so the
full verification flow runs end to end from a fresh clone.

In production, a hidden suite and its reference solution are per-order
assets: they are held service-side, delivered out-of-band, and never
distributed with the code or shown to the submitter. Only the SHA-256
of the hidden suite appears in the order form. Treat these files as
illustrative samples, not as production verification material.
