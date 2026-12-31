# Security policy

Sealsmith grades code inside sandboxes. The sandbox boundary is part of
the product, so escapes and verdict-integrity issues are security bugs,
not ordinary defects.

## Reporting

Report suspected vulnerabilities privately with the **Report a
vulnerability** button on this repository's Security tab (GitHub private
vulnerability reporting). Do not open a public issue for a suspected
sandbox escape or an evidence-manifest forgery.

## Isolation model

Untrusted code runs in two bubblewrap sandboxes (see `src/runner.py`)
whose root filesystem is built from an allowlist: the only host tree
present is `/usr`, bound read-only, alongside the merged-usr symlinks,
a generated `/proc` and `/dev`, an empty `/tmp`, and the per-run job
and socket directories. `/etc`, home directories, the repository
checkout, and the issuer keys are not hidden behind permissions —
they do not exist inside the sandbox. A default-allow seccomp
deny list, `prlimit` resource caps, a non-root uid, and a network
namespace with no interfaces complete the boundary. Regression tests
for the allowlist live in `tests/test_fs_allowlist.py`.

## Scope

In scope: the runner and sandbox isolation in `src/`, the evidence
manifest and its integrity checks, and the fail-closed intake validation
described in the README.

Out of scope: the mock order lifecycle (all payments in this release are
mock state) and the demo task content under `demo_tasks/`.
