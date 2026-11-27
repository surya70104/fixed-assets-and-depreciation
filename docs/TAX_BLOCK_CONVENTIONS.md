# Income-tax block engine: conventions (Stage 5)

The engine is `backend/app/engines/tax_block.py` (pure: no database, no web). The service
`backend/app/services/tax_block.py` feeds it from the effective asset events and the sealed rule library.
These are the choices made where the law, the specification or the data leave room. **A Chartered Accountant should
confirm each one.**

| # | Topic | What the engine does | Basis |
|---|---|---|---|
| 1 | Tax year | Always 1 April - 31 March, whatever the company's own financial year. `tax_year_start` 2026 = 2026-27. | Income-tax Act |
| 2 | The half-rate test | Half rate only if the asset was **acquired in this tax year** AND put to use for **fewer than 180 days** in it. Days = from the date put to use to 31 March, **both days counted**. Everything else is at the full rate. Worked from the dates every time; nothing is stored. | Spec sections 1 to 3; s.33(4). **CA to confirm.** |
| 3 | Which date | The `commission` event's date (the date actually put to use). Not the invoice date, not the delivery date, not the books "available for use" date. | Spec: "only the last one is in the test" |
| 4 | Which year an addition belongs to | The tax year of the **put-to-use** date. An asset acquired in one year and first used in the next is an addition of the second year, **at the full rate** (changed after the specification audit: it used to get the half rate if used under 180 days). | **Judgement** for the year; the rate follows the spec's "acquired in the year". Confirm. |
| 5 | Improvements | An `improve` event is an addition on its own date. It counts as acquired on that date, so it gets the half rate if used under 180 days. It earns no additional depreciation. | Spec: improve events on block assets. Confirm. |
| 6 | Cost of an addition | Actual cost for tax = book amount + the event's `tax_adjustment` (e.g. GST input credit), never below zero. | Income-tax Act, 2025, s.39 (register N22) |
| 7 | Sale consideration | Taken from the effective `dispose` events in the year. It reduces `opening WDV + full-rate additions` first, then the half-rate additions, never below nil. | Spec; s.41(1)(c) caps the deduction at the block |
| 8 | Consideration larger than the block | The block stops at nil. The leftover is reported as `excess_consideration` with a `CONSIDERATION_EXCEEDS_BLOCK` warning (section 74 capital gain). **No gain is computed here.** A block reduced to nil also raises `BLOCK_FULLY_REDUCED` (check s.74(3)). | Register Q1 |
| 9 | No gain or loss while the block survives | Nothing is recognised on the sale. The books' own gain or loss is on the Stage 4 schedule. | Spec; acceptance test 2 |
| 10 | What is stored on the block | `additions_full` and `additions_half` are the **gross** additions. `deductions` is the amount that **actually reduced** the block. `depreciation` is **normal + additional**; `additional_dep` is the additional part. Closing = opening + additions - deductions - depreciation. | Design |
| 11 | Normal depreciation | full-rate pool x rate + remaining half-rate pool x rate x 0.5 (the 0.5 and the 180 come from the rule library). Each part rounded to the paisa, half up. | Spec |
| 12 | Additional depreciation | Only if the asset is flagged eligible **and** was acquired **and** put to use in the tax year: 20% of actual cost for 180+ days; otherwise 10% now and 10% carried to next year (`additional_dep_deferred`). Next year claims it as `additional_dep_brought_forward`. The total claimed is capped so the block never goes below nil. | s.33(8)-(9) |
| 13 | Eligibility flag | `is_additional_dep_eligible` is the user's statement that the section 33(8) conditions are met (manufacturer or power undertaking, new plant, not office appliance / road vehicle, etc.). The engine does not test those conditions. **Ships are excluded** (class `SHIPS`) until a CA confirms the wording of 33(8)(d). | Register Q5 |
| 14 | 1961-Act years | The rule data for the 1961 edition records the 20% but **not** the 10% + 10% split for assets used under 180 days. For such an asset the block is **refused with a clear message**, not guessed. Add the split (with its citation) to the rule library to enable it. | Stage 2 seed data |
| 15 | Concessional regimes | The 40% cap of Rule 25(2) is implemented but cannot bite while every block rate is 40% or less. Whether additional depreciation is allowed there is unconfirmed, so a warning is shown. | Register N20 |
| 16 | Year to year | If a prior-year block of the same class exists, this year's opening WDV is its **closing WDV** and the brought-forward additional depreciation is its **deferred** amount. A prior year that has not been computed blocks the computation (409). For a first block (cut-over) the figures entered are used, and may be corrected while computing. | Design |
| 17 | Which assets | Assets whose `block_class_code` equals the block's class. Cut-over assets sit inside the opening WDV that was entered; only their later improvements and sales move the block. | Design |
| 18 | Stale figures | The figures saved on a block do not change when an event is corrected. `GET .../drilldown` recomputes live and says `in_sync: false`; `POST .../compute` saves again. | Design |

## Not modelled in Stage 5 (flagged, never silently ignored where possible)
* Partly business use (s.33(3)(b)): `PARTIAL_BUSINESS_USE_NOT_APPLIED` warning.
* Succession, amalgamation, demerger pro-rata by days (s.33(5)).
* The profit cap and carry-forward of unabsorbed depreciation (s.33(11)): the depreciation shown is **before** any profit cap.
* The capital gain itself (s.74) and the balancing allowance for power undertakings (s.33(10)).
* Rates that depend on the acquisition date (for example motor cars bought 23 Aug 2019 - 31 Mar 2020).
* Transfers between the company's own locations (Stage 16) do not touch a block. A transfer recorded earlier without a
  location still raises `EVENT_NOT_MODELLED:transfer`. Splitting an asset into parts adds nothing to a block.

## Open questions for the CA
* Convention 2, 4 and 5: the half rate and the year of addition when an asset is bought in one year and first used in the next; and improvements.
* Convention 13: ships and aircraft under s.33(8)(d); and the conditions to test for eligibility.
* Convention 14: the 10% + 10% split for tax years under the 1961 Act.
* Convention 15: additional depreciation for entities on the concessional regimes.
