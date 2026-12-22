"""
Compare your .env with .env.example, and add the settings that are missing.

    python check_env.py          only LOOK: shows what is missing or empty. Changes nothing.
    python check_env.py --fix    ADD the missing settings to the end of .env, with the values from .env.example

Safe by design:
  * a line you already have is never changed or removed; --fix only adds lines at the end;
  * the values in your .env are never shown on the screen, so your passwords and keys stay private;
  * a secret (database address, API key) is never filled in with the example text: you are told to type it yourself.
"""
import sys
from pathlib import Path

FOLDER = Path(__file__).resolve().parent
ENV, EXAMPLE = FOLDER / ".env", FOLDER / ".env.example"
PLACEHOLDERS = ("your-key-here", "USERNAME:PASSWORD", "xxxxx")       # example text that is not a real value


def read(path: Path) -> tuple[dict, list]:
    """The settings in a file as {name: value}, and the names that are written more than once."""
    found, twice = {}, []
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:      # empty lines and comments
            continue
        name, value = line.split("=", 1)
        name = name.removeprefix("export ").strip()
        if name in found and name not in twice:
            twice.append(name)
        found[name] = value.strip().strip("\"'")
    return found, twice


def is_placeholder(value: str) -> bool:
    return any(p in value for p in PLACEHOLDERS)


def show(title: str, rows: list) -> None:
    if rows:
        print(f"\n{title} ({len(rows)})")
        for row in rows:
            print("   ", row)


def main() -> None:
    for path in (EXAMPLE, ENV):
        if not path.exists():
            sys.exit(f"{path.name} was not found in {FOLDER}. Put check_env.py in the project folder, next to .env.")
    example, _ = read(EXAMPLE)
    mine, twice = read(ENV)

    missing = {n: v for n, v in example.items() if n not in mine}
    to_type = [n for n, v in missing.items() if is_placeholder(v)] + [n for n, v in mine.items() if is_placeholder(v)]
    can_add = {n: v for n, v in missing.items() if not is_placeholder(v)}
    empty = [f"{n}   (example: {example[n]})" for n, v in mine.items()
             if not v and example.get(n) and not is_placeholder(example[n])]
    no_secret = [n for n, v in mine.items() if not v and is_placeholder(example.get(n, ""))]

    print(f".env.example has {len(example)} settings, your .env has {len(mine)}.")
    show("MISSING in your .env (--fix adds these)", [f"{n}={v}" for n, v in can_add.items()])
    show("YOU MUST TYPE these yourself in .env (secrets)", to_type + no_secret)
    show("EMPTY in your .env, but the example has a value (check these yourself)", empty)
    show("WRITTEN TWICE in your .env (the last one is used)", twice)
    show("ONLY in your .env (fine: your own or optional settings)", [n for n in mine if n not in example])

    if not can_add:
        print("\nNothing to add.")
    elif "--fix" in sys.argv[1:]:
        old = ENV.read_bytes()
        new = b"\n" if old and not old.endswith(b"\n") else b""      # the last line may have no line end
        new += ("\n# added by check_env.py\n" + "".join(f"{n}={v}\n" for n, v in can_add.items())).encode("utf-8")
        with ENV.open("ab") as f:                                    # "ab" = add to the end, never overwrite
            f.write(new)
        print(f"\nDone: {len(can_add)} settings added to the end of .env. Restart the API and the staff app.")
    else:
        print("\nNothing was changed. To add the missing settings:  python check_env.py --fix")


if __name__ == "__main__":
    main()
