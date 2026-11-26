# Component accounting: how the app works (Stage 8)

Sources: Companies Act Schedule II, Part C, Note 4; Ind AS 16 paragraphs 43 and 47; register item Q9.
**A Chartered Accountant should confirm this approach before it is relied on.**

## The three states
Every asset is always in exactly one of: **Componentised** (parts listed), **Assessed, not significant** (written basis of at
least 10 characters) or **Not assessed**. The app does not decide what is significant.

## The threshold
* Set per asset class, effective from a date. **No default exists.** Until one applies the app shows "threshold not
  configured", which does not mean the asset passed.
* Entries are never edited or deleted. The latest entry that has started applies; a later entry for the same date replaces it.
* An asset must be assessed when its cost is **more than** the threshold (equal is not above).
* "Cost" is the whole asset: the main part plus components that are not disposed of, including improvements.
* The part percentage is **guidance only**.

## What happens above the threshold
The asset is saved. If it is Not assessed, an open finding `COMPONENT_NOT_ASSESSED` is raised. It closes when the asset is
assessed, is disposed of, or is no longer above the threshold. It cannot be "explained" away.

Findings are updated when an asset, its events, its assessment or a threshold changes. A threshold dated in the **future**
raises nothing by itself: on or after that date press **Re-check all assets**. (The Register's badges and counts are always
worked out for today.)

## Componentising
* Only when the asset is **first entered**: a new asset or a cut-over asset.
* You enter the whole asset's cost and each part's cost. The main part keeps the rest, so nothing is counted twice. For a
  cut-over, each basis's opening cost and accumulated depreciation are split the same way.
* Each part is its own register row with its own life. It shares the asset's class, tax block, dates, method, shift, location
  and business use. The database refuses a part in a different class or tax block.
* A part's life that differs from Schedule II still needs a justification.
* Register totals, reconciliation by class and tax block totals include the parts. The capitalisation threshold test looks at
  the whole asset's additions, so a cheap part is not reported as an expense.

## Not supported yet
* **Splitting an asset that already has history.** It stays Not assessed. Splitting it means dividing past depreciation, which
  needs an agreed accounting method.
* **Replacing a part** (adding a new part to an existing asset).
* Disposal is recorded on each row separately. If the asset is disposed of and a part is not, `COMPONENTS_NOT_DISPOSED` warns.
  A part disposed of with no sale money is listed by reconciliation as a disposal with zero consideration.
* A date corrected on one row does not change the others; `COMPONENT_DATES_DIFFER` warns.
