# Handover: Fixed Assets & Depreciation module

For the senior reviewing the module and whoever attaches it to the workbench.

**All 15 build stages are done. Built and tested is not the same as complete or ready for real use.** The specification audit is
in [`AUDIT_REPORT.md`](AUDIT_REPORT.md).

## What it is
* Backend: Python 3.11, FastAPI, SQLAlchemy, Alembic, PostgreSQL 16 (`backend/`). API description at `/docs`.
* Screens: React and TypeScript with Vite (`frontend/`): Register, Blocks, Reconciliation, Verification, CWIP, Outputs.
* Set-up and daily commands: `README.md`. After any update run `alembic upgrade head`.
* Checks: `cd backend ; .venv\Scripts\python -m pytest` and `cd frontend ; npx tsc --noEmit ; npm run build ; npm test`.
* Judgement calls, area by area: `docs/*_CONVENTIONS.md`. Open questions: `UNRESOLVED_QUESTIONS_REGISTER.md`.

## Complete and covered by automated tests
Subject to the gaps below and to CA review.
* One asset register with Schedule II and Ind AS bases from one set of events; cut-over balances; freehold land; `Decimal` money.
* A change of useful life, residual value or method applies from a date, or is an explained correction.
* Income-tax blocks: no tax value on the asset, the half-rate test from dates, additional depreciation on the 2025 Act, sales
  against the block, the 1961 and 2025 rule editions kept apart.
* Reconciliation by class to a locked Trial Balance and the six register checks (**on sample and test data only**).
* Component states against a firm-set threshold; the finding for an unjustified non-standard life.
* Physical verification programmes, coverage, discrepancies and treatment.
* Revaluation with the 10% test by class; impairment events; title deeds entered once for both disclosures.
* CWIP and intangibles-under-development ageing and the completion schedule.
* CARO 3(i) facts, the Schedule III movement note with comparative, and the deferred tax bridge by tax block.
* The specification's ten acceptance tests (table at the end), and one company's year run through every output.
* A new installation: user 1 and the rule editions, no company, no sample numbers.

## Changed after the audit
1. **Half rate (section 33(4)).** It now needs the asset to be **acquired in the same tax year** as its first use **and** used
   under 180 days, as the specification words it. Before, only the first-use date was tested. An asset acquired in an earlier
   year now gets the full rate. An improvement counts as acquired on its own date. **This follows the specification's wording
   and the project owner's instruction; a CA has not confirmed it.** Blocks saved before the change that it affects now show as
   out of date: recompute them, earliest year first. The deferred tax bridge will not use them until then.
2. **Sample Trial Balances are no longer used automatically.** Only a company made by the demo seed may read them
   (`entity.uses_sample_trial_balance`, which the API cannot set).
3. First-time set-up (`scripts/initial_setup.py`) creates user 1 and loads the rules, with no company.
4. CWIP no longer shows "Loading" for ever with no company; demo wording removed from empty screens; unused code removed.

## Known Gaps & CA Review Items

### Requirements missing or only partly met
| Area | Gap |
|---|---|
| **Section 33(5)** | Apportionment by days on succession, amalgamation or demerger is **not calculated** (citation text only) |
| **Section 33(11)** | Unabsorbed depreciation carried forward is **not calculated** (needs taxable profits) |
| **Leased building capex, 33(6)** | Can be entered as an ordinary building asset; the app does not identify or treat it separately |
| Additional depreciation, 33(8) | Only ships are excluded in code. Second-hand assets, office appliances, road vehicles, office or residential installation and the kind of business rest on **one tick box** |
| **AS 10 yearly review** | The annual review of useful life and residual value lists only Ind AS bases: **an AS company gets no assets to review** |
| **Deferred tax by class** | The books net block is shown by class, but the **difference and deferred tax are by tax block only**. "The difference by class" needs a CA's allocation rule |
| **Splitting existing assets** | An asset already in the register **cannot be split into components**; only at first entry (new or cut-over) |
| **Transfers** | A transfer can be recorded, but **books and location do not change**; tax only warns. No ledger or register update follows |
| **CARO (e) attachment** | The benami representation is a **text reference only; no document can be attached**. The app stores no attachments at all |
| CARO (a) quantity | Quantity defaults to 1, so an asset **lacking quantity can never be listed** |
| Capital expenditure written off | Only additions in the register are tested against the threshold; **expense accounts are not examined** |
| Scanned verification results | Entered one at a time with free-text evidence; no scan source field or bulk intake |
| Impairment indicators | One free-text box on the impairment event; no separate record of indicators |
| Schedule III comparative | For assets brought forward, the prior year cannot be entered: it is marked **Incomplete** |
| Rule library | Its own library, not the Compliance Calendar's. **The seeded rules are marked unverified** |
| Printing | Browser print only, checked on screen. **Never printed or saved as PDF.** No file export |
| Not built or not asked | Form 3CD Clause 18, part capitalisation of CWIP, impairment reversals, revaluation reserve entries, rounding to lakhs |

The data model calculates some values the specification lists as columns (`asset_basis` opening WDV, charge, closing WDV;
`cwip` cost to date, status, capitalisation date; the title-deed disclosure row), and `recorded_by` is called `created_by`.

### For a CA to decide (start here)
1. The half-rate rule above, including how improvements are treated.
2. Seeded rates and useful lives (several sources were read only through reprints).
3. Whether 33(5) and 33(11) must be calculated, and the 33(8) eligibility checks needed.
4. The deferred tax method, a split by class, leased assets, and revaluation. Ind AS 12 and AS 22 were not verified.
5. Schedule III and CARO formats and wording; the 10% test base; the date from which CWIP ageing starts.
6. Revaluation and impairment treatment; the AS 10 review.

## Before real use
### 1. Access control (the workbench has to provide it)
* **There is no login.** The screens send `X-User-Id: 1` on every request (`DEFAULT_USER_ID` in `frontend/src/api.ts`), and the
  backend believes whatever that header says. Anyone who can reach it can claim to be any user.
* So the change history names that default user, **not the person at the keyboard**. Typed names, such as who verified an
  asset, are recorded as typed.
* **Company access is not checked.** The company membership table, **`entity_member`**, is **deliberately kept for the
  workbench integration** but nothing reads it yet: any user can read and, with a writing role, change **any company**.
* The screens have no role choice or read-only mode. The backend still knows `preparer`, `reviewer` (both may write; there is
  no approval step) and `read_only`, and refuses writes from `read_only`.
* To attach: replace `current_user` in `backend/app/api/deps.py` with the workbench's verified identity, check membership
  (`entity_member`) there for **every** endpoint, including those addressed by asset, block or other record ids, and replace
  the fixed header in `frontend/src/api.ts`. Do not expose the app on a network before this.

### 2. Companies
There is no "Add company" screen. The workbench is expected to create companies here (for example with `POST /api/entities`,
which exists for that), keep later changes in step, and not create the same company twice. **None of that is built.**
Assets do not arrive from the workbench unless that is built too.

### 3. Real systems and operations
* The Financial Spine has **never been connected**. Set `OAK_FA_SPINE_URL` and test with real data
  (`backend/app/adapters/trial_balance.py`, read-only).
* No deployment, backup or restore procedure, monitoring or HTTPS set-up. Records are largely append-only.
* Python and npm packages were not scanned for known vulnerabilities.

### Kept on purpose although no screen uses them
`entity_member`; `POST /api/entities`; `GET /api/health`; read and history calls for blocks, rules, disposals, benami entries
and deferred tax rates. The business-use percentage on an asset is stored and raises a warning but **does not change any
figure** (33(3)(b) needs a CA's proportion). The component "part percentage" is guidance only.

## The specification's ten acceptance tests
| # | Where it is tested (`backend/tests/`) |
|---|---|
| 1 No tax value on the asset | `test_schema.py`, `test_stage3.py` |
| 2 A sale gives no tax gain while the block survives | `test_tax_engine.py`, `test_stage4_api.py`, `test_stage5_api.py` |
| 3 The 180-day date recomputes the block (saved figures change on Recompute) | `test_tax_engine.py`, `test_stage5_api.py` |
| 4 Component states above the threshold | `test_stage8_components.py` |
| 5 Non-standard life needs a justification | `test_stage3.py` |
| 6 Independent depreciation recomputation | `test_recon_engine.py`, `test_stage6_api.py` |
| 7 Ties to the locked Trial Balance by class (sample data) | `test_recon_engine.py`, `test_stage6_api.py` |
| 8 Title deeds and disclosure rows | `test_stage10_value_and_title.py` |
| 9 Revaluation 10% test | `test_stage10_value_and_title.py` |
| 10 Effective-dated rules with citations | `test_rules.py`, `test_stage5_api.py` |

Passing them does not close the gaps above.

## Speed, measured on a developer laptop
With 800 simple assets in one class, each output took 4 to 8 seconds. Reports are worked out on every request.

## Before sharing the repository
`backend/app/adapters/trial_balance.py` (top comment) and `STAGE_0_ANALYSIS.md` name the sibling financial-statements project
and describe some of its tables. Confirm that this may be shared.
