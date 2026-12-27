# 05 | REST, live events and errors

[Roadmap](../PLAN.md) · [Storage](02-Architecture.md) · [Dashboard](06-Dashboard.md)

These are proposed contracts for the build. Keep FastAPI response models authoritative. Generate or check matching TypeScript types from OpenAPI. Examples illustrate shape and omit real secrets, IDs and signatures.

## Access model

Bind locally to 127.0.0.1. Start a single operator session with a one-time locally generated code entered into the local UI. Keep the code out of the repository, logs, URLs and screenshots. Use a short-lived server-side session, HttpOnly SameSite=Strict cookie, exact origin checks and a session-bound CSRF header for state changes. Serve the demo under one origin. Restrict the dev proxy to that local origin. No wildcard credentials. Use secure cookies with TLS for any future remote access. Remote exposure is outside this plan.

Operator routes require the session. Never grant an agent an operator session. Internal agents invoke the same service functions directly with runtime identity context. A submitted signed envelope still needs all domain checks, even through the operator's test endpoint. Expose no general-purpose signing, score-edit or arbitrary tool route. Only the lab runner may set authenticated simulation provenance internally. Reject unknown request keys and bound sizes. Hide stack traces, raw model requests and secret fields.

## Route inventory

Prefix `/api/v1` unless otherwise shown. Use plural resources, UTC ISO timestamps and opaque IDs. Default lists to 25 items with a maximum of 100. Use cursor pagination. Every state-changing operator command takes an idempotency key. Returning the original result for the same body is safe. Reusing a key for a different body is a conflict. Signed envelopes additionally enforce nonce uniqueness.

| Method and path | Input or filter | Response and important rule |
|---|---|---|
| GET /health | none | API readiness, DB status and mode availability without secret values |
| POST /session, DELETE /session | local code on start | operator identity and CSRF bootstrap on start, invalidate on end |
| GET /network | normal scope | agent counts, task counts, incident counts, health, active edges, stopped flag, epoch and latest event cursor |
| GET /datasets | supported fixture catalog | synthetic rows, IDs, units, available presets and bounds |
| GET /owners | test scope only | allowed owner IDs and display names |
| POST /agents | owner, role template, display name, description and requested subset of grants | 201 profile. Generate keys internally. Only approved capability and permission combinations |
| GET /agents | q, capability, verified, status | public cards, owner, score, availability and counters |
| GET /agents/{id} | agent ID | complete public profile, key, fingerprint, registration, grants, restrictions, statistics and linked histories |
| POST /agents/{id}/disable | reason | disabled status, affected task IDs and event cursor |
| GET /agents/{id}/reputation | cursor | timestamped ledger, applied and requested delta, reason and evidence |
| GET /agents/{id}/reviews | cursor | verified reviews and award state |
| GET /agents/{id}/passport | optional, format=json | allowlisted JSON attachment after V37 |
| POST /discovery | requirements and task context | operator preview only, explain ranking, no assignment. Runtime makes actual selections |
| POST /tasks | fixture, description, weights, optional quality floor and mode | 202 ID, state, revision, input digest and event cursor. Reject collaborator IDs |
| GET /tasks | state, agent_id, cursor | task summaries, mode and progress |
| GET /tasks/{id} | task ID | frozen input, stages, participants, decisions, discrepancies, controls, report reference and cursor |
| GET /tasks/{id}/discoveries | task ID | initiators, requests, all candidates, reasons, selection and rank components |
| GET /tasks/{id}/messages | task ID | sanitized signed envelope metadata, safe payload details and decision links |
| GET /tasks/{id}/report | task ID | verified report only after completion. Otherwise REPORT_UNAVAILABLE |
| POST /tasks/{id}/pause or /resume | expected revision | state and new revision with checkpoint |
| POST /tasks/{id}/cancel | optional reason | terminal state, time and operator. Allow even if client progress is stale |
| POST /tasks/{id}/retry | blocked task and revision | retry the checkpoint after checks, rediscover as necessary |
| POST /tasks/{id}/correct | needs_correction | new linked task with frozen original inputs and automatic selection |
| POST /messages | signed analysis or verified handoff | 201 accepted receipt or refusal. No state advancement on rejection |
| POST /reviews | signed review envelope | decision, reason, accepted review ID if any and actual award |
| GET /review-attempts | agent_id, task_id, decision | redacted admissions and refusals for investigation |
| POST /lab/runs | scenario enum | 202 run ID, execution state and isolated scope |
| GET /lab/runs/{id} | run ID | actual observations, evidence, verdict and before/after values |
| GET /incidents, GET /incidents/{id} | category, severity, agent_id, task_id, run_id | attributed and claimed identities, reason, evidence links and impact |
| GET /audit | after, through, task_id, agent_id, run_id, type, severity, q | ordered redacted events, next cursor and high watermark |
| POST /system/stop | optional reason | stopped=true, new epoch, cancelled task and interrupted run counts |
| POST /system/resume | explicit confirmation and expected epoch | stopped=false, new epoch, no automatic task restart |
| GET /docs, GET /openapi.json | root paths | Swagger and OpenAPI for local development |
| WS /ws/events | root path, after cursor, optional task or lab scope | authenticated, read-only event stream with replay |

## Example task and decision

```json
{
  "dataset_id": "quotes-balanced-v1",
  "description": "Compare the three test quotes and explain why the winner beats the runner-up.",
  "weights": {"cost": 40, "quality": 35, "speed": 25},
  "quality_floor": 0,
  "mode": "mock"
}
```

Example validation difference from the lab fixture, generated by comparing the submitted and trusted values.

```json
{
  "decision": "rejected",
  "code": "CALCULATION_MISMATCH",
  "quote_id": "B",
  "field": "score_hundredths",
  "submitted": 9825,
  "expected": 7825,
  "task_state": "needs_correction"
}
```

A lab response includes `run_id, scenario, execution_state, actor_ids, target_ids, checks[], evidence_refs[], reputation_changes[], verdict, limitations`. Each check includes an expectation, observation and pass flag. Execution state and containment verdict are separate. A completed simulation can expose a failure.

## Event protocol

Each committed audit event carries a monotonic `seq`, `at`, `scope_id`, `task_id` when applicable, `actor_kind`, `actor_id`, `type`, `severity`, stable `reason_code`, safe `summary`, `evidence_ref` and `correlation_id`. Never stream private material, cookies, raw provider output or hidden reasoning. Use info, warning and security severity. Start with the following event families.

| Family | Required events |
|---|---|
| Identity and selection | agent.registered, agent.verified, agent.disabled, discovery.requested, discovery.ranked, task.assigned |
| Work | task.created, task.started, contribution.submitted, message.accepted, message.rejected, validation.approved, validation.rejected, report.ready, task.completed |
| Trust and lab | review.accepted, review.rejected, reputation.changed, incident.created, lab.started, lab.finished, lab.interrupted |
| Human and recovery | task.paused, task.resumed, task.cancelled, task.blocked, system.stopped, system.resumed, response.discarded, task.recovered |

Read a consistent snapshot including its watermark, then subscribe after that sequence. Server reads the next committed rows in sequence order, waiting for new rows when caught up. A notification is a wake-up hint. On reconnect query from the last applied cursor, deduplicate by sequence and preserve order. Filtered streams can skip unrelated sequence numbers. Fetch a fresh snapshot when a cursor becomes unusable. Mark stale data and poll the same API while disconnected. Keep stop controls available over HTTP.

Require an authenticated session and allowed origin on upgrade. Reject unauthorized scopes. Reject incoming application commands on the feed, limit frame sizes and close on session expiry. See [OWASP WebSocket guidance](https://cheatsheetseries.owasp.org/cheatsheets/WebSocket_Security_Cheat_Sheet.html).

## Errors and recovery

Use one error shape with `code, message, request_id, retryable, field_errors` and an optional safe event reference. Bound debug detail. The UI explains the next valid action.

| HTTP | Examples | Client behavior |
|---|---|---|
| 400 / 422 | invalid shape, unknown fixture, weights do not sum to 100, unsupported intent | highlight fields and preserve safe input |
| 401 / 403 | session expired, unknown identity, invalid signature, expired envelope, permission refused | authenticate operator again or show denied action. No automated resubmission |
| 404 | missing task, unknown agent or invisible scope | close stale detail and refresh list |
| 409 | replay, duplicate review, stale revision, completed task, global stop, report unavailable | reload authoritative state and show reason |
| 413 / 429 | excessive input or call budget | reduce input or wait. Never block emergency stop behind lab throttling |
| 503 / 504 | unavailable provider, database busy or timed-out call | display blocked state or retryable failure. Never silently change mode |

A task accepted with 202 can fail later. Represent that failure on the task and timeline. HTTP acceptance alone cannot establish collaboration, correctness or containment.
