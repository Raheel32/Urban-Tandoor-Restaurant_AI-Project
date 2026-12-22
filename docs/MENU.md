# Menu settings: show or hide "Coming soon" dishes

Some dishes are on the menu list but can't be ordered yet: they are still being set up (their catalog status is not
**Active**). Customers see them as **Coming soon**. The restaurant can choose to hide them.

## The switch (staff app → Store settings → 📋 Menu)

| Switch | What customers see |
|---|---|
| **On** (the start) | the website, the app and WhatsApp list them as *Coming soon*; the AI may describe them, but nobody can order them |
| **Off** | they are gone everywhere: website, app menu, WhatsApp menu and the AI's menu search. Nothing is deleted: switch it on again and they're back |

- Who can change it: anyone with the **store.manage** permission (managers and admins by default).
- The website and the chat follow within about 30 seconds (they keep the menu for 30 seconds to stay fast).
- Every change is in the **Activity** log ("Coming-soon dishes: hidden from customers", with who did it).
- The screen also lists the dishes that are waiting, with their category and price.

The starting value, before anyone uses the switch, is `MENU_SHOW_COMING_SOON=true` in `.env`. Once someone uses the
switch, the database remembers the choice (`menu_settings` collection) and `.env` no longer matters.

## Putting a dish on sale

A dish stops being "coming soon" when its catalog status is **Active** and the branch has switched it on for ordering
(`enabled_for_order: "Yes"` for that branch). Both are changed through the data API (`PATCH /menu-items/{id}`, needs
**catalog.edit**) or in the data files before `python -m app.ingest`.

## Where it is in the code

- `app/menu_settings.py`: the rule (`is_coming_soon`), reading and saving the switch.
- `chatbot/catalog.py`: `Catalog.show_coming_soon()` (cached with the menu).
- `chatbot/cards.py` `menu_sections`: leaves the dishes out of every customer menu when hidden.
- `chatbot/tools.py`: the AI's `search_menu` and dish lookup skip them when hidden.
- `staff_app.py` `view_menu`: the screen.
- Tests: `tests/test_menu_settings.py`.
