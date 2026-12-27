# AgentTrust | Technical Interview & Live Modification Guide

Prepared for the 15-minute finalist explanation and live code modification.

## Code Tour (Where Everything Lives)

| Topic | File(s) | Key Function / Invariant |
|---|---|---|
| Shared frozen contracts & single policy source | `shared/fixtures/contracts.json`, `shared/fixtures/datasets.json` | All reputation deltas, review caps, discovery weights, role grants, error codes |
| Schema & write guard | `backend/app/models.py`, `backend/app/db.py` | 18 tables, `PRAGMA foreign_keys=ON`, WAL, `threading.RLock` short write transactions |
| Ed25519 keys & RFC 8785 | `backend/app/identity.py` | `AGENTTRUST-MSG-V1\n` domain prefix, duplicate-key & float rejection, external `KeyStore` |
| Registration & PoP | `backend/app/registry.py`, `backend/app/seed.py` | Challenge signed before insert; key loss marks `unavailable` (never regenerated) |
| Signed message gateway | `backend/app/messages.py` | Identity → freshness (120s/−30s) → nonce replay → authorization/routing/digest |
| Hard-gated discovery | `backend/app/discovery.py` | Mandatory skills & ops BEFORE exact `Fraction` rank (`0.50*rep + 0.30*cov + 0.10 + 0.10`) |
| Independent math | `backend/app/suppliers.py` vs `backend/app/verifier.py` | Analyst uses `Fraction`; Verifier uses pure integer `divmod` (zero shared math code) |
| Grounded reporting | `backend/app/reporter.py` | Re-hashes approved snapshot digest before assembling report |
| LLM adapters | `backend/app/llm.py` | Strict Pydantic output validation, 1 retry, 20s timeout, budget 6, zero silent fallback |
| Async 10-step workflow | `backend/app/workflow.py` | Revision/epoch/agent-version tokens checked before/after model I/O (never locks DB across await) |
| Reputation & reviews | `backend/app/reputation.py`, `backend/app/reviews.py` | Unique `effect_key`, 0–100 clamp, task/day caps, campaign rule (`>=2` distinct reasons) |
| Security Lab & CLI | `backend/app/lab.py`, `backend/app/attacks.py` | Fresh isolated scope/keys per run; verdict derived from DB effects (`contained`/`escaped`/`inconclusive`) |
| Oversight & recovery | `backend/app/controls.py`, `backend/app/events.py` | Persistent `system_state`, startup recovery pauses interrupted tasks, read-only WS cursor replay |
| Dashboard UI | `frontend/src/App.tsx`, `frontend/src/pages/*`, `frontend/src/api/*` | 6 responsive routes, HttpOnly cookie + CSRF, always-visible Emergency Stop |

## Rapid Q&A Cheat Sheet

1. **Why can't a human pick a collaborator ID?**  
   `TaskCreateRequest` uses Pydantic `extra="forbid"` with no agent ID field. Both Analyst and Verifier searches invoke `record_discovery_in_tx` internally using policy-locked mandatory skills and operations.
2. **What does a valid Ed25519 signature NOT prove?**  
   It proves the sender holds the private key bound to that registered ID at verification time. It does **not** prove the claim inside the payload is mathematically accurate (shown by Bad Work attack), nor that the source quotes are true, nor that two distinct owners aren't colluding off-platform.
3. **Why can't an unknown forger tank a victim's reputation?**  
   `accept_handoff_message` resolves the claimed sender's public key and rejects with `INVALID_SIGNATURE` before touching nonces or scores. `apply_impersonation_incident_in_tx` penalizes −25 **only** when `attributed_actor_id` comes from an independent provenance channel.
4. **How do you guarantee a stopped/cancelled task never finishes late?**  
   Before awaiting any model call, `workflow.py` captures `(epoch, task.revision, agent.version)` and releases the DB lock. On return, `_verify_guard_snapshot` rechecks all three inside `write_tx`. If stop/cancel/pause/disable committed first, the stale output is discarded with `response.discarded` — zero messages, reports, or rewards are written.
5. **What happens if the server restarts while Emergency Stop is active?**  
   `system_state` is stored in SQLite (`id=1`). `recover_on_startup` reads `stopped` first, keeps the gate closed, and leaves cancelled tasks cancelled (or pauses interrupted active tasks if not stopped).

## Rehearsed 15-Minute Live Policy Change

**Prompt:** *"Change the daily peer-review award cap from `+6` to `+4` and prove it works."*

1. **Predict:** Across four qualifying 5-star reviews for the same subject on different completed tasks in the same UTC day, awards become `+2, +2, 0, 0` (total `+4` instead of `+6`). A fifth review after UTC midnight still awards `+2`.
2. **Edit ONE policy line** in `shared/fixtures/contracts.json`:
   ```json
   "max_award_per_subject_per_utc_day": 4
   ```
   *(And remember: `load_contracts()` uses `@lru_cache(maxsize=1)` inside `backend/app/config.py`, which reads fresh per Python process!)*
3. **Update expectation** in `backend/tests/test_phase4_trust.py::test_v17_duplicate_concurrency_task_cap_daily_cap_and_midnight_reset`:
   - `tids[2]` returns `award_applied == 0` (`DAILY_CAP_REACHED`)
   - Final rebuilt score changes from `83` to `81` (`50 + 25 + 6`).
4. **Verify:**
   ```powershell
   Set-Location backend
   .\.venv\Scripts\python.exe -m pytest tests/test_phase4_trust.py -k v17
   ```
5. **Revert** the rehearsal edit afterward (keep disposable changes off `main`).
