# Sealsmith developer acquisition and first-customer plan

**Status:** execution plan; targets are goals, not achieved results.

## ICP — first narrow buyer
Primary: small AI-agent product teams and AI coding-agent operators shipping Python utility functions or deterministic code deliverables, where an operator needs an auditable acceptance check before merging or handing off work.

Buyer: engineering lead, founder, or operator responsible for accepting agent-produced code.  
Trigger: repeated code review burden, hidden edge cases, agent-generated deliverables, or need for evidence in a client handoff.

Do not target regulated high-assurance certification buyers until product scope, controls, and legal review support those claims.

## Offer
**Free research pilot:** one scoped verification of an eligible deliverable, followed by a 30-minute feedback call, under the existing public test-round terms. This is not a paid contract.

**Separate paid integration pilot (proposed, not yet purchasable):** $750–$1,500 one-time for one workflow, a custom task pack, receipt handoff, and a CI proof-of-concept. It requires a new written scope, affirmative buyer approval, production billing/invoicing, and security/data-handling readiness. Do not charge while payment remains mock state. For ongoing use, the published operator tiers are Verify ($29/month), Plus ($79/month), and Red ($199/month), subject to the same production billing gate. Do not promise SLA, production vault, or unsupported language/project coverage.

## Funnel
1. Awareness: a concrete failure case showing public tests pass while hidden boundary tests fail.
2. Proof: reproducible worked example and offline receipt verification.
3. Trial: operator submits one eligible Python function under the published data terms.
4. Conversion: present monthly plan only after successful value demonstration; explain exact scope and quota.
5. Retention: monthly evidence summary, regression scenarios, and dispute-to-regression feedback loop.

## Channel order
1. GitHub: repository README, examples, issue registration template, benchmark protocol, GitHub Actions example.
2. Hacker News: Show HN only after the public benchmark and reproducible demo are ready.
3. Reddit: participate in relevant developer / AI agent communities; disclose affiliation and avoid drive-by promotion.
4. LinkedIn: founder-led technical posts about evidence gaps and verification case studies.
5. Product Hunt: launch after onboarding, payment, privacy terms, and product analytics are production-ready.
6. YouTube / short video: 60–90 second screen capture of a real failing submission, receipt, and offline verification.

## Content cadence
- Week 1: publish the worked example walkthrough and receipt verification.
- Week 2: publish a boundary-case demonstration (public tests pass, hidden tests fail).
- Week 3: publish benchmark protocol and invite independent submissions.
- Week 4: publish an honest results report only if the benchmark publication gate is met.

## First 10-account pipeline
Build a manually researched list of 30 qualified teams. Record company, product, public evidence of Python/agent use, buyer role, source URL, outreach status, and opt-out. Prioritize teams with a visible code-agent workflow and a clear acceptance problem.

Personalized outreach sequence:
- Message 1: one specific observation about their agent workflow; ask whether acceptance verification is a current pain.
- Message 2 (after 5–7 days): share the worked example and offer one free scoped run.
- Message 3 (after another 7 days): close the loop politely.

Do not send bulk unsolicited messages. Do not claim a customer result without permission. Do not send any outreach until the recipient list and sending account are approved by the operator.

## Initial prospect shortlist — research leads, not customers

These are research leads selected because their public descriptions indicate active AI coding-agent workflows. Fit is provisional; none is represented as a customer or as having expressed interest.

| Prospect | Public signal | Initial fit hypothesis | Qualification risk | Source |
|---|---|---|---|---|
| Vorflux | YC describes an AI coding agent that implements, reviews, tests, and opens PRs. | Could use a separate acceptance check and portable evidence on generated code. | Likely has in-house QA and broader browser testing; confirm whether its workflow emits standalone Python functions. | https://www.ycombinator.com/companies/industry/developer-tools |
| Boxes.dev | Public profile describes cloud environments for Claude Code and Codex agents. | Operators running many agents may value a framework-independent verifier for small Python deliverables. | Infrastructure provider, not necessarily a buyer of external verification. | https://svpost.com/articles/top-devtech-startups-yc-f26/ |
| Tembo | Public product description says it orchestrates coding agents across Slack, Linear, GitHub, and multiple coding tools. | Potential integration/partner or internal user of deterministic acceptance checks. | Multi-repo tasks exceed Sealsmith's current single-function scope. | https://www.tembo.io/blog/top-coding-agent-tools |
| Plover Labs | YC describes deterministic verifiers and merge gates for agent-written code. | Useful discovery interview about the evidence/acceptance problem and potential integration boundary. | Directly adjacent competitor; not a first sales target unless a specific unmet need is confirmed. | https://www.ycombinator.com/companies/industry/developer-tools |
| Graphide | YC describes CI acceleration for teams shipping with coding agents. | Potential channel or integration conversation around CI handoff. | CI performance is not Sealsmith's core product; verify buyer overlap before outreach. | https://www.ycombinator.com/companies/industry/developer-tools/san-francisco-bay-area |

### First outreach priority
Start with **Vorflux and Boxes.dev** as discovery conversations, then **Tembo** as a possible integration/partner conversation. Keep Plover Labs in competitor intelligence, not the sales pipeline. Do not count any of these as qualified opportunities until a named buyer confirms the problem and the supported deliverable shape.

### First-touch email — draft only
Subject: A separate acceptance check for coding-agent output

Hi [Name],

I saw that [specific, verified detail about their agent workflow]. Sealsmith is building a narrow, independent verification step for AI-generated Python functions: fixed requirements and tests go in, the function is run twice in isolated sandboxes, and the result comes back with a signed receipt showing what passed and what was not verified.

We're looking for a small number of operator teams to pressure-test this workflow. Would a 20-minute conversation about how you currently accept agent-generated code be useful? If the use case fits the current single-function Python scope, I can offer one free pilot verification.

Best,
[Sender]
The KT Solution

## Conversion and readiness gates
Before accepting money:
- replace mock payment state with a tested payment processor;
- publish final terms, privacy/data handling, refund and cancellation policies;
- verify tax and entity details;
- define support ownership and response expectations;
- test subscription lifecycle, failed payment, cancellation, refund, and invoice flows;
- confirm the production vault and key custody claims match deployed reality.

## Weekly dashboard
Track qualified leads, replies, scoped trials, completed verdicts, repeat use, paid conversions, churn, support time, gross margin per run, and dispute rate. Never report vanity traffic as revenue.
