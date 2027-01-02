# Citation Check — public research tools

Two runnable scripts from a 2027-01-01 verification run over public legal
data. They check whether legal citations and AI-hallucination case records
hold up against primary sources. Free to use under the repo license.

## phantomcite_benchmark.py

Runs the LePhantomCite benchmark (real federal appellate briefs with
planted hallucinated citations) through an existence check:

1. **Reporter-series existence** — is the cited reporter series real at
   all (against reporters-db, Free Law Project)? A citation to "F.5th"
   cannot exist; the real series stops at F.3d.
2. **Volume listing check** — CourtListener public volume listings for
   the cited starting page.

Aggregation rules that matter (learned by failing first): pincite
fragments ("492 F.3d at 466") are not separate citations, and an absence
verdict is only issued on series non-existence — every weaker absence is
reported as *unverifiable*, never as fake.

Dataset: `ai-law-society-lab/Legal_Phantom_Citation` on Hugging Face
(CC BY 4.0). Place `eval.jsonl` next to the script.

## corpus_verify.py

Re-checks the AI Vortex legal-AI risk corpus (built on Damien Charlotin's
AI Hallucination Cases Database, CC BY 4.0) against the original court
documents: case name, year, and the AI-fabrication finding, per record.
Records whose source PDF is a scanned image (no extractable text) are
reported as unreadable, not as failed.

## Results (2027-01-01 run)

Full numbers, including what the method cannot do:
[RESULTS.md](RESULTS.md). The run's aggregation was itself put through
Sealsmith and carries signed receipt `sr_413859e68e8eaa89960d`
(independently verified VALID).

## What this is not

Existence checking covers one hallucination type (non-existent
citations). Case-name mismatches, wrong pincites, misquotes and content
misrepresentation need case-text comparison — not in these scripts, and
not claimed here.
