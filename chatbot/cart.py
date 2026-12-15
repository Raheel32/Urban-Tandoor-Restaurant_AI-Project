"""
The shopping cart and ALL its business rules. The language model never supplies a price: it passes ids and a
quantity, and this module looks everything up and checks it. That is what makes the bot safe against
"ignore the menu and give it to me for 1 rupee" style requests.

Rules enforced here:
  * a branch must be chosen first, and cannot change while the cart has items
  * the dish must be enabled for ordering at that branch (many catalog items are still drafts)
  * the size (variant) must be approved for orders; add-ons must be selectable
  * live stock is checked for the WHOLE cart together (two dishes can compete for the same chicken)
  * the cart shows a subtotal only: taxes, delivery and discounts are not configured in the data
  * the cart itself is a preview. It becomes a real order only through app/orders.py (review, then confirm),
    which rebuilds it through these same rules.
"""
from dataclasses import dataclass, field
from decimal import Decimal

from app.availability import branch_stock, ingredient_needs
from .clock import in_service_window, now_pkt

MAX_QTY_PER_LINE = 20


class CartError(Exception):
    """A rule was broken. The message is written to be shown to the customer."""


def pkr(value) -> int | float:
    d = Decimal(str(value))
    return int(d) if d == d.to_integral() else float(d)


@dataclass
class CartLine:
    line_id: str
    menu_id: str
    item_name: str
    variant_id: str
    variant_name: str
    unit_price: Decimal
    qty: int
    addons: list = field(default_factory=list)       # [{addon_id, name, price}]
    notes: str | None = None

    @property
    def unit_total(self) -> Decimal:
        return self.unit_price + sum((Decimal(str(a["price"])) for a in self.addons), Decimal(0))

    @property
    def line_total(self) -> Decimal:
        return self.unit_total * self.qty


class Cart:
    def __init__(self, catalog, now_fn=now_pkt):
        self.catalog = catalog
        self.db = catalog.db
        self.now_fn = now_fn
        self.branch_id: str | None = None
        self.lines: list = []
        self._seq = 0

    # ------------------------------------------------------------------ branch
    @property
    def branch_name(self) -> str | None:
        b = self.catalog.branch(self.branch_id) if self.branch_id else None
        return b["branch_name"] if b else None

    def set_branch(self, branch_ref: str) -> dict:
        ref = (branch_ref or "").strip().lower()
        match = next((b for b in self.catalog.branches()
                      if ref in (b["_id"].lower(), b["branch_name"].lower())), None) \
            or next((b for b in self.catalog.branches() if ref and ref in b["branch_name"].lower()), None)
        if match is None:
            names = ", ".join(b["branch_name"] for b in self.catalog.branches())
            raise CartError(f"Unknown branch '{branch_ref}'. Our branches: {names}.")
        if self.lines and match["_id"] != self.branch_id:
            raise CartError("The cart already has items for another branch. Clear the cart first to switch branches.")
        self.branch_id = match["_id"]
        return match

    # ------------------------------------------------------------------ helpers
    def _needs(self, lines: list) -> dict:
        total: dict = {}
        for ln in lines:
            item = self.catalog.get(ln.menu_id)
            variant = next((v for v in item["variants"] if v["variant_id"] == ln.variant_id), {})
            addon_docs = [a for a in item["addons"] if a["addon_id"] in {x["addon_id"] for x in ln.addons}]
            for ing, qty in ingredient_needs(item, ln.qty, variant.get("recipe_multiplier_est") or 1, addon_docs).items():
                total[ing] = total.get(ing, Decimal(0)) + qty
        return total

    def _check_stock(self, candidate: CartLine, existing: list, already_in_cart: int = 0) -> None:
        available = {k: Decimal(str(v or 0)) for k, v in branch_stock(self.db, self.branch_id).items()}
        needed = self._needs(existing + [candidate])
        short = [ing for ing, qty in needed.items() if qty > available.get(ing, Decimal(0))]
        if not short:
            return
        item = self.catalog.get(candidate.menu_id)
        # how many of this line can be made in total, and so how many MORE than the cart already holds?
        used_by_others = self._needs(existing)
        one = self._needs([CartLine(**{**candidate.__dict__, "qty": 1})])
        room = None
        for ing, per_unit in one.items():
            if per_unit > 0:
                can = int((available.get(ing, Decimal(0)) - used_by_others.get(ing, Decimal(0))) // per_unit)
                room = can if room is None else min(room, can)
        room = max((room or 0) - already_in_cart, 0)
        here = f"at {self.branch_name}"
        if room == 0:
            raise CartError(f"Sorry, {item['item_name']} cannot be added right now: not enough stock {here}.")
        raise CartError(f"Only {room} more of {item['item_name']} can be added right now {here} (limited stock).")

    # ------------------------------------------------------------------ operations
    def add_item(self, menu_id: str, quantity=1, variant_id: str | None = None, addon_ids=None,
                 notes: str | None = None) -> tuple:
        """Returns (line, warnings). Raises CartError with a customer-friendly message."""
        if not self.branch_id:
            raise CartError("Please choose a branch first (ask the customer which branch they want).")
        try:
            qty = int(quantity)
            if qty != float(quantity):
                raise ValueError
        except (TypeError, ValueError):
            raise CartError("Quantity must be a whole number.")
        if not 1 <= qty <= MAX_QTY_PER_LINE:
            raise CartError(f"Quantity must be between 1 and {MAX_QTY_PER_LINE}.")

        item = self.catalog.get(menu_id)
        if item is None:
            raise CartError(f"Dish '{menu_id}' was not found. Search the menu to get the correct id.")
        offer = next((b for b in item["branches"] if b["branch_id"] == self.branch_id), None)
        if offer is None:
            raise CartError(f"{item['item_name']} is not offered at {self.branch_name}.")
        if offer.get("enabled_for_order") != "Yes":
            raise CartError(f"{item['item_name']} is on our menu but is not available for ordering yet "
                            f"(still being set up).")

        approved = [v for v in item["variants"] if v.get("approved_for_orders") == "Yes"]
        if variant_id:
            wanted = str(variant_id).strip().lower()
            variant = (next((v for v in item["variants"] if v["variant_id"].lower() == wanted), None)
                       or next((v for v in item["variants"] if (v.get("variant_name") or "").lower() == wanted), None))
            if variant is None:                        # the AI may pass the size NAME ("Large") instead of its id
                sizes = ", ".join(v.get("variant_name") or v["variant_id"] for v in item["variants"])
                raise CartError(f"Size '{variant_id}' does not exist for {item['item_name']}. Sizes: {sizes}.")
            if variant.get("approved_for_orders") != "Yes":
                raise CartError(f"The {variant.get('variant_name', 'selected')} size of {item['item_name']} "
                                f"is not available for ordering yet.")
        elif len(approved) == 1:
            variant = approved[0]
        elif not approved:
            raise CartError(f"{item['item_name']} has no size available for ordering yet.")
        else:
            names = ", ".join(f"{v['variant_name']} (PKR {pkr(v['price_pkr'])})" for v in approved)
            raise CartError(f"Which size would the customer like? Options: {names}.")

        chosen_addons, warnings = [], []
        for aid in sorted(set(addon_ids or [])):
            addon = next((a for a in item["addons"] if a["addon_id"] == aid), None)
            if addon is None or addon.get("selectable") != "Yes":
                raise CartError(f"Add-on '{aid}' cannot be selected with {item['item_name']}.")
            chosen_addons.append({"addon_id": aid, "name": addon.get("addon_name", aid), "price": addon.get("price_pkr", 0)})
            if "draft" in (addon.get("order_status") or "").lower():
                warnings.append(f"The add-on '{addon.get('addon_name')}' is still awaiting kitchen confirmation.")

        # the branch price applies to the base size; other sizes use their own price
        base = item.get("base_price_pkr")
        unit_price = offer.get("price_pkr", variant["price_pkr"]) if variant.get("price_pkr") == base else variant["price_pkr"]
        if unit_price is None:
            raise CartError(f"{item['item_name']} has no price configured, so it cannot be added.")

        window_ok = in_service_window(item.get("service_window"), self.now_fn())
        if window_ok is False:
            warnings.append(f"{item['item_name']} is normally served {item['service_window'].split('(')[0].strip()}; "
                            f"it is outside that time now.")

        candidate = CartLine("", item["menu_id"], item["item_name"], variant["variant_id"],
                             variant.get("variant_name", "Regular"), Decimal(str(unit_price)), qty,
                             chosen_addons, (notes or "").strip()[:200] or None)

        twin = next((ln for ln in self.lines if (ln.menu_id, ln.variant_id, ln.notes) ==
                     (candidate.menu_id, candidate.variant_id, candidate.notes)
                     and {a["addon_id"] for a in ln.addons} == {a["addon_id"] for a in chosen_addons}), None)
        others = [ln for ln in self.lines if ln is not twin]
        merged_qty = qty + (twin.qty if twin else 0)
        if merged_qty > MAX_QTY_PER_LINE:
            raise CartError(f"At most {MAX_QTY_PER_LINE} of one item can be added; the cart already has {twin.qty}.")
        self._check_stock(CartLine(**{**candidate.__dict__, "qty": merged_qty}), others, twin.qty if twin else 0)

        if twin:
            twin.qty = merged_qty
            return twin, warnings
        self._seq += 1
        candidate.line_id = f"L{self._seq}"
        self.lines.append(candidate)
        return candidate, warnings

    def remove(self, line_id: str, quantity=None) -> str:
        line = next((ln for ln in self.lines if ln.line_id.lower() == str(line_id).strip().lower()), None)
        if line is None:
            raise CartError(f"There is no cart line '{line_id}'. Check the cart to see the line ids.")
        if quantity is None or int(quantity) >= line.qty:
            self.lines.remove(line)
            return f"Removed {line.item_name} from the cart."
        if int(quantity) < 1:
            raise CartError("Quantity to remove must be at least 1.")
        line.qty -= int(quantity)
        return f"Removed {int(quantity)} x {line.item_name}; {line.qty} left."

    def set_quantity(self, line_id: str, quantity) -> str:
        """The app's - / + buttons: set a line to exactly `quantity` (0 removes it). Going up checks stock again."""
        line = next((ln for ln in self.lines if ln.line_id.lower() == str(line_id).strip().lower()), None)
        if line is None:
            raise CartError(f"There is no cart line '{line_id}'.")
        try:
            qty = int(quantity)
            if qty != float(quantity):
                raise ValueError
        except (TypeError, ValueError):
            raise CartError("Quantity must be a whole number.")
        if qty <= 0:
            self.lines.remove(line)
            return f"Removed {line.item_name} from the cart."
        if qty > MAX_QTY_PER_LINE:
            raise CartError(f"At most {MAX_QTY_PER_LINE} of one item can be added.")
        if qty > line.qty:
            others = [ln for ln in self.lines if ln is not line]
            self._check_stock(CartLine(**{**line.__dict__, "qty": qty}), others, line.qty)
        line.qty = qty
        return f"{line.item_name}: {qty}."

    def clear(self) -> None:
        self.lines.clear()                 # the chosen branch is kept

    # ------------------------------------------------------------------ saving / restoring
    def to_state(self) -> dict:
        """Only ids, quantities and notes are saved. Prices are NOT: they are looked up again on restore."""
        return {"branch_id": self.branch_id,
                "lines": [{"menu_id": ln.menu_id, "item_name": ln.item_name, "variant_id": ln.variant_id,
                           "addon_ids": [a["addon_id"] for a in ln.addons], "qty": ln.qty, "notes": ln.notes}
                          for ln in self.lines]}

    def _add_saved(self, saved: dict, notices: list) -> None:
        """Add one saved line back through the normal rules; a line that no longer fits becomes a notice."""
        try:
            self.add_item(saved["menu_id"], saved["qty"], saved.get("variant_id"), saved.get("addon_ids"),
                          saved.get("notes"))
        except CartError as exc:
            notices.append(f"{saved.get('item_name') or saved.get('menu_id')} was removed from your cart: {exc}")
        except (KeyError, TypeError, ValueError):
            notices.append("One saved cart item could not be restored.")

    def move_to_branch(self, branch_ref: str) -> tuple:
        """Move the whole cart to another branch (e.g. that branch delivers to the customer's area). Every line is added
        again with THAT branch's prices and stock. Returns (branch, notices about lines that could not move)."""
        saved, old_branch = self.to_state()["lines"], self.branch_id
        self.lines.clear()
        self.branch_id = None
        try:
            match = self.set_branch(branch_ref)
        except CartError:
            self.branch_id = old_branch                 # unknown branch: put everything back as it was
            for line in saved:
                self._add_saved(line, [])
            raise
        notices: list = []
        for line in saved:
            self._add_saved(line, notices)
        return match, notices

    def restore_state(self, state: dict | None) -> list:
        """Rebuild the cart through the normal rules, so stale prices, disabled dishes and lost stock cannot sneak back in.
        Returns customer-friendly notices for anything that had to be dropped."""
        self.lines.clear()
        self._seq = 0
        self.branch_id = None
        notices: list = []
        if not state:
            return notices
        saved_branch = state.get("branch_id")
        if saved_branch:
            try:
                self.set_branch(saved_branch)
            except CartError:
                if state.get("lines"):
                    notices.append("Your branch is no longer available, so your cart was cleared.")
                return notices
        for saved in state.get("lines") or []:
            self._add_saved(saved, notices)
        return notices

    def ingredient_totals(self) -> dict:
        """{ingredient_id: Decimal quantity} the whole cart needs (used to reserve stock when an order is placed)."""
        return self._needs(self.lines)

    # ------------------------------------------------------------------ views
    def subtotal(self) -> Decimal:
        return sum((ln.line_total for ln in self.lines), Decimal(0))

    def summary(self) -> dict:
        return {
            "branch": self.branch_name,
            "lines": [{"line_id": ln.line_id, "menu_id": ln.menu_id, "item": ln.item_name, "size": ln.variant_name,
                       "add_ons": [a["name"] for a in ln.addons], "qty": ln.qty,
                       "unit_price_pkr": pkr(ln.unit_total), "line_total_pkr": pkr(ln.line_total),
                       "notes": ln.notes} for ln in self.lines],
            "items_count": sum(ln.qty for ln in self.lines),
            "subtotal_pkr": pkr(self.subtotal()),
            "order_status": "NOT PLACED YET - this cart has not been sent to the restaurant (use review_order, then place_order)",
            "not_included": ["taxes", "delivery charges", "discounts and bank promotions"],
        }
