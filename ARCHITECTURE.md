# AgentTrust | Architecture & Design Decisions

> Status: In progress — initialized prior to Phase 1 implementation. Module names, schemas, and diagrams will be kept synchronized with actual code and finalized in Phase 8.

## Design Decisions Log

| # | Decision | Rationale | Alternatives Considered |
|---|---|---|---|
| D01 | Single-process modular monolith (FastAPI + SQLite + in-process asyncio runner + built React SPA) | Matches single-machine hackathon constraints; avoids distributed locking, brokers, and extra failure modes | Celery/Redis, Postgres, microservices — rejected as unnecessary complexity |
| D02 | One shared frozen contract directory (`shared/fixtures/`) | Keeps datasets, role definitions, state enums, error codes, and policy constants authoritative across backend, tests, and docs | Duplicating constants in backend/frontend — rejected to prevent drift |
| D03 | RFC 8785 JSON Canonicalization (JCS) + domain-separated prefix (`AGENTTRUST-MSG-V1\n`) + Ed25519 signatures | Deterministic cross-language canonical bytes; rejects float ambiguity, duplicate JSON keys, and malformed encoding | Ad-hoc `json.dumps(sort_keys=True)` — rejected in favor of RFC 8785 compliance |
| D04 | Private keys stored outside repository in OS user-local restricted directory (`AGENT_KEY_DIR`) | Prevents accidental commits of private keys; DB rows store only public key, SHA-256 fingerprint, and key status | Storing private keys in SQLite — rejected per trust boundary |
| D05 | Integer paise for currency, integer basis/hundredths for final scores, exact `Fraction` in Analyst vs independent integer quotient/remainder arithmetic in Verifier | Guarantees exact zero-float-drift calculations and genuinely independent verification paths | Shared helper function or IEEE-754 floats — rejected because Analyst/Verifier must not share calculation code |
| D06 | Single application write guard (`asyncio.Lock` / `threading.RLock`) + short SQLite transactions + `PRAGMA foreign_keys=ON` + unique constraints | Prevents race conditions between cancellation, emergency stop, model returns, and reward commits; never held across model I/O | Holding DB write lock during LLM call — rejected because it blocks emergency stop |
| D07 | Separate `execution_state` and containment `verdict` in Security Lab | Ensures a completed run that detects a breach reports `escaped`, and missing setup/evidence reports `inconclusive` | Boolean pass/fail — rejected because it conflates run completion with containment |
| D08 | HttpOnly `SameSite=Strict` session cookie + exact origin check + `X-CSRF-Token` header for operator mutations; one-time startup access code printed privately | Protects local operator controls (including emergency stop) without storing credentials in code, URLs, or logs | Unauthenticated localhost endpoints or hardcoded dev password — rejected |
| D09 | Explicit `mock` vs `live` provider mode with zero silent fallback | Judges must always know whether outputs are deterministic or from an authorized live LLM; failures block transparently | Auto-falling back from live to mock — rejected per truthfulness requirement |

## Planned Module Layout

(To be expanded and verified across Phases 1–8.)
- `shared/fixtures/` — frozen synthetic quote datasets, policy v1 constants, roles, states, error codes
- `backend/app/` — FastAPI app, SQLAlchemy models, identity/key custody, RFC 8785 signed gateway, discovery, independent Analyst/Verifier/Reporter, LLM adapters, reputation, reviews, lab harness, oversight controls, audit/event cursor, WebSocket replay, optional Trust Passport
- `backend/tests/` — automated verification suite mapped to `V01`–`V35` (+ `V37` if Passport ships)
- `frontend/` — React + TypeScript + Vite + Tailwind + Lucide + Recharts dashboard with 6 core routes
