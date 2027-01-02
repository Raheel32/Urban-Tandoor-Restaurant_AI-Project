# Printing: kitchen tickets and bills

Every accepted order can print a **kitchen ticket** on a thermal receipt printer, and the cashier can print the
**customer's bill** the same way. The layout is in `app/tickets.py`. The settings are **per branch**, on the staff page's
**Printing** screen (`app/print_settings.py`, permission `printing.manage`, managers and admins). How to connect a USB,
Bluetooth or network printer: **docs/PRINTER_SETUP.md**.

| Paper | Characters per line |
| --- | --- |
| 80 mm (default) | 42 |
| 58 mm (small / Bluetooth printers) | 32 |

`PRINT_PAPER_MM` in `.env` is only the starting value. The Printing screen overrides it for each branch.

## The Printing screen

| Setting | What it does |
| --- | --- |
| Paper width | 80 or 58 mm |
| Kitchen tickets per order | 1–3 copies (per station), e.g. one for the cook and one for packing |
| Bills per payment | 1 or 2 (customer and shop copy) |
| Kitchen screens auto-print new orders | On from the start. Every kitchen screen prints each new order once; a screen can still switch it off |
| Known customers go straight to the kitchen | No "Accept" for guests at a table and for numbers with a finished order before (docs/ORDERS.md) |
| Print the bill by itself when it is fully paid | On the cashier's screen, right after the last payment |
| Restaurant name, phone, address, NTN, thank-you line | The top and bottom of the customer's bill |
| Logo | A PNG or JPG. It is made black and white and small (384 dots wide), and prints at the top of the bill |
| Kitchen stations | Send menu categories to their own printer, e.g. **BBQ** → BBQ, **Counter** → Beverages + Desserts. Everything else prints at **Kitchen** |
| Test kitchen ticket / Test bill | Prints a sample with the saved settings |

### Stations
With stations, one order prints **one ticket per station**, each with only its dishes. A deal's dishes go to their own
stations ("Biryani Duo (part)" in the kitchen and at the counter). Each station's screen chooses **"This screen prints"**
(or uses `&station=BBQ` in its link) and prints only its own tickets, once each. Use **All stations** for a single
screen that prints everything.

## 1. What is printed

**Kitchen ticket:**
- the order number, time, and pickup time / table / delivery area;
- the customer's name (never the phone number);
- each dish with its size and add-ons;
- **what is inside a deal** (with the total quantity);
- the customer's notes in CAPITALS.

It has **no prices**. A ticket printed a second time says "*** REPRINT ***".

**Bill:** the same receipt as the screen, without staff-only notes, at the paper's width, with the branch's name, address,
phone, NTN, thank-you line and logo.

## 2. On the staff page

| Where | Button |
| --- | --- |
| Kitchen display (tablet) | **🖨 Auto-print new tickets** switch, and **🖨 Ticket** on every tile |
| Kitchen screen and order cards | **🖨 Auto-print new tickets** switch, and **🖨 Kitchen ticket** |
| Bills | **🖨 Print bill** |

**Auto-print** prints each accepted order **once**, even when two screens are open: the database marks the order as printed
(`kitchen_printed_at`) and only one screen wins. When you switch it on, orders already cooking that were never printed
are printed too. The tablet link can switch it on by itself: `http://<pc>:8501/?screen=kitchen&autoprint=1`.

## 3. Setting up the printer

See **docs/PRINTER_SETUP.md**: USB, Bluetooth and network (Wi-Fi/LAN) printers, printing without the print window
(Chrome `--kiosk-printing`), one printer per station, and fixes for common problems.

## 4. Tests

`tests/test_printing.py` covers the ticket and the bill at both widths, the print page, printing each ticket once, and the
buttons. `tests/test_print_settings.py` covers the settings, the logo, stations (and deals split between them), copies,
the bill text, each station printing once, the Printing screen and the bill printing by itself. The layout was checked by rendering both widths as PDF in Chromium. The tablet was checked in a real browser:
auto-print called the browser's print once, with the ticket on the page.

## Menu QR on the bill

Printing > On the bill > **Menu QR on paid bills**: a code that opens your ordering app. It prints only on paid bills, never next
to the payment QR, so guests cannot scan the wrong one. It needs `CUSTOMER_APP_URL`.
