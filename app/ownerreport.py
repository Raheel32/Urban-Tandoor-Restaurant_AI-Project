"""
MONTHLY REPORT for the owner (docs/MONTHLY_REPORT.md): one page with the month in simple words.

    Reports > Monthly report      only admins at first ("owner.report")
    email on the 1st              GitHub runs  python -m app.ownerreport  (.github/workflows/monthly-report.yml)

* GitHub sends the email, not Render: Render's free plan blocks email ports. GitHub only READS the database, like the backup.
* The project is public, so everything the job prints can be read by anybody: it never prints a number, a name or an address.
"""
import html
import os
import re
import smtplib
import ssl
import sys
from email.message import EmailMessage

from chatbot.clock import now_pkt
from . import expenses, giftcards, profit, ratings, reports, suppliers
from .money import money, out

MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December")


def month_name(month: str) -> str:
    return f"{MONTHS[int(month[5:]) - 1]} {month[:4]}"


def build(db, wanted, now) -> dict:
    """The numbers of one month: all branches together, and every branch."""
    m = expenses.month_of(wanted or expenses.month_before(now.date().isoformat()[:7]), now)
    all_, before = profit.month(db, None, m, now), profit.month(db, None, expenses.month_before(m), now)
    args = {"date_from": all_["from"], "date_to": all_["to"], "now_fn": lambda: now}
    branches = []
    for b in db["branches"].find().sort("_id", 1):
        p = profit.month(db, b["_id"], m, now)
        owed = suppliers.overview(db, b["_id"], now)
        branches.append({"name": b["branch_name"], "sales": p["sales"], "profit": p["profit"], "bills": reports.sales(db, branch_id=b["_id"], **args)["totals"]["bills_paid"],
                         "owed": owed["owed"], "late": owed["late"]})
    sales, booked = reports.sales(db, **args)["totals"], reports.reservations(db, **args)["totals"]
    stars = [r for r in db[ratings.RATINGS].find({"created_at": {"$gte": all_["from"], "$lt": f"{all_['to']}T99"}}, {"food": 1}) if r.get("food")]
    gifts = giftcards.overview(db, now=now)
    sold = sum((money(c["value"]) for c in db[giftcards.CARDS].find({"month": m, "status": giftcards.ACTIVE}, {"value": 1})), money(0))
    return {**{k: all_[k] for k in ("month", "from", "to", "ended", "sales", "tax", "food", "waste", "expenses", "expenses_total", "salaries", "profit", "percent", "missing")},
            "name": month_name(m), "before": {"name": month_name(before["month"]), "sales": before["sales"], "profit": before["profit"]},
            "bills": sales["bills_paid"], "average_bill": sales["average_bill"], "discounts": sales["discounts"], "refunds": sales["refunds"], "branches": branches,
            "dishes": [{k: r[k] for k in ("item", "qty", "revenue")} for r in reports.items(db, limit=5, **args)["rows"]],
            "guests": booked["covers"], "no_shows": booked["no_shows"], "stars": round(sum(r["food"] for r in stars) / len(stars), 1) if stars else None, "ratings": len(stars),
            "owed": out(sum((money(b["owed"]) for b in branches), money(0))), "late": out(sum((money(b["late"]) for b in branches), money(0))),
            "gift_sold": out(sold), "gift_left": gifts["left"]}


def _pkr(v) -> str:
    v = round(float(v))
    return f"{'− ' if v < 0 else ''}PKR {abs(v):,}"


def _change(new, old, name: str) -> str:
    if not old or old < 0:
        return ""
    p = round((new - old) * 100 / old)
    return f"The same as {name}" if p == 0 else f"{abs(p)}% {'more' if p > 0 else 'less'} than {name}"


def page(r: dict) -> str:
    """The report as one web page. Email programs only understand old, simple HTML: tables and styles inside the tags."""
    e = lambda t: html.escape(str(t))                                 # noqa: E731
    cell = "padding:7px 0;border-bottom:1px solid #eadfd8;font-size:15px"
    row = lambda a, b, bold=False: (f'<tr><td style="{cell}{";font-weight:700" if bold else ""}">{e(a)}</td>'       # noqa: E731
                                    f'<td align="right" style="{cell};white-space:nowrap{";font-weight:700" if bold else ""}">{e(b)}</td></tr>')
    box = lambda title, inside: (f'<h2 style="font-size:17px;margin:26px 0 6px;color:#5f1a0e">{e(title)}</h2>'      # noqa: E731
                                 f'<table width="100%" cellpadding="0" cellspacing="0">{inside}</table>')
    good, b = r["profit"] >= 0, r["before"]
    parts = [f'<p style="margin:0;color:#6d5a52">Urban Tandoor</p><h1 style="font-size:25px;margin:2px 0 14px;color:#5f1a0e">{e(r["name"])}</h1>']
    if not r["ended"]:
        parts.append('<p style="margin:0 0 12px">This month is not over yet: these are the numbers so far.</p>')
    colour = "#1f6b3a" if good else "#a3261a"
    parts.append(f'<div style="background:#fbf3ee;border-radius:10px;padding:16px 18px"><div style="font-size:14px;color:#6d5a52">{"Left after all costs" if good else "Missing after all costs"}</div>'
                 f'<div style="font-size:30px;font-weight:700;color:{colour}">{e(_pkr(abs(r["profit"])))}</div>'
                 f'<div style="font-size:14px;color:#6d5a52">Sales {e(_pkr(r["sales"]))}. {e(_change(r["sales"], b["sales"], b["name"]))}</div></div>')
    if r["missing"]:
        parts.append('<div style="border-left:4px solid #d99a1c;padding:4px 0 4px 12px;margin:14px 0;font-size:14px"><b>Not counted yet, so the real number is lower:</b><br>'
                     + "<br>".join(e(m) for m in r["missing"]) + "</div>")
    costs = row("Sales", _pkr(r["sales"]), True) + row("Ingredients used", _pkr(-r["food"])) + row("Wasted food", _pkr(-r["waste"])) + row("Salaries", _pkr(-r["salaries"]))
    costs += "".join(row(x["category"], _pkr(-x["amount"])) for x in r["expenses"]) + row("Left", _pkr(r["profit"]), True)
    parts.append(box("Where the money went", costs))
    if len(r["branches"]) > 1:
        parts.append(box("Branches", "".join(row(f"{x['name']}: {x['bills']:,} bills, sales {_pkr(x['sales'])}", _pkr(x["profit"])) for x in r["branches"])))
    if r["dishes"]:
        parts.append(box("Best dishes", "".join(row(f"{x['item']}, {x['qty']:,} sold", _pkr(x["revenue"])) for x in r["dishes"])))
    guests = row("Paid bills", f"{r['bills']:,}") + row("Average bill", _pkr(r["average_bill"])) + row("Guests at tables", f"{r['guests']:,}")
    guests += row("Bookings where nobody came", f"{r['no_shows']:,}") + row("Discounts given", _pkr(r["discounts"])) + row("Money given back", _pkr(r["refunds"]))
    guests += row("Food rating", f"{r['stars']} of 5 ({r['ratings']:,} ratings)" if r["stars"] else "No ratings yet")
    parts.append(box("Guests", guests))
    debts = row("To suppliers", _pkr(r["owed"])) + (row("of this, late", _pkr(r["late"]), True) if r["late"] else "")
    debts += row("Food for gift cards already sold", _pkr(r["gift_left"]))
    parts.append(box("What the restaurant owes today", debts))
    parts.append('<p style="font-size:13px;color:#6d5a52;margin-top:26px">A guide for the owner, not a tax account. Details: staff dashboard, Reports.</p>')
    return ('<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<title>Urban Tandoor, {e(r["name"])}</title></head><body style="margin:0;background:#fff;color:#2b1a14;font-family:Arial,Helvetica,sans-serif">'
            f'<div style="max-width:600px;margin:0 auto;padding:22px 18px">{"".join(parts)}</div></body></html>')


def plain(r: dict) -> str:
    return (f"Urban Tandoor, {r['name']}\n\nSales: {_pkr(r['sales'])}\nLeft after all costs: {_pkr(r['profit'])}\n"
            + ("Not counted yet: " + " ".join(r["missing"]) + "\n" if r["missing"] else "") + "\nOpen this email as HTML to see the whole report.\n")


def _addresses(text) -> list:
    return [a for a in re.split(r"[,;\s]+", str(text or "")) if re.fullmatch(r"[^@\s,;]+@[^@\s,;]+\.[^@\s,;]+", a)]


def send(r: dict, *, user: str, password: str, to: list) -> None:
    mail = EmailMessage()
    mail["Subject"], mail["From"], mail["To"] = f"Urban Tandoor: report for {r['name']}", user, ", ".join(to)
    mail.set_content(plain(r))
    mail.add_alternative(page(r), subtype="html")
    with smtplib.SMTP_SSL("smtp.gmail.com", 465, context=ssl.create_default_context(), timeout=30) as smtp:
        smtp.login(user, password)
        smtp.send_message(mail)


def main() -> int:
    user, password = os.getenv("REPORT_GMAIL_USER", "").strip(), re.sub(r"\s", "", os.getenv("REPORT_GMAIL_APP_PASSWORD", ""))
    to, uri = _addresses(os.getenv("REPORT_TO")), os.getenv("MONGODB_URI", "").strip()
    if not (user and password and to and uri):
        print("The monthly email is not set up yet (docs/MONTHLY_REPORT.md). Nothing was sent.")
        return 0
    step = "read the database"
    try:
        from pymongo import MongoClient
        db = MongoClient(uri, serverSelectionTimeoutMS=20_000)[os.getenv("MONGODB_DB") or "urban_tandoor"]
        r = build(db, os.getenv("REPORT_MONTH", "").strip() or None, now_pkt())
        step = "send the email"
        send(r, user=user, password=password, to=to)
    except Exception as exc:                                          # only the kind of error: this log is public
        print(f"Could not {step}: {type(exc).__name__}. See docs/MONTHLY_REPORT.md, Problems.")
        return 1
    print("The monthly report was sent.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
