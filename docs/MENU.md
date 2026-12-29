# The menu: prices, dishes on sale, and "Coming soon"

## Change a price or switch a dish off (React dashboard → Store settings → Menu)

Needs the **store.manage** permission (managers and admins). Choose the branch at the top first.

| What you do | What happens |
|---|---|
| **Change → Save price** | this branch's price. Tick *The same price at every branch* to change all of them |
| the **On sale** switch | off = customers see the dish as *Not available right now* and can't order it |
| **Change → Sizes** | the price of another size (Half, Large ...), and whether it can be ordered. Sizes are the same at every branch |
| **Coming soon → Put on sale** | customers can order the dish. Without a recipe you must tick a box, because the stock then does not go down |

- Customers see a change within about 30 seconds. Orders that were already placed keep their price.
- Somebody who works at one branch can only change that branch, and no sizes.
- Every change is in the **Activity** log under *Menu and branches*.
- `python -m app.ingest` writes your data files into the database again. The changes staff made are kept in `staff_changes`
  and are put back at the end of the import. So to change such a price later, use this screen, not the data file.

## "Coming soon" dishes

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

## Where it is in the code

- `app/menu_admin.py`: prices, sizes, on and off, and putting the changes back after an import (tests: `tests/test_dash_extras.py`).
- `app/menu_settings.py`: the rule (`is_coming_soon`), reading and saving the switch.
- `chatbot/catalog.py`: `Catalog.show_coming_soon()` (cached with the menu).
- `chatbot/cards.py` `menu_sections`: leaves the dishes out of every customer menu when hidden.
- `chatbot/tools.py`: the AI's `search_menu` and dish lookup skip them when hidden.
- `staff_app.py` `view_menu`: the screen.
- Tests: `tests/test_menu_settings.py`.

## Labels: Chef's Special and Veg

Menu > Change > **Labels**. Customers see the labels in the app and on the website, and can filter by them in the app. Choose
Vegetarian "Yes" only after you checked the recipe, the stock and the frying oil: guests who eat no meat trust this mark. The
guesses in the data file never get the mark.

## Banners

Store settings > **Banners**: at most 8 photos for the top of the ordering app, each with a title, what it opens, and a last
day. Deals that can be ordered now can follow by themselves. A banner for a dish that is switched off is hidden.
Code: `app/banners.py`.

## New dish

Menu > **New dish**: name, category, price, and if you like a description, cooking time, photo and recipe.

- It is saved **hidden**: customers, the AI and the order screens do not know it. It is under **Not on sale yet**.
- Look at it, then press **Put on sale** (for this branch, or tick every branch).
- With a recipe the stock goes down by itself. Without one it does not, and the dish never shows as sold out.
- Only dishes that were added here can get a new name, photo or recipe here, or be deleted. A dish that was ordered cannot
  be deleted: switch it off.
- Own dishes have numbers from MENU5001. An import of the data files keeps them, also with `--prune`.
