# OAK Audit — Fixed Assets & Depreciation

One asset, three ledgers (Schedule II, Ind AS, income-tax block), and every statutory output generated from them.
See `STAGE_0_ANALYSIS.md` for the plan and `docs/UNRESOLVED_QUESTIONS_REGISTER.md` for the researched open questions.

**Status: Pass 1 (Stages 1-7) and Pass 2 (Stages 8-15: component accounting, physical verification, revaluation/impairment and title deeds, capital work in progress, CARO 3(i) pack, Schedule III note, deferred tax bridge, end-to-end scenario and hardening) are built, with freehold land. It is NOT ready for real use: there is no login or company access control, and no Chartered Accountant has checked it. Read `docs/HANDOVER.md`. See the `docs/*_CONVENTIONS.md` files.**

## What is in the folder
| Path | What it is |
|---|---|
| `backend/` | Python API (FastAPI), database models (SQLAlchemy), migrations (Alembic), tests (pytest) |
| `frontend/` | React + TypeScript screens (Vite): Register, Blocks, Reconciliation, Verification, CWIP. Outputs is a placeholder. |
| `backend/fixtures/` | Sample Trial Balances (JSON) used when the real Financial Spine is not connected |
| `docs/` | The researched register of open accounting, tax and legal questions |
| `.env` | Your private settings (database password). Never committed. Copy from `.env.example`. |

## First-time set-up (Windows PowerShell)
```powershell
cd backend
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
# copy ..\.env.example to ..\.env and put your PostgreSQL password in
.venv\Scripts\python scripts\create_db.py       # creates the database once
.venv\Scripts\alembic upgrade head              # builds the tables
.venv\Scripts\python scripts\seed_rules.py      # loads the Stage 2 rules (safe to repeat)
.venv\Scripts\python scripts\create_dev_data.py # creates 3 demo users + a demo company, prints their ids (safe to repeat)
```

## Everyday commands
```powershell
# Backend tests (they build and delete their own temporary databases)
cd backend ; .venv\Scripts\python -m pytest

# Run the API on http://127.0.0.1:8000  (API docs at /docs)
cd backend ; .venv\Scripts\uvicorn app.main:app --reload

# Frontend
cd frontend ; npm install ; npm test ; npm run dev     # opens on http://localhost:5173
```

## See the screens (Stage 7)
After updating the code, bring your database up to date once: `cd backend ; .venv\Scripts\alembic upgrade head`.
The app has **no sign-in**: it opens ready to use and does everything as one default user (id 1). Do not host it for others.
User 1 must exist and be able to write; `scripts\create_dev_data.py` (first-time setup above) creates it.

```powershell
# 1. Fill the database with a demo company (once; it refuses to run twice on the same company)
cd backend ; .venv\Scripts\python scripts\seed_demo.py          # creates company DEMO-FA; --code OTHER makes another one

# 2. Terminal A: the API
cd backend ; .venv\Scripts\uvicorn app.main:app --reload

# 3. Terminal B: the screens
cd frontend ; npm install ; npm run dev
```
Open http://localhost:5173. The top bar has **Entity** and **Financial year** (from 2025-26). The demo's locked Trial Balance comes from
`backend/fixtures/trial_balances/demo_fa_fy2026_27_locked.json`, so Reconciliation works without the Financial Spine.
Seeded data is permanent (events and runs are append-only); to start over, drop and recreate the database.

Checks: `cd frontend ; npx tsc --noEmit ; npm run build ; npm test`.

## Rules the code follows (decided in Stage 1)
* **Money is a `Decimal`, never a float.** Stored as `NUMERIC(18,2)`; rounded once, half up (`backend/app/money.py`).
* **The asset never holds a tax value.** Tax depreciation lives on the block (Stage 5).
* **Events are append-only.** A mistake is fixed by adding a correcting event, never by editing. The database enforces this.
* **Every change is audited** by database triggers, with the acting user.
* **Rules are never edited in place** (Stage 2 will fill the rule tables with the rates and lives you supply).
* **The Trial Balance is read through an adapter** (`backend/app/adapters/trial_balance.py`); a mock stands in until Stage 6.
