import os, sys
for _d in [
    os.path.dirname(os.path.abspath(__file__)),
    os.path.dirname(os.path.realpath(__file__)),
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.realpath(__file__)))),
    "/home/anthony/Music/CrateDigging.Like.audio"
]:
    if os.path.exists(os.path.join(_d, "config.py")) and _d not in sys.path:
        sys.path.insert(0, _d)
import config
"""The Audible library as one more collection.

Sources, merged by title + first author:
  audible_seed.tsv        pages 1-5 copied from audible.com/library on 2026-11-28
  audible_library.json    anything imported later by pasting a library page (POST /api/audible/import)
"""
import json
import os
import re

APP_DIR = config.PROJECT_ROOT
SEED = os.path.join(os.path.dirname(os.path.abspath(__file__)), "audible_seed.tsv")   # next to this module
STORE = os.path.join(APP_DIR, "audible_library.json")

HONORIFICS = r"\b(ph\.?\s?d\.?|m\.?d\.?|dr\.?|prof\.?|rabbi|ma|lcsw|pmp|jr\.?|iii)\b"


def norm(s):
    s = str(s or "").lower()
    s = re.sub(r"^(the|a|an)\s+", "", s)
    return re.sub(r"[^a-z0-9]+", "", s)


def person_key(name):
    """'Greene, Robert' / 'Robert Greene' / 'Dr. Robert Greene PhD' -> 'greenerobert' (sorted words)."""
    n = str(name or "").lower()
    n = re.sub(r"\s*[—-]\s*(introduction|foreword|editor|translator).*$", "", n)
    n = re.sub(HONORIFICS, " ", n)
    if "," in n:
        last, first = n.split(",", 1)
        n = first + " " + last
    words = sorted(w for w in re.split(r"[^a-z]+", n) if len(w) > 1)
    return "".join(words)


def _status(time_s, flags):
    t = (time_s or "").strip()
    if "podcast" in flags:
        return "Podcast", ""
    if not t:
        return "Other", ""
    if t == "Finished":
        return "Finished", ""
    if t.endswith("left") or t.startswith("<"):
        return "In progress", t.replace(" left", "")
    return "Not started", t


def _minutes(s):
    if not s:
        return None
    if s.startswith("<"):
        return 0
    h = re.search(r"(\d+)h", s)
    m = re.search(r"(\d+)m", s)
    return (int(h.group(1)) * 60 if h else 0) + (int(m.group(1)) if m else 0)


def _record(title, subtitle, authors, narrators, series, time_s, flags, source):
    flags = [f.strip() for f in (flags or "").split(",") if f.strip()] if isinstance(flags, str) else list(flags or [])
    status, left = _status(time_s, flags)
    authors_l = [a.strip() for a in re.split(r",\s*(?![^()]*\))", authors or "") if a.strip()]
    main_authors = [a for a in authors_l if not re.search(r"[—-]\s*(introduction|foreword|editor|translator)|great courses", a, re.I)] or authors_l
    return {
        "Title": title.strip(),
        "Subtitle": (subtitle or "").strip(),
        "Author": main_authors[0] if main_authors else "",
        "Authors": ", ".join(authors_l),
        "Narrators": (narrators or "").strip(),
        "Series": (series or "").strip(),
        "Status": status,
        "Length": time_s if status == "Not started" else "",
        "Time Left": left if status == "In progress" else "",
        "Minutes": _minutes(time_s) if status == "Not started" else _minutes(left) if status == "In progress" else None,
        "Availability": "Unavailable" if "unavailable" in flags else "Plus Catalog" if "plus" in flags else "In library",
        "PDF": "pdf" in flags,
        "Reviewed": "reviewed" in flags,
        "Category": "Podcast" if "podcast" in flags else "Audible",
        "source": source,
    }


def parse_page(text):
    """Parse text copied from an audible.com library page (Ctrl+A, Ctrl+C)."""
    lines = [l.strip() for l in text.splitlines()]
    out = []
    i = 0
    while i < len(lines):
        if not lines[i].startswith("By: "):
            i += 1
            continue
        full = lines[i - 1] if i else ""
        title, _, subtitle = full.partition(": ")
        # titles that themselves contain ': ' -- the header line above ("<title> By <author>") tells us the title
        header = lines[i - 2] if i >= 2 else ""
        m = re.match(r"^(.*) By .+$", header)
        if m and full.startswith(m.group(1)):
            title = m.group(1)
            subtitle = full[len(title):].lstrip(": ").strip()
        authors = lines[i][4:]
        narr = series = time_s = ""
        flags = []
        j = i + 1
        while j < len(lines) and j < i + 40:
            l = lines[j]
            if l.startswith("By: ") or (j + 2 < len(lines) and lines[j + 2].startswith("By: ")):
                break
            if l.startswith("Narrated by: "):
                narr = l[13:]
            elif l.startswith("Series: "):
                series = re.sub(r"\s+,", ",", l[8:])
            elif "Edit review" in l:
                flags.append("reviewed")
            elif re.fullmatch(r"Finished|<1 min|(\d+h)?\s?(\d+m)?( left)?", l) and l and not time_s:
                time_s = l
            elif l == "Unavailable":
                flags.append("unavailable")
            elif l == "View PDF":
                flags.append("pdf")
            elif l == "Remove" and "unavailable" not in flags:
                flags.append("plus")
            elif l in ("Download", "Mark as finished", "Mark as Unfinished"):
                pass
            j += 1
        if not narr and not time_s and "interactive rating" not in " ".join(lines[i:j]):
            flags.append("podcast" if "podcast" in (title + full).lower() or authors == "CBC" else "other")
        if "plus" in flags and any(l == "Download" for l in lines[i:j]):
            flags.remove("plus")
        out.append(_record(title, subtitle, authors, narr, series, time_s, flags, "import"))
        i = j
    return out


def _key(r):
    return norm(r["Title"]) + "::" + person_key(r["Author"])


def load():
    recs = {}
    if os.path.exists(SEED):
        with open(SEED, encoding="utf-8") as fh:
            for line in fh:
                if line.startswith("#") or not line.strip():
                    continue
                p = line.rstrip("\n").split("|")
                if len(p) != 7:
                    continue
                r = _record(*p, source="seed")
                recs[_key(r)] = r
    if os.path.exists(STORE):
        try:
            with open(STORE, encoding="utf-8") as fh:
                for r in json.load(fh):
                    recs[_key(r)] = r  # newer import wins
        except Exception:
            pass
    return list(recs.values())


def import_text(text):
    found = parse_page(text)
    existing = []
    if os.path.exists(STORE):
        with open(STORE, encoding="utf-8") as fh:
            existing = json.load(fh)
    known = {_key(r) for r in load()}
    merged = {_key(r): r for r in existing}
    for r in found:
        merged[_key(r)] = r
    tmp = STORE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(list(merged.values()), fh, indent=1, ensure_ascii=False)
    os.replace(tmp, STORE)
    return {"parsed": len(found), "new": sum(1 for r in found if _key(r) not in known),
            "updated": sum(1 for r in found if _key(r) in known)}
