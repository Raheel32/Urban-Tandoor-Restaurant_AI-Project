# Dish pictures and the concierge persona

Every dish can have one picture, stored **inside MongoDB** next to the menu. The chat shows the picture of each dish an answer
mentions. This file explains the design, the three ways to create pictures, the cost, and how to check them.

## 1. How it is stored (and why)

| | |
|---|---|
| Collection | `menu_images` (one document per dish, `_id` = `menu_id`, so a picture can never belong to two dishes) |
| Content | a 640 x 480 **WebP** (about 30-60 KB) as binary, plus `mime`, `width`, `height`, `size_bytes` |
| Provenance | `source` = `ai` / `upload` / `placeholder`, and for AI pictures the `model`, the exact `prompt` and a `prompt_hash` |
| Size | 118 dishes is only a few MB. The Atlas free tier holds 512 MB. |

Why MongoDB and not an image host or the GitHub repo? One place to back up, no extra account, no public image URLs to leak or break,
and Streamlit Cloud already has database access. The pictures are kept in their own collection so the menu documents stay small and
fast. If you ever have thousands of large photos, move the files to object storage and keep only the URL in this collection.

The chat app only **reads** this collection, so the limited Atlas user (`read` on `urban_tandoor`) needs no change.

## 2. Three ways to create pictures (mix them freely)

Run these on your PC, in the project folder, with the virtual environment active and `MONGODB_URI` pointing at your Atlas database.
The Atlas user you use here must be allowed to **write** (your admin user, not the limited chat user).

### A. Generate with AI (recommended for a realistic menu)
```powershell
python -m app.images models                 # which image models your key can use
python -m app.images generate --limit 3     # shows the cost estimate, generates nothing
python -m app.images generate --limit 3 --yes
python -m app.images preview                # writes image_preview.html - open it and look at the three pictures
python -m app.images generate --yes         # the rest (skips dishes that already have an AI picture or photo)
```
* **It costs money.** Image generation has no free tier: about USD 0.034 per picture, so roughly **USD 4 for all 118 dishes**.
  The command prints the estimate and refuses to run without `--yes`. Always try `--limit 3` first.
* If billing is not enabled, a bad key or a wrong model name is detected, the run **stops at once** with a clear message instead of
  failing 118 times. A single blocked dish is skipped and the run continues.
* Set `GEMINI_IMAGE_MODEL` in `.env` if `models` shows a different name. Re-run safely: finished dishes are skipped.
* Redo specific dishes: `python -m app.images generate --only MENU001,MENU007 --force --yes`.
* The prompt is built only from the dish's own data (name, category, description, up to 8 ingredients) plus fixed rules: one dish,
  no text, no people, no extra side dishes. AI pictures are **illustrative**; the page says so.

### B. Use your own photos (free, most accurate)
**From a phone or the staff dashboard (easiest):** Store settings > Menu > **Change** next to the dish > **Choose a photo** >
**Save photo**. On a phone you can use the camera. Dishes marked "No real photo" only have a coloured card.
Your photo is shown first everywhere, also instead of a photo that is built into the app.

**Many files at once:**
Put files in a folder named after the dish id or the dish name: `MENU001.jpg`, `chicken-karahi.png`.
```powershell
python -m app.images import --dir my_photos
```
Photos are cropped to 4:3 and converted to WebP. Unmatched or unreadable files are listed, never guessed. Your photos are never
overwritten by `generate` (use `--force` if you really want that).

### C. Placeholders (free, instant)
```powershell
python -m app.images placeholders
```
Plain coloured cards with the dish name. Only fills dishes with no picture. A later `generate` replaces placeholders.

## 3. Check and review
```powershell
python -m app.images status      # "118 of 118 dishes have a picture. Sources: {'ai': 112, 'upload': 6, 'placeholder': 0}"
python -m app.images preview     # image_preview.html: every dish with its picture and source
```
Look at the preview before you show anyone: AI can draw the wrong dish or odd garnish. Replace a bad one with your own photo
(option B) or regenerate it (option A with `--only ... --force`).

## 4. What the customer sees
* A picture card appears under an answer only if the dish was **looked up in that turn and its name is in the answer**
  (`chatbot/gallery.py`). At most three. The model cannot attach a picture itself.
* No picture stored, `SHOW_IMAGES=false`, or a database hiccup: the answer is shown normally without a card.
* The **menu card**, the **order summary** and the **receipt** show a picture for every dish (CHATBOT.md section 5d). These
  cards are saved with the chat, so their pictures come back after a refresh; the small pictures under ordinary answers do not.

## 5. The persona
`chatbot/persona.py`: a professional concierge - formal, precise, concise (one to three sentences), no emojis or exclamation
marks, no slang, formal Roman Urdu ("aap"), at most one brief apology, never claims to be human. Change the name with
`ASSISTANT_NAME`. The persona only controls **style**: grounding, allergen, pricing and cart rules come first in the prompt.

## 6. Settings
| Variable | Default | Meaning |
|---|---|---|
| `ASSISTANT_NAME` | Urban Tandoor Concierge | name in the greeting and prompt |
| `SHOW_IMAGES` | true | show picture cards in the chat |
| `GEMINI_IMAGE_MODEL` | gemini-nano-banana-2.1 | model used by `generate` |
| `IMAGE_COST_USD` | 0.034 | per-picture figure used only for the estimate |
| `IMAGE_SLEEP_SECONDS` | 2 | pause between generation calls |
