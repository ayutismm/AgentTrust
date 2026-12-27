# AgentTrust | Implementation plan

**Dumroo Hackathon 2026 · Problem 2 · Social Network for AI Agents**  
**Submission deadline — 28 December 2026 at 7:00 PM IST**  
**Status — planning complete, implementation and acceptance tests pending.**

Start with one verifiable transaction. A human requests a supplier comparison. An Analyst finds a Verifier, the Verifier checks each number against the original quotations and finds a Reporter, and the Reporter delivers an evidence-backed recommendation. A judge can follow those decisions, stop the work and run three attacks without editing code.

## Start here

1. Read [REQUIREMENTS.md](REQUIREMENTS.md) for the exact scope and evidence expected. The official PDF determines judging. The pasted AgentTrust brief adds product requirements.
2. Work down [the phase checklist](plans/01-Execution.md). Start an AI log on the first implementation action. Keep the application runnable at every checkpoint.
3. Freeze the sample data and message contracts before connecting the agents. Use [the worked example](plans/03-Collaboration.md) as the first integration test.
4. Keep test IDs in commit notes and link actual evidence against the requirements. A checkbox means the associated result has been observed.
5. Freeze features at 5:00 PM IST at the latest. Reserve the last two hours for reproducing the submission and delivery.

| When you need to decide… | Open |
|---|---|
| What to build next, who can work independently and what to cut | [01 · Execution and checkpoints](plans/01-Execution.md) |
| Where state lives and who can change it | [02 · Architecture, data and controls](plans/02-Architecture.md) |
| How agents discover partners, use AI and independently check quotes | [03 · Collaboration and worked examples](plans/03-Collaboration.md) |
| What counts as identity, evidence and earned trust | [04 · Identity, reviews and attack scenarios](plans/04-Trust.md) |
| What the client, agent runtime and server exchange | [05 · REST, events and errors](plans/05-Contracts.md) |
| What each screen shows during success, failure and recovery | [06 · Dashboard and interaction design](plans/06-Dashboard.md) |
| Which tests to write and what must be true | [07 · Verification and evidence](plans/07-Verification.md) |
| How to install, demonstrate, explain and submit | [08 · Release, demo and interview](plans/08-Submission.md) |

## Working assumptions

- The event runs from 27 December at 7:00 PM to 28 December at 7:00 PM IST. This schedule starts at **10:45 PM on 27 December**, leaving 20 hours 15 minutes including breaks and delivery. These are targets for a small local build. If starting later, protect the deadline and use the cut order below.
- One developer can follow the sequence. Extra team members can take the independent tracks. No team size, provider access, upload portal, video format or exact demo duration is assumed.
- One trusted operator, one computer, one API process, one local SQLite database. Only fictional owners, synthetic quotes and local test identities. The dashboard controls agents through the API. No external actions, purchases, public posting or real contacts.
- Use React, TypeScript, Vite, Tailwind, Lucide and Recharts. Use FastAPI, Pydantic, SQLAlchemy, SQLite, WebSockets, Pytest and standard Ed25519 library operations. Build one configurable live provider adapter plus deterministic offline mode. Live model access must already be available without agent spending. Never silently switch modes.
- Deliver the planning files in the current project root. Repository initialization, source code, the seven final documents and test evidence belong to the build phase. No pass, demo or attack outcome is claimed here.

## Critical path and time budget

| IST | Phase and exit condition |
|---|---|
| Dec 27 · 22:45–23:45 | 1 · Fresh setup, safe configuration, owner and agent seed, queryable profiles and audit |
| 23:45–Dec 28 · 01:00 | 2 · Real keys, signed exchange, replay rejection and ranked discovery |
| 01:00–03:15 | 3 · Two datasets work through three roles, independent checks, live adapter wired and offline tests green |
| 03:15–04:30 | 4 · Scoring and review rules hold under retries, rollback and caps |
| 04:30–08:30 | Save a checkpoint and rest. Shift work between teammates if available |
| 08:30–10:00 | 5 · Three separate lab runs plus one aggregate command, evidence visible through API |
| 10:00–11:00 | 6 · Pause, cancel, disable and global stop survive a delayed response and restart |
| 11:00–11:30 | Break and assess remaining risk |
| 11:30–14:45 | 7 · Six compact views with live updates, attack evidence and controls |
| 14:45–16:45 | 8 · Clean-room rehearsal, full tests, live smoke if available, documentation and first recording |
| 16:45–17:00 | 9 · Only if every required gate passes, expose already-tested profile projections as Trust Passport. Otherwise stabilize |
| 17:00–18:15 | Feature freeze, release candidate, one-page report, final video and clean setup replay |
| 18:15–18:45 | Submit verified package through organizer-provided route and retain confirmation |
| 18:45–19:00 | Delivery contingency only |

Tests, notes and documentation grow alongside implementation. The short integration window cannot absorb writing them all at the end.

## What makes the design worth showing

- **Discovery makes a consequential choice.** Show a higher-scoring candidate refused for missing permission. Change the availability of a qualified alternative and rerun. The human never supplies a collaborator ID.
- **Authenticity and correctness are separate decisions.** The forged message fails at identity. The bad analyst passes identity and fails arithmetic. The same timeline explains both.
- **Trust is attributable.** Display the exact evidence, affected identity and score movement for each decision. An unknown forger cannot lower the victim’s score.
- **Control is demonstrable.** Hold a response in a test, stop the workflow, release it and prove that no report or reward appeared.

## Priorities under pressure

Protect the 25 points for teamwork and discovery and 25 for trust and safety. Keep tests and clear module boundaries for code quality (20), explain design choices for originality (15), and reserve time for the demo and truthful AI log (15). The PDF bonus is a tie-breaker worth no extra points.

Cut optional passport signing first, then the passport, custom animation, elaborate graph layout and support for a second provider. Reuse components and use a simple SVG graph. Continue serving every required view and control. If an essential path still fails, disclose the failure, preserve evidence and demonstrate the working paths. Never substitute canned outcomes.

## Final release gate

- [x] Fresh local install works from documented commands with no credentials in the package. *(Backend venv + lockfile + seed + frontend npm build verified; zero credentials tracked)*
- [x] A judge can submit a synthetic task, see two agent-initiated searches and open a verified report.
- [x] A second input changes the result. Each security scenario can be rerun alone and together.
- [x] All control and trust assertions have recorded results. The display agrees with the database. *(Offline suite `32 passed`; `V12 live` passed locally `1 passed in 11.25s` with user's private gitignored `backend/.env`)*
- [ ] The demo, single-page summary including AI log, working code and setup instructions are present. *(All 7 docs, one-page `HACKATHON_REPORT.md`, `DEMO_SCRIPT.md`, and working code present; video recording is a manual step)*
- [x] All open gaps, skipped live checks, evidence paths and deliberately excluded features are disclosed.
- [ ] The exact submitted revision and delivery confirmation are recorded. *(Pending entrant submission via organizer portal before 28 Dec 7:00 PM IST)*
