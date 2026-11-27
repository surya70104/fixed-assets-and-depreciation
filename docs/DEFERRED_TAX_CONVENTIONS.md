# Deferred tax bridge: what it does and the judgements left to people (Stage 14)

Source: specification section 7. The accounting standards on income taxes (Ind AS 12; AS 22) were **not** re-read or verified
for this stage. The bridge is a working paper. **A Chartered Accountant must confirm every choice below.**

## How the two sides meet
* Tax has only the block. One books class can hold assets from several blocks, so the comparison is **by tax block**, with the
  books side broken down by books class and asset. No asset gets a tax value (business rule 1).
* Books: net block on the basis the company's framework uses (Ind AS 16, or Schedule II for AS companies); it can be switched,
  with a warning. Tax: the block's written down value.
* Difference = books less tax. Positive points to a deferred tax liability, negative to an asset.
* Deferred tax is worked block by block (difference x rate, rounded to paise) and added up. Liabilities and assets are shown
  before and after netting. **Recognition of an asset and the right to net are not decided.**

## What it refuses to guess
* A block is used only if its saved figures, and those of every earlier block it opens from, still match the records.
* A total is shown only when every block in it is complete; otherwise it says Incomplete and gives the reason.
* **No tax block:** freehold land, right-of-use assets and anything with no block set are listed with their books value,
  outside the totals. No tax value is assumed (right-of-use: register Q13, unresolved; it may involve the lease liability,
  which this module does not hold).
* **Not yet put to use:** left out of both sides, since it is in the books but not yet in a block. This assumes its tax value
  equals its books cost; a difference such as an input tax credit adjustment is therefore not picked up until it is used.
* The rate is recorded by a person for each year with its source. There is no default.

## Last year's position and the movement
* The start-of-year position is this year's opening books net block against the blocks' opening WDV, at the rate recorded for
  **last** year. This avoids relying on last year's records for assets brought forward. It is not read from signed accounts:
  compare it with them.
* Movement = closing less opening deferred tax, split into the change in the difference at this year's rate, and the change of
  rate applied to the opening difference.

## Limits
* **Only fixed assets in tax blocks.** Other temporary differences are not here. This is not the company's deferred tax figure.
* The movement is not split between profit and loss, other comprehensive income and equity.
* Revaluation is pointed out but not separated, although its accounting differs, and differs again under AS 22.
  The initial recognition exception, and permanent differences, are not identified.
* The app cannot check that a block's entered opening WDV covers the same assets as the books. It only questions a nil one.
* Income-tax limits the app does not model also apply here (see `TAX_BLOCK_CONVENTIONS.md`): partial business use, section
  33(5) and 33(11), and the capital gain when a block ceases.
* A running year compares whole-year figures on the records so far.
* A company whose financial year is not April to March is refused.
* Not frozen, signed off or exported. It can be printed through the browser.
