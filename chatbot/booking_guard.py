"""
BOOKING GUARD: the AI may only book what the guest actually SAID.

A real chat showed the problem: the guest said only "Gulshan Iqbal" and the AI answered with "a table for 2 guests on
Sunday at 20:00, shall I book it?" - it made up the number of guests, the day and the time. The booking rules told it to
ask, but a rule in a prompt is a request, not a guarantee. This check is the guarantee: before check_tables or
review_booking runs, the date, the time, the number of guests (and a chosen table length) must be traceable to the
guest's own recent messages. If one is not, the tool refuses and tells the AI which question to ask.

It understands English and Roman Urdu: numbers as digits or words ("4", "four", "chaar"), hours ("8 baje", "8pm", "20:00"),
days ("aaj", "kal", "tomorrow", "Monday", "peer", "14 December"), and lengths ("90 min", "dedh ghanta", "2 hours"),
also in Urdu script ("کل رات آٹھ بجے", "چار لوگ", "ڈیڑھ گھنٹہ") and with Urdu digits (۸ بجے).
It errs on the side of asking: a guest who has not said it is asked, which costs one message, never a wrong booking.
"""
import re
from datetime import date as Date, datetime

# Number words. Words that ALSO mean something else ("do" = do/give, "ek table", "no", "sat", "bara" = big) are left out
# of the general list: a false "yes, they said it" would let a guess through.
NUMBER_WORDS = {
    1: ["one"],
    2: ["two"],
    3: ["three", "teen", "tin"],
    4: ["four", "char", "chaar"],
    5: ["five", "paanch", "panch", "panj"],
    6: ["six", "chhe", "chay", "chhay"],
    7: ["seven", "saat"],
    8: ["eight", "aath", "aat"],
    9: ["nine", "nau"],
    10: ["ten", "das", "dus"],
    11: ["eleven", "gyarah", "giyarah", "gyara"],
    12: ["twelve", "barah"],
}
PARTY_WORDS = {                     # only in the "how many guests" sense
    1: ["akela", "akeli", "alone", "just me", "only me", "sirf main", "ek banda", "ek bandi"],
    2: ["do log", "do logon", "do bande", "do afrad", "couple", "hum dono", "both of us", "me and my wife",
        "me and my husband", "do jane"],
}
TIME_WORDS = {1: ["ek"], 2: ["do"]}  # "ek baje", "do baje" (only used next to an hour word, see said_time)

# The same words in Urdu script (docs/URDU.md). "ایک" and "دو" also mean "a" and "give", so like "ek" / "do" they count
# only as "how many guests" or next to "بجے" / an hour word.
NUMBER_WORDS_UR = {3: ["تین"], 4: ["چار"], 5: ["پانچ"], 6: ["چھ", "چھے"], 7: ["سات"], 8: ["آٹھ"], 9: ["نو"],
                   10: ["دس"], 11: ["گیارہ"], 12: ["بارہ"]}
PARTY_WORDS_UR = {1: ["اکیلا", "اکیلی", "صرف میں"], 2: ["دو لوگ", "دو لوگوں", "دو افراد", "دو بندے", "ہم دونوں"]}
TIME_WORDS_UR = {1: ["ایک"], 2: ["دو"]}
WEEKDAYS_UR = [["پیر", "سوموار"], ["منگل"], ["بدھ"], ["جمعرات"], ["جمعہ", "جمعے"], ["ہفتہ", "ہفتے"], ["اتوار"]]
TODAY_WORDS_UR = ["آج", "ابھی", "آج رات", "آج شام"]
TOMORROW_WORDS_UR = ["کل"]
DAY_AFTER_WORDS_UR = ["پرسوں"]
HOUR_WORDS_UR = ["گھنٹہ", "گھنٹے", "گھنٹا"]
OCLOCK_UR = "بجے"
URDU_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")
WEEKDAYS = [  # Monday = 0
    ["monday", "mon", "peer", "pir", "somwar", "somvar"],
    ["tuesday", "tue", "tues", "mangal", "mangalwar"],
    ["wednesday", "wed", "budh", "budhwar"],
    ["thursday", "thu", "thurs", "jumeraat", "jumerat", "jumairat"],
    ["friday", "fri", "juma", "jumma", "jummah"],
    ["saturday", "sat", "hafta", "hafte", "haftay", "sanichar"],
    ["sunday", "sun", "itwar", "itwaar", "itvaar", "itwar"],
]
MONTHS = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]
TODAY_WORDS = ["today", "tonight", "aaj", "aj", "abhi", "this evening", "is shaam", "aaj raat", "aaj shaam"] + TODAY_WORDS_UR
TOMORROW_WORDS = ["tomorrow", "tmrw", "tmr", "kal", "kl"] + TOMORROW_WORDS_UR
DAY_AFTER_WORDS = ["day after tomorrow", "parson", "parso", "parsoon"] + DAY_AFTER_WORDS_UR
HOUR_WORDS = ["hour", "hours", "hr", "hrs", "ghanta", "ghante", "ghantay", "gante"] + HOUR_WORDS_UR
for _n, _w in NUMBER_WORDS_UR.items():
    NUMBER_WORDS.setdefault(_n, []).extend(_w)
for _n, _w in PARTY_WORDS_UR.items():
    PARTY_WORDS.setdefault(_n, []).extend(_w)
for _n, _w in TIME_WORDS_UR.items():
    TIME_WORDS.setdefault(_n, []).extend(_w)
for _i, _w in enumerate(WEEKDAYS_UR):
    WEEKDAYS[_i] = WEEKDAYS[_i] + _w


def _words(text: str) -> str:
    """Lower case, Urdu digits as 0-9, and only letters (English or Urdu), digits, ':' and '.' kept."""
    plain = re.sub(r"[\u060c\u061b\u061f\u06d4]", " ", (text or "").lower().translate(URDU_DIGITS))   # ، ؛ ؟ ۔
    return " " + re.sub(r"[^a-z0-9:.\u0600-\u06ff]+", " ", plain) + " "


def _has_word(text: str, word: str) -> bool:
    return f" {word} " in text


def _has_number(text: str, n: int) -> bool:
    """`n` as digits (alone, or as in 8pm / 8:30 / 14th) or as a word."""
    if re.search(rf"(?<![0-9]){n}(?![0-9])", text) or (n < 10 and re.search(rf"(?<![0-9])0{n}(?![0-9])", text)):
        return True                                     # "6" or "06" (as in 06:30)
    return any(_has_word(text, w) for w in NUMBER_WORDS.get(n, []))


def said_party(text: str, party: int) -> bool:
    t = _words(text)
    party = int(party)
    return _has_number(t, party) or any(f" {w} " in t for w in PARTY_WORDS.get(party, []))


def said_time(text: str, hhmm: str) -> bool:
    """The guest named this hour (20:00 <- "8", "8pm", "8 baje", "aath baje", "20:00")."""
    t = _words(text)
    hour = int(str(hhmm).split(":")[0])
    candidates = {hour, hour - 12 if hour > 12 else hour, 12 if hour in (0, 12) else hour}
    if any(_has_number(t, h) for h in candidates if h > 0):
        return True
    if any(f" {w} {o} " in t for o in ("baje", "bje", OCLOCK_UR) for h in candidates for w in TIME_WORDS.get(h, [])):
        return True
    return (hour == 0 and _has_word(t, "midnight")) or (hour == 12 and _has_word(t, "noon"))


def said_date(text: str, day: str, today: Date) -> bool:
    """The guest named this day: today / tomorrow / day after, a weekday, or the day of the month."""
    t = _words(text)
    d = Date.fromisoformat(str(day))
    offset = (d - today).days
    if offset == 0 and any(_has_word(t, w) or w in t for w in TODAY_WORDS):
        return True
    if offset == 1 and any(_has_word(t, w) for w in TOMORROW_WORDS):
        return True
    if offset == 2 and any(w in t for w in DAY_AFTER_WORDS):
        return True
    if any(_has_word(t, w) for w in WEEKDAYS[d.weekday()]):
        return True
    if re.search(rf"(?<![0-9:]){d.day}(st|nd|rd|th)?(?![0-9:])", t) and (
            any(m in t for m in MONTHS) or re.search(rf"(?<![0-9]){d.day}(st|nd|rd|th)", t)
            or re.search(rf"(?<![0-9]){d.day}[ /.-]+{d.month}(?![0-9])", t)):
        return True
    return d.isoformat() in (text or "") or d.strftime("%d/%m") in (text or "") or f"{d.day}/{d.month}" in (text or "")


def said_stay(text: str, minutes: int) -> bool:
    """60 <- "60 min", "1 hour", "ek ghanta"; 90 <- "90", "dedh ghanta", "1.5 hours"; 120 <- "2 hours", "do ghante"."""
    t = _words(text)
    if _has_number(t, int(minutes)):
        return True
    has_hours = any(_has_word(t, w) for w in HOUR_WORDS)
    if minutes == 60 and any(f" {w} {h} " in t for w in ("ek", "one", "1", "ایک") for h in HOUR_WORDS):
        return True
    if minutes == 120 and any(f" {w} {h} " in t for w in ("do", "two", "2", "دو") for h in HOUR_WORDS):
        return True
    if minutes == 90:
        return "dedh" in t or "ڈیڑھ" in t or ("1.5" in t and has_hours) or ("one and a half" in t)
    if minutes % 60 == 0 and has_hours:
        return _has_number(t, minutes // 60)
    return False


ASK = {
    "date": "which day they want the table (today, tomorrow, or a date)",
    "time": "what time they want the table",
    "party_size": "how many guests",
    "stay_minutes": "how long they want the table (60, 90 or 120 minutes) - or leave stay_minutes empty for the usual length",
}


def unsaid(guest_said: str, *, date=None, time=None, party_size=None, stay_minutes=None, now: datetime) -> list:
    """The booking details the guest has NOT said (field names). Empty list = everything is backed by their words."""
    missing = []
    try:
        if date and not said_date(guest_said, date, now.date()):
            missing.append("date")
    except ValueError:
        pass                                            # a bad date is reported by the booking rules themselves
    if time and not said_time(guest_said, time):
        missing.append("time")
    if party_size and not said_party(guest_said, party_size):
        missing.append("party_size")
    if stay_minutes and not said_stay(guest_said, stay_minutes):
        missing.append("stay_minutes")
    return missing


def refusal(missing: list) -> dict:
    asks = "; ".join(ASK[m] for m in missing)
    return {"error": f"The guest has not told you this yet: {', '.join(missing)}. Do not guess. Ask them ({asks}), one "
                     "question at a time, then call this tool again with their answer.",
            "missing": missing}

