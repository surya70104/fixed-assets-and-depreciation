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
| 13 | Not modelled | Transfer events are listed as warnings (`EVENT_NOT_MODELLED`). Monthly and quarterly conventions are refused. Revaluation and impairment are modelled since Stage 10 (see `REVALUATION_AND_TITLE_CONVENTIONS.md`); components since Stage 8. | Out of scope. |
| 14 | Rounding | Each charge is rounded once to paise, half up. | `app/money.py`. |

## Open questions for the CA
* Convention 5: prospective re-spread of a cut-over asset's remaining depreciable amount, or cap only?
* Convention 3: for the Ind AS basis, is "available for use" always the commission date, or can it differ by asset?
* Convention 1 and 2: confirm inclusive counting of the first and last day.
* Convention 8: is a whole-year multiplier acceptable, or must shifts be tracked per period?
