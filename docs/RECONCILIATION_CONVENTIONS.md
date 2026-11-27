# Reconciliation to the locked Trial Balance: conventions (Stage 6)

Code: `backend/app/adapters/trial_balance.py` (where the Trial Balance comes from), `backend/app/engines/reconciliation.py`
(the pure comparison and the six checks), `backend/app/services/reconciliation.py` (gathers both sides, stores runs, keeps
findings in step). **A Chartered Accountant should confirm each judgement call below.**

## The Trial Balance and the lock
| # | Topic | What happens |
|---|---|---|
| 1 | What "locked" means | In the Financial Spine (the sibling `financial-statements` project) an engagement is locked when `engagement_signoffs.is_locked` is true, i.e. the Partner has signed off. In a fixture file it is `"locked": true`. |
| 2 | Lock guard | An unlocked Trial Balance is refused **before anything else happens**: HTTP 409, nothing is stored, no findings are raised. A missing Trial Balance is a 404. A signed-off engagement that is later reopened is unlocked again, so it is refused again. |
| 3 | Which figures | The **adjusted** trial balance (`v_adjusted_tb`): the imported closing balance plus approved audit adjustments. Debit positive, credit negative. The year's movement (opening, debits, credits) comes from `ledger_balances`, with approved adjustments folded in so that opening + debits - credits = closing. |
| 4 | Read-only | The Spine connection is opened with `default_transaction_read_only=on`: PostgreSQL itself refuses any write. A test proves it. |
| 5 | Which Trial Balance | `entity.spine_ref` (else the entity code) is looked up as the client's name in the Spine, with the engagement whose `period_end` is the financial year end. The run stores the snapshot reference and a fingerprint of the numbers, so it can be re-run and compared later. |
| 6 | Standalone use | With no `OAK_FA_SPINE_URL` there is **no Trial Balance** ("No Trial Balance connected"). Only a company made by the optional demo seed (`entity.uses_sample_trial_balance`) reads the JSON sample files in `backend/fixtures/trial_balances`. The adapter was written from the Spine's migrations; it has been tested against a throw-away database of the same shape, **not against your live Spine data**. Set `OAK_FA_SPINE_URL` to try it. |

## Mapping accounts
* One Trial Balance account has one role: `gross_block`, `accumulated_depreciation`, `depreciation_expense`, `disposal_proceeds`, `cwip` or `expense_review` (an expense account to look through for capital items).
* Gross block and accumulated depreciation **must** name an asset class. The other three may name a class or, left empty, cover the whole entity.
* Signs: gross block and CWIP and expense are debit balances (positive); accumulated depreciation and disposal proceeds are credit balances, so they are turned positive before comparing.
* A class with register amounts but no mapped ledger cannot be reconciled: it is reported as `unmapped` and raises `LEDGER_NOT_MAPPED`. It never quietly matches.
* An unmapped account with a balance in the same group as mapped accounts raises `TB_ACCOUNT_NOT_MAPPED` (warning). A mapped account that is not in the Trial Balance is counted as nil and raises `MAPPED_ACCOUNT_MISSING_FROM_TB` (warning).

## The register side
The register totals are the **Stage 4 books schedule** of the chosen basis at the year end: closing cost, closing accumulated depreciation, closing carrying amount, the year's charge, additions, and disposals. An asset that cannot be computed, or has no basis of the chosen kind, is left out of the totals and raises `ASSET_NOT_COMPUTABLE` (defect), because the totals would otherwise be incomplete without saying so.

## The six checks
| # | Check | Rule |
|---|---|---|
| 1 | Register vs ledger, per class (acceptance test 7) | Gross block, accumulated depreciation and net block are each compared. **There is no tolerance**: even one paisa is a defect. The message names the likely cause, e.g. "assets capitalised in the ledger that never reached the register". |
| 2 | Depreciation recomputation (acceptance test 6) | The charge recomputed from the register is compared with the depreciation expense ledger. Class-level ledgers are compared with their class; entity-level ledgers with the classes that have no ledger of their own, so nothing is counted twice. |
| 3 | Additions | The register's additions are compared with the **debits** to the gross block accounts. (These include transfers in from CWIP.) If the Trial Balance has no movement, the line says `not_checked`. Additions **strictly below** the entity's capitalisation threshold are flagged as possible revenue expenditure capitalised. Improvements on one asset in the year are added together. No threshold set = the test says it was not run. |
| 4 | Disposals | A disposal with no consideration **or zero** consideration is flagged (a scrapped asset is legitimate, but it must be a conscious review). Disposal proceeds in the ledger must equal the consideration in the register. Credits to the gross block must equal the register's disposals at cost. Ledger disposal credits or proceeds with **no** register disposal are a defect. |
| 5 | CWIP put to use | **A heuristic**, because the ledger has no asset-by-asset detail. An asset put to use in the year is flagged only if (a) the gross block ledger is **short** of the register by at least its cost **and** (b) the CWIP ledger still holds at least that much. First, assets whose costs add up **exactly** to the shortfall are flagged (strong evidence). If none do, the largest assets that fit inside both are flagged as **possible**. Without a CWIP account the check says it was not run. |
| 6 | Fully depreciated, still in use | An undisposed asset whose carrying amount has reached its residual value is listed as a useful-life review point (Schedule II Part C Note 3; Ind AS 16 para 51). |

## Purchases that may have been written off (Stage 16)
Expense accounts a person maps as `expense_review` (for example repairs and maintenance) are flagged, as a warning, when the
**account balance is above** the capitalisation threshold. A Trial Balance holds account totals only: the app cannot see a
single purchase, and a flag does not mean anything was wrongly expensed. Without such a mapping, or without a threshold, the
check says it was not run. These accounts do not count as fixed asset accounts when looking for unmapped ones.

## Findings
* A new difference becomes an **open** finding. The same difference on the next run is the **same** finding (its numbers refreshed), never a duplicate.
* A difference that has gone is closed automatically as **fixed**.
* A person can close a reconciliation finding by **explaining** it in writing (at least a sentence). The explanation records who and when. It keeps holding on later runs **only while the facts are identical**; if the numbers change, a fresh finding is raised because the explanation no longer covers them.
* Findings from other checks (for example a non-standard useful life) cannot be "explained": they are closed by fixing their cause.
* Each run is a permanent record (append-only), stating exactly which locked Trial Balance it used.

## Not done in Stage 6
* The **opening** ledger balances are not compared with the register's opening figures (only closing balances and the year's movement are).
* No asset-by-asset tie-out to the ledger (ledgers are by class).
* Revaluation, impairment and transfers between classes.
* Amortisation of intangibles vs depreciation expense when they sit in separate ledgers: map each to its own class if needed.

## Open questions for the CA
* Is "strictly below the threshold" the right test, and should the threshold differ by class?
* Is the CWIP heuristic (shortfall + CWIP balance) an acceptable signal, or is a project-level CWIP register needed (Pass 2)?
* Should a scrapped asset with zero consideration need a reviewer's sign-off every year?

## Revaluations in the year (corrected in Stage 15)
The ledger's debits and credits to a gross block account include revaluations. Before this correction a revaluation was
reported as a false additions (or disposals) difference. Now, for each asset, a rise in its **gross** amount from revaluation
is added to the register's additions, and a fall to its disposals at cost; the line's label says so.
* The app expects **one net entry per asset** on the gross account, with accumulated depreciation eliminated against it. A
  ledger that posts the gross amount out and in as two entries will show a difference to be explained.
* An asset revalued up and then down in the same year is netted too.
* Runs stored before the correction keep their old lines. Run reconciliation again.
