# Sealsmith public benchmark protocol

**Status:** protocol draft; no comparative results are claimed by this document.  
**Purpose:** create a reproducible, fair benchmark of deterministic code-deliverable verification.

## Research question
Can a verifier distinguish correct implementations from realistic defects that may pass a visible/public test suite, while reporting its scope and limitations accurately?

## Scope
The initial benchmark is deliberately limited to the current supported shape:
- one Python function in one file;
- JSON-serializable arguments and return values;
- fixed specification, public tests, and hidden tests;
- Linux environment satisfying Sealsmith's documented sandbox prerequisites.

This is not a benchmark of browser agents, multi-file repositories, service security, or formal verification.

## Benchmark corpus
Each task must be published with:
- task specification and version;
- reference implementation;
- public test suite;
- hidden test suite commitment (SHA-256 published before submissions);
- task author and license;
- frozen submission set and submission hashes;
- expected category labels, kept private until the benchmark run is complete.

Submission categories:
1. correct independent implementation;
2. boundary-condition defect;
3. partial implementation;
4. public-test overfit / hardcoded answers;
5. malformed or exception-raising implementation;
6. resource exhaustion / timeout;
7. nondeterministic implementation;
8. semantically plausible but incorrect implementation.

No task may be added or removed after results are observed without a versioned protocol amendment.

## Comparison rules
- Compare only tools that can fairly accept the same input shape and run under documented conditions.
- Publish exact versions, configurations, hardware/OS, timeouts, and any manual intervention.
- Do not equate unlike products: browser verification, observability/evals, isolated execution infrastructure, and formal verification solve different problems.
- Include a baseline using the public tests alone.
- If a competitor cannot be run under fair terms, mark the cell "not evaluated" and explain why. Do not infer a loss or win.

## Metrics
Report:
- false-pass rate among known defective submissions;
- false-fail rate among correct submissions;
- detection rate by defect category;
- repeat-run agreement / nondeterminism detection;
- median and p95 wall-clock time;
- compute and operator cost, with assumptions;
- setup time and manual intervention;
- percentage of requirements explicitly exercised vs not verified;
- independent receipt verification success rate.

Report numerator and denominator for every percentage. Publish raw, non-sensitive result records and scripts so a third party can reproduce the tables.

## Integrity and disclosure
- Pre-register the task corpus, labels, and protocol hash before running comparisons.
- Run each candidate against the same frozen submissions and task definitions.
- Randomize run order where practical; repeat each run at least twice.
- Keep hidden tests private until the benchmark is closed; publish their hashes beforehand and release tests afterward where licensing permits.
- Separate measured results from company claims, estimates, and hypotheses.
- Disclose failures, exclusions, and protocol changes.
- Do not use competitor trademarks in a way that implies endorsement.
- Obtain permission before publishing private or customer data.

## Publication gate
No public comparative chart or superiority claim until:
1. the corpus and protocol are frozen;
2. the exact candidate versions are recorded;
3. all runs have complete logs;
4. independent rerun instructions are published;
5. a reviewer checks calculations and wording.

Until then, market the protocol as an open benchmark proposal, not a completed benchmark.
