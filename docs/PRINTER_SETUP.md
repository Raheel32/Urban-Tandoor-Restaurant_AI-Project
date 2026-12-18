# Printer setup, step by step

This guide connects a **thermal receipt printer** to the staff page, so kitchen tickets and bills print. It covers USB,
Bluetooth and network (Wi-Fi/LAN) printers. The printing settings themselves (paper, copies, logo, stations) are on the
staff page's **Printing** screen (docs/PRINTING.md).

## How printing works (the simple idea)

The staff page runs in **Chrome**. When a ticket must print, the page asks Chrome to print, and Chrome prints on the
**default printer of that computer**. So:

- **Any printer that Windows can print to works**: USB, Bluetooth or network.
- Each computer or tablet prints on **its own** printer. The kitchen PC prints kitchen tickets, the cashier's PC prints bills.
- Normally Chrome shows a print window each time. With one switch (`--kiosk-printing`, step 5) it prints **straight
  away**, without asking. That's what makes **auto-print** really automatic.

```
order accepted ─► kitchen screen (Chrome on the kitchen PC) ─► default printer of the kitchen PC ─► ticket
bill paid      ─► cashier's screen (Chrome on the counter PC) ─► default printer of the counter PC ─► bill
```

---

## 1. Install the printer in Windows

Do the part for your kind of printer, then go to step 2.

### A. USB printer (Black Copper, Xprinter, Epson TM-T20/T82, "POS-80" …)
1. Install the **Windows driver** first: from the CD in the box, or the maker's website (search "*your model* Windows
   driver"). Epson's is called "Advanced Printer Driver (APD)".
2. Plug in the USB cable and switch the printer on. Windows finds it in a few seconds.
3. Check: **Start → Settings → Bluetooth & devices → Printers & scanners**. Your printer is in the list.

### B. Bluetooth printer
1. Switch the printer on. Some printers need a long press on the power or FEED button before they can be paired.
2. **Settings → Bluetooth & devices → Add device → Bluetooth**, then choose the printer. If it asks for a PIN, try
   **0000** or **1234**, or check the printer's manual.
3. Install the maker's **Windows driver**. During setup, or later in **Printer properties → Ports**, choose the
   **Bluetooth COM port** (e.g. "COM5 – Standard Serial over Bluetooth link").
4. Check: the printer appears under **Printers & scanners**.

Keep a Bluetooth printer **within a few metres** of the PC and switched on, or Windows loses it. For a busy kitchen,
USB or network is more reliable.

### C. Network printer (Wi-Fi or LAN cable)
1. **Find its IP address:** switch it off, hold the **FEED** button, switch it on, and release. It prints a self-test page
   with its IP address, e.g. `192.168.1.87`. Some models print it when you press FEED twice.
2. **Give it a fixed address**, so it never changes: in your Wi-Fi router's settings, "DHCP reservation" for that
   printer. Or set a fixed IP with the maker's tool.
3. In Windows: **Printers & scanners → Add device → Add manually** ("The printer that I want isn't listed") →
   **Add a printer using an IP address or hostname** → **TCP/IP Device** → type the IP → **Next**. Choose the maker's
   driver, installed first.
4. Every PC on the same network can add the same printer this way.

## 2. Set the paper and test

1. **Printers & scanners** → your printer → **Printing preferences**.
2. **Paper size:** the roll you use, e.g. "80 × 297 mm", "Roll paper 80 mm" or "58 mm". Choose a roll / receipt size,
   not A4.
3. If there's a **margins** option, set it to the smallest (0).
4. Back on the printer's page: **Print a test page**. A test page shows Windows can print. ✅
5. **Make it the default printer:** turn **off** "Let Windows manage my default printer" (at the bottom of Printers &
   scanners), then on your printer click **Set as default**.

## 3. Match the staff page

On the staff page (a manager): **Printing** → choose the **paper width** (80 or 58 mm) → **💾 Save printing settings** →
**🖨 Test kitchen ticket**. Chrome opens its print window.

## 4. Set Chrome's print window once

The first time, the print window appears. Set it up **once**; Chrome remembers it:

1. **Destination:** your thermal printer.
2. **More settings:**
   - **Paper size:** the roll (80 or 58 mm);
   - **Margins:** **None**;
   - **Scale:** **Default** (100);
   - **Headers and footers:** **untick**. Otherwise Chrome prints the date and the web address on every ticket.
3. **Print.** The test ticket comes out. ✅

## 5. Print without the print window (auto-print)

For the kitchen and the counter, make a desktop shortcut that starts Chrome in **kiosk-printing** mode:

1. Right-click the desktop → **New → Shortcut**.
2. **Location**, all on one line:
   ```
   "C:\Program Files\Google\Chrome\Application\chrome.exe" --kiosk-printing --user-data-dir="C:\UrbanTandoorKitchen" "http://localhost:8501/?screen=kitchen&autoprint=1"
   ```
   - `--kiosk-printing`: print straight to the printer, without the window.
   - `--user-data-dir=…`: its own Chrome profile, so it works **even when normal Chrome is already open**.
   - The address: the kitchen screen with Auto-print on. Change `localhost` to the PC running the staff page if it's
     another computer, e.g. `http://192.168.1.20:8501/…`.
3. Name it **"Kitchen screen"** → **Finish**.
4. Open it **once without** the switch first, to log in and do step 4 in this profile: edit the shortcut, remove
   `--kiosk-printing`, open it, log in, print a test, close it. Then put `--kiosk-printing` back.
5. From now on, double-click **Kitchen screen**. New accepted orders print by themselves. 🎉

**The cashier's PC:** the same, with its own folder and the normal staff page:
```
"C:\Program Files\Google\Chrome\Application\chrome.exe" --kiosk-printing --user-data-dir="C:\UrbanTandoorCounter" "http://localhost:8501/"
```
Then switch on **"Print the bill by itself when it is fully paid"** on the Printing screen.

## 6. Kitchen stations (one printer per station)

Example: tandoor/BBQ items on the grill printer, drinks and desserts at the counter, everything else in the kitchen.

1. **Printing** screen → **➕ Add a station** → name **BBQ**, categories **BBQ**. Add **Counter** → **Beverages**,
   **Desserts** → **💾 Save**.
2. Each station gets **its own computer or tablet with its own printer** (steps 1–5 on each), and a shortcut whose
   address ends with its station:
   ```
   …/?screen=kitchen&autoprint=1&station=BBQ
   …/?screen=kitchen&autoprint=1&station=Counter
   …/?screen=kitchen&autoprint=1&station=Kitchen
   ```
   The Printing screen lists these links for you. Instead of the link, a screen can also choose **"🖨 This screen
   prints"** at the top of the kitchen display.
3. Each order then prints one ticket per station that has dishes in it, once each.

**One PC, two printers?** Chrome prints to the printer that profile last used. You can make two shortcuts with two
different `--user-data-dir` folders and print a test from each one to its own printer (step 4). Test this well. The
simplest reliable setup is one device per printer.

⚠️ Don't open **"All stations"** with auto-print **and** station screens at the same time: then tickets print twice.

## 7. Tablets and phones

| Device | Printing |
|---|---|
| **Windows PC / laptop / mini PC** | Everything above, fully automatic. **Recommended for the kitchen** |
| **Android tablet** | Chrome on Android always shows its print screen (no kiosk mode), so each ticket needs one tap. For a Bluetooth thermal printer, install a printer app such as **RawBT** and choose it as the printer in Chrome's print screen |
| **iPad** | Only AirPrint printers (some network thermal printers support it). Each print needs a tap |

For truly automatic kitchen printing, a cheap Windows mini PC or old laptop with the printer is the easiest.

## 8. If something goes wrong

| Problem | Fix |
|---|---|
| Ticket too small, or cut off on the right | The paper width on the **Printing** screen and in **Printing preferences** must be the same (80 or 58) |
| Date and web address printed on the ticket | Chrome's print window: **More settings → untick Headers and footers** (step 4) |
| Big empty space at the top or bottom | Chrome's print window: **Margins: None**. In the driver, choose a roll paper size (not A4) |
| The print window still appears | The shortcut is missing `--kiosk-printing`, or normal Chrome was opened instead. Use the shortcut with its own `--user-data-dir` |
| Nothing prints, no window | Wrong default printer (step 2.5), or the printer is offline. Print a Windows test page |
| Every ticket prints twice | Two screens print the same station with auto-print on. Switch it off on one, or give them different stations |
| Strange characters instead of text | Wrong driver. Install the maker's driver for your exact model |
| Bluetooth printer stops after a while | Keep it close and switched on; remove and pair it again. For the kitchen, USB or network is more reliable |
| Network printer stopped working | Its IP address changed. Give it a fixed address (step 1C.2) |
| The logo looks like a black block | Use a simple dark logo on a white background. Colours and photos print as grey dots |
