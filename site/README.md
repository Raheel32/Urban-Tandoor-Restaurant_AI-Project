# Urban Tandoor website (`site/`)

The restaurant's public website: **Home, Menu, Deals, Branches, Track order, About, Contact**, with the AI chat bubble on every
page. It is the shop window; the customer app (`web/`) is the counter.

```
 the website (site/)                     the customer app (web/)                the API (FastAPI)
 ───────────────────                     ──────────────────────                 ─────────────────
 reads menu, deals, branches  ────────────────────────────────────────────────▶ GET /chat/menu ...
 books a table, tracks an order ──────────────────────────────────────────────▶ /site/tables, bookings, track
 "Order online", "+ Add to order",
 the red bubble  ──── opens ───▶  the chat in a panel (widget.js)  ─────────────▶ POST /chat/...
                                  menu, cart, checkout, tracking                  (prices, stock, orders)
```

- Prices, deals, opening hours and "sold out" come live from your database, so you never update them in two places.
- **Ordering happens in the customer app**, inside the panel. **+ Add to order** opens it with the dish already in the cart.
- **Booking a table** (Branches page) is a real form: it offers only times with a free table, and the booking appears on
  the staff app's **Reservations** screen.
- **Track order** asks for the order number **and** the phone number it was placed with. It shows the steps, dishes and
  total for 2 days, never a name or address. Wrong tries are limited, so nobody can guess orders.

---

## 1. Run it on your PC (Windows, step by step)

You need **three terminals** in VS Code (click **+** in the terminal panel for each).

**Once:** in the main `.env` (the API's), make sure the website's address is allowed to call the API. Add
`http://localhost:5174` at the end of the line (bare values, commas, no spaces):
```
APP_CORS_ORIGINS=http://localhost:5173,http://127.0.0.1:5173,http://localhost:5174
```

**Terminal 1: the API**
```powershell
cd "D:\urban tandoor\urban_tandoor_mongo"
.venv\Scripts\activate
uvicorn app.main:app --reload
```

**Terminal 2: the customer app** (the chat bubble opens it)
```powershell
cd "D:\urban tandoor\urban_tandoor_mongo\web"
npm run dev
```

**Terminal 3: the website**
```powershell
cd "D:\urban tandoor\urban_tandoor_mongo\site"
npm install              # once, and again whenever package.json changes
if (-not (Test-Path .env)) { Copy-Item .env.example .env }   # once; never replaces an existing .env
npm run dev
```
Open **http://localhost:5174**. Change a file in `src\` and the page updates by itself.

> **The menu says "We couldn't load the menu"?** Terminal 1 isn't running, or `APP_CORS_ORIGINS` doesn't have
> `http://localhost:5174` (restart uvicorn after changing `.env`).
> **No red bubble?** Terminal 2 isn't running.

---

## 2. Change the words

All the website's own text is in **`src/content.js`**: the headline, the steps, the About story, the contact text.
Open it, change the words between the quotes, save. Nothing else needs to change.

✏️ **The About story is a starting point.** Replace it with the restaurant's real story before you publish, and
don't publish facts that aren't true (a year, an award) unless they are.

The menu, prices, deals, branches and opening hours are **not** in this file: change them in the staff app
(Deals, Opening hours) or the database, and the website shows them by itself.

**Photos.** `site/public/dishes/` holds our own dish photos and the `photos` list in `src/content.js` says which dish uses
which file. To add one: save it as `.webp` or `.jpg` (about 1000 px wide), put it in that folder and add a line with the
dish's exact name in small letters. A dish without one shows its picture from the database, or a drawing.

Optional settings in `site\.env`:

| Setting | What it does |
|---|---|
| `VITE_API_URL` | the API's address (menu, deals, branches) |
| `VITE_APP_URL` | the customer app's address (the bubble, Order, Book) |
| `VITE_WHATSAPP_NUMBER` | digits with country code, e.g. `923001234567`. Shows the WhatsApp buttons and the contact box sends to WhatsApp. Empty = hidden |

These are **not secrets**: everything starting with `VITE_` is visible in the browser. Never put a password or
token in `site\.env`.

The phone number on Branches and Contact comes from `RESTAURANT_PHONE` in the main `.env` (empty = hidden).

---

## 3. What is where

```
site/
  index.html              the Home page            ┐ each page is a real HTML file, so Google can find it
  menu/index.html         /menu/                   │ and each has its own title and description
  deals/ locations/ track/ about/ contact/         │
  404.html                "page not found"         ┘
  src/pages/*.jsx         what each page draws (index.jsx = Home)
  src/ui.jsx              shared pieces: header, footer, chat buttons, dish / deal / branch cards
  src/content.js          ✏️ the words
  src/api.js              the ONLY file that calls the API (and keeps answers for 5 minutes)
  src/config.js           reads site/.env
  src/styles.css          the design: colours in :root at the top, the phone and tablet layout at the bottom
  public/                 copied as-is: favicon, robots.txt, dishes/ (the photos)
  vercel.json, netlify.toml   hosting settings
```

**How a button opens the chat.** Every Order / Book / Get this deal button is a normal link with two extra
attributes:
```html
<a href="https://your-app/#/" data-ut-open="/" data-ut-say="I'd like to book a table">Book a table</a>
```
The customer app's `widget.js` (loaded on every page) sees the click, opens the panel at that screen and fills the
message box. If `widget.js` can't load, the link still works: it opens the app in the tab.

**Free server waking up.** On Render's free plan the API sleeps when nobody uses it. The first visitor waits up to a
minute; the page says "Waking up the kitchen…" instead of looking broken.

---

## 4. Put it online (free)

You put **two** things on Vercel (or Netlify): the customer app and the website. The API stays on Render.
Do them in this order, because each needs the address of the one before.

### A. The customer app (`web/`) on Vercel
1. Go to **https://vercel.com** → **Sign up** → **Continue with GitHub**.
2. **Add New… → Project** → pick **Urban-Tandoor-Restaurant_AI-Project** → **Import**.
3. **Project Name:** `urban-tandoor-app`. **Root Directory:** click **Edit** → choose **`web`** → Continue.
   Vercel sees "Vite" by itself (Build command `npm run build`, output `dist`).
4. **Environment Variables:** add `VITE_API_URL` = your Render API address, e.g.
   `https://urban-tandoor-api.onrender.com` (your real address from the Render dashboard, no `/` at the end).
5. **Deploy**. When it's done, copy the address, e.g. `https://urban-tandoor-app.vercel.app`.

### B. The website (`site/`) on Vercel
1. **Add New… → Project** → the same repository → **Import**.
2. **Project Name:** `urban-tandoor`. **Root Directory:** **`site`**.
3. **Environment Variables:**
   - `VITE_API_URL` = the Render API address (same as above)
   - `VITE_APP_URL` = the app's address from step A, e.g. `https://urban-tandoor-app.vercel.app`
   - `VITE_WHATSAPP_NUMBER` = optional, digits only
4. **Deploy**. Copy the address, e.g. `https://urban-tandoor.vercel.app`.

### C. Let both addresses call the API (Render)
1. Render dashboard → your API service → **Environment**.
2. Edit `APP_CORS_ORIGINS` (add it if it isn't there). Put both Vercel addresses, comma-separated, **no `/` at the
   end, no spaces, no notes after them**:
   ```
   https://urban-tandoor-app.vercel.app,https://urban-tandoor.vercel.app
   ```
3. **Save, rebuild, and deploy**. Wait until the log says the service is live.

### D. Check it
1. Open the website. The menu, deals and branches appear (the first time can take a minute while Render wakes up).
2. Click **Book a table**: the panel opens with *I'd like to book a table* in the box.
3. Click **Order online**: the panel shows the menu.

Every time you merge to `main`, Vercel rebuilds both by itself. Pull requests get their own preview address.

### Netlify instead of Vercel
Same idea: **Add new site → Import from Git** → pick the repository. **Base directory:** `site` (for the app:
`web`). Build command `npm run build`, publish directory `dist` (`site/netlify.toml` fills these in). Add the same
environment variables under **Site configuration → Environment variables**, then **Deploy**. Add the Netlify
addresses to `APP_CORS_ORIGINS` as in step C.

### Your own domain (later, optional)
Vercel → the website project → **Settings → Domains** → add e.g. `urbantandoor.pk` and follow the DNS steps it
shows. Then add `https://urbantandoor.pk` to `APP_CORS_ORIGINS` too.

---

## 5. Build check

```powershell
npm run build      # makes dist\ : the finished website (Vercel/Netlify do this for you)
npm run preview    # try the finished version at http://localhost:4174
```
GitHub builds the website on every pull request (`.github/workflows/tests.yml`, job **website**), so a broken
site shows a red cross before it is merged.
