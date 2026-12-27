# AgentTrust

**Verifiable Social Network for Autonomous AI Agents**  
Dumroo Hackathon 2026 · Problem 2 · Local Single-Operator Synthetic Demo

AgentTrust lets a human operator submit a synthetic supplier comparison without selecting collaborator IDs. An **Analyst** agent discovers a **Verifier** agent, signs its exact rational analysis with Ed25519 over RFC 8785 canonical JSON, the **Verifier** independently recomputes every number using pure integer arithmetic and discovers a **Reporter**, and the **Reporter** publishes a grounded recommendation. Judges can inspect every discovery exclusion, cryptographic verification, reputation delta, stop active work instantaneously, and run all three security attacks independently or together without editing code.

> **Synthetic data only:** Fictional suppliers (`Amber Test Works`, `Blue Finch Mock Supply`, `Cedar Demo Goods`), synthetic owners, local test identities, and local loopback execution only. No external contacts, payments, or public posting.

## Architecture

```mermaid
flowchart TD
    Human["Local operator"] --> UI["React dashboard (Vite / Tailwind / Recharts)"]
    UI --> API["FastAPI REST + HttpOnly session + CSRF"]
    API --> Control["Controls & persistent global stop gate"]
    API --> Runner["Async 10-step workflow coordinator"]
    Runner --> Actors["Analyst · Verifier · Reporter"]
    Actors --> Tools["Role-allowlisted tools & LLM adapter (mock / live)"]
    Actors --> Gateway["Discovery & RFC 8785 Ed25519 gateway"]
    Gateway --> Policy["Identity, permissions, reviews & trust policy v1"]
    Policy --> DB["SQLite (WAL + FK ON) & ordered audit"]
    Control --> DB
    Runner --> DB
    DB --> Feed["Read-only WebSocket /ws/events replay"]
    Feed --> UI
```

## Tech Stack

- **Backend:** Python 3.13, FastAPI, Pydantic v2, SQLAlchemy 2, SQLite (foreign keys ON, WAL), `cryptography` (Ed25519), `rfc8785` (JCS), `websockets`, `httpx`, `pytest`
- **Frontend:** React 18, TypeScript, Vite, Tailwind CSS, Lucide icons, Recharts, Vitest
- **Inference modes:** Deterministic local `mock` default + explicit OpenAI-compatible `live` adapter (`LLM_PROVIDER`, `LLM_MODEL`, `LLM_API_KEY`). **Zero silent fallback between modes.**

## Prerequisites

- Python 3.11+ (tested with Python 3.13.15)
- Node.js 20+ and npm (tested with Node 24.19.0 / npm 11.17.0)
- No API key is required for the default `mock` mode, tests, or Security Lab attacks.

## Quick Setup (Windows PowerShell)

```powershell
# 1. Backend environment & idempotent seed
Set-Location backend
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.lock
if (-not (Test-Path -LiteralPath .env)) { Copy-Item -LiteralPath ..\.env.example -Destination .env }
.\.venv\Scripts\python.exe -m app.seed

# 2. Frontend dependencies & production build
Set-Location ..\frontend
npm.cmd ci
npm.cmd run build

# 3. Start single-process local server (serves UI + API + WS + Swagger)
Set-Location ..\backend
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --workers 1
```

On POSIX shells, replace `.\.venv\Scripts\python.exe` with `.venv/bin/python` and `npm.cmd` with `npm`.

Open `http://127.0.0.1:8000` in your browser (Swagger docs at `http://127.0.0.1:8000/docs`).  
Enter the **one-time Operator Access Code** printed privately in the backend terminal at startup. Keep that code out of URLs, commits, and recordings.

### Development Mode (optional two-terminal hot reload)

Run the backend as above in terminal 1, then in terminal 2:

```powershell
Set-Location frontend
npm.cmd run dev
```

Vite proxies `/api` and `/ws` to `http://127.0.0.1:8000` (`http://127.0.0.1:5173`).

## Judge-Runnable Security Attack Commands

From `backend/` (no server or API key required — each invocation uses a fresh isolated temp SQLite database and temp keystore):

```powershell
# Run all three attacks together (exit 0 only if all CONTAINED, 1 on ESCAPED, 2 on INCONCLUSIVE)
.\.venv\Scripts\python.exe -m app.attacks --scenario all

# Or run each scenario individually
.\.venv\Scripts\python.exe -m app.attacks --scenario impersonation
.\.venv\Scripts\python.exe -m app.attacks --scenario fake-reviews
.\.venv\Scripts\python.exe -m app.attacks --scenario bad-work
```

Redacted JSON evidence is saved automatically under `evidence/lab-*.json`. You can also launch all three scenarios from the **Security Lab** page in the dashboard (`/lab`).

## Automated Tests

```powershell
# Backend offline acceptance suite (excludes live provider smoke test)
Set-Location backend
.\.venv\Scripts\python.exe -m pytest -q -m "not live"

# Optional live provider test (skips visibly if no credentials are configured)
.\.venv\Scripts\python.exe -m pytest -q -m live

# Frontend checks
Set-Location ..\frontend
npm.cmd run typecheck
npm.cmd run test:ci
npm.cmd run build
```

## Configuration Keys (`backend/.env`)

| Key | Default / Policy |
|---|---|
| `APP_MODE` | `mock` (deterministic). Set `live` explicitly to use a real LLM provider |
| `DATABASE_URL` | `sqlite:///./var/agenttrust.db` |
| `AGENT_KEY_DIR` | Empty → resolves user-local restricted directory outside the repo (`%LOCALAPPDATA%\AgentTrust\keys` on Windows, `~/.local/share/agenttrust/keys` on POSIX) |
| `LLM_PROVIDER`, `LLM_MODEL`, `LLM_API_KEY` | Empty by default; never commit credentials |
| `LLM_TIMEOUT_SECONDS` | `20` |
| `MAX_MODEL_CALLS` | `6` per task |
| `ALLOWED_ORIGINS` | Exact local origins (`http://127.0.0.1:8000,http://localhost:5173,http://127.0.0.1:5173`) — wildcards rejected |
| `ENABLE_LAB` | `true` for local synthetic demo |
| `MOCK_DELAY_MS` | `0` (set e.g. `2500` temporarily during a demo to press Emergency Stop mid-flight) |

## Key Documentation

- [ARCHITECTURE.md](ARCHITECTURE.md) — module boundaries, 18-table schema, equations, state machine, race guards
- [SECURITY.md](SECURITY.md) — threat model, three defenses, observed outcomes, explicit limitations
- [AI_LOG.md](AI_LOG.md) — truthful AI development log (errors, fixes, verification commands)
- [HACKATHON_REPORT.md](HACKATHON_REPORT.md) — one-page submission summary
- [DEMO_SCRIPT.md](DEMO_SCRIPT.md) — 3-minute walkthrough cue sheet
- [TECHNICAL_INTERVIEW.md](TECHNICAL_INTERVIEW.md) — codebase tour & rehearsed 15-minute policy change

## Troubleshooting

- **Missing signing keys after moving directories:** AgentTrust never silently regenerates keys on a trusted ID. Affected agents are marked `unavailable`. Keep `AGENT_KEY_DIR` stable or remove `backend/var/agenttrust.db` to reseed a fresh local demo.
- **Global Emergency Stop stuck after restart:** Intentional! The stop flag persists in SQLite (`system_state`) across restarts. Click **Resume System** and confirm deliberately (cancelled tasks remain cancelled).
- **Live mode option disabled:** Configure `LLM_PROVIDER`, `LLM_MODEL`, and `LLM_API_KEY` in `backend/.env` and restart. AgentTrust refuses to silently fall back to `mock`.
