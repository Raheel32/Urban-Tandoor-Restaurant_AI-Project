# Printing: kitchen tickets and bills

Every accepted order can print a **kitchen ticket** on a thermal receipt printer, and the cashier can print the
**customer's bill** the same way. The layout is in `app/tickets.py`.

| Paper | Setting | Characters per line |
| --- | --- | --- |
| 80 mm (default) | `PRINT_PAPER_MM=80` | 42 |
| 58 mm (small / Bluetooth printers) | `PRINT_PAPER_MM=58` | 32 |

## 1. What is printed

**Kitchen ticket:**
- the order number, time, and pickup time / table / delivery area;
- the customer's first name;
- each dish with its size and add-ons;
- **what is inside a deal** (with the total quantity);
- the customer's notes in CAPITALS.

It has **no prices**. A ticket printed a second time says "*** REPRINT ***".

**Bill:** the same receipt as the screen, without staff-only notes, at the paper's width.

## 2. On the staff page

| Where | Button |
| --- | --- |
| Kitchen display (tablet) | **🖨 Auto-print new tickets** switch, and **🖨 Ticket** on every tile |
| Kitchen screen and order cards | **🖨 Auto-print new tickets** switch, and **🖨 Kitchen ticket** |
| Bills | **🖨 Print bill** |

**Auto-print** prints each accepted order **once**, even when two screens are open: the database marks the order as printed
(`kitchen_printed_at`) and only one screen wins. When you switch it on, orders already cooking that were never printed
are printed too. The tablet link can switch it on by itself: `http://<pc>:8501/?screen=kitchen&autoprint=1`.

## 3. Setting up the printer (Windows)

1. Connect the thermal printer (USB, or pair it by Bluetooth) and install its **Windows driver** from the box or the
   maker's website. Print a Windows test page.
2. Make it the **default printer** (Settings > Bluetooth & devices > Printers > the printer > Set as default).
3. In the printer's preferences, choose the paper size (80 mm or 58 mm roll) and set margins to 0 if offered.
4. Set `PRINT_PAPER_MM` in `.env` to match, and restart the staff page.

**Without a print window (recommended for the kitchen PC).** Chrome normally shows a print dialog every time. Start Chrome
with the kiosk-printing switch and it prints straight to the default printer:

```
"C:\Program Files\Google\Chrome\Application\chrome.exe" --kiosk-printing "http://localhost:8501/?screen=kitchen&autoprint=1"
```

Put that line in a desktop shortcut (right-click > New > Shortcut) on the kitchen computer. Use a separate shortcut for
the cashier's PC if it should print bills without the dialog too.

Printing straight from the browser over Bluetooth works only with some printers, so it is not used. Pair the printer with
Windows instead, as in step 1.

## 4. Tests

`tests/test_printing.py` covers the ticket and the bill at both widths, the print page, printing each ticket once, and the
buttons. The layout was checked by rendering both widths as PDF in Chromium. The tablet was checked in a real browser:
auto-print called the browser's print once, with the ticket on the page.
