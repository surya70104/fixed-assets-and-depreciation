# Physical verification: how the app works (Stage 9)

Sources: specification section 5; CARO 2020 clause 3(i)(b); register item N26 (ICAI guidance, status **Proposed**).
**A Chartered Accountant should confirm these conventions before they are relied on.**

## Programme and cycle
* A programme is one cycle's plan: start date, length in months (1 to 120) and the selected assets. **No default length.**
  A length above 36 months shows a warning and is still allowed.
* The cycle ends the day before the same date that many months later.
* A programme is never edited. It (or a selected asset) can be removed only while nothing has been recorded against it.
* Selectable: PPE and right-of-use assets that exist during the cycle. Components are checked with their asset. Intangible
  assets are not selectable.

## Records and discrepancies
* A record says who checked, when, whether the asset was found, and optionally where and how many. It keeps what the register
  said at the time. Records are append-only; a correction is a new record with a reason, and the latest one counts.
* A difference that was seen (not found, another location, another quantity) cannot be saved without a discrepancy.
* A treatment records materiality (a person's judgement), whether it is still being dealt with, what was done, and whether the
  books were adjusted (a statement; the app changes no books). "Dealt with" requires a materiality decision. A corrected record
  needs its own treatment.
* **Verification never changes the register.** If an asset is really gone, record its disposal there.
* An asset with no quantity on the register is not compared on quantity.

## Scanned results (Stage 16)
* A result may be marked as scanned, with the scan's reference (required).
* A CSV batch is recorded **all rows or none**; every row with a problem is named. An asset not selected in the programme, or
  already recorded, is refused: an import never replaces an earlier check.
* A row that shows the asset missing, elsewhere or in another quantity is recorded as that discrepancy, citing the scan.
  Materiality is left undecided.

## Coverage
* **Selected assets checked** = checked within the cycle / selected. **Whole register checked** = checked within the cycle /
  every physical asset of the cycle. Both by count and by gross cost (components included). With nothing to cover, no
  percentage is shown.
* A check dated after the cycle ended is "late" and does not count as covered.
* An unchecked asset disposed of **during** the cycle is shown apart and not counted. Disposal after the cycle ended does not
  excuse a missed check.
* "Checked" includes an asset that was looked for and not found: the check happened, and the discrepancy is reported.
* "Last found" uses only records in this app. "Never recorded" does not mean the asset was never verified elsewhere.

## Findings
* `VERIFICATION_DISCREPANCY_OPEN`: a discrepancy not yet dealt with.
* `VERIFICATION_INCOMPLETE`: the cycle has ended with selected assets unchecked.
Neither can be "explained" away. Findings update when records, treatments, selections or asset events change. A cycle that
simply reaches its end raises nothing by itself: press **Re-check findings**.

## What the app does not do
It does not decide materiality or whether the interval is reasonable, and does not write the CARO answer. The figures on screen
are facts, shown for property, plant and equipment, using **current** register data (an earlier cycle is not frozen). The CARO 3(i) pack (Outputs) reports these facts. Barcode and scanner hardware are outside version one.
