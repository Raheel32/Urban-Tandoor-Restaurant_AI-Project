# Deals and combos

A deal is several dishes for one price, such as "Biryani Duo: 2 Chicken Biryani + 2 Soft Drink Can, Rs 1,090". Managers
make and approve deals on the staff page. Customers add them in the app or the chat. The rules are in `app/deals.py`, and
the cart (`chatbot/cart.py`) holds a deal as **one line with its parts**.

## 1. What a deal is

| Part | Example | Notes |
| --- | --- | --- |
| Fixed items | 1 x Chicken Karahi, 4 x Plain Naan | always in the deal |
| Choices (optional) | "Drink": Soft Drink Can / Mint Margarita, 1 each | the customer picks **one** option per choice |
| Price | Rs 2,199 | the deal price |
| Branches | Both, or only Gulshan-e-Iqbal | |
| Days / times / last day | Fri, Sat · 12:00-16:00 · until 2027-01-31 | all optional |
| Status | **Draft** / **Approved** / **Paused** | only **Approved** deals can be ordered |

## 2. When can a customer order it?

All of these must be true:
1. the deal is **Approved**;
2. it is offered at the cart's branch;
3. it is inside its days, times and dates;
4. **every dish in it can be ordered** at that branch (switched on, size approved);
5. there is enough **stock** for every dish, for the whole cart together.

Stock is reserved for each part when the order is placed, exactly like ordering the dishes one by one.

The six deals that came with the menu file are **Drafts**. The app and chat show them only as "planned deals", as before.
**Approving a deal is a manager's decision on the staff page**, so no deal is on offer until someone approves it.
(Family Pakistani Feast needs Plain Naan, which is not orderable yet, so it cannot be ordered even when approved.)

## 3. "Switch to the deal" (only with a yes)

When the dishes already in the cart could be a deal that costs less, the customer is **offered** the switch: the cart
drawer shows "Yeh dishes Biryani Duo mein Rs 50 sasti hain" with a **Switch** button, and the chat may offer it. The cart
changes only when the customer taps Switch or says yes. Dishes with add-ons or notes are never swapped.

## 4. Where it shows

| Place | What changes |
| --- | --- |
| App menu | a **🔥 Deals** tab first: what is inside, the price against the dishes on their own, "Rs X bachat", choices, Add |
| App cart, checkout, chat cards | the deal line with "2 x Chicken Biryani + 2 x Soft Drink Can" |
| Kitchen display and order cards | the deal with each part and its total quantity (↳ 4 × Chicken Biryani for 2 deals) |
| Bill and receipt | the deal line, with its parts underneath |
| Reports | sold as "Biryani Duo"; the Deals screen shows how many were sold in the last 30 days |

## 5. The staff screen: Deals

Needs **store.manage** (managers and admins). It shows:
- the list of deals: price, the dishes on their own, status, whether it can be ordered **at this branch now** (and why
  not), times, and sold in 30 days;
- **Approve / Pause / Back to draft**;
- the editor: name, price, description, fixed items (a table: dish + quantity), up to two choices (label, quantity,
  options), branches, days, times and last day. Save keeps the status you choose;
- **Delete**: only for a deal that was never ordered. Pause the others, so old orders and reports stay correct.

Changes are written to the Activity log (`deal.*`). Reloading the menu file (`python -m app.ingest`) adds new deals from
the file but **never overwrites** the staff page's changes.

## 6. Chat and API

- Chat tools: `get_deals` (with `can_order`), `add_deal_to_cart` (`deal_id`, `choices`), `switch_to_deal` (only after a yes).
- `GET /chat/deals?branch=` → approved deals with `includes`, `choices`, `price_pkr`, `normal_price_pkr`, `saving_pkr`,
  `can_order`, `note`, `when`.
- `POST /chat/{sid}/cart/deal` `{"deal_id", "quantity"?, "choices"?: [menu_id per choice]}`.
- `POST /chat/{sid}/cart/deal/switch` `{"deal_id"}`.
- Every cart answer's `suggestions.deal_hint` is the switch offer (or null).

Tests: `tests/test_deals.py`.
