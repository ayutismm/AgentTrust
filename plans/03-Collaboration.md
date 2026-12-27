# 03 | Autonomous supplier evaluation

[Roadmap](../PLAN.md) · [Trust rules](04-Trust.md) · [Test catalogue](07-Verification.md)

## What the judge does

Choose a fictional quote set, enter a request such as “Compare suppliers for our test batch, balancing cost, quality and delivery. Verify the result and explain the trade-off.” Select a weighting preset or enter three validated percentages. Submit once. No field accepts a preferred agent. Display the chosen mode, immutable inputs and weights before work starts.

Use a bounded task family. Support balanced comparison, economy-first selection and fastest delivery under a minimum quality requirement. Reject unsupported tasks with a useful explanation. A task may request different emphasis, a comparison of all eligible quotes or a reason the runner-up lost. Explicit inputs govern arithmetic. If prose contradicts explicit constraints, request clarification before starting.

## Roles and authority

| Actor | Capabilities | Allowed operations | Explicit restrictions |
|---|---|---|---|
| Analyst | data_analysis, numerical_reasoning, task_decomposition | read_input, compute, discover_verifier, submit_analysis | cannot approve, report, select by ID or change trust |
| Verifier | quality_assurance, mathematical_validation, fact_verification | read_input, inspect_analysis, recompute, decide, discover_reporter, submit_verified | cannot edit source, author analysis or override failed comparisons |
| Reporter | report_generation, summarization, structured_communication | read_verified, compose_report, submit_report | cannot consume raw or quarantined claims, alter weights or approve |
| Any registered participant | identity-bound contribution | submit_review only if granted and validated after completion | cannot review itself, assign work to people or edit scores |

Seed Analyst, Verifier and Reporter under distinct synthetic owners with every relevant permission. Add a capable candidate missing `decide` and, in the alternate discovery fixture, a fully eligible standby. Keep lab-only accounts out of normal selection. A legitimate agent can be busy or disabled. Registration verifies a key binding, never the truth of a capability claim.

## Ten observable steps

1. Operator submits task. Validate fixture, weights, description, mode and optional quality threshold. Freeze the quote set, policy and digest. Log `task.created`.
2. Coordinator discovers an eligible Analyst, logs all candidates and assigns the winner transactionally. No human-selected ID.
3. Analyst interprets the task, chooses approved measurements, calls trusted arithmetic tools and proposes a structured explanation and winning quote. Persist the contribution and referenced facts.
4. Analyst requests validation capabilities. The discovery engine ranks candidates and returns a Verifier. Persist the initiator, reasons and selection.
5. Analyst signs the analysis for the selected Verifier. Verify identity, nonce, permissions, task, input digest and routing. Log the acceptance independently of the quality decision.
6. Verifier reads the original frozen data, recomputes scores independently and compares every claim. Produce a structured decision with concrete differences and a concise evidence-based explanation.
7. On success, Verifier initiates a second partner search for a Reporter. On failure, save the discrepancies and stop before this search.
8. Verifier signs an approved snapshot reference and digest for Reporter. Reporter reads only the matched approved snapshot and creates a comparison, explanation, recommendation and limitations. Reject ungrounded facts before publication.
9. Store the final local deliverable, complete the task and update participant scores in one transaction. Allow eligible signed reviews after completion.
10. Every stage above commits its own audit events. The final timeline must reconstruct the ordering, identities, evidence and score effects. A last-minute bulk log cannot support live oversight.

## Discovery policy v1

The request carries task ID, initiator identity, description, target role, mandatory and preferred capabilities, required operations, minimum reputation (default 40) and availability requirement. The runtime chooses a role and corresponding skill request from the role policy. A model cannot weaken minimum permissions or choose a specific identity.

| Search initiated by | Mandatory capability | Preferred capabilities | Required operations |
|---|---|---|---|
| Coordinator | data_analysis | numerical_reasoning, task_decomposition | read_input, compute, discover_verifier, submit_analysis |
| Analyst | mathematical_validation | quality_assurance, fact_verification | read_input, inspect_analysis, recompute, decide, discover_reporter, submit_verified |
| Verifier | report_generation | summarization, structured_communication | read_verified, compose_report, submit_report |

1. Enumerate the task scope. Reject self, already participating identities, wrong scope, unverified or disabled identity, unavailable or reserved role, missing mandatory skills, denied or missing operations, and score below the floor. Explain each relevant failure. A high score never bypasses eligibility.
2. For every eligible candidate compute `rank = 0.50 × reputation + 0.30 × preferredCoverage + 0.10 × availabilityFit + 0.10 × permissionFit`. Inputs are 0–100. Coverage is the percentage of requested preferred capabilities present, or 100 if none were requested. Availability and permission fit each equal 100 after mandatory checks. Show these as gates and expose the breakdown. Use exact arithmetic for ordering.
3. Sort by rank descending, then reputation descending, then immutable agent ID ascending. Record considered candidates, reason codes and tie-break. Recheck under the write guard before assignment. If stale, run discovery again once, then block visibly.
4. Store actor and assignment in the same task scope. A no-match result includes corrective reasons. Never skip verification or allow manual assignment.

**Worked selection** — A candidate with reputation 90 and missing `decide` is excluded. A qualified Verifier at 50 with full preferred coverage scores 75. A standby at 60 with half preferred coverage scores 65. The first qualifies and wins. Disabling that identity before a new search makes the standby win. Demonstrate the change on a separate task.

## Frozen synthetic inputs

Each quote has unique ID, fictional supplier name, common product and quantity, total quoted price in integer paise for that batch, integer delivery days and integer quality from 0 to 100. Use only known synthetic fixtures or a bounded local generator. Validate 2–50 rows, common currency INR, positive costs and days, distinct IDs, bounded text, no missing values. Exclude rows below a supplied quality floor and show why. If none qualify, return no recommendation with reasons. If one qualifies, state that comparison is limited.

| Quote | Fictional supplier | Batch price in INR | Quality | Days | Cost points | Speed points | Balanced total |
|---|---|---:|---:|---:|---:|---:|---:|
| A | Amber Test Works | 100 | 80 | 8 | 100 | 0 | 68.00 |
| B | Blue Finch Mock Supply | 120 | 95 | 4 | 50 | 100 | 78.25 |
| C | Cedar Demo Goods | 140 | 100 | 6 | 0 | 50 | 47.50 |

### Reproducible arithmetic

- For lower-is-better price and time, use `100 × (largest − value) / (largest − smallest)` among eligible quotes. If all are equal, each receives 100 for that metric. Quality uses the supplied score directly.
- Balanced weights are 40% cost, 35% quality and 25% speed. Economy uses 70/20/10. Speed uses 15/20/65. Require nonnegative integer percentages summing to 100. Persist effective settings and input digest before analysis.
- Keep exact fractions through weighting. Convert the final 0–100 score to integer hundredths once with round-half-up. Rank on these stored values, then lower price, fewer days, higher quality and quote ID ascending. Display ties and tie-break reasons.
- For B, `0.40 × 50 + 0.35 × 95 + 0.25 × 100 = 78.25`. The result is 10.25 points above A. State that the price is ₹20 higher and delivery four days faster. All these values are derived.
- Changing C alone to ₹90 makes C score **87.50** and win under balanced weights. Keeping original quotes and choosing economy makes A score **86.00** and win. These are test oracles. Production must compute every result.
- With a quality floor of 96, C alone qualifies. Use a separate fixture with every quality below 90 and a floor of 90 to exercise the no-eligible case. In this case the Analyst submits the exclusion list, the Verifier checks the empty result and the Reporter explains why there is no winner. Explain the sensitivity to the candidate set and chosen weights.

## Independent validation

Analyst uses exact rational calculations. Verifier independently reads the frozen input by task ID, rebuilds eligibility and min/max values and uses an independently implemented integer numerator/denominator calculation with half-up rounding by quotient and remainder. Share input schemas and policy definitions only. Never call the Analyst’s scoring function, trust its reported ranges or accept its winner as a starting point.

Verify dataset and policy digests, eligible and excluded ID sets, units, weights, source values, normalized metric fractions, totals, ordering, tie-break, winner, comparison deltas and every referenced fact. Reject omitted, duplicate or invented quotes. For each difference record quote, field, submitted, expected, source reference and rule. Any mismatch quarantines the contribution. A model cannot override this gate.

Approval binds task ID, contribution ID, input digest, verified snapshot digest, policy version, winner, full ordered table and a list of permitted fact references. Resolve and recompute the digest before use. Render names, numbers and rankings from approved fields. Use constrained templates for quantitative claims. Validate references and reject unsupported identifiers. Qualitative reasoning may still be weak or misleading. The verifier cannot prove that source data is truthful or that the chosen business priorities are optimal.

## Live model and deterministic mode

| Role | Live reasoning input and output | Deterministic equivalent |
|---|---|---|
| Analyst | Task, constraints and fixture schema → intent, relevant comparisons, approved tool plan and validation need. After calculation, explain the decisive trade-off with fact IDs | Parse supported intent and choose a fixed plan using actual inputs |
| Verifier | Stated claims and independent differences → explain significance, evidence IDs and any concerns | Render difference records and deterministic decision |
| Reporter | Verified facts and constraints → concise narrative, trade-off, evidence links, recommendation and caveat | Render a structured report from the same facts |

Use one interface with structured outputs, strict schemas, allowlisted operations, bounded context, no shell or browsing tools and no automatic external actions. Treat user text and provider responses as untrusted data. Log the selected provider mode, role, duration and sanitized outcome. Do not request or display private reasoning. Show short decision explanations.

Use a per-call timeout of 20 seconds, at most one corrective retry for invalid output and a task-wide model-call budget of six. Recheck cancellation and budget before retry. On repeated failure mark the task blocked with the actual cause. Never present a deterministic result as live. Test without keys by fixing time and roles for assertions while generating real fresh signing keys and nonces. Compare stable outputs, ignoring random IDs, signatures and timestamps.
