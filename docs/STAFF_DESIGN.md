# Staff app design

How the staff app (`staff_app.py`) is laid out, and the few rules that keep every screen looking the same.

## The look

The colours live in **`.streamlit/config.toml`** (`[theme]`), so every screen and every Streamlit widget gets them
without extra code:

| What | Colour |
|---|---|
| Main colour (buttons, the open menu item, links, charts) | tandoor red `#8E2A1B` |
| Page background | warm off-white `#FAF7F4` |
| Cards, inputs | `#F3EEE9` with a soft border `#E9E1DA` |
| Sidebar | white |
| Text | near-black `#1F1A17` |

A small `<style>` block at the top of `staff_app.py` adds what the theme can't: the page header, the menu headings,
the order-card list and the Home cards. Class names start with `ut-` (Urban Tandoor).

## The frame (same on every screen)

```
┌ sidebar ───────────────┐  ┌ page ────────────────────────────────────────────────┐
│ 🍽️ Urban Tandoor · Staff │  │ ORDERS                          📍 PECHS 🟢 Taking … │
│ [ branch ▾ ]            │  │ 🔔 New orders                    💰 Day open since … │
│ 🏠 Home                 │  │                                                      │
│ ORDERS                  │  │   the screen itself                                  │
│   🔔 New orders · 4     │  │                                                      │
│   🍳 Kitchen …          │  │                                                      │
│ FRONT OF HOUSE …        │  │                                                      │
│ ─────────────           │  │                                                      │
│ refresh · 🔔 Sound      │  │                                                      │
│ 👤 name · role (PIN)    │  │                                                      │
│ [ Log out ]             │  │                                                      │
└─────────────────────────┘  └──────────────────────────────────────────────────────┘
```

- **Menu (`nav_menu`)**: Home, then the screens in groups (`SECTIONS`). A person only sees the screens their role
  may open. The open screen is red. A number after a name means something is waiting (`nav_badges`: new orders,
  waiting chats, open complaints).
- **Page header (`page_header`)**: the group name, the screen's icon and title, and three chips: the branch,
  "Taking orders" (or why not), and whether the day is open.
- **Home (`view_home`)**: today's numbers as cards (only the ones the role is about), each with an "Open …" button,
  then a "Go to" list of every screen by group.

The screen that opens after login is set by `STAFF_START_SCREEN` in `.env`: `Home` (the default), the name of a
screen (for example `New orders`), or `first` (the first screen in the person's menu). A kitchen tablet opened with
`?screen=kitchen` always starts on **Kitchen display**.

## Adding a screen

1. Write `def view_myscreen(db, branch_id, now)`.
2. Add it to `VIEWS` (with its permission), to one group in `SECTIONS`, an icon in `VIEW_ICONS`, and to
   `VIEW_FUNCTIONS`.
3. Don't add a title: the page header shows it.

## Rules for a tidy screen

- **One main thing first.** What staff do most goes at the top; rare tasks go into an `st.expander`
  ("➕ Add an area", "🗑️ Record wastage").
- **Long settings screens use tabs** (`st.tabs`): Printing (paper, bill text, stations, test) and Staff (people,
  roles). One Save button below the tabs saves them all.
- **Cards for things you act on.** Orders use `order_card` in a grid (`card_grid`, 3 per row on New orders);
  tables on Floor are cards too. Use `st.container(border=True)` for a group of related controls.
- **Section headings** are `st.subheader` (small, the CSS keeps them at 1.2rem). Show the count in the heading:
  "🔥 Cooking (3)".
- **Empty is not an error.** When a list is empty, say so in one grey line (`st.caption`) and what will appear there.
- **Dangerous buttons hide behind a step**: Reject and Cancel open a small pop-over that asks for the reason;
  Delete needs a "Yes, delete" tick first.
- **Tables**: `st.dataframe(..., hide_index=True)` with readable column names ("Net sales", not `net_sales`).

## Tests

The menu is buttons, not a radio list, so tests open a screen with the helpers in `tests/staffkit.py`:

```python
from tests.staffkit import go, open_staff_app, screens

at = open_staff_app(monkeypatch, db, role="cashier")
assert "Bills" in screens(at)        # the screens this person may open
at = go(at, "Bills")                 # open one
```

Tests start on the first screen (`STAFF_START_SCREEN=first` in `tests/conftest.py`); `tests/test_staff_design.py`
checks the Home page, the menu and the tabs.
