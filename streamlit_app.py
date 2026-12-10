"""
Urban Tandoor chat assistant.     Run:  streamlit run streamlit_app.py

Streamlit re-runs this whole script on every interaction. Anything that must survive between runs (the agent, the
conversation, the cart) lives in st.session_state - one copy per browser tab.

SESSION IDs: every chat has a random ID that is kept in the page address (?sid=...). The conversation and cart are saved in
MongoDB under that ID for 24 hours after the last message, so refreshing the page, coming back later, or pasting the ID
into the "Resume" box continues the same chat.
"""
import hmac
import inspect
import logging
import os
import time

import streamlit as st

# On Streamlit Cloud the settings arrive as "secrets". Copy them into the environment BEFORE the app modules are
# imported (they read their settings from environment variables). Real environment variables and a local .env win.
try:
    for _key, _value in st.secrets.items():
        if isinstance(_value, (str, int, float, bool)):
            os.environ.setdefault(_key, str(_value))
except Exception:                                   # no secrets configured (normal for a local run using .env)
    pass

from app import config as app_config                # noqa: E402  (must come after the secrets are loaded)
from app import orders as order_service             # noqa: E402
from app import reservations as booking_service     # noqa: E402
from chatbot import factory, gallery, health, memory, persona   # noqa: E402
from chatbot.imagestore import ImageStore            # noqa: E402
from chatbot.cart import CartError                  # noqa: E402
from chatbot.sessions import clean_session_id, new_session_id   # noqa: E402

# ---- deployment settings ----
ACCESS_CODE = os.getenv("APP_ACCESS_CODE", "")                       # empty = no gate
MAX_MESSAGES = int(os.getenv("MAX_USER_MESSAGES_PER_SESSION", "40"))
MIN_GAP_SECONDS = float(os.getenv("MIN_SECONDS_BETWEEN_MESSAGES", "1.5"))
SHOW_LOOKUPS = os.getenv("SHOW_LOOKUPS", "true").lower() in ("1", "true", "yes")
TTL_HOURS = float(os.getenv("CHAT_SESSION_TTL_HOURS", "24"))

GREETING = persona.greeting()
EXAMPLES = persona.EXAMPLES
SHOW_IMAGES = os.getenv("SHOW_IMAGES", "true").lower() in ("1", "true", "yes")

# Newer Streamlit versions use width="stretch"; older ones use use_container_width=True. Pick whichever this install understands.
WIDE = {"width": "stretch"} if "width" in inspect.signature(st.button).parameters else {"use_container_width": True}

log = logging.getLogger("streamlit_app")

st.set_page_config(page_title=f"{persona.name()} · Urban Tandoor", page_icon=persona.AVATAR, layout="wide")


# ---------------------------------------------------------------- helpers
def banner(kind: str, text: str) -> None:
    st.session_state.banners.append((kind, text))


def messages_from_agent(agent) -> list:
    shown = [{"role": "assistant", "content": GREETING, "tools": []}]
    shown += [{"role": m["role"], "content": m["content"], "tools": []} for m in agent.transcript]
    return shown


def save_session() -> None:
    """Save the chat. Never breaks the page: a failure just shows a small warning in the sidebar."""
    ss = st.session_state
    ss.save_error = memory.persist(ss.store, ss.sid, ss.agent, ss.sent)


def share_link(sid: str) -> str | None:
    try:
        base = st.context.url
    except Exception:
        return None
    return f"{str(base).split('?')[0]}?sid={sid}" if base else None


def adopt(start) -> None:
    """Switch the page to the session described by `start` (a memory.SessionStart)."""
    ss = st.session_state
    ss.sid = start.sid
    ss.agent.toolbox.session_id = start.sid                    # orders placed from now on are linked to this chat
    ss.sent = max(ss.get("sent", 0), start.message_count)      # refreshing or switching sessions never resets the cap
    ss.messages = messages_from_agent(ss.agent)
    st.query_params["sid"] = start.sid
    if start.resumed:
        banner("info", "Welcome back! Your chat and cart were restored.")
    for note in start.notices:
        banner("warning", note)


# ---------------------------------------------------------------- optional access gate
def require_access() -> None:
    """If APP_ACCESS_CODE is set, nothing else is shown (or paid for) until the visitor enters it."""
    if not ACCESS_CODE or st.session_state.get("authed"):
        return
    st.title("🍽️ Urban Tandoor & Grill")
    code = st.text_input("Access code", type="password")
    if code:
        if hmac.compare_digest(code.encode(), ACCESS_CODE.encode()):
            st.session_state.authed = True
            st.rerun()
        st.error("Incorrect access code.")
    st.stop()


# ---------------------------------------------------------------- session setup
def init_session() -> None:
    if "agent" in st.session_state:
        return
    try:
        agent = factory.build_agent()
        store = factory.build_store()
    except Exception as exc:                       # missing key, database unreachable, ...
        st.error(f"The assistant could not start: {exc}")
        st.info("Check MONGODB_URI and GEMINI_API_KEY: in the .env file on your PC, or under Settings > Secrets on Streamlit Cloud. "
                "Also make sure `python -m app.ingest` has been run.")
        st.stop()
    check = health.check_data(agent.toolbox.catalog, app_config.MONGODB_DB, app_config.MONGODB_URI)
    if not check.ok:                               # do NOT keep the agent: the next refresh re-checks, so a fix takes effect
        log.error("Data check failed: %s", check.owner)
        st.error(check.owner if SHOW_LOOKUPS else check.public)
        if SHOW_LOOKUPS:
            st.caption("You can see this detail because SHOW_LOOKUPS is on. Set it to false for customers once everything works.")
        st.stop()
    ss = st.session_state
    ss.agent, ss.store, ss.banners, ss.save_error, ss.sent = agent, store, [], None, 0
    ss.images = ImageStore(agent.toolbox.db)
    requested = st.query_params.get("sid")
    start = memory.start_or_resume(store, agent, requested)
    adopt(start)
    if start.reason == "not_found":
        banner("warning", "We couldn't find a saved chat for that link. It may have expired (chats are kept "
                          f"{TTL_HOURS:g} hours after the last message), so I started a new one.")
    elif start.reason == "invalid":
        banner("warning", "That session link isn't valid, so I started a new chat.")


def on_branch_change() -> None:
    choice = st.session_state.branch_select
    if choice == "(not chosen)":
        return
    try:
        st.session_state.agent.cart.set_branch(choice)
        save_session()
    except CartError as exc:
        st.session_state.flash = str(exc)


def do_new_chat() -> None:
    ss = st.session_state
    ss.agent.reset()
    ss.sid = new_session_id()
    ss.agent.toolbox.session_id = ss.sid
    ss.messages = [{"role": "assistant", "content": GREETING, "tools": []}]
    st.query_params["sid"] = ss.sid                # the previous session stays resumable until it expires


def do_delete_chat() -> None:
    ss = st.session_state
    if ss.store is not None:
        try:
            ss.store.delete(ss.sid)
        except Exception:
            pass
    do_new_chat()
    banner("info", "Your saved chat was deleted. This is a new chat.")


def do_resume() -> None:
    ss = st.session_state
    requested = clean_session_id(ss.get("resume_id"))
    if requested is None:
        banner("error", "That doesn't look like a valid session ID. It is about 22 letters and numbers.")
        return
    if ss.store is None:
        banner("error", "Saved chats are switched off, so there is nothing to resume.")
        return
    start = memory.start_or_resume(ss.store, ss.agent, requested)
    if not start.resumed:
        banner("error", "No saved chat was found for that ID. It may have expired after "
                        f"{TTL_HOURS:g} hours, or the ID is wrong.")
        return
    adopt(start)
    ss.resume_id = ""


require_access()
init_session()
agent = st.session_state.agent

# ---------------------------------------------------------------- handle input BEFORE drawing, so the sidebar is current
typed = st.chat_input("Ask about the menu, prices, ingredients, or add something to your cart…")
prompt = typed or st.session_state.pop("pending", None)
if prompt:                                          # soft protection against runaway use of the shared AI quota
    now = time.monotonic()
    if st.session_state.get("sent", 0) >= MAX_MESSAGES:
        banner("warning", "This chat has reached its message limit. Please contact the restaurant directly.")
        prompt = None
    elif now - st.session_state.get("last_sent", -1e9) < MIN_GAP_SECONDS:
        banner("warning", "Please wait a moment before sending the next message.")
        prompt = None
    else:
        st.session_state.sent = st.session_state.get("sent", 0) + 1
        st.session_state.last_sent = now
if prompt:
    st.session_state.messages.append({"role": "user", "content": prompt, "tools": []})
    with st.spinner("Checking the menu…"):
        reply = agent.chat(prompt)
    pics = []
    if SHOW_IMAGES and not reply.error:
        try:
            pics = gallery.pick_dishes(reply.tool_log, reply.text, has_picture=lambda m: st.session_state.images.get(m) is not None)
        except Exception:                                  # a picture problem must never lose the answer
            log.exception("picture selection failed")
    st.session_state.messages.append({"role": "assistant", "content": reply.text, "tools": reply.tool_log,
                                      "seconds": reply.seconds, "pics": pics})
    save_session()

# ---------------------------------------------------------------- sidebar: branch, cart, session, helpers
with st.sidebar:
    st.header("🛒 Your cart")
    names = [b["branch_name"] for b in agent.toolbox.catalog.branches()]
    st.session_state.branch_select = agent.cart.branch_name or "(not chosen)"      # keep widget in sync with the cart
    st.selectbox("Branch", ["(not chosen)"] + names, key="branch_select", on_change=on_branch_change)
    if "flash" in st.session_state:
        st.warning(st.session_state.pop("flash"))

    summary = agent.cart.summary()
    if not summary["lines"]:
        st.caption("Your cart is empty.")
    for ln in summary["lines"]:
        extras = f" + {', '.join(ln['add_ons'])}" if ln["add_ons"] else ""
        st.markdown(f"**{ln['qty']} × {ln['item']}**{extras}  \n"
                    f"{ln['size']} · PKR {ln['line_total_pkr']:,}" + (f"  \n_{ln['notes']}_" if ln["notes"] else ""))
    if summary["lines"]:
        st.metric("Subtotal", f"PKR {summary['subtotal_pkr']:,}")
        if app_config.ORDERS_ENABLED:
            st.caption("Taxes and discounts are not included. **Not ordered yet:** when you are ready, ask the assistant "
                       "to place the order (pickup, dine-in or delivery).")
        else:
            st.caption("Taxes, delivery charges and discounts are not included. "
                       "**This is a preview – no order is placed.**")
        if st.button("Clear cart", **WIDE):
            agent.cart.clear()
            save_session()
            st.rerun()

    if agent.toolbox.orders:                        # live status of the orders placed in this chat
        st.divider()
        st.subheader("📦 Your orders")
        try:
            placed = order_service.list_orders(agent.toolbox.db, order_nos=agent.toolbox.orders)
        except Exception:
            placed = []
            st.caption("Order status is unavailable right now.")
        for order in placed:
            view = order_service.customer_view(order)
            paid = " · Paid" if view.get("paid") else ""
            st.markdown(f"**{view['order_no']}** · {view['type']}  \n{view['status_text']} · PKR {view['total_pkr']:,}{paid}")
        st.button("Refresh status", key="refresh_orders", **WIDE)

    if agent.toolbox.bookings:                      # table bookings made in this chat
        st.divider()
        st.subheader("📅 Your bookings")
        try:
            booking_service.expire_no_shows(agent.toolbox.db)
            booked = booking_service.list_reservations(agent.toolbox.db, reservation_nos=agent.toolbox.bookings)
        except Exception:
            booked = []
            st.caption("Booking status is unavailable right now.")
        for res in booked:
            view = booking_service.customer_view(res)
            st.markdown(f"**{view['reservation_no']}** · {view['branch']}  \n{view['date']}, {view['time']} · "
                        f"{view['party_size']} guests · {view['status_text']}")
        st.button("Refresh", key="refresh_bookings", **WIDE)

    st.divider()
    st.subheader("💬 Chat session")
    st.caption("Session ID")
    st.code(st.session_state.sid, language=None)
    link = share_link(st.session_state.sid)
    if link:
        st.caption("Link to continue later")
        st.code(link, language=None)
    else:
        st.caption("To continue later, open this page with `?sid=` and the ID above added to the address.")
    st.text_input("Resume a saved chat", key="resume_id", placeholder="Paste a session ID")
    st.button("Resume", key="resume_btn", on_click=do_resume, **WIDE)
    left, right = st.columns(2)
    left.button("New chat", key="new_btn", on_click=do_new_chat, **WIDE)
    right.button("Delete", key="delete_btn", on_click=do_delete_chat, **WIDE,
                 help="Delete this saved chat and start a new one")
    st.caption(f"Chats are saved for {TTL_HOURS:g} hours after your last message. Anyone with the link or ID can open "
               "this chat and cart, so don't share it, and don't type personal details.")
    if st.session_state.get("save_error"):
        st.caption(f"⚠️ {st.session_state.save_error}")

    st.divider()
    st.subheader("Try asking")
    for i, example in enumerate(EXAMPLES):
        if st.button(example, key=f"ex{i}", **WIDE):
            st.session_state.pending = example
            st.rerun()

# ---------------------------------------------------------------- main: conversation
st.title("🍽️ Urban Tandoor & Grill")
st.caption("Demo data. Pictures are illustrative. Allergen and dietary information is unverified – please confirm with staff. "
           "Deals are drafts and cannot be ordered here.")
for kind, text in st.session_state.pop("banners", []):
    getattr(st, kind)(text)
st.session_state.banners = []
for message in st.session_state.messages:
    with st.chat_message(message["role"], avatar=persona.AVATAR if message["role"] == "assistant" else persona.USER_AVATAR):
        st.markdown(message["content"])
        if message.get("pics"):
            cols = st.columns(max(len(message["pics"]), 3))
            for col, pic in zip(cols, message["pics"]):
                data = st.session_state.images.get(pic["menu_id"])
                if data:
                    col.image(data, caption=pic["name"], **WIDE)
        secs = message.get("seconds")
        if secs and SHOW_LOOKUPS:
            st.caption(f"⏱ {secs['total']}s  (AI model {secs['model']}s · data lookups {secs['tools']}s)")
        if message["tools"] and SHOW_LOOKUPS:
            with st.expander(f"What I looked up ({len(message['tools'])})"):
                for entry in message["tools"]:
                    st.code(f"{entry['tool']}({entry['args']})  # {entry.get('seconds', '?')}s", language="python")
                    st.json(entry["result"], expanded=False)
