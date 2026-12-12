"""Phase 7: encrypted database backups - make, open, check, restore, rotate - and the two GitHub workflows."""
import datetime as dt
from decimal import Decimal
from pathlib import Path

import mongomock
import pytest
import yaml
from bson import Binary, Decimal128, ObjectId

from app import backup as bk

PASS = "correct horse battery staple"
ROOT = Path(__file__).resolve().parents[1]


def at(minute=0):
    return lambda: dt.datetime(2026, 12, 12, 2, 17, minute, tzinfo=dt.timezone(dt.timedelta(hours=5)))


@pytest.fixture
def client():
    return mongomock.MongoClient()


@pytest.fixture
def shop(client, db):
    """The seeded test database plus documents with every awkward type, and the two collections we never copy."""
    db.oddities.insert_many([
        {"_id": ObjectId("65a000000000000000000001"), "when": dt.datetime(2026, 12, 1, 9, 30), "price": Decimal128("12.50"),
         "photo": Binary(b"\x89PNG\x00\xff" * 50), "nested": {"list": [1, 2.5, None, True]}, "urdu": "مرغ بریانی"},
        {"_id": "text-id", "big": 2 ** 40},
    ])
    db.staff_sessions.insert_one({"_id": "token-hash", "username": "owner"})
    db.assistant_usage.insert_one({"_id": "owner:2026-12-12", "count": 3})
    return db


def test_backup_round_trip_keeps_every_document_and_type(shop, client, tmp_path):
    path, manifest = bk.create(shop, tmp_path, PASS, now_fn=at())
    assert path.name == f"{shop.name}-2026-12-12_021700.utbak" and path.read_bytes().startswith(bk.MAGIC)
    assert "staff_sessions" not in manifest["collections"] and "assistant_usage" not in manifest["collections"]
    assert manifest["collections"]["menu_items"]["documents"] == shop.menu_items.count_documents({})
    assert b"menu_items" not in path.read_bytes() and "مرغ".encode() not in path.read_bytes()   # nothing readable inside
    got_manifest, data = bk.read(path, PASS)
    assert got_manifest == manifest
    odd = {d["_id"]: d for d in data["oddities"]}
    original = shop.oddities.find_one({"_id": ObjectId("65a000000000000000000001")})
    back = odd[original["_id"]]
    assert bytes(back.pop("photo")) == bytes(original.pop("photo"))   # pictures: the same bytes (MongoDB stores them alike)
    assert back == original and back["when"] == dt.datetime(2026, 12, 1, 9, 30) and odd["text-id"]["big"] == 2 ** 40
    assert isinstance(back["price"], Decimal128) and back["price"].to_decimal() == Decimal("12.50")

    copy = client["restored"]
    counts = bk.restore(copy, data)
    assert counts == {n: i["documents"] for n, i in manifest["collections"].items()}
    assert bk.compare(copy, manifest) == []
    assert copy.menu_items.find_one({"_id": "MENU001"}) == shop.menu_items.find_one({"_id": "MENU001"})
    assert "status_1" in "".join(copy.orders.index_information())          # the app's indexes are rebuilt


def test_wrong_passphrase_or_a_changed_byte_is_refused(shop, tmp_path):
    path, _ = bk.create(shop, tmp_path, PASS, now_fn=at())
    with pytest.raises(bk.BackupError, match="Wrong passphrase"):
        bk.read(path, "not the passphrase at all")
    blob = bytearray(path.read_bytes())
    blob[-40] ^= 1
    path.write_bytes(bytes(blob))
    with pytest.raises(bk.BackupError, match="damaged"):
        bk.read(path, PASS)
    (tmp_path / "x.utbak").write_bytes(b"hello")
    with pytest.raises(bk.BackupError, match="not an Urban Tandoor backup"):
        bk.read(tmp_path / "x.utbak", PASS)
    with pytest.raises(bk.BackupError, match="at least 12"):
        bk.create(shop, tmp_path, "short", now_fn=at())


def test_restore_never_mixes_into_existing_data_unless_asked(shop, client, tmp_path):
    path, manifest = bk.create(shop, tmp_path, PASS, now_fn=at())
    _, data = bk.read(path, PASS)
    with pytest.raises(bk.BackupError, match="already has data"):
        bk.restore(shop, data)
    shop.orders.insert_one({"_id": "made-after-the-backup"})
    shop.menu_items.delete_many({"_id": {"$in": ["MENU001", "MENU002"]}})
    bk.restore(shop, data, replace=True)
    assert shop.orders.find_one({"_id": "made-after-the-backup"}) is None and shop.menu_items.find_one({"_id": "MENU001"})
    assert bk.compare(shop, manifest) == []


def test_test_restore_uses_a_scratch_database_and_deletes_it(shop, client, tmp_path):
    path, manifest = bk.create(shop, tmp_path, PASS, now_fn=at())
    _, data = bk.read(path, PASS)
    assert bk.test_restore(client, data, manifest, scratch="scratch_db") == []
    assert "scratch_db" not in client.list_database_names()
    client["busy_db"].x.insert_one({})
    with pytest.raises(bk.BackupError, match="already exists"):
        bk.test_restore(client, data, manifest, scratch="busy_db")


def test_only_the_newest_backups_are_kept(shop, tmp_path):
    for minute in range(5):
        bk.create(shop, tmp_path, PASS, keep=3, now_fn=at(minute))
    assert [p.name[-12:] for p in bk.backups(tmp_path)] == ["021704.utbak", "021703.utbak", "021702.utbak"]
    assert not list(tmp_path.glob("*.tmp"))


def test_command_line(shop, client, tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("BACKUP_PASSPHRASE", PASS)
    out = str(tmp_path / "b")
    assert bk.main(["create", "--out", out], db=shop) == 0
    file = str(bk.backups(out)[0])
    assert "Backup made and checked" in capsys.readouterr().out
    assert bk.main(["verify", file]) == 0 and "every collection matches" in capsys.readouterr().out
    assert bk.main(["list", "--out", out]) == 0 and ".utbak" in capsys.readouterr().out
    assert bk.main(["test-restore", file], client=client) == 0 and "Restore test passed" in capsys.readouterr().out
    assert bk.main(["restore", file], client=client) == 0
    assert client[f"{shop.name}_restore"].menu_items.count_documents({}) == shop.menu_items.count_documents({})
    assert bk.main(["restore", file, "--into", "copy2", "--replace"], client=client, ask=lambda _: "nope") == 1
    assert "Not restored" in capsys.readouterr().err and "copy2" not in client.list_database_names()
    assert bk.main(["restore", file, "--into", "copy2", "--replace"], client=client, ask=lambda _: "copy2") == 0
    monkeypatch.setenv("BACKUP_PASSPHRASE", "a different passphrase")
    assert bk.main(["verify", file]) == 1 and "Wrong passphrase" in capsys.readouterr().err


def test_github_workflows():
    tests = yaml.safe_load((ROOT / ".github/workflows/tests.yml").read_text())
    assert set(tests[True]) == {"push", "pull_request", "workflow_dispatch"}
    assert any("pytest" in step.get("run", "") for step in tests["jobs"]["pytest"]["steps"])
    nightly = yaml.safe_load((ROOT / ".github/workflows/backup.yml").read_text())
    assert nightly[True]["schedule"][0]["cron"] == "17 21 * * *"
    steps = nightly["jobs"]["backup"]["steps"]
    upload = next(s for s in steps if s.get("uses", "").startswith("actions/upload-artifact"))
    assert upload["with"]["retention-days"] == 14
    assert nightly["jobs"]["backup"]["env"]["BACKUP_PASSPHRASE"] == "${{ secrets.BACKUP_PASSPHRASE }}"
    assert any("app.backup verify" in s.get("run", "") for s in steps)
