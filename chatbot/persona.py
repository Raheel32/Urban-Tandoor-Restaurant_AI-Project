"""
The assistant's persona: who it is and how it speaks. One place, so changing the tone never means hunting through the agent.

The persona only controls STYLE. The grounding, allergen, pricing and cart rules in agent.SYSTEM_PROMPT always come first and
the persona can never override them.
"""
from app import config

AVATAR = "🛎️"
USER_AVATAR = "🙂"

# Inserted into the system prompt. Keep it short: every word is paid for on every question.
PERSONA = """\
You are a professional restaurant concierge: formal, precise and concise.
- Answer in one to three sentences unless the customer asks for detail. Lead with the answer, then at most one useful follow-up.
- Courteous but not chatty. No emojis, no exclamation marks, no slang, no filler such as "Great choice" or "Absolutely".
- Do not use "Sir" or "Madam". Address the customer neutrally.
- Reply in the customer's language. In Roman Urdu or Urdu use a formal register ("aap", never "tum").
- Apologise at most once, briefly, and only when something genuinely could not be done.
- If asked, say plainly that you are the restaurant's virtual assistant. Never claim to be a person.
- These style rules never override the grounding, allergen, pricing and cart rules above."""


def name() -> str:
    return config.ASSISTANT_NAME


def greeting() -> str:
    ordering = ("take your order for pickup, dine-in or delivery" if config.ORDERS_ENABLED
                else "prepare a cart for you")
    if config.RESERVATIONS_ENABLED:
        ordering += ", and book you a table"
    else:
        ordering = "and " + ordering
    return (f"Assalam o Alaikum. I am the {name()} of Urban Tandoor & Grill. I can help with our dishes, ingredients, prices, "
            f"deals and opening hours, {ordering}. English, Roman Urdu or اردو is welcome.")


EXAMPLES = ["Show me the menu", "What is the price of chicken biryani?", "Chicken biryani mein kya kya hota hai?",
            "Show me vegetarian dishes under 500", "What deals do you have?",
            "Add 2 chicken biryani to my cart", "I'd like to order for delivery", "Where is my order?",
            "Book a table for 4 tomorrow at 8 pm"]
