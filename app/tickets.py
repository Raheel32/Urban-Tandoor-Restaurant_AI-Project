"""
PRINTING - the kitchen ticket and the customer's bill, laid out for a thermal receipt printer (80 mm by default, 58 mm with
PRINT_PAPER_MM=58).

    kitchen_ticket(order)  -> text: order number, time, pickup / table / delivery area, the dishes with sizes, add-ons, the
                              parts of a deal and the customer's notes in capitals. NO prices (the kitchen does not need them).
    bill_ticket(bill)      -> the receipt text of app/bills.py, at the paper's width.
    page(texts)            -> one small HTML page with every ticket (a page break between them) that opens the browser's
                              print dialog by itself. With Chrome started with --kiosk-printing it prints straight away
                              on the default printer, without asking (docs/PRINTING.md).

The staff page shows that page inside the screen (Streamlit "components.html"). To print every new ticket only once even when
the kitchen screen refreshes, claim_kitchen_print() marks the order as printed in one atomic update: only the screen that
wins the update prints it.
"""
import html

from chatbot.clock import now_pkt
from . import config
from .common import iso
from .orders import ORDER_TYPE_LABELS, size_suffix

COLUMNS = {80: 42, 58: 32}                       # characters per line that fit the paper at the font size below
FONT_PX = {80: 11, 58: 10}                       # 42 x 0.6 x 11 px = 277 px < 76 mm printable (287 px)


def columns(paper_mm: int | None = None) -> int:
    return COLUMNS.get(paper_mm or config.PRINT_PAPER_MM, 42)


def _wrap(text: str, width: int, indent: str = "") -> list:
    """Break a long line on spaces so nothing is cut off on the paper."""
    text = str(text)
    lead = text[:len(text) - len(text.lstrip())]                 # keep the line's own indent ("  > 4 x ...")
    out, line = [], lead
    for word in text.split():
        if line.strip() and len(line) + 1 + len(word) > width:
            out.append(line)
            line = indent + word
        else:
            line = f"{line} {word}" if line.strip() else line + word
    if line:
        out.append(line)
    return out or [""]


def kitchen_ticket(order: dict, paper_mm: int | None = None, now_fn=now_pkt, reprint: bool = False) -> str:
    w = columns(paper_mm)
    kind = order["order_type"]
    where = {"dine_in": f"TABLE {order.get('table_no')}", "pickup": "PICKUP", "delivery": "DELIVERY"}.get(kind, kind.upper())
    rows = [("*** REPRINT ***".center(w) if reprint else "KITCHEN".center(w)),
            f"#{order['order_no'][-4:]}  {where}".center(w), "=" * w,
            f"{order['order_no']}", f"Placed {order['created_at'][11:16]} · printed {now_fn():%H:%M}"]
    if kind == "pickup" and order.get("pickup_at"):
        rows.append(f"READY BY {order['pickup_at'][11:16]}")
    if kind == "delivery" and (order.get("delivery") or {}).get("area"):
        rows.append(f"Area: {order['delivery']['area']}")
    name = ((order.get("customer") or {}).get("name") or "").split(" ")[0]
    if name:
        rows.append(f"Customer: {name}")
    rows.append("-" * w)
    for ln in order["lines"]:
        rows += _wrap(f"{ln['qty']} x {ln['item_name']}{size_suffix(ln.get('size'))}", w, "    ")
        for a in ln.get("add_ons") or []:
            rows += _wrap(f"  + {a['name']}", w, "    ")
        for p in ln.get("parts") or []:
            rows += _wrap(f"  > {p['qty'] * ln['qty']} x {p['item_name']}", w, "      ")
        if ln.get("notes"):
            rows += _wrap(f"  !! {ln['notes'].upper()}", w, "     ")
    if order.get("note"):
        rows.append("-" * w)
        rows += _wrap(f"NOTE: {order['note'].upper()}", w)
    rows += ["-" * w, f"{sum(ln['qty'] for ln in order['lines'])} item(s) · {ORDER_TYPE_LABELS.get(kind, kind)}".center(w)]
    return "\n".join(rows)


def bill_ticket(bill: dict, paper_mm: int | None = None) -> str:
    from .bills import receipt_text
    return receipt_text(bill, for_customer=True, width=columns(paper_mm))


def page(texts: list, paper_mm: int | None = None, auto_print: bool = True, title: str = "Print") -> str:
    """One HTML page with every ticket; it opens the print dialog by itself (auto_print)."""
    mm = paper_mm or config.PRINT_PAPER_MM
    blocks = "".join(f'<pre class="t">{html.escape(t)}</pre>' for t in texts)
    script = "<script>window.addEventListener('load', () => setTimeout(() => window.print(), 150));</script>" \
        if auto_print else ""
    return (f"<!doctype html><html><head><meta charset='utf-8'><title>{html.escape(title)}</title><style>"
            f"@page {{ size: {mm}mm auto; margin: 2mm; }}"
            f"html, body {{ margin: 0; padding: 0; background: #fff; color: #000; }}"
            f".t {{ font: {FONT_PX.get(mm, 12)}px/1.3 'Courier New', Courier, monospace; white-space: pre-wrap; margin: 0; "
            f"width: {mm - 4}mm; }}"
            f".t + .t {{ page-break-before: always; break-before: page; }}"
            f"@media screen {{ body {{ padding: 6px; }} .t {{ border-bottom: 1px dashed #999; padding-bottom: 8px; }} }}"
            f"</style></head><body>{blocks}{script}</body></html>")


def claim_kitchen_print(db, order_no: str, by: str = "kitchen screen", now_fn=now_pkt) -> bool:
    """True for exactly one caller: marks the order's kitchen ticket as printed (auto-print prints each order once)."""
    r = db["orders"].update_one({"_id": order_no, "kitchen_printed_at": None},
                                {"$set": {"kitchen_printed_at": iso(now_fn()), "kitchen_printed_by": by}})
    return r.modified_count == 1


def to_print(db, branch_id: str) -> list:
    """Accepted orders (in the kitchen) whose ticket has not been printed yet, oldest first."""
    from .orders import CONFIRMED, list_orders
    return [o for o in list_orders(db, branch_id=branch_id, statuses=[CONFIRMED], oldest_first=True, limit=50)
            if not o.get("kitchen_printed_at")]
