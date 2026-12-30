"""Build the public transparency log from a service ledger export.

Reads the issuer's hash-chained ledger (JSONL), republishes every
issued receipt's metadata into the public append-only transparency
chain (src/transparency.py — metadata only: hashes, verdict, time;
never code, inputs, identities, or order ids), and optionally renders
a static verification page.

Opt-outs: --suppress takes a JSON file holding a list of receipt ids
and/or internal order ids to exclude entirely (data-use opt-outs and
the service suppression list). The decision of what goes on that list
is the operator's, made before publication; nothing is published by
this script — it only writes the files it is pointed at.

Run:
  python3 scripts/build_transparency_log.py LEDGER.jsonl \
      [--out results/transparency-log.jsonl] \
      [--page results/transparency.html] \
      [--suppress suppression.json]
"""

import argparse
import html
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src import transparency


def render_page(entries: list[dict]) -> str:
    head = transparency.chain_head(entries)
    rows = "\n".join(
        "<tr>"
        f"<td><code>{html.escape(e['receipt_id'])}</code></td>"
        f"<td>{html.escape(e['verdict'])}</td>"
        f"<td>{html.escape(e['issued_at'])}</td>"
        f"<td><code>{html.escape(str(e['submission_sha256'])[:16])}…</code></td>"
        f"<td><code>{html.escape(str(e['public_tests_sha256'])[:16])}…</code></td>"
        f"<td><code>{html.escape(str(e['hidden_tests_sha256'])[:16])}…</code></td>"
        f"<td><code>{html.escape(e['record_hash'][:16])}…</code></td>"
        "</tr>"
        for e in entries
    )
    return f"""<!DOCTYPE html>
<html lang="en">
<head><meta charset="utf-8">
<title>Sealsmith — verdict transparency log</title></head>
<body>
<h1>Sealsmith verdict transparency log</h1>
<p>Every receipt Sealsmith issues is recorded here as metadata only —
receipt id, hashes of the submission and the test suites, the verdict,
and the issue time. No code, no inputs, no identities. Submissions
under a data-use opt-out are excluded. The log is a hash chain: each
entry links to the previous entry's hash, so any later edit, deletion,
or reordering is detectable by re-walking it.</p>
<p><strong>Entries:</strong> {len(entries)}<br>
<strong>Chain head:</strong> <code>{html.escape(head)}</code></p>
<h2>Verify it yourself</h2>
<pre>python3 scripts/verify_transparency.py transparency-log.jsonl
python3 scripts/verify_transparency.py transparency-log.jsonl --receipt RECEIPT.json</pre>
<p>The first command re-walks the whole chain. The second also proves
a receipt you hold was recorded here, unchanged. If the chain head
above ever differs from a head published earlier, the history was
rebuilt — ask why.</p>
<table border="1" cellspacing="0" cellpadding="4">
<tr><th>Receipt</th><th>Verdict</th><th>Issued</th><th>Submission</th>
<th>Public suite</th><th>Hidden suite</th><th>Chain link</th></tr>
{rows}
</table>
<p><em>Sealsmith — The KT Solution. A verdict states exactly one thing:
this deliverable, on this date, passed this fixed set of checks.</em></p>
</body>
</html>
"""


def main() -> int:
    parser = argparse.ArgumentParser(description="Build the Sealsmith transparency log from a ledger export.")
    parser.add_argument("ledger", help="ledger export (JSONL)")
    parser.add_argument("--out", default=None, help="write the transparency log (JSONL) here")
    parser.add_argument("--page", default=None, help="write a static verification page (HTML) here")
    parser.add_argument("--suppress", default=None, help="JSON file: list of receipt ids / order ids to exclude")
    args = parser.parse_args()

    with open(args.ledger, "r", encoding="utf-8") as fh:
        entries = [json.loads(line) for line in fh if line.strip()]

    suppress: set[str] = set()
    if args.suppress:
        with open(args.suppress, "r", encoding="utf-8") as fh:
            suppress = set(json.load(fh))

    public = transparency.build_transparency_log(entries, suppress=suppress)
    if not transparency.verify_transparency_chain(public):
        print("FAIL: the built log does not re-walk clean — not writing it")
        return 1

    if args.out:
        with open(args.out, "w", encoding="utf-8") as fh:
            for entry in public:
                fh.write(json.dumps(entry, sort_keys=True, ensure_ascii=False) + "\n")
        print(f"transparency log: {len(public)} entries -> {args.out}")
    if args.page:
        with open(args.page, "w", encoding="utf-8") as fh:
            fh.write(render_page(public))
        print(f"verification page: {args.page}")
    print(f"chain head: {transparency.chain_head(public)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
