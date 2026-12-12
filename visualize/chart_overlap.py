"""
Chart overlap (Venn) — which songs cross over between charts this month, across every chart in the world.

GET /api/charts/overlap
    period   month (default) | week | year | all          charts dated inside the period
    group    source (default) | continent | country | chart   what one circle of the Venn stands for
    sets     comma list of group keys (1–4); empty → the 3 biggest groups (+ CBC Music Top 20 for sources)
    region   continent name or ISO country code — only charts from there (optional)
    top      only positions 1..top on each chart (default 100)
    sources  comma list of sources to include (optional)
    all      1 → every group counts (no 1–4 cap) and every song comes back: the ✳️ Charts Crossover scatter
    limit    at most this many songs (the biggest crossovers first)

A song is the same song on two charts when its main artist and cleaned title match (YouTube video titles lose
"(Official Music Video)", "| label" tails, etc.). Each song comes back with the mask of sets it is in, its best
rank, every chart it is on, its artwork / YouTube video id, and whether it is already in the library.
"""
import re
import time
from datetime import date, timedelta

from flask import Blueprint, jsonify, request

from ingest.charts import world_charts as wc

bp = Blueprint("chart_overlap", __name__)
_cache = {}            # params -> (t, payload)
CACHE_SECS = 60

_NOISE = re.compile(r"\s*[\(\[][^\)\]]*(official|video|audio|lyric|visuali[sz]er|music|mv|m/v|hd|4k)[^\)\]]*[\)\]]", re.I)
_SPLIT_ARTIST = re.compile(r",| & | and | x | × | feat\.? | ft\.? | with | vs\.? ", re.I)


def _period_start(period):
    t = date.today()
    return {"week": t - timedelta(days=7), "month": t.replace(day=1), "year": t.replace(month=1, day=1)}.get(period)


def _clean_title(title):
    from process.song_keys import clean_title
    return clean_title(title)


def song_key(artist, title):
    from process.song_keys import chart_song_key        # one set of matching rules (also stored for the site: skey)
    return chart_song_key(artist, title)


def _group_of(group, ch):
    if group == "continent":
        return ch["continent"] or "Worldwide", ch["continent"] or "Worldwide"
    if group == "country":
        return ch["region_code"] or "world", ch["region"] or "Worldwide"
    if group == "chart":
        return ch["chart_id"], f"{ch['region']} · {ch['source']} {ch['name']}"
    if ch["source"] == "CBC Music":
        return "CBC Music", "CBC Music Top 20"
    return ch["source"], ch["source"]


def overlap(period="month", group="source", sets=None, region="", top=100, sources=None, date_from="", date_to="", all_sets=False, limit=0):
    start = _period_start(period)
    if date_from:                                                       # the timeline: an exact window
        start = date.fromisoformat(date_from[:10])
    end = date_to[:10] if date_to else ""
    with wc._db() as c:
        charts = [dict(r) for r in c.execute("SELECT * FROM charts")]
        keep = {}
        for ch in charts:
            d = (ch["chart_date"] or "")[:10]
            if not re.match(r"^\d{4}-\d{2}-\d{2}$", d):              # "1958–2026" style labels are not this month
                continue
            if start and d < start.isoformat():
                continue
            if end and d > end:
                continue
            if sources and ch["source"] not in sources:
                continue
            if region and region not in (ch["continent"], ch["region_code"], ch["region"]):
                continue
            keep[ch["chart_id"]] = ch
        rows = []
        ids = list(keep)
        for i in range(0, len(ids), 500):
            part = ids[i:i + 500]
            rows += c.execute(f"SELECT chart_id, rank, title, artist, album, artwork, extra FROM chart_entries "
                              f"WHERE rank <= ? AND chart_id IN ({','.join('?' * len(part))})", [top] + part).fetchall()

    # every group that has charts in this period (for the picker), with song counts
    gsongs, labels = {}, {}
    songs = {}
    for r in rows:
        ch = keep[r["chart_id"]]
        gk, gl = _group_of(group, ch)
        labels[gk] = gl
        k = song_key(r["artist"], r["title"])
        if k.endswith("|"):
            continue
        gsongs.setdefault(gk, set()).add(k)
        s = songs.get(k)
        if s is None:
            s = songs[k] = {"key": k, "title": _clean_title(r["title"]) or r["title"], "artist": r["artist"], "album": r["album"] or "",
                            "artwork": r["artwork"] or "", "video_id": "", "best_rank": r["rank"], "groups": set(), "charts": []}
        if not s["artwork"] and r["artwork"]:
            s["artwork"] = r["artwork"]
        if '"video_id"' in (r["extra"] or "") and not s["video_id"]:
            m = re.search(r'"video_id":\s*"([\w-]{11})"', r["extra"])
            s["video_id"] = m.group(1) if m else ""
        s["best_rank"] = min(s["best_rank"], r["rank"])
        s["groups"].add(gk)
        s["charts"].append({"chart_id": r["chart_id"], "rank": r["rank"],
                            "label": f"{ch['region']} · {ch['source']} {ch['name']}"})

    groups = sorted(({"key": k, "label": labels[k], "songs": len(v)} for k, v in gsongs.items()), key=lambda g: -g["songs"])
    chosen = [s for s in (sets or []) if s in gsongs][:4]
    if all_sets:                                     # the crossover scatter: every group, every song
        chosen = [g["key"] for g in groups]
    if not chosen:                                   # default: the 3 biggest groups, plus CBC Music Top 20 when it is there
        chosen = [g["key"] for g in groups[:3]]
        if group == "source" and "CBC Music" in gsongs and "CBC Music" not in chosen:
            chosen.append("CBC Music")

    out = []
    for s in songs.values():
        mask = 1 if all_sets else sum(1 << i for i, g in enumerate(chosen) if g in s["groups"])
        if not mask:
            continue
        s = dict(s, mask=mask, groups=sorted(s["groups"]), n_charts=len(s["charts"]))
        s["charts"].sort(key=lambda x: x["rank"])
        s["charts"] = s["charts"][:40]
        out.append(s)
    wc._match(out)                                              # in_library / hdd_path
    out.sort(key=lambda s: (-bin(s["mask"]).count("1"), -len(s["groups"]) if all_sets else 0, -s["n_charts"], s["best_rank"]))
    if limit:
        out = out[:limit]
    regions = {}
    for s in out:
        regions[s["mask"]] = regions.get(s["mask"], 0) + 1
    return {"period": period, "since": start.isoformat() if start else None, "until": end or None, "group": group, "groups": groups,
            "sets": [{"key": k, "label": labels.get(k, k)} for k in chosen], "songs": out,
            "regions": regions, "charts_used": len(keep), "entries_used": len(rows)}


@bp.route("/api/charts/overlap")
def api_overlap():
    a = request.args
    sets = [x for x in (a.get("sets") or "").split(",") if x]
    sources = [x for x in (a.get("sources") or "").split(",") if x] or None
    try:
        top = max(1, min(200, int(a.get("top", 100))))
    except ValueError:
        top = 100
    df, dt = (a.get("from") or "")[:10], (a.get("to") or "")[:10]
    if not re.match(r"^(\d{4}-\d{2}-\d{2})?$", df) or not re.match(r"^(\d{4}-\d{2}-\d{2})?$", dt):
        df = dt = ""
    all_sets = a.get("all") == "1"
    try:
        limit = max(0, int(a.get("limit") or 0))
    except ValueError:
        limit = 0
    params = (a.get("period", "month"), a.get("group", "source"), tuple(sets), a.get("region", ""), top, tuple(sources or ()), df, dt, all_sets, limit)
    hit = _cache.get(params)
    if hit and time.time() - hit[0] < CACHE_SECS:
        return jsonify(hit[1])
    data = overlap(params[0], params[1], sets, params[3], top, sources, df, dt, all_sets, limit)
    _cache[params] = (time.time(), data)
    if len(_cache) > 50:
        _cache.pop(next(iter(_cache)))
    return jsonify(data)
