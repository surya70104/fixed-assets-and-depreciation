# Trial Balance fixtures (standalone use)

When `OAK_FA_SPINE_URL` is **not** set, the reconciliation reads Trial Balances from the `*.json` files in this folder
instead of the Financial Spine database. The folder is read on every request, so you can edit a file and call the API
again without restarting anything.

| File | What it is |
|---|---|
| `demo_fy2026_27_locked.json` | Entity `DEMO`, year ending 31 March 2027, **locked**. Built for the localhost guide: it matches the guide's assets except for three differences put there on purpose. |
| `demo_fy2027_28_unlocked.json` | Entity `DEMO`, year ending 31 March 2028, **not locked**. Used to show that an unlocked Trial Balance is refused. |

## File format
```json
{
  "entity_ref": "DEMO",              // matches the entity's spine_ref (or its code if spine_ref is empty)
  "period_start": "2026-04-01",
  "period_end": "2027-03-31",        // the financial year end the reconciliation looks for
  "locked": true,                    // false (or missing) = the lock guard refuses it
  "locked_at": "2027-04-20T10:00:00+05:30",
  "lines": [
    {"account_code": "1001", "account_name": "...", "group_name": "...",
     "closing_balance": "1598000.00",      // debit positive, credit negative
     "opening_balance": "1050000.00",      // optional: the year's movement, used to check additions and disposals
     "period_debit": "1008000.00",
     "period_credit": "460000.00"}
  ]
}
```
Amounts are strings so no rupee is ever turned into a floating point number. Numbers here are invented.

## Using the real Financial Spine instead
Put the (read-only) connection string of the `financial-statements` database in your `.env`:
`OAK_FA_SPINE_URL=postgresql+psycopg://USER:PASSWORD@localhost:5432/ca_workbench_fs`
Then `entity_ref` is the client's name in that project, and "locked" means the Partner has signed off there.
The connection is opened read-only, so this product cannot change anything in it.
