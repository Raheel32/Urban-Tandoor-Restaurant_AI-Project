"""
Urban Tandoor chat assistant.     Run:  streamlit run streamlit_app.py

Streamlit re-runs this whole script on every interaction. Anything that must survive between runs
(the agent, the conversation, the cart) lives in st.session_state - one copy per browser session.
"""
import streamlit as st

from chatbot import factory
from chatbot.cart import CartError

GREETING = ("Assalam o Alaikum! 👋 I'm the Urban Tandoor assistant. Ask me about our dishes, ingredients, prices, "
            "deals or opening hours, and I can put items in a cart for you. (English or Roman Urdu is fine.)")
EXAMPLES = ["What is the price of chicken biryani?", "Chicken biryani mein kya kya hota hai?",
            "Show me vegetarian dishes under 500", "What deals do you have?",
            "Add 2 chicken biryani to my cart"]

st.set_page_config(page_title="Urban Tandoor Assistant", page_icon="🍽️", layout="wide")


# ---------------------------------------------------------------- session setup
def init_session() -> None:
    if "agent" in st.session_state:
        return
    try:
        st.session_state.agent = factory.build_agent()
    except Exception as exc:                       # missing key, database unreachable, ...
        st.error(f"The assistant could not start: {exc}")
        st.info("Check MONGODB_URI and GEMINI_API_KEY in your .env file, and that `python -m app.ingest` has been run.")
        st.stop()
    st.session_state.messages = [{"role": "assistant", "content": GREETING, "tools": []}]


def on_branch_change() -> None:
    agent = st.session_state.agent
    choice = st.session_state.branch_select
    if choice == "(not chosen)":
        return
    try:
        agent.cart.set_branch(choice)
    except CartError as exc:
        st.session_state.flash = str(exc)


init_session()
agent = st.session_state.agent

# ---------------------------------------------------------------- handle input BEFORE drawing, so the sidebar is current
typed = st.chat_input("Ask about the menu, prices, ingredients, or add something to your cart…")
prompt = typed or st.session_state.pop("pending", None)
if prompt:
    st.session_state.messages.append({"role": "user", "content": prompt, "tools": []})
    with st.spinner("Checking the menu…"):
        reply = agent.chat(prompt)
    st.session_state.messages.append({"role": "assistant", "content": reply.text, "tools": reply.tool_log,
                                      "seconds": reply.seconds})

# ---------------------------------------------------------------- sidebar: branch, cart, helpers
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
        st.caption("Taxes, delivery charges and discounts are not included. "
                   "**This is a preview – no order is placed.**")
        if st.button("Clear cart", use_container_width=True):
            agent.cart.clear()
            st.rerun()

    st.divider()
    st.subheader("Try asking")
    for i, example in enumerate(EXAMPLES):
        if st.button(example, key=f"ex{i}", use_container_width=True):
            st.session_state.pending = example
            st.rerun()
    if st.button("🔄 New chat", use_container_width=True):
        agent.reset()
        st.session_state.messages = [{"role": "assistant", "content": GREETING, "tools": []}]
        st.rerun()

# ---------------------------------------------------------------- main: conversation
st.title("🍽️ Urban Tandoor & Grill")
st.caption("Demo data. Allergen and dietary information is unverified – please confirm with staff. "
           "Deals are drafts and cannot be ordered here.")
for message in st.session_state.messages:
    with st.chat_message(message["role"]):
        st.markdown(message["content"])
        secs = message.get("seconds")
        if secs:
            st.caption(f"⏱ {secs['total']}s  (AI model {secs['model']}s · data lookups {secs['tools']}s)")
        if message["tools"]:
            with st.expander(f"What I looked up ({len(message['tools'])})"):
                for entry in message["tools"]:
                    st.code(f"{entry['tool']}({entry['args']})  # {entry.get('seconds', '?')}s", language="python")
                    st.json(entry["result"], expanded=False)
