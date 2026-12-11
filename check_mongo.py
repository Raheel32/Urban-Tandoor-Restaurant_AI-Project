"""
Test your MongoDB Atlas login safely.      Run from the project folder:   python check_mongo.py

* The password is typed hidden and is never saved or printed.
* Special characters (@ : / ? # % and so on) are URL-encoded for you, which is the most common cause of "bad auth".
* It tells you what Atlas answered and what to do next.
* At the end it can print a ready-to-paste MONGODB_URI line for your .env file.
"""
import getpass
import os
import re
import sys
from urllib.parse import quote_plus

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

from pymongo import MongoClient
from pymongo.errors import OperationFailure, ServerSelectionTimeoutError


def parse_uri(uri: str):
    """Return (username, host) found in an existing mongodb+srv URI. Tolerates un-encoded '@' in the password."""
    if "://" not in uri:
        return "", ""
    authority = re.split(r"[/?]", uri.split("://", 1)[1], maxsplit=1)[0]
    if "@" in authority:
        creds, host = authority.rsplit("@", 1)
        return creds.split(":", 1)[0], host
    return "", authority


def build_uri(user: str, password: str, host: str) -> str:
    return f"mongodb+srv://{quote_plus(user)}:{quote_plus(password)}@{host}/?retryWrites=true&w=majority"


def main() -> int:
    env_user, env_host = parse_uri(os.getenv("MONGODB_URI", ""))
    user = input(f"Atlas username [{env_user}]: ").strip() or env_user
    host = input(f"Cluster host [{env_host}]: ").strip() or env_host
    password = getpass.getpass("Password (hidden as you type): ")
    if not (user and host and password):
        print("Username, host and password are all needed.")
        return 1
    if password != password.strip():
        print("Note: the password starts or ends with a space. Make sure that is really part of it.")
    if "<" in password or ">" in password:
        print("Note: the password contains < or >. Did you leave the <placeholder> brackets in by mistake?")

    uri = build_uri(user, password, host)
    print(f"\nTrying to log in as '{user}' on {host} ...")
    client = MongoClient(uri, serverSelectionTimeoutMS=12000)
    try:
        client.admin.command("ping")
    except OperationFailure as exc:
        if "auth" in str(exc).lower():
            print("\nFAILED: Atlas rejected this username or password (bad auth).")
            print(" - Atlas usernames are case-sensitive. Compare with Security > Database Access.")
            print(" - If unsure of the password, reset it there: Edit > Edit Password > Autogenerate > Update User,")
            print("   wait a minute, and run this script again.")
        else:
            print(f"\nFAILED: {exc}")
        return 1
    except ServerSelectionTimeoutError as exc:
        print("\nFAILED: could not reach the cluster (the password was not even checked).")
        print(" - Atlas > Security > Network Access: your IP (or 0.0.0.0/0) must be listed and Active.")
        print(" - Check the cluster is not paused, and try turning a VPN off or on.")
        print(f"   Detail: {str(exc)[:150]}")
        return 1

    print("\nOK: login works.")
    try:
        count = client["urban_tandoor"]["menu_items"].count_documents({})
        print(f"Can read urban_tandoor.menu_items: {count} documents.")
    except OperationFailure as exc:
        print(f"Login works, but this user cannot read urban_tandoor.menu_items: {str(exc)[:120]}")
        print("Give it the 'read' role on the urban_tandoor database (Database Access > Edit > Specific Privileges).")
    try:
        client["urban_tandoor"]["chat_sessions"].count_documents({})
        print("Can read urban_tandoor.chat_sessions (needed for saved chats).")
    except OperationFailure:
        print("Cannot access urban_tandoor.chat_sessions. Saved chats need 'readWrite' on that collection (see docs/DEPLOY.md).")

    if input("\nPrint the correctly encoded MONGODB_URI line for your .env? (y/N): ").strip().lower() == "y":
        print("\nPaste this line into .env (it contains your password; do not share it):\n")
        print(f"MONGODB_URI={uri}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())