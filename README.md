# Fixed Assets & Depreciation — One asset, three ledgers

A tool for a Chartered Accountant's fixed-asset work. Each asset is entered once. From the same events it works out three
ledgers and prepares draft working papers from them:

1. **Companies Act, Schedule II** depreciation
2. **Ind AS 16** depreciation
3. **Income-tax block** depreciation

> **Status: all 16 build stages are completed, with 1,135 backend and 125 frontend tests passing.**
> **It is NOT ready for real client use.** There is no sign-in or company access control, no Chartered Accountant has
> confirmed its tax and accounting rules, it has not been tested against a real external accounting system, and some
> requirements are only partly met.

## Read next
| Document | What is in it |
|---|---|
| [`docs/HANDOVER.md`](docs/HANDOVER.md) | **Start here.** Known gaps, tax rulings waiting for a CA, and external system connections still to be made |
| [`docs/AUDIT_REPORT.md`](docs/AUDIT_REPORT.md) | The full specification audit, requirement by requirement, with what changed in Stage 16 |
| `docs/*_CONVENTIONS.md` | The judgement calls made in each area, and their limits |

## What it does
| Screen | What you can do |
|---|---|
| 1 Register | Assets, asset classes, events (including transfers), the books bases side by side, components and splitting, impairment indicators, yearly review, revaluation and title deeds |
| 2 Blocks | Income-tax blocks (section 33): additions, the half-rate test, sales, depreciation, and the assets behind them |
| 3 Reconciliation | The register against a locked Trial Balance, register checks and findings |
| 4 Verification | Physical verification programmes, results typed in or imported from scans, discrepancies and treatment |
| 5 CWIP | Capital work in progress and intangibles under development, ageing, completion schedule |
| 6 Outputs | Schedule III fixed-asset note, CARO 3(i) pack, deferred tax bridge; print through the browser |

The top bar has **Entity** (the company) and **Financial year** (from 2025-26). There is **no sign-in**: the app does
everything as one default user (id 1). **Do not host it for other people.**

## The 16 completed stages
| Stage | What was built |
|---|---|
| 1 | Foundation and database |
| 2 | Versioned rule library with citations |
| 3 | Asset register, events, findings |
| 4 | Books depreciation (Schedule II, Ind AS 16) |
| 5 | Income-tax block engine |
| 6 | Trial Balance reconciliation |
| 7 | Screens 1 to 3 |
| 8 | Component accounting |
| 9 | Physical verification |
| 10 | Revaluation, impairment, title deeds |
| 11 | Capital work in progress |
| 12 | CARO 3(i) pack |
| 13 | Schedule III fixed-asset note |
| 14 | Deferred tax bridge |
| 15 | End-to-end test, printing, hardening |
| 16 | Transfers, splitting assets into components, AS 10 review, CARO quantity and attachment, expense-account check, scanned results, impairment indicators, typed-in prior-year figures, print check |

Also added along the way: freehold land, and keeping past years unchanged when a useful life, residual value or method
changes. "Completed" means built and tested. It does not mean every requirement is fully met: see the handover.

## What you need
* Python 3.11
* Node.js with npm
* PostgreSQL 16 (what it was built and tested with)

The commands below are for Windows PowerShell. Start each block from the project folder.

## Fresh setup
**1. Settings.** Copy the example file, then open `.env` and put your own PostgreSQL password in it. Never commit `.env`.
```powershell
Copy-Item .env.example .env
```

**2. Backend and database.**
```powershell
cd backend
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python scripts\create_db.py       # creates the database, once
.venv\Scripts\alembic upgrade head              # creates or updates the tables
.venv\Scripts\python scripts\initial_setup.py   # loads the statutory rules and creates user 1; no company
```

**3. Frontend.**
```powershell
cd frontend
npm install
```

After getting newer code, update an existing database before starting the app:
```powershell
cd backend
.venv\Scripts\alembic upgrade head
```

## Optional: demo data for local testing only
**Never run this on a real installation: the records it creates are permanent.** Run the fresh setup first.
```powershell
cd backend
.venv\Scripts\python scripts\seed_demo.py
```
It creates the made-up company `DEMO-FA` (use `--code OTHER` to create another one). Only a company made by this script
may read the sample Trial Balances in `backend/fixtures/`.

## Start the app
Use two terminals.

**Terminal 1, the backend** (http://127.0.0.1:8000, API description at http://127.0.0.1:8000/docs):
```powershell
cd backend
.venv\Scripts\uvicorn app.main:app --reload
```

**Terminal 2, the screens** (http://localhost:5173):
```powershell
cd frontend
npm run dev
```

### Adding a company
There is **no "Add company" screen** yet. Add one with `POST /api/entities` on the API description page, with the header
`X-User-Id: 1`. It needs a short `code`, a `name` and a `framework` (`ind_as`, `as` or `voluntary_ind_as`). Check the other
defaults too: tax regime, start of the financial year and depreciation convention.

### Trial Balance for reconciliation
Without a Trial Balance source, Reconciliation says **"No Trial Balance connected"**; sample numbers are never used for a
real company. The optional `OAK_FA_SPINE_URL` setting in `.env` is for reading a locked Trial Balance, read-only, from an
external accounting database. That connection is **not yet tested against a real system**.

## Run the tests
**Backend (pytest).** PostgreSQL must be running. The tests create and delete their own temporary databases.
```powershell
cd backend
.venv\Scripts\python -m pytest
```

**Frontend (Vitest), type check and build.**
```powershell
cd frontend
npx vitest run
npx tsc --noEmit
npm run build
```

## What is in the repository
| Path | What it is |
|---|---|
| `backend/` | Python API (FastAPI), database models (SQLAlchemy), migrations (Alembic), tests (pytest) |
| `backend/fixtures/` | Made-up Trial Balance files, used by the tests and the optional demo company |
| `frontend/` | React and TypeScript screens (Vite) |
| `docs/` | Handover, specification audit, conventions, and open accounting, tax and legal questions |
| `STAGE_0_ANALYSIS.md` | The original plan, kept as history |
| `.env.example` | Example settings, with placeholder passwords only |

## Rules the code follows
* **Money is a `Decimal`, never a float.** Stored as `NUMERIC(18,2)` and rounded half up.
* **The asset never holds a tax value.** Tax depreciation lives on the block.
* **Events are append-only.** A mistake is fixed by adding a correcting event, never by editing. The database enforces this.
* **Changes are recorded** by database triggers. Today they all name the default user.
* **Rule editions are never edited in place.** A prior year is computed on the rules that applied to it.
* **The Trial Balance is read only,** and only when it is locked.
* **Calculation engines are pure:** no database or web code.
