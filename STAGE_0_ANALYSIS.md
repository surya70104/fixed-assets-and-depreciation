# OAK Audit — Fixed Assets & Depreciation: Stage 0 Analysis

Prepared 25 November 2026. Source: `OAK_Audit_Fixed_Assets_and_Depreciation.docx` (a Word file, not Markdown).
Companion document: [docs/UNRESOLVED_QUESTIONS_REGISTER.md](docs/UNRESOLVED_QUESTIONS_REGISTER.md) (research on every open question).

**Approved decisions since this analysis was first presented**
- Stack: PostgreSQL 16, Python (FastAPI, SQLAlchemy, Alembic), React + TypeScript (Vite).
- PPE, intangibles and right-of-use assets live in **one `asset` table**.
- Cut-over opening balances are supported through an `opening` event type (register item Q14).
- Rule data (rates, Schedule II lives) is left empty until Stage 2; the user supplies the verified values.
- The locked Trial Balance is reached through a read-only adapter. A mock adapter is used until the real one is built (Stage 6).

---

## 1. What the specification asks for

**Core idea:** one asset, three bases (Schedule II, Ind AS 16, income-tax section 33), all computed from one stream of events.

### Functional requirements
| # | Requirement |
|---|---|
| F1 | Asset register: class, location, quantity, parent/component link, dates (acquired, put to use, disposed). |
| F2 | One event stream per asset: acquire, commission, improve, revalue, impair, transfer, dispose. Every basis reads the same events. |
| F3 | Schedule II and Ind AS engine: straight-line or written-down, useful life, residual value (normally at most 5%), justification for a non-standard life. |
| F4 | Block layer for tax: opening WDV, additions split by the 180-day test, deductions at consideration, additional depreciation, closing WDV. |
| F5 | Versioned, effective-dated rate and class library with citations; never edited in place. |
| F6 | Component accounting with exactly three states (componentised / assessed and not significant, with basis / not assessed), forced above a firm-set threshold. |
| F7 | Reconciliation to the locked Trial Balance by class: gross block, accumulated depreciation, net block. |
| F8 | Checks: register to ledger, additions to capex, CWIP transfers, depreciation recomputation, disposals, fully depreciated assets in use. |
| F9 | Physical verification programme: cycle, coverage, who/when/found/treatment. |
| F10 | CARO 3(i) pack, limbs (a)–(e). |
| F11 | Schedule III PPE note, CWIP ageing, intangibles-under-development ageing, completion schedule, title deeds. |
| F12 | Deferred tax bridge: book net block vs tax WDV by class, the rate, the movement. |

### Business rules
- **BR1** The asset never stores a tax written-down value; tax depreciation lives only on the block.
- **BR2** A sale while the block survives gives no tax gain or loss; consideration reduces the block; books still show their own gain or loss.
- **BR3** Store the dates and derive the 180-day test. Never store a yes/no flag.
- **BR4** A non-standard useful life with an empty justification is reported as a defect.
- **BR5** Unexplained depreciation differences and register-vs-ledger differences are findings, not rounding.
- **BR6** Rules are effective-dated; a prior year recomputes on the rules of that year.
- **BR7** Title-deed data is entered once and feeds both CARO 3(i)(c) and Schedule III.

### Screens
Register, Blocks, Reconciliation (Pass 1); Verification, CWIP, Outputs (Pass 2).

### Acceptance criteria
Ten tests in the specification (section 11). The spec's worked block example (opening WDV ₹40,00,000; depreciation ₹7,50,000; closing WDV ₹45,50,000) was re-computed and is correct; it becomes the first golden test.

## 2. Excluded from version one
Impairment testing itself · barcode/scanner hardware · lease accounting under Ind AS 116 (right-of-use assets are *held*, but the lease liability is not computed) · capital-gains computation when a block ceases to exist · automatic capital/revenue classification.

## 3. Implementation plan

### Pass 1 — Register and engines (7 person-weeks)
| Stage | Content | Depends on |
|---|---|---|
| 1 | Project scaffold, database, migrations, test set-up, money rules, audit trail, mock Trial Balance adapter | — |
| 2 | Versioned rule library (rates, Schedule II lives, citations) — data supplied by the user | 1 |
| 3 | Asset and event-stream schema completion, opening-balance import | 1 |
| 4 | Schedule II / Ind AS engine | 2, 3 |
| 5 | Block layer and section 33 engine (180-day test, additional depreciation, 40% cap, deductions) | 2, 3 |
| 6 | Real Financial Spine adapter, reconciliation, independent recomputation | 4, 5 |
| 7 | Screens 1–3 and Pass 1 acceptance run (tests 1, 2, 3, 5, 6, 7, 10) | 4, 5, 6 |

### Pass 2 — The outputs (6 person-weeks)
| Stage | Content | Depends on |
|---|---|---|
| 8 | Component accounting, threshold, three states (test 4) | 3, 4 |
| 9 | Verification programme and Screen 4 | 3 |
| 10 | Revaluation and impairment events, immovable property and title deeds (tests 8, 9) | 3, 4 |
| 11 | CWIP, ageing, completion schedule, Screen 5 | 3 |
| 12 | CARO 3(i) pack | 9, 10 |
| 13 | Schedule III note with CWIP and title-deed disclosures | 4, 10, 11 |
| 14 | Deferred tax bridge | 4, 5 |
| 15 | Screen 6, end-to-end scenario, hardening | 12, 13, 14 |

Stages 2 and 3 can run in parallel; so can 9, 10 and 11.

## 4. Architecture (in plain words)
| Layer | Choice | Why |
|---|---|---|
| Database | PostgreSQL 16 | Exact money, strict rules, triggers for audit and append-only data. |
| Backend | Python, FastAPI, SQLAlchemy, Alembic | Readable; good for calculation-heavy work; Alembic keeps database changes in numbered, replayable files. |
| Frontend | React + TypeScript (Vite) | Standard for table-heavy screens; TypeScript catches mistakes early. |
| Money | `Decimal` / `NUMERIC(18,2)`; never floating point; amounts travel as strings | A float can turn ₹7,05,000 into ₹7,04,999.9999. |
| Engines | Pure calculation modules without database access | Testable with the spec's numbers alone. |
| Events | Append-only; corrections add a row | Audit trail, and lets the 180-day test recompute when a date is corrected. |
| Tests | `pytest` (engines, API, database), `vitest` (screen helpers), Playwright later (screens) | |

## 5. Database plan
Spec tables: `asset`, `asset_basis`, `block`, `asset_event`, `verification`, `immovable`, `cwip`. Added: `rule_set` / `rule_version` / `rate_rule`, `asset_class`, `entity`, `app_user`, `entity_member`, `audit_log`; later `component_assessment`, `verification_programme`, `recon_run`, `finding`. Intangibles and right-of-use assets are rows in `asset` (`asset_kind`). Derived values (the 180-day result, charges, closing WDV) are computed, not typed in.

## 6. Testing strategy
1. Golden-number tests (the spec's block example, then hand-checked cases from a CA).
2. One automated test per acceptance criterion (10), named after the spec's numbers.
3. Boundary tests: day 179 vs 180, year-end dates, leap years, a sale that empties a block, a prior year recomputed on old rules.
4. Property checks, e.g. "closing WDV always equals opening + additions − deductions − depreciation".
5. Reconciliation tests against the mock trial balance, then the real one.
6. Screen tests for the screens of each pass.

## 7. Financial Spine integration
Read-only. The reconciliation stores the identifier and fingerprint of the exact locked Trial Balance it used, and refuses an unlocked one. Account-to-class mapping is needed. Until the real adapter exists, a mock with the same interface is used. See `backend/app/adapters/trial_balance.py` for what was found in the sibling `FINANCIAL-STATEMENTS` project.

## 8. Risks
Legal accuracy of seeded rates (highest) · the missing Spine contract · schema gaps (intangibles, right-of-use, opening balances, tax cost adjustments) · effort estimates assume rule data is supplied · scope creep into excluded areas · clients correcting dates late in the year.

## 9. Recommended order
Settle the open register items while building Stages 1–3; do Stage 5 before Stage 4 (the block engine is the riskiest and most distinctive); then Stage 6; screens last in each pass; Pass 2 output stages (12–15) last because they only read data.
