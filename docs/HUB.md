# The QR stand and the hub page

One QR code on the counter. Guests scan it with their phone camera and a page opens, without downloading an app.

```
QR stand ──scan──► #/hub/<code> ──► stamp card · menu and order · book a table · Wi-Fi · suggestion box · Google review · Instagram
```

## Set it up (once per branch)
1. Staff dashboard → choose the branch → **Store settings → QR stand** (permission `store.manage`).
2. Switch the guest Wi-Fi on and type its name and password. Add your Instagram name and Google review link if you have them.
3. **Save**, then **Print the stand** (A5 for a stand, A6 for a small one).

The big code never changes. Print again only when the Wi-Fi changes, because the paper has a small Wi-Fi code too: a phone that
scans that one joins the network by itself. A web page can't do that, so the page shows the password with a copy button.

## Rules
- **Wi-Fi:** the password is only on the page of a scanned stand, never on `#/hub`. Use a **guest network**, not the one with
  the till and printers: a guest can pass the password on.
- **Google review:** every guest sees the same link. Never give a reward for a review and never ask only happy guests. Google
  forbids both ([policy](https://support.google.com/contributionpolicy/answer/7400114)).
- The link starts with `CUSTOMER_APP_URL`. If the app moves to another address, change that and print again.

## Suggestion box
Guests write without a login or a name. If they want an answer they can type a number. Staff read them in **Customers →
Suggestions** (permission `complaints.manage`) and press **Done**. Suggestions written without a stand are shown at every branch.
A problem with an order is not a suggestion: the order's own page has "Masla report karein" ([COMPLAINTS.md](COMPLAINTS.md)).

## Where it is in the code
`app/hub.py`, `app/suggestions.py`, `app/routers/club.py`, `web/src/screens/Hub.jsx` and `Suggest.jsx`,
`staff/src/screens/stand.tsx`, `Suggestions` in `staff/src/screens/customers.tsx`, `tests/test_club.py`.
Data: `hub` (one per branch), `suggestions`.
