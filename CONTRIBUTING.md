# Contributing

Sealsmith is an open-core prototype by The KT Solution (The Kt Plus LLC).

## Run the checks

Requirements: Python 3.12, `bubblewrap`, and util-linux tools
(`unshare`, `setpriv`, `prlimit`) on Linux.

```bash
python3 -m unittest discover -s tests     # test suite
python3 scripts/run_mock_orders.py        # 30 mock orders, full lifecycle
```

## Ground rules

- A verdict may only ever come from test execution. No language model
  participates in grading, and changes that blur that line will not be
  merged.
- Numbers in the README's measured table must be reproducible from this
  tree. When behavior changes, update the numbers and their premises.
- Tester registration and verdict disputes have their own issue forms —
  use them instead of a blank issue.
