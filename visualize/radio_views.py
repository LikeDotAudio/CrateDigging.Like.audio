"""
📻 Radio Venn and 🧵 Radio Weaver — the radio play logs (CBC Music shows and every live station) over a time window.

  /api/radio/stations                  every show / station with its play count and first / last day
  /api/radio/overlap?from=&to=&sets=   songs played on 2+ of the chosen stations (any number of stations: a ring layout)
  /api/radio/weave?from=&to=&sets=     every play in the window, in order, for the multitrack timeline

Dates are YYYY-MM-DD (inclusive). The same answers come from the hosted database on library.like.audio.
"""
import datetime
import re
import time

from flask import Blueprint, jsonify, request

bp = Blueprint("radio_views", __name__)
_cache = {}


def _q(sql, args=()):
    from storage.db_pg import query_all
    return query_all(sql, args, as_dict=True)


def _window():
    """from / to: YYYY-MM-DD (whole days) or YYYY-MM-DDTHH:MM (Toronto time, to the hour). Returns the day bounds for
    the query and the exact moments (ms) for filtering plays."""
    a = request.args
    ok = lambda x: x if re.match(r"^\d{4}-\d{2}-\d{2}(T\d{2}:\d{2})?$", x or "") else None
    today = datetime.date.today()
    to = ok(a.get("to")) or today.isoformat()
    fr = ok(a.get("from")) or (today - datetime.timedelta(days=6)).isoformat()
    def ms(v, end):
        try:
            from zoneinfo import ZoneInfo
            tz = ZoneInfo("America/Toronto")
        except Exception:
            tz = None
        if "T" in v:
            dt = datetime.datetime.strptime(v, "%Y-%m-%dT%H:%M")
            dt = dt + datetime.timedelta(minutes=1) if end else dt
        else:
            dt = datetime.datetime.strptime(v, "%Y-%m-%d") + (datetime.timedelta(days=1) if end else datetime.timedelta())
        return int((dt.replace(tzinfo=tz) if tz else dt).timestamp() * 1000)
    return fr[:10], to[:10], ms(fr, False), ms(to, True), fr, to


def _live():
    try:
        from ingest.radio.radio_fetch import STATIONS
        return set(STATIONS)
    except Exception:
        return set()


def _call(name):
    """The station's call sign (station ID) — CIND, KROQ …; 'online' for internet-only stations."""
    try:
        from ingest.radio.radio_fetch import STATIONS
        st = STATIONS.get(name) or {}
        return st.get("call") or st.get("station") or ""
    except Exception:
        return ""


def _style(name):
    try:
        from ingest.radio.radio_fetch import STATIONS
        return (STATIONS.get(name) or {}).get("style", "")
    except Exception:
        return ""


def _country(name):
    """CA or US — which Radio Weaver (Canada / USA) a station's lane belongs to. CBC shows are Canadian."""
    try:
        from ingest.radio.radio_fetch import STATIONS
        return (STATIONS.get(name) or {}).get("country", "CA")
    except Exception:
        return "CA"


def _main_artist(a):
    return re.split(r",| & | feat\.? | ft\.? | and | with | x ", a or "", flags=re.I)[0].strip()


def _noisy(rows, days):
    """Ads and station IDs: by name, and anything one station airs more than 12 times a day on average."""
    from ingest.radio.radio_fetch import is_noise
    per = {}
    for r in rows:
        k = (r["show_name"], _key(r["artist"], r["song_title"]))
        per[k] = per.get(k, 0) + r.get("n", 1)
    loud = {k for k, n in per.items() if n / max(1, days) > 12}
    return lambda r: is_noise(r["song_title"], r["artist"], r["show_name"]) or (r["show_name"], _key(r["artist"], r["song_title"])) in loud


def _key(artist, title):
    t = re.sub(r"\s*[\(\[].*?[\)\]]", "", title or "").lower()
    return re.sub(r"[^a-z0-9]+", "", _main_artist(artist).lower().replace("the ", "", 1)) + "|" + re.sub(r"[^a-z0-9]+", "", t)


@bp.route("/api/radio/stations")
def api_stations():
    hit = _cache.get("stations")
    if hit and time.time() - hit[0] < 600:
        return jsonify(hit[1])
    live = _live()
    rows = _q("SELECT show_name, count(*) n, min(play_date) first, max(play_date) last FROM cratedigging.cbc_playlogs "
              "WHERE show_name IS NOT NULL GROUP BY show_name ORDER BY n DESC")
    out = {"stations": [{"name": r["show_name"], "plays": r["n"], "first": str(r["first"]), "last": str(r["last"]),
                         "kind": "station" if r["show_name"] in live else "show", "country": _country(r["show_name"]), "call": _call(r["show_name"])} for r in rows]}
    _cache["stations"] = (time.time(), out)
    return jsonify(out)


@bp.route("/api/radio/overlap")
def api_overlap():
    fr, to, t0, t1, frs, tos = _window()
    raw = _q("SELECT show_name, artist, song_title, play_date, hour_played, broadcast_epoch FROM cratedigging.cbc_playlogs "
             "WHERE play_date BETWEEN %s AND %s AND show_name IS NOT NULL", (fr, to))
    agg = {}
    for r in raw:                                          # only the plays inside the exact window
        t = _when(r["play_date"], r["hour_played"], r["broadcast_epoch"])
        if t is None or t < t0 or t >= t1:
            continue
        k = (r["show_name"], r["artist"], r["song_title"])
        agg[k] = agg.get(k, 0) + 1
    rows = [{"show_name": k[0], "artist": k[1], "song_title": k[2], "n": n} for k, n in agg.items()]
    days = max(1.0, (t1 - t0) / 864e5)
    bad = _noisy(rows, days)
    rows = [r for r in rows if not bad(r)]
    counts = {}
    for r in rows:
        counts[r["show_name"]] = counts.get(r["show_name"], 0) + r["n"]
    groups = sorted(({"key": k, "label": k, "plays": n, "kind": "station" if k in _live() else "show", "country": _country(k), "call": _call(k)}
                     for k, n in counts.items()), key=lambda g: -g["plays"])
    want = [x for x in (request.args.get("sets") or "").split(",") if x in counts]
    chosen = want or [g["key"] for g in groups[:6]]
    songs = {}
    for r in rows:
        if r["show_name"] not in chosen:
            continue
        k = _key(r["artist"], r["song_title"])
        s = songs.setdefault(k, {"key": k, "title": r["song_title"], "artist": r["artist"], "on": {}, "plays": 0})
        s["on"][r["show_name"]] = s["on"].get(r["show_name"], 0) + r["n"]
        s["plays"] += r["n"]
    out = []
    for s in songs.values():
        s["stations"] = sorted(s["on"], key=lambda x: chosen.index(x))
        s["mask"] = sum(1 << chosen.index(x) for x in s["stations"])
        out.append(s)
    out.sort(key=lambda s: (-len(s["stations"]), -s["plays"]))
    out = out[:3000]
    try:                                                   # in the library? (the same matching as World Charts)
        from ingest.charts import world_charts as wc
        m = wc._match([{"title": s["title"], "artist": s["artist"]} for s in out])
        for s, e in zip(out, m):
            s["in_library"], s["hdd_path"] = bool(e.get("in_library")), e.get("hdd_path") or ""
    except Exception:
        pass
    return jsonify({"from": frs, "to": tos, "groups": groups, "sets": [{"key": k, "label": k, "kind": "station" if k in _live() else "show"} for k in chosen],
                    "songs": out, "total": len(songs), "crossovers": sum(1 for s in songs.values() if len(s["stations"]) > 1)})


def _when(day, hour, epoch):
    """A play's moment (ms since 1970, Toronto time) from its broadcast time, else its day + "HH:MM AM"."""
    if epoch:
        try:
            e = float(epoch)
            return int(e if e > 1e11 else e * 1000)
        except (TypeError, ValueError):
            pass
    from ingest.radio.radio_fetch import norm_hour
    h = norm_hour(hour)
    try:
        dt = datetime.datetime.strptime(f"{day} {h}", "%Y-%m-%d %I:%M %p") if h else datetime.datetime.strptime(str(day), "%Y-%m-%d")
        try:
            from zoneinfo import ZoneInfo
            dt = dt.replace(tzinfo=ZoneInfo("America/Toronto"))
        except Exception:
            pass
        return int(dt.timestamp() * 1000)
    except Exception:
        return None


@bp.route("/api/radio/weave")
def api_weave():
    fr, to, t0, t1, frs, tos = _window()
    sets = [x for x in (request.args.get("sets") or "").split(",") if x]
    args = [fr, to]
    where = "play_date BETWEEN %s AND %s AND show_name IS NOT NULL"
    if sets:
        where += " AND show_name IN (" + ",".join(["%s"] * len(sets)) + ")"
        args += sets
    rows = _q(f"SELECT show_name, play_date, hour_played, broadcast_epoch, song_title, artist, album FROM cratedigging.cbc_playlogs "
              f"WHERE {where} ORDER BY play_date, broadcast_epoch NULLS LAST LIMIT 40001", args)
    bad = _noisy(rows, max(1.0, (t1 - t0) / 864e5))
    plays = []
    for r in rows[:40000]:
        if bad(r):
            continue
        t = _when(r["play_date"], r["hour_played"], r["broadcast_epoch"])
        if t and t0 <= t < t1:
            plays.append([r["show_name"], t, r["song_title"], r["artist"], r["album"] or ""])
    plays.sort(key=lambda p: p[1])
    try:                                                   # in the library? one check per song (p[5] = 1 / 0)
        from ingest.charts import world_charts as wc
        uniq = {}
        for p in plays:
            uniq.setdefault((p[3] or "", p[2] or ""), None)
        m = wc._match([{"artist": a, "title": t} for a, t in uniq])
        have = {(e["artist"], e["title"]): 1 if e.get("in_library") else 0 for e in m}
        for p in plays:
            p.append(have.get((p[3] or "", p[2] or ""), 0))
    except Exception:
        for p in plays:
            p.append(0)
    from process.song_genre import genre as _genre          # p[6] = the song's genre (Holiday, Rock, Pop …)
    styles = {}                                            # per song: the formats of the stations that played it
    for p in plays:
        st = _style(p[0])
        if st:
            d = styles.setdefault((p[3] or "", p[2] or ""), {})
            d[st] = d.get(st, 0) + 1
    gm = {}
    for p in plays:
        k = (p[3] or "", p[2] or "")
        if k not in gm:
            gm[k] = _genre(*k, styles=styles.get(k))
        p.append(gm[k])
    lanes = {}
    for p in plays:
        lanes[p[0]] = lanes.get(p[0], 0) + 1
    live = _live()
    return jsonify({"from": frs, "to": tos, "lanes": sorted(({"name": k, "plays": n, "kind": "station" if k in live else "show", "country": _country(k), "call": _call(k), "style": _style(k)} for k, n in lanes.items()), key=lambda x: -x["plays"]),
                    "plays": plays, "truncated": len(rows) > 40000})


@bp.route("/api/radio/prune", methods=["GET", "POST"])
def api_prune():
    """GET: the play counters and any prune waiting for a person. POST {id, approve: true|false}: that person's answer."""
    from storage import radio_counts as rc
    if request.method == "GET":
        return jsonify(rc.status())
    d = request.get_json(silent=True) or {}
    if not d.get("id"):
        return jsonify({"error": "id required"}), 400
    return jsonify(rc.decide(int(d["id"]), bool(d.get("approve"))))


@bp.route("/api/radio/years", methods=["POST"])
def api_years():
    """Release years for songs ({items: [{artist, title}]}) — the recording's first release, from the MusicBrainz data kept
    here; songs not looked up yet go to the front of the MusicBrainz crawler so their year arrives soon."""
    import json as _json
    import os
    import sqlite3
    import config
    items = (request.get_json(silent=True) or {}).get("items") or []
    out = {}
    db = os.path.join(config.DATABASES_DIR, "musicbrainz_cache.db")
    with sqlite3.connect(db) as c:
        for it in items[:200]:
            a, t = str(it.get("artist") or ""), str(it.get("title") or "")
            main = _main_artist(a)
            rows = c.execute("SELECT release_date, raw_json FROM recording_cache WHERE found = 1 AND lower(title) = lower(?) AND "
                             "(lower(artist) = lower(?) OR lower(artist) = lower(?))", (t, a, main)).fetchall()
            row = rows[0] if rows else None
            year = None
            tk = re.sub(r"[^a-z0-9]+", "", re.sub(r"\s*[\(\[].*?[\)\]]", "", t.lower()))
            ak = re.sub(r"[^a-z0-9]+", "", main.lower())
            firsts = []
            for rr in rows:                                # the earliest first release of that recording by that artist
                try:
                    for r in (_json.loads(rr[1] or "{}").get("recordings") or []):
                        rt = re.sub(r"[^a-z0-9]+", "", re.sub(r"\s*[\(\[].*?[\)\]]", "", str(r.get("title") or "").lower()))
                        credit = re.sub(r"[^a-z0-9]+", "", " ".join(x.get("name", "") for x in r.get("artist-credit") or []).lower())
                        if rt == tk and ak and ak in credit and r.get("first-release-date"):
                            firsts.append(r["first-release-date"])
                except Exception:
                    pass
            try:                                           # the first week it charted (Hot 100 since 1958, UK since 1952 …)
                from ingest.charts import world_charts as wc
                from process.song_keys import chart_song_key
                sk = chart_song_key(a, t)
                with wc._db() as cc:
                    for d0, ca, ct in cc.execute("SELECT h.chart_date, e.artist, e.title FROM chart_entries e JOIN charts h ON h.chart_id = e.chart_id "
                                                 "WHERE e.title = ? COLLATE NOCASE", (t,)):
                        if re.match(r"^\d{4}-\d{2}-\d{2}", d0 or "") and chart_song_key(ca, ct) == sk:
                            firsts.append(d0[:10])
            except Exception:
                pass
            if firsts:
                year = min(firsts)[:4]
            elif row:
                year = (row[0] or "")[:4] or None
            else:
                try:
                    from ingest.musicbrainz.mb_library_crawler import request_priority
                    request_priority(main or a, t)
                except Exception:
                    pass
            out[f"{a}|{t}"] = year
    return jsonify({"years": out})
