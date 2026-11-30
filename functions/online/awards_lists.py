"""
Full shortlists for album prizes, read from Wikipedia's tables (plain wikitext, one request per page):
  Polaris Music Prize            — the winner and the whole short list, every year since 2006
  Polaris Heritage Prize         — the winners by era since 2015
  Mercury Prize                  — the winner and the shortlisted nominees, every year since 1992
Each shortlisted album is a "nominated" row; the winner is a "won" row. These lists replace Wikidata's rows for the
same category (Wikidata only has the winners for these prizes).
"""
import re
import time

import requests

UA = {"User-Agent": "CrateDigging/1.0 (personal music library; Wikipedia reader)"}

SOURCES = {
    "polaris": [
        {"page": "Polaris_Music_Prize", "after": "Winners and shortlist", "category": "Polaris Music Prize", "shortlist": True},
        {"page": "Polaris_Music_Prize", "after": "Heritage Prize", "category": "Polaris Heritage Prize", "shortlist": False, "era_column": True},
    ],
    "mercury": [
        {"page": "Mercury_Prize", "after": "Winners and shortlisted nominees", "category": "Mercury Prize", "shortlist": True},
    ],
}


def _wikitext(page):
    r = requests.get("https://en.wikipedia.org/w/api.php", headers=UA, timeout=40,
                     params={"action": "parse", "page": page, "prop": "wikitext", "format": "json", "formatversion": 2})
    r.raise_for_status()
    return r.json()["parse"]["wikitext"]


def clean(s):
    """Wikitext → plain text: links, templates, refs, bold / italics."""
    s = re.sub(r"<ref[^>]*/>|<ref[^>]*>.*?</ref>", "", s or "", flags=re.S)
    s = re.sub(r"\{\{(?:nowrap|nobr|sortname)\|([^{}]*)\}\}", lambda m: m.group(1).split("|")[0] if "sortname" not in m.group(0) else " ".join(m.group(1).split("|")[:2]), s)
    s = re.sub(r"\{\{[^{}]*\}\}", "", s)
    s = re.sub(r"\[\[(?:[^\]|]*\|)?([^\]]*)\]\]", r"\1", s)
    s = re.sub(r"<br\s*/?>", " ", s)
    s = re.sub(r"<[^>]+>", "", s)
    s = s.replace("'''", "").replace("''", "").replace("&nbsp;", " ")
    return re.sub(r"\s+", " ", s).strip(" *|")


def _pair(text):
    """'Artist – Album' (en dash, em dash or hyphen; a few years write 'Artist, Album') → (artist, album)."""
    t = clean(text)
    m = re.split(r"\s+[–—-]\s+", t, maxsplit=1)
    if len(m) == 2:
        return m[0].strip(), m[1].strip()
    m = t.split(", ", 1)
    return (m[0].strip(), m[1].strip()) if len(m) == 2 else (t, "")


def _table_after(text, marker):
    m = re.search(r"^==.*?" + re.escape(marker) + r"[^\n]*==\s*$", text, re.M)   # the section heading, not a mention
    i = m.end() if m else -1
    if i < 0:
        return ""
    a = text.find("{|", i)
    b = text.find("\n|}", a)
    return text[a:b] if a >= 0 and b > a else ""


def parse(src, text):
    """→ [(category, year, result, artist, album, era)]"""
    table = _table_after(text, src["after"])
    out, year = [], None
    for row in table.split("\n|-")[1:]:
        lines = [l for l in row.strip("\n").split("\n") if l.strip()]
        if not lines:
            continue
        cells, ycell = [], None
        for l in lines:
            if l.startswith("!") and not re.match(r"^!\s*scope=\"col\"", l):
                ycell = l
            elif l.startswith("|") and not l.startswith("|+") and not l.startswith("|}"):
                cells.append(l[1:])
            elif l.lstrip().startswith("*") and cells:
                cells[-1] += "\n" + l
        if ycell is None and cells and re.search(r"\b(19|20)\d\d\b", cells[0][:120]) and not re.search(r"[–—]", clean(cells[0])):
            ycell, cells = cells[0], cells[1:]                  # Mercury: the year is an ordinary cell
        if ycell is not None:
            m = re.search(r"\b((?:19|20)\d\d)\b", clean(ycell))
            if m:
                year = int(m.group(1))
        if not year or not cells:
            continue
        # a cell may carry style attributes: 'style="…"|[[Artist]] – Album'
        cells = [c.split("|", 1)[1] if re.match(r'^\s*(?:style|align|class|rowspan|colspan)=[^|\[]*\|', c) else c for c in cells]
        winner = cells[0]
        if winner.strip():
            artist, album = _pair(winner.split("\n")[0])
            era = clean(cells[1]) if src.get("era_column") and len(cells) > 1 else ""
            if artist and album:
                out.append((src["category"], year, "won", artist, album, era))
        if src.get("shortlist") and len(cells) > 1:
            for b in re.split(r"(?:^|\n|\s)\*+", cells[1])[1:]:           # bullets, one per line or written inline
                artist, album = _pair(b)
                if artist and album:
                    out.append((src["category"], year, "nominated", artist, album, ""))
    return out


def fetch(family):
    """Read the lists for one award family into awards.db. Returns rows saved (0 when the family has no lists)."""
    if family not in SOURCES:
        return 0
    from functions.online import awards as aw
    rows, cats, pages = [], set(), {}
    for src in SOURCES[family]:
        text = pages.get(src["page"]) or pages.setdefault(src["page"], _wikitext(src["page"]))
        got = parse(src, text)
        if got:
            cats.add(src["category"])
        for cat, year, result, artist, album, era in got:
            category = f"{cat} — {era}" if era else cat
            rows.append((family, category, "", year, "album", album, artist, album, f"wp:{year}:{artist.lower()}:{album.lower()}"[:180],
                         "wikipedia", result))
        time.sleep(1)
    if not rows:
        return 0
    with aw._db() as c:
        c.execute("DELETE FROM wins WHERE family = ? AND source = 'wikipedia'", (family,))
        for cat in cats:                                         # the full list replaces Wikidata's winners-only rows
            c.execute("DELETE FROM wins WHERE family = ? AND source = 'wikidata' AND (category = ? OR category LIKE ?)",
                      (family, cat, cat + " —%"))
        c.executemany("INSERT OR REPLACE INTO wins (family, category, cat_id, year, kind, title, artist, work, winner_id, source, result) "
                      "VALUES (?,?,?,?,?,?,?,?,?,?,?)", rows)
        c.execute("INSERT OR REPLACE INTO fetched VALUES (?,?,?,?)", (family, "wikipedia", time.time(), len(rows)))
    return len(rows)
