"""
Dish pictures: create them, store them in MongoDB, check them.

    python -m app.images status                  how many dishes have a picture, and from where
    python -m app.images models                  which image models your Gemini key can see
    python -m app.images generate --limit 3 --yes   make pictures with AI (COSTS MONEY - see the estimate it prints)
    python -m app.images import --dir my_photos  load your own photos (file name = MENU001.jpg or the dish name)
    python -m app.images placeholders            free, plain cards for every dish that has no picture yet
    python -m app.images preview                 write image_preview.html so you can review everything in a browser

Storage: collection `menu_images`, one document per dish (_id = menu_id) holding a 640x480 WebP (~30-60 KB) as binary plus
metadata (source ai / upload / placeholder, model, prompt, size). 118 dishes is only a few MB, far below the free-tier limit.
"""
import argparse
import hashlib
import html
import io
import base64
import logging
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from bson.binary import Binary

from . import config

log = logging.getLogger(__name__)

WIDTH, HEIGHT = 640, 480
SOURCES = ("ai", "upload", "placeholder")
STYLE = ("Professional restaurant menu photograph, shot from a slight angle, natural soft light, shallow depth of field, "
         "plated on a clean ceramic dish on a dark wooden table, appetising and realistic.")
RULES = ("Show only this one dish. No text, letters, logos, watermarks, hands or people. No extra side dishes, drinks or "
         "cutlery unless they are part of the dish itself.")


class ImageError(Exception):
    """A problem that makes further generation pointless (billing, bad key, unknown model)."""


# ------------------------------------------------------------------ pictures
def to_webp(raw: bytes, width: int = WIDTH, height: int = HEIGHT, quality: int = 80) -> bytes:
    """Any common image format -> WebP, centre-cropped to width x height."""
    from PIL import Image, ImageOps
    with Image.open(io.BytesIO(raw)) as im:
        im = ImageOps.exif_transpose(im).convert("RGB")
        im = ImageOps.fit(im, (width, height), method=Image.LANCZOS, centering=(0.5, 0.5))
        out = io.BytesIO()
        im.save(out, format="WEBP", quality=quality, method=4)
        return out.getvalue()


def placeholder_image(name: str, category: str | None) -> bytes:
    """A plain, calm card (colour depends on the category). Free, offline, and clearly not a photograph."""
    from PIL import Image, ImageDraw, ImageFont
    seed = hashlib.sha256((category or name).encode()).digest()
    base = (60 + seed[0] % 80, 50 + seed[1] % 60, 40 + seed[2] % 60)
    im = Image.new("RGB", (WIDTH, HEIGHT), base)
    draw = ImageDraw.Draw(im)
    for y in range(HEIGHT):                                            # soft vertical shade
        shade = int(40 * y / HEIGHT)
        draw.line([(0, y), (WIDTH, y)], fill=tuple(max(0, c - shade) for c in base))
    try:
        font = ImageFont.load_default(size=36)
        small = ImageFont.load_default(size=22)
    except TypeError:                                                  # very old Pillow
        font = small = ImageFont.load_default()
    words, lines, line = name.split(), [], ""
    for w in words:
        if len(line) + len(w) + 1 > 20 and line:
            lines.append(line)
            line = w
        else:
            line = f"{line} {w}".strip()
    lines.append(line)
    y = HEIGHT // 2 - 24 * len(lines)
    for ln in lines[:4]:
        w = draw.textlength(ln, font=font)
        draw.text(((WIDTH - w) / 2, y), ln, fill=(245, 235, 220), font=font)
        y += 48
    if category:
        w = draw.textlength(category, font=small)
        draw.text(((WIDTH - w) / 2, HEIGHT - 60), category, fill=(215, 200, 180), font=small)
    out = io.BytesIO()
    im.save(out, format="WEBP", quality=80)
    return out.getvalue()


def build_prompt(item: dict) -> str:
    """The text sent to the image model. Built only from the dish's own data so the picture matches the menu."""
    ingredients = []
    for r in item.get("recipe", []):
        n = (r.get("ingredient_name") or "").strip()
        if n and n.lower() not in (i.lower() for i in ingredients):
            ingredients.append(n)
    ingredients = ingredients[:8]
    kind = item.get("item_type") or "Food"
    lines = [f"A photograph of \"{item['item_name']}\", a {item.get('category') or kind} dish "
             f"from a Pakistani restaurant (Karachi)." if kind.lower() == "food" else
             f"A photograph of \"{item['item_name']}\" ({item.get('category') or kind}), served at a Pakistani restaurant."]
    if item.get("description"):
        lines.append(f"Description: {item['description']}.")
    if ingredients:
        lines.append("Visible or key ingredients: " + ", ".join(ingredients) + ".")
    if item.get("dietary_hint") and item["dietary_hint"].lower().startswith("veg"):
        lines.append("It is vegetarian: show no meat.")
    lines += [STYLE, RULES]
    return " ".join(lines)


# ------------------------------------------------------------------ storage
class ImageWriter:
    def __init__(self, db):
        self.col = db[config.IMAGE_COLLECTION]

    def put(self, menu_id: str, webp: bytes, source: str, model: str | None = None, prompt: str | None = None) -> None:
        if source not in SOURCES:
            raise ValueError(f"source must be one of {SOURCES}")
        doc = {"_id": menu_id, "mime": "image/webp", "data": Binary(webp), "width": WIDTH, "height": HEIGHT,
               "size_bytes": len(webp), "source": source, "model": model, "prompt": prompt,
               "prompt_hash": hashlib.sha256(prompt.encode()).hexdigest()[:16] if prompt else None,
               "updated_at": datetime.now(timezone.utc)}
        self.col.replace_one({"_id": menu_id}, doc, upsert=True)

    def sources(self) -> dict:
        return {d["_id"]: d.get("source") for d in self.col.find({}, {"source": 1})}

    def get(self, menu_id: str) -> dict | None:
        return self.col.find_one({"_id": menu_id})


# ------------------------------------------------------------------ AI generation
class ImageGenerator:
    """Wraps Gemini image generation. `client` can be replaced in tests."""
    RETRY_CODES = (429, 500, 502, 503, 504)

    def __init__(self, api_key: str | None = None, model: str | None = None, client=None):
        from google.genai import types
        self.types = types
        self.model = model or config.GEMINI_IMAGE_MODEL
        if client is None:
            key = api_key or config.GEMINI_API_KEY
            if not key or key.startswith("your-"):
                raise ImageError("GEMINI_API_KEY is missing. Put it in the .env file.")
            from google import genai
            client = genai.Client(api_key=key, http_options=types.HttpOptions(
                timeout=config.IMAGE_TIMEOUT_SECONDS * 1000, retry_options=types.HttpRetryOptions(attempts=1)))
        self.client = client

    def _variants(self):
        t = self.types
        yield t.GenerateContentConfig(response_modalities=["IMAGE"], image_config=t.ImageConfig(aspect_ratio="4:3"))
        yield t.GenerateContentConfig(response_modalities=["IMAGE"])
        yield t.GenerateContentConfig(response_modalities=["TEXT", "IMAGE"])

    @staticmethod
    def _code(exc) -> int | None:
        code = getattr(exc, "code", None) or getattr(exc, "status_code", None)
        return code if isinstance(code, int) else None

    @staticmethod
    def _extract(response) -> bytes | None:
        for cand in getattr(response, "candidates", None) or []:
            content = getattr(cand, "content", None)
            for part in getattr(content, "parts", None) or []:
                inline = getattr(part, "inline_data", None)
                if inline is not None and getattr(inline, "data", None):
                    return bytes(inline.data)
        return None

    def generate(self, prompt: str, attempts: int = 2) -> bytes:
        """Raw image bytes, or ImageError (fatal for the whole run) / RuntimeError (this dish only)."""
        last: Exception | None = None
        for cfg in self._variants():
            for attempt in range(attempts):
                try:
                    data = self._extract(self.client.models.generate_content(model=self.model, contents=prompt, config=cfg))
                except Exception as exc:
                    last, code = exc, self._code(exc)
                    text = str(exc).lower()
                    if code in (401, 403) or "api key" in text:
                        raise ImageError(f"The key was refused ({code}). Check GEMINI_API_KEY.") from exc
                    if code == 404:
                        raise ImageError(f"Model '{self.model}' was not found. Run: python -m app.images models") from exc
                    if code == 429 and any(w in text for w in ("billing", "free tier", "free_tier", "quota", "limit: 0")):
                        raise ImageError("Image generation needs a billed Google AI account (no free tier). Enable billing, "
                                         "or use `import` / `placeholders` instead.") from exc
                    if code == 400:
                        break                                           # this request shape is not accepted: try the next variant
                    if code in self.RETRY_CODES and attempt + 1 < attempts:
                        time.sleep(2 * (attempt + 1))
                        continue
                    raise RuntimeError(f"generation failed ({code or type(exc).__name__}): {exc}") from exc
                if data:
                    return data
                last = RuntimeError("the model returned no image (it may have been blocked)")
                break
        raise RuntimeError(str(last) if last else "no image returned")


def generate_all(db, generator, ids=None, limit=None, force=False, sleep=None, out=print) -> dict:
    """Make AI pictures for dishes that have none (or only a placeholder). Stops at the first fatal error."""
    sleep = config.IMAGE_SLEEP_SECONDS if sleep is None else sleep
    writer = ImageWriter(db)
    have = writer.sources()
    todo = []
    for item in db["menu_items"].find({}).sort("_id"):
        if ids and item["_id"] not in ids:
            continue
        if not force and have.get(item["_id"]) in ("ai", "upload"):
            continue
        todo.append(item)
    if limit:
        todo = todo[:limit]
    stats = {"made": 0, "failed": 0, "stopped": None, "planned": len(todo)}
    for n, item in enumerate(todo, 1):
        prompt = build_prompt(item)
        try:
            webp = to_webp(generator.generate(prompt))
        except ImageError as exc:
            stats["stopped"] = str(exc)
            out(f"STOPPED: {exc}")
            break
        except Exception as exc:
            stats["failed"] += 1
            out(f"[{n}/{len(todo)}] {item['_id']} {item['item_name']}: skipped - {exc}")
            continue
        writer.put(item["_id"], webp, "ai", model=generator.model, prompt=prompt)
        stats["made"] += 1
        out(f"[{n}/{len(todo)}] {item['_id']} {item['item_name']}: saved ({len(webp) // 1024} KB)")
        if sleep and n < len(todo):
            time.sleep(sleep)
    return stats


# ------------------------------------------------------------------ own photos / placeholders / preview
def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", (text or "").lower())


def import_folder(db, folder: Path, out=print) -> dict:
    """Files named MENU001.jpg (or the dish name, e.g. chicken-biryani.png). Unknown files are reported, never guessed."""
    items = list(db["menu_items"].find({}))
    by_id = {_slug(i["_id"]): i for i in items}
    by_name = {_slug(i["item_name"]): i for i in items}
    writer, stats = ImageWriter(db), {"imported": 0, "unmatched": [], "bad": []}
    for path in sorted(Path(folder).iterdir()):
        if path.suffix.lower() not in (".jpg", ".jpeg", ".png", ".webp"):
            continue
        item = by_id.get(_slug(path.stem)) or by_name.get(_slug(path.stem))
        if not item:
            stats["unmatched"].append(path.name)
            out(f"no dish matches the file name: {path.name}")
            continue
        try:
            writer.put(item["_id"], to_webp(path.read_bytes()), "upload")
        except Exception as exc:
            stats["bad"].append(path.name)
            out(f"could not read {path.name}: {exc}")
            continue
        stats["imported"] += 1
        out(f"{path.name} -> {item['_id']} {item['item_name']}")
    return stats


def make_placeholders(db, out=print) -> int:
    writer, have, n = ImageWriter(db), ImageWriter(db).sources(), 0
    for item in db["menu_items"].find({}).sort("_id"):
        if item["_id"] in have:
            continue
        writer.put(item["_id"], placeholder_image(item["item_name"], item.get("category")), "placeholder")
        n += 1
    out(f"{n} placeholder pictures created.")
    return n


def status(db) -> dict:
    items = {i["_id"]: i["item_name"] for i in db["menu_items"].find({}, {"item_name": 1})}
    have = ImageWriter(db).sources()
    counts = {s: sum(1 for v in have.values() if v == s) for s in SOURCES}
    return {"dishes": len(items), "with_picture": len([i for i in items if i in have]), "by_source": counts,
            "missing": [f"{i} {n}" for i, n in items.items() if i not in have],
            "orphans": [i for i in have if i not in items]}


def preview_html(db) -> str:
    cards = []
    for item in db["menu_items"].find({}).sort("_id"):
        doc = db[config.IMAGE_COLLECTION].find_one({"_id": item["_id"]})
        if doc:
            img = f'<img src="data:image/webp;base64,{base64.b64encode(bytes(doc["data"])).decode()}" width="320">'
            tag = doc.get("source", "?")
        else:
            img, tag = '<div style="width:320px;height:240px;background:#eee">no picture</div>', "missing"
        cards.append(f'<figure style="margin:8px">{img}<figcaption>{html.escape(item["_id"])} - '
                     f'{html.escape(item["item_name"])} <small>({tag})</small></figcaption></figure>')
    return ("<!doctype html><meta charset='utf-8'><title>Urban Tandoor pictures</title>"
            "<body style='font-family:sans-serif;display:flex;flex-wrap:wrap'>" + "".join(cards))


# ------------------------------------------------------------------ command line
def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="python -m app.images", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("status")
    sub.add_parser("models")
    sub.add_parser("placeholders")
    g = sub.add_parser("generate")
    g.add_argument("--limit", type=int, help="only the first N dishes (try 3 first)")
    g.add_argument("--only", help="comma-separated menu ids, e.g. MENU001,MENU007")
    g.add_argument("--force", action="store_true", help="also redo dishes that already have an AI picture or photo")
    g.add_argument("--yes", action="store_true", help="confirm that you accept the cost")
    i = sub.add_parser("import")
    i.add_argument("--dir", required=True)
    v = sub.add_parser("preview")
    v.add_argument("--out", default="image_preview.html")
    args = p.parse_args(argv)
    logging.basicConfig(level=logging.WARNING)

    if args.cmd == "models":
        gen = ImageGenerator()
        names = sorted(m.name for m in gen.client.models.list())
        for n in names:
            if "image" in n or "banana" in n or "imagen" in n:
                print(n)
        return 0

    from .db import get_db
    db = get_db()
    if args.cmd == "status":
        s = status(db)
        print(f"{s['with_picture']} of {s['dishes']} dishes have a picture. Sources: {s['by_source']}")
        if s["missing"]:
            print("Missing:", ", ".join(s["missing"][:15]) + (" ..." if len(s["missing"]) > 15 else ""))
        return 0
    if args.cmd == "placeholders":
        make_placeholders(db)
        return 0
    if args.cmd == "import":
        s = import_folder(db, Path(args.dir))
        print(f"Imported {s['imported']}; unmatched {len(s['unmatched'])}; unreadable {len(s['bad'])}.")
        return 0
    if args.cmd == "preview":
        Path(args.out).write_text(preview_html(db), encoding="utf-8")
        print(f"Wrote {args.out}. Open it in your browser.")
        return 0
    if args.cmd == "generate":
        ids = {x.strip() for x in args.only.split(",")} if args.only else None
        have = ImageWriter(db).sources()
        todo = [x for x in db["menu_items"].find({}, {"_id": 1}) if (not ids or x["_id"] in ids)
                and (args.force or have.get(x["_id"]) not in ("ai", "upload"))]
        count = min(len(todo), args.limit) if args.limit else len(todo)
        print(f"{count} picture(s) to generate with {config.GEMINI_IMAGE_MODEL}. Estimated cost about "
              f"USD {count * config.IMAGE_COST_USD:.2f} (image generation has no free tier).")
        if not args.yes:
            print("Nothing was generated. Add --yes to go ahead (try --limit 3 --yes first).")
            return 0
        stats = generate_all(db, ImageGenerator(), ids=ids, limit=args.limit, force=args.force)
        print(f"Done: {stats['made']} made, {stats['failed']} skipped" + (f", stopped early: {stats['stopped']}" if stats["stopped"] else "") + ".")
        return 1 if stats["stopped"] else 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
