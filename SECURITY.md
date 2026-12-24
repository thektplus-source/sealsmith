# Security policy

Sealsmith grades code inside sandboxes. The sandbox boundary is part of
the product, so escapes and verdict-integrity issues are security bugs,
not ordinary defects.

## Reporting

Report suspected vulnerabilities privately with the **Report a
vulnerability** button on this repository's Security tab (GitHub private
vulnerability reporting). Do not open a public issue for a suspected
sandbox escape or an evidence-manifest forgery.

## Scope

In scope: the runner and sandbox isolation in `src/`, the evidence
manifest and its integrity checks, and the fail-closed intake validation
described in the README.

Out of scope: the mock order lifecycle (all payments in this release are
mock state) and the demo task content under `demo_tasks/`.
