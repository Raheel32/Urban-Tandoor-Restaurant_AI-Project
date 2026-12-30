"""
PROFIT of a month (docs/PROFIT.md). Permission "profit.view": only admins at first.

    sales (after refunds, without tax)  - ingredients of the dishes cooked - wastage - expenses - salaries = what is left

It adds up what the other parts of the app already know. It is a guide for the owner, not a tax account: the screen always
lists what is missing (dishes without a recipe, salaries not paid yet, no rent written down), because a profit that looks
too good is worse than none.
"""
from datetime import date as Date, timedelta

from . import expenses, payroll, reports
from .money import money, out


def _tax(db, branch_id, start: str, end: str) -> object:
    """The tax inside the money that came in: it belongs to the government."""
    total = money(0)
    window = {"$gte": start, "$lt": f"{end}T99"}
    from .bills import amounts
    for b in db["bills"].find({"status": "PAID", "paid_at": window, "tax_percent": {"$ne": None}, **({"branch_id": branch_id} if branch_id else {})}):
        total += amounts(b)["tax"]
    return total


def month(db, branch_id: str | None, wanted, now) -> dict:
    m = expenses.month_of(wanted, now)
    start = f"{m}-01"
    end = min((Date.fromisoformat(start) + timedelta(days=32)).replace(day=1) - timedelta(days=1), now.date()).isoformat()
    args = {"branch_id": branch_id, "date_from": start, "date_to": end, "now_fn": lambda: now}
    tax = _tax(db, branch_id, start, end)
    sold = money(reports.sales(db, **args)["totals"]["net_sales"])
    sales = sold - tax
    food = money(reports.usage(db, **args)["totals"]["cost_of_sales"])
    waste = money(reports.wastage(db, **args)["totals"]["wastage_value"])
    other = expenses.total(db, branch_id, m)
    spent = sum((money(v) for v in other.values()), money(0))
    staff = payroll.cost(db, branch_id, m)
    left = sales - food - waste - spent - money(staff["total"])

    no_recipe = sorted({ln["item_name"] for o in reports._sold_orders(db, branch_id, start, end) for ln in o["lines"]
                        if not ln.get("deal_id") and not (db["menu_items"].find_one({"_id": ln["menu_id"]}, {"recipe": 1}) or {}).get("recipe")}) if sold else []
    missing = []
    if no_recipe:
        missing.append(f"No recipe, so their ingredients are not counted: {', '.join(no_recipe[:6])}{' and more' if len(no_recipe) > 6 else ''}.")
    if staff["not_paid"]:
        missing.append(f"Salary not paid yet: {', '.join(staff['not_paid'][:6])}{' and more' if len(staff['not_paid']) > 6 else ''}.")
    if staff["no_pay"] and (staff["people"] or staff["not_paid"]):
        missing.append(f"No salary set for: {', '.join(staff['no_pay'][:6])}{' and more' if len(staff['no_pay']) > 6 else ''}.")
    if not staff["people"] and not staff["not_paid"]:
        missing.append("No salaries are written down (Admin > Salaries).")
    missing += [f"No {name.lower()} is written down (Money > Expenses)." for name in ("Rent", "Electricity", "Gas") if name not in other]
    if db["bills"].find_one({"channel": "foodpanda", "status": "PAID", "paid_at": {"$gte": start, "$lt": f"{end}T99"},
                             **({"branch_id": branch_id} if branch_id else {})}, {"_id": 1}) and "Foodpanda commission" not in other:
        missing.append("Foodpanda's commission is not written down (Money > Expenses).")
    return {"month": m, "from": start, "to": end, "ended": m < now.date().isoformat()[:7], "taken": out(sold), "tax": out(tax), "sales": out(sales),
            "food": out(food), "waste": out(waste), "expenses": [{"category": k, "amount": v} for k, v in other.items()], "expenses_total": out(spent),
            "salaries": staff["total"], "people": staff["people"], "profit": out(left), "percent": out(left * 100 / sales) if sales else 0, "missing": missing}


def several(db, branch_id: str | None, now, count: int = 6) -> list:
    rows, m = [], now.date().isoformat()[:7]
    for _ in range(count):
        r = month(db, branch_id, m, now)
        rows.append({k: r[k] for k in ("month", "sales", "food", "expenses_total", "salaries", "profit")})
        m = expenses.month_before(m)
    return rows[::-1]
