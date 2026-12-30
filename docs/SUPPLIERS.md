# Supplier payments

**Where:** staff dashboard > Stock > Supplier payments. **Who:** managers and admins (`suppliers.pay`). Every branch has its own list.

1. Book every delivery in **Stock > Purchasing** and choose the supplier. Its value is added to what you owe.
2. Press **Details** at a supplier and type the **days to pay**. 0 means cash on delivery. The days count for both branches.
3. You paid? Press **Write down a payment**. The oldest delivery is paid first.

| Button | When |
|---|---|
| Payment | You paid the supplier. From the drawer needs a manager and makes a cash out in Day close |
| Owed less | You returned something, got a discount, or paid it before you used this app |
| Owed more | An old debt from before the app, or transport the supplier adds |

* A mistake is cancelled with a reason, never deleted.
* Do not write supplier payments under Expenses: ingredients already count in the profit when they are cooked.
* The app does not send money.

Code: `app/suppliers.py`.
