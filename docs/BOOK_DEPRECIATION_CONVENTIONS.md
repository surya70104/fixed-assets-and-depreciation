# Books depreciation: conventions the engine follows (Stage 4)

The engine is `backend/app/engines/book_depreciation.py`. It is pure: no database, no settings. These are the choices it
makes where the law or the standards leave room. **Each one is a judgement call that a Chartered Accountant should confirm.**

| # | Convention | What the engine does | Why |
|---|---|---|---|
| 1 | Day count | Active days are counted from the first day in use to the last day of the year (or the disposal date), **both days included**. Part-year charge = annual charge x active days / days in that financial year (365 or 366). | Schedule II Part C Note 2 says "pro rata from the date of addition ... up to the date of sale"; ICAI allows grouping only if not material. The spec asks for exact days. |
| 2 | Disposal day | The disposal date itself is an active day. | "up to" the date of sale, read inclusively. |
| 3 | When depreciation starts | The basis `start_on` if set, otherwise the date the asset became **available for use** (the `commission` event), not the put-to-use date. | Ind AS 16 para 55 and the ICAI EAC opinion (register Q6). Tax uses a different date (Stage 5). |
| 4 | Straight line | Annual charge = (cost - residual) / useful life. | Schedule II Part A. |
| 5 | Cut-over asset, straight line | Charged at the same annual amount, **never below the residual**: the charge is capped by what is left (cost - residual - accumulated). No "catch-up" if the old accumulated depreciation is behind schedule. | Simple and predictable. If the client wants a prospective re-spread over the remaining life (a change in estimate under Ind AS 8), say so and it becomes a setting. |
| 6 | Written down value | Rate = 1 - (residual / cost) ^ (1 / life); charge = rate x carrying amount at the start of the year (cost in the year of addition) x active days / days in year. Needs a residual above zero and below cost. | The spec's formula. A zero residual would give a 100% rate, so it is refused with a clear message. |
| 7 | Residual floor | The carrying amount never goes below the residual. The residual is the amount recorded on the basis; the engine does **not** invent a 5% default. | Residual is an input. Above 5% without a justification is a finding (Stage 3). |
| 8 | Shift multiplier | The whole year's charge is multiplied by 1.0 / 1.5 / 2.0. Only for plant and machinery (class `PM_...`) on the **Schedule II** basis, and not for classes marked "no extra shift depreciation". Never on the Ind AS basis. The floor still applies. | Part C Note 6. Shifts are not tracked by period, so the whole year is multiplied. |
| 9 | Improvement, straight line | Improvement cost / remaining life at the improvement date, from that date. Remaining life = useful life - years elapsed since the asset started (days / 365.25). An improvement after the end of the life is **refused**. | The spec says "over the remaining life". A revised life is a decision for a person. |
| 10 | Improvement, written down value | The asset's own WDV rate applied to the improvement, from its date. | Keeps one rate per asset. |
| 11 | Cut-over date | An opening balance must be dated the **first day of a financial year**. Years before it are empty. Improvements dated before it are ignored with a warning. | The accumulated depreciation is "as at" that date; a mid-year opening would leave the first year's roll-forward undefined. |
| 12 | Disposal | Carrying amount = cost - accumulated depreciation **after** charging up to the disposal date. Book gain/loss = consideration - carrying amount. Whole asset (including improvements) is derecognised. No consideration recorded = no gain figure, with a warning. | Ind AS 16 paras 67-68. |
| 13 | Transfers, and what is not modelled | A transfer between the company's own locations changes no figure (Stage 16); one recorded earlier without a location is still listed as `EVENT_NOT_MODELLED`. Monthly and quarterly conventions are refused. Revaluation and impairment are modelled since Stage 10 (see `REVALUATION_AND_TITLE_CONVENTIONS.md`); components since Stage 8. | Out of scope. |
| 14 | Rounding | Each charge is rounded once to paise, half up. | `app/money.py`. |

## Open questions for the CA
* Convention 5: prospective re-spread of a cut-over asset's remaining depreciable amount, or cap only?
* Convention 3: for the Ind AS basis, is "available for use" always the commission date, or can it differ by asset?
* Convention 1 and 2: confirm inclusive counting of the first and last day.
* Convention 8: is a whole-year multiplier acceptable, or must shifts be tracked per period?

## Changing useful life, residual value or method
Splitting an asset into parts is described in `COMPONENT_CONVENTIONS.md`.

Sources: Ind AS 16 paragraphs 51 and 61, with Ind AS 8 on changes in estimates and errors (AS 10 likewise). **A CA should
confirm the treatment.** Until this fix, an edit recalculated every year, including past ones.

* For an asset **not yet in use**, values are simply saved. Changing only a justification never moves a figure.
* For an asset **in use**, a change to method, life, residual or start date must be one of:
  * **Change in estimate**, from a date: earlier days and years stay exactly as they were. From that date the carrying amount,
    less the new residual, is depreciated by the new method over what is left of the new **total** life (counted from when
    depreciation began). It must be later than the start and than any earlier change, and not in the future.
  * **Correction of a mistake**: it replaces the values that were latest at the time, so the years those covered are
    recalculated. The app does **not** produce a prior-period restatement; whether one is needed is a judgement.
* Every such change is kept with the old and new values and a reason, and cannot be edited. A change that would leave the
  books impossible to work out is refused.
* The app does not know which years are signed off, so it cannot stop an estimate being dated into one.
* Reconciliation runs already stored keep their figures. Income-tax blocks do not use these values.
* **Edits made before this fix cannot be classified.** They still apply from the start; the audit log holds the old values.

## Yearly review
* Due for each asset with an **Ind AS** basis that is in use by the year end and still held at it (parts included; freehold
  land excluded). A person records who reviewed, when, and what was concluded. The app does not perform the review.
* If a year has ended with assets unreviewed, **Re-check findings** raises `BASIS_REVIEW_MISSING`.
* Assets that have only a Schedule II basis are not listed.

## Tax provisions held as text but not calculated
Section 33(5) (apportionment on succession, amalgamation or demerger), 33(6) (capital expenditure on a leased building) and
33(11) (carry-forward of unabsorbed depreciation) are in the rule library as citations only.
* 33(6): such expenditure can be registered as an ordinary asset in a building block; the app does not identify it.
* 33(5) and 33(11) are **not calculated**: the first needs the other party and an agreed apportionment, the second needs the
  company's taxable profits, which this module does not hold. **Confirm with a CA or the project owner whether this module
  must calculate them.**

