# Specification and codebase audit: Fixed Assets & Depreciation

> **Stage 16 update (27 Nov 2026).** The rows for R3, R7, R9, R17, R21, R27, R28, R32, R33, R40 and R51, and the list "Not
> complete", have been brought up to date. See **section G** for what was done, how it was checked and what is still limited.
> Everything else, including the test counts in section D and the verdict in section F, is as first written.
>
> **This is a snapshot of commit `fba914f`, kept as written (except as said above).** In the commit that added this file, these findings were
> addressed: **R12** (half-rate rule), **U1** (sample Trial Balance fallback), **U2** and **D2** (demo wording), **U3** (set-up),
> **D1** (CWIP loading), **U4 to U7** (unused code), and the stale statements in section E. All other gaps remain: see
> `HANDOVER.md`, "Known Gaps & CA Review Items". Test counts and verdict below are those of the snapshot.

Audited 27 Nov 2026, commit `fba914f`. **No project file was changed.**

**What "Met" means:** the code exists, matches the specification's words, and automated tests cover it (the full suites passed).
It does **not** mean a Chartered Accountant has confirmed the law or accounting.

**Source:** `D:\OAK_Audit_Fixed_Assets_and_Depreciation.docx`, all 11 sections and tables, re-read for this audit. It is
**not inside the repository**. Code paths below are under `backend/app/` and tests under `backend/tests/`.

---

## A. Items on the audit list that are NOT in the specification
Searched in the full text of the document.

| Item | In the spec? | In the app? |
|---|---|---|
| Form 3CD Clause 18 | **No** | **Not built.** Block figures that such a clause would draw on are on the Blocks screen |
| "Schedule III Note 11" (numbering) | **No.** It asks for "the PPE note" | PPE note built; no note number |
| Ind AS 12 | **No.** It asks for a "deferred tax bridge" | Bridge built; not verified against Ind AS 12 or AS 22 |
| Ind AS 38 | **No** | Intangibles are held and shown; Ind AS 38 not separately implemented or verified |
| Exports (file, Excel, PDF) | **No.** Only "prints", in "The shape of done" | Browser print only |
| Cut-over balances | **No** (came from your build prompts) | Built; needed by real clients |
| Freehold land | **No** | Built; a sensible necessity |
| Exact `Decimal` maths | **No** (build decision) | Built and tested (`money.py`, `test_money.py`) |
| Roles, login | **No** | Screens have none; backend roles remain |

Ind AS 116 appears once, as **excluded** (lease accounting). The spec does require right-of-use assets in the register.

---

## B. Requirement checklist

### Spec section 1: one asset, three bases
| ID | Requirement | Status | Code / test, and gap |
|---|---|---|---|
| R1 | One asset, three bases from one set of events | Met | `models.py`, `engines/`; `test_stage15_end_to_end.py` |
| R2 | Events: acquire, commission, improve, revalue, impair, dispose | Met | `services/events.py`; engines |
| R3 | **Transfer** event, read by each basis | **Completed (Stage 16)** | A transfer records the old and new location, the register shows the latest one, parts move with their asset and the history stays. A move between the company's own locations changes no books or tax figure. Transfers recorded earlier without a location are still flagged. `test_stage16_register.py` |
| R4 | Schedule II: straight line or written down, prescribed life | Met | `engines/book_depreciation.py`; `test_book_engine.py`, `test_rules.py` |
| R5 | Residual normally not above 5% | Met (finding) | `findings.py`; `test_stage3.py` |
| R6 | Different life needs disclosure and technical justification | Met for the defect | `findings.py`. A separate disclosure schedule of such lives is not produced |
| R7 | Unit: the asset and significant components | Met, with a limit | See R17 |
| R8 | Ind AS 16: from the date available for use | Met | `available_for_use_on`; `test_book_engine.py` |
| R9 | "Ind AS 16 / AS 10": life and residual reviewed at least annually | **Completed (Stage 16)** | An AS company's Schedule II basis is listed for review; other companies' Ind AS basis. `services/basis_review.py`; `test_stage16_register.py` |

### Section 2: tax is on the block
| ID | Requirement | Status | Evidence and gap |
|---|---|---|---|
| R10 | No tax value on the asset; asset points at a block | Met | `test_stage3.py::test_asset_has_no_tax_value_and_no_stored_180_day_flag` |
| R11 | Block: opening WDV, split additions, deductions at consideration, closing | Met | `engines/tax_block.py`; `test_tax_engine.py` (includes the spec's 7,50,000 example) |
| R12 | Half rate where the asset is **acquired in the year** and used under 180 days | **DIFFERS** | The engine tests only the put-to-use date. **Run: bought 1 Jun 2025, first used 10 Dec 2026: half rate, 7,500, where a literal reading gives 15,000.** `test_stage5_api.py::test_the_acquisition_date_does_not_matter_only_the_put_to_use_date` locks this in. Recorded as a judgement in `TAX_BLOCK_CONVENTIONS.md` #4. **A CA must decide.** |
| R13 | Store dates, derive the test; a corrected date recomputes | Met, with a manual step | The live view recalculates and marks the saved block out of date; saved figures change only on **Recompute** (confirmed by a run) |

### Section 3: section 33
| ID | Requirement | Status | Evidence and gap |
|---|---|---|---|
| R14 | Additional depreciation 20%, or 10% + 10% | Met for the 2025 Act | `test_stage5_api.py`. For 1961-Act years the under-180-day split is refused, not computed |
| R15 | Eligibility (manufacturing / power) and exclusions: ships, aircraft, second-hand, office appliances, road vehicles, offices or homes | **Partial** | Only the `SHIPS` block is excluded in code. Everything else relies on one tick box. No second-hand field, no business-type check. **Run: a ticked office item in the furniture block received 20,000.** |
| R16a | 33(5) apportionment by days on succession etc. | **Missing** | Citation text only |
| R16b | 33(6) leased building treated as owned | **Partial** | Can be entered as an ordinary building asset; not identified |
| R16c | 33(7) applies whether or not claimed | Met in effect | There is no option to skip depreciation |
| R16d | 33(11) unabsorbed depreciation carried forward | **Missing** | Citation text only |
| R16e | Citations use section 33, not 32, from 1 Apr 2026 | Met | Run: 2026-27 rules cite the 2025 Act only; 2025-26 cite the 1961 Act |
| R16f | Versioned, cited, effective-dated, never edited; "the same library the Compliance Calendar uses" | **Partial** | Own library with sealing triggers (`test_rules.py`). **Not the Compliance Calendar's** (never accessed). **All 20 rules returned in the audit query are marked unverified** |
| R16g | Confirm block-ceases / capital-gain section before seeding | Open | The app flags it and cites section 74 from research. Not confirmed by a CA |

### Section 4: components
| ID | Requirement | Status | Evidence and gap |
|---|---|---|---|
| R17 | Three states only; question cannot go unanswered above a firm-set threshold | **Completed (Stage 16)**, with a limit | An existing asset can now be split into components, **only as at the first day of a financial year**, and not before a later improvement, revaluation, impairment, disposal or basis change. Cost, accumulated depreciation and net block are unchanged in total on that day. A class with no threshold is shown as not tested. `services/splits.py`; `test_stage16_register.py` |
| R18 | Non-standard life with empty justification is a surfaced defect | Met | `test_stage3.py` |

### Section 5: reconciliation and verification
| ID | Requirement | Status | Evidence and gap |
|---|---|---|---|
| R19 | Against the locked TB **in the Financial Spine**, by class: gross, accumulated, net; differences are findings | **Partial (unproven)** | `engines/reconciliation.py`, lock guard, tests. The Spine adapter is tested against a stand-in only; **never connected to the real Spine**. Without a setting, JSON sample files are read |
| R20 | Register to ledger by class | Met | `test_recon_engine.py` |
| R21 | Additions: revenue capitalised **and capital written off**, **both** against the threshold | **Improved, still Partial** | New check: expense accounts a person maps for review (such as repairs) are flagged when the **account balance** is above the threshold. A Trial Balance holds totals only, so a single purchase cannot be seen: the voucher examination is for a person. Unmapped expense accounts are not examined. `test_stage16_checks.py` |
| R22 | CWIP: assets still in CWIP after put to use | Met by inference | `_cwip_check`: matches amounts (the TB has no asset detail); also a date check on linked projects |
| R23 | Depreciation recomputed and compared | Met | Same books engine as the register screens, compared with the ledger |
| R24 | Disposals: no consideration, and consideration with no asset removed | Met | `test_recon_engine.py` |
| R25 | Fully depreciated, still in use | Met | same |
| R26 | Verification: cycle plan, selection, who, when, found, treatment, coverage | Met | `services/verification.py`; `test_stage9_verification.py` |
| R27 | "Accepts a scanned result when something else produces one" (section 10) | **Completed (Stage 16)** | Single results carry a source and scan reference; a CSV batch (up to 2,000 rows) is recorded all or nothing, with differences recorded as discrepancies. The app reads text rows, not barcodes or images. `test_stage16_checks.py` |

### Section 6: CARO 3(i)
| ID | Requirement | Status | Evidence and gap |
|---|---|---|---|
| R28 | (a) List assets **lacking quantity** or location | **Completed (Stage 16)**, with a limit | Quantity is no longer assumed; a tangible asset without one is listed and it can be recorded later. **Assets entered before Stage 16 keep the 1 they were given**, which may never have been checked |
| R29 | (b) From the programme: coverage, findings, treatment | Met | `test_stage12_caro.py` |
| R30 | (c) Per-property field; prescribed format for each failure | Met; format unverified | `services/titles.py`. Format taken from secondary sources |
| R31 | (d) Registered valuer; amount of change at 10% per class | Met; base unsettled | Shows opening and closing |
| R32 | (e) Recorded, **with the representation attached** | **Completed (Stage 16)** | PDF, PNG, JPEG or .docx up to 5 MB, stored in the database, download unchanged. Without it the limb says information is missing. The type is checked from the name and first bytes only; **there is no virus scan** |

### Section 7: Schedule III and deferred tax
| ID | Requirement | Status | Evidence and gap |
|---|---|---|---|
| R33 | PPE note by class with comparative | **Completed (Stage 16)**, typed in | Where the app cannot work out a class's earlier year, its movement can be typed from the signed accounts. It must add up, is checked against this year's opening, and is labelled as typed in. The app cannot verify it |
| R34 | CWIP ageing in four buckets, in progress and suspended apart | Met; basis unconfirmed | Both start dates offered. Exactly 3 years falls in "over 3" |
| R35 | Same for intangibles under development | Met | `test_stage11_cwip.py` |
| R36 | Completion schedule for overdue or over-cost | Met | same |
| R37 | Title-deed disclosure from the same data, entered once | Met; format unverified | `test_stage13_schedule_iii.py` |
| R38 | Bridge: **book net block by class, tax WDV by block, difference**, rate, movement. "The shape of done" says **"the difference by class"** | **Partial** | Books are shown by class and block; the **difference and tax are by block only**. Where a block holds several classes there is no difference by class (tax has no class value; any split needs a CA's rule) |
| R39 | Every line traceable to assets | Met for books | Tax additions and sales name assets; opening WDV is one entered figure per block |
| R40 | It "prints" | **Completed (Stage 16)** for two outputs | The Schedule III note and the deferred tax bridge were printed to PDF with headless Edge from saved copies of the screen, and read. **The CARO pack and printing on paper were not checked.** No file export |

### Section 8: data model
Compared by introspection of all 29 tables.

| ID | Table | Status | Notes |
|---|---|---|---|
| R41 | asset, block | Met | `class` is `asset_class_id` / `block_class_code` |
| R42 | asset_basis `opening_wdv, charge, closing_wdv` | Differs by design | Not stored; calculated on demand |
| R43 | asset_event `recorded_by` | Differs in name | Column is `created_by` |
| R44 | verification | Met, split | 4 tables |
| R45 | immovable `disclosure_row` | Differs by design | Generated, not stored |
| R46 | cwip `cost_to_date, status, capitalised_on` | Differs by design | Derived from `cwip_event` |

### Sections 9 and 10: screens, scope
| ID | Requirement | Status | Notes |
|---|---|---|---|
| R47 | Screen 1: by class and location, three bases side by side, component state | Met | The tax "basis" shows the block link, since an asset has no tax value |
| R48 | Screen 2: tax computation with assets behind every figure | Met except opening WDV | See R39 |
| R49 | Screens 3, 4, 5 | Met | |
| R50 | Screen 6: all five outputs | Met | CWIP ageing sits inside the Schedule III note |
| R51 | Impairment: **records the indicators** and the event (section 10) | **Completed (Stage 16)** | A dated, categorised log of indicators on each asset, with or without an impairment; an impairment can point to one. The categories are the app's own list. No recoverable amount is calculated (excluded by the spec) |
| R52 | Right-of-use assets held; in PPE note and CARO (d) | Met | Shown as a separate section |
| R53 | Capex/revenue: threshold applied, judgement flagged for a person | Met | Subject to R21 |
| R54 | Excluded items not built (recoverable amount, scanner, lease accounting, capital gain, auto-classification) | Met | None was built |

### Section 11: acceptance tests (all inside the 1,052 passing)
| # | Status | Main automated evidence |
|---|---|---|
| 1 | Met | `test_stage3.py::test_asset_has_no_tax_value_and_no_stored_180_day_flag`, `test_schema.py` |
| 2 | Met | `test_stage5_api.py::test_acceptance_test_2_tax_shows_no_gain_while_books_show_their_own` |
| 3 | Met (saved block needs Recompute) | `test_stage5_api.py::test_a_correction_that_crosses_180_days_moves_the_asset_between_the_pools` |
| 4 | Met (see R17) | `test_stage8_components.py::TestAcceptance4` |
| 5 | Met | `test_stage3.py::test_departing_life_without_justification_raises_a_defect` |
| 6 | Met | `test_stage6_api.py::test_an_unexplained_difference_is_an_open_finding` |
| 7 | Met on sample Trial Balances (see R19) | `test_recon_engine.py`, `test_stage6_api.py`, end-to-end |
| 8 | Met | `test_stage10_value_and_title.py::TestAcceptance8` |
| 9 | Met | `test_stage10_value_and_title.py::TestAcceptance9` |
| 10 | Met | `test_rules.py`, `test_stage5_api.py::test_a_prior_year_recomputes_on_its_own_rules_after_a_newer_edition_is_in_use` |

**"The shape of done":** the end-to-end test covers it on a made-up company, with a Trial Balance **built from the register** (so
"ties on the first run" shows the comparison works, not that a real ledger ties). It has 8 unassessed assets after one sale, not
nine, and does not count forty-one events.

**The acceptance tests passing does not mean every requirement is met:** see the Partial, Missing and Differs rows above.

### Not complete: the full list (after Stage 16)
* **Missing:** R16a (33(5)), R16d (33(11)).
* **Partial:** R15 additional depreciation, R16b, R16f, R19 real Spine, R21 written-off capex (account totals only),
  R38 difference by class.
* **Completed with a stated limit:** R17, R28, R32, R33, R40 (see their rows).
* **Design differences to tell the senior:** R42, R43, R45, R46.

---

## C. Unwanted additions audit

### Remove or fix (recommended)
| # | Finding | Why |
|---|---|---|
| U1 | Without `OAK_FA_SPINE_URL`, the app reads **made-up Trial Balances** from `backend/fixtures` in the normal workflow (`api/deps.py`) | A demo shortcut in a real path. A real company coded `DEMO` or `DEMO-FA` would be matched to sample numbers. Make it opt-in |
| U2 | Register screen text: "Create an entity (for example with the **demo seed command**)" and "run the demo seed command"; Reconciliation shows "fixture file" | Developer and demo wording shown to a CA |
| U3 | First-time setup `create_dev_data.py` creates a **DEMO company** and three demo users | A real set-up gets demo data. There is no script that creates only user 1 |
| U4 | `GET /api/me` | No screen calls it since the role label was removed |
| U5 | `all_lines` in `adapters/trial_balance.py` | Referenced nowhere |
| U6 | `block_rate`, `is_standard_life`, `sample_trial_balance` | Used only by tests |
| U7 | Reviewer and viewer demo users; `seed_demo.py` prints "ids for the role switcher" | Leftover from the removed dropdown |
| U8 | `business_use_pct` is collected but never applied (a warning only); `part_pct_guidance` is not in the spec | Fields that can suggest they change figures |
| U9 | `pytest` and `httpx` listed in the runtime `requirements.txt` | Test tools mixed with runtime packages (minor) |

### Unused by screens, but reasonable to keep or decide with the senior
* `POST /api/entities` (**essential**: the only way to add a company, and the likely workbench entry point).
* `GET /api/health` (monitoring).
* `GET`/`PATCH /api/blocks/{id}`, `GET /api/rules/{set}/{class}`, `GET /api/book-depreciation/disposals`,
  `GET /api/caro-benami`, `GET /api/deferred-tax-rates` (read and history calls with no screen).
* `entity_member` table: **application code never reads it** (no company access control). Do not just delete it: it is the
  natural place for that check.
* Backend roles and the read-only refusal: no screen use now; useful if the workbench sends roles.

### Standard essentials (keep)
Migrations, `alembic check`, README, handover, convention documents, tests, `.env.example`, `audit_log` (written by database
triggers, which is why no Python reads it), `created_by` = default user, error boundary, `demo_seed.py` and sample files **as
test material** (tests depend on them), `uvicorn`, `psycopg`.

### Extras beyond the spec that are helpful
Cut-over balances, freehold land, shift working, change-in-estimate history, CWIP-to-ledger total check, print button.

### Also checked
75 endpoints, 29 tables, packages. Every frontend API function is used; no unused frontend export or CSS class found. Runtime
front-end packages are only `react` and `react-dom`. **Packages were not scanned for security vulnerabilities.** The unused-code
search is by name, so it can miss subtler dead code.

---

## D. Verification run
| Check | Result |
|---|---|
| `pytest` | **1052 passed, 0 failed** (warnings hidden in this run; earlier runs showed one library deprecation warning) |
| `tsc --noEmit` | **Passed**, exit 0 |
| `npm run build` | **Passed** |
| `vitest run` | **103 passed in 16 files, 0 failed** |
| `alembic upgrade head` on a new empty database (real command line) | **Passed**; run again, still fine; `alembic check` exit 0; 29 tables; no rows |
| Six screens, **no users and no companies** | No crash. "Could not load your companies: Unknown or inactive user". 401 messages in the console |
| Six screens, **one user, no company** (rule library not loaded) | No crash, write buttons disabled. **Defect D1** below. Blocks shows "No rule edition covers this year" (expected: `seed_rules.py` not run in this check) |
| Temporary probes for R3, R9, R12, R13, R15, R16e, R17, R28 | Run once, then deleted |

**D1:** with no company, **CWIP shows "Loading work in progress..." forever.**
**D2:** with no company, Register shows demo-seed wording (U2).

---

## E. Repository and handover hygiene
| Check | Result |
|---|---|
| `git status` | Clean. 12 commits, one branch, no remote, no stash. Nothing pushed |
| `.gitignore` | Covers `.env`, `.venv/`, `node_modules/`, `dist/`, caches, logs. It does not cover database dumps or spreadsheets |
| `.env` | Exists on disk, ignored, **not in any commit** |
| Database password | **Not found** in any version of any file or any commit message |
| Common key formats in history | None found |
| `.env.example` | Placeholder passwords only |
| Temporary scripts, backups, logs tracked | None found by name |
| Fresh clone | 199 tracked files present. The clone was **not** installed or built |
| Commit identity | **surya, suryahari600@gmail.com** is stored in the commits |
| Another project's details | `adapters/trial_balance.py` (top comment) and `STAGE_0_ANALYSIS.md` name `D:\FINANCIAL-STATEMENTS` and describe its tables. **Ask the senior whether this may be shared** |
| Specification document | Not in the repository; send it separately if wanted |

### Stale or wrong statements
| File | Problem |
|---|---|
| `README.md` folder table | **"Outputs is a placeholder"** (false); Outputs missing from the screen list; `docs/` described as only the question register |
| `README.md` rules | "Stage 2 **will** fill the rule tables"; "a mock stands in **until Stage 6**" |
| `README.md` | "See the screens (Stage 7)"; stage wording throughout; does not say a company can only be added through the API |
| `docs/HANDOVER.md` | Says all stages are built but **does not list** R12, R15, R21, R27, R28, R32, R38, R51, R9; does not mention the sample-file fallback (U1) |
| `docs/VERIFICATION_CONVENTIONS.md` | "The CARO pack is a later stage" |
| `docs/REVALUATION_AND_TITLE_CONVENTIONS.md` | "deferred tax ... (a later stage)" |
| `services/blocks.py`, `models.py` comments | "Stage 3 stores opening figures only", "Empty until Stage 2" |

No old **Role dropdown instruction** remains in `README.md` or `docs/HANDOVER.md`.

---

## F. Verdict
**Not 100% ready.** Three different questions:

| Question | Answer |
|---|---|
| Safe to push to a **private** repository as far as secrets go? | **Yes** on what was checked, once the sharing of the other project's details and your commit email are accepted |
| Ready to **hand over as complete**? | **No.** One rule differs from the spec's words, two tax items are missing, several are partial, and the README and handover are wrong or incomplete |
| Ready for **real client use**? | **No.** No login or company access control, no CA review, real Spine never connected |

### Suggested order
1. **Before pushing:** fix the README; complete the handover with the gaps above; fix stale comments; fix D1 and U2; make the
   sample-file fallback opt-in (U1); add a way to create only user 1 (U3); decide on the other project's details and the email.
2. **Ask the senior or a CA:** R12 first (it changes tax figures), then R38, R15, 33(5) and 33(11), and R9.
3. **Then build** what they confirm: quantity "not recorded" (R28), attachments (R32), transfer (R3), written-off check (R21).

---

## G. Stage 16: what changed after this audit
| Item | Done | Still limited |
|---|---|---|
| Transfers (R3) | Location follows the latest transfer; old and new kept on each entry | Only between the company's own locations. No transfer between companies or classes |
| Splitting (R7, R17) | Cost, accumulated depreciation and residual divided in proportion; own life per part if wanted | First day of a financial year only; cannot be undone; history before it is closed. After the split each side rounds its own yearly charge, so totals can differ from the unsplit figure by up to a paisa a year |
| AS 10 review (R9) | AS companies get a review list | The app records the review; it does not do it |
| CARO (a) and (e) (R28, R32) | Missing quantity listed; document attached and required | Older assets keep quantity 1; no virus scan |
| Written-off check (R21) | Mapped expense accounts above the threshold are flagged | Account totals only |
| Scans, indicators, comparative, printing (R27, R51, R33, R40) | As in the rows above | As in the rows above |

**How it was checked:** `pytest` **1135 passed**; `vitest` **125 passed in 17 files**; `tsc --noEmit` and `npm run build`
passed. Migration 0014 upgrades and downgrades and matches the models. A crash probe sent 16,697 hostile requests to 83
operations on a temporary database: it found one crash (a quantity such as 0.000000001), which was fixed; the second run
found none. A split, a transfer, a scan import, typed-in comparative figures and a Benami attachment with download were
tried in a browser on a temporary database. **Tests passing is not a Chartered Accountant's confirmation:** how a split divides
history, the review for AS 10 companies and the new checks all need CA review.

**Unchanged and still open:** section 33(5), 33(11), 33(6) and 33(8) eligibility, deferred tax by class, the Compliance
Calendar, the real Financial Spine, and login with company access. The verdict in section F still holds for real client use.
