"""The public website (site/, see site/README.md): every page is wired up, the links point at real pages, the
settings hold no secrets, and the chat widget offers the open-at-a-screen buttons the website uses."""
import re
from pathlib import Path

from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parent.parent
SITE = ROOT / "site"


def _pages() -> list[str]:
    config = (SITE / "vite.config.js").read_text(encoding="utf-8")
    return re.search(r"const pages = \[([^\]]+)\]", config).group(1).replace('"', "").replace(" ", "").split(",")


def _html(page: str) -> Path:
    return SITE / (f"{page}.html" if page in ("index", "404") else f"{page}/index.html")


def test_every_page_has_its_html_and_script():
    pages = _pages()
    assert {"index", "menu", "deals", "locations", "track", "about", "contact", "404"} == set(pages)
    for page in pages:
        html = _html(page).read_text(encoding="utf-8")
        assert re.search(r"<title>[^<]*Urban Tandoor[^<]*</title>", html), page
        script = re.search(r'src="/src/pages/([\w-]+)\.jsx"', html).group(1)
        assert script == page and (SITE / "src" / "pages" / f"{page}.jsx").exists()
        if page != "404":
            assert '<meta name="description"' in html, page


def test_links_point_at_real_pages():
    pages = {p for p in _pages() if p not in ("index", "404")}
    code = "".join(p.read_text(encoding="utf-8") for p in (SITE / "src").rglob("*.js*"))
    links = set(re.findall(r'href(?:=|: )"/([a-z]+)/"', code))
    assert links and links <= pages


def test_settings_hold_no_secrets():
    names = re.findall(r"^(\w+)=", (SITE / ".env.example").read_text(encoding="utf-8"), re.M)
    assert names == ["VITE_API_URL", "VITE_APP_URL", "VITE_WHATSAPP_NUMBER"]
    assert ".env" in (SITE / ".gitignore").read_text(encoding="utf-8").split()
    code = "".join(p.read_text(encoding="utf-8") for p in (SITE / "src").rglob("*.js*"))
    assert not re.search(r"MONGODB|GEMINI|STAFF_API_KEY|WHATSAPP_TOKEN", code)
    assert set(re.findall(r"import\.meta\.env\.(\w+)", code)) <= set(names)


def test_widget_opens_a_screen_with_words_ready():
    widget = (ROOT / "web" / "public" / "widget.js").read_text(encoding="utf-8")
    assert "data-ut-open" in widget and "data-ut-say" in widget and "window.UrbanTandoor" in widget
    assert 'type: "urban-tandoor:open"' in widget
    state = (ROOT / "web" / "src" / "state.jsx").read_text(encoding="utf-8")
    assert "event.source !== window.parent" in state                 # only the page around the widget
    assert "DRAFT_MAX = 200" in state and "app.send(" not in state.split("urban-tandoor:open")[1][:600]


def test_the_api_lets_the_local_website_read_the_menu(db):
    from app import config
    from app.main import app
    from app.db import get_db
    assert "http://localhost:5174" in Path(ROOT / ".env.example").read_text(encoding="utf-8")
    origin = "http://localhost:5174"
    config.APP_CORS_ORIGINS.append(origin)            # the test env lists only the app; the website is the new one
    try:
        app.dependency_overrides[get_db] = lambda: db
        with TestClient(app) as client:
            res = client.get("/chat/branches", headers={"Origin": origin})
        assert res.status_code == 200 and res.headers.get("access-control-allow-origin") == origin
        assert {"id", "name", "address", "hours_text", "open"} <= set(res.json()[0])
    finally:
        config.APP_CORS_ORIGINS.remove(origin)
        app.dependency_overrides.pop(get_db, None)
