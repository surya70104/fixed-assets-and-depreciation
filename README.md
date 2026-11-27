# OAK Audit: Fixed Assets & Depreciation

A module of the OAK Audit suite. One asset, three ledgers (Companies Act Schedule II, Ind AS 16, income-tax block), computed
from the same events, with the statutory working papers produced from them.

**Status: all 16 build stages are done. It is NOT ready for real client use:** there is no sign-in or company access control,
no Chartered Accountant has checked it, it has never been connected to the real Financial Spine, and some requirements are only
partly met. Read [`docs/HANDOVER.md`](docs/HANDOVER.md) first.

## The six screens
| Screen | What it does |
|---|---|
| 1 Register | Assets, asset classes, events (including transfers), books figures side by side, components and splitting, impairment indicators, yearly review, revaluation and title deeds |
| 2 Blocks | Income-tax blocks (section 33): additions, the half-rate test, sales, depreciation, and the assets behind them |
| 3 Reconciliation | Register against a locked Trial Balance, six register checks, findings |
| 4 Verification | Physical verification programmes, results typed in or imported from scans, discrepancies and treatment |
| 5 CWIP | Capital work in progress and intangibles under development, ageing, completion schedule |
| 6 Outputs | Schedule III fixed-asset note, CARO 3(i) pack, deferred tax bridge; print through the browser |

The top bar has **Entity** (the company) and **Financial year** (from 2025-26). There is **no Role dropdown and no sign-in**:
the app opens ready to use and does everything as one default user (id 1). **Do not host it for others.**

## The 16 stages
| Pass 1 | Pass 2 |
|---|---|
| 1 Foundation and database | 8 Component accounting |
| 2 Versioned rule library with citations | 9 Physical verification |
| 3 Asset register, events, findings | 10 Revaluation, impairment, title deeds |
| 4 Books depreciation (Schedule II, Ind AS) | 11 Capital work in progress |
| 5 Income-tax block engine | 12 CARO 3(i) pack |
| 6 Trial Balance reconciliation | 13 Schedule III note |
| 7 Screens 1 to 3 | 14 Deferred tax bridge |
| | 15 End-to-end test, printing, hardening |
| | 16 Gaps closed: transfers, splitting, AS 10 review, CARO quantity and attachment, written-off check, scans, indicators, typed-in comparative, print check |

Added along the way: freehold land, and keeping past years unchanged when a useful life, residual value or method changes.
"Done" means built and tested, not that every requirement is fully met: see the known gaps in the handover.

## What is in the folder
| Path | What it is |
|---|---|
| `backend/` | Python API (FastAPI), database models (SQLAlchemy), migrations (Alembic), tests (pytest) |
| `backend/fixtures/` | Made-up Trial Balance files, used only by the tests and by the optional demo company |
| `frontend/` | React and TypeScript screens (Vite) |
| `docs/` | Handover, specification audit, conventions for each area, and open accounting, tax and legal questions |
| `STAGE_0_ANALYSIS.md` | The original plan, kept as history |
| `.env` | Your private settings (database password). Never committed. Copy it from `.env.example`. |

## Needs
Windows PowerShell commands are shown. Python 3.11, Node.js with npm, and PostgreSQL 16 (what it was built and tested with).

## First-time set-up
```powershell
cd backend
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
# copy ..\.env.example to ..\.env and put your PostgreSQL password in
.venv\Scripts\python scripts\create_db.py       # creates the database once
.venv\Scripts\alembic upgrade head              # builds the tables
.venv\Scripts\python scripts\initial_setup.py   # loads the statutory rules and creates user 1; NO company
cd ..\frontend
npm install
```
Both scripts are safe to run again.

## Run it
```powershell
# Terminal A: the API on http://127.0.0.1:8000 (API description at /docs)
cd backend ; .venv\Scripts\uvicorn app.main:app --reload

# Terminal B: the screens on http://localhost:5173
cd frontend ; npm run dev
```
After updating the code, bring the database up to date: `cd backend ; .venv\Scripts\alembic upgrade head`.

### Adding a company
**There is no "Add company" screen.** Until the workbench provides companies, add one with `POST /api/entities` (try it at
http://127.0.0.1:8000/docs, with the header `X-User-Id: 1`). It needs a short `code`, a `name` and a `framework`
(`ind_as`, `as` or `voluntary_ind_as`). Check the other defaults: tax regime, financial year start, depreciation convention.

### Reconciliation needs a Trial Balance source
Set `OAK_FA_SPINE_URL` in `.env` to read the locked Trial Balance from the Financial Spine (read-only; **not yet tested
against the real system**). Without it, Reconciliation says **"No Trial Balance connected"**. The app does not fall back to
sample numbers.

## Optional: made-up data for local testing only
**Never run this on a real installation: its records are permanent.**
```powershell
cd backend ; .venv\Scripts\python scripts\seed_demo.py          # creates company DEMO-FA; --code OTHER makes another one
```
Only a company made by this script may read the sample Trial Balance in `backend/fixtures/`. For a demo company made before
that rule: `scripts\seed_demo.py --enable-sample-trial-balance CODE` (refused for any other company).

## Checks
```powershell
cd backend ; .venv\Scripts\python -m pytest      # builds and deletes its own temporary databases
cd frontend ; npx tsc --noEmit ; npm run build ; npm test
```

## Rules the code follows
* **Money is a `Decimal`, never a float.** Stored as `NUMERIC(18,2)`; rounded half up (`backend/app/money.py`).
* **The asset never holds a tax value.** Tax depreciation lives on the block.
* **Events are append-only.** A mistake is fixed by adding a correcting event, never by editing. The database enforces this.
* **Changes are recorded** by database triggers, with the acting user. Today that is always the default user.
* **Rule editions are never edited in place.** A prior year is computed on the rules that applied to it.
* **The Trial Balance is read through a read-only adapter** (`backend/app/adapters/trial_balance.py`), and only when locked.
* **Calculation engines are pure** (`backend/app/engines/`): no database or web code.
