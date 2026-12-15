# Delivery areas, fees and times

The customer names their area. The system then works out which branch delivers there, the delivery fee, the minimum order,
whether delivery is free, and about how long it takes. One file holds the rule: `app/delivery.py`. The chat, the customer
app, the staff page and the order service all ask that same file, so the fee can never disagree between them.

```
"House 7, Block 13-D, Gulshan-e-Iqbal"  ──►  quote()  ──►  area Gulshan-e-Iqbal · Gulshan-e-Iqbal branch
                                                            fee Rs 100 · minimum Rs 800 · free from Rs 2,500 · ~30 min
```

## 1. What the customer sees

| Where | What happens |
| --- | --- |
| App checkout | An **Area** list (grouped by branch). Under it: the fee, the time, "Rs X aur → free delivery", or the minimum order. |
| App, wrong branch | "NIPA mein delivery Gulshan-e-Iqbal branch se hoti hai" + a button that moves the cart there (prices and stock checked again). |
| Chat | The bot asks the area, calls `check_delivery`, and says the fee and time. It never moves the cart without a "yes". |
| Summary, bill, receipt | A separate **Delivery** line (or "Free"), the area, and the delivery time on the tracking screen. |
| Unknown area | "Sorry, we don't deliver to … yet" + the list of areas; pickup is offered. |

## 2. One area = one row in `delivery_zones`

| Field | Example | Meaning |
| --- | --- | --- |
| `area` | `Gulshan-e-Iqbal` | the name customers see |
| `aliases` | `gulshan, gulshan iqbal` | other spellings people type (each spelling belongs to ONE area) |
| `branch_id` | `UTG-KHI-002` | the branch that delivers there |
| `fee_pkr` | `100` | delivery fee |
| `min_order_pkr` | `800` | smallest order total for delivery |
| `free_above_pkr` | `2500` | from this total delivery is free (empty = never free) |
| `eta_minutes` | `30` | about how long the ride takes |
| `active` | `true` | false = paused (rain, no riders) |

**How the area is found.** If the customer picked it (app list or chat), that one is used. Otherwise the words of the address
(and landmark) are compared with every spelling, as whole words. The **longest** match wins, so "Gulistan-e-Jauhar" finds
*Gulistan-e-Johar*, not *Gulshan*.

## 3. The sample areas

The first time the API or staff page starts, 18 **sample** Karachi areas are added (9 per branch), with fees from Rs 100 to
Rs 250 and free delivery from Rs 2,500. The staff screen marks them "sample - please check". **They are not real prices:**
change each one, or delete the ones you don't deliver to. Deleting them all never brings them back.

Turn the samples off before the first start with `DELIVERY_SAMPLE_ZONES=false`.

## 4. The staff screen: Delivery areas

Needs the permission **store.manage** (managers and admins have it). For the branch chosen in the sidebar:

- the table of areas, and a form to change one (fee, minimum, minutes, free delivery, other spellings) and **Save**;
- **Pause delivery here** / **Deliver here again**;
- **Add an area**;
- **Check an address**: type any address to see which area, branch and fee it gets;
- **Import / export CSV** (opens in Excel). Columns: `Branch, Area, Fee, Minimum order, Free above, Minutes, Other spellings, Active`.

Every change is written to the Activity log (`delivery.*`).

## 5. Settings (.env)

| Setting | Default | Meaning |
| --- | --- | --- |
| `DELIVERY_FREE_ABOVE_PKR` | `2500` | free delivery from this total, for the sample areas and new areas (empty = never free) |
| `DELIVERY_SAMPLE_ZONES` | `true` | add the sample areas once |
| `DELIVERY_FEE_PKR` / `MIN_DELIVERY_ORDER_PKR` | empty | used only by a branch that has **no** areas (the old way) |

## 6. API

- `GET /chat/delivery/areas` → `{"enabled", "free_above_pkr", "areas": [{zone_id, area, branch_id, branch_name, fee_pkr, min_order_pkr, free_above_pkr, eta_minutes, active}]}`
- `POST /chat/{sid}/checkout/review` takes `"area"` (a `zone_id` or name).
- `POST /chat/{sid}/cart/branch` with `{"branch": "...", "move": true}` moves a cart that has dishes.

## 7. Tests

`tests/test_delivery.py`: spellings, unknown area, fee / minimum / free delivery, the wrong branch, paused areas, staff
changes and CSV import, moving the cart, the chat tool, the app API, saved addresses, and the staff screen.
