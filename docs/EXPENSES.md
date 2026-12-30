# Expenses

**Where:** staff dashboard > Money > Expenses. **Who:** managers and admins (`expenses.manage`).

1. Press **New expense**. Choose what it was for, type the amount and how it was paid.
2. Tick **This comes every month** for rent and similar. Next month the screen reminds you.
3. A mistake? Press **Cancel** and write why. Nothing is deleted.

| Paid from | What the app does |
|---|---|
| Cash drawer | Writes a cash out in today's day close by itself, with a manager's approval |
| Bank, Owner paid | Only writes it down |

**Do not write these here**, or they count twice: ingredients (Stock > Purchasing) and salaries (Admin > Salaries).

Code: `app/expenses.py`, screen `staff/src/screens/books.tsx`.
