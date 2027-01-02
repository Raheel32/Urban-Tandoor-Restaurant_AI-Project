# Roles: who sees what

One account per person, one role per account. **Admin > Staff & PINs > Add person** chooses the role;
**Roles & permissions** changes what a role may do. The defaults are in `app/staff.py` (`ROLE_DEFAULTS`).

| Role | Their work | Cannot do |
| --- | --- | --- |
| Kitchen | Kitchen screen, tickets, stock, deliveries, waste, stock count | Cancel orders, money |
| Cashier | New order, order board (also Accept), bills, payments, gift cards, riders' cash, Start Day | Chats, complaints |
| Waiter | Floor, table orders, orders ready to serve, make and print the bill | Accept online orders, take money |
| Host | Floor and table bookings | Orders, money |
| Customer Care | Live chats, complaints, suggestions, ratings, customer list, points, bookings, phone orders, first-time online orders | Bills, money, delete an account |
| Rider | Only the rider page (docs/RIDERS.md) | Everything else |
| Manager | The whole branch | Staff accounts, salaries, profit, bank account |
| Admin | Everything | – |

**Home** shows each role big buttons for its own screens. Everybody has check-in and their own schedule there.

## What Customer Care may decide alone
| May do alone | Needs a manager's PIN |
| --- | --- |
| Accept or reject an online order, cancel an accepted one (with a reason) | Money off the next order for a complaint |
| Make a phone order, take a booking | |
| Make a new PIN for a customer, after calling the number back | |

## New permissions
- `payments.take`: take money (bill payments, gift cards on a bill, riders' cash, "Transfer received"). `bills.manage` only makes and
  prints bills.
- `customers.delete`: delete a customer's account (managers).

## The upgrade
Roles are saved in the database, so the change is made **once** when the server starts: the cashier gets Accept and gives up chats and
complaints, the waiter gives up Accept and taking money, the kitchen gives up cancelling. Anything else an admin changed stays, and an
admin can give everything back.

If nobody has the Customer Care role yet, managers answer the chats and complaints.
