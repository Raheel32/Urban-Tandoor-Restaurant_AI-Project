"""The staff app on phones and tablets (docs/STAFF_DESIGN.md): the rules are there, and cards keep their order."""
import re
from pathlib import Path

SRC = (Path(__file__).parent.parent / "staff_app.py").read_text(encoding="utf-8")


def test_the_rules_for_tablets_and_phones_are_on_the_page():
    assert "@media (max-width: 1100px)" in SRC and "@media (max-width: 640px)" in SRC
    assert "components.html(MENU_DRAWER_JS" in SRC


def test_no_has_inside_has():
    """Browsers ignore a whole rule when :has() stands inside another :has(); BUTTON_COLUMN and TEXT_COLUMN contain one."""
    css = SRC[SRC.index("@media (max-width: 1100px)"):SRC.index("</style>")]
    assert not re.search(r":has\([^)]*(BTN|TXT)", css)


def test_card_grids_start_a_new_row_of_columns():
    """One st.columns(4) for all cards would show table 1, 5, 9 ... first on a phone."""
    lines = SRC.splitlines()
    uses = [i for i, line in enumerate(lines) if "cols[i % 4]" in line]
    assert len(uses) >= 3
    for i in uses:
        assert "if i % 4 == 0:" in lines[i - 2] and "cols = st.columns(4)" in lines[i - 1]
