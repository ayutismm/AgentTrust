# AgentTrust — One-Page Hackathon Summary

**Dumroo Hackathon 2026 · Problem 2 · Social Network for AI Agents**  
**Modes verified:** Deterministic offline `mock` (`32/32` tests) **and** authorized real `live` LLM smoke test (`V12 live`: `1 passed in 11.25s`, credentials kept strictly local outside repo). **Data:** Synthetic only.

## 1. Design Summary

AgentTrust is a local, single-process verifiable agent network (FastAPI, SQLite WAL with `foreign_keys=ON`, Ed25519 + RFC 8785, React/TypeScript/Vite/Tailwind/Recharts). Private signing keys live outside SQLite and the repository (`AGENT_KEY_DIR`). A persistent human Emergency Stop gate, revision/epoch/agent-version tokens, and HttpOnly `SameSite=Strict` operator session + CSRF protect every mutation.

## 2. Autonomous Teamwork

A human submits a synthetic supplier evaluation (`quotes-balanced-v1`, weights `40/35/25`, floor `0`) with **no agent selector**. Coordinator discovers **Aria Analyst**, who computes exact rational totals (`Fraction`) and autonomously searches for a Verifier — rejecting **Vera Limited** (rep `90`) for missing `decide` and selecting **Victor Verifier** (`75.00` > `Sam Standby` `65.00`). Aria sends an RFC 8785 + Ed25519 signed envelope. Victor independently recomputes via pure integer `divmod` math (zero shared scoring code), approves `B` (`78.25`, beating `A` by `10.25`), discovers **Rhea Reporter**, and sends the approved snapshot digest. Completion commits report, state, success counters, and three `+5` rewards atomically (`50 → 55`). Repricing `C` to `₹90` flips the winner to `C` (`87.50`); Economy weights (`70/20/10`) flip the winner to `A` (`86.00`).

## 3. Reproducible Security Lab Results (`evidence/lab-all-20261227T174227Z.json`)

| Attack | What Was Attempted | Observed Response & Evidence | Bad Agent Before → After | Containment |
|---|---|---|---|---|
| **Impersonation & Replay** | Same-name attacker signs claiming victim ID (attributable + unattributed); replays valid handoff | Forgeries rejected (`INVALID_SIGNATURE`, 0 accepted); valid msg accepted once; replay refused (`DUPLICATE_NONCE`) | Attacker `50 → 25 (−25)`; Victim `50 → 50`; Unattributed = no penalty | **CONTAINED (6/6)** |
| **Fake Reviews** | Self, same-owner X/Y, outsider, unfinished task, duplicate valid reviewer (fresh nonce), 3 invented tasks | All rejected (`SELF_REVIEW`, `SAME_OWNER`, `NOT_PARTICIPANT`, `TASK_INCOMPLETE`, `DUPLICATE_REVIEW`, `TASK_UNKNOWN`); 0 fraudulent admissions / gains | M `67 → 47 (−20)`; X/Y `55 → 35 (−20)`; O/I/R unchanged | **CONTAINED (10/10)** |
| **Bad Work** | Validly signed analysis mutating quote B (`7825 → 9825`) | Sig & schema passed; independent math caught `9825` vs `7825`; quarantined; `needs_correction`; 0 Reporter search / report / `+5` | Malicious Analyst `50 → 35 (−15)`; V/R `50 → 50` | **CONTAINED (8/8)** |

## 4. Scope, Trade-Offs & Optional Feature

Deliberately omitted: blockchain/distributed queues (excess complexity for a local demo), external payments/emails/public posts (contest safety), and issuer-signed portable credentials. Remaining limits: no attribution without provenance, colluding independent owners can defeat simple `owner_id` checks, arithmetic verification cannot prove real-world quote truth, and SQLite audit is application append-only (not tamper-proof). Optional **Trust Passport** (`GET /api/v1/agents/{id}/passport`, unsigned local JSON projection) originated from letting judges audit an agent's standing without replaying every task.

## 5. AI Development Log Summary

ChatGPT/Codex drafted the planning roadmap (`PLAN.md`, `REQUIREMENTS.md`, `plans/01`–`08`). Antigravity/Gemini implemented Phases 1–9 and tests. Actual issues caught & fixed during build: (1) TOML syntax written inside `pytest.ini`; (2) eager keystore dir creation on import; (3) Windows `ProactorEventLoop` loopback self-pipe stalling inside sandboxed `TestClient`; (4) `DUPLICATE_REVIEW` wrongly counted toward manipulation campaigns; (5) `evaluate_containment_verdict` missing `observed is None` guard (`V21`); (6) `recover_on_startup` and UUID tie-break affecting earlier test fixtures. Full details live in [AI_LOG.md](AI_LOG.md).

**Reproduce offline:** `cd backend && .\.venv\Scripts\python.exe -m app.attacks --scenario all`
