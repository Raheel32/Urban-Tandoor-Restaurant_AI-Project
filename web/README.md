# Urban Tandoor customer app (`web/`)

The customer app, with the same design as the website (`site/`): mahogany and copper on warm linen, Playfair headings, Bricolage
Grotesque text. All colours, fonts and corners are named at the top of `src/styles.css`. Our own dish photos: `src/photos.js`.
It runs in three ways, all from the **same code**:

| How | Where |
|---|---|
| **Website / phone browser** | open the app's address |
| **Phone app** | "Add to Home screen" / **Install**: it gets an icon, opens full screen, and starts even offline (a PWA) |
| **Website widget** | one `<script>` line on any website adds the red chat bubble (`public/widget.js`) |

It talks only to the API (`/chat`, `/customer`). Every rule (prices, stock, limits, PINs) lives in the API; the app
only shows screens. See **docs/APP_API.md**.

---

## 1. Run it on your PC (Windows, step by step)

**Once:** install **Node.js 22 LTS** from https://nodejs.org (the green "LTS" button, keep the default options).
Close and reopen VS Code afterwards. Check that it worked: `node --version` should print `v22...`.

You need **two terminals**: one for the API, one for the app.

**Terminal 1: the API** (as before)
```powershell
cd "D:\urban tandoor\urban_tandoor_mongo"
.venv\Scripts\activate
uvicorn app.main:app --reload
```

**Terminal 2: the app** (click **+** in VS Code's terminal panel)
```powershell
cd "D:\urban tandoor\urban_tandoor_mongo\web"
npm install            # once, and again whenever package.json changes. Downloads React and Vite into node_modules\
if (-not (Test-Path .env)) { Copy-Item .env.example .env }   # once: tells the app where the API is (http://127.0.0.1:8000); never replaces an existing .env
npm run dev
```
Open **http://localhost:5173**. Change a file in `src\` and the page updates by itself.

> **"App shuru nahi ho saki"?** The API in terminal 1 is not running, or `.env` points somewhere else.

Try the website widget: **http://localhost:5173/demo-site.html** (a pretend restaurant site with the bubble).

### On your phone (same Wi-Fi)
1. Find your PC's address: `ipconfig` → "IPv4 Address", e.g. `192.168.1.20`.
2. Start the API so the phone can reach it: `uvicorn app.main:app --reload --host 0.0.0.0`
3. In `web\.env`: `VITE_API_URL=http://192.168.1.20:8000`
4. In the main `.env`: add the phone's view of the app to `APP_CORS_ORIGINS`:
   `APP_CORS_ORIGINS=http://localhost:5173,http://192.168.1.20:5173`, then restart uvicorn.
5. `npm run dev`, then open `http://192.168.1.20:5173` on the phone. If Windows asks about the firewall, allow
   **Private networks**.

"Install app" needs **https**, so it appears once the app is on Vercel (localhost is the one exception).

---

## 2. What is where

```
web/
  index.html            the one HTML page; React draws everything inside <div id="root">
  src/main.jsx          starts React, loads the fonts, registers the offline helper (built app only)
  src/App.jsx           picks the screen from the address (#/menu, #/checkout ...), shows the cart drawer and messages
  src/state.jsx         the app's memory: chat, cart, login, and every action (send, add, setQty, login ...)
  src/api.js            the ONLY file that calls the API (fetch); saves the chat key and login on the phone
  src/styles.css        the design: colours, spacing, every component's look
  src/components/       header, - / + stepper, dish picture, quick replies, cart bar, icons
  src/screens/          Home (welcome + chat), Menu, CartSheet, Checkout, Tracking, Login, Account
  public/               copied as-is: manifest + icons (install), sw.js (offline), widget.js, demo-site.html
```

**How a tap works** (e.g. the **+** on Chicken Biryani):
`AddOrStep` (components/ui.jsx) → `app.add("MENU001")` (state.jsx) → `api.add(sid, "MENU001")` (api.js) →
`POST /chat/{sid}/cart/add` → the API checks the price and **live stock** and answers with the whole cart →
`applyView()` copies it into memory → React redraws every screen that shows the cart (badge, bar, drawer).

**What the phone remembers** (localStorage, only on that phone):
- `ut_sid`: the chat's key, so the chat and cart survive closing the app (24 hours after the last message);
- `ut_token`: the login (30 days with "remember me").

**Screens are addresses:** `#/`, `#/menu/BBQ`, `#/checkout`, `#/order/ORD-2026-000001`, `#/login`, `#/account`.
So the phone's **Back** button works, and a tracking link can be reopened.

---

## 3. Put it on a website (the widget)

After the app is online (e.g. on Vercel), paste ONE line before `</body>` of the website:

```html
<script src="https://YOUR-APP.vercel.app/widget.js" async></script>
```

The red bubble appears bottom-right; tapping it opens the app in a panel (full screen on a phone). Buttons on the website can open
the panel at a screen, with words ready in the message box (the customer still presses send):

```html
<a href="https://YOUR-APP.vercel.app/#/menu" data-ut-open="/menu">Order online</a>
<button data-ut-open="/" data-ut-say="I'd like to book a table">Book a table</button>
```

The restaurant's own website (`site/`, see **site/README.md**) uses exactly this. The app runs in an
iframe from its own address, so the website cannot read the chat. Add the app's address to `APP_CORS_ORIGINS` in the
API's `.env`.

---

## 4. Build for hosting

```powershell
npm run build      # makes dist\ : plain files any static host can serve (Vercel does this for you)
npm run preview    # try the built version at http://localhost:4173 (offline mode and "Install" work here)
```

For `npm run preview`, also add `http://localhost:4173` to `APP_CORS_ORIGINS`.

GitHub builds the app on every pull request (`.github/workflows/tests.yml`, job **web-app**), so a broken app shows
a red cross before it is merged.
