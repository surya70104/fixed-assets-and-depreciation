# Handover: Fixed Assets & Depreciation module

For the person who will attach this module to the workbench. All planned stages (1-15) are built.
**Built and tested is not the same as ready for real use:** read "Before real use".

## What it is
* Backend: Python 3.11, FastAPI, SQLAlchemy, Alembic, PostgreSQL 16. `backend/`. API description at `/docs`.
* Screens: React and TypeScript with Vite. `frontend/`. Six screens: Register, Blocks, Reconciliation, Verification, CWIP, Outputs.
* First-time setup and daily commands: `README.md`. After any update run `alembic upgrade head`.
* Checks: `cd backend ; .venv\Scripts\python -m pytest` and `cd frontend ; npx tsc --noEmit ; npm test ; npm run build`.
* Calculation engines (`backend/app/engines/`) are pure: no database or web code.
* Judgement calls, area by area: `docs/*_CONVENTIONS.md`. Open legal and accounting questions: `UNRESOLVED_QUESTIONS_REGISTER.md`.

## Before real use
### 1. Access control (the workbench has to provide it)
* **There is no login.** The screens send `X-User-Id: 1` on every request (`DEFAULT_USER_ID` in `frontend/src/api.ts`), and the
  backend believes whatever that header says. Anyone who can reach it can claim to be any user.
* So the change history (`created_by`, the audit log) names that one default user, **not the person at the keyboard**. Names
  that are typed in, such as who physically verified an asset, are recorded as typed.
* User 1 must exist, be active and be able to write (`scripts/create_dev_data.py` creates it in a new database).
* **Company access is not checked.** The `entity_member` table exists but nothing reads it: any user can read and, with a writing
  role, change **any company**.
* The screens have **no role choice, role label or read-only mode**: the tool is for a CA automating their own work. The
  backend still knows `preparer`, `reviewer` (both may write; there is no approval step) and `read_only`, and still refuses
  writes from a `read_only` user. These came from build instructions, not from the specification.
* To attach: replace `current_user` in `backend/app/api/deps.py` with the workbench's verified identity, check company
  membership there for **every** endpoint (including those addressed by asset, block or other record ids), and replace the
  fixed header in `frontend/src/api.ts` with whatever the workbench's login needs.
* Do not expose the app on a network until this is done.

### 2. A Chartered Accountant
Nothing here has been verified by a CA. In particular: the seeded rates and lives (several sources were read only through
reprints), Schedule III and CARO wording and formats, the deferred tax method, the revaluation and impairment treatment, the
10% test base, and the date from which CWIP ageing starts.

### 3. Real systems
* The Financial Spine (locked Trial Balance) has **never been connected**. Tests and the demo use JSON files. Set
  `OAK_FA_SPINE_URL` and test against real data; the adapter is `backend/app/adapters/trial_balance.py` and is read-only.
* No deployment, backup or restore procedure, monitoring or HTTPS set-up is included. Records are largely append-only, so
  decide on backups before entering real data.
* `npm` and Python dependencies were not scanned for known vulnerabilities in this project.

## Not built
* Income-tax: section 33(5) apportionment on succession, amalgamation or demerger, and 33(11) unabsorbed depreciation, are not
  calculated; 33(6) leased-building spending is not identified. The capital gain when a block ceases is not computed.
* Splitting an existing asset into components; part capitalisation of a CWIP project; transfers; impairment reversals and the
  revaluation reserve entries.
* Outputs are not frozen or signed off. "Print or save as PDF" prints what is on screen through the browser; there is no file
  export, and the browser print layout was checked only on screen, not on paper or in a saved PDF.
* No rounding to thousands or lakhs. Depreciation conventions other than exact days are refused. The deferred tax bridge
  needs an April to March financial year.
* Asset tagging, scanning, lease accounting and impairment testing were out of scope in the specification.

## The specification's ten acceptance tests
| # | Where it is tested (`backend/tests/`) |
|---|---|
| 1 No tax value on the asset | `test_schema.py`, `test_stage3.py` |
| 2 A sale gives no tax gain while the block survives | `test_tax_engine.py`, `test_stage4_api.py`, `test_stage5_api.py` |
| 3 The 180-day date recomputes the block | `test_tax_engine.py`, `test_stage5_api.py` |
| 4 Component states above the threshold | `test_stage8_components.py` |
| 5 Non-standard life needs a justification | `test_stage3.py` |
| 6 Independent depreciation recomputation | `test_recon_engine.py`, `test_stage6_api.py` |
| 7 Ties to the locked Trial Balance by class | `test_recon_engine.py`, `test_stage6_api.py` |
| 8 Title deeds and disclosure rows | `test_stage10_value_and_title.py` |
| 9 Revaluation 10% test | `test_stage10_value_and_title.py` |
| 10 Effective-dated rules with citations | `test_rules.py`, `test_stage5_api.py` |

`test_stage15_end_to_end.py` runs one company's year through every output and checks that they agree.

## Found and fixed in Stage 15
1. Hostile or mistaken input (huge ids and amounts, over-long text, hidden characters, an unlimited year) crashed the app.
2. **An asset dated in an impossible year was accepted and then crashed the company's depreciation reports.** Dates are now
   limited to 1900-2100, and an already-saved one affects only its own asset.
3. **Reconciliation reported a false difference after a revaluation.** Stored runs keep the old lines: run it again.
4. Entering an asset got slower with every asset already in its class.
5. A year whose assets were all left out of the Schedule III note showed as zero.
6. The list of financial years stopped at 2026-27.

## Speed, measured on a developer laptop
With 800 simple assets in one class, each output took 4 to 8 seconds, measured before the data-entry speed fix (which does not
change how reports are worked out). Reports are worked out on every request; for much larger registers, expect to add caching or
to cut repeated database queries.
