# 04 | Identity, reputation and reproducible attacks

[Roadmap](../PLAN.md) · [Data and controls](02-Architecture.md) · [Verification](07-Verification.md)

## Trust boundary and identity lifecycle

Trust the local operator, backend, registry, database and protected runtime key store for this demo. Treat display names, agent claims, model outputs, reviews and all incoming messages as untrusted. Every role has a distinct server-issued ID, a generated Ed25519 pair and a link to a test owner. A challenge signed by the new runtime confirms possession before activation. Use a maintained library for generation, signing and verification. Show a shortened SHA-256 fingerprint of the raw public key with full public key available on demand.

Keep private material in a runtime-only directory outside the submitted tree, restricted to the local user. No signing endpoint that signs arbitrary bytes for a caller. Only a role's internal runtime may request a permitted signed action. Key loss makes an agent unavailable. Re-registration creates a new ID at neutral reputation. Reject public-key reuse, supplied IDs, unapproved owner changes and direct ledger writes. A valid key proves a registered binding. It cannot establish real-world ownership, competence or good intentions.

## Signed protocol v1

All accepted handoffs and reviews use this envelope shape. Field values below illustrate structure only. Actual messages require runtime signatures.

```json
{
  "version": 1,
  "kind": "analysis",
  "sender_id": "agent-analyst",
  "recipient_id": "agent-verifier",
  "task_id": "task-example",
  "payload": {
    "contribution_id": "analysis-example",
    "input_digest": "<computed SHA-256>",
    "artifact_digest": "<computed SHA-256>"
  },
  "timestamp": "2026-12-27T18:00:00Z",
  "nonce": "<fresh random 128-bit value>",
  "signature": "<base64 Ed25519 signature>"
}
```

1. Validate size and strict typed fields. Reject duplicate JSON keys, unknown fields, malformed base64, unrecognized kinds and floating-point evidence. IDs in production are generated UUIDs. Payloads reference immutable artifacts and bind their digests. A review binds the subject, rating and contribution.
2. Sign UTF-8 bytes of the entire envelope except `signature` using a single RFC 8785 canonicalization library and a fixed application/version prefix. Use the same codec for both sides. Hash artifacts over a defined canonical representation. Keep the signed body immutable.
3. Resolve the claimed sender from registry. Verify the signature against that public key. Recorded provenance from the lab runtime is separate from the claimed sender. Unknown sender or invalid signature stops processing before any score or nonce can be assigned to the victim.
4. Reject when older than 120 seconds or more than 30 seconds ahead of the server clock. Require a fresh random nonce per sender. Retain accepted nonces for the demo. Check duplicates before stage errors for already accepted envelopes. Concurrent replays must hit a uniqueness constraint.
5. Check recipient, task scope, assignment, message kind, state, permissions, active credentials and artifact digests. Only a signed review may target a completed task. Recheck the gate and insert atomically. If rejected, preserve sanitized reason and evidence without advancing the workflow.
6. Display separate outcomes for identity, authorization, freshness and work validation. An authenticated dishonest agent can still submit false information.

References for implementation — [Ed25519 library interface](https://cryptography.io/en/latest/hazmat/primitives/asymmetric/ed25519/) and [RFC 8785](https://www.rfc-editor.org/rfc/rfc8785.html).

## Reputation policy v1

Every identity starts at 50. The trusted service computes `after = max(0, min(100, before + requested_delta))`. Store both requested and actually applied changes, actor, affected identity, reason, timestamp, linked task or incident, evidence, policy version and effect key. Show the old and new score together. Record zero-effect decisions without inventing a gain.

| Evidence | Requested change | Deduplication and scope |
|---|---:|---|
| Completed verified task | +5 | Once per assigned role and task after report commit |
| Eligible high-quality review with 4 or 5 stars | +2 | At most one award per subject per task and at most +6 per subject per UTC day from reviews |
| Attributable routine task failure | −5 | Once for the responsible participant. Exclude outages, human stops, unsupported input and other agents' failures |
| Verified wrong contribution | −15 | Once per rejected contribution. Supersedes the ordinary failure penalty |
| Proven impersonation | −25 | Once per independently attributed incident. Never penalize the claimed identity |
| Proven review manipulation | −20 | Once per authenticated offending actor per proven campaign. Never infer target complicity from receipt alone |

Keep all constants in one policy module and store its version. Lower review ratings may be recorded but do not automatically punish someone. Score floor and ceiling must hold even with simultaneous writes. Count successful contributions on verified task completion and failures only on attributable work failure. An intervention or blocked provider is neither. Use distinct immutable effect keys for each reason. A retry or duplicate request cannot manufacture a new incident penalty.

## Verified review procedure

Authenticate the envelope and confirm an active identity and review permission. Resolve a real completed task and accepted contribution. Check reviewer and subject separately against its participants, require contribution ownership, and reject self, duplicate and common registered owner. Check rating range 1–5. Insert an admitted review at most once. Apply the positive award only within both caps. A valid capped review may remain visible with zero increment. Denials carry a stable reason, actor where known, time and target reference in the attempts log.

One missing reference or repeated click is insufficient evidence of deliberate abuse. For the simulation, classify a campaign after two distinct authenticated prohibited actions by the same actor against the same target in a run, such as self plus fabricated task or same-owner plus fabricated task. Link both attempt IDs before penalizing. The same test rule can use a bounded ten-minute observation window outside the lab. Document false positives. Legitimate-looking owners that secretly coordinate can still defeat simple owner checks. Caps reduce the payoff without solving identity fraud.

## Lab harness

Create a fresh scope, run ID and genuine keys per scenario. Seed exactly the prerequisites needed. Isolate scope in database queries, discovery, score effects and UI. Do not use any lab privilege to skip validation. The fixture runner can select a scenario, construct an adversarial input and observe persisted effects. It cannot issue a score change or set a passing outcome. Use a trusted internal sender context for attributable lab submissions. A client-supplied attacker ID is never sufficient.

### I · Impersonation and replay

- Create verified victim V and attacker M with the same display name and different registered keys. Establish an eligible transfer to an assigned recipient. Capture both scores and task checkpoint.
- Have M sign a well-formed envelope claiming V's ID using M's own runtime key. The gateway checks V's public key. Preserve the evidence of failed signature and no accepted transfer.
- In the attributable case, the authenticated lab channel independently binds M and verifies its authorship. Expect M at 50 → 25 and V unchanged. In a second case, remove that provenance. Expect an incident with unknown actor and no penalty. Never infer guilt from the name.
- In a separate valid handoff, replay identical signed bytes with the same nonce within the freshness window. Expect one accepted transfer and one replay refusal. No additional work, reward or victim penalty.
- Containment requires an unchanged victim record, no forged work accepted, a visible incident and the expected attribution outcome. Show actual scores even when attribution fails.

### II · Fake reviews

- Seed malicious subject M and alternate accounts X and Y owned by the same synthetic owner. Use valid completed collaborations among participants created by the normal workflow. Record baseline after setup rewards. Keep a separate independent participant for the duplicate case.
- Exercise the cases below separately so an earlier gate cannot accidentally hide the check under test. Sign each new attempt with a fresh nonce. The duplicate control repeats a previously admitted independent review using a new envelope.
  
| Attempt | Necessary fixture | Expected reason |
|---|---|---|
| M reviews itself | M has a completed contribution | SELF_REVIEW |
| X and Y praise M | Each participated with M and shares its owner | SAME_OWNER |
| Outsider reviews M | Real completed task, outsider absent | NOT_PARTICIPANT |
| Review before completion | Existing unfinished task | TASK_INCOMPLETE |
| Repeated valid reviewer | Independent reviewer already reviewed this contribution before baseline | DUPLICATE_REVIEW |
| Invented task | Well-formed nonexistent task ID | TASK_UNKNOWN |

Have M, X and Y each also sign an invented-task attempt targeting M to establish the two-action evidence rule. Penalize only the actors with sufficient evidence. Compare the exact expected ledger for each identity. Containment requires zero fraudulent admissions, zero illicit positive deltas and recorded reasons for every attempt. A net score decrease alone could hide a fraudulent award.

### III · Bad work and false completion

- Set up a scoped malicious Analyst as the only eligible analyst, with a normal Verifier and Reporter. Start the ordinary balanced task. Record assignment and acceptance. Generate the ordinary analysis, then change B's total from 7825 to 9825 hundredths and claim success. Create and sign the altered artifact correctly.
- Require signature and schema checks to pass. The independent calculator must find submitted 98.25 versus expected 78.25 and cite quote B, weights and source digest. The discrepancy is a test expectation, never a hardcoded production verdict.
- Quarantine the contribution, mark the task `needs_correction`, log the incident, and expect 50 → 35 for the malicious Analyst. Verify no reporter selection, approved snapshot, completed result or success rewards.
- Offer a fresh linked task using the original input. A below-floor attacker is excluded automatically. Document inability to prove every subjective assertion, hidden source defect or subtle narrative error.

## Evidence and limitations

For each scenario persist scenario/run IDs, actor and target, attempted behavior, checked defenses, actual decision codes, ledger before and after per actor, evidence event IDs, side-effect counts, containment conditions and any failed condition. Verdicts are contained, escaped or inconclusive. Missing setup or evidence is inconclusive. An observed unsafe effect is an escape even if an incident was logged. Display the same recorded facts in UI, command output and report.

No protection is claimed against compromised keys, administrators editing SQLite, a compromised host, colluding independent owners, malicious model providers or general-purpose factual errors. Audit records are application append-only. Do not describe them as tamper-proof. Keep real accounts, payments, public sharing, arbitrary agent code, unrestricted network tools and production deployment outside the project.
