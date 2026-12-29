# Room prices (family hall, lounge, private room)

Store settings > **Room prices** (permission `charges.manage`). For each room: a name, a percent on the food, a fixed charge
or both, and its tables.

- The menu keeps its normal prices. The room's price is its own line on the bill, added by itself.
- The guest reads it before ordering: on the table screen and in the order summary. Staff see it in New order.
- The price is kept with the order. A later change counts only for new orders.
- The fixed charge is taken **once per visit**, also when a table gets two bills. After a bill is fully paid a new visit
  starts. If the same guests order again, a manager can remove the second room charge.
- Removing a room price from a bill needs the approval that a discount needs.
- Takeaway, pickup, delivery and Foodpanda orders never get it.

Code: `app/rooms.py`.
