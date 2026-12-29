"""
PRINTING - the kitchen ticket and the customer's bill, laid out for a thermal receipt printer (80 mm by default, 58 mm with
PRINT_PAPER_MM=58, or per branch on the staff page's "Printing" screen: app/print_settings.py).

    kitchen_ticket(order)  -> text: order number, time, pickup / table / delivery area, the customer's name (never the
                              phone), the dishes with sizes, add-ons, the parts of a deal and the customer's notes in capitals.
                              NO prices (the kitchen does not need them).
    kitchen_tickets(db, order, settings)
                           -> one ticket per STATION (e.g. BBQ, Counter, Kitchen), each with only its dishes, times the
                              number of copies.
    bill_ticket(bill, settings)
                           -> the receipt of app/bills.py at the paper's width, with the branch's name, address, phone,
                              NTN, thank-you line and logo.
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
from . import print_settings as ps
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


def kitchen_ticket(order: dict, paper_mm: int | None = None, now_fn=now_pkt, reprint: bool = False,
                   station: str | None = None, lines: list | None = None, copy: str | None = None) -> str:
    w = columns(paper_mm)
    kind = order["order_type"]
    where = {"dine_in": f"TABLE {order.get('table_no')}", "pickup": "FOODPANDA" if order.get("partner") else "PICKUP", "delivery": "DELIVERY"}.get(kind, kind.upper())
    title = (station or "KITCHEN").upper()
    rows = [("*** REPRINT ***".center(w) if reprint else title.center(w))]
    if reprint and station:
        rows.append(title.center(w))
    rows += [f"#{order['order_no'][-4:]}  {where}".center(w), "=" * w,
             f"{order['order_no']}", f"Placed {order['created_at'][11:16]} · printed {now_fn():%H:%M}"]
    if copy:
        rows.append(copy)
    if kind == "pickup" and order.get("pickup_at"):
        rows.append(f"READY BY {order['pickup_at'][11:16]}")
    if kind == "delivery" and (order.get("delivery") or {}).get("area"):
        rows.append(f"Area: {order['delivery']['area']}")
    name = " ".join(((order.get("customer") or {}).get("name") or "").split())
    if name:                                          # the name only: the phone never goes on a kitchen ticket
        rows += _wrap(f"Customer: {name}", w, "  ")
    rows.append("-" * w)
    lines = order["lines"] if lines is None else lines
    for ln in lines:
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
    rows += ["-" * w, f"{sum(ln['qty'] for ln in lines)} item(s) · {ORDER_TYPE_LABELS.get(kind, kind)}".center(w)]
    return "\n".join(rows)


def split_by_station(db, order: dict, settings: dict) -> dict:
    """{station name: [order lines]}, in the stations' order. A deal's dishes go to their own stations (a deal with a
    burger and a drink prints the burger in the kitchen and the drink at the counter)."""
    if not settings.get("stations"):
        return {ps.MAIN_STATION: list(order["lines"])}
    ids = {ln.get("menu_id") for ln in order["lines"]} | {p.get("menu_id") for ln in order["lines"]
                                                          for p in ln.get("parts") or []}
    category = {d["_id"]: d.get("category") for d in db["menu_items"].find({"_id": {"$in": [i for i in ids if i]}},
                                                                        {"category": 1})}
    out = {name: [] for name in ps.station_names(settings)}
    for ln in order["lines"]:
        if ln.get("parts"):
            groups = {}
            for p in ln["parts"]:
                groups.setdefault(ps.station_of(category.get(p.get("menu_id")), settings), []).append(p)
            for name, parts in groups.items():
                out[name].append({**ln, "parts": parts} if len(groups) == 1 else
                                 {**ln, "item_name": f"{ln['item_name']} (part)", "parts": parts,
                                  "add_ons": ln.get("add_ons") if name == ps.MAIN_STATION else []})
        else:
            out[ps.station_of(category.get(ln.get("menu_id")), settings)].append(ln)
    return {name: lines for name, lines in out.items() if lines}


def kitchen_tickets(db, order: dict, settings: dict | None = None, *, station: str | None = None,
                    reprint: bool = False, now_fn=now_pkt) -> list:
    """The tickets for one order: one per station that has dishes in it (only `station`'s when given), times the copies."""
    settings = settings or ps.get(db, order.get("branch_id"))
    groups = split_by_station(db, order, settings)
    if station:
        groups = {k: v for k, v in groups.items() if k == station}
    many = len(ps.station_names(settings)) > 1
    copies = settings.get("kitchen_copies") or 1
    out = []
    for name, lines in groups.items():
        for n in range(copies):
            out.append(kitchen_ticket(order, settings["paper_mm"], now_fn=now_fn, reprint=reprint,
                                      station=name if many else None, lines=lines,
                                      copy=f"Copy {n + 1} of {copies}" if copies > 1 else None))
    return out


def bill_ticket(bill: dict, paper_mm: int | None = None, settings: dict | None = None, pay: dict | None = None):
    """The customer's bill. Without settings: plain text (as before). With settings: {"text", "logo", "pay"} for page().
    pay = the Raast code for what is left to pay (app/raast.py for_bill), printed under the bill."""
    from .bills import receipt_text
    if settings is None:
        return receipt_text(bill, for_customer=True, width=columns(paper_mm))
    mm = paper_mm or settings["paper_mm"]
    header = [settings.get("name") or "URBAN TANDOOR & GRILL", bill.get("branch_name") or ""]
    header += [x for x in (settings.get("address"), settings.get("phone") and f"Tel: {settings['phone']}",
                           settings.get("ntn") and f"NTN: {settings['ntn']}") if x]
    text = receipt_text(bill, for_customer=True, width=columns(mm), header=header, footer=settings.get("footer"))
    return {"text": text, "logo": (settings.get("logo") or {}).get("png_b64"), "pay": pay,
            "menu": None if pay or not settings.get("menu_qr") else _menu_qr(bill)}


def _menu_qr(bill: dict) -> str | None:
    """A QR code for the ordering app, only on a PAID bill: one paper never shows two codes, so nobody scans the wrong one."""
    if bill.get("status") != "PAID" or not config.CUSTOMER_APP_URL:
        return None
    import segno
    return segno.make(f"{config.CUSTOMER_APP_URL}/#/menu", error="m", micro=False).svg_data_uri(scale=4, border=3, dark="#000", light="#fff")


def bill_tickets(bill: dict, settings: dict, pay: dict | None = None) -> list:
    return [bill_ticket(bill, settings=settings, pay=pay) for _ in range(settings.get("bill_copies") or 1)]


def page(texts: list, paper_mm: int | None = None, auto_print: bool = True, title: str = "Print") -> str:
    """One HTML page with every ticket; it opens the print dialog by itself (auto_print).
    A ticket is a text, or {"text", "logo"} (a bill with the branch's logo printed above it)."""
    mm = paper_mm or config.PRINT_PAPER_MM

    def block(t):
        if isinstance(t, dict):
            logo = (f'<img class="logo" alt="" src="data:image/png;base64,{html.escape(t["logo"])}">'
                    if t.get("logo") else "")
            pay = t.get("pay")
            code = (f'<div class="pay"><b>Scan to pay PKR {pay["amount"]:,}</b><img alt="Raast QR" src="{html.escape(pay["image"])}">'
                    f'Any bank app (Raast)<br>Account: {html.escape(pay["title"])}</div>' if pay else "")
            if t.get("menu"):
                code += (f'<div class="pay menu"><b>Order again from home</b><img alt="Menu QR" src="{html.escape(t["menu"])}">'
                         'Scan to see our menu</div>')
            return f'<div class="t">{logo}<pre>{html.escape(t.get("text") or "")}</pre>{code}</div>'
        return f'<pre class="t">{html.escape(t)}</pre>'
    blocks = "".join(block(t) for t in texts)
    script = "<script>window.addEventListener('load', () => setTimeout(() => window.print(), 150));</script>" \
        if auto_print else ""
    return (f"<!doctype html><html><head><meta charset='utf-8'><title>{html.escape(title)}</title><style>"
            f"@page {{ size: {mm}mm auto; margin: 2mm; }}"
            f"html, body {{ margin: 0; padding: 0; background: #fff; color: #000; }}"
            f".t, .t pre {{ font: {FONT_PX.get(mm, 12)}px/1.3 'Courier New', Courier, monospace; white-space: pre-wrap; "
            f"margin: 0; }} .t {{ width: {mm - 4}mm; }}"
            f".logo {{ display: block; margin: 0 auto 2mm; max-width: {round((mm - 4) * 0.7)}mm; max-height: 28mm; "
            f"image-rendering: pixelated; }}"
            f".pay {{ text-align: center; margin-top: 2mm; font-family: Arial, sans-serif; }} .pay b {{ font-size: 1.15em; }} "
            f".pay img {{ display: block; margin: 1mm auto; width: 38mm; height: 38mm; image-rendering: pixelated; }} .menu img {{ width: 28mm; height: 28mm; }}"
            f".t + .t {{ page-break-before: always; break-before: page; }}"
            f"@media screen {{ body {{ padding: 6px; }} .t {{ border-bottom: 1px dashed #999; padding-bottom: 8px; }} }}"
            f"</style></head><body>{blocks}{script}</body></html>")


def claim_kitchen_print(db, order_no: str, by: str = "kitchen screen", now_fn=now_pkt, station: str | None = None) -> bool:
    """True for exactly one caller: marks the order's kitchen ticket as printed (auto-print prints each order once).
    With a station, each station's ticket is claimed on its own (kitchen_printed.<station>)."""
    when = iso(now_fn())
    if station is None:
        r = db["orders"].update_one({"_id": order_no, "kitchen_printed_at": None},
                                    {"$set": {"kitchen_printed_at": when, "kitchen_printed_by": by}})
        return r.modified_count == 1
    key = f"kitchen_printed.{ps.slug(station)}"
    r = db["orders"].update_one({"_id": order_no, key: {"$exists": False}}, {"$set": {key: when}})
    if r.modified_count == 1:                         # the order cards show "printed" once any station printed it
        db["orders"].update_one({"_id": order_no, "kitchen_printed_at": None},
                                {"$set": {"kitchen_printed_at": when, "kitchen_printed_by": f"{by} ({station})"}})
    return r.modified_count == 1


def to_print(db, branch_id: str, station: str | None = None, settings: dict | None = None) -> list:
    """Accepted orders (in the kitchen) whose ticket has not been printed yet, oldest first.
    With a station: the orders that have dishes for that station and whose station ticket is not printed yet."""
    from .orders import CONFIRMED, list_orders
    orders = list_orders(db, branch_id=branch_id, statuses=[CONFIRMED], oldest_first=True, limit=50)
    if station is None:
        return [o for o in orders if not o.get("kitchen_printed_at")]
    settings = settings or ps.get(db, branch_id)
    key = ps.slug(station)
    return [o for o in orders if not (o.get("kitchen_printed") or {}).get(key)
            and station in split_by_station(db, o, settings)]
