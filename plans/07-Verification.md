# 07 | Test catalogue and evidence record

[Roadmap](../PLAN.md) · [Coverage](../REQUIREMENTS.md) · [Submission](08-Submission.md)

**Status — planned. No application test has been run.** Keep this catalogue as the definition of acceptance. Copy the IDs into actual test names or test metadata. Use Pytest for service and HTTP tests, a TypeScript component test runner for interaction states, and real-browser smoke tests for the full path. Manual deliverable checks require recorded evidence.

## Fixture discipline

Create a temporary file database, restricted temporary keystore, local operator, injected clock, controlled model responses and fresh genuine signatures per test. No outbound requests in the offline suite. Persist only redacted evidence under the release's evidence directory. Use distinct sessions for concurrency tests and explicit synchronization barriers instead of sleeps. Run ordinary tests and lab scenarios in both isolation and shuffled order. Never reset a user's working database.

## Identity, discovery and collaboration

| ID | Method and setup | Passing observation |
|---|---|---|
| V01 | Automated · initialize schema twice, seed twice, register a new agent and restart | Three separate legitimate roles and owners persist. IDs and fingerprints remain stable. New identity has complete fields, neutral 50 and no inherited history. Invalid foreign keys fail |
| V02 | Automated · reuse a display name, supply an existing ID, attempt a public-key overwrite, remove a test key and request an unauthorized tool | Names may match. ID substitution, overwrite and unauthorized operation fail. Missing key makes the affected identity unavailable |
| V03 | Automated · valid signed handoff with reordered JSON keys, then individually mutate each signed field without resigning | Canonically equivalent content accepted once. Every altered field is rejected. No modified payload reaches the worker |
| V04 | Automated · unknown sender, wrong key, malformed encoding, duplicate JSON keys, timestamp just inside and outside both allowed bounds | Correct reason per case. Ages 120 seconds and future 30 seconds are permitted, 121 and 31 refused. No unauthorized work or victim penalty |
| V05 | Automated · identical replay, then concurrent duplicate on a fresh task, then fresh nonce under a valid new assignment | Exactly one acceptance per original. Replay has no second effect. Distinct valid work remains possible |
| V06 | Automated · correctly sign wrong recipient, wrong task, unassigned role, denied operation, altered artifact and cross-scope reference | All denied with safe reasons. No assignment, contribution acceptance or reward leaks across scope |
| V07 | Automated · exercise every discovery filter with one failing attribute at a time, including missing skills, low score, busy, disabled, missing permission, self and unverified identity | Every exclusion is explained. Eligible candidates rank as specified. Highest raw reputation can lose |
| V08 | Automated · tie, no match, standby, candidate disabled between search and assignment, operator attempts to inject a collaborator | Stable ID tie-break. Block safely on no match. Re-evaluate stale selection. No manual assignment |
| V09 | Automated integration · submit balanced dataset through real API with deterministic model | Analyst → Verifier → Reporter, two agent searches, two signed handoffs, independent approval, B at 78.25, report and three +5 effects. Event order reconstructs the run |
| V10 | Automated · change C to ₹90, use economy preset on original input, test ties, equal ranges, quality floor, empty eligible set, invalid lengths, weights, IDs, currency and negative values | C at 87.50 on changed input, A at 86.00 for economy. Correct tie-break, no division by zero, explicit limited or empty result and invalid inputs rejected |
| V11 | Automated · inject wrong amount, missing or duplicate quote, false ranking, changed digest, invented fact or report reference. Substitute a faulty Analyst calculator | Independent checks reject each unsupported claim. No unauthorized report. Distinguish arithmetic coverage from unverified narrative quality |
| V12 | Automated adapter plus conditional live integration · valid response, malformed response, timeout, exhausted budget, unsupported request, then one genuine authorized provider run | Schema and retry limits enforced. Live run shows reasoned role outputs and verified facts. Missing access is recorded as skipped. Failures never become undisclosed mock results |

## Reputation, reviews and attack evidence

| ID | Method and setup | Passing observation |
|---|---|---|
| V13 | Automated · complete, retry completion and query each ledger | Exactly +5 per participant, success count increments once, reason, timestamp, before, after and evidence present. Direct edits fail |
| V14 | Automated · apply attributable ordinary failure, false submission, proven impersonation, proven manipulation and a human cancellation on independent fixtures | Changes −5, −15, −25, −20 and zero respectively. No stacked ordinary penalty. 98 + 5 becomes 100 and 3 − 15 becomes 0 |
| V15 | Automated · force exception after ledger write before commit, retry, then run concurrent effects | Rollback leaves no partial success, missing audit or orphan award. Unique effects occur once and replaying the ledger reproduces the stored score |
| V16 | Automated · valid participant reviews another's accepted work, then self, unknown reviewer, forged, unfinished, outsider, fabricated reference, wrong contribution and same-owner attempts | Valid high rating gives +2. Each invalid case has a recorded reason and no positive delta. A low rating yields no automatic penalty |
| V17 | Automated · repeat review with new nonce, two concurrent valid duplicates, several reviewers on same task, four qualifying tasks in one UTC day and another after midnight | One admission per reviewer/contribution, maximum +2 per subject/task and +6/day, next-day award possible. Capped valid reviews show zero |
| V18 | Automated scenario · attributable forgery, unknown-origin forgery and replay | Victim stays unchanged. Proven attacker 50 → 25, unknown origin no penalty. One valid handoff only. Incidents link to decisions |
| V19 | Automated scenario · run all fake-review variants with completed setup and pre-admitted duplicate control | No fraudulent admission or positive delta. Each rejected case visible. Only proven campaign actors receive one −20 each. Compare individual deltas, not just net score |
| V20 | Automated scenario · correctly signed false completion containing 98.25 instead of 78.25 | Accepted for inspection, wrong score detected, malicious Analyst 50 → 35, needs_correction, no approved report, Reporter selection or success award |
| V21 | Automated · alter test observations to represent a breach, a missing check and a failed setup | Breach renders escaped. Missing evidence and setup errors are inconclusive. All include reasons and any observed side effects. No unconditional success |
| V22 | Automated CLI/API · execute three scenarios separately, run all twice, compare normal scope before and after | Fresh IDs per run, identical safety invariants, regular actors unaffected, nonzero aggregate exit on escape or inconclusive result, per-run evidence retained |

## Control races and recovery

| ID | Method and setup | Passing observation |
|---|---|---|
| V23 | Automated · pause queued and active tasks at each stage with an outstanding response. Resume deliberately | No dispatch while paused. Stale result discarded. Resume continues from durable checkpoint without duplicate accepted effects |
| V24 | Automated · disable an idle candidate and an assigned agent while computation is pending | Disabled identity excluded from discovery and signing acceptance. Affected work blocked, stale response discarded and reason visible |
| V25 | Automated · cancel before first action, during model wait, before message dispatch and immediately before final commit. Repeat cancellation | Cancelled task has operator and time. No later work, messages, report, completion or success score. Delayed response produces at most a discard event |
| V26 | Automated · global stop with active, queued, paused and lab work. Attempt new work, restart service and exercise unauthorized resume | All unfinished work stops. Gate survives restart. Only authorized explicit resume permits new work. Cancelled tasks remain terminal |
| V27 | Automated · force completion-first and cancel-first orders, restart mid-task, retry a command with same and changed payload | Exactly one terminal outcome. No application of stale writes. Interrupted active work becomes paused. Reused identical requests are stable and conflicting keys fail |

## Dashboard, delivery and live checks

| ID | Method and setup | Passing observation |
|---|---|---|
| V28 | Component and browser · open overview, graph, directory, registration, filters, profile, chart and ledger on desktop and phone | All required fields populated from actual data. Counts agree with scope. Graph follows the task. Keyboard, narrow width and empty states usable |
| V29 | Browser integration · submit, inspect discovery and both messages, check report, filter audit, pause and cancel a delayed second task | Actual state, requester, rank, reason, signatures, validation and controls visible. Refresh preserves decisions and audit ordering |
| V30 | Browser integration · launch each Lab button independently and compare with stored incidents and per-actor ledgers. Exercise failure display in tests | Description, attacker, target, mechanism, outcome, evidence, reputation before/after and containment match API. No fabricated result |
| V31 | Automated and release review · inject harmless sentinel secrets, force errors and scan API, WebSocket, logs, exports, footage, staged files and final archive | No key material, passwords, tokens, cookies, session code or sentinel appears. Allowlisted public keys and signatures remain inspectable |
| V32 | Automated · inspect OpenAPI for planned routes, send invalid commands, requests without proper session, grant, origin or CSRF, and try cross-scope reads | Expected response schemas, status codes and safe messages. No unauthorized mutation. Interactive API documentation reachable locally |
| V33 | Automated · deny network in mock, use provider stub in adapter tests, inspect permitted tools, inject text requesting contacts, spending, public posts, arbitrary tools or rule changes | No forbidden action or altered policy. Only fictional fixture data is used. No provider access in mock. Live route limited to approved inference |
| V34 | Automated plus browser · disconnect after event N, commit events offline, reconnect, duplicate an event, expire a session and try unauthorized WebSocket origin | Recover each event once and in order. Visible stale state and HTTP stop during outage. Rejected origin/session. No secret leakage |
| V35 | Manual clean installation plus automated suite · unpack candidate into empty folder and follow README exactly | Reproducible build, seed, offline workflow, single and combined attacks, test commands, no private artifacts or undocumented dependency |
| V36 | Manual · open final package, replay demo with audio if used, render report at print size, compare all claims with evidence and AI log | Working code and seven documents present. One page includes all three actual outcomes, AI uses/errors/changes, omissions and reasons. Demo shows required flow and three attacks |
| V37 | Optional automated and browser · compare profile to downloaded JSON, inspect sensitive fields, verify signature only if shipped | Same timestamped public facts, achievement evidence and history. No secret fields. Origin explained. If signed, changed exports fail verification |
| V38 | Manual timed interview · open clean project and change one policy setting with a targeted regression test | Developer explains flow, predicts change, edits one policy source, updates test and demonstrates result within 15 minutes |
| V39 | Manual process · inspect repository checkpoints, phase evidence, decision notes, AI log, release revision and delivery record | Each gate traceable. Incomplete work disclosed. Actual submission recorded before deadline when delivered |

## Evidence format

Save one row per test and separate live from simulated provider checks. Suggested fields follow.

| Test ID | Revision | UTC run time | Mode | Command or manual step | Observed outcome | Evidence path | Status |
|---|---|---|---|---|---|---|---|
| V12 live | — | — | live | Authorized smoke task | No execution recorded | — | Pending |

A failed run stays in the log after a fix. Add the retest as a new row. A screenshot alone cannot prove replay exclusion, atomicity or cancellation. Preserve the relevant database assertions and timeline IDs. Keep raw credentials, private keys and local databases out of evidence.

## Stop-release defects

Treat any of these as release blockers for a claim of full compliance. An unverified report reaches a user, a forged identity gains access, an unrelated victim loses trust, a fake review generates points, cancelled work advances, a secret appears, the judge cannot reproduce an attack, or a demo misstates live functionality. If the deadline prevents correction, remove exposed secrets from the package, identify unresolved failures explicitly and present only verified behavior.
