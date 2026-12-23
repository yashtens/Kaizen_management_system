r"""
i18n_check.py - List the screen texts that still have no Hindi.

Run (from the project folder):
    venv\Scripts\python scripts\i18n_check.py

It reads every _("...") in the Python code, every {{ _('...') }} in the
templates and the JS_KEYS list, compares them with kaizen/translations/hi.json
and prints what is missing. Add  --write  to add the missing lines to the file
with an empty Hindi value, ready for someone to fill in.
"""
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from kaizen.i18n import JS_KEYS                      # noqa: E402

HI_FILE = os.path.join(ROOT, "kaizen", "translations", "hi.json")

# One string, in single or double quotes
STR = r'''(?:"(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*')'''
# _( "text" )  - including Python's way of writing a long text as "part 1" "part 2"
CALL_RE = re.compile(r"_\(\s*(" + STR + r"(?:\s*" + STR + r")*)")
# AFPL.t('text') / T('text') in the browser scripts
T_JS_RE = re.compile(r"\b(?:AFPL\.t|T)\(\s*(" + STR + r"(?:\s*" + STR + r")*)")
PIECE = re.compile(STR)


def unquote(s):
    """'"a" "b"' -> 'ab'  (Python/JS join quoted pieces that sit next to each other)."""
    out = ""
    for piece in PIECE.findall(s):
        out += piece[1:-1].replace("\\'", "'").replace('\\"', '"').replace("\\n", "\n")
    return out


def strip_comments(text, name):
    """Remove comments and docstrings, so examples written in them are not counted."""
    if name.endswith(".py"):
        text = re.sub(r'"""(?:[^"]|"(?!""))*"""', "", text)
        text = re.sub(r"'''(?:[^']|'(?!''))*'''", "", text)
        text = re.sub(r"(?m)^\s*#.*$", "", text)
    elif name.endswith(".js"):
        text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
        text = re.sub(r"(?m)^\s*//.*$", "", text)
    elif name.endswith(".html"):
        text = re.sub(r"\{#.*?#\}", "", text, flags=re.S)
    return text


def scan(folder, suffixes, pattern):
    found = set()
    for base, _dirs, files in os.walk(folder):
        if "venv" in base or "__pycache__" in base or "vendor" in base:
            continue
        for name in files:
            if not name.endswith(suffixes):
                continue
            path = os.path.join(base, name)
            with open(path, encoding="utf-8") as f:
                text = strip_comments(f.read(), name)
            for m in pattern.finditer(text):
                found.add(unquote(m.group(1)))
    return found


def main():
    app = os.path.join(ROOT, "kaizen")
    texts = set()
    texts |= scan(app, (".py",), CALL_RE)
    texts |= scan(app, (".html",), CALL_RE)
    texts |= scan(os.path.join(app, "static", "js"), (".js",), T_JS_RE)
    texts |= scan(os.path.join(app, "templates"), (".html",), T_JS_RE)
    texts |= set(JS_KEYS)

    with open(HI_FILE, encoding="utf-8") as f:
        hi = json.load(f)

    missing = sorted(t for t in texts if not hi.get(t, "").strip())
    unused = sorted(k for k in hi if k not in texts)

    print(f"Screen texts found : {len(texts)}")
    print(f"Hindi lines in file: {len(hi)}")
    print(f"Still in English   : {len(missing)}")
    for t in missing:
        print("   -", t)
    if unused:
        print(f"\nIn hi.json but not used anywhere ({len(unused)}) - safe to keep:")
        for t in unused[:40]:
            print("   -", t)
        if len(unused) > 40:
            print(f"   ... and {len(unused) - 40} more")

    if "--write" in sys.argv and missing:
        for t in missing:
            hi.setdefault(t, "")
        with open(HI_FILE, "w", encoding="utf-8") as f:
            json.dump(dict(sorted(hi.items())), f, ensure_ascii=False, indent=2)
            f.write("\n")
        print(f"\n{len(missing)} empty lines added to {HI_FILE} - fill in the Hindi text.")


if __name__ == "__main__":
    main()
