# Urban Tandoor staff dashboard (`staff/`)

The staff's app in React + TypeScript: orders, kitchen, floor, bills, stock, customers, reports and settings, in the design of
`assets/stitch_urban_tandoor_web_redesign`. How it is built and how to add a screen: [docs/STAFF_DASHBOARD.md](../docs/STAFF_DASHBOARD.md).

```
 staff/ (React, in the browser)  ──  /auth/login, /dash/...  ──▶  the API (FastAPI)  ──▶  MongoDB Atlas
 draws the screens                                               checks login, role, branch and every rule
```

The Streamlit staff app (`staff_app.py`) keeps working. Both use the same accounts, the same rules and the same data, so
some people can use the new one while others still use the old one.

---

## 1. Run it on your PC (Windows)

You need Node.js (you already have it for `web/` and `site/`) and **two terminals** in VS Code.

**Once:** in the main `.env` (the API's), add `http://localhost:5175` to the end of this line (commas, no spaces):
```
APP_CORS_ORIGINS=http://localhost:5173,http://127.0.0.1:5173,http://localhost:5174,http://localhost:5175
```

**Terminal 1: the API**
```powershell
cd "D:\urban tandoor\urban_tandoor_mongo"
.\.venv\Scripts\Activate.ps1
uvicorn app.main:app --reload
```

**Terminal 2: the dashboard**
```powershell
cd "D:\urban tandoor\urban_tandoor_mongo\staff"
npm install              # once, and again whenever package.json changes
npm run dev
```
Open **http://localhost:5175** and log in with the same username and PIN as in the Streamlit staff app.

| You see | What it means |
|---|---|
| "No connection to the server" | Terminal 1 is not running, or `APP_CORS_ORIGINS` has no `http://localhost:5175` (restart uvicorn after changing `.env`) |
| "Log in first" or a login that does not work | There is no staff account yet: open the Streamlit staff app once and create the first admin |
| "Start the day" and nothing else | You are a cashier and the day is not started. Count the drawer and start it |

## 2. Put it online (Vercel)

1. **vercel.com > Add New > Project**, choose the GitHub repo.
2. **Root Directory:** press Edit and choose `staff`. **Framework Preset** shows *Vite* by itself.
3. **Environment Variables:** name `VITE_API_URL`, value `https://urban-tandoor-api.onrender.com` (no `/` at the end).
   It is an address, not a secret. Never put `MONGODB_URI` or any key here: everything in this app can be read in a browser.
4. **Project name:** for example `urban-tandoor-staff`. Press **Deploy** and copy the address it gets.
5. **Render > urban-tandoor-api > Environment > `APP_CORS_ORIGINS`:** add the new address at the end, after a comma, with no `/`
   at the end. Save; Render restarts the API.
6. Open the address and log in.

Every push to `main` then updates it by itself.

## 3. The kitchen tablet

Open `https://<your address>/#/kitchen-display`, log in with a kitchen account and tap **Tap to turn on sound** once (browsers
play no sound before the first tap). The tablet stays logged in for one shift (8 hours, `STAFF_TOKEN_HOURS`).

To print tickets by itself add `?autoprint=1`, and `&station=BBQ` for one station:
`https://<your address>/#/kitchen-display?autoprint=1&station=BBQ`. Printing without a window: docs/PRINTER_SETUP.md.

## 4. Commands

| Command | What it does |
|---|---|
| `npm run dev` | runs the app while you change it |
| `npm run check` | looks for TypeScript mistakes |
| `npm run build` | the same check, then packs the app into `dist/` (Vercel does this) |
