"""
🏆 Awards — music award winners (Juno, Grammy, MTV VMA, AMAs, Brits, Billboard, Polaris, Mercury …), stored locally.

Source: Wikidata (the structured data behind Wikipedia; public SPARQL API, no key). One query per award family:
every category of the award (anything that is an instance / subclass / part of it) and every song, album or artist
recorded as having received it, with the year, the work it was for and the performer. Juno categories are thin in
Wikidata, so Wikipedia's own "Juno Award for …" winner tables are read too (awards_wikipedia.py).
Stored in data/databases/awards.db; refreshed at most once a week per award (past winners don't change).

GET  /api/awards/families                   awards with counts
GET  /api/awards?family=&category=&year=&kind=&q=   winners (matched to the library)
POST /api/awards/refresh {family}           fetch again now
"""
import json
import os
import re
import sqlite3
import threading
import time

import requests
from flask import Blueprint, jsonify, request

import config

bp = Blueprint("awards", __name__)
DB_PATH = os.path.join(config.PROJECT_ROOT, "data", "databases", "awards.db")
SPARQL = "https://query.wikidata.org/sparql"
UA = {"User-Agent": "CrateDigging/1.0 (personal music library; awards module)", "Accept": "application/sparql-results+json"}
REFRESH_DAYS = 7

FAMILIES = {   # key: (name, Wikidata id, emoji)
    "juno": ("Juno Awards", "Q507057", "🍁"),
    "grammy": ("Grammy Awards", "Q41254", "🏆"),
    "vma": ("MTV Video Music Awards", "Q223703", "📺"),
    "ama": ("American Music Awards", "Q207601", "🇺🇸"),
    "brit": ("Brit Awards", "Q223313", "🇬🇧"),
    "bbma": ("Billboard Music Awards", "Q392565", "📈"),
    "polaris": ("Polaris Music Prize", "Q685954", "⭐"),
    "mercury": ("Mercury Prize", "Q501876", "☿"),
    "ccma": ("Canadian Country Music Association Awards", "Q1032080", "🤠"),
}
# Every other music award, by region (from Wikipedia's "Music award" list → Wikidata items): one awards agent each.
# awards_catalog.json: key, name, qid, region, country, major, emoji. The ones above keep their keys and emoji.
REGION = {k: "Americas" for k in FAMILIES}
REGION.update(brit="Europe", mercury="Europe")
COUNTRY = {"juno": "Canada", "polaris": "Canada", "ccma": "Canada", "grammy": "United States", "vma": "United States",
           "ama": "United States", "bbma": "United States", "brit": "United Kingdom", "mercury": "United Kingdom"}
MAJOR = set(FAMILIES)
try:
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "awards_catalog.json"), encoding="utf-8") as _fh:
        for _a in json.load(_fh):
            if _a["key"] not in FAMILIES:
                FAMILIES[_a["key"]] = (_a["name"], _a["qid"], _a["emoji"])
            REGION[_a["key"]] = _a["region"]
            COUNTRY.setdefault(_a["key"], _a.get("country") or "")
            if _a.get("major"):
                MAJOR.add(_a["key"])
except (OSError, ValueError):
    pass

KIND_OF = {  # Wikidata "instance of" → what won
    "Q7366": "song", "Q134556": "song", "Q105543609": "song", "Q2188189": "song",
    "Q482994": "album", "Q208569": "album", "Q169930": "album", "Q209939": "album", "Q222910": "album",
    "Q193977": "video", "Q5": "artist", "Q215380": "artist", "Q2088357": "artist", "Q9212979": "artist", "Q5741069": "artist",
}
_status = {"running": None, "done": [], "errors": []}
_lock = threading.Lock()


def _db():
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    c = sqlite3.connect(DB_PATH, timeout=30)
    c.row_factory = sqlite3.Row
    c.executescript("""
        CREATE TABLE IF NOT EXISTS wins (family TEXT, category TEXT, cat_id TEXT, year INTEGER, kind TEXT,
            title TEXT, artist TEXT, work TEXT, winner_id TEXT, source TEXT,
            PRIMARY KEY (family, category, year, winner_id, title));
        CREATE INDEX IF NOT EXISTS wins_fam ON wins(family, category, year);
        CREATE TABLE IF NOT EXISTS fetched (family TEXT, source TEXT, at REAL, rows INTEGER, PRIMARY KEY (family, source));
    """)
    try:                                                   # won | nominated (shortlists, nominees)
        c.execute("ALTER TABLE wins ADD COLUMN result TEXT DEFAULT 'won'")
    except sqlite3.OperationalError:
        pass
    return c


def _sparql(q):
    r = requests.get(SPARQL, params={"query": q}, headers=UA, timeout=120)
    if r.status_code == 429:
        raise RuntimeError("Wikidata is busy — try again in a minute")
    r.raise_for_status()
    return r.json()["results"]["bindings"]


def _v(b, k):
    x = b.get(k)
    return x["value"] if x else ""


def _qid(u):
    return u.rsplit("/", 1)[-1] if u else ""


def fetch_wikidata(family):
    """Winners (P166 "award received") and nominees (P1411 "nominated for") of every category of the award.
    A nominee who also won that category and year is kept once, as the winner."""
    won = _wikidata_rows(family, "P166")
    nom = _wikidata_rows(family, "P1411")
    seen = {(r[1], r[3], r[8], (r[5] or "").lower()) for r in won}
    nom = [r for r in nom if (r[1], r[3], r[8], (r[5] or "").lower()) not in seen]
    cols = "(family, category, cat_id, year, kind, title, artist, work, winner_id, source, result)"
    with _db() as c:
        c.execute("DELETE FROM wins WHERE family = ? AND source = 'wikidata'", (family,))
        c.executemany(f"INSERT OR REPLACE INTO wins {cols} VALUES (?,?,?,?,?,?,?,?,?,?,'won')", won)
        c.executemany(f"INSERT OR IGNORE INTO wins {cols} VALUES (?,?,?,?,?,?,?,?,?,?,'nominated')", nom)
        c.execute("INSERT OR REPLACE INTO fetched VALUES (?,?,?,?)", (family, "wikidata", time.time(), len(won) + len(nom)))
    return len(won) + len(nom)


def _wikidata_rows(family, prop):
    """Two small queries instead of one big one (Wikidata times out on big ones): the award's categories, then the
    winners (prop P166) or nominees (P1411) of those categories, 15 at a time."""
    name, root, _ = FAMILIES[family]
    cats = [_qid(_v(b, "cat")) for b in _sparql(f"""SELECT DISTINCT ?cat WHERE {{
        {{ ?cat (wdt:P31|wdt:P279|wdt:P361)+ wd:{root} . }} UNION {{ BIND(wd:{root} AS ?cat) }} }}""")]
    rows = []
    for i in range(0, len(cats), 15):
        vals = " ".join(f"wd:{c}" for c in cats[i:i + 15])
        q = f"""
        SELECT ?cat ?catLabel ?w ?wLabel ?date ?type ?perfLabel ?work ?workLabel ?workPerfLabel WHERE {{
          VALUES ?cat {{ {vals} }}
          ?w p:{prop} ?st . ?st ps:{prop} ?cat .
          OPTIONAL {{ ?st pq:P585 ?date . }}
          OPTIONAL {{ ?w wdt:P31 ?type . }}
          OPTIONAL {{ ?w wdt:P175 ?perf . }}
          OPTIONAL {{ ?st pq:P1686 ?work . OPTIONAL {{ ?work wdt:P175 ?workPerf . }} }}
          SERVICE wikibase:label {{ bd:serviceParam wikibase:language "en". }}
        }}"""
        for attempt in range(3):
            try:
                rows += _sparql(q)
                break
            except Exception:
                if attempt == 2:
                    raise
                time.sleep(5 * (attempt + 1))
        time.sleep(1)
    wins = {}
    for b in rows:
        wid, cat = _qid(_v(b, "w")), _v(b, "catLabel")
        year = (_v(b, "date") or "")[:4]
        key = (cat, year, wid)
        short = re.sub(r"^(?:%s) (?:for|–|-) " % "|".join(re.escape(x) for x in {name, name.rstrip("s"), re.sub(r"s$", "", name)}), "", cat, flags=re.I)
        short = re.sub(r"^(Grammy Award|Juno Award|MTV Video Music Award|American Music Award|Brit Award|Billboard Music Award) for ", "", short)
        if re.fullmatch(r"Q\d+", short or ""):
            short = name                                   # a category with no English label: the award's name
        w = wins.setdefault(key, {"category": short,
                                  "cat_id": _qid(_v(b, "cat")), "year": int(year) if year.isdigit() else None,
                                  "label": _v(b, "wLabel"), "kinds": set(), "perfs": set(), "work": "", "work_perf": "", "id": wid})
        if _v(b, "type"):
            w["kinds"].add(KIND_OF.get(_qid(_v(b, "type")), ""))
        if _v(b, "perfLabel"):
            w["perfs"].add(_v(b, "perfLabel"))
        if _v(b, "workLabel") and not re.fullmatch(r"Q\d+", _v(b, "workLabel")):
            w["work"], w["work_perf"] = _v(b, "workLabel"), _v(b, "workPerfLabel") or w["work_perf"]
    out = []
    for w in wins.values():
        kinds = w["kinds"] - {""}
        kind = "song" if "song" in kinds else "album" if "album" in kinds else "video" if "video" in kinds else "artist" if "artist" in kinds else "other"
        if re.fullmatch(r"Q\d+", w["label"] or ""):
            continue                                       # no English name
        if kind == "artist":                               # a person / band won: the work it was for, when known
            title, artist = w["work"], w["label"]
        else:
            title, artist = w["label"], ", ".join(sorted(w["perfs"])) or w["work_perf"]
        if re.fullmatch(r"Q\d+", artist or ""):
            artist = ""
        if kind == "other" and title:
            kind = "song"
        out.append((family, w["category"], w["cat_id"], w["year"], kind, title or "", artist or "", w["work"], w["id"], "wikidata"))
    # one row per win: an artist row next to the song / album row of the same category + year is the same win
    works = {}
    for r in out:
        if r[4] in ("song", "album", "video"):
            works.setdefault((r[1], r[3]), []).append(r)
    merged = []
    for r in out:
        if r[4] == "artist" and not r[5]:
            same = works.get((r[1], r[3])) or []
            if same:
                for i, w in enumerate(same):                     # give the work row its artist when it had none
                    if not w[6]:
                        same[i] = w[:6] + (r[6],) + w[7:]
                continue
        merged.append(r)
    fixed = {id(w): w for ws in works.values() for w in ws}
    out = [r if r[4] == "artist" else next((w for ws in works.values() for w in ws if w[8] == r[8] and w[1] == r[1] and w[3] == r[3]), r) for r in merged]
    return out


def name_unlabelled(log=print):
    """Winners stored with a bare Wikidata id as the artist (no English label): their name in any language."""
    with _db() as c:
        stored = sorted({r[0] for r in c.execute("SELECT artist FROM wins WHERE artist GLOB '*Q[0-9]*'")})
    ids = sorted({p for a in stored for p in re.findall(r"\bQ\d+\b", a)})
    names = {}
    for i in range(0, len(ids), 40):
        r = requests.get("https://www.wikidata.org/w/api.php", headers={"User-Agent": UA["User-Agent"]}, timeout=30,
                         params={"action": "wbgetentities", "ids": "|".join(ids[i:i + 40]), "props": "labels", "format": "json"}).json()
        for q, ent in (r.get("entities") or {}).items():
            labels = ent.get("labels") or {}
            lab = (labels.get("en") or labels.get("mul") or next(iter(labels.values()), {})).get("value")
            if lab:
                names[q] = lab
        time.sleep(1)
    fixes = [(re.sub(r"\bQ\d+\b", lambda m: names.get(m.group(0), m.group(0)), a), a) for a in stored]
    with _db() as c:
        c.executemany("UPDATE wins SET artist = ? WHERE artist = ?", [f for f in fixes if f[0] != f[1]])
    return len(names)


def refresh(family=None, force=False):
    fams = [family] if family else list(FAMILIES)
    with _lock:
        if _status["running"]:
            return False
        _status.update(running="starting", done=[], errors=[])

    def run():
        try:
            for f in fams:
                with _db() as c:
                    row = c.execute("SELECT at FROM fetched WHERE family = ? AND source = 'wikidata'", (f,)).fetchone()
                if row and not force and time.time() - row["at"] < REFRESH_DAYS * 86400:
                    continue
                _status["running"] = FAMILIES[f][0]
                try:
                    n = fetch_wikidata(f)
                    name_unlabelled()
                    try:                           # full shortlists (Polaris, Polaris Heritage, Mercury) from Wikipedia
                        from ingest.awards import awards_lists
                        n += awards_lists.fetch(f)
                    except Exception as e:
                        _status["errors"].append(f"{FAMILIES[f][0]} shortlists: {str(e)[:120]}")
                    _status["done"].append(f"{FAMILIES[f][0]}: {n}")
                except Exception as e:
                    _status["errors"].append(f"{FAMILIES[f][0]}: {str(e)[:120]}")
                time.sleep(2)                              # gentle on Wikidata / Wikipedia
        finally:
            _status["running"] = None
    threading.Thread(target=run, daemon=True, name="AwardsRefresh").start()
    return True


def export_rows():
    """The awards as published: [family, category, year, kind, title, artist, result (won | nominated)], Q-ids blanked, kinds fixed, duplicates dropped.
    Used by export_sync/publish/build_snapshot.py (the site file) and the host cron (the hosted database)."""
    with _db() as c:
        wins = [dict(r) for r in c.execute("SELECT family, category, year, kind, title, artist, COALESCE(result, 'won') AS result FROM wins "
                                           "ORDER BY result = 'won' DESC, year DESC, family, category")]
    out, seen = [], set()
    for w in wins:
        if re.fullmatch(r"Q\d+", w["artist"] or ""):
            w["artist"] = ""
        kind = w["kind"]
        if kind in ("artist", "other") and w["title"]:
            kind = "album" if re.search(r"\balbum\b", w["category"], re.I) else "song"
        key = (w["family"], w["category"], w["year"], (w["title"] or "").lower(), (w["artist"] or "").lower() if not w["title"] else "")
        if key in seen:
            continue
        seen.add(key)
        out.append([w["family"], w["category"], w["year"], kind, w["title"] or "", w["artist"] or "", w["result"]])
    out.sort(key=lambda r: (-(r[2] or 0), r[0], r[1], r[6] != "won"))
    return out


# ---------------------------------------------------------------- API
@bp.route("/api/awards/families")
def api_families():
    with _db() as c:
        cnt = {r["family"]: (r["n"], r["cats"]) for r in c.execute("SELECT family, COUNT(*) n, COUNT(DISTINCT category) cats FROM wins GROUP BY family")}
        cats = {}
        for r in c.execute("SELECT family, category, COUNT(*) n, MIN(year) y0, MAX(year) y1 FROM wins GROUP BY family, category ORDER BY family, n DESC"):
            cats.setdefault(r["family"], []).append({"name": r["category"], "count": r["n"], "from": r["y0"], "to": r["y1"]})
    with _db() as c:
        noms = {r[0]: r[1] for r in c.execute("SELECT family, COUNT(*) FROM wins WHERE result = 'nominated' GROUP BY family")}
    fams = [{"key": k, "name": v[0], "emoji": v[2], "wins": cnt.get(k, (0, 0))[0] - noms.get(k, 0), "nominations": noms.get(k, 0),
             "rows": cnt.get(k, (0, 0))[0], "region": REGION.get(k, "International"), "country": COUNTRY.get(k, ""),
             "major": k in MAJOR, "categories": cats.get(k, [])} for k, v in FAMILIES.items()]
    if not any(f["wins"] for f in fams) and not config.READ_ONLY:
        refresh()                                          # first visit: fetch everything in the background
    return jsonify({"families": fams, "status": _status})


@bp.route("/api/awards")
def api_awards():
    a = request.args
    where, args = ["1=1"], []
    for k in ("family", "category"):
        if a.get(k):
            where.append(f"{k} = ?"); args.append(a[k])
    if a.get("year"):
        where.append("year = ?"); args.append(int(a["year"]))
    if a.get("q"):
        where.append("(lower(title) LIKE ? OR lower(artist) LIKE ? OR lower(category) LIKE ?)"); args += [f"%{a['q'].lower()}%"] * 3
    with _db() as c:
        raw = [dict(r) for r in c.execute(f"SELECT * FROM wins WHERE {' AND '.join(where)} ORDER BY year DESC, category, COALESCE(result, 'won') = 'won' DESC LIMIT 20000", args)]
    rows, seen = [], set()
    for r in raw:                                          # an artist who won "for" a work: the work is the winner
        if re.fullmatch(r"Q\d+", r["artist"] or ""):        # a Wikidata item with no English name
            r["artist"] = ""
        if r["kind"] in ("artist", "other") and r["title"]:
            r["kind"] = "album" if re.search(r"\balbum\b", r["category"], re.I) else "video" if re.search(r"\bvideo\b", r["category"], re.I) else "song"
        k = (r["category"], r["year"], _k(r["title"]) or _k(r["artist"]), _k(r["artist"]) if not r["title"] else "")
        if k in seen:
            continue
        seen.add(k)
        rows.append(r)
    for r in rows:
        r["result"] = r.get("result") or "won"
    if a.get("kind"):
        rows = [r for r in rows if r["kind"] == a["kind"]]
    if a.get("result"):
        rows = [r for r in rows if r["result"] == a["result"]]
    rows = rows[:5000]
    songs = [r for r in rows if r["kind"] in ("song", "video") and r["title"] and r["artist"]]
    from ingest.charts import world_charts as wc# same library matching as the charts
    wc._match(songs)
    return jsonify({"wins": rows, "total": len(rows)})


def _k(x):
    return re.sub(r"[^\w]+", "", (x or "").lower())


def awards_for(artist, title):
    """Every award a song (or the album it is on, by title) won — for decorating it."""
    main = re.split(r",| & | feat\.? | ft\.? | and ", artist or "", flags=re.I)[0]
    with _db() as c:
        rows = [dict(r) for r in c.execute("SELECT family, category, year, kind, title, artist, COALESCE(result, 'won') AS result FROM wins WHERE title <> ''")]
    tk, ak = _k(title), _k(main)
    def same_artist(x):
        x = _k(re.split(r",| & | feat\.? | ft\.? | and ", x or "", flags=re.I)[0])
        return bool(ak and x and (ak in x or x in ak))
    return [dict(r, award=FAMILIES[r["family"]][0], emoji=FAMILIES[r["family"]][2]) for r in rows
            if _k(r["title"]) == tk and same_artist(r["artist"])]


@bp.route("/api/awards/index")
def api_index():
    """Compact index of award-winning songs for the page: {"titlekey": [["artistkey", "🏆 2024 Grammy · Record of the Year"], …]}."""
    with _db() as c:
        rows = c.execute("SELECT family, category, year, title, artist, COALESCE(result, 'won') FROM wins WHERE title <> '' AND artist <> ''").fetchall()
    idx = {}
    for f, cat, y, t, a, res in rows:
        main = re.split(r",| & | feat\.? | ft\.? | and ", a, flags=re.I)[0]
        won = res == "won"
        idx.setdefault(_k(t), []).append([_k(main), f"{FAMILIES[f][2] if won else '🎗'} {y or ''} {FAMILIES[f][0]} · {cat}{'' if won else ' (nominated)'}".strip(), 1 if won else 0])
    resp = jsonify(idx)
    resp.headers["Cache-Control"] = "max-age=600"
    return resp


@bp.route("/api/awards/artists")
def api_artist_index():
    """Every artist with awards: {"artistkey": [wins, nominations]} — for the 🏆 / 🎗 badge beside artist names."""
    with _db() as c:
        rows = c.execute("SELECT artist, COALESCE(result, 'won') FROM wins WHERE artist <> ''").fetchall()
    idx = {}
    for a, res in rows:
        for part in re.split(r",| & | feat\.? | ft\.? | and | with | x ", a, flags=re.I):
            k = _k(part)
            if len(k) < 2:
                continue
            x = idx.setdefault(k, [0, 0])
            x[0 if res == "won" else 1] += 1
    resp = jsonify(idx)
    resp.headers["Cache-Control"] = "max-age=600"
    return resp


@bp.route("/api/awards/artist")
def api_artist_awards():
    """One artist's awards and nominations (for the artist card)."""
    ak = _k(_main_artist(request.args.get("artist", "")))
    if not ak:
        return jsonify({"won": [], "nominated": []})
    with _db() as c:
        rows = [dict(r) for r in c.execute("SELECT family, category, year, kind, title, artist, COALESCE(result, 'won') AS result FROM wins WHERE artist <> '' ORDER BY year DESC")]
    out, seen = {"won": [], "nominated": []}, set()
    for r in rows:
        parts = [_k(p) for p in re.split(r",| & | feat\.? | ft\.? | and | with | x ", r["artist"], flags=re.I)]
        if ak not in parts:
            continue
        key = (r["family"], r["category"], r["year"], _k(r["title"]))
        if key in seen:
            continue
        seen.add(key)
        f = FAMILIES.get(r["family"], (r["family"], "", "🏆"))
        out["won" if r["result"] == "won" else "nominated"].append(dict(r, award=f[0], emoji=f[2], region=REGION.get(r["family"], "")))
    return jsonify(out)


def _main_artist(a):
    return re.split(r",| & | feat\.? | ft\.? | and | with ", a or "", flags=re.I)[0].strip()


@bp.route("/api/awards/overlap")
def api_overlap():
    """Venn by artist: which artists won which awards (or categories).
    sets = comma list of families (or "family:category" items when by=category); year_from/year_to; kind; q (category).
    all=1: every award counts (no 1–4 cap), every artist comes back — the ✳️ Awards Crossover scatter."""
    a = request.args
    by = a.get("by", "family")
    sets = [x for x in (a.get("sets") or "").split(",") if x]
    where, args = ["artist <> ''", "COALESCE(result, 'won') = 'won'"], []        # the Venn counts wins
    if a.get("year_from"):
        where.append("year >= ?"); args.append(int(a["year_from"]))
    if a.get("year_to"):
        where.append("year <= ?"); args.append(int(a["year_to"]))
    if a.get("q"):
        where.append("lower(category) LIKE ?"); args.append(f"%{a['q'].lower()}%")
    if by == "category" and a.get("family"):
        where.append("family = ?"); args.append(a["family"])
    with _db() as c:
        rows = [dict(r) for r in c.execute(f"SELECT family, category, year, kind, title, artist FROM wins WHERE {' AND '.join(where)}", args)]
    if a.get("kind"):
        want = a["kind"]
        rows = [r for r in rows if (("album" in r["category"].lower()) if want == "album" else ("album" not in r["category"].lower()))]
    gkey = (lambda r: r["family"]) if by == "family" else (lambda r: r["category"])
    glabel = (lambda k: FAMILIES[k][0]) if by == "family" else (lambda k: k)
    counts = {}
    for r in rows:
        counts[gkey(r)] = counts.get(gkey(r), 0) + 1
    groups = sorted(({"key": k, "label": glabel(k), "wins": n, "region": REGION.get(k, "International") if by == "family" else "",
                      "country": COUNTRY.get(k, "") if by == "family" else ""} for k, n in counts.items()), key=lambda g: -g["wins"])
    all_sets = a.get("all") == "1"
    chosen = [g["key"] for g in groups] if all_sets else [s for s in sets if s in counts][:4] or [g["key"] for g in groups[:3]]
    artists = {}
    for r in rows:
        name = _main_artist(r["artist"])
        k = _k(name)
        if not k:
            continue
        x = artists.setdefault(k, {"key": k, "artist": name, "groups": set(), "wins": []})
        x["groups"].add(gkey(r))
        x["wins"].append({"award": FAMILIES[r["family"]][0], "emoji": FAMILIES[r["family"]][2], "category": r["category"], "year": r["year"], "title": r["title"]})
    try:                                                   # do you have songs by them?
        from visualize import library_view as lv
        tracks, _ = lv.get_tracks()
        have = {_k(_main_artist(x)) for x in tracks["Artist"].astype(str).unique()}
    except Exception:
        have = set()
    out = []
    for x in artists.values():
        mask = 1 if all_sets else sum(1 << i for i, g in enumerate(chosen) if g in x["groups"])
        if not mask:
            continue
        x["wins"].sort(key=lambda w: -(w["year"] or 0))
        out.append({"key": x["key"], "artist": x["artist"], "mask": mask, "n_wins": len(x["wins"]), "in_library": x["key"] in have,
                    "wins": x["wins"][:30], "groups": sorted(x["groups"])})
    out.sort(key=lambda x: (-bin(x["mask"]).count("1"), -x["n_wins"], x["artist"]))
    years = [r["year"] for r in rows if r["year"]]
    return jsonify({"by": by, "groups": groups, "sets": [{"key": k, "label": glabel(k)} for k in chosen], "artists": out,
                    "years": [min(years), max(years)] if years else None})


@bp.route("/api/awards/refresh", methods=["POST"])
def api_refresh():
    f = (request.get_json(silent=True) or {}).get("family")
    return jsonify({"started": refresh(f if f in FAMILIES else None, force=True), "status": _status})
