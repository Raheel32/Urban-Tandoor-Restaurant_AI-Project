"""
Remove every staff account EXCEPT one admin you name.

Put this file in your project folder (next to staff_app.py) and run:
    python keep_one_user.py --keep owner

What it does:
* checks that the account you keep exists, is an admin and is active (so you can never lock yourself out)
* shows who will be removed and asks you to type DELETE
* deletes those accounts from staff_users and signs them out (their staff_sessions)
* writes one line to the activity log

What it does NOT touch: orders, bills, Day Close, stock, purchase orders, roles, and the activity log history
(old entries keep the names of the people who did them).
"""
import argparse

from app.db import get_db
from app.activity import log as activity_log

USERS, SESSIONS = "staff_users", "staff_sessions"


def main(db=None, keep=None, answer=None) -> None:
    if keep is None:
        parser = argparse.ArgumentParser(description="Remove every staff account except one admin")
        parser.add_argument("--keep", required=True, help="username of the admin to keep, e.g. owner")
        keep = parser.parse_args().keep
    db = db if db is not None else get_db()
    keep = keep.strip().lower()

    me = db[USERS].find_one({"_id": keep})
    if me is None:
        raise SystemExit(f"There is no account '{keep}'. Create it first:\n"
                         f'    python -m app.staff create-admin --username {keep} --name "Your Name"')
    if me.get("role") != "admin" or not me.get("active", True):
        raise SystemExit(f"'{keep}' must be an ACTIVE ADMIN, otherwise nobody could manage staff. Nothing changed.")

    others = list(db[USERS].find({"_id": {"$ne": keep}}, {"name": 1, "role": 1}))
    if not others:
        print(f"Only '{keep}' exists already. Nothing to remove.")
        return
    print(f"Keeping: {keep} ({me.get('name')}, admin)")
    print("Removing:")
    for u in others:
        print(f"   {u['_id']:<20} {u.get('name', ''):<24} {u.get('role', '')}")
    if (answer if answer is not None else input("Type DELETE to remove them: ")).strip() != "DELETE":
        raise SystemExit("Not removed. Nothing changed.")

    gone = [u["_id"] for u in others]
    db[SESSIONS].delete_many({"username": {"$in": gone}})          # signed out everywhere
    removed = db[USERS].delete_many({"_id": {"$in": gone}}).deleted_count
    activity_log(db, "staff.user_changed", by=me.get("name") or keep,
                 detail=f"Removed {removed} staff accounts from the command line: {', '.join(gone)}")
    print(f"Done: removed {removed} account(s). Only '{keep}' is left.")


if __name__ == "__main__":
    main()