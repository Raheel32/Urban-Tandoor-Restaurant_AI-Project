"""Phase 6: the AI manager assistant - permissions, branches, the look-up tools, drafts, the number check, the daily limit,
the new reports (slow sellers, busiest hours, delivery times), the /assistant API and the Ask AI screen.
No real AI is used: ScriptedLLM plays the model's part."""
from datetime import timedelta

import pytest

from app import activity
from app import assistant as ai
from app import bills as bil
from app import config
from app import inventory as inv
from app import orders as svc
from app import reports as rpt
from app import staff as stf
from chatbot.llm import LLMError
from tests.staffkit import PIN, make_user, open_staff_app
from tests.test_chatbot_agent import ScriptedLLM, call, say
from tests.test_staff import GULSHAN, PECHS, T0, busy_day, now, order  # noqa: F401  (busy_day is a fixture)


def bot_for(db, user, script, home=PECHS):
    llm = ScriptedLLM(script)
    return ai.ManagerAssistant(db, user, llm, home_branch=home, now_fn=now), llm


def tools_for(db, user, home=PECHS):
    return ai.ManagerTools(db, user, home_branch=home, now_fn=now)


# ------------------------------------------------------------------ who may use it, and what it may see
def test_admins_and_managers_get_the_assistant_others_do_not(db):
    stf.ensure_roles(db)
    assert "assistant.use" in stf.role_permissions(db, "manager")
    assert "assistant.use" not in stf.role_permissions(db, "cashier")
    cashier = make_user(db, "sana", "Sana Khan", "cashier")
    bot, llm = bot_for(db, cashier, [say("hi")])
    with pytest.raises(ai.AssistantError, match="cannot use the AI") as exc:
        bot.ask("How are sales?")
    assert exc.value.status == 403 and llm.seen == []                 # the AI was never even asked


def test_an_older_database_gives_managers_the_new_permission_once(db):
    stf.ensure_roles(db)
    old = [p for p in stf.role_permissions(db, "manager") if p != "assistant.use"]
    db.staff_roles.update_one({"_id": "manager"}, {"$set": {"permissions": old, "known": [p for p in stf.ALL if p != "assistant.use"]}})
    stf.ensure_roles(db)
    assert "assistant.use" in stf.role_permissions(db, "manager")
    stf.set_role_permissions(db, "manager", old)                      # an admin takes it away again ...
    stf.ensure_roles(db)
    assert "assistant.use" not in stf.role_permissions(db, "manager")  # ... and it stays away


def test_only_the_tools_the_role_allows_are_offered(db):
    stf.ensure_roles(db)
    manager = make_user(db, "asif", "Asif Ali", "manager")
    assert {s["name"] for s in tools_for(db, manager).specs()} == set(ai.TOOL_SPECS)
    stf.set_role_permissions(db, "kitchen", stf.role_permissions(db, "kitchen") + ["assistant.use"])
    chef = make_user(db, "imran", "Imran Chef", "kitchen")
    tools = tools_for(db, chef)
    assert {s["name"] for s in tools.specs()} == {"today", "reorder_plan"}
    assert "cannot use report" in tools.call("report", {"name": "sales"})["error"]       # asked anyway: refused


def test_a_manager_of_one_branch_never_sees_the_other(db, busy_day):
    stf.ensure_roles(db)
    manager = make_user(db, "asif", "Asif Ali", "manager", branch_ids=[PECHS])
    tools = tools_for(db, manager)
    assert "not set up for Gulshan" in tools.call("report", {"name": "sales", "branch": "Gulshan"})["error"]
    assert "only sees one branch" in tools.call("compare_branches", {"report": "sales"})["error"]
    mine = tools.call("report", {"name": "sales", "date_from": "2026-11-17", "date_to": "2026-11-17"})
    assert mine["branch"] == "PECHS" and mine["totals"]["net_sales"] == 1218          # no branch named: their own
    assert "Unknown branch" in tools.call("report", {"name": "sales", "branch": "Karachi Zoo"})["error"]


# ------------------------------------------------------------------ the tools
def test_report_tool_gives_numbers_with_their_source(db, busy_day):
    tools = tools_for(db, make_user(db))
    r = tools.call("report", {"name": "sales", "branch": "PECHS", "date_from": "2026-11-17", "date_to": "2026-11-17"})
    assert r["source"] == "Sales by day report · PECHS · 2026-11-17 to 2026-11-17"
    assert r["totals"]["net_sales"] == 1218 and r["rows"][0]["refunds"] == 840
    look = tools.lookups[0]
    assert look["title"] == "Sales by day" and look["chart"] == ("date", "net_sales") and len(look["rows"]) == 1
    every = tools.call("report", {"name": "approvals", "date_from": "2026-11-17", "date_to": "2026-11-17"})
    assert every["branch"] == "all branches" and every["by_approver"][0]["approved_by"] == "Asif Ali"
    assert "situation now" in tools.call("report", {"name": "stock", "branch": "PECHS"})["note"]
    assert "Invalid arguments" in tools.call("report", {"name": "sales", "colour": "red"})["error"]
    assert "Dates must look like" in tools.call("report", {"name": "sales", "date_from": "last week"})["error"]


def test_compare_periods_works_out_the_change_itself(db, busy_day):
    tools = tools_for(db, make_user(db))
    r = tools.call("compare_periods", {"report": "sales", "branch": "PECHS", "period_a_from": "2026-11-17",
                                       "period_a_to": "2026-11-17", "period_b_from": "2026-11-10", "period_b_to": "2026-11-10"})
    net = next(m for m in r["metrics"] if m["metric"] == "net_sales")
    assert net == {"metric": "net_sales", "a": 1218, "b": 0, "change": 1218, "change_percent": None}
    assert "warning" not in r
    uneven = tools.call("compare_periods", {"report": "orders", "period_a_from": "2026-11-16", "period_a_to": "2026-11-17",
                                            "period_b_from": "2026-11-10", "period_b_to": "2026-11-10"})
    assert "different lengths (2 vs 1 days)" in uneven["warning"]
    assert "Cannot compare" in tools.call("compare_periods", {"report": "stock", "period_a_from": "2026-11-17",
                                                              "period_a_to": "2026-11-17", "period_b_from": "2026-11-10",
                                                              "period_b_to": "2026-11-10"})["error"]


def test_compare_branches_says_who_is_ahead(db, busy_day):
    tools = tools_for(db, make_user(db))
    r = tools.call("compare_branches", {"report": "sales", "date_from": "2026-11-17", "date_to": "2026-11-17"})
    net = next(m for m in r["metrics"] if m["metric"] == "net_sales")
    assert net["PECHS"] == 1218 and net["Gulshan-e-Iqbal"] == 0 and net["highest"] == "PECHS"
    assert net["difference (PECHS - Gulshan-e-Iqbal)"] == 1218


def test_day_close_check_lays_out_the_cash(db, busy_day):
    tools = tools_for(db, make_user(db))
    r = tools.call("day_close_check", {"date": "2026-11-17", "branch": "PECHS"})
    assert r["status"] == "closed" and r["opening_cash"] == 5000 and r["cash_sales"] == 840 and r["cash_tips"] == 60
    assert r["expected_cash"] == 5900 and r["counted_cash"] == 5900 and r["over_short"] == 0
    assert r["voided_bills"][0]["bill_no"] == busy_day["void_bill"] and r["voided_bills"][0]["approved_by"] == "Asif Ali"
    assert r["voided_bills"][0]["cash_given_back"] == 0                     # it was paid online, refunded online
    assert tools.call("day_close_check", {})["day_no"] == r["day_no"]        # no date: the latest day at "here"
    assert "No day was started" in tools.call("day_close_check", {"date": "2026-11-01"})["error"]


def test_today_snapshot(db):
    make_user(db)
    a = order(db)["order_no"]
    order(db, items=[{"menu_id": "MENU001", "quantity": 1}])
    svc.change_status(db, a, "CONFIRMED", by="Ali", now_fn=lambda: T0 + timedelta(minutes=1))
    r = ai.ManagerTools(db, stf.get_user(db, "admin"), home_branch=PECHS,
                        now_fn=lambda: T0 + timedelta(minutes=12)).call("today", {})
    assert r["open_orders"]["new, waiting to be accepted"] == 1 and r["open_orders"]["cooking"] == 1
    assert r["oldest_new_order_waiting_minutes"] == 12 and r["orders_today"]["placed"] == 2
    assert r["day"]["status"].startswith("not started") and r["tables"]["free"] > 0
    assert set(r["stock"]) == {"items_low", "items_out", "dishes_sold_out", "dishes_nearly_sold_out"}


def test_activity_tool_finds_what_a_person_did(db, busy_day):
    r = tools_for(db, make_user(db)).call("activity", {"person": "sana", "date_from": "2026-11-17", "date_to": "2026-11-17"})
    assert r["entries"] == r["per_person"]["Sana Khan"] and r["per_action"]["Day closed"] == 1
    assert {row["who"] for row in r["rows"]} == {"Sana Khan"}
    bills = tools_for(db, make_user(db)).call("activity", {"kind": "bills", "date_from": "2026-11-17"})
    assert set(bills["per_action"]) == {"Bill made", "Payment taken", "Discount", "Bill voided"}


def _run_low(db, ingredient="ING001"):
    """Make one PECHS ingredient nearly run out (below its reorder level)."""
    row = db.branch_stock.find_one({"_id": f"{PECHS}:{ingredient}"})
    db.branch_stock.update_one({"_id": row["_id"]}, {"$set": {"on_hand": 0.5, "available": 0.5, "reserved": 0}})
    return row


def test_reorder_plan_and_draft_purchase_orders(db):
    stf.ensure_roles(db)
    _run_low(db)
    manager = make_user(db, "asif", "Asif Ali", "manager")
    tools = tools_for(db, manager)
    plan = tools.call("reorder_plan", {"until": "2026-11-20"})
    line = next(ln for ln in plan["rows"] if ln["name"] == db.ingredients.find_one({"_id": "ING001"})["ingredient_name"])
    assert line["buy"] > 0 and plan["until"] == "2026-11-20" and plan["per_supplier"]
    made = tools.call("draft_purchase_orders", {"until": "2026-11-20"})
    assert made["drafts"] and all(d["status"] == "Draft" for d in made["drafts"]) and "not approved" in made["status"]
    po = db.purchase_orders.find_one({"po_no": made["drafts"][0]["po_no"]})
    assert po["status"] == "DRAFT" and po["created_by"] == "Asif Ali" and "AI assistant" in po["note"]
    assert "already made" in tools.call("draft_purchase_orders", {})["error"]                # once per question
    again = tools_for(db, manager).call("reorder_plan", {"until": "2026-11-20"})
    assert line["name"] not in {ln["name"] for ln in again["rows"]}                          # on order now: not twice
    assert line["name"] in {ln["name"] for ln in again["low_but_already_on_order"]}         # ... but still mentioned
    assert "60 days" in tools.call("reorder_plan", {"until": "2027-06-01"})["error"]


def test_reorder_plan_uses_the_speed_of_use(db):
    """An item that is fine today but is used fast enough to run out before the date is on the plan."""
    row = db.branch_stock.find_one({"_id": f"{PECHS}:ING002"})
    db.branch_stock.update_one({"_id": row["_id"]}, {"$set": {"on_hand": 10, "available": 10, "reserved": 0,
                                                              "reorder_level": 1, "target_stock": 20}})
    db.stock_movements.insert_one({"_id": "MOV-TEST", "branch_id": PECHS, "ingredient_id": "ING002",
                                   "movement_type": "ORDER_CONSUMPTION", "movement_date": "2026-11-10", "qty_signed": -42})
    plan = inv.reorder_plan(db, PECHS, until="2026-11-21", now_fn=now)
    line = next(ln for ln in plan["lines"] if ln["ingredient_id"] == "ING002")
    assert line["status"] == "OK" and line["used_per_day"] == 3 and line["days_left"] == 3.3
    assert line["runs_out_on"] == "2026-11-20" and line["buy"] == 10                   # back to the target of 20
    assert not any(ln["ingredient_id"] == "ING002" for ln in inv.reorder_plan(db, PECHS, until="2026-11-18", now_fn=now)["lines"])


# ------------------------------------------------------------------ a whole question
def test_a_question_end_to_end(db, busy_day):
    admin = make_user(db)
    bot, llm = bot_for(db, admin, [
        call(("report", {"name": "sales", "branch": "PECHS", "date_from": "2026-11-17", "date_to": "2026-11-17"})),
        say("PECHS, 17 Nov: net sales PKR 1,218 from 2 bills, tips PKR 60.")])
    reply = bot.ask("How much did PECHS sell today?")
    assert not reply.error and reply.unchecked_numbers == []
    assert reply.sources == ["Sales by day report · PECHS · 2026-11-17 to 2026-11-17"]
    assert reply.questions_left == config.ASSISTANT_DAILY_LIMIT - 1
    system = llm.seen[0]["system"]
    assert "Tuesday 17 November 2026" in system and "yesterday = 2026-11-16" in system
    assert "last week = 2026-11-09 to 2026-11-15" in system and '"here" or "this branch" means PECHS' in system
    assert {s["name"] for s in llm.seen[0]["specs"]} == set(ai.TOOL_SPECS)
    log = activity.search(db, action="assistant.")[0]
    assert log["by"] == "Test Admin" and "How much did PECHS sell today?" in log["detail"] and "report:sales" in log["detail"]
    bot.llm.script += [say("And the day before was quiet.")]
    bot.ask("And yesterday?")
    assert len(llm.seen[-1]["history"]) == 5            # the first question, its look-up and answer came along


def test_numbers_not_in_the_look_ups_are_flagged(db, busy_day):
    bot, _ = bot_for(db, make_user(db), [
        call(("report", {"name": "sales", "branch": "PECHS", "date_from": "2026-11-17", "date_to": "2026-11-17"})),
        say("Net sales were PKR 1,218 (about 1,220), up 35% on 17 Nov 2026, and 3,400 last week.")])
    reply = bot.ask("sales?")
    assert reply.unchecked_numbers == ["1,220", "35", "3,400"]     # 1,218 is in the report; the date is skipped
    assert ai.check_numbers("Top 5 dishes: PKR 840 at 19:00 on 2026-11-17 (BILL-2026-00001), short by 500, food cost 12%",
                            [{"x": -500, "y": "PKR 840", "food_cost_percent": 12.3}]) == []   # small, dates, sign, rounding


def test_the_daily_limit_and_failed_questions_do_not_count(db, monkeypatch):
    monkeypatch.setattr(config, "ASSISTANT_DAILY_LIMIT", 2)
    admin = make_user(db)
    bot, _ = bot_for(db, admin, [LLMError("The AI is busy, try again."), say("one"), say("two"), say("three")])
    failed = bot.ask("q0")
    assert failed.error and failed.text == "The AI is busy, try again." and failed.questions_left == 2
    assert bot.ask("q1").questions_left == 1 and bot.ask("q2").questions_left == 0
    with pytest.raises(ai.AssistantError, match="today's 2 questions") as exc:
        bot.ask("q3")
    assert exc.value.status == 429
    other, _ = bot_for(db, make_user(db, "asif", "Asif Ali", "manager"), [say("ok")])
    assert other.ask("q").text == "ok"                             # the limit is per person
    later, _ = bot_for(db, admin, [say("new day")])
    later.now_fn = lambda: T0 + timedelta(days=1)
    assert later.ask("q").questions_left == 1                      # and per day
    with pytest.raises(ai.AssistantError, match="Type a question"):
        later.ask("   ")


def test_drafts_survive_an_ai_failure_and_are_reported(db):
    stf.ensure_roles(db)
    _run_low(db)
    bot, _ = bot_for(db, make_user(db, "asif", "Asif Ali", "manager"),
                     [call(("draft_purchase_orders", {"until": "2026-11-20"})), LLMError("timeout")])
    reply = bot.ask("Prepare the orders please")
    assert reply.drafts and reply.error and "DRAFT purchase orders" in reply.text and reply.questions_left < 100
    assert activity.search(db, action="assistant.")[0]["detail"].endswith(", ".join(reply.drafts))


# ------------------------------------------------------------------ the new reports
def test_slow_sellers_busy_hours_and_delivery_times(db, busy_day):
    f = dict(branch_id=PECHS, date_from="2026-11-17", date_to="2026-11-17", now_fn=now)
    slow = rpt.slow_items(db, **f)
    assert slow["rows"][0]["qty"] == 0 and slow["rows"][0]["last_sold"] == "not in the last year"
    assert "Chicken Biryani" not in {r["dish"] for r in slow["rows"] if r["qty"] == 0}
    assert slow["totals"]["not_sold"] == slow["totals"]["dishes_on_menu"] - 1
    busy = rpt.busy(db, **f)
    assert busy["rows"] == [{"hour": "15:00-16:00", "orders": 4, "sales": 840, "guests_seated": 0},
                            {"hour": "16:00-17:00", "orders": 0, "sales": 0, "guests_seated": 0},
                            {"hour": "17:00-18:00", "orders": 0, "sales": 0, "guests_seated": 3}]
    assert busy["totals"]["busiest_hour"] == "15:00-16:00" and busy["totals"]["busiest_day"] == "Tuesday"
    assert busy["by_weekday"] == [{"day": "Tuesday", "days_in_range": 1, "orders": 4, "sales": 840, "guests_seated": 3,
                                   "orders_per_day": 4.0, "sales_per_day": 840}]
    d = order(db, order_type="delivery", address="House 1, Street 2, PECHS Block 6")["order_no"]
    for status, minute in (("CONFIRMED", 1), ("READY", 20), ("OUT_FOR_DELIVERY", 22), ("COMPLETED", 52)):
        svc.change_status(db, d, status, by="Ali", now_fn=lambda m=minute: T0 + timedelta(minutes=m))
    delivery = next(r for r in rpt.orders(db, **f)["rows"] if r["order_type"] == "Delivery")
    assert delivery["avg_delivery_minutes"] == 30.0 and delivery["slowest_prep_minutes"] == 19.0


# ------------------------------------------------------------------ API and screen
def _login(client, db, username="owner", role="admin", branch_ids=None):
    make_user(db, username, username.title(), role, branch_ids)
    token = client.post("/auth/login", json={"username": username, "pin": PIN}).json()["token"]
    return {"Authorization": f"Bearer {token}"}


def test_api(client, db, busy_day, monkeypatch):
    script = [call(("report", {"name": "sales", "branch": "PECHS", "date_from": "2026-11-17", "date_to": "2026-11-17"})),
              say("PKR 1,218 net sales at PECHS on 17 Nov.")]
    monkeypatch.setattr(ai, "build_assistant",
                        lambda db_, user, home_branch=None: ai.ManagerAssistant(db_, user, ScriptedLLM(script),
                                                                                home_branch=home_branch, now_fn=now))
    boss = _login(client, db)
    status = client.get("/assistant", headers=boss).json()
    assert status["questions_left"] == config.ASSISTANT_DAILY_LIMIT and "draft_purchase_orders" in status["lookups"]
    r = client.post("/assistant/ask", headers=boss, json={"question": "Sales on 17 Nov?", "branch_id": "PECHS",
                                                         "history": [{"question": "hi", "answer": "Hello!"}]})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["answer"].startswith("PKR 1,218") and body["sources"][0].startswith("Sales by day report · PECHS")
    assert body["lookups"][0]["rows"][0]["net_sales"] == 1218 and body["unchecked_numbers"] == []
    cashier = _login(client, db, "sana", "cashier")
    assert client.post("/assistant/ask", headers=cashier, json={"question": "x"}).status_code == 403
    assert client.post("/assistant/ask", headers=boss, json={"question": "x", "branch_id": "Mars"}).status_code == 404
    one = _login(client, db, "asif", "manager", [PECHS])
    assert client.post("/assistant/ask", headers=one, json={"question": "x", "branch_id": GULSHAN}).status_code == 403
    assert "/assistant/ask" in client.get("/openapi.json").json()["paths"]


def test_ask_ai_screen(monkeypatch, db):
    stf.ensure_roles(db)
    a = order(db)["order_no"]
    bil.create_bill(db, order_nos=[a], now_fn=now)
    monkeypatch.setattr(ai, "build_assistant", lambda db_, user, home_branch=None: ai.ManagerAssistant(
        db_, user, ScriptedLLM([call(("today", {})), say("1 new order is waiting at PECHS.")]),
        home_branch=home_branch, now_fn=now))
    at = open_staff_app(monkeypatch, db, username="asif", name="Asif Ali", role="manager")
    assert "Ask AI" in at.sidebar.radio(key="view").options
    at.sidebar.radio(key="view").set_value("Ask AI").run()
    assert any("Questions left today" in c.value for c in at.caption)
    next(b for b in at.button if b.label == "What is happening right now?").click().run()
    assert not at.exception
    assert [m.name for m in at.chat_message] == ["user", "assistant"]
    assert any("1 new order is waiting" in m.value for m in at.markdown)
    assert any(e.label.startswith("🔎 What I looked up (1)") for e in at.expander)
    assert activity.search(db, action="assistant.")[0]["by"] == "Asif Ali"
    cashier = open_staff_app(monkeypatch, db, username="sana", name="Sana Khan", role="cashier")
    assert "Ask AI" not in cashier.sidebar.radio(key="view").options
