# Opening hours and "Close now"

When each branch takes customer orders and bookings, in Karachi time. One file holds the rule: `app/hours.py`. The chat,
the customer app, orders, bookings and the staff page all use it.

## 1. The rules

| Situation | Customers (chat and app) | Staff |
| --- | --- | --- |
| Branch open | can order and book | can order and book |
| Last `ORDER_LAST_CALL_MINUTES` (30) before closing | **no new orders** ("closing soon") | can still enter orders |
| Branch closed (outside the hours, or a closed date) | no orders; told when it opens and which branch is open | can still enter orders |
| Manager pressed **Close now** | no orders until the time chosen; the reason is shown | can still enter orders |
| Pickup "later today" | must be a time when the branch is open | — |
| Table booking | must start while open, and the table must be free again by closing time | can book outside the hours |

**Default: 24/7.** The data says both branches are open 24/7, so nothing changes until a manager sets weekly hours.

## 2. What is stored (`branch_hours`, one document per branch)

```json
{"_id": "UTG-KHI-001",
 "always_open": false,
 "week": {"mon": {"open": "12:00", "close": "02:00", "closed": false}, "...": "..."},
 "closed_dates": [{"date": "2027-03-31", "reason": "Eid"}],
 "closed_now": {"until": "2026-12-15T22:00:00+05:00", "reason": "gas issue", "by": "Asif"}}
```

A closing time earlier than the opening time means **after midnight** (12:00 to 02:00 = noon until 2 AM the next night).
A closed date closes the opening that **starts** on that date.

## 3. The staff screen: Opening hours

Needs the permission **store.manage** (managers and admins). For the branch chosen in the sidebar:

- the status right now (🟢 open, 🟡 closing soon, 🔴 closed);
- **Close now**: for 30 minutes, 1, 2 or 4 hours, or until 6 AM, with a reason customers see; **Open again now** ends it;
- weekly hours: 24/7 on/off, then opening and closing times per day, or "Closed";
- closed dates (holidays), with a reason.

While a branch is not taking customer orders, the sidebar says so on every screen. Every change goes into the Activity log
(`hours.*`).

## 4. Customers see

- App: "PECHS · band" on the branch buttons, "Band hai" in the header, and a red note in checkout with the branch that is
  open. `GET /chat/branches` returns `open`, `status_text` ("Closed for now (gas issue), opens 4:00 PM"), `hours_text`,
  `opens_at`, `closes_at`.
- Chat: `set_branch` and `get_restaurant_info` carry the live status, so the assistant tells the customer before they
  build a cart.

## 5. Setting

| Setting | Default | Meaning |
| --- | --- | --- |
| `ORDER_LAST_CALL_MINUTES` | `30` | no customer orders this many minutes before closing |

Tests: `tests/test_hours.py`.
