"""
Money helpers shared by bills and Day Close.

* All amounts are calculated with Decimal (never float) and rounded to 2 decimals, half up, so 0.1 + 0.2 is exactly 0.3
  and a bill always adds up to the rupee.
* check_approval(): discounts, voids, refunds and cash taken out of the drawer need a reason AND an approver. If MANAGER_CODE
  is set in .env, the manager's code is checked too. (Phase 4 replaces this with real staff logins and roles.)
"""
import hmac
from decimal import ROUND_DOWN, ROUND_HALF_UP, Decimal, InvalidOperation

from . import config

CENT = Decimal("0.01")


class ApprovalError(ValueError):
    pass


def money(value) -> Decimal:
    """Any number -> Decimal with 2 decimals. Raises ValueError for text that is not a number."""
    try:
        return Decimal(str(value if value is not None else 0)).quantize(CENT, rounding=ROUND_HALF_UP)
    except (InvalidOperation, ValueError):
        raise ValueError(f"'{value}' is not an amount")


def out(value) -> int | float:
    """Decimal -> plain JSON number: 840 instead of 840.00, 37.5 instead of 37.50."""
    d = money(value)
    return int(d) if d == d.to_integral_value() else float(d)


def split_equal(total, parts: int) -> list:
    """Split an amount into `parts` that add up EXACTLY. Whole rupees when the total is whole; the last part takes the rest.
    1000 / 3 -> [333, 333, 334]     37.50 / 7 -> [5.35 x 6, 5.40]"""
    total, parts = money(total), int(parts)
    if parts < 1:
        raise ValueError("Split into at least 1 part.")
    unit = Decimal("1") if total == total.to_integral_value() else CENT
    base = (total / parts).quantize(unit, rounding=ROUND_DOWN)
    return [base] * (parts - 1) + [total - base * (parts - 1)]


def check_approval(approved_by, manager_code=None) -> str:
    name = " ".join(str(approved_by or "").split())[:60]
    if len(name) < 2:
        raise ApprovalError("Who approved this? Enter the approving manager's name.")
    if config.MANAGER_CODE and not hmac.compare_digest(str(manager_code or "").encode(), config.MANAGER_CODE.encode()):
        raise ApprovalError("Wrong or missing manager code.")
    return name


def clean_reason(reason, what: str) -> str:
    text = " ".join(str(reason or "").split())[:200]
    if len(text) < 3:
        raise ValueError(f"Please give a reason for the {what}.")
    return text
