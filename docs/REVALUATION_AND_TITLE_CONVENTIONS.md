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
  deferred tax on the revaluation (the deferred tax bridge points it out but does not account for it separately).

## Impairment (books only)
* The amount entered is the **loss**, with its indicator or evidence. The app does not estimate it.
* Gross is unchanged; accumulated depreciation **and impairment** rises. It is not part of the depreciation charge.
* The same loss applies to both books bases. **Reversals are not modelled.**

* **Indicator log (Stage 16):** a dated entry with a category and what was observed, with or without an impairment. An
  impairment may point to one dated on or before it. The categories (four from outside the company, four from within) are
  the app's own list, not a quotation of a standard. No recoverable amount is calculated. Entries cannot be edited.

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
  computed, the recorded cost is shown and labelled.

## Freehold land
Sources: Ind AS 16 paragraph 58 (land has an unlimited useful life and is not depreciated, with exceptions such as quarries
and landfill sites). **A CA should confirm the treatment, and any exception.**

* A class is marked **freehold land** when it is created. It is PPE and immovable, with no Schedule II line and no income-tax
  block. The mark cannot be changed.
* Its assets use the `not_depreciated` method: no useful life, residual or start date. The database allows this method for
  land classes only, and allows no other method for them, so a machine cannot be switched off from depreciation.
* No depreciation charge, components, component threshold, shift working or additional depreciation.
* It can be improved, revalued, impaired and sold, is part of the 10% test, verification, reconciliation and the title-deed
  disclosure. Reconciliation treats a missing accumulated-depreciation account as nil for land, unless the register holds
  accumulated impairment, which then needs its own ledger account.
* **Not covered:** leased land (use a right-of-use class), and land that does wear out, such as quarries and landfill sites
  (use an ordinary class with a useful life). A building on land is a separate asset in its own class.
* Land already entered in some other class is not converted. Register it correctly in a land class.

