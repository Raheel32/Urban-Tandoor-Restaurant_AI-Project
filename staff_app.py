"""
Urban Tandoor STAFF app: new orders, kitchen display, pickup & delivery, today's list.

    streamlit run staff_app.py --server.port 8502          (the customer chat keeps running on 8501)

A separate app from the customer chat on purpose: customers never see staff screens, and the staff app can use a database
user with more rights. Every button calls app/orders.py, the same rules as the API and the chatbot.

    New orders  : accept or reject what customers placed (PENDING)
    Kitchen     : what is cooking (CONFIRMED) and what is ready (READY); "Ready", "Undo", "Cancel"
    Kitchen display : the same for a TABLET on the kitchen wall: big tiles, colours by waiting time, one big "Ready" button.
                  Open it straight away with  http://<PC address>:8502/?screen=kitchen   (the sidebar starts closed)
    🔔 Sound    : a ding-dong for every new order (and a soft tone for new bookings) on whatever screen is open;
                  it rings again while an order waits for Accept (STAFF_ALERT_REPEAT_SECONDS). See docs/STAFF.md
    Pickup & delivery : hand over pickup / dine-in orders, send delivery orders out, mark them delivered
    Today       : every order of the day with totals
    Floor       : every table now (free / reserved soon / occupied); seat bookings and walk-ins, clear tables
    Reservations: bookings by day; seat, no-show, cancel; take a booking by phone
    Bills       : bill orders or a whole table; discount, tip, cash/card/online, split, void, receipt
    Day Close   : Start Day (opening cash), cash in/out, blind count, Close Day, past days
    Reports     : sales, best sellers, slow sellers, busiest hours, orders, bookings, discounts/voids, Day Close, staff (CSV)
    Ask AI      : ask questions about your data in English or Roman Urdu; it can prepare draft purchase orders (docs/ASSISTANT.md)
    Activity    : who did what, when
    Stock       : stock levels, dishes affected, wastage, corrections, history          (docs/INVENTORY.md)
    Purchasing  : what to order, purchase orders (approve, send, receive), deliveries
    Stock count : blind stock-take; a manager reviews and approves
    Staff       : add people, reset PINs, roles and permissions (admins)

Everyone logs in with their own username + PIN (app/staff.py); the screens and buttons you see depend on your role. On the
very first run there are no accounts yet, so the app asks you to create the first admin. See docs/STAFF.md.
"""
import base64
import hmac
import os
import time
from collections import Counter
from datetime import datetime, timedelta
from urllib.parse import quote

import streamlit as st
import streamlit.components.v1 as components

try:                                                    # Streamlit Cloud secrets -> environment (as in streamlit_app.py)
    for _key, _value in st.secrets.items():
        if isinstance(_value, (str, int, float, bool)):
            os.environ.setdefault(_key, str(_value))
except Exception:
    pass

from app import config                                  # noqa: E402  (must come after the secrets are loaded)
from app import db as dbmod                             # noqa: E402
from app import orders as svc                           # noqa: E402
from app import bills as bil                            # noqa: E402
from app import days as dys                             # noqa: E402
from app import reservations as rsv                     # noqa: E402
from app import activity                                # noqa: E402
from app import reports as rpt                          # noqa: E402
from app import staff as stf                            # noqa: E402
from app import inventory as inv                        # noqa: E402
from app import assistant as ai                         # noqa: E402
from app import customers as cus                        # noqa: E402
from app import delivery as dlv                         # noqa: E402
from app import hours as hrs                            # noqa: E402
from app import deals as dls                            # noqa: E402
from app import livechat as lch                         # noqa: E402
from app import complaints as cmp                       # noqa: E402
from app import marketing as mkt                        # noqa: E402
from app import loyalty as loy                          # noqa: E402
from app import raast                                   # noqa: E402
from app import ratings as rtg                          # noqa: E402
from app import riders as rdr                           # noqa: E402
from app import pairings as prs                         # noqa: E402
from app import print_settings as pst                   # noqa: E402
from app import menu_settings as mnu                     # noqa: E402
from app import whatsapp as wa                          # noqa: E402
from app import tickets as tkt                          # noqa: E402
from app import live                                    # noqa: E402
from app.money import ApprovalError, money, out         # noqa: E402
from app.indexes import ensure_service_setup            # noqa: E402
from chatbot import health                              # noqa: E402
from chatbot.catalog import Catalog                     # noqa: E402
from chatbot.clock import now_pkt                       # noqa: E402

REFRESH_SECONDS = int(os.getenv("STAFF_REFRESH_SECONDS", "10"))     # 0 = no automatic refresh
REJECT_REASONS = ["Item not available", "Kitchen too busy", "Could not reach the customer", "Outside delivery area",
                  "Duplicate order", "Other"]
VIEWS = {"New orders": "orders.accept", "Kitchen": "kitchen.update", "Kitchen display": "kitchen.update",
         "Pickup & delivery": "orders.handover",
         "Floor": "floor.manage", "Reservations": "reservations.manage", "Bills": "bills.manage", "Day Close": "day.manage",
         "Today": "orders.view", "Stock": "inventory.view", "Purchasing": ("purchasing.manage", "inventory.receive"),
         "Stock count": "inventory.count", "Reports": "reports.view", "Pairings": "reports.view",
         "Ask AI": "assistant.use",
         "Customers": "customers.manage", "Delivery areas": "store.manage", "Opening hours": "store.manage",
         "Deals": "store.manage", "Menu": "store.manage", "Printing": "printing.manage", "Live chats": "chats.reply", "Chat history": "chats.view",
         "Complaints": "complaints.manage", "Ratings": "ratings.view", "Loyalty": "loyalty.view", "Leads": "leads.view",
         "Activity": "activity.view", "Riders": ("payments.take", "riders.manage"),
         "Staff": "staff.manage"}        # screen: the permission it needs (a tuple = any one of them)
# The menu on the left, in groups (docs/STAFF_DESIGN.md). Every screen in VIEWS belongs to one group.
SECTIONS = [("Orders", ["New orders", "Kitchen", "Kitchen display", "Pickup & delivery", "Riders", "Today"]),
            ("Front of house", ["Floor", "Reservations"]),
            ("Money", ["Bills", "Day Close"]),
            ("Customers", ["Live chats", "Complaints", "Ratings", "Loyalty", "Chat history", "Customers", "Leads"]),
            ("Stock", ["Stock", "Purchasing", "Stock count"]),
            ("Reports", ["Reports", "Pairings", "Ask AI", "Activity"]),
            ("Store settings", ["Menu", "Delivery areas", "Opening hours", "Deals", "Printing"]),
            ("Admin", ["Staff"])]
SECTION_ICONS = {"Orders": "🧾", "Front of house": "🍽️", "Money": "💰", "Customers": "💬", "Stock": "📦",
                 "Reports": "📊", "Store settings": "⚙️", "Admin": "👥"}
VIEW_ICONS = {"Home": "🏠", "New orders": "🔔", "Kitchen": "🍳", "Kitchen display": "📺", "Pickup & delivery": "🛵", "Riders": "🏍️",
              "Today": "📋", "Floor": "🪑", "Reservations": "📅", "Bills": "🧾", "Day Close": "🔒", "Start Day": "💰", "Live chats": "💬",
              "Complaints": "⚠️", "Ratings": "⭐", "Loyalty": "🎁", "Chat history": "🗂️", "Customers": "👤", "Leads": "📣", "Stock": "📦",
              "Purchasing": "🚚", "Stock count": "🔢", "Reports": "📊", "Pairings": "🔗", "Ask AI": "✨",
              "Activity": "🕘", "Delivery areas": "🗺️", "Opening hours": "🕐", "Deals": "🏷️", "Menu": "📋", "Printing": "🖨️",
              "Staff": "👥"}
SECTION_OF = {v: name for name, views in SECTIONS for v in views}
START_SCREEN = os.getenv("STAFF_START_SCREEN", "Home")              # "first" = the first screen the person may open
ACTIVITY_GROUPS = {"Everything": None, "Orders": "order.", "Bookings and tables": ("reservation.", "table."),
                   "Bills and payments": "bill.", "Day Close": "day.", "Stock and purchasing": ("inventory.", "po."),
                   "Logins and staff": "staff.", "AI assistant": "assistant.", "Customer app accounts": "customer.",
                   "Customer chats": "chat.", "Complaints": "complaint.", "Ratings": "rating.", "Loyalty points": "loyalty.", "Riders": "rider.", "Offers list downloads": "leads."}
DISCOUNT_REASONS = ["Regular guest", "Complaint", "Staff meal", "Bank promotion", "Manager offer", "Other"]
VOID_REASONS = ["Wrong order billed", "Customer left without paying", "Duplicate bill", "Other"]
STATE_BADGE = {"free": "🟢 Free", "reserved": "🟡 Reserved soon", "occupied": "🔴 Occupied", "inactive": "⚪ Not in use"}
CANCEL_REASONS = ["Guest called to cancel", "Restaurant closed", "Booked by mistake", "Other"]
TYPE_ICON = {"pickup": "🛍️", "dine_in": "🍽️", "delivery": "🛵"}

TABLET = st.query_params.get("screen", "").lower() == "kitchen"    # ?screen=kitchen: the kitchen tablet
AUTOPRINT = st.query_params.get("autoprint", "").lower() in ("1", "true", "yes")   # &autoprint=1: print new tickets
STATION = st.query_params.get("station", "")                       # &station=BBQ: this screen prints only that station
st.set_page_config(page_title="Urban Tandoor · Staff", page_icon="🧑‍🍳", layout="wide",
                   initial_sidebar_state="collapsed" if TABLET else "auto")
# Two kinds of column the phone rules below need: one with only buttons in it, and one with only text in it.
_INPUTS = 'input, textarea, [data-baseweb="select"], [data-testid="stMetric"], [data-testid="stDataFrame"]'
BUTTON_COLUMN = f'[data-testid="stColumn"]:has(button):not(:has({_INPUTS}, [data-testid="stMarkdown"], .ut-title))'
TEXT_COLUMN = f'[data-testid="stColumn"]:has([data-testid="stMarkdown"]):not(:has({_INPUTS}, [data-testid="stLayoutWrapper"], button))'
# The look (docs/STAFF_DESIGN.md): white cards on a warm page, a compact grouped menu, big kitchen tiles for fingers.
# The alert sound plays from a hidden audio player.
st.markdown("""<style>
[data-testid="stAudio"], .stAudio { position: absolute; width: 1px; height: 1px; overflow: hidden; opacity: 0; }
.block-container { padding-top: 2.2rem; max-width: 1400px; }
h1, h2, h3 { letter-spacing: -0.01em; }
[data-testid="stMain"] h2 { font-size: 1.45rem; }
[data-testid="stMain"] h3 { font-size: 1.2rem; padding-top: 0.6rem; }
/* cards: every bordered box is a white card */
[data-testid="stVerticalBlockBorderWrapper"], .stVerticalBlock[class*="st-key-"] > div:has(> .stVerticalBlock) {
  background: #FFFFFF; }
[data-testid="stMetric"] { background: #FFFFFF; border: 1px solid #E3D2CB; border-radius: 0.6rem; padding: 0.7rem 0.9rem; }
[data-testid="stMetricLabel"] p { color: #55423D; font-size: 0.85rem; }
/* the page header */
.ut-crumb { color: #55423D; font-size: 0.8rem; text-transform: uppercase; letter-spacing: 0.06em; margin: 0; }
.ut-title { font-size: 1.85rem; font-weight: 750; margin: 0 0 0.6rem 0; line-height: 1.2; }
.ut-chips { display: flex; flex-wrap: wrap; gap: 0.4rem; justify-content: flex-end; margin: 0.4rem 0 0.7rem 0; }
.ut-chip { background: #FFFFFF; border: 1px solid #E3D2CB; border-radius: 999px; padding: 0.15rem 0.65rem;
  font-size: 0.82rem; color: #1B1C19; white-space: nowrap; }
.ut-chip.bad { background: #FFDAD6; border-color: #F0BDB6; color: #5E1700; }
.ut-chip.good { background: #E9F6EE; border-color: #C6E7D2; color: #1A7F37; }
/* the grouped menu on the left */
[data-testid="stSidebar"] .ut-brand { font-weight: 800; font-size: 1.15rem; margin: 0; }
[data-testid="stSidebar"] .ut-brand span { color: #5E1700; }
[data-testid="stSidebar"] .ut-section { color: #55423D; font-size: 0.72rem; font-weight: 700; text-transform: uppercase;
  letter-spacing: 0.08em; margin: 0.9rem 0 0.15rem 0.2rem; }
[data-testid="stSidebar"] [class*="st-key-nav_"] button { justify-content: flex-start; border: none; min-height: 2.1rem;
  padding: 0.15rem 0.6rem; background: transparent; box-shadow: none; }
[data-testid="stSidebar"] [class*="st-key-nav_"] button:hover { background: #F0EEE9; color: #1B1C19; }
[data-testid="stSidebar"] [class*="st-key-nav_"] button[kind="primary"],
[data-testid="stSidebar"] [class*="st-key-nav_"] button[data-testid="stBaseButton-primary"] {
  background: #FFDBD0; color: #5E1700; font-weight: 700; }
[data-testid="stSidebar"] [class*="st-key-nav_"] { margin-bottom: -0.65rem; }
[data-testid="stSidebar"] [class*="st-key-nav_"] button p { font-size: 0.95rem; text-align: left; }
[data-testid="stSidebar"] [class*="st-key-nav_"] button > div { width: 100%; justify-content: flex-start; text-align: left; }
/* order cards */
.ut-card-head { display: flex; justify-content: space-between; align-items: baseline; gap: 0.5rem; }
.ut-card-head b { font-size: 1.05rem; }
.ut-muted { color: #55423D; font-size: 0.88rem; }
.ut-items { margin: 0.3rem 0 0.2rem 0; padding-left: 1.1rem; }
.ut-items li { margin: 0.1rem 0; }
.ut-total { font-weight: 700; }
/* Home tiles */
[class*="st-key-home_go_"] button > div { width: 100%; justify-content: flex-start; }
[class*="st-key-home_go_"] button p { text-align: left; }
[class*="st-key-home_card_"] [data-testid="stMetric"] { border: none; padding: 0; background: transparent; }
[class*="st-key-home_card_"] [data-testid="stMetricValue"] { font-size: 2rem; }
/* the kitchen tablet: big text and big buttons */
[class*="st-key-kds_"] p, [class*="st-key-kds_"] li { font-size: 1.15rem; }
[class*="st-key-kds_"] h3 { font-size: 1.6rem; margin: 0; }
[class*="st-key-kds_"] [data-testid="stElementContainer"]:has(button), [class*="st-key-kds_"] .stButton,
[class*="st-key-kds_"] button { width: 100% !important; }
[class*="st-key-kds_"] button { min-height: 3.6rem; font-size: 1.25rem; font-weight: 700; }
.st-key-kds_bar p { font-size: 1.3rem; font-weight: 700; }
/* ---- tablets (up to 1100px): the menu is a drawer, and columns that get too narrow move to the next line ---- */
@media (max-width: 1100px) {
  .block-container { padding: 4rem 1.4rem 4rem; }
  [data-testid="stHeader"] { background: #FBF9F4; }
  [data-testid="stExpandSidebarButton"] { width: auto !important; min-height: 44px; padding: 0 1rem !important;
    border: 1px solid #DCC1B9 !important; border-radius: 999px !important; background: #FFFFFF !important; }
  [data-testid="stExpandSidebarButton"] > span { display: none !important; }
  [data-testid="stExpandSidebarButton"]::after { content: "☰  Menu"; color: #5E1700; font-weight: 700; font-size: 1rem; white-space: pre; }
  [data-testid="stSidebar"] [class*="st-key-nav_"] button { min-height: 44px; }
  .stMain button, .stMain input:not([type="checkbox"]):not([type="radio"]) { min-height: 44px; }
  [data-testid="stColumn"] { min-width: 150px; }
  [data-testid="stColumn"]:has(> [data-testid="stVerticalBlock"] > [data-testid="stLayoutWrapper"] > [data-testid="stVerticalBlock"]) { min-width: 165px; }
  [data-testid="stMetricValue"] { font-size: 1.6rem; }
  [class*="st-key-home_card_"] [data-testid="stMetricValue"] { font-size: 1.7rem; }
  .stMain label button, .stMain [data-testid="stTooltipIcon"] button, [data-testid="stElementToolbar"] button { min-height: 0; }
  BTN { min-width: max-content; }          /* a button is never cut to "A...": it moves to the next line instead */
  BTN button { padding-left: 0.5rem; padding-right: 0.5rem; }
}
/* ---- phones (up to 640px): one column, but numbers stay two in a row and buttons stay side by side ---- */
@media (max-width: 640px) {
  .block-container { padding: 4rem 0.9rem 5rem; }
  .ut-title { font-size: 1.5rem; margin-bottom: 0.1rem; }
  .ut-crumb { font-size: 0.72rem; }
  .ut-chips { justify-content: flex-start; margin-top: 0; gap: 0.3rem; }
  .ut-chip { font-size: 0.74rem; padding: 0.15rem 0.5rem; }
  .stMain h1 { font-size: 1.75rem; }
  [data-testid="stHorizontalBlock"] { gap: 0.7rem; }
  [data-testid="stHorizontalBlock"]:has(> [data-testid="stColumn"] .ut-title) { gap: 1.1rem; }
  [data-testid="stColumn"] { min-width: 100%; }
  [data-testid="stColumn"]:has(> [data-testid="stVerticalBlock"] > [data-testid="stLayoutWrapper"] > [data-testid="stVerticalBlock"]) { min-width: 100%; }
  [data-testid="stColumn"]:has(> [data-testid="stVerticalBlock"] > [data-testid="stElementContainer"] > [data-testid="stMetric"]),
  [data-testid="stColumn"]:has([class*="st-key-home_card_"]), [data-testid="stColumn"]:has([class*="st-key-table_card_"]) {
    min-width: calc(50% - 0.35rem) !important; flex: 1 1 calc(50% - 0.35rem); }
  [data-testid="stMetric"] { padding: 0.55rem 0.7rem; }
  [data-testid="stMetricValue"], [class*="st-key-home_card_"] [data-testid="stMetricValue"] { font-size: 1.35rem; }
  [class*="st-key-home_card_"] { gap: 0.4rem; padding: 0.7rem; }
  [class*="st-key-home_card_"] button { padding: 0.2rem 0.4rem; }
  [class*="st-key-home_card_"] button p { font-size: 0.85rem; line-height: 1.2; }
  BTN { min-width: max-content; flex: 1 1 88px; width: auto; }
  /* a line of text with one button after it: the button stays on the right (two buttons go below the text) */
  TXT:has(+ [data-testid="stColumn"]:last-child button):not(:has(+ [data-testid="stColumn"] input)) { min-width: 0; flex: 1 1 55%; width: auto; }
  TXT + BTN:last-child { flex: 0 0 auto; }
  .stMain pre, .stMain pre code { font-size: 0.72rem !important; }          /* the receipt fits */
  .stMain .stFormSubmitButton button { width: 100%; }
  [data-testid="stTabs"] [role="tablist"] { overflow-x: auto; }
}
</style>""".replace("BTN", BUTTON_COLUMN).replace("TXT", TEXT_COLUMN), unsafe_allow_html=True)


MENU_DRAWER_JS = """<script>
// On tablets and phones the menu is a drawer: closed at first, and it closes again after you choose a screen.
// A new screen also starts at its top. (Streamlit has no setting for this; without this script the app still works.)
(function () {
  try {
    const w = window.parent, d = w.document;
    const close = () => { const s = d.querySelector('[data-testid="stSidebar"]');
      const b = d.querySelector('[data-testid="stSidebarCollapseButton"] button');
      if (s && b && s.getAttribute("aria-expanded") !== "false" && s.getBoundingClientRect().right > 60) b.click(); };
    if (w.utMenuClick) d.removeEventListener("click", w.utMenuClick, true);
    w.utMenuClick = (e) => {
      const t = e.target.closest('[class*="st-key-nav_"] button, [class*="st-key-home_go_"] button, [class*="st-key-home_open_"] button');
      if (!t) return;
      if (w.innerWidth <= 1100) [150, 900].forEach((ms) => w.setTimeout(close, ms));   // again, if the page was busy
      [300, 1200].forEach((ms) => w.setTimeout(() => { const m = d.querySelector(".stMain"); if (m) m.scrollTo(0, 0); }, ms));
    };
    d.addEventListener("click", w.utMenuClick, true);
    if (w.innerWidth <= 1100 && !w.utMenuStarted) { w.utMenuStarted = true; w.setTimeout(close, 300); }
  } catch (err) { console.log("menu drawer:", err); }
})();
</script>"""


# ---------------------------------------------------------------- access
def require_access() -> None:
    """STAFF_ACCESS_CODE now only guards the first-run setup (before any staff account exists)."""
    code_needed = config.STAFF_ACCESS_CODE
    if not code_needed or st.session_state.get("staff_ok"):
        return
    st.title("🧑‍🍳 Urban Tandoor · Staff")
    code = st.text_input("Staff access code", type="password")
    if code:
        if hmac.compare_digest(code.encode(), code_needed.encode()):
            st.session_state.staff_ok = True
            st.rerun()
        st.error("Incorrect access code.")
    st.stop()


def do_first_admin() -> None:
    ss = st.session_state
    if ss.get("fa_pin") != ss.get("fa_pin2"):
        flash("error", "The two PINs are different.")
        return
    try:
        user = stf.create_first_admin(ss.db, username=ss.get("fa_user"), name=ss.get("fa_name"), pin=ss.get("fa_pin"))
        stf.login(ss.db, user["username"], ss.get("fa_pin"))
        _signed_in(user["username"])
        flash("success", f"Welcome, {user['name']}! You are the admin. Add your team on the Staff screen.")
    except stf.StaffError as exc:
        flash("error", str(exc))
    for key in ("fa_pin", "fa_pin2"):
        ss.pop(key, None)


def do_login() -> None:
    ss = st.session_state
    if not str(ss.get("login_user") or "").strip() or not ss.get("login_pin"):
        flash("error", "Enter your username and PIN.")
        return
    try:
        user = stf.login(ss.db, ss.get("login_user"), ss.get("login_pin"))
        _signed_in(user["username"])
    except stf.StaffError as exc:
        flash("error", str(exc))
    ss.pop("login_pin", None)                           # never keep a PIN in memory longer than needed


def _signed_in(username: str) -> None:
    ss = st.session_state
    for key in [k for k in ss if k not in ("db", "flashes")]:      # nothing of the previous person stays on screen
        del ss[key]
    ss.staff_user, ss.last_active = username, time.time()


def do_logout(reason: str | None = None) -> None:
    ss = st.session_state
    user = stf.get_user(ss.db, ss.get("staff_user") or "")
    if user:
        stf.logout(ss.db, user)
    for key in [k for k in ss if k not in ("db",)]:
        del ss[key]
    if reason:
        flash("info", reason)


def show_flashes() -> None:
    for kind, text in st.session_state.pop("flashes", []):
        getattr(st, kind)(text)


def sign_in(db) -> dict:
    """-> the logged-in user. Shows the first-admin form or the login form (and stops) when nobody is logged in."""
    ss = st.session_state
    if not stf.logins_on(db):
        require_access()
        st.title("🧑‍🍳 Urban Tandoor · Staff: first-time setup")
        show_flashes()
        st.info("No staff accounts exist yet. Create the first **admin** account; you will add everyone else from the "
                "**Staff** screen.")
        a, b = st.columns(2)
        a.text_input("Username (e.g. owner or sana.k)", key="fa_user")
        b.text_input("Full name (shown in histories)", key="fa_name")
        c, d = st.columns(2)
        c.text_input(f"PIN (at least {config.STAFF_MIN_PIN_LENGTH} characters)", type="password", key="fa_pin")
        d.text_input("Same PIN again", type="password", key="fa_pin2")
        st.button("Create admin and log in", key="fa_go", on_click=do_first_admin, type="primary")
        st.stop()
    user = stf.get_user(db, ss["staff_user"]) if ss.get("staff_user") else None
    # The kitchen tablet (?screen=kitchen) hangs on the wall and may go untouched for an hour in quiet times: it gets its own,
    # longer limit (a shift), so it keeps showing and ringing instead of sitting on a login screen.
    idle = config.STAFF_TABLET_IDLE_MINUTES if TABLET else config.STAFF_IDLE_MINUTES
    if user and not user["active"]:
        do_logout("Your account was switched off. Ask a manager.")
        user = None
    elif user and idle and time.time() - ss.get("last_active", 0) > idle * 60:
        do_logout(f"Logged out after {idle} minutes without use. Log in again.")
        user = None
    if user:
        ss.last_active = time.time()
        ss.me, ss.staff_name = user, user["name"]
        ss.my_perms = stf.permissions(db, user)     # read ONCE per screen refresh; allowed() below just looks it up
        return user
    st.title("🧑‍🍳 Urban Tandoor · Staff login")
    show_flashes()
    with st.form("login_form", border=False):            # a form: pressing Enter in a box also logs in
        a, b = st.columns(2)
        a.text_input("Username", key="login_user")
        b.text_input("PIN", type="password", key="login_pin")
        st.form_submit_button("Log in", on_click=do_login, type="primary")
    st.caption("Forgot your PIN or locked out? A manager with the Staff screen can set a new one.")
    st.stop()


def allowed(permission: str) -> bool:
    """For showing or hiding screens and buttons. Uses the permissions read once at the top of this refresh (one database
    read instead of one per button). guard() below still checks the database again when a button is pressed."""
    ss = st.session_state
    return permission in ss.get("my_perms", ()) and stf.can_use_branch(ss.get("me"), ss.get("branch_id"))


def starts_day_first(db, me, branch_id) -> bool:
    """A cashier before Start Day: they may start the day, and nothing else yet. (People with Day Close are not held up.)"""
    return (stf.can(db, me, "day.start", branch_id) and not stf.can(db, me, "day.manage", branch_id)
            and not dys.ready_for_orders(db, branch_id))


def guard(permission: str) -> None:
    """Checked again inside every button callback: hiding a button is not security, this is."""
    ss = st.session_state
    if permission != "day.start" and starts_day_first(ss.db, ss.get("me"), ss.get("branch_id")):
        raise stf.StaffError("Start the day first.")
    stf.require(ss.db, ss.get("me"), permission, ss.get("branch_id"))


def connect():
    if "db" not in st.session_state:
        db = dbmod.get_db()
        check = health.check_data(Catalog(db), config.MONGODB_DB, config.MONGODB_URI)
        if not check.ok:
            st.error(check.owner)                       # staff see the precise cause
            st.stop()
        try:
            ensure_service_setup(db)                    # indexes + tables; idempotent (see docs/RESERVATIONS.md section 7)
        except Exception:
            pass
        st.session_state.db = db
    return st.session_state.db


# ---------------------------------------------------------------- actions (button callbacks)
def flash(kind: str, text: str) -> None:
    st.session_state.setdefault("flashes", []).append((kind, text))


def act(order_no: str, status: str, reason_key: str | None = None) -> None:
    ss = st.session_state
    reason = None
    if reason_key:
        choice = ss.get(f"{reason_key}_choice") or ""
        extra = (ss.get(f"{reason_key}_text") or "").strip()
        reason = f"{choice}: {extra}" if choice == "Other" or extra else choice
        reason = reason.strip(": ") or None
    try:
        guard(stf.order_status_permission(svc.get_order(ss.db, order_no)["status"], status))
        svc.change_status(ss.db, order_no, status, by=_staff(), reason=reason,
                          phone_confirmed=bool(ss.get(f"{order_no}_called")))
        flash("success", f"{order_no}: {status.replace('_', ' ').lower()}.")
    except (svc.OrderError, stf.StaffError) as exc:
        flash("error", str(exc))


TRANSFER_PERMS = ("payments.take",)      # who may say "the online transfer arrived"


def transfer_received(order_no: str) -> None:
    ss = st.session_state
    try:
        if not any(stf.can(ss.db, ss.get("me"), p, ss.get("branch_id")) for p in TRANSFER_PERMS):
            raise stf.StaffError("Your role cannot confirm payments.")
        svc.confirm_transfer(ss.db, order_no, by=_staff())
        flash("success", f"{order_no}: online transfer received.")
    except (svc.OrderError, stf.StaffError) as exc:
        flash("error", str(exc))


def _reason(key: str) -> str | None:
    ss = st.session_state
    choice, extra = ss.get(f"{key}_choice") or "", (ss.get(f"{key}_text") or "").strip()
    return (f"{choice}: {extra}" if extra else choice).strip(": ") or None


def res_act(reservation_no: str, status: str, reason_key: str | None = None) -> None:
    ss = st.session_state
    try:
        guard(stf.RESERVATION_STATUS_PERMISSION.get(status, "reservations.manage"))
        rsv.change_status(ss.db, reservation_no, status, by=_staff(), reason=_reason(reason_key) if reason_key else None)
        flash("success", f"{reservation_no}: {status.replace('_', ' ').lower()}.")
    except (rsv.ReservationError, stf.StaffError) as exc:
        flash("error", str(exc))


def do_walk_in(branch_id: str, table_nos: list | None = None) -> None:
    """table_nos = the table(s) staff picked on a card; None = let the system choose."""
    ss = st.session_state
    try:
        guard("floor.manage")
        res = rsv.seat_walk_in(ss.db, branch=branch_id, party_size=ss.get("wi_party", 2), guest_name=ss.get("wi_name") or None,
                               table_nos=table_nos, by=_staff())
        flash("success", f"Walk-in seated at {', '.join(f'Table {n}' for n in res['table_nos'])} ({res['reservation_no']}).")
    except (rsv.ReservationError, stf.StaffError) as exc:
        flash("error", str(exc))


def do_booking(branch_id: str, table_nos: list | None = None) -> None:
    """table_nos = the table(s) staff picked on a card; None = let the system choose."""
    ss = st.session_state
    try:
        guard("reservations.manage")
        res = rsv.create_reservation(ss.db, branch=branch_id, date=ss["nb_date"].isoformat(), time=ss["nb_time"],
                                     party_size=ss.get("nb_party", 2), guest_name=ss.get("nb_name"), phone=ss.get("nb_phone"),
                                     note=ss.get("nb_note") or None, table_nos=table_nos, staff=True, source="staff",
                                     by=_staff())
        flash("success", f"Booked {res['reservation_no']}: {res['date']} {res['time']}, "
                         f"{', '.join(f'Table {n}' for n in res['table_nos'])}.")
    except (rsv.ReservationError, stf.StaffError) as exc:
        flash("error", str(exc))


def table_picker(branch_id: str, party: int, prefix: str, verb: str, callback, date=None, time=None) -> None:
    """Cards of the FREE tables that suit this many guests (4 guests -> 4-seat tables, 6 guests -> 6-seat tables),
    each with a button that books / seats there. Falls back to the next size up, then to joined neighbouring tables."""
    try:
        opts = rsv.table_options(st.session_state.db, branch=branch_id, party_size=party, date=date, time=time)
    except rsv.ReservationError as exc:
        st.warning(str(exc))
        return
    when = "now" if date is None else f"at {time} on {date}"
    if opts["tables"]:
        if opts["best_fit"]:
            st.caption(f"Free {opts['size']}-seat tables for {party} guests {when}:")
        else:
            st.info(f"No {opts['best_size']}-seat table is free {when}. These {opts['size']}-seat tables are free:")
        choices = [([t["table_no"]], t["label"] if t["label"] == f"Table {t['table_no']}" else f"{t['label']} (Table {t['table_no']})",
                    f"{t['seats']} seats · {t['area']}") for t in opts["tables"]]
    elif opts["joined"]:
        st.info(f"No single table seats {party} guests. Free neighbouring tables that can be joined {when}:")
        choices = [(g["table_nos"], "Tables " + " + ".join(str(n) for n in g["table_nos"]), f"{g['seats']} seats together")
                   for g in opts["joined"]]
    else:
        st.warning(f"No table for {party} guests is free {when}.")
        return
    for i, (nos, title, detail) in enumerate(choices):
        if i % 4 == 0:                                  # a new row: on a phone the cards then keep their order
            cols = st.columns(4)
        with cols[i % 4].container(border=True):
            st.markdown(f"**{title}**  \n🟢 {detail}")
            st.button(f"{verb} here", key=f"{prefix}_{'_'.join(str(n) for n in nos)}", on_click=callback, args=(branch_id, nos))


# ---------------------------------------------------------------- one order card
def accepted_minutes(order: dict, now) -> int | None:
    accepted = next((h["at"] for h in reversed(order.get("status_history", [])) if h["status"] == svc.CONFIRMED), None)
    return svc.minutes_since(accepted, now)


def how_long(minutes: int | None) -> str:
    """Minutes as people say them: 45 -> '45 min', 200 -> '3 h 20 min', 13215 -> '9 d 4 h'."""
    if minutes is None:
        return "? min"
    days, hours, mins = minutes // 1440, minutes % 1440 // 60, minutes % 60
    if days:
        return f"{days} d {hours} h" if hours else f"{days} d"
    if hours:
        return f"{hours} h {mins} min" if mins else f"{hours} h"
    return f"{mins} min"


def _esc(text) -> str:
    import html as _html
    return _html.escape(str(text or ""))


STATUS_BADGE = {svc.PENDING: "orange", svc.CONFIRMED: "blue", svc.READY: "green", svc.OUT_FOR_DELIVERY: "violet",
                svc.COMPLETED: "gray", svc.REJECTED: "red", svc.CANCELLED: "red"}


def rider_assign(order_no: str) -> None:
    ss = st.session_state
    try:
        guard("orders.handover")
        o = rdr.assign(ss.db, order_no, ss.get(f"{order_no}_rider") or None, by=_staff())
        flash("success", f"{order_no}: " + (f"{o['rider']['name']} is the rider." if o.get("rider") else "no rider now."))
    except (rdr.RiderError, stf.StaffError) as exc:
        flash("error", str(exc))


def rider_picker(db, order: dict) -> None:
    """Who carries it? Choosing a name saves at once; a rider may also have taken it on their phone."""
    no, now_with = order["order_no"], order.get("rider") or {}
    names = {r["phone"]: r["name"] for r in rdr.list_riders(db, order["branch_id"])}
    if now_with:
        names.setdefault(now_with["phone"], now_with["name"])
    if not names:
        return
    if not allowed("orders.handover"):
        st.caption(f"🏍️ Rider: {now_with.get('name') or 'not chosen yet'}")
        return
    st.session_state[f"{no}_rider"] = now_with.get("phone") or ""
    st.selectbox("🏍️ Rider", [""] + list(names), key=f"{no}_rider", on_change=rider_assign, args=(no,),
                 format_func=lambda p: names.get(p, "Not chosen yet"))


def order_card(order: dict, now, buttons: list, cancel: bool = False, reject: bool = False) -> None:
    """One order as a white card: who and where at the top, the dishes as a short list, the money, then the buttons.
    Warnings (call to confirm, online transfer, late) stay on the card because they change what staff must do."""
    no, kind = order["order_no"], order["order_type"]
    with st.container(border=True):
        age = svc.minutes_since(order.get("created_at"), now)
        badge = STATUS_BADGE.get(order["status"], "gray")
        st.markdown(f"**{TYPE_ICON.get(kind, '')} {no}**  \n"
                    f":{badge}-badge[{svc.status_label(order)}] :gray-badge[⏱ {how_long(age)}]")
        who = order["customer"]["name"] + (f" · {order['customer']['phone']}" if order["customer"].get("phone") else "")
        drop = order.get("delivery") or {}
        where = {"dine_in": f"🍽️ Table {order.get('table_no')}",
                 "delivery": "🛵 " + drop.get("address", ""),
                 "pickup": "🛍️ Pickup at counter" + (f" · ready by **{order['pickup_at'][11:16]}**"
                                                     if order.get("pickup_at") else "")}[kind]
        st.markdown(f'<div class="ut-muted">👤 {_esc(who)}</div>', unsafe_allow_html=True)
        st.markdown(where)
        if kind == "delivery" and drop.get("landmark"):
            st.caption(f"📍 Landmark: {drop['landmark']}")
        if drop.get("instructions"):
            st.info(f"🛵 For the rider: {drop['instructions']}")
        if kind == "delivery" and order["status"] in (svc.READY, svc.OUT_FOR_DELIVERY):
            rider_picker(st.session_state.db, order)
        paying_online = svc.needs_transfer(order)
        if paying_online:
            st.warning(f"💳 **Online transfer**: check that PKR {order['total_pkr']:,} arrived before the food leaves.")
            if any(allowed(p) for p in TRANSFER_PERMS):
                st.button("Transfer received", key=f"{no}_transfer", on_click=transfer_received, args=(no,))
        elif (order.get("payment") or {}).get("transfer", {}).get("received_by"):
            st.caption(f"💳 Transfer checked by {order['payment']['transfer']['received_by']}.")
        calling = order["status"] == svc.PENDING and svc.needs_call(order)
        if calling:                                     # abuse protection (docs/PROTECTION.md)
            st.warning(f"📞 **Call to confirm** before accepting: {', '.join(order['call_to_confirm']['reasons'])}.")
        elif (order.get("call_to_confirm") or {}).get("confirmed_by"):
            st.caption(f"📞 Customer called by {order['call_to_confirm']['confirmed_by']}.")
        items = []
        for ln in order["lines"]:
            extras = f" + {', '.join(a['name'] for a in ln['add_ons'])}" if ln.get("add_ons") else ""
            sub = "".join(f'<br><span class="ut-muted">↳ {p["qty"] * ln["qty"]} × {_esc(p["item_name"])}</span>'
                          for p in ln.get("parts") or [])
            note = f'<br><span class="ut-muted"><i>{_esc(ln["notes"])}</i></span>' if ln.get("notes") else ""
            items.append(f"<li><b>{ln['qty']} × {_esc(ln['item_name'])}</b>{_esc(svc.size_suffix(ln.get('size')))}"
                         f"{_esc(extras)}{sub}{note}</li>")
        st.markdown(f'<ul class="ut-items">{"".join(items)}</ul>', unsafe_allow_html=True)
        if order.get("note"):
            st.warning(f"Note: {order['note']}")
        if order["status"] == svc.CONFIRMED and order.get("estimated_minutes"):
            cooking = accepted_minutes(order, now)
            if cooking is not None and cooking > order["estimated_minutes"]:
                st.error(f"Late: cooking for {how_long(cooking)} (estimate {order['estimated_minutes']} min)")
        fee = f" + delivery PKR {order['delivery_fee_pkr']:,}" if order.get("delivery_fee_pkr") else \
            " + free delivery" if order.get("delivery_fee_pkr") == 0 and kind == "delivery" else ""
        if order.get("points"):
            fee += f" − 🎁 {order['points']['used']:,} points"
        if (order.get("delivery") or {}).get("area"):
            fee += f" · 📍 {order['delivery']['area']}" + (f" (~{order['delivery_minutes']} min ride)"
                                                          if order.get("delivery_minutes") else "")
        st.markdown(f'<span class="ut-total">PKR {order["subtotal_pkr"]:,}</span>'
                    f'<span class="ut-muted">{_esc(fee)} · {_esc(order.get("payment", {}).get("method", ""))}</span>',
                    unsafe_allow_html=True)
        if calling:
            st.checkbox("I called the customer and they confirmed", key=f"{no}_called")
        extra = [x for x in ("print" if order["status"] in (svc.CONFIRMED, svc.READY) else None,
                             "reject" if reject else None, "cancel" if cancel else None) if x]
        cols = st.columns(len(buttons) + len(extra) or 1)
        for col, (label, status) in zip(cols, buttons):
            leaving = status == (svc.OUT_FOR_DELIVERY if kind == "delivery" else svc.COMPLETED) and order["status"] == svc.READY
            col.button(label, key=f"{no}_{status}", on_click=act, args=(no, status), type="primary",
                       use_container_width=True,
                       disabled=(order["status"] == svc.PENDING and status == svc.CONFIRMED
                                 and not dys.ready_for_orders(st.session_state.db, order["branch_id"]))
                       or (calling and status == svc.CONFIRMED and not st.session_state.get(f"{no}_called"))
                       or (paying_online and leaving))
        rest = cols[len(buttons):]
        for col, what in zip(rest, extra):
            if what == "print":
                col.button("🖨 Ticket" + (" again" if order.get("kitchen_printed_at") else ""), key=f"{no}_print",
                           on_click=print_ticket, args=(no,), use_container_width=True)
                continue
            status, title = (svc.REJECTED, "Reject") if what == "reject" else (svc.CANCELLED, "Cancel order")
            with col.popover(title, use_container_width=True):
                key = f"{no}_{status}_reason"
                st.selectbox("Reason", REJECT_REASONS, key=f"{key}_choice")
                st.text_input("Details (optional)", key=f"{key}_text")
                st.button(f"Confirm: {title.lower()}", key=f"{no}_{status}_go", on_click=act, args=(no, status, key),
                          type="primary")


def card_grid(orders: list, per_row: int, draw) -> None:
    """Orders as cards side by side (fewer long scrolls on a wide screen)."""
    for start in range(0, len(orders), per_row):
        cols = st.columns(per_row)
        for col, order in zip(cols, orders[start:start + per_row]):
            with col:
                draw(order)


# ---------------------------------------------------------------- views
def view_new(db, branch_id, now) -> None:
    if not dys.ready_for_orders(db, branch_id):
        st.warning("💰 **The day has not been started.** Orders wait here and can be accepted after Start Day.")
        if allowed("day.manage"):
            st.button("Go to Start Day", key="new_start_day", on_click=go_to, args=("Day Close",), type="primary")
        else:
            st.caption("Ask the cashier or a manager to start the day.")
    pending = svc.list_orders(db, branch_id=branch_id, statuses=[svc.PENDING], oldest_first=True)
    if not pending:
        st.info("No new orders. New orders from the chat, the app and WhatsApp appear here, oldest first.")
    card_grid(pending, 3, lambda order: order_card(order, now, [("Accept", svc.CONFIRMED)],
                                                   reject=allowed("orders.accept")))


def view_kitchen(db, branch_id, now) -> None:
    cooking = svc.list_orders(db, branch_id=branch_id, statuses=[svc.CONFIRMED], oldest_first=True)
    ready = svc.list_orders(db, branch_id=branch_id, statuses=[svc.READY], oldest_first=True)
    to_make = Counter()
    for order in cooking:
        for ln in order["lines"]:
            to_make[ln["item_name"]] += ln["qty"]
    if to_make:
        st.caption("Still to make: " + " · ".join(f"{qty} × {name}" for name, qty in to_make.most_common()))
    autoprint_toggle()
    left, right = st.columns(2)
    with left:
        st.subheader(f"🔥 Cooking ({len(cooking)})")
        if not cooking:
            st.caption("Nothing cooking. Accepted orders appear here, oldest first.")
        for order in cooking:
            order_card(order, now, [("Ready", svc.READY)], cancel=allowed("orders.cancel"))
    with right:
        st.subheader(f"✅ Ready ({len(ready)})")
        if not ready:
            st.caption("Nothing waiting to be handed over.")
        for order in ready:
            order_card(order, now, [("Undo: back to cooking", svc.CONFIRMED)])


def view_handover(db, branch_id, now) -> None:
    ready = svc.list_orders(db, branch_id=branch_id, statuses=[svc.READY], oldest_first=True)
    out = svc.list_orders(db, branch_id=branch_id, statuses=[svc.OUT_FOR_DELIVERY], oldest_first=True)
    left, right = st.columns(2)
    with left:
        st.subheader(f"✅ Ready ({len(ready)})")
        if not ready:
            st.caption("Nothing ready yet. Orders marked Ready in the kitchen appear here.")
        for order in ready:
            if order["order_type"] == "delivery":
                order_card(order, now, [("Out for delivery", svc.OUT_FOR_DELIVERY)])
            else:
                label = "Served" if order["order_type"] == "dine_in" else "Handed over"
                order_card(order, now, [(label, svc.COMPLETED)])
    with right:
        st.subheader(f"🛵 Out for delivery ({len(out)})")
        if not out:
            st.caption("No riders on the road.")
        for order in out:
            order_card(order, now, [("Delivered", svc.COMPLETED)])


# ---------------------------------------------------------------- Riders (app/riders.py, docs/RIDERS.md)
def rider_hand_in(branch_id: str, phone: str) -> None:
    ss, k = st.session_state, f"hand_{phone}"
    try:
        guard("payments.take")
        chosen = ss.get(f"{k}_orders") or []
        owed = sum(o["amount"] for r in rdr.outstanding(ss.db, branch_id) if r["phone"] == phone
                   for o in r["orders"] if o["order_no"] in chosen)
        counted = ss.get(f"{k}_cash")
        if counted is None:
            raise rdr.RiderError("Count the cash and type the amount first.")
        d = rdr.hand_in(ss.db, branch_id=branch_id, phone=phone, order_nos=chosen, counted=counted, note=ss.get(f"{k}_note"),
                        approved_by=_approval(k, "cash_out.approve") if counted < owed else None, by=_staff())
        flash("success", f"{d['name']}: PKR {d['counted']:,} received for {len(d['order_nos'])} orders."
              + (f" Difference PKR {d['difference']:,}." if d["difference"] else " Exact."))
        for x in ("orders", "cash", "note"):
            ss.pop(f"{k}_{x}", None)
    except (rdr.RiderError, stf.StaffError, ApprovalError, dys.DayError) as exc:
        flash("error", str(exc))


def rider_card(order_no: str) -> None:
    ss = st.session_state
    try:
        guard("payments.take")
        rdr.confirm_card(ss.db, order_no, reference=ss.get(f"slip_{order_no}"), by=_staff())
        flash("success", f"{order_no}: card payment recorded.")
    except (rdr.RiderError, stf.StaffError) as exc:
        flash("error", str(exc))


def rider_add() -> None:
    ss = st.session_state
    try:
        guard("riders.manage")
        r = rdr.add(ss.db, name=ss.get("rn_name"), phone=ss.get("rn_phone"), pin=ss.get("rn_pin"),
                    branch_ids=ss.get("rn_branches"), by=_staff())
        flash("success", f"{r['name']} added. They log in with {r['phone_text']} (or their name) and the PIN you set.")
        for x in ("rn_name", "rn_phone"):
            ss.pop(x, None)
    except (rdr.RiderError, stf.StaffError) as exc:
        flash("error", str(exc))
    finally:
        ss.pop("rn_pin", None)


def rider_save(phone: str) -> None:
    ss, k = st.session_state, f"re_{phone}"
    try:
        guard("riders.manage")
        keep = [b for b in next(r for r in rdr.list_riders(ss.db, active_only=False) if r["phone"] == phone)["branch_ids"]
                if not stf.can_use_branch(ss.get("me"), b)]          # branches this person cannot see stay as they are
        r = rdr.update(ss.db, phone, name=ss.get(f"{k}_name"), branch_ids=(ss.get(f"{k}_branches") or []) + keep,
                       active=ss.get(f"{k}_active"), new_pin=ss.get(f"{k}_pin") or None, by=_staff())
        flash("success", f"{r['name']} saved.")
    except (rdr.RiderError, stf.StaffError) as exc:
        flash("error", str(exc))
    finally:
        ss.pop(f"{k}_pin", None)


def view_riders(db, branch_id, now) -> None:
    held = rdr.outstanding(db, branch_id)
    on_road = Counter((o.get("rider") or {}).get("name") or "No rider chosen" for o in
                      svc.list_orders(db, branch_id=branch_id, statuses=[svc.OUT_FOR_DELIVERY]))
    a, b, c = st.columns(3)
    a.metric("On the road", sum(on_road.values()))
    b.metric("Cash with riders", f"PKR {sum(r['cash'] for r in held):,}")
    c.metric("Card slips to confirm", sum(len(r["cards"]) for r in held))
    if on_road:
        st.caption("Out now: " + " · ".join(f"{n} ({k})" for n, k in on_road.items()))

    st.subheader("Cash to hand in")
    if allowed("payments.take"):
        if held and dys.current_day(db, branch_id) is None:
            st.warning("Start the day first (Day Close screen). The cash goes into the drawer of an open day.")
        if not held:
            st.caption("No rider is holding any money.")
        for r in held:
            k = f"hand_{r['phone']}"
            with st.container(border=True):
                st.markdown(f"**{r['name']}** · {rdr.local_phone(r['phone'])} · cash **PKR {r['cash']:,}**")
                if r["orders"]:
                    amounts = {o["order_no"]: o for o in r["orders"]}
                    if f"{k}_orders" in st.session_state:          # orders confirmed meanwhile are no longer choices
                        st.session_state[f"{k}_orders"] = [n for n in st.session_state[f"{k}_orders"] if n in amounts]
                    chosen = st.multiselect("Orders", list(amounts), default=None if f"{k}_orders" in st.session_state
                                            else list(amounts), key=f"{k}_orders", format_func=lambda n, m=amounts:
                                            f"{n} · PKR {m[n]['amount']:,}" if n in m else n)
                    owed = sum(amounts[n]["amount"] for n in chosen if n in amounts)
                    x, y = st.columns([1, 2], vertical_alignment="bottom")
                    x.metric("Should be", f"PKR {owed:,}")
                    counted = y.number_input("Cash you counted (PKR)", min_value=0.0, step=50.0, value=None, key=f"{k}_cash")
                    if counted is not None and counted != owed:
                        st.warning(f"PKR {out(abs(money(counted) - money(owed))):,} " + ("missing." if counted < owed else "extra."))
                        st.text_input("Note" + (" (required)" if counted < owed else ""), key=f"{k}_note",
                                      placeholder="e.g. gave wrong change to the customer")
                        if counted < owed:
                            approval_fields(k, "cash_out.approve")
                    st.button("✅ Cash received", key=f"{k}_go", on_click=rider_hand_in, args=(branch_id, r["phone"]),
                              type="primary")
                for o in r["cards"]:
                    x, y, z = st.columns([2, 2, 1], vertical_alignment="bottom")
                    x.markdown(f"{'📲 Raast, check the bank app:' if o.get('online') else '💳'} {o['order_no']} · PKR {o['amount']:,}")
                    y.text_input("Slip number (optional)", key=f"slip_{o['order_no']}")
                    z.button("Slip received", key=f"slip_go_{o['order_no']}", on_click=rider_card, args=(o["order_no"],))
        past = rdr.hand_ins(db, branch_id)
        if past:
            with st.expander("Past hand-ins"):
                st.dataframe([{"When": h["at"][:16].replace("T", " "), "Rider": h["name"], "Orders": len(h["order_nos"]),
                               "Expected": h["expected"], "Counted": h["counted"], "Difference": h["difference"],
                               "Note": h.get("note") or "", "Received by": h["by"]} for h in past], hide_index=True)

    if not allowed("riders.manage"):
        return
    st.subheader("Riders")
    names = {x["_id"]: x["branch_name"] for x in branches}
    if config.CUSTOMER_APP_URL:
        st.caption(f"Riders open this on their phone and log in with their phone number or name, and PIN: "
                   f"{config.CUSTOMER_APP_URL}/#/rider")
    for r in [r for r in rdr.list_riders(db, active_only=False) if set(r["branch_ids"]) & set(names)]:
        k = f"re_{r['phone']}"
        with st.expander(f"{'🟢' if r['active'] else '⚪'} {r['name']} · {r['phone_text']}" + ("" if r["active"] else " · off")):
            st.text_input("Name", value=r["name"], key=f"{k}_name", max_chars=40)
            st.multiselect("Branches", list(names), default=[b for b in r["branch_ids"] if b in names], key=f"{k}_branches",
                           format_func=names.get)
            st.text_input("New PIN (empty = keep the old one)", type="password", key=f"{k}_pin", max_chars=6)
            st.toggle("Can log in and get orders", value=r["active"], key=f"{k}_active")
            st.button("Save", key=f"{k}_save", on_click=rider_save, args=(r["phone"],))
    with st.container(border=True):
        st.markdown("#### ➕ Add a rider")
        a, b = st.columns(2)
        a.text_input("Name", key="rn_name", max_chars=40, placeholder="e.g. Imran")
        b.text_input("Phone number", key="rn_phone", max_chars=20, placeholder="0300 1234567")
        a.text_input("PIN (4 to 6 digits)", type="password", key="rn_pin", max_chars=6)
        b.multiselect("Branches", list(names), default=[branch_id] if "rn_branches" not in st.session_state else None,
                      key="rn_branches", format_func=names.get)
        st.button("Add rider", key="rn_go", on_click=rider_add, type="primary")


def view_today(db, branch_id, now) -> None:
    today = now.date().isoformat()
    rows = svc.list_orders(db, branch_id=branch_id, business_date=today, limit=500)
    done = [o for o in rows if o["status"] == svc.COMPLETED]
    a, b, c, d = st.columns(4)
    a.metric("Orders today", len(rows))
    b.metric("Completed", len(done))
    c.metric("Rejected / cancelled", sum(o["status"] in (svc.REJECTED, svc.CANCELLED) for o in rows))
    d.metric("Completed sales", f"PKR {sum(o['total_pkr'] for o in done):,}")
    if rows:
        st.dataframe([{"Order": o["order_no"], "Time": (o.get("created_at") or "")[11:16],
                       "Type": svc.ORDER_TYPE_LABELS[o["order_type"]], "Customer": o["customer"]["name"],
                       "Status": svc.status_label(o), "Total (PKR)": o["total_pkr"], "Source": o.get("source")}
                      for o in rows], hide_index=True)
    st.caption("Sales here are order totals of completed orders. Money actually taken (with discounts, tips and refunds) "
               "is on the Day Close and Reports screens.")


def booking_line(res: dict) -> str:
    guest = res["guest"]["name"] + (f" · {res['guest']['phone']}" if res["guest"].get("phone") else "")
    tables = ", ".join(f"Table {n}" for n in res["table_nos"])
    return f"**{res['time']}** · {res['party_size']} guests · {tables} · {guest}  \n{res['reservation_no']} · {rsv.STATUS_TEXT[res['status']]}"


def view_floor(db, branch_id, now) -> None:
    tables = rsv.floor(db, branch_id)
    states = Counter(t["state"] for t in tables)
    st.caption(" · ".join(f"{STATE_BADGE[s]} {states[s]}" for s in ("free", "reserved", "occupied", "inactive") if states[s]))
    with st.expander("Seat walk-in guests"):
        a, b = st.columns(2)
        party = a.number_input("Guests", min_value=1, max_value=60, value=2, key="wi_party")
        b.text_input("Name (optional)", key="wi_name")
        table_picker(branch_id, int(party), "wi_pick", "Seat", do_walk_in)
        st.button("Seat now (system picks the table)", key="wi_go", on_click=do_walk_in, args=(branch_id,))
    for i, t in enumerate(tables):
        if i % 4 == 0:                                  # a new row: on a phone the cards then keep their order
            cols = st.columns(4)
        with cols[i % 4].container(border=True, key=f"table_card_{t['table_no']}"):
            st.markdown(f"**{t['label']}** · {t['seats']} seats  \n{STATE_BADGE[t['state']]}")
            seated, nxt = t["seated"], t["next_booking"]
            if seated:
                mins = svc.minutes_since(seated.get("seated_at"), now)
                st.caption(f"{seated['guest']['name']} · {seated['party_size']} guests · {how_long(mins)}")
                st.button("Clear table", key=f"clear_{seated['reservation_no']}_{t['table_no']}", on_click=res_act,
                          args=(seated["reservation_no"], rsv.COMPLETED))
            elif t["open_orders"]:
                st.caption("Dine-in order open: " + ", ".join(t["open_orders"]))
            if nxt and not seated:
                joined = f" · joined: {' + '.join(str(n) for n in nxt['table_nos'])}" if len(nxt["table_nos"]) > 1 else ""
                st.caption(f"Next: {nxt['time']} · {nxt['guest']['name']} · {nxt['party_size']} guests{joined}")
                if t["state"] == "reserved":
                    x, y = st.columns(2)
                    x.button("Seat", key=f"seat_{nxt['reservation_no']}_{t['table_no']}", on_click=res_act,
                             args=(nxt["reservation_no"], rsv.SEATED))
                    if allowed("reservations.manage"):
                        y.button("No-show", key=f"noshow_{nxt['reservation_no']}_{t['table_no']}", on_click=res_act,
                             args=(nxt["reservation_no"], rsv.NO_SHOW))
            elif nxt and seated:
                st.caption(f"Next booking {nxt['time']}")


def view_reservations(db, branch_id, now) -> None:
    rsv.expire_no_shows(db, branch_id=branch_id)
    day = st.date_input("Day", value=now.date(), min_value=now.date() - timedelta(days=30),
                        max_value=now.date() + timedelta(days=config.RES_MAX_DAYS_AHEAD), key="res_day")
    with st.expander("New booking (phone or at the counter)"):
        times = [f"{h:02d}:{m:02d}" for h in range(24) for m in range(0, 60, config.RES_SLOT_MINUTES)]
        a, b, c = st.columns(3)
        when = a.date_input("Date", value=day, key="nb_date")
        at_time = b.selectbox("Time", times, index=times.index("20:00") if "20:00" in times else 0, key="nb_time")
        party = c.number_input("Guests", min_value=1, max_value=60, value=2, key="nb_party")
        d, e = st.columns(2)
        d.text_input("Guest name", key="nb_name")
        e.text_input("Mobile number", key="nb_phone")
        st.text_input("Note (optional)", key="nb_note")
        table_picker(branch_id, int(party), "nb_pick", "Book", do_booking, date=when.isoformat(), time=at_time)
        st.button("Book (system picks the table)", key="nb_go", on_click=do_booking, args=(branch_id,))
    rows = rsv.list_reservations(db, branch_id=branch_id, date=day.isoformat())
    if not rows:
        st.info("No bookings on this day.")
    for res in rows:
        no = res["reservation_no"]
        with st.container(border=True):
            st.markdown(booking_line(res))
            if res.get("note"):
                st.warning(f"Note: {res['note']}")
            if res["status"] == rsv.BOOKED:
                x, y = st.columns(2)
                if allowed("floor.manage"):
                    x.button("Seat", key=f"r_seat_{no}", on_click=res_act, args=(no, rsv.SEATED), type="primary")
                y.button("No-show", key=f"r_noshow_{no}", on_click=res_act, args=(no, rsv.NO_SHOW))
                with st.expander("Cancel booking"):
                    key = f"r_cancel_{no}"
                    st.selectbox("Reason", CANCEL_REASONS, key=f"{key}_choice")
                    st.text_input("Details (optional)", key=f"{key}_text")
                    st.button("Confirm: cancel booking", key=f"{key}_go", on_click=res_act, args=(no, rsv.CANCELLED, key))
            elif res["status"] == rsv.SEATED and allowed("floor.manage"):
                st.button("Clear table", key=f"r_clear_{no}", on_click=res_act, args=(no, rsv.COMPLETED))


# ---------------------------------------------------------------- bills
def _staff() -> str:
    return st.session_state.get("staff_name") or "staff"


def _approval(key: str, permission: str):
    """The logged-in person if they may approve, else the manager username + PIN typed on the form."""
    ss = st.session_state
    try:
        return stf.approve(ss.db, permission, user=ss.get("me"), username=ss.get(f"{key}_mgr"), pin=ss.get(f"{key}_pin"))
    finally:
        ss.pop(f"{key}_pin", None)                      # the PIN is used once and forgotten


def make_bill(order_nos=None, reservation_no=None) -> None:
    ss = st.session_state
    try:
        guard("bills.manage")
        b = bil.create_bill(ss.db, order_nos=order_nos, reservation_no=reservation_no, by=_staff())
        ss["bill_pick"] = b["bill_no"]
        flash("success", f"Bill {b['bill_no']} made: PKR {b['total']:,}.")
    except (bil.BillError, stf.StaffError) as exc:
        flash("error", str(exc))


def bill_discount(bill_no: str, remove: bool = False) -> None:
    ss, k = st.session_state, f"{bill_no}_disc"
    try:
        guard("bills.manage")
        if remove:
            bil.apply_discount(ss.db, bill_no, kind="none", by=_staff())
        else:
            reason = ss.get(f"{k}_reason")
            if ss.get(f"{k}_detail"):
                reason = f"{reason}: {ss[f'{k}_detail']}"
            bil.apply_discount(ss.db, bill_no, kind=ss.get(f"{k}_kind", "percent"), value=ss.get(f"{k}_value"),
                               reason=reason, approved_by=_approval(k, "discounts.approve"), by=_staff())
        flash("success", f"{bill_no}: discount {'removed' if remove else 'applied'}.")
        ss["bill_pick"] = bill_no                          # shows the new amount in the list of open bills too
        for key in (f"{bill_no}_amount", f"{bill_no}_received"):     # the balance changed: start the payment form fresh
            ss.pop(key, None)
    except (bil.BillError, stf.StaffError, ApprovalError) as exc:
        flash("error", str(exc))


def _tip_amount(bill_no: str, amount) -> float:
    ss = st.session_state
    choice = ss.get(f"{bill_no}_tipchoice", "No tip")
    if choice == "Other amount":
        return float(ss.get(f"{bill_no}_tipother") or 0)
    if choice.endswith("%"):
        return out(money(amount) * money(choice[:-1]) / 100)
    return 0


def bill_pay(bill_no: str) -> None:
    ss = st.session_state
    method = {"Cash": "cash", "Card": "card", "Online": "online"}[ss.get(f"{bill_no}_method", "Cash")]
    amount = ss.get(f"{bill_no}_amount")
    try:
        guard("payments.take")
        b = bil.record_payment(ss.db, bill_no, method=method, amount=amount, tip=_tip_amount(bill_no, amount),
                               received=ss.get(f"{bill_no}_received") if method == "cash" else None,
                               reference=ss.get(f"{bill_no}_ref") if method != "cash" else None, by=_staff())
        last = b["payments"][-1]
        change = f" Change: PKR {last['change']:,}." if method == "cash" and last.get("change") else ""
        flash("success", f"{bill_no}: PKR {last['amount']:,} by {bil.METHODS[method]} taken.{change} "
                         + ("Bill is fully PAID." if b["status"] == bil.PAID else f"Still to pay: PKR {b['balance']:,}."))
        if b["status"] == bil.PAID and _print_settings(b.get("branch_id"))["auto_print_bill"]:
            print_bill(bill_no)                       # "Auto-print the bill" is on (Printing screen)
        for key in (f"{bill_no}_amount", f"{bill_no}_received", f"{bill_no}_ref", f"{bill_no}_tipother"):
            ss.pop(key, None)
    except (bil.BillError, dys.DayError, stf.StaffError) as exc:
        flash("error", str(exc))


def bill_void(bill_no: str) -> None:
    ss, k = st.session_state, f"{bill_no}_void"
    reason = ss.get(f"{k}_reason")
    if ss.get(f"{k}_detail"):
        reason = f"{reason}: {ss[f'{k}_detail']}"
    try:
        guard("bills.manage")
        b = bil.void_bill(ss.db, bill_no, reason=reason, approved_by=_approval(k, "voids.approve"), by=_staff())
        refunded = sum(r["amount"] + r.get("tip", 0) for r in b.get("refunds", []))
        flash("success", f"{bill_no} is void." + (f" Refund PKR {refunded:,} to the customer." if refunded else ""))
        ss.pop("bill_pick", None)
    except (bil.BillError, dys.DayError, stf.StaffError, ApprovalError) as exc:
        flash("error", str(exc))


def bill_credit(bill_no: str, credit_id: str) -> None:
    try:
        guard("bills.manage")
        b = cmp.apply_credit(st.session_state.db, bill_no, credit_id, by=_staff())
        flash("success", f"Complaint credit applied: PKR {b['discount']['amount']:,} off. To pay: PKR {b['balance']:,}.")
    except (cmp.ComplaintError, bil.BillError, stf.StaffError) as exc:
        flash("error", str(exc))


def bill_points_do(bill_no: str, what: str, phone: str | None = None) -> None:
    """what: "add" the customer to the bill, "use" their points, "remove" the points again (app/loyalty.py)."""
    ss = st.session_state
    try:
        guard("bills.manage")
        if what == "add":
            m = loy.link_bill(ss.db, bill_no, ss.get(f"{bill_no}_pts_phone"), by=_staff())
            flash("success", f"{m['name'] or m['phone']} added to {bill_no}: this bill earns points. Balance: {m['points']:,}.")
        elif what == "use":
            b = loy.use_on_bill(ss.db, bill_no, phone, int(ss.get(f"{bill_no}_pts_n") or 0), by=_staff())
            flash("success", f"{b['points_staff']['points']:,} points used on {bill_no}. To pay: PKR {b['balance']:,}.")
        else:
            loy.remove_from_bill(ss.db, bill_no, by=_staff())
            flash("success", f"{bill_no}: the points went back to the customer.")
        ss["bill_pick"] = bill_no                          # shows the new amount in the list of open bills too
        for key in (f"{bill_no}_amount", f"{bill_no}_received", f"{bill_no}_pts_n"):   # the balance changed: fresh form
            ss.pop(key, None)
    except (loy.LoyaltyError, bil.BillError, stf.StaffError) as exc:
        flash("error", str(exc))


def bill_points_box(bill: dict) -> None:
    """Loyalty points on a bill: who earns, and money off with points (before the first payment; docs/LOYALTY.md)."""
    db, no = st.session_state.db, bill["bill_no"]
    if bill["status"] == bil.VOID or not (loy.is_on(db) or bill.get("points")):
        return
    members, staff_points = loy.bill_members(db, bill), bill.get("points_staff")
    title = "🎁 Points" + (f" ({bill['points']:,} used)" if bill.get("points") else
                          f" ({members[0]['points']:,} available)" if members else "")
    with st.expander(title):
        open_bill = bill["status"] == bil.UNPAID and not bill.get("payments")
        if not members:
            st.caption("Does the guest have an app account, or do they order on WhatsApp? Add their number: this bill then "
                       "earns points, and they can use their points here.")
            a, b = st.columns([3, 2], vertical_alignment="bottom")
            a.text_input("Customer's mobile number", key=f"{no}_pts_phone", placeholder="0300 1234567")
            b.button("Add customer", key=f"{no}_pts_add", on_click=bill_points_do, args=(no, "add"), use_container_width=True)
        for m in members:
            st.markdown(f"**{m['name'] or 'Customer'}** · {svc.mask_phone(m['phone'])} · balance {m['points']:,} points")
            most = loy.usable_on_bill(db, bill, m["phone"])
            if staff_points or not open_bill:
                continue
            if loy.is_locked(db, m["phone"]):
                st.caption("Earned on WhatsApp before the app account was made: the customer must send us a WhatsApp message "
                           "from this number first.")
            elif most:
                a, b = st.columns([3, 2], vertical_alignment="bottom")
                a.number_input("Points to use (1 point = PKR 1)", min_value=1, max_value=most, value=most, step=10,
                               key=f"{no}_pts_n")
                b.button("Use points", key=f"{no}_pts_use_{m['phone']}", on_click=bill_points_do, args=(no, "use", m["phone"]),
                         use_container_width=True)
                st.caption("Only for the customer who is here: ask to see the points in their app or on WhatsApp.")
            else:
                st.caption(f"Points can be used from {config.LOYALTY_MIN_POINTS:,}, for at most "
                           f"{config.LOYALTY_MAX_PERCENT:g}% of the food.")
        if staff_points and open_bill:
            st.button(f"Take the {staff_points['points']:,} points off again", key=f"{no}_pts_rm", on_click=bill_points_do,
                      args=(no, "remove"))


def approval_fields(key: str, permission: str) -> None:
    """A manager approves by being logged in, or by typing their username + PIN here (the cashier never learns it)."""
    if allowed(permission):
        st.caption(f"✅ Approved by you ({_staff()}).")
        return
    st.caption("Needs a manager: ask them to type their username and PIN here.")
    a, b = st.columns(2)
    a.text_input("Manager username", key=f"{key}_mgr")
    b.text_input("Manager PIN", type="password", key=f"{key}_pin")


def _bill_payment_index(bill: dict) -> int:
    """Start the payment method on what the customer chose in the chat (cash / card / online)."""
    try:
        choices = {(svc.get_order(st.session_state.db, n).get("payment") or {}).get("choice") for n in bill.get("order_nos", [])}
    except Exception:
        return 0
    return {"card": 1, "online": 2}.get(choices.pop(), 0) if len(choices) == 1 else 0


def _follow(key: str, value) -> None:
    """A number box that starts at `value` and is filled in again when `value` changes (a discount, points, a payment).
    It is SET, not only given as a default: the browser keeps showing the old number when just the default changes."""
    ss = st.session_state
    if key not in ss or ss.get(f"{key}_from") != value:
        ss[key] = float(value)
    ss[f"{key}_from"] = value


def bill_panel(bill: dict, day_open: bool) -> None:
    no = bill["bill_no"]
    left, right = st.columns([5, 4])
    with left:
        st.code(bil.receipt_text(bill), language=None)
        a, b = st.columns(2)
        a.download_button("Download receipt", bil.receipt_text(bill), file_name=f"{no}.txt", key=f"{no}_dl")
        b.button("🖨 Print bill", key=f"{no}_print", on_click=print_bill, args=(no,),
                 help=f"For the receipt printer ({config.PRINT_PAPER_MM} mm).")
        if bill.get("delivery_fee_note"):
            st.caption(bill["delivery_fee_note"])
    with right:
        st.metric("Still to pay (PKR)", f"{bill['balance']:,}", help=f"Total {bill['total']:,} · paid {bill['paid']:,}")
        if bill["status"] == bil.UNPAID and not bill.get("payments") and not bill.get("discount"):
            for credit in cmp.credits_for_bill(st.session_state.db, bill):
                st.info(f"🎁 This customer has a complaint credit: **PKR {credit['amount_pkr']:,}** "
                        f"({credit['complaint_no']}, approved by {credit['approved_by']}, valid until {credit['valid_until']}).")
                st.button("Apply the credit to this bill", key=f"{no}_credit_{credit['_id']}", on_click=bill_credit,
                          args=(no, credit["_id"]))
        bill_points_box(bill)
        if bill["status"] == bil.UNPAID and not bill.get("payments"):
            with st.expander("Discount" + (f" (now {bill['discount']['amount']:,})" if bill.get("discount") else "")):
                k = f"{no}_disc"
                a, b = st.columns(2)
                a.radio("Type", ["percent", "amount"], key=f"{k}_kind", horizontal=True,
                        format_func=lambda x: "%" if x == "percent" else "PKR")
                b.number_input("Value", min_value=0.0, step=5.0, key=f"{k}_value")
                c, d = st.columns(2)
                c.selectbox("Reason", DISCOUNT_REASONS, key=f"{k}_reason")
                d.text_input("Details (optional)", key=f"{k}_detail")
                approval_fields(k, "discounts.approve")
                x, y = st.columns(2)
                x.button("Apply discount", key=f"{k}_go", on_click=bill_discount, args=(no,))
                if bill.get("discount"):
                    y.button("Remove discount", key=f"{k}_rm", on_click=bill_discount, args=(no, True))
        if not allowed("payments.take"):
            st.info("Print the bill for the guest. The cashier takes the payment.")
        elif not day_open:
            st.warning("Start Day (Day Close screen) before taking payments.")
        else:
            method = st.radio("Payment method", ["Cash", "Card", "Online"], key=f"{no}_method", horizontal=True,
                              index=_bill_payment_index(bill))
            _follow(f"{no}_amount", bill["balance"])
            amount = st.number_input("Amount towards the bill (PKR)", min_value=0.0, max_value=float(bill["balance"]),
                                     step=10.0, key=f"{no}_amount")
            tips = ["No tip", *[f"{p}%" for p in config.TIP_PRESETS], "Other amount"]
            choice = st.selectbox("Tip", tips, key=f"{no}_tipchoice")
            if choice == "Other amount":
                st.number_input("Tip (PKR)", min_value=0.0, step=10.0, key=f"{no}_tipother")
            tip = _tip_amount(no, amount)
            if method == "Cash":
                _follow(f"{no}_received", amount + tip)
                received = st.number_input("Cash received (PKR)", min_value=0.0, step=100.0,
                                           key=f"{no}_received")
                st.caption(f"Change to give back: **PKR {max(0, out(money(received) - money(amount) - money(tip))):,}**"
                           + (f" (incl. tip {tip:,})" if tip else ""))
            else:
                st.text_input("Card slip / transfer reference (optional)", key=f"{no}_ref")
            st.button(f"Take payment: PKR {out(money(amount) + money(tip)):,}", key=f"{no}_pay", on_click=bill_pay,
                      args=(no,), type="primary")
        parts = st.number_input("Split equally between", min_value=1, max_value=30, value=1, key=f"{no}_parts")
        if parts > 1:
            shares = bil.split(st.session_state.db, no, int(parts))
            st.caption("Each person pays: " + " · ".join(f"PKR {s:,}" for s in shares)
                       + ". Take one payment per person (any method).")
        with st.expander("Void bill"):
            k = f"{no}_void"
            a, b = st.columns(2)
            a.selectbox("Reason", VOID_REASONS, key=f"{k}_reason")
            b.text_input("Details (optional)", key=f"{k}_detail")
            approval_fields(k, "voids.approve")
            if bill.get("payments"):
                st.caption("Money already taken will be refunded and recorded in today's Day Close.")
            st.button("Confirm: void this bill", key=f"{k}_go", on_click=bill_void, args=(no,))


def view_bills(db, branch_id, now) -> None:
    day_open = dys.current_day(db, branch_id) is not None
    if not day_open:
        st.warning("The day has not been started at this branch: bills can be made, but payments wait for **Start Day** "
                   "(Day Close screen).")
    ready = bil.unbilled_orders(db, branch_id)
    st.subheader(f"Ready to bill ({len(ready)})")
    with st.container(border=True):
        tables: dict = {}
        for o in ready:
            if o.get("reservation_no"):
                tables.setdefault(o["reservation_no"], []).append(o)
        for res_no, group in tables.items():
            nos = ", ".join(str(n) for n in sorted({o["table_no"] for o in group if o.get("table_no")}))
            total = sum(o["subtotal_pkr"] for o in group)
            c1, c2 = st.columns([5, 1], vertical_alignment="center")
            c1.markdown(f"🍽️ **Table {nos}** · {group[0]['customer']['name']} · {len(group)} order(s) · PKR {total:,}")
            c2.button("Bill table", key=f"billres_{res_no}", on_click=make_bill, kwargs={"reservation_no": res_no})
        for o in ready:
            if o.get("reservation_no"):
                continue
            c1, c2 = st.columns([5, 1], vertical_alignment="center")
            c1.markdown(f"{TYPE_ICON.get(o['order_type'], '')} **{o['order_no']}** · {svc.ORDER_TYPE_LABELS[o['order_type']]} · "
                        f"{o['customer']['name']} · PKR {o['total_pkr']:,} · {svc.status_label(o)}")
            c2.button("Bill", key=f"bill_{o['order_no']}", on_click=make_bill, kwargs={"order_nos": [o["order_no"]]})
        if not ready:
            st.caption("Nothing waiting. New orders appear here until they are billed.")

    open_bills = bil.list_bills(db, branch_id=branch_id, statuses=list(bil.OPEN_BILL_STATUSES))
    st.subheader(f"Open bills ({len(open_bills)})")
    if open_bills:
        labels = {b["bill_no"]: f"{b['bill_no']} · {b['customer']} · PKR {b['balance']:,} to pay"
                  + (" (part paid)" if b["status"] == bil.PARTIALLY_PAID else "") for b in open_bills}
        if st.session_state.get("bill_pick") not in labels:
            st.session_state["bill_pick"] = open_bills[0]["bill_no"]
        pick = st.selectbox("Work on bill", list(labels), format_func=labels.get, key="bill_pick")
        bill_panel(bil.get_bill(db, pick), day_open)
    else:
        st.caption("No open bills.")

    done = [b for b in bil.list_bills(db, branch_id=branch_id, business_date=now.date().isoformat(), limit=200)
            if b["status"] in (bil.PAID, bil.VOID)]
    if done:
        st.subheader("Paid and void today")
        st.dataframe([{"Bill": b["bill_no"], "Customer": b["customer"], "Total (PKR)": b["total"], "Tips": b["tips"],
                       "Paid with": ", ".join(sorted({bil.METHODS[p["method"]] for p in b["payments"]})),
                       "Status": b["status"]} for b in done], hide_index=True)


# ---------------------------------------------------------------- day close
def day_start(branch_id: str) -> None:
    ss = st.session_state
    try:
        guard("day.start" if stf.can(ss.db, ss.get("me"), "day.start", ss.get("branch_id")) else "day.manage")
        d = dys.start_day(ss.db, branch=branch_id, opening_float=ss.get("day_float", 0), by=_staff())
        flash("success", f"Day {d['day_no']} started with PKR {d['opening_float']:,} in the drawer.")
    except (dys.DayError, stf.StaffError) as exc:
        flash("error", str(exc))


def day_move(branch_id: str) -> None:
    ss = st.session_state
    reason = ss.get("mv_reason")
    try:
        guard("day.manage")
        kind = ss.get("mv_kind", "IN")
        dys.add_cash_move(ss.db, branch_id=branch_id, kind=kind, amount=ss.get("mv_amount"), reason=reason,
                          approved_by=_approval("mv", "cash_out.approve") if kind == "OUT" else None, by=_staff())
        flash("success", f"Cash {kind.lower()} recorded.")
        for key in ("mv_amount", "mv_reason"):
            ss.pop(key, None)
    except (dys.DayError, stf.StaffError, ApprovalError) as exc:
        flash("error", str(exc))


def day_count(day_no: str) -> None:
    st.session_state[f"counted_{day_no}"] = float(st.session_state.get(f"count_input_{day_no}") or 0)


def day_close(branch_id: str, day_no: str) -> None:
    ss = st.session_state
    try:
        guard("day.manage")
        d = dys.close_day(ss.db, branch_id=branch_id, counted_cash=ss[f"counted_{day_no}"],
                          float_left=ss.get(f"float_left_{day_no}"), note=ss.get(f"close_note_{day_no}"), by=_staff())
        flash("success", f"Day {d['day_no']} closed. Over/short: PKR {d['over_short']:,}. To bank: PKR {d['to_bank']:,}.")
    except (dys.DayError, stf.StaffError) as exc:
        flash("error", str(exc))


def start_day_form(branch_id: str) -> None:
    st.number_input("Opening cash in the drawer (PKR)", min_value=0.0, value=float(config.DEFAULT_FLOAT_PKR), step=500.0,
                    key="day_float")
    st.button("Start Day", key="day_start", on_click=day_start, args=(branch_id,), type="primary")


def view_start_day(db, branch_id, now) -> None:
    """The only screen a cashier has before the day is started."""
    if dys.current_day(db, branch_id):                     # somebody else started it meanwhile
        st.rerun()
    st.info("Count the cash in the drawer and start the day. Your other screens open after that.")
    start_day_form(branch_id)


def view_day(db, branch_id, now) -> None:
    day = dys.current_day(db, branch_id)
    if day is None:
        st.info("The day has not been started. Count the cash in the drawer and start the day; accepting orders and taking "
                "payments need an open day.")
        start_day_form(branch_id)
    else:
        no = day["day_no"]
        st.markdown(f"**{no}** · opened {day['opened_at'][11:16]} on {day['business_date']} by {day['opened_by']} · "
                    f"opening cash PKR {day['opening_float']:,}")
        totals = dys.day_totals(db, day)
        a, b, c, d, e = st.columns(5)
        a.metric("Net sales", f"{totals['net_sales']:,}")
        b.metric("Cash", f"{totals['sales_by_method']['cash']:,}")
        c.metric("Card", f"{totals['sales_by_method']['card']:,}")
        d.metric("Online", f"{totals['sales_by_method']['online']:,}")
        e.metric("Tips", f"{totals['tips']:,}")
        st.caption(f"Bills paid {totals['bills_paid']} · discounts PKR {totals['discounts']:,} · points used {totals['points']:,} · voids {totals['bills_voided']} · "
                   f"refunds PKR {sum(totals['refunds_by_method'].values()):,}"
                   + (f" (+ tips refunded {totals['tips_refunded']:,})" if totals["tips_refunded"] else ""))
        waiting = dys.open_bills(db, branch_id)
        if waiting["partly_paid"]:
            st.error("Partly paid bills (finish or void them before closing): " + ", ".join(waiting["partly_paid"]))
        if waiting["unpaid"]:
            st.warning("Unpaid bills: " + ", ".join(waiting["unpaid"]))
        held = [r for r in rdr.outstanding(db, branch_id) if r["cash"]]
        if held:
            st.warning("🏍️ Cash still with riders, NOT in the drawer: " + ", ".join(
                f"{r['name']} PKR {r['cash']:,} ({len(r['orders'])} orders)" for r in held)
                + ". Confirm it on the **Riders** screen before you count the drawer.")

        with st.expander("Cash in / cash out"):
            moves = dys.cash_moves(db, no)
            if moves:
                st.dataframe([{"Time": m["at"][11:16], "In/Out": m["kind"], "PKR": m["amount"], "Reason": m["reason"],
                               "By": m["by"], "Approved by": m.get("approved_by") or ""} for m in moves], hide_index=True)
            x, y = st.columns(2)
            kind = x.radio("Cash", ["IN", "OUT"], key="mv_kind", horizontal=True,
                           format_func=lambda k: "Put in" if k == "IN" else "Take out")
            y.number_input("Amount (PKR)", min_value=0.0, step=100.0, key="mv_amount")
            st.text_input("Reason", key="mv_reason", placeholder="e.g. more change from the bank / paid the ice supplier")
            if kind == "OUT":
                approval_fields("mv", "cash_out.approve")
            st.button("Record", key="mv_go", on_click=day_move, args=(branch_id,))

        st.subheader("Close Day")
        counted = st.session_state.get(f"counted_{no}")
        if counted is None:
            st.caption("Blind count: count all the cash in the drawer (opening cash included) and enter it. "
                       "The expected amount is shown only after you enter your count.")
            st.number_input("Cash counted (PKR)", min_value=0.0, step=100.0, key=f"count_input_{no}")
            st.button("Enter count", key=f"count_go_{no}", on_click=day_count, args=(no,), type="primary")
        else:
            expected = totals["expected_cash"]
            diff = out(money(counted) - money(expected))
            p, q, r = st.columns(3)
            p.metric("Counted", f"{out(counted):,}")
            q.metric("Expected", f"{expected:,}")
            r.metric("Over / short", f"{diff:,}", delta=None if diff == 0 else ("over" if diff > 0 else "short"),
                     delta_color="off")
            st.caption("Expected = opening cash + cash sales + cash tips − cash refunds + cash in − cash out. "
                       "The count is locked once entered.")
            st.number_input("Cash to leave in the drawer for the next day (PKR)", min_value=0.0, max_value=float(counted),
                            value=float(min(counted, day["opening_float"])), step=500.0, key=f"float_left_{no}")
            st.text_input("Note" + (" (required: the drawer is over/short)" if abs(diff) > config.CASH_TOLERANCE_PKR else ""),
                          key=f"close_note_{no}")
            st.button("Close Day", key=f"close_go_{no}", on_click=day_close, args=(branch_id, no), type="primary")

    history = [d for d in dys.list_days(db, branch_id, limit=10) if d["status"] == dys.CLOSED]
    if history:
        st.subheader("Past days")
        st.dataframe([{"Day": d["day_no"], "Date": d["business_date"], "Closed": (d.get("closed_at") or "")[:16].replace("T", " "),
                       "Net sales": d["totals"]["net_sales"], "Tips": d["totals"]["tips"], "Expected cash": d["expected_cash"],
                       "Counted": d["counted_cash"], "Over/short": d["over_short"], "To bank": d["to_bank"],
                       "With riders": sum(r["cash"] for r in d.get("rider_cash_at_close") or []),
                       "Note": d.get("note") or ""} for d in history], hide_index=True)


# ---------------------------------------------------------------- inventory: stock, purchasing, stock count (docs/INVENTORY.md)
def _ing_label(rows: list):
    names = {r["ingredient_id"]: f"{r['name']} ({r['available']} {r['unit'] or ''} free)" for r in rows}
    return lambda i: names.get(i, i)


def _optional_approval(key: str, permission: str):
    """Big wastage/corrections only: the logged-in manager, or a manager's username + PIN if typed, else nothing."""
    ss = st.session_state
    if allowed(permission) or ss.get(f"{key}_mgr"):
        return _approval(key, permission)
    ss.pop(f"{key}_pin", None)
    return None


def inv_waste(branch_id: str) -> None:
    ss = st.session_state
    try:
        guard("inventory.waste")
        m = inv.record_wastage(ss.db, branch=branch_id, ingredient_id=ss.get("iw_ing"), quantity=ss.get("iw_qty"),
                               reason=ss.get("iw_reason"), detail=ss.get("iw_detail"), by=_staff(),
                               approved_by=_optional_approval("iw", "inventory.approve"))
        flash("success", f"Wastage recorded ({m['movement_id']}): {m['qty_signed']} {m['unit'] or ''}, PKR {-m['value_pkr']:,}.")
        for key in ("iw_qty", "iw_detail"):
            ss.pop(key, None)
    except (inv.InventoryError, stf.StaffError, ApprovalError) as exc:
        flash("error", str(exc))


def inv_adjust(branch_id: str) -> None:
    ss = st.session_state
    try:
        guard("inventory.waste")
        change = ss.get("ia_qty") or 0
        if ss.get("ia_dir") == "Remove":
            change = -change
        m = inv.adjust_stock(ss.db, branch=branch_id, ingredient_id=ss.get("ia_ing"), change=change,
                             reason=ss.get("ia_reason"), detail=ss.get("ia_detail"), by=_staff(),
                             approved_by=_optional_approval("ia", "inventory.approve"))
        flash("success", f"Stock corrected ({m['movement_id']}): {m['qty_signed']:+} {m['unit'] or ''}.")
        for key in ("ia_qty", "ia_detail"):
            ss.pop(key, None)
    except (inv.InventoryError, stf.StaffError, ApprovalError) as exc:
        flash("error", str(exc))


def view_stock(db, branch_id, now) -> None:
    data = inv.stock_view(db, branch_id)
    t = data["totals"]
    a, b, c, d = st.columns(4)
    a.metric("Ingredients", t["items"])
    b.metric("Stock value (PKR)", f"{t['value']:,}")
    c.metric("Low: reorder", t["reorder"])
    d.metric("Out", t["out"])
    dishes = inv.affected_dishes(db, branch_id)
    if dishes:
        with st.container(border=True):
            st.markdown("**Dishes affected by stock** (the chatbot and the order screens see the same numbers)")
            st.dataframe([{"Dish": x["dish"], "Portions left": x["portions_left"], "Status": x["status"],
                           "Because of": x["because_of"]} for x in dishes], hide_index=True)
    x, y, z = st.columns([2, 2, 3])
    cat = x.selectbox("Category", ["All"] + data["categories"], key="st_cat")
    status = y.selectbox("Status", ["All", "Low: reorder", "Out"], key="st_status")
    search = z.text_input("Search", key="st_search", placeholder="e.g. chicken").strip()
    view = inv.stock_view(db, branch_id, category=None if cat == "All" else cat,
                          status={"All": None, "Low: reorder": inv.REORDER, "Out": inv.OUT}[status], search=search or None)
    badge = {inv.OK: "🟢 OK", inv.REORDER: "🟡 Low", inv.OUT: "🔴 Out"}
    st.dataframe([{"Ingredient": r["name"], "Category": r["category"], "On hand": r["on_hand"], "Held for orders": r["reserved"],
                   "Available": r["available"], "Unit": r["unit"], "Reorder at": r["reorder_level"],
                   "Status": badge[r["status"]], "Value (PKR)": r["value"], "Supplier": r["supplier"]} for r in view["rows"]],
                 hide_index=True, height=420)
    rows = data["rows"]
    ids = [r["ingredient_id"] for r in sorted(rows, key=lambda r: r["name"])]
    if allowed("inventory.waste"):
        with st.expander("🗑️ Record wastage"):
            p, q = st.columns([3, 1])
            p.selectbox("Ingredient", ids, format_func=_ing_label(rows), key="iw_ing")
            q.number_input("Quantity", min_value=0.0, step=0.1, key="iw_qty")
            p2, q2 = st.columns([2, 3])
            p2.selectbox("Reason", inv.WASTE_REASONS, key="iw_reason")
            q2.text_input("What happened (needed for 'Other')", key="iw_detail")
            _approval_hint("iw")
            st.button("Record wastage", key="iw_go", on_click=inv_waste, args=(branch_id,), type="primary")
        with st.expander("✏️ Correct stock (with a reason)"):
            p, q, r_ = st.columns([3, 1, 1])
            p.selectbox("Ingredient", ids, format_func=_ing_label(rows), key="ia_ing")
            q.radio("Add / remove", ["Add", "Remove"], key="ia_dir")
            r_.number_input("Quantity", min_value=0.0, step=0.1, key="ia_qty")
            p2, q2 = st.columns([2, 3])
            p2.selectbox("Reason", inv.ADJUST_REASONS, key="ia_reason")
            q2.text_input("Details", key="ia_detail")
            _approval_hint("ia")
            st.button("Save correction", key="ia_go", on_click=inv_adjust, args=(branch_id,))
    with st.expander("📜 History of one ingredient"):
        pick = st.selectbox("Ingredient", ids, format_func=_ing_label(rows), key="ih_ing")
        moves = inv.list_movements(db, branch_id, ingredient_id=pick, limit=100)
        if moves:
            st.dataframe([{"Date": m["movement_date"], "Type": m["movement_type"].replace("_", " ").title(),
                           "Change": m.get("qty_signed"), "Unit": m.get("unit"), "Number": m.get("reference") or m["movement_id"],
                           "Reason": m.get("reason"), "By": m.get("by") or "", "Approved by": m.get("approved_by") or ""}
                          for m in moves], hide_index=True)
        else:
            st.caption("No movements yet.")


def _approval_hint(key: str) -> None:
    if allowed("inventory.approve"):
        st.caption(f"Above PKR {config.INV_APPROVAL_PKR:,.0f}: ✅ approved by you ({_staff()}).")
        return
    st.caption(f"Above PKR {config.INV_APPROVAL_PKR:,.0f} a manager must approve: they type their username and PIN here.")
    a, b = st.columns(2)
    a.text_input("Manager username", key=f"{key}_mgr")
    b.text_input("Manager PIN", type="password", key=f"{key}_pin")


# ---- purchasing
def po_auto(branch_id: str) -> None:
    ss = st.session_state
    try:
        guard("purchasing.manage")
        made = inv.create_pos_from_suggestions(ss.db, branch=branch_id, by=_staff())
        flash("success", f"Draft purchase orders made: {', '.join(p['po_no'] for p in made)}. Check and approve them below.")
    except (inv.InventoryError, stf.StaffError) as exc:
        flash("error", str(exc))


def po_save(po_no: str) -> None:
    ss = st.session_state
    try:
        guard("purchasing.manage")
        po = inv.get_po(ss.db, po_no)
        lines = [{"ingredient_id": ln["ingredient_id"], "qty": ss.get(f"{po_no}_q_{ln['ingredient_id']}"),
                  "unit_cost": ss.get(f"{po_no}_c_{ln['ingredient_id']}")} for ln in po["lines"]]
        lines = [ln for ln in lines if (ln["qty"] or 0) > 0]
        inv.update_po_lines(ss.db, po_no, lines=lines, by=_staff())
        flash("success", f"{po_no} saved.")
    except (inv.InventoryError, stf.StaffError) as exc:
        flash("error", str(exc))


def po_step(po_no: str, step: str) -> None:
    ss = st.session_state
    try:
        if step == "approve":
            guard("purchasing.manage")
            inv.approve_po(ss.db, po_no, approved_by=_approval(f"{po_no}_ap", "purchasing.approve"), by=_staff())
            flash("success", f"{po_no} approved. Send it to the supplier (copy the text) and mark it as sent.")
        elif step == "send":
            guard("purchasing.manage")
            inv.send_po(ss.db, po_no, by=_staff())
            flash("success", f"{po_no} marked as sent.")
        elif step == "close":
            guard("purchasing.manage")
            p = inv.close_po(ss.db, po_no, reason=ss.get(f"{po_no}_why"), by=_staff())
            flash("success", f"{po_no}: {p['status_text'].lower()}.")
    except (inv.InventoryError, stf.StaffError, ApprovalError) as exc:
        flash("error", str(exc))


def po_receive(po_no: str) -> None:
    ss = st.session_state
    try:
        guard("inventory.receive")
        po = inv.get_po(ss.db, po_no)
        lines = [{"ingredient_id": ln["ingredient_id"], "qty": ss.get(f"{po_no}_r_{ln['ingredient_id']}") or 0,
                  "unit_cost": ss.get(f"{po_no}_rc_{ln['ingredient_id']}")} for ln in po["lines"]]
        got = inv.receive_po(ss.db, po_no, lines=lines, note=ss.get(f"{po_no}_rnote"), by=_staff())
        flash("success", f"Delivery {got['delivery']['delivery_no']} booked (PKR {got['delivery']['total_value']:,}). "
                         f"{po_no} is now {got['po']['status_text'].lower()}.")
        for ln in po["lines"]:
            ss.pop(f"{po_no}_r_{ln['ingredient_id']}", None)
    except (inv.InventoryError, stf.StaffError) as exc:
        flash("error", str(exc))


def delivery_free(branch_id: str) -> None:
    ss = st.session_state
    try:
        guard("inventory.receive")
        lines = [{"ingredient_id": i, "qty": ss.get(f"dv_q_{i}") or 0, "unit_cost": ss.get(f"dv_c_{i}")}
                 for i in ss.get("dv_ings") or []]
        d = inv.receive_delivery(ss.db, branch=branch_id, lines=[ln for ln in lines if ln["qty"] > 0],
                                 supplier_id=ss.get("dv_sup") or None, note=ss.get("dv_note"), by=_staff())
        flash("success", f"Delivery {d['delivery_no']} booked: {len(d['lines'])} item(s), PKR {d['total_value']:,}.")
        ss.pop("dv_ings", None)
    except (inv.InventoryError, stf.StaffError) as exc:
        flash("error", str(exc))


def po_card(po: dict) -> None:
    no = po["po_no"]
    with st.expander(f"{no} · {po['supplier_name']} · PKR {po['total']:,} · {po['status_text']}",
                     expanded=po["status"] in (inv.DRAFT, inv.APPROVED)):
        editing = po["status"] == inv.DRAFT and allowed("purchasing.manage")
        if editing:
            st.caption("Draft: change quantities or prices, set a quantity to 0 to remove a line, then save.")
            for ln in po["lines"]:
                a, b, c = st.columns([3, 1, 1])
                a.markdown(f"{ln['name']} ({ln['unit'] or ''})")
                b.number_input("Qty", min_value=0.0, value=float(ln["qty"]), step=1.0, key=f"{no}_q_{ln['ingredient_id']}",
                               label_visibility="collapsed")
                c.number_input("PKR each", min_value=0.0, value=float(ln["unit_cost"]), step=10.0,
                               key=f"{no}_c_{ln['ingredient_id']}", label_visibility="collapsed")
            st.button("Save draft", key=f"{no}_save", on_click=po_save, args=(no,))
            approval_fields(f"{no}_ap", "purchasing.approve")
            st.button("Approve", key=f"{no}_approve", on_click=po_step, args=(no, "approve"), type="primary")
        else:
            st.dataframe([{"Ingredient": ln["name"], "Ordered": ln["qty"], "Received": ln.get("received_qty", 0),
                           "Unit": ln["unit"], "PKR each": ln["unit_cost"], "Value": ln["value"]} for ln in po["lines"]],
                         hide_index=True)
        if po["status"] in (inv.APPROVED, inv.SENT, inv.PARTIAL):
            st.code(inv.po_text(po), language=None)
            if po["status"] == inv.APPROVED and allowed("purchasing.manage"):
                st.button("Mark as sent to supplier", key=f"{no}_send", on_click=po_step, args=(no, "send"))
            if allowed("inventory.receive") and po["outstanding"]:
                st.markdown("**Receive what arrived**")
                cost = {ln["ingredient_id"]: ln["unit_cost"] for ln in po["lines"]}
                for ln in po["outstanding"]:
                    a, b, c = st.columns([3, 1, 1])
                    a.markdown(f"{ln['name']}: {ln['qty']} {ln['unit'] or ''} still to come")
                    b.number_input("Arrived", min_value=0.0, value=float(ln["qty"]), step=1.0, key=f"{no}_r_{ln['ingredient_id']}")
                    c.number_input("PKR each", min_value=0.0, value=float(cost[ln["ingredient_id"]]), step=10.0,
                                   key=f"{no}_rc_{ln['ingredient_id']}")
                st.text_input("Note (invoice number, damaged items ...)", key=f"{no}_rnote")
                st.button("Book delivery", key=f"{no}_recv", on_click=po_receive, args=(no,), type="primary")
        if allowed("purchasing.manage") and po["status"] in inv.PO_OPEN:
            word = "Close (rest is not coming)" if po["status"] == inv.PARTIAL else "Cancel order"
            a, b = st.columns([3, 1])
            a.text_input("Reason", key=f"{no}_why", placeholder="e.g. supplier out of stock")
            b.button(word, key=f"{no}_close", on_click=po_step, args=(no, "close"))


def view_purchasing(db, branch_id, now) -> None:
    if allowed("purchasing.manage"):
        groups = inv.suggestions(db, branch_id)
        st.subheader(f"To order ({sum(len(g['lines']) for g in groups)})")
        if groups:
            for g in groups:
                st.markdown(f"**{g['supplier']}**: about PKR {g['total']:,}")
                st.dataframe([{"Ingredient": ln["name"], "Available": ln["available"], "Target": ln["target_stock"],
                               "Already on order": ln["on_order"], "Buy": ln["qty"], "Unit": ln["unit"],
                               "PKR each": ln["unit_cost"]} for ln in g["lines"]], hide_index=True)
            st.button("Make draft purchase orders from these", key="po_auto", on_click=po_auto, args=(branch_id,),
                      type="primary")
        else:
            st.caption("Nothing is below its reorder level (or it is already on order).")
    pos = inv.list_pos(db, branch_id, statuses=inv.PO_OPEN)
    st.subheader(f"Open purchase orders ({len(pos)})")
    for po in pos:
        po_card(po)
    if not pos:
        st.caption("No open purchase orders.")
    if allowed("inventory.receive"):
        with st.expander("📦 Delivery without a purchase order"):
            sups = {s["_id"]: s["supplier_name"] for s in db["suppliers"].find().sort("supplier_name")}
            st.selectbox("Supplier", [""] + list(sups), format_func=lambda s: sups.get(s, "(not known)"), key="dv_sup")
            rows = inv.stock_view(db, branch_id)["rows"]
            names = {r["ingredient_id"]: f"{r['name']} ({r['unit'] or ''})" for r in rows}
            costs = {r["ingredient_id"]: r["unit_cost"] for r in rows}
            picked = st.multiselect("What arrived", sorted(names, key=names.get), format_func=names.get, key="dv_ings")
            for i in picked:
                a, b, c = st.columns([3, 1, 1])
                a.markdown(names[i])
                b.number_input("Qty", min_value=0.0, step=1.0, key=f"dv_q_{i}")
                c.number_input("PKR each", min_value=0.0, value=float(costs[i]), step=10.0, key=f"dv_c_{i}")
            st.text_input("Note (invoice number ...)", key="dv_note")
            st.button("Book delivery", key="dv_go", on_click=delivery_free, args=(branch_id,))
    recent = inv.list_deliveries(db, branch_id, limit=15)
    if recent:
        st.subheader("Recent deliveries")
        st.dataframe([{"Delivery": d["delivery_no"], "Date": d["business_date"], "Supplier": d.get("supplier_name") or "-",
                       "Order": d.get("po_no") or "", "Items": len(d["lines"]), "PKR": d["total_value"],
                       "Received by": d["received_by"]} for d in recent], hide_index=True)


# ---- stock count
def count_start(branch_id: str) -> None:
    ss = st.session_state
    try:
        guard("inventory.count")
        c = inv.start_count(ss.db, branch=branch_id, category=None if ss.get("sc_cat") in (None, "All") else ss["sc_cat"],
                            by=_staff())
        flash("success", f"{c['count_no']} started: count {len(c['lines'])} item(s). You will not see the expected amounts.")
    except (inv.InventoryError, stf.StaffError) as exc:
        flash("error", str(exc))


def count_save(count_no: str) -> None:
    ss = st.session_state
    try:
        guard("inventory.count")
        count = inv.get_count(ss.db, count_no)
        entered = {ln["ingredient_id"]: ss.get(f"{count_no}_{ln['ingredient_id']}") for ln in count["lines"]
                   if ss.get(f"{count_no}_{ln['ingredient_id']}") is not None}
        c = inv.enter_counts(ss.db, count_no, entered, by=_staff())
        flash("success", f"Saved. {c['counted_lines']} of {len(c['lines'])} item(s) counted.")
    except (inv.InventoryError, stf.StaffError) as exc:
        flash("error", str(exc))


def count_finish(count_no: str) -> None:
    ss = st.session_state
    try:
        guard("inventory.count")
        c = inv.finish_count(ss.db, count_no, approved_by=_approval(f"{count_no}_ap", "inventory.approve"), by=_staff())
        flash("success", f"{count_no} approved: stock updated, net PKR {c['net_value']:,}.")
    except (inv.InventoryError, stf.StaffError, ApprovalError) as exc:
        flash("error", str(exc))


def count_cancel(count_no: str) -> None:
    ss = st.session_state
    try:
        guard("inventory.count")
        inv.cancel_count(ss.db, count_no, by=_staff())
        flash("info", f"{count_no} cancelled. Stock was not changed.")
    except (inv.InventoryError, stf.StaffError) as exc:
        flash("error", str(exc))


def view_count(db, branch_id, now) -> None:
    current = inv.open_count(db, branch_id)
    if current is None:
        cats = inv.stock_view(db, branch_id)["categories"]
        st.info("Count what is really on the shelves. You will NOT see what the system expects (a blind count, like the "
                "Day Close cash count); a manager compares and approves.")
        a, b = st.columns([2, 1])
        a.selectbox("What to count", ["All"] + cats, key="sc_cat")
        b.button("Start count", key="sc_start", on_click=count_start, args=(branch_id,), type="primary")
    else:
        no = current["count_no"]
        st.markdown(f"**{no}** · {current['category'] or 'all items'} · started by {current['started_by']} at "
                    f"{current['started_at'][11:16]} · {current['counted_lines']} of {len(current['lines'])} counted")
        cats = sorted({ln["category"] or "Other" for ln in current["lines"]})
        shelf = st.radio("Shelf / category", cats, horizontal=True, key=f"{no}_shelf")
        for ln in current["lines"]:
            if (ln["category"] or "Other") != shelf:
                continue
            a, b = st.columns([3, 2])
            a.markdown(f"{ln['name']} ({ln['unit'] or ''})" + (f"  ✓ {ln['counted']}" if ln.get("counted") is not None else ""))
            b.number_input("Counted", min_value=0.0, value=None, step=0.1, key=f"{no}_{ln['ingredient_id']}",
                           label_visibility="collapsed", placeholder="count")
        st.button("Save counts", key=f"{no}_save", on_click=count_save, args=(no,), type="primary")
        if allowed("inventory.approve"):
            review = inv.review_count(db, no)
            st.subheader("Manager review")
            a, b, c = st.columns(3)
            a.metric("Counted", review["counted"])
            b.metric("Differences", review["differences"])
            c.metric("Net value (PKR)", f"{review['net_value']:,}")
            if review["rows"]:
                st.dataframe([{"Ingredient": r["name"], "Expected": r["expected"], "Counted": r["counted"],
                               "Difference": r["difference"], "Unit": r["unit"], "Value (PKR)": r["value"]}
                              for r in review["rows"]], hide_index=True)
            st.caption("Approving sets each counted item to the counted amount. Items nobody counted stay as they are.")
            approval_fields(f"{no}_ap", "inventory.approve")
            x, y = st.columns(2)
            x.button("Approve and update stock", key=f"{no}_finish", on_click=count_finish, args=(no,), type="primary")
            y.button("Cancel count", key=f"{no}_cancel", on_click=count_cancel, args=(no,))
        else:
            st.caption("When everything is counted, ask a manager to log in and approve on this screen.")
    past = [c for c in inv.list_counts(db, branch_id, limit=10) if c["status"] != inv.COUNT_OPEN]
    if past:
        st.subheader("Past counts")
        st.dataframe([{"Count": c["count_no"], "Date": c["business_date"], "What": c.get("category") or "All",
                       "Status": c["status"].title(), "Approved by": c.get("approved_by") or "",
                       "Net value (PKR)": c.get("net_value", "")} for c in past], hide_index=True)


# ---------------------------------------------------------------- reports
def _metric_row(totals: dict, labels: dict) -> None:
    shown = [(label, totals[key]) for key, label in labels.items() if key in totals]
    for col, (label, value) in zip(st.columns(len(shown)), shown):
        col.metric(label, f"{value:,}" if isinstance(value, (int, float)) else (value or "-"))


REPORT_METRICS = {
    "sales": {"net_sales": "Net sales", "bills_paid": "Bills paid", "average_bill": "Average bill", "tips": "Tips",
              "discounts": "Discounts", "points": "Points used", "refunds": "Refunds"},
    "items": {"items_sold": "Items sold", "revenue": "Revenue", "different_items": "Different dishes"},
    "slow_items": {"dishes_on_menu": "Dishes on the menu", "not_sold": "Not sold at all", "sold_1_to_2": "Sold only 1-2"},
    "busy": {"orders": "Orders", "guests_seated": "Guests seated", "busiest_hour": "Busiest hour", "busiest_day": "Busiest day"},
    "orders": {"orders": "Orders", "completed": "Completed", "rejected": "Rejected", "cancelled": "Cancelled",
               "completed_sales": "Completed sales"},
    "reservations": {"bookings": "Bookings", "walk_ins": "Walk-ins", "covers": "Guests seated", "no_shows": "No-shows",
                     "no_show_rate_percent": "No-show %", "cancelled": "Cancelled"},
    "approvals": {"discounts": "Discounts", "discount_total": "Discount total", "voids": "Voids"},
    "days": {"days": "Days closed", "net_sales": "Net sales", "over_short": "Over/short (sum)", "to_bank": "To bank",
             "days_not_balanced": "Days not balanced"},
    "staff": {"people": "People", "amount_taken": "Amount taken", "tips_taken": "Tips"},
    "stock": {"items": "Ingredients", "value": "Stock value", "low": "Low", "out": "Out"},
    "wastage": {"wastage_value": "Wastage (PKR)", "wastage_entries": "Wastage entries", "corrections_value": "Corrections (PKR)"},
    "purchases": {"deliveries": "Deliveries", "value": "Bought (PKR)", "open_orders": "Open orders",
                  "open_orders_value": "Still to arrive (PKR)"},
    "usage": {"cost_of_sales": "Ingredients used (PKR)", "net_sales": "Net sales", "food_cost_percent": "Food cost %"},
    "food_cost": {"dishes": "Dishes", "average_food_cost_percent": "Average food cost %", "above_35_percent": "Above 35%"},
}


def view_reports(db, branch_id, now) -> None:
    a, b, c = st.columns([2, 2, 3])
    start = a.date_input("From", value=now.date() - timedelta(days=6), max_value=now.date(), key="rep_from")
    end = b.date_input("To", value=now.date(), max_value=now.date(), key="rep_to")
    scopes = ["This branch"] + (["All branches"] if not st.session_state["me"].get("branch_ids") else [])
    scope = c.radio("Branches", scopes, horizontal=True, key="rep_scope")
    name = st.radio("Report", list(rpt.REPORTS), format_func=rpt.REPORTS.get, horizontal=True, key="rep_name")
    try:
        result = rpt.run(db, name, branch_id=branch_id if scope == "This branch" else None,
                         date_from=start.isoformat(), date_to=end.isoformat())
    except rpt.ReportError as exc:
        st.error(str(exc))
        return
    _metric_row(result["totals"], REPORT_METRICS[name])
    rows = result["rows"]
    if name == "sales" and any(r["net_sales"] or r["refunds"] for r in rows):
        st.bar_chart({r["date"][5:]: r["net_sales"] for r in rows}, y_label="Net sales (PKR)", height=220)
    if name == "busy" and rows:
        st.bar_chart({r["hour"][:5]: r["orders"] for r in rows}, y_label="Orders placed", height=220)
    if rows:
        st.dataframe([{k.replace("_", " ").capitalize(): v for k, v in r.items()} for r in rows], hide_index=True)
        st.download_button("Download CSV", rpt.to_csv(rows), file_name=f"{name}_{result['from']}_{result['to']}.csv",
                           mime="text/csv", key="rep_csv")
    else:
        st.info("Nothing in these dates.")
    for extra, title in (("reasons", "Why orders were rejected or cancelled"), ("sources", "Where they came from"),
                         ("by_approver", "Per approver"), ("by_reason", "Wastage by reason"),
                         ("by_supplier", "Per supplier"), ("by_weekday", "Per day of the week")):
        if result.get(extra):
            st.subheader(title)
            st.dataframe(result[extra], hide_index=True)
    st.caption({"sales": "A payment counts on the day it was taken, a refund on the day it was given. Net sales = payments "
                         "- refunds; tips are separate (they belong to the staff).",
                "items": "Orders that were completed or paid. Revenue = line totals before bill discounts.",
                "orders": "Prep time = accepted -> ready. Accept time = placed -> accepted. Delivery time = sent out -> "
                          "delivered.",
                "slow_items": "Dishes customers can order (active, switched on for the branch) that sold the least in the "
                              "dates, zero first. 'Last sold' looks back up to a year.",
                "busy": "Orders by the hour they were PLACED (rejected and cancelled ones count too: that is demand) and "
                        "guests seated by booking time. Per day of the week shows the average per day in the dates.",
                "reservations": "No-show % = no-shows / bookings whose time has passed (cancelled ones left out). "
                                "Guests seated counts walk-ins too.",
                "approvals": "Every discount and void with who did it and who approved it.",
                "days": "Over/short = counted - expected cash at Close Day.",
                "staff": "Payments taken and approvals from the bills; actions from the activity log.",
                "stock": "Stock right now (the dates are not used). Value = on hand x current unit cost.",
                "wastage": "Wastage, corrections and stock-count differences in the dates. Minus = stock lost.",
                "purchases": "Deliveries booked in the dates, and what open purchase orders still have to bring.",
                "usage": "Ingredients used by completed orders. Food cost % = ingredients used / net sales.",
                "food_cost": "Recipe cost at today's stock prices vs. the selling price. The dates are not used. "
                             "Restaurants usually aim for about 28-35%."}[name])


# ---------------------------------------------------------------- Ask AI (Phase 6, docs/ASSISTANT.md)
AI_EXAMPLES = ["What is happening right now?", "How did we do this week vs last week?", "What should I reorder before Friday?",
               "Why was cash short yesterday?", "Which dishes are not selling this month?",
               "Who gave the most discounts this month?", "What are our busiest hours?", "Kal PECHS ki sale kitni thi?"]


def ai_new_chat() -> None:
    st.session_state.pop("ai_bot", None)
    st.session_state["ai_chat"] = []


def _ai_example(text: str) -> None:
    st.session_state["ai_question"] = text


def _table(rows: list) -> list:
    """One type per column: a column mixing numbers and words is shown as words (Streamlit's tables need one type)."""
    keys = list(dict.fromkeys(k for r in rows for k in r))
    def kinds(k):
        return {"number" if isinstance(r.get(k), (int, float)) else "other" for r in rows if r.get(k) is not None}
    mixed = {k for k in keys if len(kinds(k)) > 1}
    return [{k: (("" if r.get(k) is None else str(r[k])) if k in mixed else r.get(k)) for k in keys} for r in rows]


def show_lookups(reply) -> None:
    """The 'What I looked up' panel: the source of every number, with its rows (and a chart when it helps)."""
    if reply.drafts:
        st.success(f"Draft purchase orders made: {', '.join(reply.drafts)}. They are NOT approved or sent: open "
                   "**Purchasing** to check, approve and send them.")
    if reply.unchecked_numbers:
        st.warning(f"I could not find these numbers in what I looked up: {', '.join(reply.unchecked_numbers)}. "
                   "Check them on the Reports screen before acting on them.")
    if not reply.lookups:
        return
    with st.expander(f"🔎 What I looked up ({len(reply.lookups)})"):
        for i, look in enumerate(reply.lookups):
            st.markdown(f"**{look['title']}**")
            st.caption(f"Source: {look['source']}")
            rows = look["rows"]
            x, y = look["chart"] or (None, None)
            if x and len(rows) > 1 and all(isinstance(r.get(y), (int, float)) for r in rows) and any(r.get(y) for r in rows):
                st.bar_chart({str(r[x])[:24]: r[y] for r in rows[:31]}, y_label=y.replace("_", " "), height=180)
            if rows:
                st.dataframe(_table(rows), hide_index=True)
            else:
                st.caption("No rows: nothing to show for this.")
            for key, extra in look["extras"].items():
                if extra:
                    st.caption(key.replace("_", " ").capitalize())
                    st.dataframe(_table(extra), hide_index=True)
            if i < len(reply.lookups) - 1:
                st.divider()
        st.caption(f"Answered in {reply.seconds} s.")


def view_ask_ai(db, branch_id, now) -> None:
    ss = st.session_state
    me = ss["me"]
    chat = ss.setdefault("ai_chat", [])
    left = ai.questions_left(db, me)
    a, b = st.columns([5, 1])
    a.caption("Ask about sales, orders, bookings, cash, staff or stock, in English or Roman Urdu. I only read the data your "
              "role can see, and I can prepare **draft** purchase orders; I never approve, send or pay anything. "
              + (f"Questions left today: **{left}**." if left is not None else ""))
    b.button("New chat", key="ai_new", on_click=ai_new_chat, disabled=not chat)
    if not chat:
        st.markdown("**Try one of these:**")
        for i, text in enumerate(AI_EXAMPLES):
            if i % 4 == 0:                                  # a new row: on a phone the cards then keep their order
                cols = st.columns(4)
            cols[i % 4].button(text, key=f"ai_ex_{i}", on_click=_ai_example, args=(text,))
    question = st.chat_input("Ask a question about your restaurant...", key="ai_input") or ss.pop("ai_question", None)
    if question:
        try:
            if ss.get("ai_bot") is None:
                ss.ai_bot = ai.build_assistant(db, me, home_branch=branch_id)
            bot = ss.ai_bot
            bot.user, bot.home_branch = me, branch_id               # the newest account details and the branch on screen
            with st.spinner("Looking it up..."):
                reply = bot.ask(question)
            chat.append({"q": question, "reply": reply})
        except ai.AssistantError as exc:
            chat.append({"q": question, "reply": None, "problem": str(exc)})
        except Exception as exc:                                    # e.g. GEMINI_API_KEY missing
            chat.append({"q": question, "reply": None, "problem": f"The AI is not available: {exc}"})
    for turn in chat:
        with st.chat_message("user"):
            st.markdown(turn["q"])
        with st.chat_message("assistant", avatar="🤖"):
            reply = turn["reply"]
            if reply is None:
                st.error(turn["problem"])
                continue
            (st.warning if reply.error else st.markdown)(reply.text)
            show_lookups(reply)


def view_activity(db, branch_id, now) -> None:
    a, b, c = st.columns([2, 3, 3])
    day = a.date_input("Day", value=now.date(), max_value=now.date(), key="act_day")
    group = b.selectbox("What", list(ACTIVITY_GROUPS), key="act_group")
    text = c.text_input("Person or number (order, booking, bill, day)", key="act_text").strip()
    prefixes = ACTIVITY_GROUPS[group]
    rows = []
    for prefix in (prefixes if isinstance(prefixes, tuple) else (prefixes,)):
        rows += activity.search(db, action=prefix, date_from=day.isoformat(), date_to=day.isoformat(), limit=1000)
    rows = [r for r in rows if r.get("branch_id") in (branch_id, None)]
    if text:
        rows = [r for r in rows if text.lower() in (r["by"] or "").lower() or text.lower() in (r.get("ref") or "").lower()]
    rows.sort(key=lambda r: r["at"], reverse=True)
    st.caption(f"{len(rows)} entries · this branch plus logins and staff changes")
    if rows:
        st.dataframe([{"Time": r["at"][11:19], "Who": r["by"], "What": r["what"], "Number": r.get("ref") or "",
                       "Details": r.get("detail") or ""} for r in rows], hide_index=True)
    else:
        st.info("Nothing logged for this choice.")


# ---------------------------------------------------------------- staff accounts (admins)
def _branch_names(db) -> dict:
    return {b["_id"]: b["branch_name"] for b in db["branches"].find({}, {"branch_name": 1})}


def staff_add() -> None:
    ss = st.session_state
    try:
        guard("staff.manage")
        u = stf.create_user(ss.db, username=ss.get("su_new_user"), name=ss.get("su_new_name"), role=ss.get("su_new_role"),
                            pin=ss.get("su_new_pin"), branch_ids=ss.get("su_new_branches") or [], by=_staff())
        flash("success", f"Added {u['name']} ({u['username']}) as {u['role']}. Give them their username and PIN.")
        for key in ("su_new_user", "su_new_name", "su_new_pin"):
            ss.pop(key, None)
    except stf.StaffError as exc:
        flash("error", str(exc))
        ss.pop("su_new_pin", None)


def staff_save(username: str) -> None:
    ss = st.session_state
    try:
        guard("staff.manage")
        stf.update_user(ss.db, username, role=ss.get(f"su_role_{username}"), branch_ids=ss.get(f"su_br_{username}") or [],
                        active=ss.get(f"su_active_{username}"), by=_staff())
        flash("success", f"Saved {username}.")
    except stf.StaffError as exc:
        flash("error", str(exc))


def staff_reset_pin(username: str) -> None:
    ss = st.session_state
    try:
        guard("staff.manage")
        stf.set_pin(ss.db, username, ss.get(f"su_pin_{username}"), by=_staff())
        flash("success", f"New PIN set for {username}; the account is unlocked.")
    except stf.StaffError as exc:
        flash("error", str(exc))
    ss.pop(f"su_pin_{username}", None)


def role_save(role: str) -> None:
    ss = st.session_state
    try:
        guard("staff.manage")
        stf.set_role_permissions(ss.db, role, ss.get(f"role_perms_{role}") or [], by=_staff())
        flash("success", f"Saved what a {role} may do. It applies from their next click.")
    except stf.StaffError as exc:
        flash("error", str(exc))


def view_staff(db, branch_id, now) -> None:
    names = _branch_names(db)
    users = stf.list_users(db)
    t_people, t_roles = st.tabs([f"👥 People ({len(users)})", "🔐 Roles and permissions"])
    with t_people:
        st.dataframe([{"Username": u["username"], "Name": u["name"], "Role": u["role"],
                       "Branches": ", ".join(names.get(b, b) for b in u["branch_ids"]) or "All",
                       "Active": "Yes" if u["active"] else "No",
                       "Last login": (u.get("last_login_at") or "")[:16].replace("T", " "),
                       "Locked until": (u["locked_until"][11:16] if u.get("locked_until") and u["locked_until"] > now.isoformat()
                                        else "")} for u in users], hide_index=True)
        roles = list(stf.ROLE_DEFAULTS)
        with st.expander("➕ Add a person"):
            a, b, c = st.columns(3)
            a.text_input("Username", key="su_new_user", placeholder="e.g. sana.k")
            b.text_input("Full name", key="su_new_name")
            c.selectbox("Role", roles, index=roles.index("waiter"), key="su_new_role")
            d, e = st.columns(2)
            d.multiselect("Branches (empty = all)", list(names), format_func=names.get, key="su_new_branches")
            e.text_input("First PIN (tell them; they can change it)", type="password", key="su_new_pin")
            st.button("Add", key="su_add", on_click=staff_add, type="primary")
        pick = st.selectbox("Change a person", [u["username"] for u in users], key="su_pick",
                            format_func=lambda n: next(f"{u['name']} ({n})" for u in users if u["username"] == n))
        if pick:
            u = next(x for x in users if x["username"] == pick)
            with st.container(border=True):
                a, b, c = st.columns([2, 3, 1])
                a.selectbox("Role", roles, index=roles.index(u["role"]), key=f"su_role_{pick}")
                b.multiselect("Branches (empty = all)", list(names), default=u["branch_ids"], format_func=names.get,
                              key=f"su_br_{pick}")
                c.toggle("Active", value=u["active"], key=f"su_active_{pick}")
                st.button("Save changes", key=f"su_save_{pick}", on_click=staff_save, args=(pick,))
                x, y = st.columns([3, 1])
                x.text_input("New PIN (also unlocks the account)", type="password", key=f"su_pin_{pick}")
                y.button("Set PIN", key=f"su_setpin_{pick}", on_click=staff_reset_pin, args=(pick,))
    with t_roles:
        role_list = stf.list_roles(db)
        st.dataframe([{"Permission": text, **{r["label"]: "✓" if p in r["permissions"] else "" for r in role_list}}
                      for p, text in stf.PERMISSIONS.items()], hide_index=True)
        with st.expander("Change what a role may do"):
            role = st.selectbox("Role", [r for r in roles if r != "admin"], key="role_pick")
            st.multiselect("Permissions", list(stf.PERMISSIONS), default=stf.role_permissions(db, role),
                           format_func=stf.PERMISSIONS.get, key=f"role_perms_{role}")
            st.button("Save role", key=f"role_save_{role}", on_click=role_save, args=(role,))
            st.caption("Admin always has every permission, so nobody can lock the restaurant out of this screen.")


# ---------------------------------------------------------------- customer app accounts (docs/APP_API.md)
def cust_reset(phone: str) -> None:
    ss = st.session_state
    try:
        guard("customers.manage")
        if not ss.get(f"cu_called_{phone}"):
            raise cus.CustomerError("First call the number on the account and tick \"I called this number\".")
        pin = cus.staff_reset_pin(ss.db, phone, by=_staff())
        flash("success", f"New PIN for {phone}: **{pin}** - read it to the customer now. It is shown only once; they can "
                         "change it in the app.")
    except (cus.CustomerError, stf.StaffError) as exc:
        flash("error", str(exc))
    ss.pop(f"cu_called_{phone}", None)


def cust_delete(phone: str) -> None:
    ss = st.session_state
    try:
        guard("customers.delete")
        if not ss.get(f"cu_sure_{phone}"):
            raise cus.CustomerError("Tick \"Yes, delete this account\" first.")
        cus.staff_delete(ss.db, phone, by=_staff())
        flash("success", f"The account for {phone} is deleted. Its orders stay in the records.")
    except (cus.CustomerError, stf.StaffError) as exc:
        flash("error", str(exc))
    ss.pop(f"cu_sure_{phone}", None)


def view_customers(db, branch_id, now) -> None:
    st.caption("Accounts made in the customer app (phone + PIN). A customer who forgot their PIN calls the restaurant: "
               "call the number on the account back, then give them a new PIN here.")
    text = st.text_input("Search by name or number", key="cu_search", placeholder="e.g. Ali or 0300 123")
    rows = cus.list_accounts(db, text)
    if not rows:
        st.info("No customer accounts found." if text else "No customer accounts yet.")
        return
    st.dataframe([{"Number": r["phone"], "Name": r["name"], "Since": (r["created_at"] or "")[:10],
                   "Last login": (r.get("last_login_at") or "")[:16].replace("T", " "),
                   "Addresses": r["addresses"], "App orders": r["orders"],
                   "Paused until": r["locked_until"][11:16] if r.get("locked_until") and r["locked_until"] > now.isoformat()
                   else ""} for r in rows], hide_index=True)
    pick = st.selectbox("Account", [r["phone"] for r in rows], key="cu_pick",
                        format_func=lambda p: next(f"{r['name']} · {p}" for r in rows if r["phone"] == p))
    if pick:
        with st.container(border=True):
            a, b = st.columns([3, 1])
            a.checkbox("I called this number and spoke to the customer", key=f"cu_called_{pick}")
            b.button("New PIN", key=f"cu_reset_{pick}", on_click=cust_reset, args=(pick,), type="primary")
            if allowed("customers.delete"):
                c, d = st.columns([3, 1])
                c.checkbox("Yes, delete this account (the customer asked)", key=f"cu_sure_{pick}")
                d.button("Delete account", key=f"cu_del_{pick}", on_click=cust_delete, args=(pick,))


# ---------------------------------------------------------------- delivery areas (app/delivery.py)
def zone_save(zone_id: str | None, prefix: str) -> None:
    ss = st.session_state
    try:
        z = dlv.save_zone(ss.db, branch=ss.branch_id, zone_id=zone_id, area=ss.get(f"{prefix}_area"),
                          aliases=ss.get(f"{prefix}_aliases"), fee_pkr=ss.get(f"{prefix}_fee"),
                          min_order_pkr=ss.get(f"{prefix}_min"),
                          free_above_pkr=ss.get(f"{prefix}_free") if ss.get(f"{prefix}_has_free") else None,
                          eta_minutes=ss.get(f"{prefix}_eta"), active=ss.get(f"{prefix}_active", True), by=_staff())
        flash("success", f"{z['area']} saved: fee PKR {z['fee_pkr']:,}, about {z['eta_minutes']} min.")
        if not zone_id:
            for key in ("area", "aliases"):
                ss.pop(f"{prefix}_{key}", None)
    except dlv.DeliveryError as exc:
        flash("error", str(exc))


def zone_switch(zone_id: str, active: bool) -> None:
    try:
        z = dlv.set_active(st.session_state.db, zone_id, active, by=_staff())
        flash("success", f"Delivery to {z['area']} is {'on again' if active else 'paused'}.")
    except dlv.DeliveryError as exc:
        flash("error", str(exc))


def zone_delete(zone_id: str) -> None:
    ss = st.session_state
    if not ss.get(f"zone_sure_{zone_id}"):
        flash("error", "Tick 'Yes, remove this area' first.")
        return
    try:
        dlv.delete_zone(ss.db, zone_id, by=_staff())
        flash("success", "Area removed.")
    except dlv.DeliveryError as exc:
        flash("error", str(exc))


def zone_import() -> None:
    ss = st.session_state
    upload = ss.get("zone_csv")
    if upload is None:
        flash("error", "Choose a CSV file first.")
        return
    try:
        result = dlv.import_csv(ss.db, upload.getvalue().decode("utf-8", errors="replace"), by=_staff())
        flash("success", f"{result['saved']} area(s) saved from the file.")
        for problem in result["problems"][:10]:
            flash("warning", problem)
    except dlv.DeliveryError as exc:
        flash("error", str(exc))


def zone_fields(prefix: str, zone: dict | None) -> None:
    z = zone or {}
    a, b = st.columns(2)
    a.text_input("Area name", value=z.get("area", ""), key=f"{prefix}_area", max_chars=60, placeholder="e.g. Bahadurabad")
    b.text_input("Other spellings (comma between)", value=", ".join(z.get("aliases") or []), key=f"{prefix}_aliases",
                 help="What customers type for this area, e.g. 'bahadur abad'. Each spelling may belong to one area only.")
    c, d, e = st.columns(3)
    c.number_input("Delivery fee (PKR)", min_value=0, max_value=100_000, step=10, value=int(z.get("fee_pkr") or 100),
                   key=f"{prefix}_fee")
    d.number_input("Minimum order (PKR)", min_value=0, max_value=100_000, step=50,
                   value=int(z.get("min_order_pkr") or 0), key=f"{prefix}_min")
    e.number_input("Minutes to deliver", min_value=5, max_value=240, step=5, value=int(z.get("eta_minutes") or 40),
                   key=f"{prefix}_eta")
    f, g, h = st.columns(3)
    default_free = z.get("free_above_pkr") if zone else config.DELIVERY_FREE_ABOVE_PKR
    f.checkbox("Free delivery above a total", value=default_free is not None, key=f"{prefix}_has_free")
    g.number_input("Free from (PKR)", min_value=0, max_value=100_000, step=100, value=int(default_free or 2500),
                   key=f"{prefix}_free")
    h.checkbox("Delivering now", value=z.get("active", True), key=f"{prefix}_active")


def view_delivery(db, branch_id, now) -> None:
    st.caption("The areas this branch delivers to. The customer picks their area (or the chat reads it from the address); "
               "the fee, minimum order, free delivery and time come from here. Pause an area for rain or a rider shortage.")
    zones = dlv.list_zones(db, branch_id)
    if zones:
        st.dataframe([{"Area": z["area"], "Fee": z["fee_pkr"], "Minimum order": z.get("min_order_pkr") or 0,
                       "Free from": "never" if z.get("free_above_pkr") is None else z["free_above_pkr"],
                       "Minutes": z.get("eta_minutes"), "Delivering": "✅ yes" if z.get("active", True) else "⏸ paused",
                       "Other spellings": ", ".join(z.get("aliases") or []),
                       "Note": "sample - please check" if z.get("sample") else ""} for z in zones], hide_index=True)
        if any(z.get("sample") for z in zones):
            st.info("These are SAMPLE areas and fees. Change each one to your real fee, minimum and time (Save marks it "
                    "as checked), and remove areas you don't deliver to.")
        pick = st.selectbox("Change an area", [z["zone_id"] for z in zones], key="zone_pick",
                            format_func=lambda zid: next(z["area"] for z in zones if z["zone_id"] == zid))
        zone = next(z for z in zones if z["zone_id"] == pick)
        prefix = "zone_" + pick.replace(":", "_").replace("-", "_")
        with st.container(border=True):
            zone_fields(prefix, zone)
            a, b, c = st.columns(3)
            a.button("💾 Save", key=f"{prefix}_save", on_click=zone_save, args=(pick, prefix), type="primary")
            if zone.get("active", True):
                b.button("⏸ Pause delivery here", key=f"{prefix}_pause", on_click=zone_switch, args=(pick, False))
            else:
                b.button("▶ Deliver here again", key=f"{prefix}_on", on_click=zone_switch, args=(pick, True))
            c.checkbox("Yes, remove this area", key=f"zone_sure_{pick}")
            c.button("Remove area", key=f"{prefix}_del", on_click=zone_delete, args=(pick,))
    else:
        st.info("No delivery areas yet: any address is taken and the delivery charge is agreed by phone "
                "(DELIVERY_FEE_PKR in .env, if set). Add the first area below.")
    with st.expander("➕ Add an area"):
        zone_fields("zone_new", None)
        st.button("Add area", key="zone_add", on_click=zone_save, args=(None, "zone_new"), type="primary")
    with st.expander("🧪 Check an address"):
        text = st.text_input("Address or area", key="zone_test", placeholder="House 7, Block 13-D, Gulshan-e-Iqbal")
        total = st.number_input("Order total (PKR)", min_value=0, step=100, value=1000, key="zone_test_total")
        if text:
            try:
                q = dlv.quote(db, address=text, subtotal=total)
                where = "" if q["branch_id"] == branch_id else f" — from the **{q['branch_name']}** branch, not this one"
                st.success(f"**{q['area']}**{where}: fee PKR {q['fee_pkr']:,}"
                           + (" (free delivery)" if q["free"] else "") + f", about {q['eta_minutes']} min"
                           + (f". Below the minimum by PKR {q['short_for_min_pkr']:,}." if q["short_for_min_pkr"] else "."))
            except dlv.DeliveryError as exc:
                st.warning(str(exc))
    with st.expander("📄 Import / export (CSV, opens in Excel)"):
        st.caption(f"Columns: {', '.join(dlv.CSV_COLUMNS)}. A row with an existing branch + area changes that area. "
                   "In Excel: File > Save As > CSV.")
        st.download_button("Download this branch's areas", dlv.export_csv(db, branch_id), file_name="delivery_areas.csv",
                           mime="text/csv", key="zone_export")
        st.file_uploader("CSV file", type=["csv"], key="zone_csv")
        st.button("Import the file", key="zone_import", on_click=zone_import)


# ---------------------------------------------------------------- opening hours and "close now" (app/hours.py)
CLOSE_FOR = {"30 minutes": 30, "1 hour": 60, "2 hours": 120, "4 hours": 240, "Rest of today (until 6 AM)": None}


def hours_close_now() -> None:
    ss = st.session_state
    minutes = CLOSE_FOR.get(ss.get("hours_close_for") or "1 hour", 60)
    if minutes is None:                                        # until 6 AM
        now = now_pkt()
        six = now.replace(hour=6, minute=0, second=0, microsecond=0)
        six = six if six > now else six + timedelta(days=1)
        minutes = max(15, int((six - now).total_seconds() // 60))
    try:
        h = hrs.close_now(ss.db, ss.branch_id, minutes=minutes, reason=ss.get("hours_close_reason"), by=_staff())
        flash("success", f"Customer orders are stopped until {h['closed_now']['until'][11:16]}. Staff orders still work.")
        ss.pop("hours_close_reason", None)
    except hrs.HoursError as exc:
        flash("error", str(exc))


def hours_reopen() -> None:
    hrs.reopen(st.session_state.db, st.session_state.branch_id, by=_staff())
    flash("success", "Open again: customers can order.")


def hours_save_week() -> None:
    ss = st.session_state
    week = {}
    for d in hrs.DAYS:
        week[d] = {"closed": ss.get(f"hours_{d}_closed", False),
                   "open": (ss.get(f"hours_{d}_open") or "12:00").strip(), "close": (ss.get(f"hours_{d}_close") or "02:00").strip()}
    try:
        hrs.set_week(ss.db, ss.branch_id, always_open=ss.get("hours_247", True), week=week, by=_staff())
        flash("success", "Opening hours saved.")
    except hrs.HoursError as exc:
        flash("error", str(exc))


def hours_add_date() -> None:
    ss = st.session_state
    try:
        hrs.add_closed_date(ss.db, ss.branch_id, ss.get("hours_date").isoformat(), ss.get("hours_date_reason"), by=_staff())
        flash("success", f"Closed on {ss.get('hours_date'):%a %d %b %Y}.")
    except (hrs.HoursError, AttributeError) as exc:
        flash("error", str(exc))


def hours_remove_date(day: str) -> None:
    try:
        hrs.remove_closed_date(st.session_state.db, st.session_state.branch_id, day, by=_staff())
        flash("success", f"{day} is a normal day again.")
    except hrs.HoursError as exc:
        flash("error", str(exc))


def view_hours(db, branch_id, now) -> None:
    h = hrs.get_hours(db, branch_id)
    s = hrs.status(db, branch_id)
    icon = "🟢" if s["accepting"] else "🟡" if s["open"] else "🔴"
    st.markdown(f"### {icon} {s['text']}")
    st.caption(f"{hrs.hours_text(h)} Customers (chat and app) can order while the branch is open, except in the last "
               f"{config.ORDER_LAST_CALL_MINUTES} minutes before closing. Staff can always enter orders.")
    with st.container(border=True):
        st.markdown("**🚫 Close now** — stops customer orders at once (rush, gas or power problem). It reopens by itself.")
        if (h.get("closed_now") or {}).get("until", "") > now.isoformat():
            c = h["closed_now"]
            st.warning(f"Closed until {c['until'][11:16]}: {c['reason']} (by {c.get('by') or 'staff'}).")
            st.button("✅ Open again now", key="hours_reopen", on_click=hours_reopen, type="primary")
        else:
            a, b = st.columns(2)
            a.selectbox("For", list(CLOSE_FOR), index=1, key="hours_close_for")
            b.text_input("Reason (customers see it)", key="hours_close_reason", max_chars=80,
                         placeholder="kitchen very busy")
            st.button("Close now", key="hours_close_now", on_click=hours_close_now)
    st.markdown("#### Weekly hours")
    always = st.toggle("Open 24 hours, every day (24/7)", value=h.get("always_open", True), key="hours_247")
    if not always:
        st.caption("24-hour clock. A closing time earlier than the opening time means after midnight (12:00 to 02:00).")
        for d in hrs.DAYS:
            x = h["week"][d]
            a, b, c = st.columns([2, 2, 1])
            a.text_input(f"{hrs.DAY_NAMES[d]} opens", value=x.get("open", "12:00"), key=f"hours_{d}_open")
            b.text_input(f"{hrs.DAY_NAMES[d]} closes", value=x.get("close", "02:00"), key=f"hours_{d}_close")
            c.checkbox("Closed", value=x.get("closed", False), key=f"hours_{d}_closed")
    st.button("💾 Save weekly hours", key="hours_save_week", on_click=hours_save_week, type="primary")
    st.markdown("#### Closed dates (holidays)")
    for c in h.get("closed_dates") or []:
        a, b = st.columns([4, 1])
        a.write(f"{c['date']}" + (f" — {c['reason']}" if c.get("reason") else ""))
        b.button("Remove", key=f"hours_rm_{c['date']}", on_click=hours_remove_date, args=(c["date"],))
    a, b = st.columns(2)
    a.date_input("Date", value=now.date() + timedelta(days=1), min_value=now.date(), key="hours_date")
    b.text_input("Reason", key="hours_date_reason", max_chars=60, placeholder="Eid")
    st.button("Add closed date", key="hours_add_date", on_click=hours_add_date)


# ---------------------------------------------------------------- deals and combos (app/deals.py)
def deal_status(deal_id: str, status: str) -> None:
    ss = st.session_state
    try:
        d = dls.set_status(ss.db, Catalog(ss.db), deal_id, status, by=_staff())
        flash("success", f"{d['deal_name']} is now {status}." + (" Customers can order it." if status == dls.APPROVED else ""))
    except dls.DealError as exc:
        flash("error", str(exc))


def deal_delete(deal_id: str) -> None:
    ss = st.session_state
    if not ss.get(f"deal_sure_{deal_id}"):
        flash("error", "Tick 'Yes, delete this deal' first.")
        return
    try:
        dls.delete_deal(ss.db, Catalog(ss.db), deal_id, by=_staff())
        ss.pop("deal_pick", None)
        flash("success", "Deal deleted.")
    except dls.DealError as exc:
        flash("error", str(exc))


def view_deals(db, branch_id, now) -> None:
    st.caption("Combos and family deals. Only **Approved** deals can be ordered (chat and app); **Draft** = being prepared, "
               "**Paused** = switched off for now. A deal can be ordered only when every dish in it can be ordered at the "
               "branch; stock is checked for every dish. Customers are offered a switch when their cart is cheaper as a deal.")
    catalog = Catalog(db)
    branch = catalog.branch(branch_id)
    all_deals = sorted(catalog.deals(), key=lambda d: d["_id"])
    since = (now - timedelta(days=30)).date().isoformat()
    if all_deals:
        rows = []
        for d in all_deals:
            v = dls.view(catalog, d, branch, now)
            sold = dls.sales(db, d["_id"], since)
            rows.append({"Deal": f"{d['deal_name']} ({d['_id']})", "Price": v["price_pkr"],
                         "Dishes alone": v["normal_price_pkr"], "Status": v["status"],
                         "Orderable here now": "✅ yes" if v["can_order"] else f"no: {v['note']}",
                         "When": v["when"] or "always", "Sold (30 days)": sold["qty"]})
        st.dataframe(rows, hide_index=True)
    with st.container(border=True):
        st.markdown("#### ✏️ Add or change a deal")
        ids = ["__new__"] + [d["_id"] for d in all_deals]
        pick = st.selectbox("Deal", ids, key="deal_pick",
                            format_func=lambda i: "➕ New deal" if i == "__new__" else
                            next(f"{d['deal_name']} ({d['_id']})" for d in all_deals if d["_id"] == i))
        deal = None if pick == "__new__" else dls.get(db, pick)
        if deal:
            a, b, c = st.columns(3)
            for col, status, label in ((a, dls.APPROVED, "✅ Approve (on offer)"), (b, dls.PAUSED, "⏸ Pause"),
                                       (c, dls.DRAFT, "📝 Back to draft")):
                if (deal.get("approval_status") or dls.DRAFT) != status:
                    col.button(label, key=f"deal_{status}_{pick}", on_click=deal_status, args=(pick, status))
        dish_names = {f"{i['item_name']} ({i['menu_id']})": i["menu_id"] for i in catalog.items()}
        by_id = {v: k for k, v in dish_names.items()}
        branch_names = [b["branch_name"] for b in catalog.branches()]
        d = deal or {}
        with st.form(f"deal_form_{pick}"):
            a, b = st.columns([3, 1])
            name = a.text_input("Name", value=d.get("deal_name", ""), max_chars=60, placeholder="Family Deal")
            price = b.number_input("Deal price (PKR)", min_value=0, max_value=100_000, step=10,
                                   value=int(d.get("deal_price_pkr") or 0))
            description = st.text_input("Description (customers see it)", value=d.get("description") or "", max_chars=200)
            st.markdown("**Always in the deal**")
            items = st.data_editor([{"Dish": by_id.get(i["menu_id"], i["menu_id"]), "Qty": int(i.get("qty") or 1)}
                                    for i in d.get("items") or []] or [{"Dish": None, "Qty": 1}],
                                   num_rows="dynamic", hide_index=True, key=f"deal_items_{pick}",
                                   column_config={"Dish": st.column_config.SelectboxColumn("Dish", options=list(dish_names)),
                                                  "Qty": st.column_config.NumberColumn("Qty", min_value=1, max_value=20)})
            st.markdown("**The customer chooses** (optional, e.g. which drink)")
            groups = list(d.get("choice_groups") or [])
            picked_groups = []
            for n in range(2):
                g = groups[n] if n < len(groups) else {}
                x, y, z = st.columns([2, 1, 4])
                label = x.text_input(f"Choice {n + 1}", value=g.get("label", ""), placeholder="Drink", key=f"deal_g{n}_label_{pick}")
                qty = y.number_input("Qty", min_value=1, max_value=20, value=int(g.get("qty") or 1), key=f"deal_g{n}_qty_{pick}")
                options = z.multiselect("Options", list(dish_names), key=f"deal_g{n}_opts_{pick}",
                                        default=[by_id[o["menu_id"]] for o in g.get("options") or [] if o["menu_id"] in by_id])
                picked_groups.append({"label": label, "qty": qty, "options": [dish_names[o] for o in options]})
            a, b = st.columns(2)
            current = str(d.get("branches") or "Both")
            default_branches = branch_names if current.lower() in ("both", "all", "") else \
                [n for n in branch_names if n.lower() in {w.strip().lower() for w in current.split(",")}]
            where = a.multiselect("Branches", branch_names, default=default_branches)
            days = b.multiselect("Days (empty = every day)", list(dls.DAYS), default=[x for x in d.get("days") or []],
                                 format_func=dls.DAY_LABELS.get)
            window = str(d.get("service_window") or "All")
            start_end = window.split("-") if "-" in window else ["", ""]
            a, b, c = st.columns(3)
            start = a.text_input("From time (optional)", value=start_end[0].strip(), placeholder="12:00")
            end = b.text_input("To time (optional)", value=start_end[1].strip(), placeholder="16:00")
            until = c.text_input("Last day (optional)", value=d.get("valid_until") or "", placeholder="2027-01-31")
            status = st.selectbox("Status", list(dls.STATUSES), index=list(dls.STATUSES).index(d.get("approval_status") or dls.DRAFT))
            if st.form_submit_button("💾 Save deal", type="primary"):
                rows = items.to_dict("records") if hasattr(items, "to_dict") else list(items)
                try:
                    saved = dls.save_deal(
                        db, catalog, deal_id=deal["_id"] if deal else None, name=name, price_pkr=price, description=description,
                        items=[{"menu_id": dish_names.get(r.get("Dish")), "qty": r.get("Qty") or 1} for r in rows if r.get("Dish")],
                        choice_groups_in=[g for g in picked_groups if g["options"]],
                        branches="Both" if set(where) == set(branch_names) or not where else ", ".join(where),
                        days=days, start_time=start.strip() or None, end_time=end.strip() or None,
                        valid_until=until.strip() or None, status=status, by=_staff())
                    st.session_state["deal_saved"] = saved["_id"]
                    st.success(f"{saved['deal_name']} saved ({saved['_id']}, {saved['approval_status']}).")
                except dls.DealError as exc:
                    st.error(str(exc))
        if deal:
            a, b = st.columns([3, 1])
            a.checkbox("Yes, delete this deal", key=f"deal_sure_{pick}")
            b.button("Delete deal", key=f"deal_del_{pick}", on_click=deal_delete, args=(pick,))


# ---------------------------------------------------------------- talk to staff (app/livechat.py)
QUICK_ANSWERS = ["Ji, main dekh raha/rahi hoon. Ek minute.", "Aap ka order 10 minute mein pohanch jaye ga.",
                 "Maazrat ke saath, yeh dish abhi khatam hai.", "Shukriya! Aur kuch madad chahiye?"]


def chat_send(sid: str, text: str | None = None) -> None:
    ss = st.session_state
    words = text if text is not None else ss.get(f"chat_reply_{sid}")
    try:
        lch.staff_reply(ss.db, sid, words, staff_name=_staff())
        ss[f"chat_reply_{sid}"] = ""
    except lch.LiveChatError as exc:
        flash("error", str(exc))


def chat_hand_back(sid: str) -> None:
    lch.hand_back(st.session_state.db, sid, by=_staff())
    flash("success", "Chat handed back to the assistant.")


def live_chat_panel(db, branch_id) -> None:
    chats = lch.open_chats(db, branch_id)
    if not chats:
        st.info("No customer is waiting to talk to staff. When one asks, a sound plays (keep a staff screen open) and "
                "the chat appears here.")
        return
    labels = {c["sid"]: f"{'🔴 waiting' if c['state'] == lch.WAITING else '💬 with ' + (c.get('picked_by') or 'staff')} · "
                        f"{(c.get('customer') or {}).get('name') or 'Customer'} · {how_long(c['waiting_minutes'])}"
              for c in chats}
    ss = st.session_state
    if ss.get("chat_pick") not in labels:
        ss["chat_pick"] = chats[0]["sid"]
    sid = st.radio("Open chats", list(labels), format_func=labels.get, key="chat_pick")
    chat = lch.chat_for_staff(db, sid)
    live_ = chat["live"]
    who = live_.get("customer") or {}
    st.markdown(f"**{who.get('name') or 'Customer'}** {who.get('phone_masked') or ''} · "
                f"{live_.get('branch_name') or 'no branch chosen'}" + (f" · orders: {', '.join(chat['orders'])}"
                                                                     if chat["orders"] else ""))
    if live_.get("reason"):
        st.caption(f"Reason: {live_['reason']}")
    if chat["cart"].get("lines"):
        st.caption("Cart: " + ", ".join(f"{ln['qty']} × {ln.get('item_name') or ln['menu_id']}" for ln in chat["cart"]["lines"]))
    with st.expander("Before they asked for staff"):
        for m in chat["before"]:
            st.markdown(f"{'🧑' if m['from'] == 'customer' else '🤖'} {m['text']}")
    with st.container(border=True, height=320):
        for m in chat["messages"]:
            icon = {"customer": "🧑", "staff": "👤", "assistant": "🤖"}.get(m.get("from"), "🤖")
            name = m.get("name") if m.get("from") == "staff" else {"customer": "Customer", "assistant": "Assistant"}.get(m.get("from"))
            st.markdown(f"{icon} **{name}** · {str(m.get('at', ''))[11:16]}  \n{m['text']}")
    cols = st.columns(len(QUICK_ANSWERS))
    for i, answer in enumerate(QUICK_ANSWERS):
        cols[i].button(answer[:28] + ("…" if len(answer) > 28 else ""), key=f"chat_quick_{i}_{sid}",
                       on_click=chat_send, args=(sid, answer), help=answer)
    st.text_area("Your reply (the customer sees your first name)", key=f"chat_reply_{sid}", max_chars=1000, height=80)
    a, b = st.columns(2)
    a.button("Send", key=f"chat_send_{sid}", on_click=chat_send, args=(sid,), type="primary")
    b.button("↩ Hand back to the assistant", key=f"chat_back_{sid}", on_click=chat_hand_back, args=(sid,))


def view_live_chats(db, branch_id, now) -> None:
    st.caption(f"Customers who asked for a real person. While you answer, the AI stays quiet. If nobody answers within "
               f"{config.LIVE_CHAT_WAIT_MINUTES:g} minutes the assistant says sorry and gives "
               f"{config.RESTAURANT_PHONE or 'the restaurant phone (RESTAURANT_PHONE)'}; after "
               f"{config.LIVE_CHAT_IDLE_MINUTES:g} quiet minutes the chat goes back to the assistant.")
    if not config.LIVE_CHAT_ENABLED:
        st.warning("Talking to staff is switched off (LIVE_CHAT_ENABLED=false).")
        return
    if REFRESH_SECONDS > 0:
        st.fragment(run_every=f"{max(REFRESH_SECONDS, 3)}s")(live_chat_panel)(db, branch_id)
    else:
        live_chat_panel(db, branch_id)


def view_chat_history(db, branch_id, now) -> None:
    st.caption("Read past customer chats to see where the assistant went wrong. Phone numbers are hidden. Chats are kept "
               f"{config.CHAT_SESSION_TTL_HOURS:g} hours after the last message.")
    a, b = st.columns([3, 1])
    search = a.text_input("Search words", key="hist_search", placeholder="karahi, late, refund")
    staff_only = b.checkbox("Only chats with staff", key="hist_staff")
    rows = lch.history(db, search=search or None, staff_only=staff_only)
    if not rows:
        st.info("No chats found.")
        return
    names = {r["sid"]: f"{str(r['updated_at'])[:16]} · {r['messages']} msgs · {'👤 ' if r['staff'] else ''}{r['first']}"
             for r in rows}
    sid = st.selectbox("Chat", list(names), format_func=names.get, key="hist_pick")
    chat = lch.chat_for_staff(db, sid, full=True)
    with st.container(border=True):
        for m in chat["before"]:
            st.markdown(f"{'🧑' if m['from'] == 'customer' else '🤖'} {m['text']}")
        for m in [] if chat["live"].get("folded") else chat["messages"]:     # folded = already in the history above
            icon = {"customer": "🧑", "staff": "👤", "assistant": "🤖"}.get(m.get("from"), "🤖")
            st.markdown(f"{icon} {m['text']}")
    if chat["orders"]:
        st.caption(f"Orders from this chat: {', '.join(chat['orders'])}")


# ---------------------------------------------------------------- complaints (app/complaints.py)
def complaint_note(no: str) -> None:
    ss = st.session_state
    try:
        cmp.add_note(ss.db, no, ss.get(f"cmp_note_{no}"), by=_staff())
        ss[f"cmp_note_{no}"] = ""
        flash("success", "Note added.")
    except cmp.ComplaintError as exc:
        flash("error", str(exc))


def complaint_resolve(no: str) -> None:
    ss, k = st.session_state, f"cmp_{no}"
    credit = ss.get(f"{k}_credit") or 0
    try:
        c = cmp.resolve(ss.db, no, message=ss.get(f"{k}_msg"), credit_pkr=credit,
                        approver=_approval(k, "discounts.approve") if credit else None, by=_staff())
        flash("success", f"{no} resolved" + (f" with a credit of PKR {c['resolution']['credit_pkr']:,} on the next order."
                                            if c["resolution"].get("credit_pkr") else "."))
    except (cmp.ComplaintError, ApprovalError) as exc:
        flash("error", str(exc))


def view_complaints(db, branch_id, now) -> None:
    st.caption("Problems customers reported from the app or the chat. Add notes while you look into it; resolve with a "
               "message the customer sees on their order. A credit (discount on their NEXT order) needs a manager and is "
               "applied on the Bills screen when that customer pays next.")
    show = st.radio("Show", ["Open", "Resolved", "All"], horizontal=True, key="cmp_show")
    statuses = {"Open": [cmp.OPEN, cmp.IN_PROGRESS], "Resolved": [cmp.RESOLVED], "All": None}[show]
    found = cmp.list_complaints(db, branch_id=branch_id, statuses=statuses)
    if not found:
        st.info("No complaints here.")
    else:
        st.dataframe([{"Complaint": c["complaint_no"], "Order": c["order_no"], "What": cmp.KINDS.get(c["kind"], c["kind"]),
                       "Status": cmp.STATUS_LABELS[c["status"]], "Customer": (c.get("customer") or {}).get("name"),
                       "Received": c["created_at"][:16].replace("T", " "),
                       "Waiting (h)": round((now - datetime.fromisoformat(c["created_at"])).total_seconds() / 3600, 1)
                       if c["status"] != cmp.RESOLVED else None} for c in found], hide_index=True)
        labels = {c["complaint_no"]: f"{c['complaint_no']} · {c['order_no']} · {cmp.KINDS.get(c['kind'])}" for c in found}
        no = st.selectbox("Complaint", list(labels), format_func=labels.get, key="cmp_pick")
        c = cmp.get(db, no)
        with st.container(border=True):
            st.markdown(f"**{cmp.KINDS.get(c['kind'])}** · {cmp.STATUS_LABELS[c['status']]} · from the {c['source']}")
            st.markdown(f"> {c['text']}")
            try:
                order = svc.get_order(db, c["order_no"])
                st.caption(f"{order['order_no']} · {svc.ORDER_TYPE_LABELS[order['order_type']]} · {order['status']} · "
                           f"PKR {order['total_pkr']:,} · " + ", ".join(f"{ln['qty']} × {ln['item_name']}"
                                                                        for ln in order["lines"]))
            except svc.OrderError:
                st.caption(c["order_no"])
            for n in c.get("notes") or []:
                st.markdown(f"📝 {n['at'][11:16]} **{n['by']}**: {n['text']}")
            if c["status"] == cmp.RESOLVED:
                r = c["resolution"]
                st.success(f"Resolved by {r['by']}: {r['message']}" + (f" · credit PKR {r['credit_pkr']:,} until "
                                                                       f"{r['credit_until']}" if r.get("credit_pkr") else ""))
            else:
                st.text_input("Note (staff only)", key=f"cmp_note_{no}", max_chars=500)
                st.button("Add note", key=f"cmp_note_go_{no}", on_click=complaint_note, args=(no,))
                st.markdown("**Resolve**")
                k = f"cmp_{no}"
                st.text_area("Message to the customer", key=f"{k}_msg", max_chars=400,
                             placeholder="Maazrat! Rider ko samjha diya gaya hai. Agle order par Rs 300 off.")
                st.number_input("Credit on the next order (PKR, 0 = none)", min_value=0,
                                max_value=int(config.COMPLAINT_MAX_CREDIT_PKR), step=50, key=f"{k}_credit")
                if st.session_state.get(f"{k}_credit"):
                    approval_fields(k, "discounts.approve")
                st.button("✅ Resolve", key=f"{k}_go", on_click=complaint_resolve, args=(no,), type="primary")
    since = (now - timedelta(days=7)).isoformat()
    week = cmp.counts(db, branch_id, since)
    if week:
        st.markdown("#### Last 7 days")
        st.bar_chart(week, horizontal=True)


# ---------------------------------------------------------------- Ratings (app/ratings.py, docs/RATINGS.md)
def ratings_public_save() -> None:
    ss = st.session_state
    try:
        guard("store.manage")
        shown = mnu.set_show_ratings(ss.db, ss["rtg_public"], by=_staff())
        flash("success", "Dish stars are now shown to customers." if shown else "Dish stars are now hidden from customers.")
    except stf.StaffError as exc:
        flash("error", str(exc))


def view_ratings(db, branch_id, now) -> None:
    a, b = st.columns([1, 2], vertical_alignment="bottom")
    days = a.selectbox("Period", [7, 30, 90], index=1, format_func=lambda d: f"Last {d} days", key="rtg_days")
    everywhere = len(branches) > 1 and b.toggle("Dishes and comments from all my branches", key="rtg_all")
    mine = [x["_id"] for x in branches]
    s = rtg.stats(db, branch_ids=mine if everywhere else [branch_id], days=days, now_fn=lambda: now)
    total = s["total"]
    show = lambda v: f"{v} ⭐" if v else "–"                                                      # noqa: E731
    for col, label, value in zip(st.columns(4), ("Food", "Service", "Ratings", "With 1-2 stars"),
                                 (show(total["food"]), show(total["service"]), total["ratings"], total["low"])):
        col.metric(label, value)
    if len(branches) > 1:
        st.subheader("Branches")
        per = s if everywhere else rtg.stats(db, branch_ids=mine, days=days, now_fn=lambda: now)
        names = {x["_id"]: x["branch_name"] for x in branches}
        st.dataframe([{"Branch": names[r["branch_id"]], "Food": r["food"], "Service": r["service"], "Ratings": r["ratings"],
                       "With 1-2 stars": r["low"]} for r in per["branches"]], hide_index=True)
    if not total["ratings"]:
        st.info(f"No ratings yet in this period. Customers are asked {config.RATING_ASK_MINUTES} minutes after their order "
                "is completed, in the app and on WhatsApp.")
    else:
        st.subheader(f"Dishes ({len(s['dishes'])})")
        if s["dishes"]:
            st.caption("Lowest average first. Rating each dish is optional, so this has fewer ratings than the total above.")
            st.dataframe([{"Dish": d["name"], "Average": d["average"], "Ratings": d["ratings"], "With 1-2 stars": d["low"]}
                          for d in s["dishes"]], hide_index=True)
        else:
            st.caption("Nobody has rated a single dish yet.")
        st.subheader("Newest ratings")
        only_low = st.toggle("Only 1-2 stars", key="rtg_low")
        rows = [r for r in s["recent"] if r["low"] or not only_low][:100]
        st.dataframe([{"When": r["created_at"][:16].replace("T", " "), "Order": r["_id"], "Food": r["food"],
                       "Service": r.get("service"), "Comment": r.get("comment") or "",
                       "Customer": (r.get("customer") or {}).get("name"), "Complaint": r.get("complaint_no") or "",
                       "From": "WhatsApp" if r["source"] == "whatsapp" else "App"} for r in rows], hide_index=True)
    with st.container(border=True):
        st.session_state["rtg_public"] = mnu.show_ratings(db)
        st.toggle("Show dish stars to customers", key="rtg_public", on_change=ratings_public_save,
                  disabled=not allowed("store.manage"))
        st.caption(f"On the website and in the app's menu, once a dish has {config.RATING_PUBLIC_MIN} ratings. Comments are "
                   "never shown to customers.")


# ---------------------------------------------------------------- Loyalty (app/loyalty.py, docs/LOYALTY.md)
def loyalty_switch() -> None:
    ss = st.session_state
    try:
        guard("store.manage")
        on = loy.set_on(ss.db, ss["loy_on"], by=_staff())
        flash("success", "Points are on: customers earn and use them." if on else
              "Points are off. Nobody earns or uses points; the balances are kept.")
    except stf.StaffError as exc:
        flash("error", str(exc))


def view_loyalty(db, branch_id, now) -> None:
    days = st.columns([1, 2])[0].selectbox("Period", [7, 30, 90], index=1, format_func=lambda d: f"Last {d} days", key="loy_days")
    o = loy.overview(db, days, now_fn=lambda: now)
    for col, label, value, help_ in zip(st.columns(4), ("Members", "Points not used yet", "Points given", "Points used"),
                                        (o["members"], o["owed"], o["given"], o["used"]),
                                        ("Customers who have earned points", "What customers can still take off future orders "
                                         "(1 point = PKR 1)", f"Of these, {o['bonus']:,} bonus points", "Taken off orders and bills")):
        col.metric(label, f"{value:,}", help=help_)
    st.caption("All branches together: points earned at one branch can be used at the other.")
    with st.container(border=True):
        st.session_state["loy_on"] = loy.is_on(db)
        st.toggle("Customers earn and use points", key="loy_on", on_change=loyalty_switch, disabled=not allowed("store.manage"))
        bonus = (f" Every {config.LOYALTY_BONUS_EVERY}th order (of PKR {config.LOYALTY_BONUS_MIN_ORDER_PKR:,.0f} or more) gives "
                 f"{config.LOYALTY_BONUS_POINTS:,} extra points." if config.LOYALTY_BONUS_EVERY > 0 else "")
        st.caption(f"1 point for every PKR {config.LOYALTY_PKR_PER_POINT:g} of food, 1 point = PKR 1 off.{bonus} Points can be used "
                   f"from {config.LOYALTY_MIN_POINTS:,}, for at most {config.LOYALTY_MAX_PERCENT:g}% of the food on an order.")
    members = loy.top_members(db)
    st.subheader(f"Members ({o['members']})")
    if not members:
        st.info("Nobody has earned points yet. Customers with an app account, and WhatsApp customers, earn them when their "
                "order is completed.")
        return
    st.dataframe([{"Customer": m["name"], "Number": m["phone"], "Points": m["points"], "Earned": m["earned"], "Used": m["used"],
                   "Orders counted": m["orders"]} for m in members], hide_index=True)
    if o["members"] > len(members):
        st.caption(f"The {len(members)} members with the most points.")
    st.subheader("One customer's history")
    text = st.columns([1, 2])[0].text_input("Mobile number", key="loy_phone", placeholder="0300 1234567")
    if text:
        try:
            m = loy.find_member(db, text)
        except loy.LoyaltyError as exc:
            st.warning(str(exc))
            return
        st.markdown(f"**{m['name'] or 'Customer'}** · balance {m['points']:,} points")
        st.dataframe([{"When": h["at"][:16].replace("T", " "), "What": loy.KIND_LABELS.get(h["kind"], h["kind"]),
                       "Points": h["points"], "Order / bill": h.get("order_no") or h.get("bill_no") or "", "By": h["by"]}
                      for h in loy.history(db, m["phone"])], hide_index=True)


# ---------------------------------------------------------------- Printing settings (app/print_settings.py)
def printing_save() -> None:
    ss = st.session_state
    try:
        guard("printing.manage")
        stations = [{"name": ss.get(f"pr_st_name_{i}"), "categories": ss.get(f"pr_st_cats_{i}") or []}
                    for i in range(ss.get("pr_station_rows", 0))]
        pst.save(ss.db, ss["branch_id"], {
            "paper_mm": int(ss["pr_paper"].split()[0]), "kitchen_copies": ss["pr_kcopies"],
            "bill_copies": ss["pr_bcopies"], "auto_print_kitchen": ss["pr_auto_k"], "auto_print_bill": ss["pr_auto_b"],
            "name": ss["pr_name"], "address": ss["pr_address"], "phone": ss["pr_phone"], "ntn": ss["pr_ntn"],
            "footer": ss["pr_footer"], "stations": stations},
            by=_staff(), known_categories={c.get("category_name") for c in Catalog(ss.db).categories()})
        flash("success", "Printing settings saved for this branch.")
    except (pst.PrintSettingsError, stf.StaffError) as exc:
        flash("error", str(exc))


def printing_logo(remove: bool = False) -> None:
    ss = st.session_state
    try:
        guard("printing.manage")
        if remove:
            pst.save(ss.db, ss["branch_id"], {"logo": None}, by=_staff())
            flash("success", "Logo removed.")
            return
        up = ss.get("pr_logo_file")
        if up is None:
            raise pst.PrintSettingsError("Choose a picture first.")
        pst.save(ss.db, ss["branch_id"], {"logo": pst.prepare_logo(up.getvalue())}, by=_staff())
        flash("success", "Logo saved. It prints in black and white at the top of the bill.")
    except (pst.PrintSettingsError, stf.StaffError) as exc:
        flash("error", str(exc))


def printing_add_station() -> None:
    ss = st.session_state
    ss["pr_station_rows"] = min(ss.get("pr_station_rows", 0) + 1, pst.MAX_STATIONS)


def printing_test(kind: str) -> None:
    """A sample ticket with the CURRENT (saved) settings, to check the printer."""
    ss = st.session_state
    settings = _print_settings()
    sample = {"order_no": "ORD-TEST-0001", "order_type": "pickup", "created_at": now_pkt().isoformat(),
              "customer": {"name": "Test Print"}, "note": "This is a test ticket",
              "lines": [{"qty": 2, "item_name": "Chicken Biryani", "menu_id": "MENU001", "notes": "extra raita"},
                        {"qty": 1, "item_name": "Mint Margarita", "menu_id": "MENU029"}]}
    if kind == "bill":
        bill = {"bill_no": "BILL-TEST", "branch_name": "Test branch", "created_at": now_pkt().isoformat(),
                "customer": "Test Print", "lines": [{"qty": 2, "item_name": "Chicken Biryani", "line_total_pkr": 840},
                                                    {"qty": 1, "item_name": "Mint Margarita", "line_total_pkr": 390}],
                "subtotal": 1230, "tax": 0, "total": 1230, "paid": 1230, "tips": 0, "balance": 0, "status": bil.PAID,
                "payments": [{"method": "cash", "amount": 1230}], "tax_percent": None}
        texts = tkt.bill_tickets(bill, settings)
    else:
        texts = tkt.kitchen_tickets(ss.db, sample, settings)
    ss["print_job"] = {"texts": texts, "title": "Test print", "n": time.time(), "paper_mm": settings["paper_mm"]}


def view_printing(db, branch_id, now) -> None:
    s = pst.get(db, branch_id)
    ss = st.session_state
    if ss.get("pr_loaded") != (branch_id, s.get("updated_at")):          # fill the form with the saved settings
        ss.update({"pr_paper": f"{s['paper_mm']} mm", "pr_kcopies": s["kitchen_copies"], "pr_bcopies": s["bill_copies"],
                   "pr_auto_k": s["auto_print_kitchen"], "pr_auto_b": s["auto_print_bill"], "pr_name": s["name"],
                   "pr_address": s["address"], "pr_phone": s["phone"], "pr_ntn": s["ntn"], "pr_footer": s["footer"],
                   "pr_station_rows": len(s["stations"]), "pr_loaded": (branch_id, s.get("updated_at"))})
        for i, station in enumerate(s["stations"]):
            ss[f"pr_st_name_{i}"], ss[f"pr_st_cats_{i}"] = station["name"], station["categories"]
    st.caption("These settings are for **this branch** only. Each kitchen screen and the cashier's screen print on the "
               "printer of the computer or tablet they are open on. Setup guide: docs/PRINTER_SETUP.md")
    if s.get("updated_at"):
        st.caption(f"Last changed {s['updated_at'][:16].replace('T', ' ')} by {s.get('updated_by') or '?'}")

    t_paper, t_bill, t_stations, t_test = st.tabs(["📄 Paper and copies", "🧾 On the bill", "🍳 Kitchen stations",
                                                    "🖨 Test and preview"])
    with t_paper:
        a, b, c = st.columns(3)
        a.radio("Paper width", ["80 mm", "58 mm"], key="pr_paper", horizontal=True,
                help="80 mm: most counter printers. 58 mm: small and Bluetooth printers.")
        b.number_input("Kitchen tickets per order", 1, 3, key="pr_kcopies", help="Per station, e.g. 2 = one for the "
                                                                               "cook, one for the packing table")
        c.number_input("Bills per payment", 1, 2, key="pr_bcopies", help="2 = one for the customer, one for the shop")
        a, b = st.columns(2)
        a.toggle("Kitchen screens auto-print new orders", key="pr_auto_k",
                 help="New kitchen screens start with Auto-print on. A screen can still switch it off.")
        b.toggle("Print the bill by itself when it is fully paid", key="pr_auto_b",
                 help="On the cashier's screen, right after the last payment.")
    with t_bill:
        a, b = st.columns(2)
        a.text_input("Restaurant name (top line)", key="pr_name", max_chars=pst.TEXT_FIELDS["name"])
        b.text_input("Phone", key="pr_phone", max_chars=pst.TEXT_FIELDS["phone"])
        st.text_input("Address", key="pr_address", max_chars=pst.TEXT_FIELDS["address"])
        a, b = st.columns(2)
        a.text_input("NTN / tax number (optional)", key="pr_ntn", max_chars=pst.TEXT_FIELDS["ntn"])
        b.text_input("Thank-you line (bottom)", key="pr_footer", max_chars=pst.TEXT_FIELDS["footer"])
        with st.container(border=True):
            st.markdown("**Logo** (prints in black and white at the top of the bill; saved on its own)")
            if s.get("logo"):
                st.image(base64.b64decode(s["logo"]["png_b64"]), width=160)
                st.button("Remove logo", key="pr_logo_remove", on_click=printing_logo, args=(True,))
            st.file_uploader("PNG or JPG, a simple dark logo on white works best", type=["png", "jpg", "jpeg"],
                             key="pr_logo_file")
            st.button("Save logo", key="pr_logo_save", on_click=printing_logo)
    with t_stations:
        st.caption("Leave empty to print everything on one kitchen ticket. Add a station to send some menu categories "
                   "to their own printer, e.g. **BBQ** → BBQ, **Counter** → Beverages + Desserts. Everything else goes "
                   "to **Kitchen**. Then open each station's screen with its own link (in Test and preview).")
        cats = [c.get("category_name") for c in Catalog(db).categories() if c.get("category_name")]
        for i in range(ss.get("pr_station_rows", 0)):
            a, b = st.columns([1, 3])
            a.text_input("Station name", key=f"pr_st_name_{i}", max_chars=24, placeholder="e.g. BBQ")
            if ss.get(f"pr_st_cats_{i}"):
                ss[f"pr_st_cats_{i}"] = [c for c in ss[f"pr_st_cats_{i}"] if c in cats]
            b.multiselect("Menu categories", cats, key=f"pr_st_cats_{i}")
        st.button("➕ Add a station", key="pr_add_station", on_click=printing_add_station,
                  disabled=ss.get("pr_station_rows", 0) >= pst.MAX_STATIONS)
        st.caption("To delete a station, empty its name and categories, then save.")
    with t_test:
        a, b = st.columns(2)
        a.button("🖨 Test kitchen ticket", key="pr_test_k", on_click=printing_test, args=("kitchen",))
        b.button("🖨 Test bill", key="pr_test_b", on_click=printing_test, args=("bill",))
        st.caption("The test uses the SAVED settings: save first.")
        base = "http://<this-pc>:8501/?screen=kitchen&autoprint=1"
        links = [f"- **All stations:** `{base}`"] + [f"- **{n}:** `{base}&station={quote(n)}`"
                                                      for n in pst.station_names(s) if len(pst.station_names(s)) > 1]
        st.markdown("Kitchen screen links (replace `<this-pc>` with the computer's address):\n" + "\n".join(links))
        st.markdown("**Preview** (saved settings)")
        sample_settings = s
        a, b = st.columns(2)
        a.code(tkt.kitchen_ticket({"order_no": "ORD-2026-00042", "order_type": "pickup", "created_at": now.isoformat(),
                                   "customer": {"name": "Ali Khan"}, "lines": [
                                       {"qty": 2, "item_name": "Chicken Biryani"}, {"qty": 1, "item_name": "Raita"}]},
                                  sample_settings["paper_mm"], now_fn=lambda: now), language=None)
        b.code(bil.receipt_text({"bill_no": "BILL-PREVIEW", "branch_name": "PECHS", "created_at": now.isoformat(),
                                 "customer": "Ali Khan", "lines": [{"qty": 2, "item_name": "Chicken Biryani",
                                                                     "line_total_pkr": 840}],
                                 "subtotal": 840, "tax": 0, "total": 840, "paid": 840, "tips": 0, "balance": 0,
                                 "status": bil.PAID, "payments": [], "tax_percent": None}, for_customer=True,
                                width=tkt.columns(sample_settings["paper_mm"]),
                                header=[sample_settings["name"], "PECHS"] + [x for x in (
                                    sample_settings["address"], sample_settings["phone"] and
                                    f"Tel: {sample_settings['phone']}", sample_settings["ntn"] and
                                    f"NTN: {sample_settings['ntn']}") if x], footer=sample_settings["footer"]),
               language=None)
    st.button("💾 Save printing settings", key="pr_save", type="primary", on_click=printing_save,
              help="Saves the first three tabs. The logo has its own button.")


# ---------------------------------------------------------------- Menu: show or hide the "Coming soon" dishes
def menu_soon_save() -> None:
    ss = st.session_state
    try:
        guard("store.manage")
        shown = mnu.set_show_coming_soon(ss.db, ss["menu_show_soon"], by=_staff())
        flash("success", "Coming-soon dishes are now shown to customers." if shown else
              "Coming-soon dishes are now hidden from customers. Nothing was deleted: switch it on to show them again.")
    except stf.StaffError as exc:
        flash("error", str(exc))


def view_menu(db, branch_id, now):
    """Store settings -> Menu (docs/MENU.md). For now: the "Coming soon" dishes, shown or hidden everywhere customers look."""
    soon = [i for i in Catalog(db).items() if mnu.is_coming_soon(i)]
    ss = st.session_state
    ss["menu_show_soon"] = mnu.show_coming_soon(db)
    with st.container(border=True):
        st.markdown("#### 🕒 Coming soon dishes")
        st.caption("Dishes that are on the menu list but can't be ordered yet (still being set up). Choose whether "
                   "customers see them as *Coming soon* on the website, in the app, on WhatsApp and in the AI chat.")
        a, b = st.columns([3, 1], vertical_alignment="center")
        a.toggle("Show “Coming soon” dishes to customers", key="menu_show_soon", on_change=menu_soon_save,
                 help="Off = customers don't see them anywhere, and the AI doesn't offer them. Nothing is deleted.")
        b.metric("Coming soon", len(soon))
        st.caption("Takes up to 30 seconds to reach the website and the chat. Every change is in the Activity log.")
    if not soon:
        st.info("No dishes are waiting to go on sale. Every dish on the menu can be ordered.")
        return
    st.subheader(f"Waiting to go on sale ({len(soon)})")
    st.dataframe([{"Dish": i.get("item_name"), "Category": i.get("category") or i.get("category_id"),
                   "Price (PKR)": i.get("base_price_pkr"), "Status": i.get("catalog_status") or "Draft"}
                  for i in sorted(soon, key=lambda i: (str(i.get("category") or ""), str(i.get("item_name"))))],
                 hide_index=True, height=420)
    st.caption("To put a dish on sale, set its catalog status to Active (data API / ingest) and switch it on for the "
               "branch.")


# ---------------------------------------------------------------- Pairings: "goes well with" (docs/PAIRINGS.md)
def pairings_count_again() -> None:
    ss = st.session_state
    try:
        guard("reports.view")
    except stf.StaffError as exc:
        flash("error", str(exc))
        return
    doc = prs.count(ss.db, ss.branch_id)
    flash("success", f"Counted again: {doc['orders']} orders of the last {doc['days']} days.")


def view_pairings(db, branch_id, now) -> None:
    st.caption("Which dishes customers order TOGETHER at this branch, from real orders. The app uses this for its "
               "\"Saath mein kuch peene ko?\" / \"Meetha bhi ho jaye?\" suggestion: it offers the drink or dessert people "
               "most often take with what is already in the cart. Use it for deals too.")
    doc = prs.get(db, branch_id, refresh=False) or prs.count(db, branch_id)
    a, b, c = st.columns(3)
    a.metric("Orders counted", doc["orders"])
    b.metric("Pairs found", len(doc["pairs"]))
    c.metric("Counted at", doc["computed_at"][11:16], help=f"{doc['computed_at'][:10]}; counted again every "
                                                            f"{config.PAIRINGS_REFRESH_HOURS:g} hours by itself")
    st.button("🔄 Count again now", on_click=pairings_count_again, key="pr_again")
    if not config.PAIRINGS_ENABLED:
        st.warning("PAIRINGS_ENABLED is false: the app suggests best sellers, not pairings.")
    elif not prs.enough_data(doc):
        st.info(f"Not enough orders yet: {doc['orders']} of the {config.PAIRINGS_MIN_ORDERS} needed in the last "
                f"{doc['days']} days. Until then the app suggests this branch's best sellers.")
    rows = prs.report(doc, Catalog(db))
    if not rows:
        st.info(f"No dishes were ordered together at least {config.PAIRINGS_MIN_TOGETHER} times yet.")
        return
    st.dataframe([{"Dish": r["dish"], "Goes with": r["goes_with"], "Orders together": r["orders_together"],
                   "% of dish orders": r["share_pct"], "% the other way": r["reverse_pct"]} for r in rows],
                 hide_index=True)
    st.caption("Read a row as: of all orders with the Dish, this % also had the Goes-with dish. A pair is used for the "
               f"suggestion when it was ordered together at least {config.PAIRINGS_MIN_TOGETHER} times and in at least "
               f"{config.PAIRINGS_MIN_SHARE:.0%} of the orders with the dish.")
    st.download_button("Download CSV", rpt.to_csv(rows), file_name=f"pairings_{branch_id}_{now:%Y-%m-%d}.csv",
                       mime="text/csv", key="pr_csv")


# ---------------------------------------------------------------- Leads: who agreed to offers (docs/MARKETING.md)
def leads_downloaded(rows: list, filters: str) -> None:
    """The CSV button was pressed: write it to the activity log (who, when, how many numbers)."""
    ss = st.session_state
    try:
        guard("leads.export")
    except stf.StaffError as exc:
        flash("error", str(exc))
        return
    mkt.log_export(ss.db, rows, by=_staff(), filters=filters, now=now_pkt())


def view_leads(db, branch_id, now) -> None:
    st.caption("Customers who ticked \"Send me offers\" at sign-up, at checkout or in Account. Only people who said YES may "
               "get offers. Numbers are hidden here; a manager can download the list with full numbers (every download is "
               "written to the Activity log).")
    c = mkt.counts(db)
    a, b = st.columns(2)
    a.metric("Said yes to offers", c["yes"])
    b.metric("Switched offers off", c["no"])
    names = _branch_names(db)
    f1, f2, f3 = st.columns(3)
    consent = f1.radio("Show", ["Yes", "No", "All"], horizontal=True, key="ld_consent")
    branch = f2.selectbox("Has ordered at", ["Any branch", *names.values()], key="ld_branch")
    active = f3.selectbox("Last order", ["Any time", "In the last 30 days", "In the last 90 days", "No order needed"],
                          key="ld_active")
    g1, g2 = st.columns(2)
    source = g1.selectbox("Where they said it", ["Anywhere", *mkt.SOURCES.values()], key="ld_source")
    since = g2.date_input("Changed on or after", value=None, key="ld_since")
    branch_id_ = next((k for k, v in names.items() if v == branch), None)
    source_ = next((k for k, v in mkt.SOURCES.items() if v == source), None)
    days = {"In the last 30 days": 30, "In the last 90 days": 90}.get(active)
    rows = mkt.leads(db, consent=consent.lower(), source=source_, branch_id=branch_id_,
                     since=since.isoformat() if since else None, ordered_within_days=days, now_fn=lambda: now)
    if not rows:
        st.info("Nobody matches. Customers appear here once they tick \"Send me offers\".")
        return
    st.dataframe([{"Name": r["name"], "Number": r["phone_masked"], "Offers": "✅ Yes" if r["ok"] else "⛔ No",
                   "Since": (r["at"] or "")[:10], "How": mkt.SOURCES.get(r["source"], r["source"]),
                   "Orders": r["orders"], "Last order": r["last_order"] or "",
                   "Last branch": names.get(r["last_branch"], "")} for r in rows], hide_index=True)
    yes = sum(1 for r in rows if r["ok"])
    if allowed("leads.export"):
        filters = f"{consent}, {branch}, {active}, {source}" + (f", since {since}" if since else "")
        st.download_button(f"⬇️ Download {yes} numbers (CSV, only people who said yes)", mkt.export_csv(db, rows),
                           file_name=f"offers_list_{now:%Y-%m-%d}.csv", mime="text/csv", disabled=not yes,
                           on_click=leads_downloaded, args=(rows, filters), key="ld_csv")
        st.caption("Keep this file private. Send offers only to these numbers, and remove anyone who asks to stop.")
    else:
        st.caption("Downloading the list with full numbers is for managers (permission: leads.export).")


# ---------------------------------------------------------------- my PIN
def change_my_pin() -> None:
    ss = st.session_state
    try:
        if ss.get("my_new") != ss.get("my_new2"):
            raise stf.StaffError("The two new PINs are different.")
        stf.set_pin(ss.db, ss["me"]["username"], ss.get("my_new"), old_pin=ss.get("my_old") or "", by=_staff())
        flash("success", "Your PIN is changed.")
    except stf.StaffError as exc:
        flash("error", str(exc))
    for key in ("my_old", "my_new", "my_new2"):
        ss.pop(key, None)


VIEW_FUNCTIONS = {}            # filled below, after every view function exists


# ---------------------------------------------------------------- 🔔 sound alerts (app/live.py)
def alert_watch() -> str:
    """Which orders ring for this person: new ones to accept, or (kitchen-only accounts, or ORDER_AUTO_ACCEPT on) new ones
    arriving in the kitchen."""
    if config.ORDER_AUTO_ACCEPT:
        return "kitchen" if allowed("orders.accept") or allowed("kitchen.update") else ""
    return "accept" if allowed("orders.accept") else "kitchen" if allowed("kitchen.update") else ""


def alerts(db, branch_id) -> None:
    """Checks for new orders / bookings, shows a pop-up and plays the sound. Runs every STAFF_REFRESH_SECONDS on its own,
    whatever screen is open (a Streamlit "fragment": only this small part refreshes)."""
    ss = st.session_state
    memory = ss.get("live_memory")
    if not memory or memory["branch"] != branch_id:
        memory = ss["live_memory"] = live.new_memory(branch_id)
    watch = alert_watch()
    bookings = allowed("reservations.manage") or allowed("floor.manage")
    chats = allowed("chats.reply") and config.LIVE_CHAT_ENABLED
    if not watch and not bookings and not chats and not allowed("complaints.manage"):
        return
    if chats and wa.enabled():                    # WhatsApp chats: "nobody answered" and quiet-chat endings reach WhatsApp
        try:
            wa.sweep(db)
            wa.ask_ratings(db)                    # "how was your food?" (the API does this too; each order once)
        except Exception:
            pass
    events = live.check(db, memory, watch=watch, bookings=bookings, chats=chats,
                        complaints=allowed("complaints.manage"))
    left, right = st.columns([3, 2], vertical_alignment="center")
    sound_on = left.toggle("🔔 Sound", value=config.STAFF_ALERT_SOUND, key="alert_sound",
                           help="A ding-dong for every new order, a soft tone for new bookings. Keep this screen open.")
    for e in events:
        st.toast(e["text"])
    if events:
        ss["last_alert"] = f"{now_pkt():%H:%M} · {events[-1]['text']}"
        if sound_on:
            kind = next((k for k in ("order", "chat", "booking") if any(e["sound"] == k for e in events)), "booking")
            st.audio(live.fresh_sound(kind, memory["rings"]), format="audio/wav", autoplay=True)
    if right.button("▶ Test", key="alert_test",
                    help="Tap once after opening the app: browsers only play sounds after you have tapped the page."):
        st.audio(live.fresh_sound("order", int(time.time())), format="audio/wav", autoplay=True)
    if ss.get("last_alert"):
        st.caption(f"Last alert: {ss['last_alert']}")


def run_alerts(db, branch_id) -> None:
    if REFRESH_SECONDS > 0:
        st.fragment(run_every=f"{max(REFRESH_SECONDS, 3)}s")(alerts)(db, branch_id)
    else:
        alerts(db, branch_id)


# ---------------------------------------------------------------- kitchen display (tablet)
KDS_COLOURS = {"ok": ("#2DA44E", "#F3FBF5"), "soon": ("#E8A33D", "#FDF3E2"), "late": ("#B42318", "#FFDAD6")}


def kds_tile(order: dict, now, styles: list) -> None:
    no, kind = order["order_no"], order["order_type"]
    key = "kds_" + no.replace("-", "_")
    cooking = accepted_minutes(order, now) or 0
    estimate = order.get("estimated_minutes") or 20
    level = "late" if cooking > estimate else "soon" if cooking >= 0.75 * estimate else "ok"
    edge, fill = KDS_COLOURS[level]
    styles.append(f".st-key-{key} {{ border-left: 12px solid {edge} !important; background: {fill}; }}")
    with st.container(border=True, key=key):
        st.markdown(f"### {TYPE_ICON.get(kind, '')} #{no[-4:]} · {how_long(cooking)}")
        where = {"dine_in": f"Table {order.get('table_no')}", "delivery": "Delivery",
                 "pickup": "Pickup" + (f" · ready by {order['pickup_at'][11:16]}" if order.get("pickup_at") else "")}[kind]
        st.caption(f"{no} · {where} · {order['customer']['name'].split(' ')[0]} · estimate {estimate} min")
        lines = []
        for ln in order["lines"]:
            extras = f" + {', '.join(a['name'] for a in ln['add_ons'])}" if ln.get("add_ons") else ""
            lines.append(f"- **{ln['qty']} ×** {ln['item_name']}{svc.size_suffix(ln.get('size'))}{extras}"
                         + "".join(f"  \n  ↳ **{p['qty'] * ln['qty']} ×** {p['item_name']}" for p in ln.get("parts") or [])
                         + (f"  \n  ⚠️ _{ln['notes']}_" if ln.get("notes") else ""))
        st.markdown("\n".join(lines))
        if order.get("note"):
            st.warning(f"Note: {order['note']}")
        if level == "late":
            st.error(f"Late by {how_long(cooking - estimate)}")
        st.button("✅ Ready", key=f"{key}_ready", on_click=act, args=(no, svc.READY), type="primary")
        st.button("🖨 Ticket" + (" again" if order.get("kitchen_printed_at") else ""), key=f"{key}_print",
                  on_click=print_ticket, args=(no,))


# ---------------------------------------------------------------- printing (app/tickets.py, docs/PRINTING.md)
def _print_settings(branch_id=None) -> dict:
    ss = st.session_state
    return pst.get(ss.db, branch_id or ss.get("branch_id"))


def _screen_station(settings: dict) -> str | None:
    """The station this screen prints (None = all of them), chosen on the kitchen screens or with &station= in the link."""
    names = pst.station_names(settings)
    chosen = st.session_state.get("print_station") or STATION
    return chosen if len(names) > 1 and chosen in names else None


def print_ticket(order_no: str) -> None:
    """The 🖨 button: queue this order's kitchen ticket(s) (a reprint if it was printed before)."""
    ss = st.session_state
    try:
        order = svc.get_order(ss.db, order_no)
    except svc.OrderError as exc:
        flash("error", str(exc))
        return
    settings = _print_settings(order.get("branch_id"))
    station = _screen_station(settings)
    again = bool(order.get("kitchen_printed_at"))
    tkt.claim_kitchen_print(ss.db, order_no, by=_staff(), station=station)
    texts = tkt.kitchen_tickets(ss.db, order, settings, station=station, reprint=again)
    if not texts:
        flash("info", f"{order_no} has nothing for the {station} station.")
        return
    ss["print_job"] = {"texts": texts, "title": order_no, "n": time.time(), "paper_mm": settings["paper_mm"]}


def print_bill(bill_no: str) -> None:
    ss = st.session_state
    bill = bil.get_bill(ss.db, bill_no)
    settings = _print_settings(bill.get("branch_id"))
    ss["print_job"] = {"texts": tkt.bill_tickets(bill, settings, raast.for_bill(ss.db, bill)), "title": bill_no, "n": time.time(),
                       "paper_mm": settings["paper_mm"]}


def autoprint_toggle() -> None:
    settings = _print_settings()
    names = pst.station_names(settings)
    if len(names) > 1:
        options = ["All stations"] + names
        start = STATION if STATION in names else "All stations"
        st.selectbox("🖨 This screen prints", options, index=options.index(start), key="print_station_pick",
                     help="Each kitchen station can have its own printer and screen. Choose which tickets THIS screen "
                          "prints (or add &station=BBQ to the screen's link).")
        pick = st.session_state.get("print_station_pick")
        st.session_state["print_station"] = None if pick == "All stations" else pick
    st.toggle("🖨 Auto-print new tickets", value=AUTOPRINT or settings["auto_print_kitchen"], key="autoprint",
              help=f"Prints every accepted order's kitchen ticket once ({settings['paper_mm']} mm paper, "
                   f"{settings['kitchen_copies']} cop{'y' if settings['kitchen_copies'] == 1 else 'ies'}). For printing "
                   "without the print window, start Chrome with --kiosk-printing (docs/PRINTER_SETUP.md).")


def print_jobs(db, branch_id, view) -> None:
    """Prints what is queued: the 🖨 button's ticket, and (Auto-print on, kitchen screens) every new ticket once."""
    ss = st.session_state
    texts, title = [], "Print"
    settings = pst.get(db, branch_id)
    paper = settings["paper_mm"]
    job = ss.pop("print_job", None)
    if job:
        texts, title, paper = list(job["texts"]), job["title"], job.get("paper_mm") or paper
    if ss.get("autoprint") and view in ("Kitchen display", "Kitchen"):
        station = _screen_station(settings)
        for order in tkt.to_print(db, branch_id, station=station, settings=settings):
            if tkt.claim_kitchen_print(db, order["order_no"], by=_staff(), station=station):   # one screen wins each order
                texts += tkt.kitchen_tickets(db, order, settings, station=station)
                title = order["order_no"]
    if not texts:
        return
    ss["last_print"] = f"{now_pkt():%H:%M} · {len(texts)} ticket(s)"
    components.html(tkt.page(texts, paper_mm=paper, title=title) + f"<!-- {time.time()} -->", height=1)


def view_kds(db, branch_id, now) -> None:
    """The kitchen tablet: big tiles, oldest first, coloured by how long they have been cooking."""
    cooking = svc.list_orders(db, branch_id=branch_id, statuses=[svc.CONFIRMED], oldest_first=True)
    ready = svc.list_orders(db, branch_id=branch_id, statuses=[svc.READY], oldest_first=True)
    to_make = Counter()
    for order in cooking:
        for ln in order["lines"]:
            to_make[ln["item_name"]] += ln["qty"]
    with st.container(key="kds_bar"):
        st.markdown(f"🍳 Cooking **{len(cooking)}** · ✅ Ready **{len(ready)}** · 🕐 {now:%H:%M}")
        autoprint_toggle()
        if to_make:
            st.markdown("Still to make: " + " · ".join(f"**{qty} ×** {name}" for name, qty in to_make.most_common()))
    if not cooking:
        st.info("Nothing to cook right now. New orders appear here by themselves.")
    styles: list = []
    per_row = 3
    for start in range(0, len(cooking), per_row):
        for col, order in zip(st.columns(per_row), cooking[start:start + per_row]):
            with col:
                kds_tile(order, now, styles)
    if styles:
        st.markdown("<style>" + "\n".join(styles) + "</style>", unsafe_allow_html=True)
    if ready:
        st.subheader(f"Ready ({len(ready)})")
        recent = ready[-8:]
        for col, order in zip(st.columns(4) * 2, recent):
            with col.container(border=True, key=f"kds_ready_{order['order_no'].replace('-', '_')}"):
                st.markdown(f"**{TYPE_ICON.get(order['order_type'], '')} #{order['order_no'][-4:]}** · "
                            f"{order['customer']['name'].split(' ')[0]}")
                st.button("↩ Undo", key=f"kds_{order['order_no']}_undo", on_click=act,
                          args=(order["order_no"], svc.CONFIRMED))


def render(db, branch_id, view) -> None:
    now = now_pkt()
    show_flashes()
    if view != "Kitchen display":                       # the tablet has its own bar with the counts
        counts = Counter(o["status"] for o in svc.list_orders(db, branch_id=branch_id, statuses=svc.OPEN_STATUSES, limit=500))
        if view not in ("Home",) and SECTION_OF.get(view) == "Orders":
            st.caption(f"New {counts[svc.PENDING]} · Cooking {counts[svc.CONFIRMED]} · Ready {counts[svc.READY]} · "
                       f"Out for delivery {counts[svc.OUT_FOR_DELIVERY]} · updated {now:%H:%M:%S}")
    VIEW_FUNCTIONS[view](db, branch_id, now)
    print_jobs(db, branch_id, view)


# ---------------------------------------------------------------- the frame: header, menu, Home
def go_to(view: str) -> None:
    st.session_state["view"] = view


def page_header(db, branch_id, branch_name, view) -> None:
    """Where you are (group › screen) on the left; the branch's state as small chips on the right."""
    left, right = st.columns([3, 2], vertical_alignment="bottom")
    crumb = SECTION_OF.get(view, "")
    left.markdown(f'<div class="ut-crumb">{crumb or "&nbsp;"}</div>'
                  f'<div class="ut-title">{VIEW_ICONS.get(view, "")} {view}</div>', unsafe_allow_html=True)
    chips = [f'<span class="ut-chip">📍 {branch_name}</span>']
    shop = hrs.status(db, branch_id)
    chips.append(f'<span class="ut-chip {"good" if shop["accepting"] else "bad"}">'
                 f'{"🟢 Taking orders" if shop["accepting"] else "🔴 " + shop["text"]}</span>')
    day = dys.current_day(db, branch_id)
    opened = datetime.fromisoformat(day["opened_at"]) if day else None
    now = now_pkt()
    old = bool(opened) and now - opened > timedelta(hours=24)            # nobody closed it: today's sales land on that day
    since = "" if not opened else f"{opened:%H:%M}" if opened.date() == now.date() else f"{opened.day} {opened:%b}, {opened:%H:%M}"
    chips.append(f'<span class="ut-chip {"bad" if old else "good"}">💰 Day open since {since}</span>' if day else
                 '<span class="ut-chip bad">💰 Day not started</span>')
    right.markdown(f'<div class="ut-chips">{"".join(chips)}</div>', unsafe_allow_html=True)
    if old and view in ("Home", "Bills", "Day Close", "Today"):
        st.warning(f"⚠️ This day has been open for **{how_long(int((now - opened).total_seconds() // 60))}** (since {since}). "
                   "New payments are still counted on that old day. "
                   + ("Count the cash and close it below, then start a new day." if view == "Day Close" else
                      "Close it on the Day Close screen, then start a new day." if allowed("day.manage") else
                      "Ask a manager to close it and start a new day."))


def nav_badges(db, branch_id) -> dict:
    """Small numbers next to menu items that need someone: new orders, waiting chats, open complaints."""
    out_ = {}
    if allowed("orders.accept"):
        out_["New orders"] = db["orders"].count_documents({"branch_id": branch_id, "status": svc.PENDING})
    if allowed("chats.reply") and config.LIVE_CHAT_ENABLED:
        out_["Live chats"] = sum(c["state"] == lch.WAITING for c in lch.open_chats(db, branch_id))
    if allowed("complaints.manage"):
        out_["Complaints"] = db["complaints"].count_documents({"branch_id": branch_id, "status": cmp.OPEN})
    return {k: v for k, v in out_.items() if v}


def nav_menu(db, branch_id, my_views: list, view: str) -> None:
    """The grouped menu: Home, then one small heading per group with its screens (only the ones you may open)."""
    badges = nav_badges(db, branch_id)

    def item(v):
        label = f"{VIEW_ICONS.get(v, '')}  {v}" + (f"  ·  {badges[v]}" if badges.get(v) else "")
        st.button(label, key=f"nav_{v}", on_click=go_to, args=(v,), use_container_width=True,
                  type="primary" if v == view else "secondary")
    item("Home")
    for section, views in SECTIONS:
        mine = [v for v in views if v in my_views]
        if mine:
            st.markdown(f'<p class="ut-section">{section}</p>', unsafe_allow_html=True)
            for v in mine:
                item(v)


def view_home(db, branch_id, now) -> None:
    """Today at a glance, with only the numbers this person's role is about, and a button to open each."""
    today = now.date().isoformat()
    cards = []                                         # (label, value, note, screen to open)
    if any(allowed(p) for p in ("orders.accept", "kitchen.update", "orders.view")):
        counts = Counter(o["status"] for o in svc.list_orders(db, branch_id=branch_id, statuses=svc.OPEN_STATUSES,
                                                               limit=500))
        if allowed("orders.accept"):
            cards.append(("New orders waiting", counts[svc.PENDING], "to accept", "New orders"))
        if allowed("kitchen.update"):
            cards.append(("In the kitchen", counts[svc.CONFIRMED], f"{counts[svc.READY]} ready", "Kitchen"))
        if allowed("orders.handover"):
            cards.append(("Out for delivery", counts[svc.OUT_FOR_DELIVERY], "on the road", "Pickup & delivery"))
    if allowed("orders.view"):
        done = svc.list_orders(db, branch_id=branch_id, business_date=today, statuses=[svc.COMPLETED], limit=1000)
        cards.append(("Sales today", f"PKR {sum(o['total_pkr'] for o in done):,}", f"{len(done)} completed orders", "Today"))
    if allowed("reservations.manage") or allowed("floor.manage"):
        rows = rsv.list_reservations(db, branch_id=branch_id, date=today, statuses=[rsv.BOOKED, rsv.SEATED])
        seated = sum(r["status"] == rsv.SEATED for r in rows)
        cards.append(("Bookings today", len(rows), f"{seated} seated now",
                      "Reservations" if allowed("reservations.manage") else "Floor"))
    if allowed("bills.manage"):
        open_bills = bil.list_bills(db, branch_id=branch_id, statuses=list(bil.OPEN_BILL_STATUSES))
        cards.append(("Bills to collect", len(open_bills),
                      f"PKR {sum(b.get('balance') or 0 for b in open_bills):,} unpaid", "Bills"))
    if allowed("chats.reply") and config.LIVE_CHAT_ENABLED:
        waiting = sum(c["state"] == lch.WAITING for c in lch.open_chats(db, branch_id))
        cards.append(("Customers waiting", waiting, "in Live chats", "Live chats"))
    if allowed("complaints.manage"):
        cards.append(("Open complaints", db["complaints"].count_documents({"branch_id": branch_id, "status": cmp.OPEN}),
                      "not answered yet", "Complaints"))
    if allowed("ratings.view"):
        week = rtg.stats(db, branch_ids=[branch_id], days=7, now_fn=lambda: now)["total"]
        cards.append(("Food rating", f"{week['food']} ⭐" if week["food"] else "–", f"{week['ratings']} ratings in 7 days",
                      "Ratings"))
    if allowed("inventory.view"):
        totals = inv.stock_view(db, branch_id)["totals"]
        cards.append(("Stock to reorder", totals["reorder"] + totals["out"], f"{totals['out']} out of stock", "Stock"))

    if cards:
        for start in range(0, len(cards), 4):
            cols = st.columns(4)
            for col, (label, value, note, target) in zip(cols, cards[start:start + 4]):
                with col.container(border=True, key=f"home_card_{target.replace(' ', '_').replace('&', 'and')}"):
                    st.metric(label, value)
                    st.caption(note)
                    if target in VIEW_FUNCTIONS and any(allowed(p) for p in _perms(VIEWS.get(target))):
                        st.button(f"Open {target} →", key=f"home_open_{target}", on_click=go_to, args=(target,),
                                  use_container_width=True)
    st.markdown("#### Go to")
    groups = [(sec, [v for v in views if v in st.session_state.get("my_views", [])]) for sec, views in SECTIONS]
    groups = [(sec, vs) for sec, vs in groups if vs]
    for start in range(0, len(groups), 4):
        cols = st.columns(4)
        for col, (sec, vs) in zip(cols, groups[start:start + 4]):
            with col.container(border=True):
                st.markdown(f"**{SECTION_ICONS.get(sec, '')} {sec}**")
                for v in vs:
                    st.button(f"{VIEW_ICONS.get(v, '')} {v}", key=f"home_go_{v}", on_click=go_to, args=(v,),
                              use_container_width=True)


def _perms(perm) -> tuple:
    return () if perm is None else (perm,) if isinstance(perm, str) else tuple(perm)


VIEW_FUNCTIONS.update({"Home": view_home, "New orders": view_new, "Kitchen": view_kitchen, "Kitchen display": view_kds,
                       "Pickup & delivery": view_handover, "Riders": view_riders, "Floor": view_floor,
                       "Reservations": view_reservations, "Bills": view_bills, "Day Close": view_day, "Start Day": view_start_day, "Today": view_today,
                       "Stock": view_stock, "Purchasing": view_purchasing, "Stock count": view_count,
                       "Reports": view_reports, "Pairings": view_pairings, "Ask AI": view_ask_ai, "Customers": view_customers,
                       "Delivery areas": view_delivery, "Menu": view_menu, "Opening hours": view_hours, "Deals": view_deals,
                       "Printing": view_printing,
                       "Live chats": view_live_chats, "Chat history": view_chat_history, "Complaints": view_complaints, "Ratings": view_ratings, "Loyalty": view_loyalty,
                       "Leads": view_leads, "Activity": view_activity, "Staff": view_staff})
LIVE_VIEWS = ("Home", "Start Day", "New orders", "Kitchen", "Kitchen display", "Pickup & delivery", "Floor", "Reservations", "Bills", "Today")   # worth auto-refreshing


# ---------------------------------------------------------------- page
db = connect()
me = sign_in(db)                                        # stops here with the login (or first-admin) form if needed
branches = [b for b in db["branches"].find({}, {"branch_name": 1}).sort("_id") if stf.can_use_branch(me, b["_id"])]
with st.sidebar:
    st.markdown('<p class="ut-brand">🍽️ Urban Tandoor <span>· Staff</span></p>', unsafe_allow_html=True)
    names = {b["branch_name"]: b["_id"] for b in branches}
    if not names:
        st.error("Your account has no branch. Ask an admin.")
        st.stop()
    branch_name = st.selectbox("Branch", list(names), key="branch", label_visibility="collapsed")
    st.session_state.branch_id = names[branch_name]
    my_views = [v for v, perm in VIEWS.items() if any(allowed(p) for p in _perms(perm))]
    if not my_views:
        st.warning("Your role has no screens yet. Ask an admin.")
        st.stop()
    waiting = starts_day_first(db, me, names[branch_name])     # a cashier before Start Day: only that one screen
    if waiting:
        my_views = ["Start Day"]
    st.session_state["my_views"] = my_views
    if TABLET and not st.session_state.get("_tablet_view") and "Kitchen display" in my_views:
        st.session_state["view"] = "Kitchen display"            # ?screen=kitchen opens the tablet screen first
        st.session_state["_tablet_view"] = True
    if st.session_state.get("view") not in my_views + ([] if waiting else ["Home"]):
        st.session_state["view"] = "Home" if START_SCREEN == "Home" and not waiting else (
            START_SCREEN if START_SCREEN in my_views else my_views[0])
    view = st.session_state["view"]
    if waiting:
        st.caption("💰 Start the day to open your screens.")
    else:
        nav_menu(db, names[branch_name], my_views, view)
    st.divider()
    auto = st.toggle("Refresh automatically", value=REFRESH_SECONDS > 0, disabled=REFRESH_SECONDS <= 0, key="auto")
    if view != "Kitchen display" and not waiting:
        run_alerts(db, names[branch_name])
    st.caption("New chat orders wait in **New orders** for Accept." if not config.ORDER_AUTO_ACCEPT else
               "ORDER_AUTO_ACCEPT is on: chat orders go straight to the kitchen.")
    with st.expander(f"👤 {me['name']} · {stf.ROLE_DEFAULTS.get(me['role'], (me['role'],))[0]}"):
        st.markdown("**Change my PIN**")
        st.text_input("Current PIN", type="password", key="my_old")
        st.text_input("New PIN", type="password", key="my_new")
        st.text_input("New PIN again", type="password", key="my_new2")
        st.button("Change PIN", key="my_pin_go", on_click=change_my_pin)
    st.button("Log out", key="logout", on_click=do_logout, use_container_width=True)
    components.html(MENU_DRAWER_JS, height=1)

if view == "Kitchen display":                               # the tablet: orders first; a small heading + sound controls
    head, sound_box = st.columns([3, 2], vertical_alignment="center")
    head.markdown(f"#### 🍳 Kitchen · {branch_name}")
    with sound_box:
        run_alerts(db, names[branch_name])
else:
    page_header(db, names[branch_name], branch_name, view)
if auto and REFRESH_SECONDS > 0 and view in LIVE_VIEWS:
    st.fragment(run_every=f"{REFRESH_SECONDS}s")(render)(db, names[branch_name], view)
else:
    render(db, names[branch_name], view)
