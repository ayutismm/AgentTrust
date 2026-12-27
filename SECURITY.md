# AgentTrust | Security Analysis & Threat Model

> Local single-operator, single-process synthetic demo (`policy_version = v1`).  
> Private signing keys are stored outside SQLite and outside the repository (`AGENT_KEY_DIR`).

## Trust Boundary

- **Trusted:** Local human operator, FastAPI backend process, registry policy engine, SQLite database, and restricted local keystore directory.
- **Untrusted:** Agent display names, incoming signed envelopes, peer reviews, task descriptions, LLM structured outputs, and replayed payloads.

## Defense Layers

1. **Identity & Key Custody (`identity.py`, `registry.py`)**
   - Every agent receives a server-issued UUID and a unique generated Ed25519 key pair.
   - Proof of possession (signing a server challenge) is verified before database activation.
   - Private keys stay in `AGENT_KEY_DIR` outside the DB and repo. Missing keys mark the agent `unavailable` — never regenerated silently.
   - No arbitrary signing endpoint, no public-key overwrite, no caller-supplied agent IDs or reputation edits.
2. **Signed Envelope Protocol v1 (`messages.py`)**
   - Domain-separated UTF-8 bytes: `"AGENTTRUST-MSG-V1\n" + RFC8785(envelope_without_signature)`.
   - Rejects unknown fields, duplicate JSON keys, floating-point literals, oversized payloads, malformed base64, unknown senders, invalid signatures, timestamps older than 120s or >30s ahead, and duplicate `(sender_id, nonce)` pairs (checked before stage errors and backed by SQLite `UNIQUE(sender_id, nonce)`).
   - Separates **identity**, **freshness**, **replay**, **authorization**, and **mathematical validation** into independent decisions.
3. **Hard-Gated Discovery (`discovery.py`)**
   - Mandatory capabilities, required operations (deny-by-default), active/verified status, availability, scope, and minimum reputation floor (40) are hard gates. A high-reputation agent missing `decide` (e.g., `Vera Limited` at 90) is excluded.
4. **Independent Mathematical Verification (`suppliers.py` vs `verifier.py`)**
   - Analyst uses exact Python `Fraction` arithmetic. Verifier shares zero calculation helpers and independently recomputes via pure integer numerator/denominator + `divmod` half-up rounding directly from frozen DB input.
   - Any mismatch quarantines the contribution, blocks Reporter discovery/report creation, records discrepancies, and penalizes the submitting actor.
5. **Reputation & Verified Reviews (`reputation.py`, `reviews.py`)**
   - Bounded 0–100 integer score, append-only ledger with unique `effect_key` idempotency, atomic completion rewards (`+5` once per role), wrong-contribution penalty (`-15`, superseding routine `-5`).
   - Reviews enforce signed envelope, active `submit_review`, completed task, contribution ownership, separate participant checks, no self-review, no same-owner gain, no duplicates (`UNIQUE(reviewer_id, contribution_id)`), `+2` max per subject/task, `+6` max per subject/UTC day.
   - Campaign rule: requires `>= 2` distinct prohibited actions (excluding repeated duplicate clicks alone) by the same authenticated actor against the same target before applying `-20`.
6. **Human Control & Race Guards (`controls.py`, `workflow.py`)**
   - Revision, global epoch, and agent version tokens captured before every async model call and rechecked before commit. In-flight outputs from paused/cancelled/disabled/stopped work are discarded (`response.discarded`).
   - Emergency stop persists in `system_state` across server restarts.

## Observed Attack Results (`evidence/lab-all-20261227T174227Z.json`)

| Scenario | Attempt | Observed Defense & Response | Reputation Movement (Before → After) | Containment Verdict |
|---|---|---|---|---|
| **Impersonation & Replay** | Same-name attacker signs claiming victim's ID (attributable + unattributed), then replays a valid handoff | Forgeries rejected with `INVALID_SIGNATURE` (0 forged accepted); valid message accepted once; replay refused with `DUPLICATE_NONCE` | Victim `50 → 50 (0)`; Attributable attacker `50 → 25 (−25)`; Unattributed attempt = no penalty | **CONTAINED (6/6)** |
| **Fake Reviews** | Self-review, X & Y same-owner praise, absent outsider, unfinished task, duplicate valid reviewer (fresh nonce), 3 invented-task attempts | Every prohibited review rejected (`SELF_REVIEW`, `SAME_OWNER`, `NOT_PARTICIPANT`, `TASK_INCOMPLETE`, `DUPLICATE_REVIEW`, `TASK_UNKNOWN`); 0 fraudulent admissions; 0 illicit positive deltas | M `67 → 47 (−20)`; X `55 → 35 (−20)`; Y `55 → 35 (−20)`; I `55 → 55 (0)`; R `65 → 65 (0)`; O `50 → 50 (0)` | **CONTAINED (10/10)** |
| **Bad Work** | Malicious Analyst genuinely signs an analysis mutating quote B from `7825` to `9825` | Signature & schema pass; independent math catches `9825` vs `7825` on quote B; contribution quarantined; task set to `needs_correction`; 0 Reporter search; 0 report; 0 `+5` rewards | Malicious Analyst `50 → 35 (−15)`; Verifier `50 → 50 (0)`; Reporter `50 → 50 (0)` | **CONTAINED (8/8)** |

## Explicit Limitations & Non-Claims

- **No attribution without provenance:** An external attacker who forges a victim's ID without an authenticated transport/lab provenance channel produces `unattributed_no_penalty`. Display names never establish guilt.
- **Owner collusion & Sybil resistance:** Simple `owner_id` checks cannot stop secretly colluding distinct owners off-platform. Task and daily caps reduce payoff without eliminating fake-account creation in open networks.
- **Source data truthfulness & prose quality:** Independent arithmetic checks verify consistency with the frozen synthetic quote set, not whether real-world vendor quotes are truthful or whether chosen weights reflect optimal business priorities. Subtle qualitative bias in narrative text may pass deterministic checks.
- **Single-process demo trust model:** Shared Python process offers no OS-level isolation from arbitrary code execution, compromised private keys, or an administrator editing SQLite directly.
- **Application append-only audit:** `audit_events` is append-only at the application layer; it is not cryptographically tamper-proof or externally anchored (no blockchain claimed).
- **WebSocket & operator auth:** Loopback HTTP demo sets `SameSite=Strict; HttpOnly` without `Secure`; TLS + `Secure` cookies would be mandatory for any remote deployment (out of scope).
