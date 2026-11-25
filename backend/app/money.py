"""Money rules for the whole product (decided in Stage 1, used by every later stage).

1. Money is always a decimal.Decimal, never a float. A float cannot store 0.1 exactly, so sums drift by paise.
2. The database stores NUMERIC(18,2): exact rupees and paise.
3. Calculations keep full precision. We round ONCE, at the end of a line, with round_money().
4. The rounding rule is "half up" (2.675 -> 2.68). The rule is a policy a Chartered Accountant can change
   in one place (ROUNDING) - see Q18 in docs/UNRESOLVED_QUESTIONS_REGISTER.md.
"""
from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

PAISE = Decimal("0.01")
ROUNDING = ROUND_HALF_UP
HUNDRED = Decimal(100)


class MoneyError(ValueError):
    """Raised when a value cannot safely be treated as money."""


def parse_amount(value: object) -> Decimal:
    """Turn an int, str or Decimal into a Decimal. Floats and bools are refused on purpose."""
    if isinstance(value, bool) or isinstance(value, float):
        raise MoneyError(f"Money must not be a {type(value).__name__}; use a string such as '1234.50' or a Decimal")
    if isinstance(value, Decimal):
        result = value
    elif isinstance(value, int):
        result = Decimal(value)
    elif isinstance(value, str):
        try:
            result = Decimal(value.strip().replace(",", ""))
        except InvalidOperation as exc:
            raise MoneyError(f"Not a valid amount: {value!r}") from exc
    else:
        raise MoneyError(f"Unsupported type for money: {type(value).__name__}")
    if not result.is_finite():
        raise MoneyError(f"Amount must be finite: {value!r}")
    return result


def round_money(value: Decimal) -> Decimal:
    """Round to whole paise using the product's rounding rule."""
    return parse_amount(value).quantize(PAISE, rounding=ROUNDING)


def has_whole_paise(value: Decimal) -> bool:
    """True if the value has no fraction of a paisa (so storing it loses nothing)."""
    return parse_amount(value) == round_money(value)


def apply_rate(amount: Decimal, rate_percent: Decimal) -> Decimal:
    """amount x rate% rounded to paise. Example: apply_rate(4700000, 15) == Decimal('705000.00')."""
    return round_money(parse_amount(amount) * parse_amount(rate_percent) / HUNDRED)


def format_inr(value: Decimal, *, symbol: bool = True, negative_in_brackets: bool = False) -> str:
    """Indian digit grouping: 4500000 -> '45,00,000.00'. Used for display only, never for calculation."""
    amount = round_money(value)
    sign = amount < 0
    whole, _, frac = f"{abs(amount):.2f}".partition(".")
    if len(whole) > 3:
        head, tail = whole[:-3], whole[-3:]
        groups = []
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        if head:
            groups.insert(0, head)
        whole = ",".join(groups + [tail])
    text = f"{whole}.{frac}"
    if symbol:
        text = "₹" + text
    if sign:
        return f"({text})" if negative_in_brackets else f"-{text}"
    return text
