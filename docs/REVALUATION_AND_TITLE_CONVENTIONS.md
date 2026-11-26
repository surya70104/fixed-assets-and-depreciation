# Revaluation, impairment and title deeds: how the app works (Stage 10)

Sources: specification sections 6 to 8 and acceptance tests 8 and 9; register items Q11 and N25 (both status **Proposed**).
**These are judgements. A Chartered Accountant must confirm them before the figures are relied on.**

## Revaluation (books only)
* The amount entered is the asset's **new carrying amount**. Accumulated depreciation is eliminated against gross (the
  Ind AS 16 para 35(b) method), so gross = new amount and accumulated = 0. The proportionate restatement method is not offered.
* From the date (included), new amount less residual is depreciated over the **remaining** life. Remaining life = basis life
  less whole anniversaries since depreciation began, plus the part-year share. A valuer's revised remaining life cannot be
  entered separately.
* The residual stays as the basis has it. For written down value a new rate is worked out over the remaining life.
* A registered-valuer answer is required; for "yes", the name and registration number too.
* **Not modelled:** revaluation reserve, other comprehensive income and profit-or-loss entries, transfer from reserve,
  deferred tax on the revaluation (a later stage).

## Impairment (books only)
* The amount entered is the **loss**, with its indicator or evidence. The app does not estimate it.
* Gross is unchanged; accumulated depreciation **and impairment** rises. It is not part of the depreciation charge.
* The same loss applies to both books bases. **Reversals are not modelled.**

## Both
* The same events feed both books bases; each reaches its own change. An event that would leave the books impossible to work
  out is refused. The income-tax block and the asset's historical cost are not changed.
* Reconciliation compares the new gross and accumulated figures with the Trial Balance. A revaluation or elimination in the
  year may appear as a difference in the gross-block movement checks, because those compare with additions and disposals.
* The component threshold still uses historical cost.

## The 10% test (acceptance test 9)
* Per asset class: net change (increases less decreases) against the class's **opening** and **closing** net carrying value.
  Which base applies is not settled (Q11), so both are shown; the test is flagged if either reaches 10% exactly or more.
* If only increases plus decreases reach 10%, it is flagged for review. Impairment is shown and never counted.
* Assets that cannot be computed are listed and left out of the class totals.
* A PPE class revalued only in part in a year raises `CLASS_NOT_FULLY_REVALUED` (a warning).

## Title deeds (acceptance test 8)
* A person marks a class as immovable property. Every asset of it still held must answer, otherwise `TITLE_DEED_NOT_ANSWERED`.
* A property held as lessee under a duly executed lease (reference required) is outside both disclosures.
* A property not in the company's name needs holder, related-party answer, held-since date, balance sheet line item and
  reason. It produces a CARO row (6 columns) and a Schedule III row (7 columns), and `TITLE_DEED_NOT_IN_COMPANY_NAME`.
  Joint ownership is treated as "not in the company's name" with the reason saying so.
* Answered once; append-only; the latest counts. The rows use the **current** answer, so an earlier year's rows are not frozen.
* Gross carrying value is the year-end gross books amount on the chosen basis, components included. Where the books cannot be
  computed (for example **land**, which has no useful life), the recorded cost is shown and labelled.
* **Known gap (non-depreciable land):** the app has no "not depreciated" method. The Register form requires at least one
  books basis with a useful life, so land cannot be entered on screen without inventing one: **do not invent one.** Entered
  through the API with no basis, it answers the title-deed question and appears in the disclosure at its recorded cost, but
  it is left out of book totals, is reported by reconciliation as not computable, and cannot be revalued in the books or
  tested for 10%.
