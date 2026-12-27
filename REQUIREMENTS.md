# AgentTrust | Requirements and acceptance map

Source A is **Dumroo-Hackathon-2-AI-Agent-Network.pdf**, both pages. Source B is **Pasted text(20261227-165415).txt**, sections 1–18. A defines the contest. B specifies how this entry should implement it. Proposed filenames are relative to `backend/app/` unless a different folder is named.

**All rows start pending.** Each test ID resolves to a procedure in [07 · Verification](plans/07-Verification.md). Record actual pass, fail, blocked or skipped results against those IDs. A written plan, a screenshot of a button or a mocked model response alone cannot establish a live result.

## A · Official statement

| ID | Page and requirement | Implementation or deliverable | Proof |
|---|---|---|---|
| A01 | 1 · Three legitimate agents on one task, attackers additional | registry.py, runtime.py, workflow.py, lab.py | V01, V09, V22 |
| A02 | 1 · Profiles show skills, owner and permitted actions | registry.py and Directory/Profile | V01, V02, V28 |
| A03 | 1 · Agents find suitable partners without human choice | discovery.py, Analyst and Verifier decisions | V07, V08, V09 |
| A04 | 1 · Three agents jointly complete one real task | suppliers.py, verifier.py, reporter.py | V09, V10, V12 |
| A05 | 1 · Prove identities and earn trust, allow gains and losses, explain cheating resistance | identity.py, messages.py, reputation.py, reviews.py, SECURITY.md | V03, V04, V13, V14, V17, V19 |
| A06 | 1 · See actions and reasons, stop at any time | audit.py, controls.py, Workspace and global stop | V23, V24, V25, V26, V29 |
| A07 | 1 · Scope intentionally, explain omissions | HACKATHON_REPORT.md | V36 |
| A08 | 1 · Optional original feature and origin, zero bonus points | Passport projection and report origin note if shipped | V37 |
| A09 | 2 · Judge-runnable impersonation | lab.py, Lab and attack command | V18, V22 |
| A10 | 2 · Judge-runnable fake reviews from extra accounts | lab.py, reviews.py, Lab and attack command | V19, V22 |
| A11 | 2 · Judge-runnable accepted task with falsely completed poor work | lab.py, verifier.py, Lab and attack command | V20, V22 |
| A12 | 2 · For each, report attempt, response, bad agent’s reputation and any breach with explanation | attack evidence, SECURITY.md, one-page report | V21, V30, V36 |
| A13 | 2 · Working code, setup and instructions for each attack | release tree, README.md and clean installation | V22, V35 |
| A14 | 2 · Short demo showing teamwork and all attacks | DEMO_SCRIPT.md and playable demo | V36 |
| A15 | 2 · One page with design, results, omissions and why, AI uses, mistakes, changes or rejections | HACKATHON_REPORT.md with inline AI summary, AI_LOG.md holds details | V36 |
| A16 | 2 · Finalists explain code and modify it within 15 minutes | TECHNICAL_INTERVIEW.md and timed rehearsal | V38 |
| A17 | 2 · AI allowed, test accounts and made-up data only | synthetic fixtures, bounded input, provider policy | V10, V12, V33 |
| A18 | 2 · No real contacts, real spending or public posts by agents | runtime tool allowlist and offline default | V32, V33 |
| A19 | 2 · No submitted passwords or API keys | config.py, ignore rules, release inspection | V31, V35 |
| A20 | 1–2 · 24-hour event and scoring priorities | PLAN.md milestones and submission record | V36, V39 |

## B · Detailed build brief

| ID | Sections and scope | Planned location | Proof |
|---|---|---|---|
| B01 | 1–3 · Functional local full stack, modular monolith, selected stack, offline and live AI, env example | app/main.py under backend, frontend/src, config.py, llm.py | V09, V12, V32, V35 |
| B02 | 4 · All profile fields, generated unique key pair, public-only registry and verification badge | registry.py, identity.py, Profile | V01, V02, V31 |
| B03 | 4 · Signed sender, recipient, task, payload, timestamp, nonce, signature. Reject unknown, stale, forged, reused or misrouted envelopes | messages.py and nonce constraint | V03, V04, V05, V06 |
| B04 | 5 · Task description, skills, permissions, reputation floor and availability. Ranked choices and exclusion reasons visible | discovery.py and Workspace | V07, V08, V29 |
| B05 | 6 · Analyst interprets and calculates, Verifier checks independently and initiates reporting, Reporter separates facts, calculations and recommendations | runtime.py, suppliers.py, verifier.py, reporter.py | V09, V10, V11, V12 |
| B06 | 6 · Ten-step signed workflow, changing datasets and tasks, trusted arithmetic, complete audit | workflow.py, messages.py and audit.py | V09, V10, V29, V34 |
| B07 | 7 · Bounded configurable trust, evidence ledger, trusted updates only, no double counting | reputation.py, database constraints | V13, V14, V15 |
| B08 | 7 · Completed collaboration, participant and identity checks, no self/duplicate/same-owner gain, cap, log every outcome, owner limitations | reviews.py, SECURITY.md | V16, V17, V19, V36 |
| B09 | 8 · Forged name and ID, unaffected victim, attributable penalty, unknown attacker and valid-message replay | lab.py, identity.py, Lab | V04, V05, V18, V30 |
| B10 | 8 · Alternate accounts, self, absent collaboration, duplicate and invented task attempts | lab.py, reviews.py and Lab | V16, V17, V19, V30 |
| B11 | 8 · Validly signed fabricated analysis, exact discrepancy, quarantine, correction, no report, limits | verifier.py, workflow.py and Lab | V11, V20, V30 |
| B12 | 9 · Inspect tasks, messages, reasons, reputations and incidents. Pause, resume, cancel, disable and stop globally | controls.py, audit.py, UI | V23, V24, V25, V26, V29 |
| B13 | 9 · No post-cancel actions, messages or late commits. Actor and time. Explicit human restart | workflow.py, controls.py and persistent gate | V23, V25, V26, V27 |
| B14 | 10 · Responsive dark interface, overview metrics, interactive graph, searchable directory, profile and chart | frontend/src/pages and components | V28, V34 |
| B15 | 10 · Task timeline, three real attack controls with evidence, searchable audit with severity | Workspace, Lab and Audit | V29, V30, V34 |
| B16 | 11 · After core only, readable and JSON Trust Passport, optional platform signature | passport.py and Profile | V37 |
| B17 | 12 · Twelve module responsibilities, eleven required data models, constraints, atomic writes and meaningful errors | [02 · Architecture](plans/02-Architecture.md) | V01, V06, V15, V27, V32 |
| B18 | 13 · All REST operations, Swagger/OpenAPI and real-time WebSocket with actual backend | [05 · Contracts](plans/05-Contracts.md) | V29, V30, V32, V34 |
| B19 | 14 · Automated critical tests, independent controls, one command, deterministic mode and conditional live integration | backend/tests, frontend tests, attack runner | V01–V35 |
| B20 | 15 · README, architecture, security, AI log, one-page report, demo script and interview guide | [08 · Submission](plans/08-Submission.md) | V35, V36, V38 |
| B21 | 16 · Read PDF, roadmap and traceability, choose architecture, initialize repository before implementation, nine phases with checks | PLAN.md, this file and [01 · Execution](plans/01-Execution.md) | V39 |
| B22 | 17–18 · Prioritize the rubric, implement and verify actual application during build, disclose incomplete work | release gate and documented evidence | V09, V22, V35, V36, V39 |

## How to close a row

Add an evidence link to the corresponding result in the test record. Mark a row passed only when every applicable check passes on the release candidate. If a live key is unavailable, mark the live test skipped and the live capability unverified. Keep optional work separate. Record a partial outcome for any mixed row and explain the gap. Never silently remove an acceptance criterion to make the table green.
