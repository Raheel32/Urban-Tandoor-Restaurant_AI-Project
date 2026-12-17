# The WhatsApp chatbot

Customers can order from Urban Tandoor **on WhatsApp**: menu, cart, deals, delivery, checkout, order updates, table
booking, complaints, talking to staff and voice notes. It is the **same chatbot** as the app, connected through
**Meta's official WhatsApp Cloud API**.

## How it works

```
Customer types "menu bhejo" on WhatsApp
        │
        ▼
Meta (WhatsApp Cloud API) ──── calls our address ───►  POST /whatsapp/webhook      (app/routers/whatsapp.py)
                                                        │ 1. is it really Meta? (signature, WHATSAPP_APP_SECRET)
                                                        │ 2. answer Meta "OK" at once
                                                        ▼
                                                chatbot/whatsapp_bot.py  ── uses ──►  ChatService (the app's chat)
                                                        │                              menu, cart, deals, hours ...
                                                        ▼
                                                app/whatsapp.py  ── sends ──►  graph.facebook.com  ──►  customer
```

| File | Job |
|---|---|
| `app/whatsapp.py` | Talks to Meta: checks the signature, reads Meta's messages, sends text / buttons / lists, order updates, staff replies |
| `chatbot/whatsapp_bot.py` | Translates WhatsApp ↔ the app's chat (buttons, lists, voice notes, checkout) |
| `app/routers/whatsapp.py` | The address Meta calls: `GET` (one-time check) and `POST` (every message) `/whatsapp/webhook` |
| `tests/test_whatsapp.py` | 26 tests. Meta is replaced by a fake, so tests never send real messages |

## What the customer gets

| Feature | On WhatsApp |
|---|---|
| Chat | The same AI answers, in English, Roman Urdu or Urdu script. `**bold**` becomes WhatsApp `*bold*` |
| Answer buttons | Up to 3 become WhatsApp **buttons**; 4 become a WhatsApp **list** |
| Branch | Buttons with the branch names |
| Menu | A **list of categories**, then a **list of dishes** (9 per page + "Aur dishes ➡️"). Tapping a dish adds 1. A dish with sizes or options goes to the AI, which asks |
| Upsell and deals | The same "Saath mein kuch peene ko?" and "Deal mein switch" buttons |
| Checkout | **Inside WhatsApp**: the AI asks pickup or delivery and the address, shows the order summary, and the customer taps **"Haan, place karo"** |
| Order updates | **Accepted, ready, on the way, declined/cancelled** come as WhatsApp messages (setting `WHATSAPP_ORDER_UPDATES`) |
| Track | The "Order track karein" button shows the steps ✅ 🔵 ⚪ |
| Table booking, complaints, offers off | Through the AI, exactly as in the app chat |
| Talk to staff | The bot goes quiet. Staff answer from the **Live chats** screen and the reply goes to the customer's WhatsApp as "👤 *Asif* (Urban Tandoor): …". "Nobody answered" and "back to the assistant" messages also arrive |
| Voice notes | Gemini writes them down, then the bot asks **"🎤 Aap ne kaha: "…" Sahi hai?"** with ✅ / ✏️ buttons. Nothing happens until the customer taps ✅. The recording is never saved |
| Pictures, stickers, location | "Main abhi text aur voice notes samajh sakta hoon …" |

### The WhatsApp number is the account

WhatsApp has already proved the number, so **no PIN or login** is needed:

- **The number has an app account** → that account is used: name, saved addresses, past orders, credits and offers choice.
- **No account** → a "WhatsApp guest" with that number. The name comes from the WhatsApp profile, and the AI asks once
  if the name looks wrong. Orders are still saved **to the number**, so tracking and complaints work days later, and the
  orders appear in the app if the customer later makes an account with the same number.

**First-order phone call:** the rule "call the customer before accepting their first order" still applies to WhatsApp
orders. The number is real, but the rule stays the same for every channel. Tell me if you want WhatsApp orders to skip
it.

## Rules from WhatsApp (built in)

- **The 24-hour window:** we may only send normal messages within 24 hours of the customer's last message. Order
  updates and staff replies come within minutes, so this is fine. After 24 hours nothing is sent (it is logged).
  Messages outside the window would need templates approved by Meta, which are not part of this version.
- **Every delivered message counts** for Meta's bill. The first 1,000 replies a month are free, and the free test number
  costs nothing. So the bot sends **one message per answer** where it can (text and buttons together).
- **Same message twice:** Meta re-sends a message when our answer is slow. Each message id is handled once.
- **Too many messages:** at most `WHATSAPP_MAX_PER_HOUR` (60) per number per hour. The customer is told once.

---

# Step-by-step: try it on your PC with Meta's free test number

You need: Meta's free test number (already set up ✅), your PC with the project, and **ngrok**, which gives your PC a
public https address so Meta can reach it.

### Step 1: Copy five values from Meta

Open **developers.facebook.com → My Apps → Urban Tandoor AI**.

| Value | Where |
|---|---|
| Phone number ID | **WhatsApp → API Setup**, under the "From" test number (a long number, not the phone number) |
| Access token | **WhatsApp → API Setup → Generate access token** (lasts about 24 hours; fine for testing) |
| App secret | **App settings → Basic → App secret → Show** |
| Verify token | **You invent this**, e.g. `urban-tandoor-verify-2026`. You type it in Meta in step 5 |
| Your number as a "To" recipient | **API Setup → To → Manage phone number list**, add your WhatsApp number (done if Hello World arrived) |

### Step 2: Put them in `.env`

Open `.env` in `D:\urban tandoor\urban_tandoor_mongo` and **add** these lines at the end. Don't delete your existing
lines (`MONGODB_URI`, `GEMINI_API_KEY` …):

```env
WHATSAPP_ENABLED=true
WHATSAPP_TOKEN=paste-the-access-token-here
WHATSAPP_PHONE_NUMBER_ID=paste-the-phone-number-id-here
WHATSAPP_VERIFY_TOKEN=urban-tandoor-verify-2026
WHATSAPP_APP_SECRET=paste-the-app-secret-here
```

⚠️ Never paste these values into a chat, a screenshot or GitHub. `.env` is already in `.gitignore`.

### Step 3: Start the API

```powershell
cd "D:\urban tandoor\urban_tandoor_mongo"
.venv\Scripts\activate
git pull
uvicorn app.main:app --reload
```

Leave this window open. The API is on `http://127.0.0.1:8000`.

### Step 4: Give your PC a public address with ngrok

1. Make a free account at **ngrok.com** and download ngrok for Windows (unzip `ngrok.exe` anywhere).
2. In ngrok's dashboard, copy **your authtoken**, then in a **new** PowerShell window:

   ```powershell
   cd C:\path\to\ngrok
   .\ngrok config add-authtoken YOUR-NGROK-TOKEN
   .\ngrok http 8000
   ```

3. ngrok shows a line like `Forwarding  https://ab12-cd34.ngrok-free.app -> http://localhost:8000`.
   Copy the **https** address. Leave this window open too.

### Step 5: Tell Meta the address

1. Meta → your app → **WhatsApp → Configuration** → **Webhook → Edit**.
2. **Callback URL:** your ngrok address + `/whatsapp/webhook`, e.g. `https://ab12-cd34.ngrok-free.app/whatsapp/webhook`
3. **Verify token:** exactly the words in `WHATSAPP_VERIFY_TOKEN`.
4. Click **Verify and save**. Meta calls `GET /whatsapp/webhook` and our API answers. ✅
5. Under **Webhook fields**, find **messages** and click **Subscribe**. Without this, Meta does not send messages.

### Step 6: Chat!

From your own WhatsApp, message the **test number** ("hi"). Within a few seconds the bot answers with branch buttons.
Try:

1. Tap **PECHS** → **Menu dikhao** → a category → a dish.
2. Tap **Checkout**. Answer "pickup", then tap **Haan, place karo**.
3. Open the staff app (`streamlit run staff_app.py`) → **Orders** → accept the order. "✅ … accept ho gaya" arrives on WhatsApp.
4. Type "staff se baat karni hai" → staff app → **Live chats** → reply. Your reply arrives on WhatsApp.
5. Send a voice note: "do chicken biryani chahiye" → tap ✅.

### If something doesn't work

| What you see | Fix |
|---|---|
| Meta: "The callback URL or verify token couldn't be validated" | API or ngrok window closed; or the verify token in Meta ≠ `.env` (restart the API after editing `.env`) |
| You message the test number, nothing comes back | **messages** not subscribed (step 5.5); or your number is not in the "To" list; check the API window for errors |
| API window: `401 The signature does not match` | Wrong `WHATSAPP_APP_SECRET` (App settings → Basic) |
| API window: `Meta answered 401` | The access token expired (they last about 24 hours): generate a new one, update `.env`, restart |
| API window: `Meta answered 400 … recipient not in allowed list` | The test number can only message the numbers in its "To" list |
| ngrok address changed | The free ngrok address changes each time you start it: update the Callback URL in Meta (step 5) |

## Going live later (real customers)

1. Put the API online so it runs without your PC and ngrok: **docs/RENDER.md** (Render, free plan).
2. In Meta, add the restaurant's **real number**. It can't be in use on the normal WhatsApp app at the same time.
3. Verify the business in Meta Business Manager, get the display name approved, and add a **payment method**.
4. Make a **permanent token** (Business settings → System users) instead of the 24-hour one.
5. Change `WHATSAPP_PHONE_NUMBER_ID` and `WHATSAPP_TOKEN` in `.env`. **The code doesn't change.**

## All settings

| Setting | Default | Meaning |
|---|---|---|
| `WHATSAPP_ENABLED` | `false` | `true` turns the webhook on |
| `WHATSAPP_TOKEN` | | Meta access token (secret) |
| `WHATSAPP_PHONE_NUMBER_ID` | | which WhatsApp number the bot answers as |
| `WHATSAPP_VERIFY_TOKEN` | | your own words for Meta's one-time address check |
| `WHATSAPP_APP_SECRET` | | checks that messages really come from Meta (secret) |
| `WHATSAPP_API_VERSION` | `v23.0` | Meta's API version |
| `WHATSAPP_ORDER_UPDATES` | `CONFIRMED,READY,OUT_FOR_DELIVERY,REJECTED,CANCELLED` | order changes sent on WhatsApp (`COMPLETED` left out to save messages) |
| `WHATSAPP_MAX_PER_HOUR` | `60` | messages per number per hour |

Voice notes use the Phase 8 settings (`VOICE_ENABLED`, `VOICE_MAX_SECONDS`, `VOICE_PER_HOUR`).
