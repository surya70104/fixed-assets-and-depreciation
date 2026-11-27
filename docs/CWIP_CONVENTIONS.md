# Capital work in progress: how the app works (Stage 11)

Sources: specification section 7; Schedule III (read through a secondary reproduction only, not the gazette); register items
N27 and Q12. **A Chartered Accountant must confirm these conventions before the figures are relied on.**

## Projects and entries
* A project is capital work in progress (`ppe`) or an intangible asset under development (`intangible`).
* Its **original plan** (cost and completion date) can never be edited.
* What happens is recorded as permanent entries: spending, suspend, resume, revised completion estimate, capitalise, write off.
  A mistake is replaced or voided by a new entry with a reason. Entries that would make an impossible story are refused.
* Cost to date, status and capitalisation date are worked out from the entries.
* A project with real history is entered with the **actual dates** of its spending.

## Ageing
* Buckets: less than 1 year, 1-2, 2-3, 3 years or more (exactly one year old falls in 1-2), counted by anniversaries.
* **Which date starts the clock is not confirmed (N27).** Both are produced: from each spending date, and from the project's
  start date. The screen shows one at a time with a warning. Neither is the app's recommendation.
* Projects in progress and temporarily suspended are shown separately, for CWIP and for intangibles under development.
* Figures are as at the year end, or today while the year is running, using entries dated up to then.

## Completion schedule
* An open project (in progress or suspended) is listed if the report date is after the **original** completion date, or cost
  to date is more than the **original** cost.
* Its carried cost is placed by when a person now expects it to finish (the latest estimate dated up to the report date).
  An estimate that has already passed counts as none. To give a past year an estimate, date it within that year.
* With no usable estimate today, `CWIP_COMPLETION_NOT_ESTIMATED` is raised.

## Capitalising and writing off
* The whole cost leaves work in progress. **Part capitalisation is not supported**: set up parts that finish separately as
  separate projects. The app does not create the asset; link the register asset it became. Otherwise
  `CWIP_CAPITALISED_NOT_IN_REGISTER`. One capitalisation links one asset (its components come with it).
* If that asset was put to use before the capitalisation date, `CWIP_CAPITALISED_AFTER_PUT_TO_USE` warns.
* The link does not compare amounts: both are shown for a person to check.
* A write-off removes the cost from work in progress; the app records no accounting entry.

## Tally with the ledger
When a company records any project, reconciliation adds one line: the CWIP register total at year end against **all**
accounts mapped as CWIP (both kinds together). A difference is the finding `CWIP_LEDGER_DIFFERENCE`; with no mapped account it
is reported as unmapped. The older put-to-use check against CWIP is unchanged.

## Findings are time-dependent
A project becomes overdue just because time passes. Press **Re-check findings** to raise findings for that.
