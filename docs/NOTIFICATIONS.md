# Messages on the customer's phone

On the order screen of the ordering app the customer presses **Order ki khabar is phone par bhejein** and allows notifications.
Then the phone shows a message when the order is accepted, ready, on the way, refused or cancelled, also when the app is closed.

| Phone | Works? |
|---|---|
| Android (Chrome, Edge, Firefox, Samsung) | Yes |
| Computer | Yes, while the browser runs |
| iPhone | Only after Share > **Add to Home Screen**, and opened from there (Apple's rule) |

* Free. No account and no key to set up: the app makes its own key pair once and keeps it in the database (`push_keys`).
* The message has the order number and one sentence. No name, address or price.
* It is for one order and is forgotten after two days.
* Set `CUSTOMER_APP_URL` on the server to the address of the ordering app (https).

Code: `app/push.py`, `web/public/sw.js`, `web/src/components/PhoneNews.jsx`.
