# 06 | Dashboard specification

[Roadmap](../PLAN.md) · [API and events](05-Contracts.md) · [Demo](08-Submission.md)

## Design for the demonstration

The audience should be able to answer three questions at a glance. Who is acting? Why was the action allowed or refused? What changed as a result? Open the current task from the network, follow a signed handoff to its evidence, then open the affected profile without losing the task filter.

Use a deep navy page (#081321), raised surfaces (#102237), high-contrast pale text (#EAF4FF) and cyan actions (#50DFF2). Reserve amber for warnings and red for security incidents or destructive controls. Pair status colors with text and icons. Use a system sans-serif font, tabular numerals for scores and monospace for fingerprints. Test contrast, visible focus, keyboard access and reduced motion. Show a persistent **Synthetic data** label, explicit **Mock** or **Live** mode, connection status, global state and emergency stop.

Use an expanded side navigation on desktop and a compact menu on mobile. At narrow widths stack evidence beneath the timeline, switch dense tables to labelled rows and keep stop reachable. Aim for readable 360 px, 768 px and 1440 px layouts. No automatic full-screen modals or decorative animation during the demo.

## Routes and interactions

| Screen | First view | Interact and inspect | Empty or failure behavior |
|---|---|---|---|
| `/` Network Overview | Registered and active agents, running and completed tasks, open incidents, health and latest activity | Select a node for profile or an edge for its task. Update edge labels with assignment, signature and validation. Include a text list equivalent | No fake activity. Show first-task action, stopped state or stale-data timestamp |
| `/agents` Directory | Search, capability filter and cards with avatar, name, verified binding, owner, capabilities, reputation, availability, success and failure counts | Filter without losing search, register a test identity from a permitted role template, open a profile | Show no matches and clear filters. Display registration errors without leaking private material |
| `/agents/:id` Profile | ID, description, owner ID and name, registration date, public fingerprint, verification, status and stats | Expand public key, inspect allowed and restricted operations, chart and ledger, collaborations, reviews and linked incidents. Disable with consequence preview | Empty history explains neutral 50. Show reason for unavailable identity. Hide optional export until implemented |
| `/tasks` and `/tasks/:id` Workspace | Synthetic dataset preview, description, preset or weights, minimum quality and mode. Selected run shows progress and live timeline | Inspect discovery, selected agents, messages, validation, signed evidence and final report. Pause, resume, cancel, retry blocked work or start correction | Explicitly label no eligible candidate, invalid configuration, blocked provider, cancellation, late discard and quarantined work |
| `/lab` Security Lab | Three distinct controls for impersonation, fake reviews and bad work. Isolated test scope banner | Launch one run, inspect recorded checks and before/after scores, follow incident and audit links, rerun in fresh scope | Render pending, contained, escaped or inconclusive. Missing evidence cannot produce a green badge |
| `/audit` Audit Logs | Searchable chronological timeline, severity, timestamp, actor and summary | Filter by type, severity, task, agent and lab run. Open event detail and related records. Load more with stable cursor | No results state, reconnect marker, retry and clear filters |

### Workspace detail

1. Show the request and saved fixture first. Explain price, quality and speed units. Reject out-of-range inputs inline. Disable live mode when unavailable and explain why. Never offer an agent selector.
2. Display stage, responsible agent, latest committed step, elapsed time and allowed controls. Only mark a stage complete from persisted events.
3. For each discovery, show requester, requested capabilities, required operations, reputation floor, all candidates and rejection reasons. Display the selected agent's score breakdown and tie-break if applicable.
4. Each message drawer separates signature, freshness, authorization and validation. Show sender, recipient, task, timestamp, nonce, artifact digest, signature, safe payload and the correlated event. Avoid exposing sensitive context.
5. Render each check as submitted value, trusted value, evidence and decision. A failed validation replaces the report area with correction guidance. A successful report separates source facts, calculations, recommendation and caveats. Include a comparison table and the reason the runner-up lost.
6. Show per-participant reputation movement linked to the profile ledger. Keep unrelated lab activity out of normal task counts.

### Security Lab detail

Use buttons labelled **Run Impersonation Attack**, **Run Fake Review Attack** and **Run Bad Work Attack**. Show the test description, attacker, target, triggered defense, observed result, evidence, affected reputations and containment verdict. Link to the exact run. Disable duplicate submissions while starting. Poll run state if WebSocket delivery is unavailable.

| Scenario | Evidence the audience must see |
|---|---|
| Impersonation | Claimed ID versus authenticated actor, signature rejection, unchanged victim, attributable penalty and replay refusal |
| Fake reviews | One row per attempt, owner link, eligibility reason, zero unauthorized gains, penalties and remaining collusion limitation |
| Bad work | Authenticated message accepted, incorrect number alongside recomputation, quarantined result, no Reporter and correction state |

### Controls and failure handling

- Emergency stop is always visible, sends a direct operator command and waits for the backend receipt before claiming success. Avoid a blocking confirmation for stopping. Give global resume a separate deliberate confirmation. Display cancelled count and actor/time.
- If a stop request times out, show **Stop unconfirmed**, permit retry with the same idempotency key and refetch the gate. Never infer safety from a disconnected graph.
- Pausing displays the durable stage. Resuming explicitly rechecks eligibility. Cancel and disable identify lasting effects. A stale tab must refresh after conflict.
- After reconnect, merge events by sequence and refetch changed resources. Avoid duplicate toasts. Keep focus stable and use a polite live region for stage updates. Alert on security and control failures.
- Escape all task and model text. Render structured content through components. Do not inject model-provided HTML, execute links or render raw debugging objects.

## Implementation order and visual checks

Start with `frontend/src/api/client.ts`, `events.ts`, response types and the session shell. Build reusable StatusBadge, ScoreDelta, EventTimeline, EvidenceDrawer, AgentCard, DiscoveryTable, VerificationDiff and ControlBar components. Use an accessible SVG for the small graph and Recharts plus an equivalent ledger table for score history. Use deterministic avatar initials. Keep the graph still when idle.

Check desktop and phone widths, 200% zoom, keyboard-only flow, reduced motion, long names, 50 quotes, empty datasets, repeated clicks, reconnect, expired session, server error and a cancelled task opened after refresh. Validate shown numbers against the corresponding API records. Capture redacted evidence from the actual running application.

## Optional Trust Passport

The idea comes from the judge's need to understand a score without replaying every task. Offer a readable snapshot and JSON download with schema version, generated time, verified binding, fingerprint, owner, current score, verified achievements, capabilities, task statistics, incident summaries and recent ledger changes. Use only safe fields from the same profile projection. Label it local, point-in-time and unsigned unless platform verification has actually been implemented and tested. Do not claim external compatibility.
