# AgentTrust | Architecture & Design Decisions

> Synchronized with implemented codebase (Phases 1–7). Local single-operator, single-process synthetic architecture.

## System Diagram

```mermaid
flowchart TD
    Human["Local operator"] --> UI["React SPA (6 routes)"]
    UI --> API["FastAPI REST + HttpOnly Session + CSRF"]
    API --> Control["controls.py & persistent system_state"]
    API --> Runner["workflow.py (10-step async coordinator)"]
    Runner --> Actors["runtime.py (Analyst, Verifier, Reporter)"]
    Actors --> Tools["suppliers.py / verifier.py / reporter.py / llm.py"]
    Actors --> Gateway["discovery.py & messages.py"]
    Gateway --> Policy["identity.py, registry.py, reputation.py, reviews.py"]
    Policy --> DB["SQLite (WAL + foreign_keys=ON) + audit_events"]
    Control --> DB
    Runner --> DB
    DB --> Feed["events.py (read-only WS /ws/events replay)"]
    Feed --> UI
```

## Implemented Module Map (`backend/app/`)

| Module | Responsibility |
|---|---|
| `main.py` | FastAPI app factory, lifespan startup recovery & key-loss check, security headers, private operator code announcement, SPA static serving |
| `api.py` | Thin REST routes (`/api/v1/*`), session/CSRF/origin/idempotency enforcement |
| `schemas.py` | Strict Pydantic v2 input/output models (`extra="forbid"`) |
| `errors.py` | Unified `AppError` JSON handler with secret redaction and zero stack traces |
| `config.py` | Env loading (`backend/.env`), origin validation (no wildcards), shared fixture loader, redaction helpers |
| `auth.py` | In-memory short-TTL operator sessions, HttpOnly `SameSite=Strict` cookie, CSRF token check, `request_receipts` idempotency |
| `db.py` | SQLAlchemy 2 engine, `PRAGMA foreign_keys=ON`, WAL, `busy_timeout=5000`, `threading.RLock` short write guard |
| `models.py` | 18 domain tables + `schema_meta`, CHECK/UNIQUE/FK constraints, composite scope & cursor indexes |
| `identity.py` | Ed25519 generation/signing/verify, RFC 8785 canonical JSON (`rfc8785`), strict JSON parser (no duplicate keys, no floats), external `KeyStore` |
| `registry.py` | Owner management, proof-of-possession registration, role-template subset enforcement, key-loss `unavailable` sync, public-only profile projections |
| `seed.py` | Idempotent normal-scope seeding (5 owners, 5 agents including `Vera Limited` at 90 lacking `decide` and `Sam Standby` at 60 with 50% preferred coverage) |
| `discovery.py` | Hard eligibility gating before exact-`Fraction` ranking, tie-break tracking, persistence, transactional recheck |
| `messages.py` | Single signed-envelope gateway: schema → Ed25519 → freshness (120s/−30s) → nonce replay → authorization/routing/digest |
| `suppliers.py` | Analyst quote validation and exact Python `Fraction` evaluation |
| `verifier.py` | Strictly independent pure-integer (`divmod` half-up) recomputation, discrepancy diffing, snapshot approval & report grounding gate |
| `reporter.py` | Digest-verified report assembly separating source facts, calculations, recommendation, and caveats |
| `llm.py` | Unified `ModelAdapter` protocol: `DeterministicModelAdapter` (`mock`) + `LiveModelAdapter` (OpenAI-compatible `live`, zero silent fallback) |
| `runtime.py` | Role-level tool allowlists and runtime signing helper |
| `workflow.py` | 10-step checkpointed async orchestrator capturing `(epoch, revision, agent_version)` tokens across non-locked model awaits |
| `reputation.py` | Bounded 0–100 ledger, unique `effect_key` idempotency, atomic completion (`+5`) & wrong-contribution (`-15`) hooks, ledger replay |
| `reviews.py` | Signed peer reviews, participant/owner/self/incomplete/duplicate checks, `+2/task` & `+6/UTC-day` caps, campaign rule (`>=2` distinct prohibited actions) |
| `lab.py` | Isolated Security Lab harness (`impersonation`, `fake-reviews`, `bad-work`) deriving `contained`/`escaped`/`inconclusive` strictly from DB effects |
| `attacks.py` | Standalone CLI (`python -m app.attacks --scenario all|...`) using temp DB/keystore, writing redacted JSON evidence under `evidence/` |
| `controls.py` | Pause/resume/retry/cancel, agent disable (blocking affected tasks), emergency stop, global resume, startup recovery |
| `events.py` | Authenticated read-only WebSocket replay (`/ws/events`) strictly ordered by `audit_events.seq` |
| `audit.py` | Append-only redacted event writer and cursor-paginated query helper |

## Storage Schema (18 Domain Tables + `schema_meta`)

`owners`, `agents`, `agent_capabilities`, `agent_permissions`, `tasks`, `task_participants`, `discoveries`, `messages`, `contributions`, `validations`, `verified_reviews`, `review_attempts`, `reputation_events`, `security_incidents`, `audit_events`, `system_state`, `lab_runs`, `request_receipts`, plus `schema_meta`.

Critical DB invariants:
- `agents.reputation CHECK (0..100)`, `agents.public_key UNIQUE`, `agents.owner_id FK RESTRICT`
- `messages UNIQUE(sender_id, nonce)`
- `verified_reviews UNIQUE(reviewer_id, contribution_id)`, `rating CHECK (1..5)`
- `reputation_events UNIQUE(effect_key)`
- `task_participants UNIQUE(task_id, role)` and `UNIQUE(task_id, agent_id)`
- `request_receipts UNIQUE(operator_id, command, idempotency_key)`
- `system_state CHECK(id = 1)`
- `tasks UNIQUE(operator_id, creation_key)`

## Core Equations

- **Discovery rank (`v1`):** `rank = 0.50 × rep + 0.30 × preferredCoverage + 0.10 × availabilityFit + 0.10 × permissionFit` (exact `Fraction`, inputs 0–100; hard gates run first; tie-break: rank desc → rep desc → `agent_id` asc).
- **Supplier normalization (`v1`):** For lower-is-better price and delivery days, `100 × (max − value) / (max − min)` (or `100` if `max == min`). Quality is raw `0..100`. Weighted sum uses exact rationals, rounded once half-up to integer hundredths.
- **Reputation clamp (`v1`):** `after = max(0, min(100, before + requested_delta))`; `applied = after − before`. Both `requested_delta` and `applied_delta` are persisted.

## Design Decisions Log

| # | Decision | Rationale | Alternatives Considered |
|---|---|---|---|
| D01 | Single-process modular monolith (FastAPI + SQLite + in-process asyncio + built React SPA) | Zero external brokers; deterministic local demo | Redis/Celery/Postgres — rejected as excess complexity |
| D02 | Shared frozen contracts (`shared/fixtures/`) | Single source of truth across backend, tests, and 15-min policy change | Duplicated constants — rejected to avoid drift |
| D03 | RFC 8785 (JCS) + `AGENTTRUST-MSG-V1\n` + Ed25519 | Canonical byte determinism; rejects duplicate keys & floats | `json.dumps(sort_keys=True)` — rejected |
| D04 | Private keys outside repo and SQLite (`AGENT_KEY_DIR`) | Prevents accidental commits & DB-leak key exposure | Storing keys in DB rows — rejected |
| D05 | Separate `Fraction` (`suppliers.py`) vs integer `divmod` (`verifier.py`) | Zero shared math code guarantees independent verification | Single shared helper or floats — rejected |
| D06 | Short `threading.RLock` write guard + WAL + unique constraints | Prevents cancel/stop/reward races without blocking async model calls | Holding DB lock across LLM awaits — rejected |
| D07 | Separate `execution_state` and containment `verdict` | Breach renders `escaped`; missing evidence renders `inconclusive` | Boolean pass/fail — rejected |
| D08 | HttpOnly `SameSite=Strict` cookie + exact origin + `X-CSRF-Token` + startup code | Local operator protection with zero hardcoded passwords | Open localhost mutations — rejected |
| D09 | Explicit `mock` vs `live` adapter with zero silent fallback | Judges always see truthful inference mode | Auto-fallback to mock — rejected |
| D10 | `DUPLICATE_REVIEW` excluded from manipulation campaign count | Repeated valid click alone is not proof of deliberate manipulation (`04-Trust.md`) | Counting duplicate clicks toward −20 penalty — rejected |
