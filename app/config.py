"""Settings, read once from environment variables / the .env file."""
import os
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

ROOT = Path(__file__).resolve().parents[1]
JSON_DIR = ROOT / "data" / "json"

MONGODB_URI = os.getenv("MONGODB_URI", "mongodb://localhost:27017")
MONGODB_DB = os.getenv("MONGODB_DB", "urban_tandoor")

EMBEDDING_PROVIDER = os.getenv("EMBEDDING_PROVIDER", "gemini").lower()      # gemini | fake
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")
GEMINI_EMBED_MODEL = os.getenv("GEMINI_EMBED_MODEL", "gemini-embedding-001")
EMBEDDING_DIM = int(os.getenv("EMBEDDING_DIM", "768"))
EMBED_BATCH_SIZE = int(os.getenv("EMBED_BATCH_SIZE", "20"))
EMBED_SLEEP_SECONDS = float(os.getenv("EMBED_SLEEP_SECONDS", "1.0"))

VECTOR_SEARCH_MODE = os.getenv("VECTOR_SEARCH_MODE", "auto").lower()         # auto | atlas | python
VECTOR_INDEX_NAME = "documents_vector_index"
AUTO_REINDEX = os.getenv("AUTO_REINDEX", "true").lower() in ("1", "true", "yes")

# ---- chatbot ----
GEMINI_CHAT_MODEL = os.getenv("GEMINI_CHAT_MODEL", "gemini-3.5-flash-lite")
CHAT_MAX_TURNS = int(os.getenv("CHAT_MAX_TURNS", "10"))        # conversation turns kept as context
CHAT_MAX_STEPS = int(os.getenv("CHAT_MAX_STEPS", "6"))         # tool-calling rounds allowed per question
CHAT_MAX_INPUT_CHARS = int(os.getenv("CHAT_MAX_INPUT_CHARS", "600"))
GEMINI_THINKING_LEVEL = os.getenv("GEMINI_THINKING_LEVEL", "low").lower()   # low | medium | high | "" (model default); Gemini 3 only
CHAT_TIMEOUT_SECONDS = int(os.getenv("CHAT_TIMEOUT_SECONDS", "20"))

# ---- saved chat sessions ----
CHAT_PERSIST_SESSIONS = os.getenv("CHAT_PERSIST_SESSIONS", "true").lower() in ("1", "true", "yes")
CHAT_SESSION_TTL_HOURS = float(os.getenv("CHAT_SESSION_TTL_HOURS", "24"))     # sliding: counted from the last message
CHAT_TRANSCRIPT_MESSAGES = int(os.getenv("CHAT_TRANSCRIPT_MESSAGES", "40"))   # messages kept per session (20 exchanges)

# ---- assistant persona & product pictures ----
ASSISTANT_NAME = os.getenv("ASSISTANT_NAME", "Urban Tandoor Concierge")
IMAGE_COLLECTION = "menu_images"
GEMINI_IMAGE_MODEL = os.getenv("GEMINI_IMAGE_MODEL", "gemini-nano-banana-2.1")
IMAGE_COST_USD = float(os.getenv("IMAGE_COST_USD", "0.034"))             # per picture; only used for the estimate shown before generating
IMAGE_SLEEP_SECONDS = float(os.getenv("IMAGE_SLEEP_SECONDS", "2.0"))     # pause between generation calls
IMAGE_TIMEOUT_SECONDS = int(os.getenv("IMAGE_TIMEOUT_SECONDS", "90"))
SHOW_IMAGES = os.getenv("SHOW_IMAGES", "true").lower() in ("1", "true", "yes")


def _optional_money(name: str) -> float | None:
    """Empty or missing = "not configured" (None). A number = that amount in PKR."""
    raw = os.getenv(name, "").strip()
    return float(raw) if raw else None


# ---- orders (see docs/ORDERS.md) ----
ORDERS_ENABLED = os.getenv("ORDERS_ENABLED", "true").lower() in ("1", "true", "yes")       # can the chatbot place orders?
ORDER_TYPES = tuple(t.strip() for t in os.getenv("ORDER_TYPES", "pickup,dine_in,delivery").split(",") if t.strip())
ORDER_AUTO_ACCEPT = os.getenv("ORDER_AUTO_ACCEPT", "false").lower() in ("1", "true", "yes")  # false = staff must accept first
# known customers' orders go to the kitchen at once; a number without a finished order waits for staff (docs/ORDERS.md).
# The start value: each branch can switch it on Store settings > Printing.
ORDER_KNOWN_DIRECT = os.getenv("ORDER_KNOWN_DIRECT", "true").lower() in ("1", "true", "yes")
DELIVERY_FEE_PKR = _optional_money("DELIVERY_FEE_PKR")              # empty = the restaurant confirms the charge by phone
MIN_DELIVERY_ORDER_PKR = _optional_money("MIN_DELIVERY_ORDER_PKR")  # empty = no minimum
# delivery areas (see docs/DELIVERY.md): once a branch has areas, their fee / minimum replace the two settings above
DELIVERY_FREE_ABOVE_PKR = _optional_money("DELIVERY_FREE_ABOVE_PKR") if os.getenv("DELIVERY_FREE_ABOVE_PKR") is not None \
    else 2500.0                                                     # free delivery from this order total (new areas); empty = never
ORDER_LAST_CALL_MINUTES = int(os.getenv("ORDER_LAST_CALL_MINUTES", "30"))   # no customer orders this close to closing time
DELIVERY_SAMPLE_ZONES = os.getenv("DELIVERY_SAMPLE_ZONES", "true").lower() in ("1", "true", "yes")   # add sample areas once
STAFF_ACCESS_CODE = os.getenv("STAFF_ACCESS_CODE", "")              # code for the staff app (empty = open: local use only)
STAFF_API_KEY = os.getenv("STAFF_API_KEY", "")                      # X-Staff-Key header for /orders (empty = open: local use only)

# ---- tables and reservations (see docs/RESERVATIONS.md) ----
RESERVATIONS_ENABLED = os.getenv("RESERVATIONS_ENABLED", "true").lower() in ("1", "true", "yes")  # can the chatbot book?
RES_SLOT_MINUTES = int(os.getenv("RES_SLOT_MINUTES", "30"))                # bookings start every 30 min (19:00, 19:30)
RES_STAY_MINUTES = tuple(int(x) for x in os.getenv("RES_STAY_MINUTES", "60,90,120").split(","))  # party <=2, 3-4, 5+
STAFF_ALERT_SOUND = os.getenv("STAFF_ALERT_SOUND", "true").lower() in ("1", "true", "yes")       # ring for new orders
STAFF_ALERT_REPEAT_SECONDS = int(os.getenv("STAFF_ALERT_REPEAT_SECONDS", "120"))   # ring again while an order waits; 0 = once
# talk to staff in the chat (docs/LIVE_CHAT.md)
LIVE_CHAT_ENABLED = os.getenv("LIVE_CHAT_ENABLED", "true").lower() in ("1", "true", "yes")
LIVE_CHAT_WAIT_MINUTES = float(os.getenv("LIVE_CHAT_WAIT_MINUTES", "5"))    # nobody answers -> sorry + phone, bot again
LIVE_CHAT_IDLE_MINUTES = float(os.getenv("LIVE_CHAT_IDLE_MINUTES", "10"))   # no message either way -> back to the bot
# complaints (docs/COMPLAINTS.md)
COMPLAINT_DAYS = int(os.getenv("COMPLAINT_DAYS", "7"))                       # how long after an order a complaint can be made
COMPLAINT_CREDIT_DAYS = int(os.getenv("COMPLAINT_CREDIT_DAYS", "30"))        # a credit on the next order is valid this long
COMPLAINT_MAX_CREDIT_PKR = float(os.getenv("COMPLAINT_MAX_CREDIT_PKR", "2000"))  # the largest credit a manager can give
# start the day first (docs/BILLING.md): orders can only be accepted, and cashiers can only work, once the day is started
REQUIRE_OPEN_DAY = os.getenv("REQUIRE_OPEN_DAY", "true").lower() in ("1", "true", "yes")
# riders (docs/RIDERS.md)
RIDER_SESSION_HOURS = int(os.getenv("RIDER_SESSION_HOURS", "16"))            # a rider's login lasts one long shift
CUSTOMER_APP_URL = os.getenv("CUSTOMER_APP_URL", "https://urban-tandoor-app.vercel.app").strip().rstrip("/")   # rider link shown to staff
# ratings after an order (docs/RATINGS.md)
RATINGS_ENABLED = os.getenv("RATINGS_ENABLED", "true").lower() in ("1", "true", "yes")
RATING_ASK_MINUTES = int(os.getenv("RATING_ASK_MINUTES", "30"))              # ask this long after the order is completed
RATING_ASK_HOURS = int(os.getenv("RATING_ASK_HOURS", "6"))                   # WhatsApp: too late to ask after this
RATING_DAYS = int(os.getenv("RATING_DAYS", "7"))                             # how long an order can be rated
RATING_LOW_STARS = int(os.getenv("RATING_LOW_STARS", "2"))                   # this many stars or fewer opens a complaint
RATING_PUBLIC_MIN = int(os.getenv("RATING_PUBLIC_MIN", "5"))                 # customers see a dish's stars from this many ratings
# the public website (site/, app/routers/site.py): limits per internet address
SITE_BOOKINGS_PER_IP_DAY = int(os.getenv("SITE_BOOKINGS_PER_IP_DAY", "10"))   # tables booked with the website's form; 0 = no limit
SITE_TRACK_TRIES_PER_IP_HOUR = int(os.getenv("SITE_TRACK_TRIES_PER_IP_HOUR", "20"))   # WRONG order number + phone pairs; 0 = no limit
SITE_TRACK_DAYS = int(os.getenv("SITE_TRACK_DAYS", "2"))                      # an order can be found this many days after it was placed
# loyalty points (docs/LOYALTY.md). 1 point = PKR 1 off the food
LOYALTY_ENABLED = os.getenv("LOYALTY_ENABLED", "true").lower() in ("1", "true", "yes")   # until staff change it (Loyalty screen)
LOYALTY_PKR_PER_POINT = max(1.0, float(os.getenv("LOYALTY_PKR_PER_POINT", "10")))        # 1 point per this much food (10 = 10% back)
LOYALTY_BONUS_EVERY = int(os.getenv("LOYALTY_BONUS_EVERY", "10"))            # a bonus on every 10th completed order (0 = no bonus)
LOYALTY_BONUS_POINTS = int(os.getenv("LOYALTY_BONUS_POINTS", "200"))
LOYALTY_BONUS_MIN_ORDER_PKR = float(os.getenv("LOYALTY_BONUS_MIN_ORDER_PKR", "500"))   # smaller orders don't count towards it
LOYALTY_MIN_POINTS = int(os.getenv("LOYALTY_MIN_POINTS", "100"))             # points can be used from this balance
LOYALTY_MAX_PERCENT = min(90.0, float(os.getenv("LOYALTY_MAX_PERCENT", "50")))   # points pay at most this % of the food
# stamp card, refer a friend, the wheel, the suggestion box (docs/STAMP_CARD.md, docs/HUB.md)
REFERRAL_ENABLED = os.getenv("REFERRAL_ENABLED", "true").lower() in ("1", "true", "yes")   # until staff change it (Loyalty screen)
REFERRAL_MAX_PER_MONTH = int(os.getenv("REFERRAL_MAX_PER_MONTH", "10"))     # friends one member is rewarded for in 30 days
SPIN_ENABLED = os.getenv("SPIN_ENABLED", "false").lower() in ("1", "true", "yes")          # OFF until staff switch it on
SPIN_DAYS = int(os.getenv("SPIN_DAYS", "7"))                                # an order can be spun for this many days
SUGGESTIONS_PER_IP_DAY = int(os.getenv("SUGGESTIONS_PER_IP_DAY", "30"))     # suggestions per internet address; 0 = no limit


def _prizes(text: str) -> list:
    """"10:40,20:30" -> [(10, 40), (20, 30)]: points and how often (a weight). A part that makes no sense is left out."""
    found = []
    for part in text.split(","):
        points, _, weight = part.partition(":")
        if points.strip().isdigit() and weight.strip().isdigit() and int(points) > 0 and int(weight) > 0:
            found.append((int(points), int(weight)))
    return found


SPIN_PRIZES = _prizes(os.getenv("SPIN_PRIZES", "10:40,20:30,30:15,50:10,100:5"))   # average: 24.5 points = Rs 24.50 per spin
# voice notes in the app (docs/VOICE.md) - logged-in customers only; the audio is never stored
VOICE_ENABLED = os.getenv("VOICE_ENABLED", "true").lower() in ("1", "true", "yes")
VOICE_MAX_SECONDS = int(os.getenv("VOICE_MAX_SECONDS", "60"))                # the app stops recording here
VOICE_MAX_KB = int(os.getenv("VOICE_MAX_KB", "1500"))                        # a bigger file is refused (60 s is ~250-500 KB)
VOICE_PER_HOUR = int(os.getenv("VOICE_PER_HOUR", "20"))                      # voice notes per customer per hour
VOICE_URDU_AS = "urdu" if os.getenv("VOICE_URDU_AS", "roman").strip().lower() == "urdu" else "roman"  # spoken Urdu written as
GEMINI_VOICE_MODEL = os.getenv("GEMINI_VOICE_MODEL", "").strip() or GEMINI_CHAT_MODEL   # empty = the chat model
# printing on a thermal receipt printer (docs/PRINTING.md)
PRINT_PAPER_MM = 58 if os.getenv("PRINT_PAPER_MM", "80").strip() == "58" else 80   # 80 (default) or 58 mm paper
RES_STAY_CHOICES = tuple(int(x) for x in os.getenv("RES_STAY_CHOICES", "60,90,120").split(","))  # a guest may choose
RES_GAP_MINUTES = int(os.getenv("RES_GAP_MINUTES", "15"))                  # cleaning time after each booking
RES_GRACE_MINUTES = int(os.getenv("RES_GRACE_MINUTES", "15"))              # late by more than this = no-show
RES_MIN_LEAD_MINUTES = int(os.getenv("RES_MIN_LEAD_MINUTES", "30"))        # customers book at least this far ahead
RES_MAX_DAYS_AHEAD = int(os.getenv("RES_MAX_DAYS_AHEAD", "30"))
RES_MAX_PARTY = int(os.getenv("RES_MAX_PARTY", "12"))                      # bigger groups: call the restaurant
RES_NO_SHOW_LIMIT = int(os.getenv("RES_NO_SHOW_LIMIT", "0"))               # 0 = never block a number; 2 = block after 2 no-shows in 90 days
RES_RESERVED_SOON_MINUTES = int(os.getenv("RES_RESERVED_SOON_MINUTES", "60"))  # floor shows a table "reserved" this early

# ---- bills and Day Close (see docs/BILLING.md) ----
TAX_PERCENT = _optional_money("TAX_PERCENT")             # empty = tax not configured (your RULE005); e.g. 16 = 16% on the bill
TAX_LABEL = os.getenv("TAX_LABEL", "Sales tax")
MANAGER_CODE = os.getenv("MANAGER_CODE", "")             # only before staff logins exist: discounts, voids, cash out need it
TIP_PRESETS = tuple(int(x) for x in os.getenv("TIP_PRESETS", "5,10,15").split(",") if x.strip())  # % buttons on the bill
MAX_DISCOUNT_PERCENT = float(os.getenv("MAX_DISCOUNT_PERCENT", "50"))  # bigger discounts are refused
CASH_TOLERANCE_PKR = float(os.getenv("CASH_TOLERANCE_PKR", "0"))      # over/short beyond this needs a note at Day Close
DEFAULT_FLOAT_PKR = float(os.getenv("DEFAULT_FLOAT_PKR", "5000"))     # suggested opening cash in the drawer

# ---- staff logins, roles, activity log (see docs/STAFF.md) ----
STAFF_MIN_PIN_LENGTH = int(os.getenv("STAFF_MIN_PIN_LENGTH", "4"))
STAFF_MAX_FAILED_LOGINS = int(os.getenv("STAFF_MAX_FAILED_LOGINS", "5"))    # wrong PINs in a row before the account locks
STAFF_LOCK_MINUTES = int(os.getenv("STAFF_LOCK_MINUTES", "15"))
STAFF_TOKEN_HOURS = float(os.getenv("STAFF_TOKEN_HOURS", "8"))              # API login token lifetime (one shift)
STAFF_PIN_ROUNDS = int(os.getenv("STAFF_PIN_ROUNDS", "200000"))             # PBKDF2 rounds: slower = harder to guess
STAFF_IDLE_MINUTES = int(os.getenv("STAFF_IDLE_MINUTES", "30"))             # staff app logs out after this long unused (0 = never)
STAFF_TABLET_IDLE_MINUTES = int(os.getenv("STAFF_TABLET_IDLE_MINUTES", "720"))  # the same for the kitchen tablet (?screen=kitchen)

# ---- inventory and purchasing (see docs/INVENTORY.md) ----
INV_APPROVAL_PKR = float(os.getenv("INV_APPROVAL_PKR", "2000"))   # wastage / corrections worth more than this need a manager

# ---- Extra order details the chat collects (see docs/ORDERS.md) ----
PAYMENT_CHOICES = [p.strip().lower() for p in os.getenv("PAYMENT_CHOICES", "cash,card,online").split(",") if p.strip()]
PAYMENT_ONLINE_DETAILS = os.getenv("PAYMENT_ONLINE_DETAILS", "").strip()   # e.g. "JazzCash 0300 1234567 (Urban Tandoor)"
ORDER_PICKUP_MIN_LEAD_MINUTES = int(os.getenv("ORDER_PICKUP_MIN_LEAD_MINUTES", "20"))   # a later pickup: at least this far
ORDER_PICKUP_MAX_HOURS = int(os.getenv("ORDER_PICKUP_MAX_HOURS", "12"))                 # ... and at most this far ahead

# ---- Abuse protection for the public customer chat (see docs/PROTECTION.md) ----
CHAT_LIMIT_PER_HOUR = int(os.getenv("CHAT_LIMIT_PER_HOUR", "30"))           # messages per chat (?sid= link); 0 = no limit
CHAT_LIMIT_PER_DAY = int(os.getenv("CHAT_LIMIT_PER_DAY", "100"))
CHAT_IP_LIMIT_PER_HOUR = int(os.getenv("CHAT_IP_LIMIT_PER_HOUR", "120"))    # per internet address (a home shares one)
CHAT_IP_LIMIT_PER_DAY = int(os.getenv("CHAT_IP_LIMIT_PER_DAY", "400"))
CHAT_GLOBAL_LIMIT_PER_DAY = int(os.getenv("CHAT_GLOBAL_LIMIT_PER_DAY", "0"))  # the whole site; a ceiling for the AI bill
ORDER_MAX_OPEN_PER_PHONE = int(os.getenv("ORDER_MAX_OPEN_PER_PHONE", "2"))  # chat orders still in progress per phone
CHAT_MAX_ORDERS_PER_CHAT = int(os.getenv("CHAT_MAX_ORDERS_PER_CHAT", "3"))  # orders one chat may place per day
RES_MAX_ACTIVE_PER_PHONE = int(os.getenv("RES_MAX_ACTIVE_PER_PHONE", "2"))  # upcoming chat bookings per phone
ORDER_CALL_TO_CONFIRM = os.getenv("ORDER_CALL_TO_CONFIRM", "true").lower() in ("1", "true", "yes")   # the 📞 flag
ORDER_CALL_ABOVE_PKR = float(os.getenv("ORDER_CALL_ABOVE_PKR", "5000"))      # chat orders this big always get a call

# ---- AI manager assistant (see docs/ASSISTANT.md) ----
ASSISTANT_MODEL = os.getenv("ASSISTANT_MODEL", "").strip() or GEMINI_CHAT_MODEL   # empty = the same model as the customer chat
ASSISTANT_DAILY_LIMIT = int(os.getenv("ASSISTANT_DAILY_LIMIT", "100"))  # questions per person per day (0 = no limit)
ASSISTANT_MAX_STEPS = int(os.getenv("ASSISTANT_MAX_STEPS", "8"))        # look-up rounds allowed per question
ASSISTANT_MAX_TURNS = int(os.getenv("ASSISTANT_MAX_TURNS", "6"))        # earlier questions kept as context
ASSISTANT_MAX_INPUT_CHARS = int(os.getenv("ASSISTANT_MAX_INPUT_CHARS", "500"))

# ---- Customer app: accounts and the /chat API for the React app (see docs/APP_API.md) ----
CUSTOMER_PIN_MIN = int(os.getenv("CUSTOMER_PIN_MIN", "4"))                  # customers' PINs are 4 to 6 digits
CUSTOMER_PIN_MAX = int(os.getenv("CUSTOMER_PIN_MAX", "6"))
CUSTOMER_MAX_FAILED_LOGINS = int(os.getenv("CUSTOMER_MAX_FAILED_LOGINS", "5"))   # wrong PINs in a row before a pause
CUSTOMER_LOCK_MINUTES = int(os.getenv("CUSTOMER_LOCK_MINUTES", "15"))
CUSTOMER_REMEMBER_DAYS = int(os.getenv("CUSTOMER_REMEMBER_DAYS", "30"))     # "remember me on this phone"
CUSTOMER_SESSION_HOURS = int(os.getenv("CUSTOMER_SESSION_HOURS", "12"))     # without "remember me"
CUSTOMER_MAX_ADDRESSES = int(os.getenv("CUSTOMER_MAX_ADDRESSES", "3"))      # saved delivery addresses per account
CUSTOMER_LOGIN_TRIES_PER_IP_HOUR = int(os.getenv("CUSTOMER_LOGIN_TRIES_PER_IP_HOUR", "30"))   # 0 = no limit
CUSTOMER_SIGNUPS_PER_IP_DAY = int(os.getenv("CUSTOMER_SIGNUPS_PER_IP_DAY", "10"))             # 0 = no limit
CHAT_MAX_MESSAGES_PER_SESSION = int(os.getenv("MAX_USER_MESSAGES_PER_SESSION", "40"))   # same setting as the Streamlit chat
CHAT_REVIEW_MINUTES = int(os.getenv("CHAT_REVIEW_MINUTES", "15"))           # an order summary must be confirmed within this
UPSELL_MIN_PKR = float(os.getenv("UPSELL_MIN_PKR", "200"))                  # never suggest water / tea as the upsell
# "Goes well with" (docs/PAIRINGS.md): the upsell prefers the dish people order TOGETHER with what is in the cart
PAIRINGS_ENABLED = os.getenv("PAIRINGS_ENABLED", "true").lower() in ("1", "true", "yes")
PAIRINGS_DAYS = int(os.getenv("PAIRINGS_DAYS", "90"))                       # orders of the last 90 days are counted
PAIRINGS_MIN_ORDERS = int(os.getenv("PAIRINGS_MIN_ORDERS", "30"))           # fewer orders at a branch = best sellers instead
PAIRINGS_MIN_TOGETHER = int(os.getenv("PAIRINGS_MIN_TOGETHER", "3"))        # a pair needs at least 3 orders together
PAIRINGS_MIN_SHARE = float(os.getenv("PAIRINGS_MIN_SHARE", "0.15"))         # ... and 15 % of the orders with the cart dish
PAIRINGS_REFRESH_HOURS = float(os.getenv("PAIRINGS_REFRESH_HOURS", "24"))   # count again once a day
APP_CORS_ORIGINS = [o.strip() for o in os.getenv("APP_CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173,http://localhost:5174,http://localhost:5175").split(",")
                    if o.strip()]                                           # web addresses allowed to call the API
RESTAURANT_PHONE = os.getenv("RESTAURANT_PHONE", "0332 3126957").strip()  # shown in the app and on the website ("call us"); set it empty to hide
# Staff app -> Menu can change this; this is only the starting value (docs/MENU.md)
MENU_SHOW_COMING_SOON = os.getenv("MENU_SHOW_COMING_SOON", "true").strip().lower() not in ("0", "false", "no", "off")
# WhatsApp chatbot (docs/WHATSAPP.md): Meta's official WhatsApp Cloud API. The secrets live ONLY in .env.
WHATSAPP_ENABLED = os.getenv("WHATSAPP_ENABLED", "false").lower() in ("1", "true", "yes")
WHATSAPP_TOKEN = os.getenv("WHATSAPP_TOKEN", "").strip()                    # Meta access token (system user, permanent)
WHATSAPP_PHONE_NUMBER_ID = os.getenv("WHATSAPP_PHONE_NUMBER_ID", "").strip()  # API Setup -> "Phone number ID"
WHATSAPP_VERIFY_TOKEN = os.getenv("WHATSAPP_VERIFY_TOKEN", "").strip()      # any secret words you choose; typed in Meta too
WHATSAPP_APP_SECRET = os.getenv("WHATSAPP_APP_SECRET", "").strip()          # App settings -> Basic -> App secret
WHATSAPP_API_VERSION = os.getenv("WHATSAPP_API_VERSION", "v23.0").strip()
WHATSAPP_ORDER_UPDATES = tuple(s.strip().upper() for s in os.getenv(
    "WHATSAPP_ORDER_UPDATES", "CONFIRMED,READY,OUT_FOR_DELIVERY,REJECTED,CANCELLED").split(",") if s.strip())
WHATSAPP_MAX_PER_HOUR = int(os.getenv("WHATSAPP_MAX_PER_HOUR", "60"))       # messages per WhatsApp number per hour
API_TRUST_PROXY = os.getenv("API_TRUST_PROXY", "false").lower() in ("1", "true", "yes")   # read X-Forwarded-For (behind a proxy)
