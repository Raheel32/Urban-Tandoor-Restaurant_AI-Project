"""
DATABASE BACKUPS (Phase 7) - copy the whole MongoDB database into ONE encrypted file, check it, and put it back.
See docs/BACKUP.md.

    python -m app.backup create                     make a backup in .\\backups (keeps the newest 14)
    python -m app.backup verify  FILE               open it and check every collection (touches no database)
    python -m app.backup test-restore FILE          the real test: restore into a scratch database, compare, delete it
    python -m app.backup restore FILE               restore into a NEW database "<name>_restore" (safe)
    python -m app.backup restore FILE --into urban_tandoor --replace      put it back over the live data (asks first)
    python -m app.backup list                       the backups in .\\backups

Why our own tool: the free Atlas tier (M0) makes no backups, and MongoDB's own mongodump is a separate download on
Windows. This needs only Python, pymongo and `cryptography`, so the same command works on your PC and on GitHub.

The file (`urban_tandoor-2026-12-12_021700.utbak`, the date and time it was made):
    "UTBACKUP1\\n" | salt (16 bytes) | nonce (12 bytes) | AES-256-GCM( zip file )
    zip file:  manifest.json                 when, which database, and per collection: documents + SHA-256
               collections/<name>.jsonl      one document per line, MongoDB Extended JSON (keeps ObjectId, dates,
                                             Decimal128 and pictures exactly as they are)
* The key comes from your BACKUP_PASSPHRASE through scrypt (slow on purpose, so guessing passphrases is slow too).
* AES-GCM also SEALS the file: one changed byte, or a wrong passphrase, and it refuses to open. Nothing half-restores.
* The backup holds customer phone numbers and addresses and the staff PIN hashes. That is why it is always encrypted:
  the nightly copies live on GitHub, and this repository is public.
* Lose the passphrase and the backups cannot be opened by anyone, including you. Keep it in a password manager.

Not backed up: staff_sessions and customer_sessions (log-in tokens: everyone simply logs in again) and assistant_usage
(today's AI question counters). Indexes are not stored either: restore rebuilds them with the app's own app/indexes.py.
"""
import argparse
import getpass
import hashlib
import io
import json
import os
import sys
import zipfile
from pathlib import Path

from bson import json_util

from chatbot.clock import now_pkt
from . import config

MAGIC = b"UTBACKUP1\n"
FORMAT = 1
SKIP = {"staff_sessions", "assistant_usage", "customer_sessions"}
SUFFIX = ".utbak"
MIN_PASSPHRASE = 12
BATCH = 500
JSON_OPTIONS = json_util.CANONICAL_JSON_OPTIONS        # exact types: ObjectId, dates, Decimal128, binary ...


class BackupError(Exception):
    pass


# ---------------------------------------------------------------- encryption
def _key(passphrase: str, salt: bytes) -> bytes:
    from cryptography.hazmat.primitives.kdf.scrypt import Scrypt
    return Scrypt(salt=salt, length=32, n=2 ** 15, r=8, p=1).derive(passphrase.encode("utf-8"))


def _check_passphrase(passphrase: str | None) -> str:
    if not passphrase or len(passphrase) < MIN_PASSPHRASE:
        raise BackupError(f"Set BACKUP_PASSPHRASE to at least {MIN_PASSPHRASE} characters (a few random words is good).")
    return passphrase


def encrypt(data: bytes, passphrase: str) -> bytes:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    salt, nonce = os.urandom(16), os.urandom(12)
    return MAGIC + salt + nonce + AESGCM(_key(_check_passphrase(passphrase), salt)).encrypt(nonce, data, MAGIC)


def decrypt(blob: bytes, passphrase: str) -> bytes:
    from cryptography.exceptions import InvalidTag
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    if not blob.startswith(MAGIC) or len(blob) < len(MAGIC) + 28:
        raise BackupError("This is not an Urban Tandoor backup file.")
    salt, nonce, body = blob[len(MAGIC):len(MAGIC) + 16], blob[len(MAGIC) + 16:len(MAGIC) + 28], blob[len(MAGIC) + 28:]
    try:
        return AESGCM(_key(passphrase or "", salt)).decrypt(nonce, body, MAGIC)
    except InvalidTag:
        raise BackupError("Wrong passphrase, or the file is damaged. Nothing was changed.")


# ---------------------------------------------------------------- making a backup
def collections_to_copy(db) -> list:
    return sorted(n for n in db.list_collection_names() if n not in SKIP and not n.startswith("system."))


def dump(db, *, now_fn=now_pkt) -> tuple[bytes, dict]:
    """The whole database as a zip file (not yet encrypted) and its manifest."""
    manifest = {"app": "urban-tandoor", "format": FORMAT, "database": db.name,
                "made_at": now_fn().isoformat(timespec="seconds"), "collections": {}}
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        for name in collections_to_copy(db):
            digest, count = hashlib.sha256(), 0
            with z.open(f"collections/{name}.jsonl", "w") as f:
                for doc in db[name].find({}).sort("_id", 1):
                    line = (json_util.dumps(doc, json_options=JSON_OPTIONS) + "\n").encode("utf-8")
                    f.write(line)
                    digest.update(line)
                    count += 1
            manifest["collections"][name] = {"documents": count, "sha256": digest.hexdigest()}
        z.writestr("manifest.json", json.dumps(manifest, indent=2))
    return buf.getvalue(), manifest


def create(db, folder, passphrase: str, *, keep: int = 14, now_fn=now_pkt) -> tuple[Path, dict]:
    """Write one encrypted backup into `folder`, check it opens, then delete all but the newest `keep` backups."""
    _check_passphrase(passphrase)
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    data, manifest = dump(db, now_fn=now_fn)
    path = folder / f"{db.name}-{now_fn():%Y-%m-%d_%H%M%S}{SUFFIX}"
    tmp = path.with_suffix(".tmp")
    tmp.write_bytes(encrypt(data, passphrase))
    read(tmp, passphrase)                                  # never keep a backup that does not open
    tmp.replace(path)
    if keep > 0:
        for old in backups(folder)[keep:]:
            old.unlink()
    return path, manifest


def backups(folder) -> list:
    """Backup files in a folder, newest first."""
    return sorted(Path(folder).glob(f"*{SUFFIX}"), key=lambda p: (p.stem[-17:], p.name), reverse=True)  # ends in date_time


# ---------------------------------------------------------------- opening and checking
def read(path, passphrase: str) -> tuple[dict, dict]:
    """-> (manifest, {collection: [documents]}). Checks every collection's count and SHA-256 against the manifest."""
    raw = decrypt(Path(path).read_bytes(), passphrase)
    try:
        z = zipfile.ZipFile(io.BytesIO(raw))
        manifest = json.loads(z.read("manifest.json"))
    except (zipfile.BadZipFile, KeyError, ValueError):
        raise BackupError("The backup opened but its contents are not readable.")
    if manifest.get("app") != "urban-tandoor" or manifest.get("format") != FORMAT:
        raise BackupError("This backup was made by a different program or version.")
    data = {}
    for name, info in manifest["collections"].items():
        lines = z.read(f"collections/{name}.jsonl")
        if hashlib.sha256(lines).hexdigest() != info["sha256"]:
            raise BackupError(f"Collection {name} does not match its checksum.")
        docs = [json_util.loads(line) for line in lines.decode("utf-8").splitlines() if line]
        if len(docs) != info["documents"]:
            raise BackupError(f"Collection {name} should have {info['documents']} documents, found {len(docs)}.")
        data[name] = docs
    return manifest, data


# ---------------------------------------------------------------- restoring
def restore(target_db, data: dict, *, replace: bool = False, rebuild_indexes: bool = True) -> dict:
    """Put the documents into `target_db`. Refuses to write into collections that already hold data unless `replace`.
    With replace, each collection is EMPTIED (not dropped, so Atlas Search / vector indexes on it survive) and refilled."""
    busy = [n for n in data if target_db[n].estimated_document_count() > 0]
    if busy and not replace:
        raise BackupError(f"Database '{target_db.name}' already has data ({', '.join(busy[:5])}"
                          f"{' ...' if len(busy) > 5 else ''}). Restore into an empty database, or add --replace.")
    counts = {}
    for name, docs in data.items():
        coll = target_db[name]
        if replace:
            coll.delete_many({})
        for i in range(0, len(docs), BATCH):
            coll.insert_many(docs[i:i + BATCH], ordered=True)
        counts[name] = coll.count_documents({})
    if rebuild_indexes:
        from .indexes import ensure_indexes
        ensure_indexes(target_db)
    return counts


def compare(target_db, manifest: dict) -> list:
    """Collections whose document count in the database differs from the backup: [] means all equal."""
    return [(n, info["documents"], target_db[n].count_documents({}))
            for n, info in manifest["collections"].items() if target_db[n].count_documents({}) != info["documents"]]


def test_restore(client, data: dict, manifest: dict, *, scratch: str) -> list:
    """Restore into a scratch database, compare the counts, and always delete the scratch database again."""
    if scratch in client.list_database_names():
        raise BackupError(f"The scratch database '{scratch}' already exists. Delete it in Atlas first, or pick another name.")
    try:
        restore(client[scratch], data, rebuild_indexes=False)
        return compare(client[scratch], manifest)
    finally:                                # dropping every collection removes the database (and needs no admin rights)
        for name in client[scratch].list_collection_names():
            client[scratch].drop_collection(name)


# ---------------------------------------------------------------- command line
def _passphrase(twice: bool = False) -> str:
    found = os.getenv("BACKUP_PASSPHRASE")
    if found:
        return found
    if not sys.stdin.isatty():
        raise BackupError("Set BACKUP_PASSPHRASE (no keyboard to ask on).")
    first = getpass.getpass("Backup passphrase: ")
    if twice and first != getpass.getpass("Same passphrase again: "):
        raise BackupError("The two passphrases are different.")
    return first


def _size(path: Path) -> str:
    n = path.stat().st_size
    return f"{n / 1_048_576:.1f} MB" if n >= 1_048_576 else f"{n / 1024:.0f} KB"


def _table(manifest: dict) -> None:
    print(f"  database {manifest['database']}, made {manifest['made_at']}")
    for name, info in manifest["collections"].items():
        print(f"    {name:<28}{info['documents']:>8} documents")
    print(f"    {'TOTAL':<28}{sum(i['documents'] for i in manifest['collections'].values()):>8} documents")


def main(argv=None, *, db=None, client=None, ask=input) -> int:
    p = argparse.ArgumentParser(prog="python -m app.backup", description="Urban Tandoor database backups (docs/BACKUP.md)")
    sub = p.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("create", help="back up the whole database into one encrypted file")
    c.add_argument("--out", default="backups", help="folder for the backup files (default: backups)")
    c.add_argument("--keep", type=int, default=14, help="how many backups to keep in that folder (0 = all)")
    v = sub.add_parser("verify", help="open a backup and check it (no database needed)")
    v.add_argument("file")
    t = sub.add_parser("test-restore", help="restore into a scratch database, compare, then delete it")
    t.add_argument("file")
    r = sub.add_parser("restore", help="restore a backup (into a NEW database unless you say otherwise)")
    r.add_argument("file")
    r.add_argument("--into", help=f"database to restore into (default: {config.MONGODB_DB}_restore)")
    r.add_argument("--replace", action="store_true", help="empty the collections in that database first")
    ls = sub.add_parser("list", help="list backups in a folder")
    ls.add_argument("--out", default="backups")
    args = p.parse_args(argv)

    try:
        if args.cmd == "list":
            found = backups(args.out)
            print("\n".join(f"  {f.name}   {_size(f)}" for f in found) or f"No backups in {args.out}.")
            return 0
        if args.cmd == "create":
            from .db import get_db
            path, manifest = create(db if db is not None else get_db(), args.out, _passphrase(twice=True), keep=args.keep)
            print(f"Backup made and checked: {path} ({_size(path)})")
            _table(manifest)
            return 0
        manifest, data = read(args.file, _passphrase())
        if args.cmd == "verify":
            print(f"OK: {args.file} opens with this passphrase and every collection matches its checksum.")
            _table(manifest)
            return 0
        from .db import get_client
        client = client if client is not None else get_client()
        if args.cmd == "test-restore":
            scratch = f"{manifest['database']}_restore_test"
            print(f"Restoring into the scratch database '{scratch}' (deleted again afterwards) ...")
            wrong = test_restore(client, data, manifest, scratch=scratch)
            if wrong:
                for name, want, got in wrong:
                    print(f"  {name}: backup has {want}, restored {got}")
                raise BackupError("The restore test FAILED.")
            print(f"Restore test passed: all {len(data)} collections came back complete. Scratch database deleted.")
            return 0
        target = args.into or f"{manifest['database']}_restore"
        if args.replace:
            print(f"This EMPTIES {len(data)} collections in '{target}' and fills them from the backup of {manifest['made_at']}.")
            if ask(f"Type the database name ({target}) to go ahead: ").strip() != target:
                raise BackupError("Not restored. Nothing changed.")
        counts = restore(client[target], data, replace=args.replace)
        print(f"Restored {sum(counts.values())} documents into '{target}'.")
        if target != config.MONGODB_DB:
            print(f"Your app still uses '{config.MONGODB_DB}'. To look at the restored copy, set MONGODB_DB={target} "
                  "in .env, or restore again with --into " + config.MONGODB_DB + " --replace.")
        return 0
    except BackupError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
