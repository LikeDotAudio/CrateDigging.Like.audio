"""
World Charts: top charts for every region, stored locally (SQLite) so they load instantly and work offline.

Sources (all public, no API keys):
  * Apple Music "Top Songs" per country      rss.marketingtools.apple.com  (one chart per storefront)
  * Deezer worldwide top tracks               api.deezer.com/chart/0/tracks
  * YouTube Music charts per country          music.youtube.com charts page (ytmusic_charts.py)
  * Billboard Hot 100 weekly (US)             github.com/mhollingshead/billboard-hot-100  (static JSON archive, 1958 →)
  * "#1 of each year" — computed from that weekly archive: the song with the most weeks at #1 in each year.
    (This is NOT Billboard's official year-end formula; it is derived from the weekly charts.)

Each entry is matched against the library so the page can offer Play (you have it) or Add to cart.
Later these entries can decorate MusicBrainz recordings (chart peaks per region).
"""
import json
import os
import re
import sqlite3
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import requests
from flask import Blueprint, jsonify, request

import config
from process.dates import to_iso_date

bp = Blueprint("world_charts", __name__)
DB_PATH = os.path.join(config.PROJECT_ROOT, "data", "databases", "charts.db")
UA = {"User-Agent": "CrateDigging-Charts/1.0"}
HOT100 = "https://raw.githubusercontent.com/mhollingshead/billboard-hot-100/main"

# Apple Music storefronts (ISO country codes) — every region with an Apple Music chart
APPLE_COUNTRIES = {
    "us": "United States", "ca": "Canada", "mx": "Mexico", "br": "Brazil", "ar": "Argentina", "cl": "Chile", "co": "Colombia",
    "pe": "Peru", "ec": "Ecuador", "ve": "Venezuela", "uy": "Uruguay", "py": "Paraguay", "bo": "Bolivia", "cr": "Costa Rica",
    "gt": "Guatemala", "hn": "Honduras", "sv": "El Salvador", "ni": "Nicaragua", "pa": "Panama", "do": "Dominican Republic",
    "jm": "Jamaica", "tt": "Trinidad & Tobago", "bs": "Bahamas", "bb": "Barbados",
    "gb": "United Kingdom", "ie": "Ireland", "fr": "France", "de": "Germany", "at": "Austria", "ch": "Switzerland",
    "nl": "Netherlands", "be": "Belgium", "lu": "Luxembourg", "es": "Spain", "pt": "Portugal", "it": "Italy", "gr": "Greece",
    "se": "Sweden", "no": "Norway", "dk": "Denmark", "fi": "Finland", "is": "Iceland", "pl": "Poland", "cz": "Czechia",
    "sk": "Slovakia", "hu": "Hungary", "ro": "Romania", "bg": "Bulgaria", "hr": "Croatia", "si": "Slovenia", "rs": "Serbia",
    "ee": "Estonia", "lv": "Latvia", "lt": "Lithuania", "ua": "Ukraine", "md": "Moldova", "cy": "Cyprus", "mt": "Malta",
    "tr": "Türkiye", "il": "Israel", "ae": "United Arab Emirates", "sa": "Saudi Arabia", "eg": "Egypt", "jo": "Jordan",
    "lb": "Lebanon", "kw": "Kuwait", "qa": "Qatar", "bh": "Bahrain", "om": "Oman",
    "za": "South Africa", "ng": "Nigeria", "ke": "Kenya", "gh": "Ghana", "ug": "Uganda", "tz": "Tanzania", "zw": "Zimbabwe",
    "mz": "Mozambique", "na": "Namibia", "bw": "Botswana", "ma": "Morocco", "tn": "Tunisia", "ci": "Côte d'Ivoire", "sn": "Senegal", "cm": "Cameroon",
    "in": "India", "pk": "Pakistan", "lk": "Sri Lanka", "np": "Nepal",   # no Apple chart: Bangladesh, Papua New Guinea
    "jp": "Japan", "kr": "South Korea", "cn": "China", "tw": "Taiwan", "hk": "Hong Kong", "mo": "Macau", "mn": "Mongolia",
    "sg": "Singapore", "my": "Malaysia", "id": "Indonesia", "th": "Thailand", "vn": "Vietnam", "ph": "Philippines", "kh": "Cambodia", "la": "Laos",
    "au": "Australia", "nz": "New Zealand", "fj": "Fiji",
    "kz": "Kazakhstan", "uz": "Uzbekistan", "kg": "Kyrgyzstan", "tj": "Tajikistan", "am": "Armenia", "az": "Azerbaijan", "ge": "Georgia", "by": "Belarus",
}
REGION_OF = {  # for grouping in the UI
    "North America": "us ca mx", "Latin America & Caribbean": "br ar cl co pe ec ve uy py bo cr gt hn sv ni pa do jm tt bs bb",
    "Europe": "gb ie fr de at ch nl be lu es pt it gr se no dk fi is pl cz sk hu ro bg hr si rs ee lv lt ua md cy mt by",
    "Middle East & North Africa": "tr il ae sa eg jo lb kw qa bh om ma tn",
    "Sub-Saharan Africa": "za ng ke gh ug tz zw mz na bw ci sn cm",
    "South Asia": "in pk lk np", "East Asia": "jp kr cn tw hk mo mn",
    "Southeast Asia": "sg my id th vn ph kh la", "Oceania": "au nz fj",
    "Central Asia & Caucasus": "kz uz kg tj am az ge",
}
CONTINENT = {cc: reg for reg, ccs in REGION_OF.items() for cc in ccs.split()}

_status = {"running": False, "done": 0, "total": 0, "errors": [], "started_at": None, "finished_at": None}
_lock = threading.Lock()


def _db():
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    c = sqlite3.connect(DB_PATH, timeout=20)
    c.row_factory = sqlite3.Row
    c.executescript("""
        CREATE TABLE IF NOT EXISTS charts (
            chart_id TEXT PRIMARY KEY, source TEXT, region_code TEXT, region TEXT, continent TEXT,
            name TEXT, chart_date TEXT, fetched_at REAL, entry_count INTEGER);
        CREATE TABLE IF NOT EXISTS chart_entries (
            chart_id TEXT, rank INTEGER, title TEXT, artist TEXT, album TEXT, url TEXT, artwork TEXT,
            extra TEXT, PRIMARY KEY (chart_id, rank));
        CREATE INDEX IF NOT EXISTS charts_date ON charts(chart_date);
    """)
    return c


def _save(chart_id, source, region_code, region, name, chart_date, entries):
    # Store real dates as ISO YYYY-MM-DD (Apple sends RFC-822); keep non-date labels such as "1958–2026" (D-14).
    chart_date = to_iso_date(chart_date) or chart_date
    with _lock, _db() as c:
        c.execute("DELETE FROM chart_entries WHERE chart_id = ?", (chart_id,))
        c.executemany("INSERT OR REPLACE INTO chart_entries VALUES (?,?,?,?,?,?,?,?)",
                      [(chart_id, e["rank"], e["title"], e["artist"], e.get("album", ""), e.get("url", ""),
                        e.get("artwork", ""), json.dumps(e.get("extra") or {})) for e in entries])
        c.execute("INSERT OR REPLACE INTO charts VALUES (?,?,?,?,?,?,?,?,?)",
                  (chart_id, source, region_code, region, CONTINENT.get(region_code, "Worldwide"), name, chart_date,
                   time.time(), len(entries)))


# ---------------------------------------------------------------- sources
def fetch_apple(cc, limit=100):
    url = f"https://rss.marketingtools.apple.com/api/v2/{cc}/music/most-played/{limit}/songs.json"
    r = requests.get(url, headers=UA, timeout=30)
    r.raise_for_status()
    feed = r.json()["feed"]
    entries = [{"rank": i + 1, "title": x.get("name", ""), "artist": x.get("artistName", ""),
                "url": x.get("url", ""), "artwork": (x.get("artworkUrl100") or "").replace("100x100", "300x300"),
                "extra": {"release_date": x.get("releaseDate"), "genres": [g.get("name") for g in x.get("genres", [])]}}
               for i, x in enumerate(feed.get("results", []))]
    _save(f"apple:{cc}", "Apple Music", cc, APPLE_COUNTRIES.get(cc, cc.upper()), "Top Songs",
          feed.get("updated") or "", entries)
    return len(entries)


def fetch_deezer():
    r = requests.get("https://api.deezer.com/chart/0/tracks?limit=100", headers=UA, timeout=20)
    r.raise_for_status()
    data = r.json().get("data", [])
    entries = [{"rank": i + 1, "title": x.get("title", ""), "artist": (x.get("artist") or {}).get("name", ""),
                "album": (x.get("album") or {}).get("title", ""), "url": x.get("link", ""),
                "artwork": (x.get("album") or {}).get("cover_medium", ""), "extra": {"duration": x.get("duration")}}
               for i, x in enumerate(data)]
    _save("deezer:world", "Deezer", "world", "Worldwide", "Top Tracks", time.strftime("%Y-%m-%d"), entries)
    return len(entries)


def _hot100_entries(d):
    return [{"rank": x.get("this_week"), "title": x.get("song", ""), "artist": x.get("artist", ""),
             "extra": {"last_week": x.get("last_week"), "peak": x.get("peak_position"), "weeks": x.get("weeks_on_chart")}}
            for x in sorted(d.get("data", []), key=lambda e: e.get("this_week") or 999)]


def fetch_hot100(date=None):
    from ingest.charts import time_lock
    if date and time_lock.locked(date, _has(f"billboard:hot100:{date}")):
        return f"billboard:hot100:{date}"                     # 🔒 locked in time — never fetched again
    url = f"{HOT100}/date/{date}.json" if date else f"{HOT100}/recent.json"
    r = requests.get(url, headers=UA, timeout=30)
    r.raise_for_status()
    d = r.json()
    cid = f"billboard:hot100:{d['date']}" if date else "billboard:hot100"
    _save(cid, "Billboard", "us", "United States", f"Hot 100 (week of {d['date']})", d["date"], _hot100_entries(d))
    return cid


def build_year_number_ones():
    """'#1 of each year' from the full weekly archive: most weeks at #1 within each calendar year.
    Locked in time: built once; never downloaded again while it is in the DB."""
    if _has("billboard:year-number-ones"):
        return 0
    r = requests.get(f"{HOT100}/all.json", headers=UA, timeout=180)
    r.raise_for_status()
    weeks = r.json()
    # keep every week too (hidden from the chart tree; used by roundups and the Hot 100 week picker)
    for wk in weeks:
        if wk.get("date") and wk.get("data") and not _has(f"billboard:hot100:{wk['date']}"):
            _save(f"billboard:hot100:{wk['date']}", "Billboard", "us", "United States", f"Hot 100 (week of {wk['date']})",
                  wk["date"], _hot100_entries(wk))
    per_year = {}
    for wk in weeks:
        year = (wk.get("date") or "")[:4]
        top = next((x for x in wk.get("data", []) if x.get("this_week") == 1), None)
        if not (year and top):
            continue
        k = (top["song"], top["artist"])
        per_year.setdefault(year, {}).setdefault(k, 0)
        per_year[year][k] += 1
    entries = []
    for year in sorted(per_year):
        (song, artist), n = max(per_year[year].items(), key=lambda kv: kv[1])
        entries.append({"rank": int(year), "title": song, "artist": artist,
                        "extra": {"year": int(year), "weeks_at_1": n, "note": "most weeks at #1 that year (weekly Hot 100)"}})
    _save("billboard:year-number-ones", "Billboard", "us", "United States", "#1 of each year (most weeks at #1)",
          f"{entries[0]['rank']}–{entries[-1]['rank']}" if entries else "", entries)
    return len(entries)


def refresh_all(include_history=False):
    if _status["running"]:
        return False
    jobs = [("Apple Music " + APPLE_COUNTRIES[cc], lambda cc=cc: fetch_apple(cc)) for cc in APPLE_COUNTRIES]
    jobs += [("Deezer Worldwide", fetch_deezer), ("Billboard Hot 100", fetch_hot100),
             ("CBC Music Top 20", lambda: fetch_cbc_top20_latest())]
    from ingest.charts import ytmusic_charts# YouTube Music charts (once a day per chart)
    jobs += [("YouTube Music " + ("Global" if cc == "zz" else APPLE_COUNTRIES.get(cc, cc)), lambda cc=cc: ytmusic_charts.fetch_country(cc))
             for cc in ytmusic_charts.DEFAULT_COUNTRIES]
    if include_history or not _has("billboard:year-number-ones"):
        jobs.append(("Billboard #1 of each year", build_year_number_ones))
    _status.update(running=True, done=0, total=len(jobs), errors=[], started_at=time.time(), finished_at=None)

    def run():
        def one(job):
            name, fn = job
            try:
                for attempt in range(3):          # Apple's feed times out under load: back off and retry
                    try:
                        fn()
                        break
                    except Exception as e:
                        if attempt == 2:
                            _status["errors"].append(f"{name}: {str(e)[:120]}")
                        else:
                            time.sleep(3 * (attempt + 1))
            finally:
                _status["done"] += 1
        try:
            with ThreadPoolExecutor(max_workers=4) as pool:
                list(pool.map(one, jobs))
            # one agent per chart site (Billboard, UK, Japan, Spotify, Media Traffic …), then the 🌐 World Composite
            _status["step"] = "chart agents"
            try:
                from ingest.charts import chart_agents
                res = chart_agents.run_all()
                _status["agents"] = res
                _status["errors"] += [f"{k}: {v}" for k, v in res.items() if isinstance(v, str) and v.startswith("error")]
            except Exception as e:
                _status["errors"].append(f"chart agents: {str(e)[:120]}")
        finally:
            _status.update(running=False, finished_at=time.time(), step="")

    threading.Thread(target=run, daemon=True).start()
    return True


def _has(chart_id):
    with _db() as c:
        return c.execute("SELECT 1 FROM charts WHERE chart_id = ?", (chart_id,)).fetchone() is not None


# ---------------------------------------------------------------- library match
_lib = {"id": None, "map": None}


def _library_map():
    """(artist_key, title) -> first local file path ('' if only in cloud / online)."""
    try:
        from visualize import library_view as lv
        tracks, _ = lv.get_tracks()
    except Exception:
        return {}
    if _lib["id"] == id(tracks):
        return _lib["map"]
    m = {}
    gd = tracks["GDrive Path"] if "GDrive Path" in tracks.columns else [""] * len(tracks)
    for a, t, p, g in zip(tracks["Artist"], tracks["Song Title"], tracks["HDD Path"], gd):
        if not (str(p or "").strip() or str(g or "").strip()):
            continue                                       # a radio play-log or playlist row is not a song you have
        k = (lv.artist_key(a), _tnorm(t))
        if k not in m or (p and not m[k]):
            m[k] = p or ""
    _lib.update(id=id(tracks), map=m)
    return m


def _tnorm(t):
    from process.song_keys import tnorm                # one set of matching rules
    return tnorm(t)


def _match(entries):
    try:
        from visualize import library_view as lv
    except Exception:
        return entries
    m = _library_map()
    for e in entries:
        first_artist = re.split(r",| & | x | feat\.? | ft\.? | with ", e["artist"] or "", flags=re.I)[0]
        hit = m.get((lv.artist_key(e["artist"]), _tnorm(e["title"])))
        if hit is None:
            hit = m.get((lv.artist_key(first_artist), _tnorm(e["title"])))
        e["in_library"] = hit is not None
        e["hdd_path"] = hit or ""
    return entries


# ---------------------------------------------------------------- API
@bp.route("/api/charts")
def api_charts():
    """The charts list: current charts from the hosted database (the shared copy), the weekly history from the local
    copy (not on the host yet); the local copy alone when the host can't be reached."""
    from storage import hosted_db
    with _db() as c:
        rows = [dict(r) for r in c.execute("SELECT * FROM charts ORDER BY continent, region, source, name").fetchall()]
    hosted = hosted_db.charts_call("list")
    source = "local"
    if hosted and hosted.get("charts"):
        have = {h["chart_id"] for h in hosted["charts"]}
        rows = [dict(h, hosted=True) for h in hosted["charts"]] + [r for r in rows if r["chart_id"] not in have]
        rows.sort(key=lambda r: (r.get("continent") or "", r.get("region") or "", r.get("source") or "", r.get("name") or ""))
        source = "hosted"
    stale = not rows or min(r["fetched_at"] or 0 for r in rows if r["chart_id"].startswith("apple:")) < time.time() - 24 * 3600 \
        if any(r["chart_id"].startswith("apple:") for r in rows) else True
    if stale and request.args.get("auto") == "1":
        refresh_all()
    return jsonify({"charts": rows, "status": _status, "stale": stale, "source": source})


@bp.route("/api/charts/song_history")
def api_song_history():
    """📈 A song's run on every chart over time: [{key, label, points: [[date, rank]], peak, weeks}], one series per
    chart (Billboard Hot 100, each UK chart, CBC Top 20 …), from the dated weekly charts plus the current ones."""
    title, artist = request.args.get("title", ""), request.args.get("artist", "")
    tk = _tnorm(title)
    if not tk:
        return jsonify({"series": []})
    from visualize import library_view as lv
    main = re.split(r",| & | feat\.? | ft\.? | and | with | x ", artist or "", flags=re.I)[0].strip()
    ak = lv.artist_key(main) if main else ""
    base = re.sub(r"\s*[\(\[].*?[\)\]]", "", title).strip()
    with _db() as c:
        c.execute("CREATE INDEX IF NOT EXISTS entries_title_nc ON chart_entries(title COLLATE NOCASE)")
        rows = c.execute("""SELECT e.chart_id, e.rank, e.title, e.artist, h.chart_date, h.source, h.name, h.region
                            FROM chart_entries e JOIN charts h ON h.chart_id = e.chart_id
                            WHERE e.title = ? COLLATE NOCASE OR e.title = ? COLLATE NOCASE OR e.title LIKE ? COLLATE NOCASE""",
                         (title, base, base + " (%")).fetchall()
    series = {}
    for r in rows:
        if _tnorm(r["title"]) != tk and _tnorm(re.sub(r"\s*[\(\[].*?[\)\]]", "", r["title"])) != _tnorm(base):
            continue
        if ak:
            a2 = lv.artist_key(re.split(r",| & | feat\.? | ft\.? | and | with | x ", r["artist"] or "", flags=re.I)[0].strip())
            if not a2 or not (ak in a2 or a2 in ak):
                continue
        d = (r["chart_date"] or "")[:10]
        if not re.match(r"^\d{4}-\d{2}-\d{2}$", d):
            continue
        key = re.sub(r":(\d{4}-\d{2}-\d{2}|\d{8})$", "", r["chart_id"])
        if key.startswith("composite:") or key == "billboard:year-number-ones":
            continue
        label = f"{r['region']} · {r['source']} " + re.sub(r"\s*\((week of|Week of)[^)]*\)", "", r["name"] or "").strip()
        s_ = series.setdefault(key, {"key": key, "label": label, "points": {}})
        if d not in s_["points"] or r["rank"] < s_["points"][d]:
            s_["points"][d] = r["rank"]
    out = []
    for s_ in series.values():
        pts = sorted(s_["points"].items())
        out.append({"key": s_["key"], "label": s_["label"], "points": pts, "peak": min(p[1] for p in pts), "weeks": len(pts),
                    "first": pts[0][0], "last": pts[-1][0]})
    out.sort(key=lambda x: (-x["weeks"], x["peak"]))
    return jsonify({"series": out, "weeks": sum(x["weeks"] for x in out)})


_CAREER = {}


@bp.route("/api/charts/artist_career")
def api_artist_career():
    """🎞 An artist's career for the artist card's timeline: every chart run (one per song per chart: first week, last
    week, peak, weeks) and each song's first release (the earliest first-release date MusicBrainz has for the recording,
    or the first week it charted)."""
    from visualize import library_view as lv
    name = request.args.get("artist", "").strip()
    split = lambda a: re.split(r",| & | feat\.? | ft\.? | and | with | x ", a or "", flags=re.I)[0].strip()
    ak = lv.artist_key(split(name))
    if not ak:
        return jsonify({"runs": [], "releases": []})
    hit = _CAREER.get(ak)
    if hit and hit[0] > time.time() - 600:
        return jsonify(hit[1])
    with _db() as c:
        rows = c.execute("""SELECT e.chart_id, e.rank, e.title, e.artist, h.chart_date, h.source, h.name, h.region
                            FROM chart_entries e JOIN charts h ON h.chart_id = e.chart_id
                            WHERE e.artist LIKE ?""", ("%" + split(name) + "%",)).fetchall()
    runs, shown = {}, {}
    for r in rows:
        a2 = lv.artist_key(split(r["artist"]))
        if not a2 or not (ak in a2 or a2 in ak):
            continue
        d = (r["chart_date"] or "")[:10]
        if not re.match(r"^\d{4}-\d{2}-\d{2}$", d):
            continue
        key = re.sub(r":(\d{4}-\d{2}-\d{2}|\d{8})$", "", r["chart_id"])
        if key.startswith("composite:") or key == "billboard:year-number-ones":
            continue
        base = re.sub(r"\s*[\(\[].*?[\)\]]", "", r["title"] or "").strip()
        tk = _tnorm(base)
        if not tk:
            continue
        shown.setdefault(tk, base)
        label = f"{r['region']} · {r['source']} " + re.sub(r"\s*\((week of|Week of)[^)]*\)", "", r["name"] or "").strip()
        x = runs.setdefault((key, tk), {"chart": label, "title": shown[tk], "first": d, "last": d, "peak": r["rank"], "dates": set()})
        x["first"], x["last"], x["peak"] = min(x["first"], d), max(x["last"], d), min(x["peak"], r["rank"])
        x["dates"].add(d)
    out_runs = [{k: v for k, v in x.items() if k != "dates"} | {"weeks": len(x["dates"])} for x in runs.values()]
    out_runs.sort(key=lambda x: (x["first"], x["peak"]))
    first = {}                                      # song → earliest date it charted
    for x in out_runs:
        t = _tnorm(x["title"])
        first[t] = min(first.get(t, x["first"]), x["first"])
    titles = dict(shown)
    try:                                            # MusicBrainz: the recording's first release
        db = os.path.join(config.DATABASES_DIR, "musicbrainz_cache.db")
        with sqlite3.connect(db) as c:
            for t, raw in c.execute("SELECT title, raw_json FROM recording_cache WHERE found = 1 AND lower(artist) = lower(?)", (split(name),)):
                tk = _tnorm(re.sub(r"\s*[\(\[].*?[\)\]]", "", t or ""))
                for rec in (json.loads(raw or "{}").get("recordings") or []):
                    rt = _tnorm(re.sub(r"\s*[\(\[].*?[\)\]]", "", str(rec.get("title") or "")))
                    credit = lv.artist_key(" ".join(x.get("name", "") for x in rec.get("artist-credit") or []))
                    fr = rec.get("first-release-date") or ""
                    if rt == tk and ak in credit and re.match(r"^\d{4}", fr):
                        first[tk] = min(first.get(tk, fr), fr)
                        titles.setdefault(tk, re.sub(r"\s*[\(\[].*?[\)\]]", "", t).strip())
    except Exception:
        pass
    releases = sorted(({"title": titles.get(k, k), "date": v} for k, v in first.items()), key=lambda r: r["date"])
    res = {"runs": out_runs[:800], "releases": releases[:600]}
    _CAREER[ak] = (time.time(), res)
    return jsonify(res)


_RUNS = {}


def _runs(base):
    """Every song's run on one chart, from its dated weekly charts: {song key: {first, last, weeks, peak}} and the
    chart's latest week. Cached until a new week arrives."""
    from visualize import library_view as lv
    with _db() as c:
        weeks = c.execute("SELECT chart_id, chart_date FROM charts WHERE chart_id LIKE ? ESCAPE '\\'",
                          (base.replace("_", "\\_") + ":%",)).fetchall()
        weeks = [w for w in weeks if re.search(r":(\d{4}-\d{2}-\d{2}|\d{8})$", w[0]) and re.match(r"^\d{4}-\d{2}-\d{2}", w[1] or "")]
        hit = _RUNS.get(base)
        if hit and hit[0] == len(weeks):
            return hit[1], hit[2]
        date_of = {w[0]: w[1][:10] for w in weeks}
        runs = {}
        ids = list(date_of)
        for i in range(0, len(ids), 400):
            part = ids[i:i + 400]
            for cid, rank, title, artist in c.execute(f"SELECT chart_id, rank, title, artist FROM chart_entries WHERE chart_id IN ({','.join('?' * len(part))})", part):
                k = lv.artist_key(re.split(r",| & | feat\.? | ft\.? | and | with | x ", artist or "", flags=re.I)[0].strip()) + "|" + _tnorm(title)
                d = date_of[cid]
                r = runs.get(k)
                if not r:
                    runs[k] = {"first": d, "last": d, "weeks": 1, "peak": rank}
                else:
                    r["first"] = min(r["first"], d); r["last"] = max(r["last"], d); r["weeks"] += 1; r["peak"] = min(r["peak"], rank)
    latest = max(date_of.values()) if date_of else None
    _RUNS[base] = (len(weeks), runs, latest)
    return runs, latest


def _with_runs(cid, rows):
    """Each entry's run on this chart: entered (first week), left (last week, or still on), weeks on, peak."""
    base = re.sub(r":(\d{4}-\d{2}-\d{2}|\d{8})$", "", cid)
    try:
        runs, latest = _runs(base)
    except Exception:
        return rows
    if not runs:
        return rows
    from visualize import library_view as lv
    for r in rows:
        k = lv.artist_key(re.split(r",| & | feat\.? | ft\.? | and | with | x ", r.get("artist") or "", flags=re.I)[0].strip()) + "|" + _tnorm(r.get("title"))
        x = runs.get(k)
        if x:
            r["run"] = dict(x, on_now=x["last"] == latest)
    return rows


@bp.route("/api/charts/entries")
def api_chart_entries():
    cid = request.args.get("id", "")
    from storage import hosted_db
    d = hosted_db.charts_call("entries", ttl=600, id=cid)
    if d and d.get("chart") and d.get("entries"):              # the shared copy on the host
        ch = d["chart"]
        ch = {"chart_id": ch.get("id"), "source": ch.get("source"), "region_code": ch.get("region_code"), "region": ch.get("region"),
              "continent": ch.get("continent"), "name": ch.get("name"), "chart_date": ch.get("chart_date"),
              "fetched_at": ch.get("fetched_at"), "entry_count": ch.get("entry_count"), "hosted": True}
        rows = [dict(e, chart_id=cid, rank=int(e["rank"])) for e in d["entries"]]
        for r in rows:
            r["extra"] = json.loads(r.get("extra") or "{}")
        return jsonify({"chart": ch, "entries": _with_runs(cid, _match(rows)), "source": "hosted"})
    with _db() as c:
        ch = c.execute("SELECT * FROM charts WHERE chart_id = ?", (cid,)).fetchone()
        rows = [dict(r) for r in c.execute("SELECT * FROM chart_entries WHERE chart_id = ? ORDER BY rank", (cid,)).fetchall()]
    for r in rows:
        r["extra"] = json.loads(r["extra"] or "{}")
    return jsonify({"chart": dict(ch) if ch else None, "entries": _with_runs(cid, _match(rows)), "source": "local"})


@bp.route("/api/hosted/forget", methods=["POST"])
def api_hosted_forget():
    from storage import hosted_db
    hosted_db.forget()
    return jsonify({"ok": True})


@bp.route("/api/hosted/refresh", methods=["GET", "POST"])
def api_hosted_refresh():
    """POST: ask the host to run the chart agents now (its 5-minute cron check picks it up). GET: the host's last run."""
    from storage import hosted_db
    d = hosted_db.charts_call("refresh" if request.method == "POST" else "status", ttl=0)
    if d is None:
        return jsonify({"error": "the hosted site could not be reached"}), 502
    return jsonify(d)


@bp.route("/api/charts/refresh", methods=["POST"])
def api_charts_refresh():
    d = request.get_json(silent=True) or {}
    return jsonify({"started": refresh_all(include_history=bool(d.get("history"))), "status": _status})


@bp.route("/api/charts/hot100_week", methods=["POST"])
def api_hot100_week():
    """Fetch (and keep) one historical Hot 100 week, e.g. {"date": "1985-07-13"} (Saturday chart dates)."""
    date = ((request.get_json(silent=True) or {}).get("date") or "").strip()
    if not re.match(r"^\d{4}-\d{2}-\d{2}$", date):
        return jsonify({"success": False, "error": "date must be YYYY-MM-DD"}), 400
    try:
        return jsonify({"success": True, "chart_id": fetch_hot100(date)})
    except Exception as e:
        return jsonify({"success": False, "error": f"No Hot 100 for {date} (charts are dated Saturdays): {e}"}), 404


# ---------------------------------------------------------------- CBC Music Top 20 (show 213 on CBC Listen)
CBC_TOP20 = "https://www.cbc.ca/listen/api/v1/shows/1/213"
_top20_status = {"running": False, "done": 0, "total": 0, "errors": [], "playlog_rows": 0}


def cbc_top20_episodes(all_pages=False):
    """Episode list, newest first: [{episodeDateId, episodeDatePretty, trackCount, webURL}].
    The API ignores ?page=; paging is ?pageNumber=, and ?pageSize= can return the whole history in one call."""
    size = 2000 if all_pages else 10
    r = requests.get(f"{CBC_TOP20}/playlogs?withWebURL=true&pageNumber=1&pageSize={size}", headers={"User-Agent": "Mozilla/5.0"}, timeout=40)
    r.raise_for_status()
    eps = (r.json().get("data") or {}).get("episodes", [])
    seen, out = set(), []
    for e in eps:                                          # guard against repeats
        if e.get("episodeDateId") not in seen:
            seen.add(e.get("episodeDateId")); out.append(e)
    return out


def fetch_cbc_top20(date_id, make_current=False):
    """One countdown as a chart. Tracks are played #20 -> #1; #1 is often also teased at the start."""
    from ingest.charts import time_lock
    if time_lock.locked(date_id, _has(f"cbc:top20:{date_id}")):
        return 0                                             # 🔒 locked in time — never fetched again
    r = requests.get(f"{CBC_TOP20}/playlogs/day/{date_id}?withWebURL=true&locationKey=toronto&xcountry=INT",
                     headers={"User-Agent": "Mozilla/5.0"}, timeout=20)
    r.raise_for_status()
    tracks = (r.json().get("data") or {}).get("tracks") or []
    if len(tracks) > 1 and (tracks[0].get("title"), tracks[0].get("artists")) == (tracks[-1].get("title"), tracks[-1].get("artists")):
        tracks = tracks[1:]                                  # drop the opening tease of #1
    n = len(tracks)
    from process.text_case import smart_title
    entries = [{"rank": n - i, "title": smart_title(t.get("title", "")), "artist": smart_title(t.get("artists", "")),
                "album": smart_title(t.get("album", "")), "extra": {"composers": t.get("composers"), "countdown_order": i + 1}}
               for i, t in enumerate(tracks)]
    entries.sort(key=lambda e: e["rank"])
    ds = str(date_id)
    pretty = f"{ds[:4]}-{ds[4:6]}-{ds[6:]}"
    _save(f"cbc:top20:{ds}", "CBC Music", "ca", "Canada", f"Top 20 (week of {pretty})", pretty, entries)
    if make_current:
        _save("cbc:top20", "CBC Music", "ca", "Canada", "Top 20", pretty, entries)
    return len(entries)


def fetch_cbc_top20_latest():
    for ep in cbc_top20_episodes():
        if (ep.get("trackCount") or 0) >= 10:               # skip very short / partial episodes
            return fetch_cbc_top20(ep["episodeDateId"], make_current=True)
    return 0


def backfill_cbc_top20():
    """Every Top 20 episode back to the first one: as weekly charts AND as radio playlogs (show 213)."""
    if _top20_status["running"]:
        return False

    def run():
        from datetime import datetime as _dt
        from ingest.radio import cbc_playlogs
        _top20_status.update(running=True, done=0, errors=[], playlog_rows=0)
        try:
            eps = cbc_top20_episodes(all_pages=True)
            _top20_status["total"] = len(eps)
            latest_done = False
            for ep in eps:                                 # newest first
                did = ep["episodeDateId"]
                from ingest.charts import time_lock
                if time_lock.locked(did, _has(f"cbc:top20:{did}")):  # 🔒 past years / already in the DB
                    _top20_status["done"] += 1
                    continue
                try:
                    if (ep.get("trackCount") or 0) >= 5:          # most episodes log ~14 tracks
                        fetch_cbc_top20(did, make_current=not latest_done)
                        latest_done = True
                    res = cbc_playlogs.rip_cbc_live_day("CBC Music Top 20", _dt.strptime(str(did), "%Y%m%d").date())
                    _top20_status["playlog_rows"] += int(res.get("tracks_ripped") or res.get("count") or 0)
                except Exception as e:
                    _top20_status["errors"].append(f"{did}: {str(e)[:100]}")
                _top20_status["done"] += 1
                time.sleep(0.3)                             # be gentle with CBC's API
        finally:
            _top20_status["running"] = False

    threading.Thread(target=run, daemon=True).start()
    return True


@bp.route("/api/charts/cbc_top20_history", methods=["POST", "GET"])
def api_cbc_top20_history():
    if request.method == "POST":
        backfill_cbc_top20()
    return jsonify(_top20_status)


# ---------------------------------------------------------------- roundups: top songs of a decade / year / month
SERIES = {"cbc:top20": "CBC Music Top 20", "billboard:hot100": "Billboard Hot 100"}


@bp.route("/api/charts/periods")
def api_chart_periods():
    """Which decades / years / months have weekly charts stored, per series."""
    out = {}
    with _db() as c:
        for key in SERIES:
            rows = c.execute("SELECT substr(chart_date, 1, 7) ym, count(*) n FROM charts WHERE chart_id LIKE ? GROUP BY ym ORDER BY ym",
                             (key + ":%",)).fetchall()
            out[key] = {"name": SERIES[key], "months": {r["ym"]: r["n"] for r in rows}}
    return jsonify(out)


@bp.route("/api/charts/roundup")
def api_chart_roundup():
    """Top N songs over a period from a weekly series: best (lowest) position first, then most weeks on the chart.
    ?series=cbc:top20&decade=2020[&year=2024[&month=05]]&top=20"""
    key = request.args.get("series", "cbc:top20")
    if key not in SERIES:
        return jsonify({"error": "unknown series"}), 400
    decade, year, month = request.args.get("decade", ""), request.args.get("year", ""), request.args.get("month", "")
    top = int(request.args.get("top", 20) or 20)
    if year:
        lo, hi = f"{year}-{month or '01'}-00", f"{year}-{month or '12'}-99"
        label = f"{year}-{month}" if month else year
    elif decade:
        lo, hi, label = f"{decade}-00-00", f"{int(decade) + 9}-99-99", f"{decade}s"
    else:
        lo, hi, label = "0000", "9999", "all time"
    with _db() as c:
        rows = c.execute("""
            SELECT e.title, e.artist, MAX(e.album) album, MIN(e.rank) peak, COUNT(*) weeks,
                   MIN(ch.chart_date) first_date, MAX(ch.chart_date) last_date
            FROM chart_entries e JOIN charts ch ON ch.chart_id = e.chart_id
            WHERE e.chart_id IN (SELECT chart_id FROM charts WHERE chart_id LIKE ? AND chart_date BETWEEN ? AND ?)
            GROUP BY lower(e.title), lower(e.artist)
            ORDER BY peak ASC, weeks DESC, first_date ASC
            LIMIT ?""", (key + ":%", lo, hi, top if top > 0 else 100000)).fetchall()
        n_weeks = c.execute("SELECT count(*) FROM charts WHERE chart_id LIKE ? AND chart_date BETWEEN ? AND ?",
                            (key + ":%", lo, hi)).fetchone()[0]
    entries = [{"rank": i + 1, "title": r["title"], "artist": r["artist"], "album": r["album"] or "", "url": "", "artwork": "",
                "extra": {"peak": r["peak"], "weeks": r["weeks"], "first": r["first_date"], "last": r["last_date"], "roundup": True}}
               for i, r in enumerate(rows)]
    chart = {"chart_id": f"roundup:{key}:{label}", "source": SERIES[key], "region": "Canada" if key.startswith("cbc") else "United States",
             "name": f"Top {top if top > 0 else 'all'} of {label}", "chart_date": label, "fetched_at": time.time(), "entry_count": len(entries),
             "weeks_in_period": n_weeks}
    return jsonify({"chart": chart, "entries": _match(entries)})
