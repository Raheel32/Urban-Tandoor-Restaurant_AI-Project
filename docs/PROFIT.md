# Profit

**Where:** staff dashboard > Reports > Profit. **Who:** only admins at first (`profit.view`).

`sales without tax - ingredients used - wasted food - salaries - expenses = what is left`

| Part | Comes from |
|---|---|
| Sales | Payments of paid bills, after refunds |
| Ingredients used | Recipes of completed orders |
| Salaries | Salaries **written down as paid** for this month |
| Expenses | Money > Expenses |

The yellow box lists what is **not** counted yet, for example a dish without a recipe or no rent. While something is there, the
real profit is lower. This is a guide for the owner, not a tax account.

Code: `app/profit.py`.
