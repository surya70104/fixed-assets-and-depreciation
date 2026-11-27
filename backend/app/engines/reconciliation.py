"""Reconciliation of the fixed asset register to a locked Trial Balance, and the six register checks.

PURE: no database, no web. The caller hands over what the register says (from the books schedule of Stage 4) and what the
locked Trial Balance says, already summed per asset class; this module compares them and returns NAMED differences.

Business rule 5: a difference is a FINDING, never a rounding. There is no tolerance: even one paisa is raised.

The six checks (specification section 5):
  1. REGISTER_VS_LEDGER           gross block, accumulated depreciation and net block, per asset class       (acceptance test 7)
  2. DEPRECIATION_RECOMPUTATION   the charge recomputed from the register vs the depreciation expense ledger (acceptance test 6)
  3. ADDITIONS                    register additions vs the ledger's debits to the gross block accounts; additions below the
                                  capitalisation threshold (possible revenue expenditure capitalised)
  4. DISPOSALS                    disposals with no consideration; disposal proceeds / cost credits that do not match the register
  5. CWIP_PUT_TO_USE              assets put to use in the year whose cost looks to be still sitting in CWIP
  6. FULLY_DEPRECIATED_IN_USE     undisposed assets at their residual value: a useful-life review point
  7. EXPENSE_WRITTEN_OFF          expense accounts a person mapped for review (such as repairs) whose balance is above the
                                  capitalisation threshold. A Trial Balance holds account TOTALS only, so this says where to
                                  look; it cannot see a single purchase and does not say that anything was wrongly expensed

Where a Trial Balance figure is simply not available (no account mapped, or the source has no movement), the line says
`unmapped` or `not_checked`. It never pretends to match.

Signs: the caller passes ledger figures already turned into the natural positive amount (gross block as a debit balance,
accumulated depreciation and disposal proceeds as the credit balances they are, expense as a debit balance).
"""
from __future__ import annotations

import datetime as dt
from collections.abc import Sequence
from itertools import combinations
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Literal

from app.money import format_inr, round_money

ZERO = Decimal(0)

CHECK_REGISTER = "REGISTER_VS_LEDGER"
CHECK_DEPRECIATION = "DEPRECIATION_RECOMPUTATION"
CHECK_ADDITIONS = "ADDITIONS"
CHECK_THRESHOLD = "CAPITALISATION_THRESHOLD"
CHECK_DISPOSALS = "DISPOSALS"
CHECK_CWIP = "CWIP_PUT_TO_USE"
CHECK_CWIP_BALANCE = "CWIP_BALANCE"
CHECK_FULLY_DEPRECIATED = "FULLY_DEPRECIATED_IN_USE"
CHECK_EXPENSED = "EXPENSE_WRITTEN_OFF"

F_LEDGER_NOT_MAPPED = "LEDGER_NOT_MAPPED"
F_REGISTER_LEDGER = "REGISTER_LEDGER_DIFFERENCE"
F_DEPRECIATION = "DEPRECIATION_DIFFERENCE"
F_ADDITIONS = "ADDITIONS_DIFFERENCE"
F_BELOW_THRESHOLD = "ADDITION_BELOW_CAPITALISATION_THRESHOLD"
F_ZERO_CONSIDERATION = "DISPOSAL_ZERO_CONSIDERATION"
F_PROCEEDS = "DISPOSAL_PROCEEDS_DIFFERENCE"
F_DISPOSAL_COST = "DISPOSAL_COST_DIFFERENCE"
F_LEDGER_DISPOSAL_NO_REGISTER = "LEDGER_DISPOSAL_WITHOUT_REGISTER"
F_CWIP = "CWIP_NOT_TRANSFERRED"
F_CWIP_BALANCE = "CWIP_LEDGER_DIFFERENCE"
F_FULLY_DEPRECIATED = "FULLY_DEPRECIATED_IN_USE"
F_EXPENSED = "EXPENSE_ABOVE_CAPITALISATION_THRESHOLD"

LineStatus = Literal["matched", "difference", "flagged", "unmapped", "not_checked"]


# ----------------------------------------------------------------------------------------------- inputs ----------
@dataclass(frozen=True)
class ClassFigures:
    """One asset class: what the register says at year end, and what the mapped ledgers say (None = not available)."""

    class_id: int
    class_code: str
    class_name: str
    gross_block: Decimal
    accumulated_depreciation: Decimal
    net_block: Decimal
    charge: Decimal  # depreciation recomputed from the register for the year
    additions: Decimal  # cost capitalised in the year
    disposal_cost: Decimal  # cost of assets disposed of in the year
    disposal_consideration: Decimal  # sale consideration recorded in the register
    disposal_count: int
    ledger_gross: Decimal | None = None
    ledger_accumulated: Decimal | None = None
    ledger_additions: Decimal | None = None  # the year's debits to the gross block accounts (None = movement unavailable)
    ledger_disposal_cost: Decimal | None = None  # the year's credits to the gross block accounts
    ledger_expense: Decimal | None = None  # depreciation expense mapped to THIS class
    ledger_proceeds: Decimal | None = None  # disposal proceeds mapped to this class
    ledger_cwip: Decimal | None = None  # CWIP mapped to this class
    # A revaluation moves the gross block too, so the ledger's debits and credits contain it. These are the register's
    # changes in GROSS amount from revaluations, asset by asset, split by direction (both held as positive figures).
    revaluation_increase: Decimal = Decimal(0)
    revaluation_decrease: Decimal = Decimal(0)


@dataclass(frozen=True)
class EntityLedgers:
    """Ledgers mapped to the whole entity rather than one class."""

    expense: Decimal | None = None
    proceeds: Decimal | None = None
    cwip: Decimal | None = None
    register_cwip: Decimal | None = None  # the CWIP register's total at year end (None = no projects are recorded)
    expense_review: tuple[tuple[str, str, Decimal], ...] = ()  # (account code, name, balance) of accounts mapped for review


@dataclass(frozen=True)
class AssetFact:
    asset_id: int
    code: str
    class_id: int | None
    class_code: str
    additions: Decimal  # book cost capitalised in the year (acquisition and improvements)
    put_to_use_on: dt.date | None
    closing_cost: Decimal  # zero once disposed
    closing_wdv: Decimal
    residual: Decimal
    disposed_in_year: bool
    consideration: Decimal | None  # None = a disposal with no consideration recorded
    active: bool  # not disposed and still on the books
    # What the capitalisation threshold is tested against, when it differs from `additions`: for an asset with components it is
    # the whole asset's additions, and for a component it is zero (it is tested as part of its asset).
    threshold_additions: Decimal | None = None


@dataclass(frozen=True)
class ReconConfig:
    entity_id: int
    fy_start: dt.date
    fy_end: dt.date
    capitalisation_threshold: Decimal | None = None


# ----------------------------------------------------------------------------------------------- outputs ---------
@dataclass(frozen=True)
class FindingDraft:
    key: str  # stable identity of the problem within a run (the service prefixes the year and basis)
    finding_type: str
    severity: Literal["defect", "warning"]
    subject_table: str
    subject_id: int
    message: str
    details: dict[str, str]


@dataclass(frozen=True)
class LineDraft:
    check_code: str
    class_id: int | None
    subject_label: str
    line_item: str
    register_amount: Decimal | None
    ledger_amount: Decimal | None
    difference: Decimal | None
    status: LineStatus
    message: str | None = None
    finding_key: str | None = None  # links the line to its finding


@dataclass(frozen=True)
class ReconResult:
    lines: tuple[LineDraft, ...]
    findings: tuple[FindingDraft, ...]


def _q(value: Decimal | None) -> Decimal | None:
    return None if value is None else round_money(value)


def _inr(value: Decimal) -> str:
    return format_inr(abs(value))


class _Collector:
    def __init__(self, entity_id: int) -> None:
        self.entity_id = entity_id
        self.lines: list[LineDraft] = []
        self.findings: dict[str, FindingDraft] = {}

    def line(self, **kw) -> None:
        for name in ("register_amount", "ledger_amount", "difference"):
            if name in kw:
                kw[name] = _q(kw[name])
        self.lines.append(LineDraft(**kw))

    def finding(self, draft: FindingDraft) -> None:
        self.findings[draft.key] = draft

    def compare(
        self, *, check: str, class_id: int | None, label: str, item: str, register: Decimal, ledger: Decimal | None,
        finding_type: str, subject: tuple[str, int], message_if_higher: str, message_if_lower: str, details: dict[str, str] | None = None,
        severity: Literal["defect", "warning"] = "defect", skip_if_both_zero: bool = False,
    ) -> None:
        """One numeric comparison: register vs ledger. Any difference, however small, is a finding."""
        scope = f"class-{class_id}" if class_id is not None else "entity"
        key = f"{check}:{item}:{scope}"
        if ledger is None:
            if register == ZERO:
                return
            self.line(check_code=check, class_id=class_id, subject_label=label, line_item=item, register_amount=register,
                      ledger_amount=None, difference=None, status="unmapped",
                      message=f"No Trial Balance account is mapped for this ({item.replace('_', ' ')}), so the register's "
                              f"{_inr(register)} cannot be reconciled.", finding_key=key)
            self.finding(FindingDraft(key, F_LEDGER_NOT_MAPPED, "defect", subject[0], subject[1],
                                      f"{label}: no Trial Balance account is mapped for {item.replace('_', ' ')}; the register shows "
                                      f"{_inr(register)}, which cannot be reconciled.",
                                      {"line_item": item, "register": str(_q(register))}))
            return
        diff = register - ledger
        if skip_if_both_zero and register == ZERO and ledger == ZERO:
            return
        if diff == ZERO:
            self.line(check_code=check, class_id=class_id, subject_label=label, line_item=item, register_amount=register,
                      ledger_amount=ledger, difference=ZERO, status="matched")
            return
        text = (message_if_lower if diff < ZERO else message_if_higher).format(amount=_inr(diff))
        self.line(check_code=check, class_id=class_id, subject_label=label, line_item=item, register_amount=register,
                  ledger_amount=ledger, difference=diff, status="difference", message=text, finding_key=key)
        info = {"line_item": item, "register": str(_q(register)), "ledger": str(_q(ledger)), "difference": str(_q(diff))}
        info.update(details or {})
        self.finding(FindingDraft(key, finding_type, severity, subject[0], subject[1], f"{label}: {text}", info))

    def flag(self, *, check: str, class_id: int | None, label: str, item: str, amount: Decimal | None, finding_type: str,
             subject: tuple[str, int], message: str, key: str, details: dict[str, str] | None = None) -> None:
        self.line(check_code=check, class_id=class_id, subject_label=label, line_item=item, register_amount=amount,
                  ledger_amount=None, difference=None, status="flagged", message=message, finding_key=key)
        self.finding(FindingDraft(key, finding_type, "warning", subject[0], subject[1], f"{label}: {message}", details or {}))

    def not_checked(self, *, check: str, class_id: int | None, label: str, item: str, message: str) -> None:
        self.line(check_code=check, class_id=class_id, subject_label=label, line_item=item, register_amount=None,
                  ledger_amount=None, difference=None, status="not_checked", message=message)


# ----------------------------------------------------------------------------------------------- the checks -------
def reconcile(
    classes: Sequence[ClassFigures], entity_ledgers: EntityLedgers, assets: Sequence[AssetFact], config: ReconConfig,
) -> ReconResult:
    out = _Collector(config.entity_id)
    classes = sorted(classes, key=lambda c: c.class_code)
    entity = ("entity", config.entity_id)

    for c in classes:
        subject = ("asset_class", c.class_id)

        # ---- 1. register vs ledger: gross block, accumulated depreciation, net block --------------------------------
        out.compare(check=CHECK_REGISTER, class_id=c.class_id, label=f"{c.class_code} - gross block", item="gross_block",
                    register=c.gross_block, ledger=c.ledger_gross, finding_type=F_REGISTER_LEDGER, subject=subject,
                    message_if_higher="Register gross block exceeds the ledger by {amount}: register entries with no ledger support",
                    message_if_lower="Ledger gross block exceeds the register by {amount}: assets capitalised in the ledger that "
                                     "never reached the register")
        out.compare(check=CHECK_REGISTER, class_id=c.class_id, label=f"{c.class_code} - accumulated depreciation",
                    item="accumulated_depreciation", register=c.accumulated_depreciation, ledger=c.ledger_accumulated,
                    finding_type=F_REGISTER_LEDGER, subject=subject,
                    message_if_higher="Register accumulated depreciation exceeds the ledger by {amount}",
                    message_if_lower="Ledger accumulated depreciation exceeds the register by {amount}")
        ledger_net = (c.ledger_gross - c.ledger_accumulated) if c.ledger_gross is not None and c.ledger_accumulated is not None else None
        out.compare(check=CHECK_REGISTER, class_id=c.class_id, label=f"{c.class_code} - net block", item="net_block",
                    register=c.net_block, ledger=ledger_net, finding_type=F_REGISTER_LEDGER, subject=subject,
                    message_if_higher="Register net block exceeds the ledger by {amount}",
                    message_if_lower="Ledger net block exceeds the register by {amount}")

        # ---- 3a. additions vs the ledger's capex --------------------------------------------------------------------
        if c.ledger_additions is not None:
            out.compare(check=CHECK_ADDITIONS, class_id=c.class_id,
                        label=f"{c.class_code} - additions" + (
                            f" (register includes revaluation increases of {_inr(c.revaluation_increase)})" if c.revaluation_increase else ""),
                        item="additions", register=c.additions + c.revaluation_increase, ledger=c.ledger_additions,
                        finding_type=F_ADDITIONS, subject=subject,
                        message_if_higher="Register additions exceed the ledger's capital expenditure by {amount}: capital "
                                          "expenditure written off, or additions not yet capitalised in the ledger",
                        message_if_lower="Ledger capital expenditure exceeds register additions by {amount}: revenue expenditure "
                                         "capitalised, or additions that never reached the register",
                        skip_if_both_zero=True)
        elif c.additions != ZERO or c.ledger_gross is not None:
            out.not_checked(check=CHECK_ADDITIONS, class_id=c.class_id, label=f"{c.class_code} - additions", item="additions",
                            message="The Trial Balance does not carry this year's movement on the gross block account, so "
                                    "additions cannot be compared with the ledger.")

        # ---- 4b. disposals vs the ledger -----------------------------------------------------------------------------
        if c.ledger_disposal_cost is not None:
            if c.disposal_count == 0 and c.revaluation_decrease == ZERO and c.ledger_disposal_cost != ZERO:
                key = f"{CHECK_DISPOSALS}:disposal_credit:class-{c.class_id}"
                msg = (f"The ledger credits {_inr(c.ledger_disposal_cost)} to the gross block for disposals, but the register "
                       "records no disposal in the year")
                out.line(check_code=CHECK_DISPOSALS, class_id=c.class_id, subject_label=f"{c.class_code} - disposal credits",
                         line_item="disposal_cost", register_amount=c.disposal_cost, ledger_amount=c.ledger_disposal_cost,
                         difference=c.disposal_cost - c.ledger_disposal_cost, status="difference", message=msg, finding_key=key)
                out.finding(FindingDraft(key, F_LEDGER_DISPOSAL_NO_REGISTER, "defect", subject[0], subject[1],
                                         f"{c.class_code}: {msg}",
                                         {"ledger_disposal_cost": str(_q(c.ledger_disposal_cost)),
                                          "difference": str(_q(c.disposal_cost - c.ledger_disposal_cost))}))
            else:
                out.compare(check=CHECK_DISPOSALS, class_id=c.class_id,
                            label=f"{c.class_code} - cost of disposals" + (
                                f" (register includes revaluation decreases of {_inr(c.revaluation_decrease)})" if c.revaluation_decrease else ""),
                            item="disposal_cost", register=c.disposal_cost + c.revaluation_decrease, ledger=c.ledger_disposal_cost,
                            finding_type=F_DISPOSAL_COST, subject=subject,
                            message_if_higher="Register disposals (at cost) exceed the ledger's credits by {amount}",
                            message_if_lower="Ledger disposal credits exceed the register's disposals (at cost) by {amount}",
                            skip_if_both_zero=True)

        # ---- 4c. disposal proceeds mapped to this class --------------------------------------------------------------
        if c.ledger_proceeds is not None:
            _proceeds(out, c.class_id, f"{c.class_code} - disposal proceeds", c.disposal_consideration, c.disposal_count,
                      c.ledger_proceeds, subject)

        # ---- 2a. depreciation charge, class-level ledgers ------------------------------------------------------------
        if c.ledger_expense is not None:
            out.compare(check=CHECK_DEPRECIATION, class_id=c.class_id, label=f"{c.class_code} - depreciation charge",
                        item="depreciation_charge", register=c.charge, ledger=c.ledger_expense, finding_type=F_DEPRECIATION,
                        subject=subject,
                        message_if_higher="Recomputed depreciation exceeds the ledger charge by {amount}",
                        message_if_lower="The ledger charge exceeds the recomputed depreciation by {amount}",
                        details={"recomputed_charge": str(_q(c.charge))})

    # ---- 2b. depreciation charge, entity-level ledgers vs the classes with no ledger of their own -------------------
    rest = [c for c in classes if c.ledger_expense is None]
    rest_charge = sum((c.charge for c in rest), ZERO)
    if entity_ledgers.expense is not None:
        out.compare(check=CHECK_DEPRECIATION, class_id=None, label="Entity - depreciation charge", item="depreciation_charge",
                    register=rest_charge, ledger=entity_ledgers.expense, finding_type=F_DEPRECIATION, subject=entity,
                    message_if_higher="Recomputed depreciation exceeds the ledger charge by {amount}",
                    message_if_lower="The ledger charge exceeds the recomputed depreciation by {amount}",
                    details={"recomputed_charge": str(_q(rest_charge))})
    elif rest_charge != ZERO:
        out.compare(check=CHECK_DEPRECIATION, class_id=None, label="Entity - depreciation charge", item="depreciation_charge",
                    register=rest_charge, ledger=None, finding_type=F_DEPRECIATION, subject=entity,
                    message_if_higher="", message_if_lower="")

    # ---- 4d. disposal proceeds mapped to the whole entity ------------------------------------------------------------
    rest_p = [c for c in classes if c.ledger_proceeds is None]
    if entity_ledgers.proceeds is not None:
        _proceeds(out, None, "Entity - disposal proceeds", sum((c.disposal_consideration for c in rest_p), ZERO),
                  sum(c.disposal_count for c in rest_p), entity_ledgers.proceeds, entity)

    # ---- 3b. additions below the capitalisation threshold ------------------------------------------------------------
    if config.capitalisation_threshold is None:
        out.not_checked(check=CHECK_THRESHOLD, class_id=None, label="Capitalisation threshold", item="threshold",
                        message="No capitalisation threshold is set for this entity, so small additions were not tested. "
                                "Set it with PATCH /api/entities/{id}.")
    else:
        for a in sorted(assets, key=lambda x: x.code):
            tested = a.additions if a.threshold_additions is None else a.threshold_additions
            if ZERO < tested < config.capitalisation_threshold:
                out.flag(check=CHECK_THRESHOLD, class_id=a.class_id, label=f"{a.code} - addition", item="addition",
                         amount=tested, finding_type=F_BELOW_THRESHOLD, subject=("asset", a.asset_id),
                         key=f"{CHECK_THRESHOLD}:addition:asset-{a.asset_id}",
                         message=(f"{_inr(tested)} was capitalised but the capitalisation threshold is "
                                  f"{_inr(config.capitalisation_threshold)}: possible revenue expenditure capitalised"),
                         details={"addition": str(_q(tested)), "threshold": str(_q(config.capitalisation_threshold))})

    # ---- 7. purchases that may have been written off in expense accounts ------------------------------------------
    _expense_check(out, entity_ledgers, config)

    # ---- 4a. disposals with no consideration -------------------------------------------------------------------------
    for a in sorted(assets, key=lambda x: x.code):
        if a.disposed_in_year and (a.consideration is None or a.consideration == ZERO):
            what = "no consideration recorded" if a.consideration is None else "zero consideration recorded"
            out.flag(check=CHECK_DISPOSALS, class_id=a.class_id, label=f"{a.code} - disposal", item="disposal_consideration",
                     amount=a.consideration, finding_type=F_ZERO_CONSIDERATION, subject=("asset", a.asset_id),
                     key=f"{CHECK_DISPOSALS}:zero_consideration:asset-{a.asset_id}",
                     message=f"The asset was removed from the register with {what}. Confirm it was scrapped, "
                             "or record the consideration.", details={"consideration": "none" if a.consideration is None else "0.00"})

    # ---- 5. CWIP put-to-use ------------------------------------------------------------------------------------------
    _cwip_check(out, classes, entity_ledgers, assets, config)

    # ---- 5b. the CWIP register against the CWIP ledger(s), whichever level they are mapped at ---------------------------
    if entity_ledgers.register_cwip is not None:
        mapped = [l for l in [entity_ledgers.cwip, *(c.ledger_cwip for c in classes)] if l is not None]
        out.compare(check=CHECK_CWIP_BALANCE, class_id=None, label="Entity - capital work in progress", item="cwip_balance",
                    register=entity_ledgers.register_cwip, ledger=sum(mapped, ZERO) if mapped else None,
                    finding_type=F_CWIP_BALANCE, subject=entity,
                    message_if_higher="The CWIP register exceeds the ledger's work in progress by {amount}",
                    message_if_lower="The ledger's work in progress exceeds the CWIP register by {amount}: projects missing from "
                                     "the register, or cost not yet transferred out of work in progress",
                    skip_if_both_zero=True)

    # ---- 6. fully depreciated assets still in use ------------------------------------------------------------------
    for a in sorted(assets, key=lambda x: x.code):
        if a.active and a.closing_cost > ZERO and a.closing_wdv <= a.residual:
            out.flag(check=CHECK_FULLY_DEPRECIATED, class_id=a.class_id, label=f"{a.code} - fully depreciated", item="fully_depreciated",
                     amount=a.closing_wdv, finding_type=F_FULLY_DEPRECIATED, subject=("asset", a.asset_id),
                     key=f"{CHECK_FULLY_DEPRECIATED}:fully_depreciated:asset-{a.asset_id}",
                     message=(f"Carrying amount {_inr(a.closing_wdv)} has reached the residual value {_inr(a.residual)} but the asset "
                              "is still in use: review its useful life (Schedule II Part C Note 3; Ind AS 16 para 51)"),
                     details={"carrying_amount": str(_q(a.closing_wdv)), "residual": str(_q(a.residual))})

    return ReconResult(tuple(out.lines), tuple(out.findings.values()))


def _expense_check(out: _Collector, ledgers: EntityLedgers, config: ReconConfig) -> None:
    label = "Expense accounts"
    if not ledgers.expense_review:
        out.not_checked(check=CHECK_EXPENSED, class_id=None, label=label, item="expensed",
                        message="No expense account is mapped for review (for example repairs and maintenance), so purchases "
                                "written off as expense were not looked for.")
        return
    if config.capitalisation_threshold is None:
        out.not_checked(check=CHECK_EXPENSED, class_id=None, label=label, item="expensed",
                        message="No capitalisation threshold is set for this entity, so expense accounts were not tested.")
        return
    limit = config.capitalisation_threshold
    for code, name, balance in sorted(ledgers.expense_review):
        what = f"{code} {name}".strip()
        if balance <= limit:
            out.line(check_code=CHECK_EXPENSED, class_id=None, subject_label=what, line_item="expensed", register_amount=None,
                     ledger_amount=balance, difference=None, status="matched",
                     message=f"The balance is not above the capitalisation threshold of {_inr(limit)}.")
            continue
        message = (f"The account holds {_inr(balance)}, above the capitalisation threshold of {_inr(limit)}. A Trial Balance "
                   "shows only the account total: examine the vouchers for purchases of assets written off as expense")
        key = f"{CHECK_EXPENSED}:expensed:account-{code}"
        out.line(check_code=CHECK_EXPENSED, class_id=None, subject_label=what, line_item="expensed", register_amount=None,
                 ledger_amount=balance, difference=None, status="flagged", message=message, finding_key=key)
        out.finding(FindingDraft(key, F_EXPENSED, "warning", "entity", config.entity_id, f"{what}: {message}",
                                 {"account_code": code, "balance": str(_q(balance)), "threshold": str(_q(limit))}))


def _proceeds(out: _Collector, class_id: int | None, label: str, register: Decimal, disposal_count: int,
              ledger: Decimal, subject: tuple[str, int]) -> None:
    """Disposal proceeds in the ledger vs the consideration recorded on the register's disposals."""
    scope = f"class-{class_id}" if class_id is not None else "entity"
    if disposal_count == 0 and ledger != ZERO:
        key = f"{CHECK_DISPOSALS}:disposal_proceeds:{scope}"
        msg = f"The ledger shows disposal proceeds of {_inr(ledger)} but the register records no disposal in the year"
        out.line(check_code=CHECK_DISPOSALS, class_id=class_id, subject_label=label, line_item="disposal_proceeds",
                 register_amount=register, ledger_amount=ledger, difference=register - ledger, status="difference",
                 message=msg, finding_key=key)
        out.finding(FindingDraft(key, F_LEDGER_DISPOSAL_NO_REGISTER, "defect", subject[0], subject[1], f"{label}: {msg}",
                                 {"line_item": "disposal_proceeds", "ledger": str(_q(ledger)), "difference": str(_q(register - ledger))}))
        return
    out.compare(check=CHECK_DISPOSALS, class_id=class_id, label=label, item="disposal_proceeds", register=register, ledger=ledger,
                finding_type=F_PROCEEDS, subject=subject,
                message_if_higher="Consideration recorded in the register exceeds the ledger's disposal proceeds by {amount}",
                message_if_lower="The ledger's disposal proceeds exceed the consideration recorded in the register by {amount}",
                skip_if_both_zero=True)


def _exact_subset(candidates: Sequence[AssetFact], target: Decimal) -> list[AssetFact] | None:
    """The smallest group of assets whose costs add up to exactly `target` (to the paisa), or None. Looks at up to 16 assets."""
    if not candidates or len(candidates) > 16:
        return None
    for size in range(1, len(candidates) + 1):
        for combo in combinations(candidates, size):
            if sum((a.closing_cost for a in combo), ZERO) == target:
                return list(combo)
    return None


def _cwip_check(out: _Collector, classes: Sequence[ClassFigures], entity_ledgers: EntityLedgers,
                assets: Sequence[AssetFact], config: ReconConfig) -> None:
    """An asset put to use in the year should have left CWIP. We cannot see inside the ledger, so we reason from two facts:
    the register has cost the gross block ledger does NOT (the shortfall), and the CWIP ledger still holds at least that much.
    Which assets does the shortfall belong to?
      1. If some assets put to use this year add up EXACTLY to the shortfall, those are flagged (strong evidence).
      2. Otherwise the largest assets that fit inside both the shortfall and the CWIP balance are flagged as POSSIBLE.
    Nothing is flagged unless both conditions hold, so an ordinary asset is not."""
    any_cwip = entity_ledgers.cwip is not None or any(c.ledger_cwip is not None for c in classes)
    if not any_cwip:
        out.not_checked(check=CHECK_CWIP, class_id=None, label="CWIP", item="cwip",
                        message="No CWIP account is mapped, so assets put to use were not checked against CWIP.")
        return
    entity_pool = entity_ledgers.cwip if entity_ledgers.cwip is not None else ZERO
    for c in classes:
        if c.ledger_gross is None:
            continue
        shortfall = c.gross_block - c.ledger_gross  # cost the register has but the gross block ledger does not
        pool = c.ledger_cwip if c.ledger_cwip is not None else entity_pool
        if shortfall <= ZERO or pool <= ZERO:
            continue
        in_year = sorted((a for a in assets if a.class_id == c.class_id and a.active and a.put_to_use_on is not None
                          and config.fy_start <= a.put_to_use_on <= config.fy_end and a.closing_cost > ZERO),
                         key=lambda a: a.code)
        chosen = _exact_subset(in_year, shortfall) if shortfall <= pool else None
        match = "exact"
        if chosen is None:
            match, chosen = "possible", []
            left_gross, left_pool = shortfall, pool
            for a in sorted(in_year, key=lambda a: (-a.closing_cost, a.code)):
                if a.closing_cost <= left_gross and a.closing_cost <= left_pool:
                    chosen.append(a)
                    left_gross -= a.closing_cost
                    left_pool -= a.closing_cost
        for a in sorted(chosen, key=lambda a: a.code):
            if c.ledger_cwip is None:
                entity_pool -= a.closing_cost
            how = ("its cost exactly accounts for the gross block shortfall" if match == "exact"
                   else "possible: its cost fits within the gross block shortfall and the CWIP balance, but is not an exact match")
            out.flag(check=CHECK_CWIP, class_id=c.class_id, label=f"{a.code} - put to use", item="cwip_transfer",
                     amount=a.closing_cost, finding_type=F_CWIP, subject=("asset", a.asset_id),
                     key=f"{CHECK_CWIP}:cwip_transfer:asset-{a.asset_id}",
                     message=(f"Put to use on {a.put_to_use_on} (cost {_inr(a.closing_cost)}) but its cost is not in the gross block "
                              f"ledger while CWIP still holds at least that much ({how}): likely not transferred out of CWIP, "
                              "which overstates CWIP and understates depreciation"),
                     details={"put_to_use_on": a.put_to_use_on.isoformat(), "cost": str(_q(a.closing_cost)), "match": match})
