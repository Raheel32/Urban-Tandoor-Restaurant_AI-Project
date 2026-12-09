"""
Startup check: can this app actually READ the restaurant data?

Without it, a wrong database name, a missing data load or a database user without read permission all look the same to a
visitor: the bot just says it has "nothing to show". This turns each cause into a precise message for the owner
(shown when SHOW_LOOKUPS is on) and a polite generic one for customers. Never includes credentials.
"""
import logging
import re
from dataclasses import dataclass

from pymongo.errors import OperationFailure, PyMongoError, ServerSelectionTimeoutError

log = logging.getLogger(__name__)

PUBLIC_MESSAGE = "The menu is temporarily unavailable. Please try again in a few minutes."


@dataclass
class DataCheck:
    ok: bool
    public: str = ""
    owner: str = ""


def uri_host(uri: str) -> str:
    """The cluster host from a connection string, WITHOUT the username or password."""
    if "://" not in uri:
        return "?"
    authority = re.split(r"[/?]", uri.split("://", 1)[1], maxsplit=1)[0]
    return authority.rsplit("@", 1)[-1] or "?"


def check_data(catalog, db_name: str, uri: str = "") -> DataCheck:
    host = uri_host(uri)
    where = f"database '{db_name}' on {host}"
    try:
        items, branches = len(catalog.items()), len(catalog.branches())
    except ServerSelectionTimeoutError:
        return DataCheck(False, PUBLIC_MESSAGE,
                         "Cannot reach MongoDB Atlas. In Atlas > Security > Network Access add 0.0.0.0/0 (wait until it is "
                         "Active) and check that the cluster is not paused. Then reboot the app.")
    except OperationFailure as exc:
        text = str(exc).lower()
        if exc.code == 13 or "not authorized" in text or "unauthorized" in text:
            return DataCheck(False, PUBLIC_MESSAGE,
                             f"The database user is not allowed to read {where}. In Atlas > Security > Database Access edit "
                             f"the user: add the `read` role on '{db_name}' (and `readWrite` on the collection chat_sessions).")
        if exc.code == 18 or "auth" in text:
            return DataCheck(False, PUBLIC_MESSAGE,
                             "MongoDB rejected the login (bad auth). Check the username and password inside MONGODB_URI in the "
                             "app's Secrets; special characters in the password must be URL-encoded (run check_mongo.py).")
        return DataCheck(False, PUBLIC_MESSAGE, f"MongoDB refused the request for {where}: {str(exc)[:150]}")
    except (PyMongoError, Exception) as exc:
        return DataCheck(False, PUBLIC_MESSAGE, f"Could not read {where}: {type(exc).__name__}: {str(exc)[:150]}")

    if items == 0 or branches == 0:
        return DataCheck(False, PUBLIC_MESSAGE,
                         f"Connected, but {where} has {items} menu items and {branches} branches. Either MONGODB_DB in the app's "
                         f"Secrets names a different database than the one you loaded, or the data was never loaded into this "
                         f"cluster. Run `python -m app.ingest` with the admin user against the SAME MONGODB_URI and MONGODB_DB.")
    return DataCheck(True)
