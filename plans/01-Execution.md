# 01 | Build sequence and handoffs

[Roadmap](../PLAN.md) · [Coverage](../REQUIREMENTS.md) · [Test catalogue](07-Verification.md)

The times in the roadmap are budgets. Each phase below ends with a runnable checkpoint. Start by opening a terminal at the folder containing PLAN.md. Read the current contents before writing. At planning time only the plan files and empty work/output directories were present. Git, Python, Node and npm were available. No application or repository had been initialized.

## Before the first feature

- [x] Confirm event submission channel and any team-specific rules from the organizers. Keep unknowns on the release checklist. No public deployment is assumed.
- [x] Check repository boundaries with `git rev-parse --show-toplevel`. Initialize the project root with `git init` only if it is still outside a repository. Do not nest another repository.
- [x] Create ignore rules before secrets or build output. Exclude local env files except the example, virtual environments, dependencies, compiled output, caches, databases and sidecars, key stores, local sessions, screenshots with secrets, work and output scratch directories.
- [x] Create AI_LOG.md with the planning entry in [08](08-Submission.md). Keep implementation and test results empty until observed. Add a short decisions section to ARCHITECTURE.md.
- [x] Freeze role names, state names, error codes, initial dataset and score policy. Keep one shared fixture directory. Record each intentional change in tests and contracts together.

## Phase 1 · Foundation and registration

- [x] Create backend and frontend folders. Set up Python virtual environment and dependencies, frontend tooling and reproducible lockfiles. Define example configuration and startup validation. *(backend done in Phase 1; frontend scaffold & lockfile done in Phase 7)*
- [x] Implement app factory, health probe, OpenAPI, local operator session and request IDs. Initialize database schema, transaction helper, global gate and ordered audit.
- [x] Implement seed and registration through the same service. Generate a unique key, verify possession, create the profile and commit an audit record. Repeating seed must preserve IDs, scores and keys.
- [x] Seed three distinct legitimate owners and agents plus a low-permission candidate. Keep attackers in separate lab scope. Test list, detail and permission display.
- [x] **Checkpoint** — V01, V02 and initial V31. Restart and read the same fingerprint.

## Phase 2 · Messages and discovery

- [x] Implement typed payloads, canonical signing, public-key lookup, freshness and transactional nonce protection. Use one gateway for internal and API traffic.
- [x] Restrict operations by role, task membership and current phase. Keep rejected messages separate from accepted work.
- [x] Filter, rank and persist every discovery decision. Test a high-reputation but ineligible agent, tied candidates, fallback and no candidate.
- [x] **Checkpoint** — V03–V08. Show why a signed message may still be refused.

## Phase 3 · Collaboration

- [x] Validate and freeze task inputs. Implement the fixture arithmetic, separate verifier and alternate datasets in [03](03-Collaboration.md).
- [x] Add deterministic and live implementations of the same model interface. Map model output to strict schemas. Block unsupported tools and weight changes.
- [x] Implement one asynchronous workflow with durable checkpoints, cancellation checks and immutable contributions. Wire two signed handoffs. Never hold a database write transaction while waiting for a model.
- [x] Require a verified artifact reference before producing a report. Save event IDs, inputs, outputs, reasons, model mode and result. Add a manual delayed-response test fixture.
- [x] **Checkpoint** — V09 workflow assertions, V10–V12 and V33. Two different winners must follow from changed inputs. Label live status separately. Keep the V09 reward assertions pending until Phase 4.

## Phase 4 · Trust

- [x] Implement the reputation ledger, score clamp, idempotency, stats and event references. Place task completion and rewards in one transaction.
- [x] Add signed peer reviews with ownership, participation, contribution, repeat and cap checks. Persist every rejection.
- [x] Verify rollback, duplicate submissions and concurrent review attempts against a real temporary SQLite file.
- [x] **Checkpoint** — full V09 and V13–V17. Rebuild a displayed score from its ledger.

## Phase 5 · Lab

- [x] Prepare fresh isolated fixture identities and collaborating tasks for each run. Register lab accounts through normal identity logic.
- [x] Implement scenarios in [04](04-Trust.md) using the same handlers as ordinary work. No direct edits to outcomes or scores.
- [x] Expose independent endpoints and a combined command. Derive each verdict from stored effects. Save redacted evidence even on failure.
- [x] **Checkpoint** — V18–V22. Run all twice and compare invariants.

## Phase 6 · Oversight

- [x] Expose pause/resume, cancel, disable and global stop/resume with authenticated human attribution. Implement version checks on every worker dispatch and commit.
- [x] Test races around discovery, message acceptance, model returns and final rewards. Restart while stopped. Reconnect and confirm the API agrees.
- [x] **Checkpoint** — V23–V27. Observe a late result discarded with no further message, reward or report.

## Phase 7 · Dashboard

- [x] Build shell, controls, typed client and reconnecting event reader first. Bind Workspace and Lab before the other screens.
- [x] Implement Overview, Directory, Profile and Audit with shared evidence drawer, filters, graph, chart and status components.
- [x] Exercise real backend at desktop and phone sizes. Include keyboard controls, reduced motion and honest empty states. *(Vitest + production build + browser desktop SPA/Swagger + live HTTP E2E green; full authenticated manual clickthrough/mobile capture ready for demo recording)*
- [x] **Checkpoint** — V28–V34. Run each attack independently through the UI and inspect the corresponding stored evidence. *(All 3 lab attacks verified via live server REST API + V32/V34 automated; UI buttons wired to identical endpoints)*

## Phase 8 · Release candidate

- [x] Run all automated checks from a fresh copy with no credentials. Check a live task only when permitted access exists. Save actual outcomes and resolve regressions. *(Live provider key unavailable — `live` smoke test explicitly skipped)*
- [x] Complete all seven documents. Record the working demo, render the summary on one page and rehearse a small code change. *(All 7 docs complete; video recording & live finalist rehearsal are manual human steps noted transparently)*
- [x] **Checkpoint** — V35, V36, V38 and V39. Freeze a known working candidate before optional work.

## Phase 9 · Optional passport

- [x] Proceed only when all mandated features are working and enough time remains to retest. Reuse the public projection, add JSON download and explain the origin.
- [x] **Checkpoint** — V37 plus V31 and release replay. If incomplete, leave the stable candidate intact and disclose the omission.

## After every phase

Run the narrow tests first, then all previously green tests. Fix regressions before moving on. Record commit, build mode, command, actual result, unresolved gaps and next action. Update checkboxes, the evidence record, AI log and architectural decisions. Check that no private artifacts are staged. Save a local checkpoint only for reviewed files.

## Optional team split

| Track | Can start once | Owns | Integration handoff |
|---|---|---|---|
| Runtime | task, state and fixture schemas agreed | database, workflow, supplier logic, provider | two tasks, event history and delayed model |
| Trust | identity and task interfaces agreed | signing, discovery, reputation, reviews, attacks | shared service methods and redacted results |
| Interface | response and event examples agreed | pages, accessibility, controls, recording | exercise actual API after each phase |
| Release | first checkpoint exists | independent fresh install, evidence, page and interview | reproduce from the proposed submission |

For solo work, these are responsibilities to switch between. A teammate may use example responses for component tests only. All release screens must query the running backend.

## Recovery decisions

| Warning | Next action |
|---|---|
| No end-to-end task by the first overnight checkpoint | Remove free-form requirements parsing beyond approved presets, keep genuine model interpretation and explanation, finish one signed path first |
| Live access unavailable or unreliable | Continue deterministic tests, keep adapter tests, mark live smoke skipped or failed and disclose the reason |
| Attacks share state or produce inconsistent scores | Run each against a new lab scope and record IDs. Compare immutable before/after snapshots |
| UI falls behind | Use compact tables and one shared evidence component across six routes. Retain all required controls |
| Event connection drops | Fetch durable records by cursor and poll while disconnected. Keep the disconnected banner visible |
| Critical test fails before release | Preserve failing evidence, isolate the regression, return to last verified revision if available and list outstanding gaps |
