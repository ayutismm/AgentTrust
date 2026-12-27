# 02 | Architecture, storage and human control

[Roadmap](../PLAN.md) · [Workflow](03-Collaboration.md) · [Interfaces](05-Contracts.md)

## Minimum deployable design

Use one FastAPI process on loopback, a built React client served by that process for the demo, an in-process task runner and one SQLite file. Development uses the Vite proxy for API and WebSocket requests. Run one worker only. Separate processes would need shared scheduling and locking beyond this local design.

```mermaid
flowchart TD
    Human["Local operator"] --> UI["React dashboard"]
    UI --> API["REST and operator session"]
    API --> Control["Controls and global gate"]
    API --> Runner["Workflow coordinator"]
    Runner --> Actors["Analyst, Verifier, Reporter"]
    Actors --> Tools["Permitted tools and model adapter"]
    Actors --> Gateway["Discovery and signed messages"]
    Gateway --> Policy["Identity, permissions and trust"]
    Policy --> DB["SQLite and ordered audit"]
    Control --> DB
    Runner --> DB
    DB --> Feed["Committed events"]
    Feed --> UI
```

The operator can start, inspect and stop. Each agent runtime owns its signing operation. A model proposes structured work. The backend alone decides whether a tool may run, a handoff may advance or a score may change. The lab uses the real services in a separate scope. A shared process is a demo trust assumption. It offers no isolation from a compromised host or arbitrary Python code.

## Proposed code boundaries

| File within backend/app | Responsibility |
|---|---|
| main.py, api.py, schemas.py | App factory, typed routes, operator authorization, validation and sanitized response schemas |
| config.py, db.py, models.py, seed.py | Environment, sessions, constraints, schema version and idempotent fixtures |
| registry.py, identity.py | Owner, capabilities, allowed and denied operations, key binding and proof of possession |
| discovery.py | Candidate filtering, rank calculation, explanations and assignment recheck |
| messages.py | Envelope validation, signature checks, nonce reservation and accepted-message routing |
| runtime.py, llm.py | Per-role context and tools, live adapter, deterministic adapter and time budget |
| workflow.py, controls.py | State transitions, version checks, task workers and human commands |
| suppliers.py, verifier.py, reporter.py | Primary computation, independent check and verified report assembly |
| reputation.py, reviews.py | Evidence-linked score changes, reviewer eligibility and award caps |
| lab.py, attacks.py | Isolated scenarios and command entry point |
| audit.py, events.py | Redacted audit records, event cursor and WebSocket replay |
| passport.py | Optional export of approved fields only |

Keep API handlers thin. One service function owns each write transaction. JSON schemas, fixtures and error codes are shared contracts. Keep role implementations simple functions or small classes. Avoid distributed queues, separate services, vector databases and blockchain.

## Storage contract

Use server-generated UUIDs except for the ascending audit cursor. Store timestamps as UTC with a consistent precision. Enforce foreign keys on each SQLite connection. Store integer basis points for calculated values. Store validated compact JSON snapshots for evidence. Index common filters. Keep private keys outside database rows.

| Table | Important columns and invariants |
|---|---|
| owners | id, scope_id, display_name, created_at. Immutable simulated owner binding during a run |
| agents | id, scope_id, owner_id, name, description, public_key unique, verification_state, status, availability, reputation CHECK 0–100, successes, failures, registered_at, version. Names may repeat |
| agent_capabilities | agent_id + capability unique |
| agent_permissions | agent_id + operation unique, effect allow or deny. Deny by default |
| tasks | id, scope_id, operator_id, creation_key, parent_task_id nullable, description, frozen_dataset, input_digest, weights, quality_floor, policy_version, mode, state, checkpoint, revision, result_ref, created_at, updated_at, reason. Unique operator + creation key |
| task_participants | task_id, agent_id, role, assigned_at, contribution_ref. Unique task + role and task + agent for this three-role pipeline |
| discoveries | id, task_id, initiator, request, policy_version, candidates_with_reasons, chosen_id nullable, timestamp |
| messages | id, task_id, sender_id, recipient_id, kind, canonical_payload, signature, nonce, signed_at, digest, accepted_at. Unique sender_id + nonce |
| contributions | id, task_id, actor_id, kind, input_digest, payload, status, source_message_id, created_at. Approved snapshots immutable |
| validations | id, contribution_id, verifier_id, input_digest, decision, discrepancies, approved_snapshot_ref, timestamp |
| verified_reviews | id, task_id, reviewer_id, subject_id, contribution_id, rating, evidence, created_at. Unique reviewer + contribution |
| review_attempts | id, authenticated_actor nullable, claimed_task_ref, target_ref, reason, accepted_review_id nullable, timestamp. Allow nonexistent references as untrusted text |
| reputation_events | id, agent_id, before, requested_delta, applied_delta, after, reason, task_id or incident_id, evidence_ref, policy_version, created_at, unique effect_key |
| security_incidents | id, scope_id, task_id nullable, claimed_id_text, attributed_actor_id nullable, category, severity, evidence, disposition, timestamp |
| audit_events | seq ascending, scope_id, task_id nullable, actor_kind, actor_id, type, severity, reason_code, summary, evidence_ref, correlation_id, timestamp |
| system_state | single row with stopped, epoch, operator_id, changed_at. Persists over restart |
| lab_runs | id, scope_id unique, scenario, execution_state, observations, before_after, verdict, evidence_refs, created_at |
| request_receipts | operator_id + command + idempotency_key unique, body_digest, linked_resource and result. Conflicting reuse fails |

Use composite scope checks for every lookup and join. Reject cross-scope IDs before mutation. Scope the API, event feed and score aggregations. Index events by task and sequence, incidents by scope and time, scores by agent and time and tasks by state. Prevent direct score, public-key overwrite and ownership reassignment via request schemas. Generate response models explicitly.

## Atomic changes

1. **Registration** — generate and save a private key in a local restricted runtime store, prove possession against a challenge, insert owner link, public identity and audit together. Remove only a newly created orphan key on failure. If an existing key is missing at restart, mark the identity unavailable. Never silently regenerate a key on a trusted ID.
2. **Handoff** — validate, acquire the short write guard, recheck current gate and assignment, reserve unique nonce, insert accepted envelope, contribution, checkpoint and audit together. If the transaction fails, roll it back. Log rejected attempts in a separate committed decision with no accepted work.
3. **Review** — serialize eligibility, duplicate and cap checks with review insertion, ledger change and audit. Record denials even when insert conflicts occur. An idempotent retry has the original effect once.
4. **Completion** — atomically save the approved report reference, completed state, role success counters, per-agent score effects and audit. Post-completion reviews are separate transactions. A retry cannot double award.
5. **Incident** — record the rejected artifact, discrepancies, task outcome, authenticated penalty and audit together. A claimed victim ID is never sufficient attribution.

Use a single application write guard and short database transactions, with unique constraints as a second guard. Never await a model or a browser while holding the guard. Publish events only after commit. If publishing fails, clients replay the database log.

## Workflow and control rules

```mermaid
stateDiagram-v2
    [*] --> queued
    queued --> analyzing
    analyzing --> verifying
    verifying --> reporting: approved snapshot
    verifying --> needs_correction: mismatch
    reporting --> completed: guarded commit
    needs_correction --> cancelled: operator closes
    completed --> [*]
    cancelled --> [*]
```

The diagram shows the successful path and rejection branch. Control transitions below apply across stages. Keep the last durable checkpoint separate from the visible state.

| Trigger | Atomic change | Next action |
|---|---|---|
| Create | Validate inputs and active gate, save queued task, initial revision and event | Discover Analyst |
| No candidate or unresolvable model error | Mark blocked with reason and checkpoint | Operator can request retry after conditions change. Discovery runs again automatically |
| Pause queued, analyzing, verifying or reporting | Increment revision and save paused plus checkpoint | Stop new dispatches. On explicit resume, recheck eligibility and continue from last committed step |
| Cancel any unfinished task, including paused, blocked or needs_correction | Increment revision, set cancelled, actor, time and reason | Terminal. Repeat returns same state. Completed tasks reject cancellation |
| Disable agent | Increment agent version, mark disabled, invalidate affected active work and mark unfinished dependent tasks blocked | Exclude from discovery and sending. Start a new task if already accepted work is invalidated. No silent substitution |
| Bad analysis | Quarantine, mark needs_correction, record evidence and penalty | No Reporter. Offer a new linked task with automatic discovery using only the original input |
| Emergency stop | Persist stopped, increment epoch, cancel all unfinished tasks across scopes, abort unfinished lab runs and record actor/time | Reject new work, reviews, retries, lab runs, assignments and dispatches. Allow read-only inspection |
| Human global resume | Clear stopped and increment epoch under operator authentication | Accept new tasks only. Cancelled tasks stay cancelled |
| Restart | Read stopped flag first. Convert interrupted active tasks to paused with a new revision and recovery reason. Mark interrupted lab runs inconclusive | Require explicit human resume or fresh run. Never replay old model calls on startup |

## Race test that matters most

Capture task revision, global epoch and assigned agent versions at dispatch. Under the same guard as cancellation, authorize and start each action. Immediately before each message, tool call, model request, validation, reward and final write, check those tokens, the expected state and the live permissions. On return, repeat the check before committing. On mismatch discard output and allow only a sanitized discard event. Attempt cooperative cancellation of pending work. An already transmitted model request may finish remotely. Its output cannot advance local state.

If completion acquires the guard first, cancellation returns an explicit already-finished conflict. If cancellation commits first, no later success is legal. Test both orders with synchronization barriers. Review history for already completed work remains visible during a stop.

Implementation reference — [SQLite foreign key enforcement](https://www.sqlite.org/foreignkeys.html). Verify enforcement in the test connection and runtime connection.
