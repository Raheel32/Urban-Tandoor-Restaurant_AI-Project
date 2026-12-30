# The staff dashboard (React)

Run it and put it online: [staff/README.md](../staff/README.md). This page explains how it works.

## Who does what

| Part | Job |
|---|---|
| `staff/src/screens/*.tsx` | draws a screen and sends what a button should do |
| `app/routers/dash.py` | the addresses. Checks every request: logged in? this branch? this role? day started? |
| `app/dashboard/screens.py` | what a screen shows: one function per screen |
| `app/dashboard/actions.py` | what a button does: one function per button |
| `app/orders.py`, `app/bills.py` ... | the rules. The Streamlit staff app, the chatbot and the customer app use the same ones |

Hiding a button in the browser is only for convenience. The check that counts is in `dash.py`, because anybody can send a
request without the app.

```
 GET  /dash                              who am I, my branches and permissions
 POST /dash/{branch}/pulse               every 8 seconds: the top bar, small numbers in the menu, new things to ring for
 GET  /dash/{branch}/screen/{name}       for example  /dash/UTG-KHI-001/screen/kitchen
 POST /dash/{branch}/do/{name}           for example  /dash/UTG-KHI-001/do/order.status  {"order_no": "...", "status": "READY"}
```

## Add a screen

1. `app/dashboard/screens.py`: write a function that returns a dict, and add it to `SCREENS` with its permission.
2. `staff/src/screens/...`: write the component.
   ```tsx
   export function Hello() {
     const screen = useScreen("hello", {}, 10);                    // asks again every 10 seconds
     return <Loaded of={screen}>{(d) => <Page sub="Hello from the kitchen"><p>{d.text}</p></Page>}</Loaded>;
   }
   ```
3. `staff/src/nav.ts`: add it to a group; it becomes a tab of that page. `staff/src/app.tsx`: add it to `SCREEN`.
   The heading and the tabs are drawn for you. `<Page actions={...}>` puts buttons at the top right.

## Add a button

1. `app/dashboard/actions.py`: write a function that calls the rules, and add it to `ACTIONS` with its permission. If it gets
   an order or bill number, check the branch first with `_order(c)` or `_bill(c)`.
2. On the screen: `const { act, busy } = useAct();` and `onClick={() => act("hello.say", { text })}`. `act` shows the answer,
   prints if there is something to print, and refreshes the screen.

`tests/test_dash.py` checks that every name the React app uses exists in Python.

## The layout

- **Menu:** one line per group. A line opens the first screen of its group; the other screens are the **tabs** under the heading.
- **Home:** sales today (against the same weekday last week, up to this time), this week next to last week, *Waiting for you*
  with a button per line, how people ordered, best sellers and low stock. Sales are shown only to roles with `bills.manage` or
  `reports.view`; the chart needs `reports.view`. Home counts completed orders; Reports counts the money that was really paid.
- **Order board** (Orders): New → Cooking → Ready → Out for delivery. Each role sees only its own columns: New `orders.accept`,
  Cooking `kitchen.update`, Ready and Out for delivery `orders.handover`. The order number opens everything about that order.
  The old addresses `#/new-orders`, `#/kitchen` and `#/handover` open the board.
- **Printing from the board:** kitchen accounts follow the branch's auto-print setting. Accounts that can also accept orders
  (managers, admins) print there only after they switch it on under **Printing** on that computer, so they do not take tickets
  away from the kitchen's printer. The kitchen screen for the tablet works as before.

## The look

All colours, sizes and corners have a name at the top of `staff/src/styles.css`. The parts every screen uses (`Button`, `Card`,
`Pill`, `Table`, `Dialog`, `Tabs` ...) are in `staff/src/ui.tsx`; icons in `staff/src/icons.tsx`.

| Width | What changes |
|---|---|
| over 1000 px | menu on the left, wide tables, all columns of the order board side by side |
| 768 to 1000 px | narrow menu with small icons, each table row becomes a card, one column of the order board at a time |
| up to 767 px | a bar at the bottom with the role's most used screens and **More**; one column |

## Where to find it

| Feature | Where |
|---|---|
| Find an order of any day at this branch | **Find an order** in the top bar: the last digits of the number, a name or a phone number |
| Quick cash buttons | Bills → Cash |
| Tip, or pay only a part of the bill | Bills → *Add a tip, or pay only a part* |
| Count by notes | Day close → *Count by notes*. The notes are kept under Past days |
| Create a deal from a pairing | Reports → Pairings → *Create deal*. It starts as a Draft: approve it under Deals |
| Up or down, sales by order type | Reports → All reports → Sales by day. Compared with the same number of days just before |
| What a customer spent, points, addresses, last orders | Customer list |
| Prices, dishes on and off | Store settings → Menu ([MENU.md](MENU.md)) |
| Table PINs, QR cards to print, guests who call the waiter | Front of house → Floor, tap a table ([QR_TABLES.md](QR_TABLES.md)) |
| The QR stand for the counter, guest Wi-Fi, Instagram and Google review link | Store settings → QR stand ([HUB.md](HUB.md)) |
| The suggestion box | Customers → Suggestions ([HUB.md](HUB.md)) |
| Scan a guest's stamp card | Money → Bills → Scan stamp card ([STAMP_CARD.md](STAMP_CARD.md)) |
| Refer a friend, the wheel | Customers → Loyalty ([STAMP_CARD.md](STAMP_CARD.md)) |
| Branches: address, tables | Admin → Branches. Only admins (`branches.manage`) |
| Your last AI questions, Helpful / Not helpful | Ask AI. Kept 30 days, only you see your own; a vote goes to the Activity log |

A **new branch** is not made here: it also needs menu prices, stock, delivery areas and staff, so it starts in the data files.

## Good to know

- **Blind counts:** Day close hides the cash sales and the expected amount until a count is sent. The stock count never sends
  the expected amounts to the person who counts.
- **Logged out by itself** after `STAFF_IDLE_MINUTES` without use (the kitchen display: `STAFF_TABLET_IDLE_MINUTES`), and after
  `STAFF_TOKEN_HOURS` in any case.
- **The first admin** is still created in the Streamlit staff app.

## New order and Payment QR

Staff can enter orders themselves: [STAFF_ORDERS.md](STAFF_ORDERS.md). The payment QR: [RAAST.md](RAAST.md).

Also: [ATTENDANCE.md](ATTENDANCE.md), [FOODPANDA.md](FOODPANDA.md), extra charges in [BILLING.md](BILLING.md), labels and banners in [MENU.md](MENU.md).
