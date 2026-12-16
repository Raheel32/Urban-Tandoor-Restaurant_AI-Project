# Complaints

Customers report a problem with an order from the app or the chat. Staff follow it until it is resolved. A manager may
give a discount on the customer's **next** order, called a "complaint credit". The rules are in `app/complaints.py`.

```
customer ──► CMP-2026-000042  Received ──(staff note)──► Being looked at ──(resolve + message)──► Resolved
                                                                                     └─ credit Rs 300 (manager) ─► next bill
```

## 1. The customer

- **App:** on the order's tracking screen, **Masla report karein**. Pick what went wrong (late, wrong item, something
  missing, food quality, rider / staff behaviour, something else) and write a few words. The same screen later shows the
  status, the restaurant's answer and any credit ("Agle order par Rs 300 ki chhoot, 15 Jan tak").
- **Chat:** the assistant says sorry, asks what went wrong and records it (tool `report_problem`). **It never promises a
  refund, discount or free food**; a manager decides. If the customer wants a person, it calls staff (Live chats).
- Only the customer's **own** orders (placed in their chat or their account), up to `COMPLAINT_DAYS` (7) after the order,
  and one open complaint per order.

## 2. The staff page: Complaints

Needs **complaints.manage** (cashiers and managers by default). It shows:
- open complaints first, oldest first, with how long they have waited, and the order's dishes;
- **notes** for staff only. The first note moves it to "Being looked at";
- **Resolve**: a message the customer sees, and optionally a **credit on the next order** (up to
  `COMPLAINT_MAX_CREDIT_PKR`, 2,000). A credit needs **discounts.approve**: a manager is logged in, or types their username
  and PIN on the form;
- the last 7 days as a chart by type.

A new complaint plays a soft alert and shows a pop-up on the staff page. Every step is in the Activity log
(`complaint.*`).

## 3. The credit on the next bill

The credit is kept for the customer's **phone number** (`customer_credits`) for `COMPLAINT_CREDIT_DAYS` (30). When that
customer's next bill is made, the **Bills** screen shows "🎁 This customer has a complaint credit: PKR 300". One tap
makes it the bill's discount, reason "Complaint CMP-…", approved by the manager who resolved it. It can be used **once**.
At most the food total is discounted, and a bill that already has another discount must have that removed first.

## 4. Settings (.env)

| Setting | Default | Meaning |
| --- | --- | --- |
| `COMPLAINT_DAYS` | `7` | how long after an order a complaint can be made |
| `COMPLAINT_CREDIT_DAYS` | `30` | a credit is valid this long |
| `COMPLAINT_MAX_CREDIT_PKR` | `2000` | the largest credit a manager can give |

## 5. API

- `POST /chat/{sid}/orders/{order_no}/complaint` `{"kind", "text"}` → the order view, with `complaint`.
- `GET /chat/{sid}/orders/{order_no}` includes `complaint` (`complaint_no`, `status`, `status_label`, `kind`, `text`,
  `answer`, `credit_pkr`, `credit_until`) and `complaint_kinds`.

Tests: `tests/test_complaints.py`.
