"""Environment preflight — run this on any new host BEFORE anything else.

Reports whether this host can actually run the verification engine
(Python version, sandbox binaries, a live bubblewrap probe) and, when
it cannot, exactly what is missing, why it is needed, and how to fix
it. An environment that fails this check must never be allowed to
masquerade as failed code: without it, every run comes back "crashed"
and a perfectly good reference solution reads as broken.

Run:  python3 scripts/check_env.py     (exit 0 = ready, 1 = not ready)
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src import preflight


def main() -> int:
    print(preflight.format_report())
    return 1 if preflight.check_environment() else 0


if __name__ == "__main__":
    raise SystemExit(main())
