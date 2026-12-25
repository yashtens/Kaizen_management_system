"""
i18n.py - Two-language support for the Kaizen Portal (English / Hindi).

How it works (kept deliberately simple, no extra library to install):

* Every screen text in the code is written in English and wrapped in  _("...")
* kaizen/translations/hi.json holds  "English text": "हिंदी text"
* The language for the current page is decided in pick_language() below and
  kept in  g.lang .  _("...") then looks the text up in that file.
* If a text has no Hindi line yet, the English text is shown (nothing breaks).

To add or correct a Hindi text: open kaizen/translations/hi.json in Notepad,
find the English line and change the Hindi text on the right. Save, restart
the server. Run  scripts/i18n_check.py  to list texts that still need Hindi.
"""
import json
import os

from flask import g, has_request_context

# Code -> (name shown in the menu, HTML lang attribute)
LANGUAGES = {
    "en": {"label": "English", "native": "English", "html": "en"},
    "hi": {"label": "Hindi", "native": "हिंदी", "html": "hi"},
}
DEFAULT_LANG = "en"

_DIR = os.path.join(os.path.dirname(__file__), "translations")
_CACHE = {}


def load(lang):
    """Read (once) the translation file of a language. English needs no file."""
    if lang in _CACHE:
        return _CACHE[lang]
    data = {}
    path = os.path.join(_DIR, f"{lang}.json")
    if os.path.exists(path):
        try:
            with open(path, encoding="utf-8") as f:
                raw = json.load(f)
            # keep only real translations; "" means "not translated yet"
            data = {k: v for k, v in raw.items() if isinstance(v, str) and v.strip()}
        except (ValueError, OSError):
            data = {}          # a damaged file must never stop the portal
    _CACHE[lang] = data
    return data


def reload_files():
    """Forget the cached files (used by scripts and after editing a .json)."""
    _CACHE.clear()


def is_supported(lang):
    return lang in LANGUAGES


def current_lang():
    if has_request_context():
        return g.get("lang") or DEFAULT_LANG
    return DEFAULT_LANG


def gettext(text, **kwargs):
    """
    Translate one text. Use {name} place-holders for numbers/names:
        _("Password must have at least {n} characters.", n=6)
    """
    if text is None:
        return ""
    out = load(current_lang()).get(text, text)
    if kwargs:
        try:
            out = out.format(**kwargs)
        except (KeyError, IndexError, ValueError):
            # a wrong place-holder in the Hindi file must not break the page
            try:
                out = text.format(**kwargs)
            except (KeyError, IndexError, ValueError):
                out = text
    return out


# short alias used everywhere
_ = gettext


def lang_choices():
    """[(code, 'हिंदी'), ...] for the language dropdown."""
    return [(code, info["native"]) for code, info in LANGUAGES.items()]


# ------------------------------------------------------------------ months
# Month names are translated separately because they come from dates, not text.
MONTHS_EN = ["January", "February", "March", "April", "May", "June", "July",
             "August", "September", "October", "November", "December"]
MONTHS_SHORT_EN = ["Jan", "Feb", "Mar", "Apr", "May", "Jun",
                   "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
WEEKDAYS_EN = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]


def month_name(index, short=False):
    """index 1-12 -> month name in the current language."""
    base = MONTHS_SHORT_EN if short else MONTHS_EN
    return gettext(base[index - 1])


def weekday_name(index):
    """index 0 (Monday) - 6 (Sunday) -> weekday name in the current language."""
    return gettext(WEEKDAYS_EN[index])


def js_strings():
    """
    The texts the browser scripts need, as {english: shown}. Sent to the page
    in base.html so app.js / dashboard.js can show Hindi too.
    """
    table = load(current_lang())
    return {k: table.get(k, k) for k in JS_KEYS}


# Texts used inside kaizen/static/js/*.js (scripts/i18n_check.py keeps this list honest)
JS_KEYS = [
    "Achieved: {value}%", "Approve 1 ticked kaizen?", "Approve {n} ticked kaizens?", "Approved kaizens", "Pages",
    "Approved kaizens · FY {fy}", "Avg days to approve", "Back to top",
    "Bars: kaizens and HD implemented · dashed line: target · % achieved above each month",
    "Bars: kaizens and HD implemented · target hidden because targets are set for the whole plant",
    "Cancel", "Clear all", "Collapse menu", "Cost incurred", "Cost incurred (₹)",
    "Cost incurred {value}", "Cost saved / year (₹)", "Cost saved / yr", "Department",
    "Exit TV mode", "Expand menu", "Fair", "Good", "HD applicable", "HD done", "HD implemented",
    "Hide", "Hide data", "Hide password", "Implementation date cannot be a future date.",
    "Implementer", "Implementers", "Kaizen + HD {value} of target {target}", "Kaizens", "LIVE",
    "MP Date is required when MP Worthy is Yes.", "MP-worthy", "Monthly target {value}",
    "Months: {value}", "No kaizens in same months FY {fy}", "No target set",
    "No target set for this month", "Nothing found", "Offline – retrying", "P/Q/C/D/S/M",
    "Passwords do not match", "Paused", "Pillar", "Please confirm",
    "Please correct before submitting:", "Remove filter {name}", "Remove this filter",
    "Running total from the first selected month",
    "Running total from the first selected month · target hidden (plant-wide)", "Searching…",
    "Set monthly targets in Settings", "Share", "Show", "Show password", "Strength: {label}",
    "Strong", "TV mode", "Target", "Target is plant-wide",
    "Targets are plant-wide – clear the filters to compare", "Theme", "This month ({month})",
    "Tick at least one of P/Q/C/D/S/M.", "Total: {value}", "Type at least 2 letters",
    "Updated {time}", "Updating…", "Use at least 6 characters. Longer is safer.", "View data",
    "Weak", "Write remarks so the employee knows what to fix, then press Return.",
    "Yes, continue", "new data", "return {value}×",
    "use 10+ characters with numbers and capitals", "{field} is required.", "{n} selected",
]

# Month names are built at run time in app.js (T(month)), so add them here too.
# Texts added with the kaizen sheet form (F/AFPL/QAS/48)
JS_KEYS += [
    "Type to search…", "Search", "Nothing matches “{q}”.", "Show all departments",
    "{n} name(s) in the list.", "{n} name(s) of this department shown.",
    "No more rows can be added.", "Finished date cannot be before the kaizen start date.",
    "HD implemented cannot be more than HD applicability.",
]

# Login page
JS_KEYS += ["Good morning", "Good afternoon", "Good evening", "Logging in…",
            "Hide password", "Show password"]

# Voice typing (static/js/voice.js)
JS_KEYS += [
    "Click to speak", "Click to stop", "Listening…", "Microphone stopped", "Language you will speak",
    "No microphone found. Plug in a microphone or headset and try again.",
    "Nothing was heard. Tap the microphone and speak clearly, close to the device.",
    "Stopped after a pause. Tap the microphone to speak more.",
    "The box is full. Voice typing stopped.",
    "The microphone is blocked. Allow the microphone for this site in the browser (lock icon next to the address), then try again.",
    "This browser cannot listen in the chosen language. Choose another language above.",
    "This computer does not allow the microphone for the portal yet. Please ask the admin to switch on voice typing for this computer.",
    "Voice typing needs internet. Please check the connection, or type instead.",
    "Voice typing stopped. Tap the microphone to try again.",
    "Voice typing works in Google Chrome or Microsoft Edge. Please open the portal in one of them.",
]

# Dashboard overview (treemap / donut "Other" group)
JS_KEYS += ["Other"]

# Photo preview on the kaizen form (AFPL.photoPreview in app.js)
JS_KEYS += ["New photo", "Remove photo", "This file is not a valid photo (use JPG or PNG)."]

JS_KEYS += MONTHS_EN + MONTHS_SHORT_EN

# Dashboard: plain-word explanations, gauge and bubble chart (static/js/dashboard.js)
JS_KEYS += [
    "Behind target",
    "Best month: {month} with {n} (kaizen + HD).",
    "Biggest block: {dept} – {pillar} ({n} kaizens).",
    "Biggest typical improvement: {label} ({p}).",
    "Busiest month: {month} with {n} kaizens.",
    "Departments",
    "Done",
    "Done {done} against {target} planned till now. Full-year target: {full}.",
    "Every ₹ 1 spent saves ₹ {x} a year.",
    "Full-year target",
    "Horizontal deployment: {a} of {b} applicable done ({p}).",
    "Kaizen + HD done",
    "Money saved: {saved} a year, for {spent} spent.",
    "Most common theme: {label} ({n} kaizens).",
    "Most done by {label}.",
    "Most kaizens improve {label} ({n}).",
    "No approved kaizens for these filters yet.",
    "No cost saving entered yet.",
    "No target",
    "Nothing is waiting for approval.",
    "Number",
    "On average a kaizen is approved in {n} days.",
    "On track",
    "Slightly behind",
    "So far {a} done against {t} planned.",
    "So far {a} done.",
    "Still to do",
    "Target reached in {a} of {b} months.",
    "Target till now: {done} done against {target} planned ({p}). {verdict}.",
    "Target till this month",
    "That is {p}% less than the same months last year ({n}).",
    "That is {p}% more than the same months last year ({n}).",
    "Top implementer: {label} with {n} kaizens.",
    "Total: {saved} saved a year, for {spent} spent.",
    "avg {n} days to approve",
    "no approval time yet",
    "of {n} applicable",
    "{a} approved · {w} waiting · {r} returned.",
    "{a} of {b} applicable HD done ({p}).",
    "{a} of {b} approved kaizens are MP-worthy; {c} forwarded to DM.",
    "{label} is the biggest pillar: {n} kaizens ({p}).",
    "{label} leads with {n} kaizens ({p} of all).",
    "{label} saves the most money: {money} a year from {n} kaizens.",
    "{label} saves the most: {money} a year ({p} of the total).",
    "{n} forwarded to DM",
    "{n} kaizens approved in FY {fy}.",
    "{n} kaizens are waiting for approval.",
    "{n} kaizens per person",
    "{n} people have implemented kaizens.",
    "1 person has implemented kaizens.",
    "{n} returned",
    "{n} waiting in total; {o} of them for more than 7 days.",
    "{p}% done",
    "{p}% less than the same months of FY {fy} ({n})",
    "{p}% more than the same months of FY {fy} ({n})",
]

# Dashboard: bullet-style target chart and department x pillar grid
JS_KEYS += [
    "Coloured bar: kaizens + HD done · pale bar: target · % of target above each month that has started",
    "Coming months",
    "Total",
]
