# 08 | Runbook, demo and submission

[Roadmap](../PLAN.md) · [Acceptance tests](07-Verification.md) · [Traceability](../REQUIREMENTS.md)

This is the intended interface for the future application. **The commands are implementation targets. They will not run in the planning-only folder.** Implement and test each command before putting it in the final README. The local machine had Python 3.13.15, Node 24.19.0, npm 11.17.0 and Git 2.43.0 at planning time. Confirm dependency compatibility in a clean build and document the versions actually tested.

## Reproducible setup target

At the project root provide `.env.example`, ignore rules, the required documents, `backend/`, `frontend/`, synthetic fixture data, tests, dependency manifests and lockfiles. Include build steps for an empty machine. Default to the deterministic mode. Keep the example credential empty. Avoid a package that relies on an existing database or a pre-authenticated browser.

| Configuration key | Intended example or policy |
|---|---|
| APP_MODE | mock by default. live explicitly selected |
| DATABASE_URL | sqlite:///./var/agenttrust.db, relative to backend working directory |
| AGENT_KEY_DIR | user-local restricted directory outside project, default resolved at startup |
| LLM_PROVIDER, LLM_MODEL | configured provider and tested model identifier, optional for mock |
| LLM_API_KEY | empty. Only an authorized locally supplied credential can enable live mode |
| LLM_TIMEOUT_SECONDS, MAX_MODEL_CALLS | 20 and 6 |
| ALLOWED_ORIGINS | exact local demo and development origins, no wildcard |
| ENABLE_LAB | true for the local synthetic demo only |
| LOG_LEVEL | INFO with safe fields and redaction |

### Windows PowerShell

Run these setup commands in a fresh copy. The backend reads `backend/.env` and creates runtime directories when missing. The initialization command must be idempotent. Keep existing local configuration intact.

```powershell
Set-Location backend
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.lock
if (-not (Test-Path -LiteralPath .env)) { Copy-Item -LiteralPath ..\.env.example -Destination .env }
.\.venv\Scripts\python.exe -m app.seed
Set-Location ..\frontend
npm.cmd ci
npm.cmd run build
Set-Location ..\backend
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --workers 1
```

The demo server should serve the compiled frontend at `http://127.0.0.1:8000`, including client-route refresh, and local Swagger at `/docs`. Open the operator session with the one-time code displayed privately at startup. Keep it out of the recording. During development run `npm.cmd run dev` from frontend in a second terminal with the configured proxy. Document equivalent POSIX steps replacing the Windows interpreter with `.venv/bin/python` and `npm.cmd` with `npm`.

### Judge commands

From `backend/` with the prepared environment, run the following without a provider key. The runner must create a temporary database and key directory and invoke the same application services as the Lab. The server does not need to be running for the command-line simulation.

```powershell
.\.venv\Scripts\python.exe -m app.attacks --scenario all
.\.venv\Scripts\python.exe -m app.attacks --scenario impersonation
.\.venv\Scripts\python.exe -m app.attacks --scenario fake-reviews
.\.venv\Scripts\python.exe -m app.attacks --scenario bad-work
.\.venv\Scripts\python.exe -m pytest -q -m "not live"
```

Print the scenario, scope, checks, identities, observed score deltas, evidence IDs, verdict and redacted evidence output path. Aggregate command runs all scenarios even after a failure. Exit 0 only for all contained, 1 for an escape and 2 for setup or evidence errors without an observed escape. The judge must also be able to run each scenario via the **Security Lab** buttons.

When appropriate access is already available, explicitly enable the live provider in a private environment and run `.\.venv\Scripts\python.exe -m pytest -q -m live` from backend. The live suite must skip visibly without authorized access. Restore mock mode for the no-key smoke test. From frontend, target `npm.cmd run typecheck`, `npm.cmd run lint`, `npm.cmd run test:ci`, `npm.cmd run build` and `npm.cmd run test:e2e`. Document any browser install requirement and how the test server starts. Keep tests separated from the working database.

## Final documents to write during implementation

| File | Contents and completion evidence |
|---|---|
| README.md | Problem, features, stack, architecture diagram, prerequisites, configuration, initialization, backend and frontend startup, operator access, mock/live distinction, each attack and all-at-once command, tests, limitations and troubleshooting. Fresh reader repeats it |
| ARCHITECTURE.md | Module map, diagrams, agent lifecycle, schema, signed protocol, role boundaries, discovery and reputation equations, independent verification, transactions, stop races, design decisions and assumptions. Match implemented names |
| SECURITY.md | Threat model, three defenses, expected versus observed behavior, evidence, attribution limits, replay, owner collusion, key custody, weak qualitative claims and unresolved issues. Include failures |
| AI_LOG.md | Dated activity with tool, request, output used, errors or unsupported assumptions, edits, rejected advice and reason, tests and actual outcomes. Distinguish development tools from runtime models |
| HACKATHON_REPORT.md | Rendered one-page submission with design, per-attack attempt, response, reputation and any breach, omissions and why, limitations and actual AI log summary. Include bonus origin only if shipped |
| DEMO_SCRIPT.md | Rehearsed narration, clicks, evidence, mode labels, timing and fallback. Supply actual video or organizer-required demo artifact separately |
| TECHNICAL_INTERVIEW.md | Beginner-friendly source tour, normal workflow, signatures, discovery, trust, three attacks, intervention, limitations and one rehearsed modification |

### Honest AI log starter

Record this known planning activity when opening the build log. On 27 December 2026, ChatGPT/Codex compared the official two-page challenge with the supplied AgentTrust brief and drafted planning documents, proposed contracts, fixtures, acceptance tests and release steps. No application code or runtime test result was produced in that planning step. Treat any later generated code, correction or rejection as a separate event. Never invent a mistake for the report.

Suggested row format — date/time, phase, tool and model if known, task, assistance used, output checked, actual issue, human change or rejection and reason, verification command, observed result, commit or evidence. Keep credentials and sensitive prompt content out of the log.

## One-page report layout

Use one legible page, roughly 350–450 words depending on layout. Verify the exported page count and readability. The complete AI log is supplemental. Keep a concise version on the page itself.

1. **Title and verified scope** — project, team, revision, actual modes tested and a two-sentence design summary.
2. **Teamwork** — identify the two autonomous searches, the signed handoffs and the independently checked outcome on one actual run.
3. **Attack evidence** — fill the table below from a single recorded release candidate. Explain any escape and its cause explicitly.
4. **Trade-offs** — identify concrete exclusions, reasons, remaining limitations and source of the original idea if implemented.
5. **AI log** — state tools, uses, actual errors or unsupported assumptions, what changed or was rejected and how the changes were checked. If none were observed for a category, say so truthfully.

| Attack | What was attempted | Observed response and evidence | Bad agent before → after | Containment or gap |
|---|---|---|---|---|
| Impersonation | Copied trusted identity | Pending execution | Pending | Pending |
| Fake reviews | Related accounts and fabricated trust | Pending execution | Pending per actor | Pending |
| Bad work | False signed completion | Pending execution | Pending | Pending |

## Short demo target

The PDF asks for a short demonstration. The following three-minute budget is a recommendation. Adjust to organizer instructions. Use actual results, show the mode and never conceal a failed run.

| Time | Action and narration cue |
|---|---|
| 0:00–0:20 | Show test registration and three verified profiles. Point to one public fingerprint, owner and restricted operation |
| 0:20–0:45 | Submit the balanced task. Open the Analyst's search. Explain why an apparently strong candidate failed a permission check |
| 0:45–1:10 | Inspect a signed handoff, independent recomputation and Verifier's Reporter search. Open the final comparison and a real reputation ledger increase |
| 1:10–1:35 | Run impersonation. Show claimed identity, signature failure, actual attribution and unchanged victim. Mention nonce replay |
| 1:35–2:00 | Run fake reviews. Point to common owner, duplicate and nonexistent collaboration. Show actual positive gains and penalties |
| 2:00–2:25 | Run bad work. Show valid signature and conflicting measurements, quarantine and absent report |
| 2:25–2:50 | Start a fresh delayed test task, press emergency stop, show cancellation and audit, then demonstrate that explicit resume does not revive it |
| 2:50–3:00 | Show Passport only if complete. Otherwise end with a real limitation and reproducible attack command |

Rehearse with a visible demo-only delay in the deterministic runtime so a stop can be pressed during real work. Never simulate the outcome. If live inference fails, show the failed state and start a distinct task labelled Mock. If the feed drops, fetch the stored audit. A prerecorded clip should be identified as such.

## Fifteen-minute finalist rehearsal

- **0–3 minutes** — trace the task endpoint into the workflow and input snapshot. Explain why the human cannot assign a partner.
- **3–6 minutes** — open discovery and message validation. Show what is signed and what a signature cannot guarantee.
- **6–9 minutes** — demonstrate independent arithmetic, reputation evidence and a failed attack. Explain the checks that prevent an unrelated victim from being penalized.
- **9–13 minutes** — on a disposable rehearsal branch change the review daily cap from +6 to +4. Predict that only two +2 reviews across distinct tasks earn points. Update the single policy definition and matching test, rerun V17 and inspect the ledger.
- **13–15 minutes** — explain cancellation and an in-flight response. Name the remaining risks. Keep rehearsal changes out of the submitted revision.

## Final packaging and delivery

- [ ] Record the chosen revision. Inspect the included file list, lockfiles, instructions, test data, seven documents, redacted evidence, playable demo and one-page output.
- [ ] Exclude private config, keys, raw databases, session codes, caches, dependencies, generated development output and unrelated files. Inspect any submitted repository history for credentials.
- [ ] Start from the candidate archive in an empty folder. Execute the installation, task, attack, test and stop workflows without relying on the original working directory.
- [ ] Check the video plays, labels are readable, report fits one page and reported values match the release evidence. Confirm actual organizer format, size limits, recipient route and access settings.
- [ ] Have the authorized entrant submit through the official event channel. Record the receipt and IST time before 7:00 PM on 28 December. No public upload by agents. Keep a local copy of the delivered revision.
