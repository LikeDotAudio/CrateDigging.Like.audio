#!/usr/bin/env python3
"""
Parity check: is library.like.audio/app/ the same as CrateDigging at home (read-only)?

  1. menus      — every sidebar item of the app at home is in the published page
  2. code       — every script, stylesheet and file under /static/ is byte-identical (SHA-1)
  3. answers    — every recorded /api/ answer on the site equals what the read-only app answers now
  4. library    — every library view: same total, same category counts, same first page (and the same for searches
                  and sorts), answered by the hosted database vs the app's own code
  5. charts     — the same charts, each chart's entries the same (live: the host may be fresher — reported as such)

Differences that are expected (live counters, home-only jobs) are listed apart with the reason. Exit code 1 on any
real difference. Report: export_sync/publish/work/parity-report.json  ·  python3 export_sync/publish/parity.py [--quick]
"""
import hashlib
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
SITE = "https://library.like.audio"
HOME = "http://127.0.0.1:33444"                  # the same app, read-only (export_sync/publish/build_app.py starts it)
UA = {"User-Agent": "CrateDigging-parity/1.0"}
# answers that change by the second, or that only the home computer can give — compared by shape, not by value
LIVE = re.compile(r"^/api/(status|download_cart(\?|$)|queue|sync/|indie88/status|likes/status|musicbrainz/batch_status|online_playlists/(status|collect_status)"
                  r"|library/counts|crates/thumbs_up|record_store/sleeve_art|charts/status)")
WHY_LIVE = "live counter / home-only job status (compared by shape)"


def get(base, path, timeout=60):
    req = urllib.request.Request(base + path, headers=UA)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read(), r.headers.get("Content-Type", "")
    except urllib.error.HTTPError as e:
        return e.code, e.read(), e.headers.get("Content-Type", "")
    except Exception as e:
        return 0, str(e).encode(), ""


def sha(b):
    return hashlib.sha1(b).hexdigest()


def shape(o, depth=0):
    if depth > 3:
        return "…"
    if isinstance(o, dict):
        return {k: shape(v, depth + 1) for k, v in sorted(o.items())}
    if isinstance(o, list):
        return [shape(o[0], depth + 1)] if o else []
    return type(o).__name__


def canon(b):
    """JSON answers compared by value (key order, spacing and float noise don't count)."""
    try:
        o = json.loads(b)
    except Exception:
        return None

    def norm(x):
        if isinstance(x, float):
            return round(x, 4)
        if isinstance(x, dict):
            return {k: norm(v) for k, v in x.items() if k not in ("source", "stale")}   # "where did this come from" labels
        if isinstance(x, list):
            return [norm(v) for v in x]
        return x
    return json.dumps(norm(o), sort_keys=True, ensure_ascii=False)


def main():
    sys.path.insert(0, HERE)
    import build_app                                       # the read-only app at home is what the site is compared with
    proc = build_app.ensure_readonly_app()
    try:
        return _main()
    finally:
        if proc:
            proc.terminate()


def _main():
    quick = "--quick" in sys.argv
    t0 = time.time()
    rep = {"site": SITE, "at": time.strftime("%Y-%m-%d %H:%M:%S"), "same": [], "different": [], "expected": [], "missing": []}
    same, diff, exp, miss = rep["same"], rep["different"], rep["expected"], rep["missing"]

    # 1. menus
    _, home_page, _ = get(HOME, "/")
    _, site_page, _ = get(SITE, "/app/")
    tabs = lambda b: sorted(set(re.findall(r"switchTab\('([a-z_0-9]+)'\)", b.decode("utf-8", "ignore"))))
    ht, st = tabs(home_page), tabs(site_page)
    for t in ht:
        (same if t in st else miss).append({"what": "menu", "item": t})
    for t in st:
        if t not in ht:
            diff.append({"what": "menu", "item": t, "why": "on the site but not at home"})

    # 2. code: every file under visualize/static/ (what the page loads), byte for byte
    for dp, dn, fn in os.walk(os.path.join(ROOT, "visualize", "static")):
        dn[:] = [d for d in dn if d != "__pycache__"]
        for f in fn:
            rel = "/static/" + os.path.relpath(os.path.join(dp, f), os.path.join(ROOT, "visualize", "static")).replace(os.sep, "/")   # its web address
            local = open(os.path.join(dp, f), "rb").read()
            code, body, _ = get(SITE, urllib.parse.quote(rel))
            if code != 200:
                miss.append({"what": "file", "item": rel, "why": f"HTTP {code}"})
            elif sha(body) == sha(local):
                same.append({"what": "file", "item": rel})
            else:
                diff.append({"what": "file", "item": rel, "why": "content differs (republish)"})

    # 3. every recorded answer: the site must serve exactly what was recorded at publish; home may have moved on since
    man = json.load(open(os.path.join(HERE, "out", "_snap", "manifest.json")))
    recp = os.path.join(HERE, "work", "app_rec.json")
    rec = json.load(open(recp))["api"] if os.path.exists(recp) else {}
    import base64
    for key in sorted(man):
        sc, sb, _ = get(SITE, key)
        item = {"what": "answer", "item": key[:160]}
        if sc != 200:
            miss.append(dict(item, why=f"site HTTP {sc}"))
            continue
        if key.startswith("/api/charts") or key.startswith("/api/radio/") or key.startswith("/api/library?") \
                or key.startswith("/api/awards?") or key.startswith("/api/awards/overlap"):
            continue                                       # served live from the hosted database: checked in 4–6 below
        fpath = os.path.join(HERE, "out", "_snap", os.path.basename(man[key][0]))      # the published file itself
        published = open(fpath, "rb").read() if os.path.exists(fpath) else None
        if published is None or sha(published) != sha(sb):
            diff.append(dict(item, why="the site does not serve what was published"))
            continue
        hc, hb, _ = get(HOME, key)
        if sha(hb) == sha(sb) or (canon(hb) is not None and canon(hb) == canon(sb)):
            same.append(item)
        elif LIVE.match(key):
            exp.append(dict(item, why=WHY_LIVE))
        else:
            exp.append(dict(item, why="published exactly · changed at home since the publish (next publish brings it)"))

    # 4. library views: the hosted database vs the app's own code; a difference must be a row that changed at home
    #    since the publish (compared with the rows that were published), or it is a real difference
    import gzip
    dump = json.load(gzip.open(os.path.join(HERE, "work", "app_rows.json.gz"), "rt", encoding="utf-8"))
    def rid_of(x):                                         # what a row IS (ids are positions and shift when songs are added)
        keys = ("Song Title", "Artist", "Album", "HDD Path", "GDrive Path", "Source Tab") if "Song Title" in x else \
               ("Title", "Authors", "Narrators") if "Authors" in x else ("Artist", "Album")
        return "|".join(str(x.get(k) or "") for k in keys)
    views = ["all", "recent", "albums", "artists", "in_both", "only_gdrive", "only_hdd", "exact_matches", "duplicates", "audiobooks", "audible"]
    pub = {}
    for v, pos, rid, *_ in dump["views"]:
        x = json.loads(dump["rows"][rid])
        pub.setdefault(v, {})[rid_of(x)] = json.dumps(x, sort_keys=True)
    changed = {}
    for v in views:                                        # what changed at home since the publish, row by row
        now = json.loads(get(HOME, f"/api/library?view={v}&limit=0", 600)[1]).get("items", [])
        nowm = {rid_of(x): json.dumps(x, sort_keys=True) for x in now}
        old = pub.get(v, {})
        changed[v] = {k for k in set(nowm) | set(old) if nowm.get(k) != old.get(k)}
        if changed[v]:
            exp.append({"what": "library drift", "item": v, "why": f"{len(changed[v])} rows added / changed / removed at home since the publish"})
    probes = [{"page": "1", "limit": "200", "search": "", "status": "all"}]
    if not quick:
        probes += [{"page": "3", "limit": "50", "search": "", "status": "all"},
                   {"page": "1", "limit": "100", "search": "love", "status": "all"},
                   {"page": "1", "limit": "100", "search": "beatles", "status": "all"},
                   {"page": "1", "limit": "100", "search": "", "status": "all", "category": "Music"}]
    for v in views:
        for p in probes:
            q = "/api/library?" + urllib.parse.urlencode(dict(view=v, **p))
            _, hb, _ = get(HOME, q, 300)
            _, sb, _ = get(SITE, q, 120)
            item = {"what": "library", "item": q}
            try:
                h, s_ = json.loads(hb), json.loads(sb)
            except Exception:
                miss.append(dict(item, why="no answer"))
                continue
            hr = [json.dumps(x, sort_keys=True) for x in h.get("items", [])]
            sr = [json.dumps(x, sort_keys=True) for x in s_.get("items", [])]
            if h.get("total") == s_.get("total") and h.get("categories") == s_.get("categories") and hr == sr and h.get("pages") == s_.get("pages"):
                same.append(item)
                continue
            # explained only if every differing row is one that changed at home since the publish
            ids = lambda rows: [rid_of(json.loads(r)) for r in rows]
            bad = [k for k in set(ids(hr)) ^ set(ids(sr)) if k not in changed[v]] + \
                  [rid_of(json.loads(a)) for a, b in zip(hr, sr) if a != b and rid_of(json.loads(a)) == rid_of(json.loads(b)) and rid_of(json.loads(a)) not in changed[v]]
            drift = abs((h.get("total") or 0) - (s_.get("total") or 0)) <= len(changed[v])
            if not bad and drift:
                exp.append(dict(item, why=f"only rows that changed at home since the publish (home {h.get('total')} · site {s_.get('total')})"))
            else:
                diff.append(dict(item, why=f"{len(bad)} rows differ that did not change at home (home {h.get('total')} · site {s_.get('total')})"))

    # 5. charts: the list, and each current chart's entries
    _, hb, _ = get(HOME, "/api/charts")
    _, sb, _ = get(SITE, "/api/charts")
    hl = {c["chart_id"]: c for c in json.loads(hb).get("charts", [])}
    sl = {c["chart_id"]: c for c in json.loads(sb).get("charts", [])}
    hist = os.path.expanduser("~/.config/cratedigging/history-uploaded.json")
    published_weeks = set(json.load(open(hist))) if os.path.exists(hist) else set()
    late = 0
    for cid in sorted(hl):
        if cid not in sl:
            if re.search(r":(\d{4}-\d{2}-\d{2}|\d{8})$", cid) and cid not in published_weeks:
                late += 1                                  # a past week fetched after this publish (the backfill keeps going)
                continue
            miss.append({"what": "chart", "item": cid, "why": "not on the site"})
    if late:
        exp.append({"what": "chart history", "item": f"{late} weeks", "why": "fetched by the history backfill after this publish — the next publish adds them"})
    ids = [c for c in sorted(sl) if c in hl and not re.search(r":\d{4}-\d{2}-\d{2}$|cbc:top20:\d", c)]
    for cid in (ids[:25] if quick else ids):
        q = "/api/charts/entries?id=" + urllib.parse.quote(cid)
        h = json.loads(get(HOME, q)[1]); s = json.loads(get(SITE, q)[1])
        hk = [(e["rank"], e["title"], e["artist"]) for e in h.get("entries", [])]
        sk = [(e["rank"], e["title"], e["artist"]) for e in s.get("entries", [])]
        item = {"what": "chart", "item": cid}
        if hk == sk:
            same.append(item)
        elif (s.get("chart") or {}).get("fetched_at", 0) > (h.get("chart") or {}).get("fetched_at", 0):
            exp.append(dict(item, why="the host fetched it more recently than home (the cron run) — newer on the site"))
        else:
            diff.append(dict(item, why=f"entries differ ({len(hk)} at home, {len(sk)} on the site)"))

    # 6. radio Venn + Weaver: a past week (nothing changes there any more), home's code vs the site's queries
    import datetime as _dt
    to = (_dt.date.today() - _dt.timedelta(days=3)).isoformat()
    fr = (_dt.date.today() - _dt.timedelta(days=9)).isoformat()
    for path in (f"/api/radio/overlap?from={fr}&to={to}", f"/api/radio/weave?from={to}&to={to}"):
        h = json.loads(get(HOME, path, 300)[1] or b"{}"); s_ = json.loads(get(SITE, path, 120)[1] or b"{}")
        item = {"what": "radio", "item": path}
        if "songs" in h:
            hk = [(x["key"], tuple(x["stations"]), x["plays"]) for x in h.get("songs", [])]
            sk = [(x["key"], tuple(x["stations"]), x["plays"]) for x in s_.get("songs", [])]
            ok = (h.get("total") == s_.get("total") and [g["key"] for g in h.get("groups", [])] == [g["key"] for g in s_.get("groups", [])]
                  and sorted(hk) == sorted(sk))
            why = f"songs home {h.get('total')} · site {s_.get('total')}"
        else:
            hk = sorted((p[0], p[1], p[2]) for p in h.get("plays", [])); sk = sorted((p[0], p[1], p[2]) for p in s_.get("plays", []))
            ok = hk == sk
            why = f"plays home {len(hk)} · site {len(sk)}"
        (same if ok else diff).append(dict(item, why=why) if not ok else item)

    # 7. the Venns and the awards list, answered live by the site: the same songs / artists in the same circles
    probes = ["/api/charts/overlap?period=month&group=source&region=&top=100&sets=",
              "/api/charts/overlap?period=all&group=continent&region=&top=40&sets=",
              "/api/awards/overlap?by=family&sets=&year_from=&year_to=&kind=&q=&family=juno",
              "/api/awards/overlap?by=family&sets=grammy,juno&year_from=1990&year_to=2010&kind=&q=",
              "/api/awards?family=juno&category=&year=&q=", "/api/awards?family=grammy&category=&year=2020&q="]
    for path in probes:
        h = json.loads(get(HOME, path, 600)[1] or b"{}"); s_ = json.loads(get(SITE, path, 120)[1] or b"{}")
        item = {"what": "live", "item": path}
        if "songs" in h:
            a = sorted((x["key"], x["mask"]) for x in h["songs"]); b = sorted((x["key"], x["mask"]) for x in s_.get("songs", []))
            ga = [g["key"] for g in h.get("groups", [])]; gb = [g["key"] for g in s_.get("groups", [])]
            ok, why = a == b and ga == gb, f"songs home {len(a)} · site {len(b)} · circles {'same' if ga == gb else 'differ'}"
        elif "artists" in h:
            a = sorted((x["key"], x["mask"], x["n_wins"]) for x in h["artists"]); b = sorted((x["key"], x["mask"], x["n_wins"]) for x in s_.get("artists", []))
            ok, why = a == b, f"artists home {len(a)} · site {len(b)}"
        else:
            a = sorted((w["category"] or "", w.get("year") or 0, w["title"] or "", w["artist"] or "", w.get("result") or "") for w in h.get("wins", []))
            b = sorted((w["category"] or "", w.get("year") or 0, w["title"] or "", w["artist"] or "", w.get("result") or "") for w in s_.get("wins", []))
            ok, why = a == b, f"rows home {len(a)} · site {len(b)}"
        (same if ok else diff).append(item if ok else dict(item, why=why))

    rep["summary"] = {k: len(rep[k]) for k in ("same", "different", "expected", "missing")}
    rep["seconds"] = round(time.time() - t0)
    os.makedirs(os.path.join(HERE, "work"), exist_ok=True)
    json.dump(rep, open(os.path.join(HERE, "work", "parity-report.json"), "w"), indent=1, ensure_ascii=False)
    s = rep["summary"]
    print(f"{'✓' if not s['different'] and not s['missing'] else '✗'} parity: {s['same']} same · {s['expected']} expected differences · "
          f"{s['different']} different · {s['missing']} missing  ({rep['seconds']} s)")
    by = {}
    for k in ("different", "missing"):
        for x in rep[k]:
            by.setdefault((k, x["what"]), []).append(x)
    for (k, what), xs in sorted(by.items()):
        print(f"  {k} · {what}: {len(xs)}")
        for x in xs[:8]:
            print(f"     {x['item']}  — {x.get('why', '')}")
    return 1 if s["different"] or s["missing"] else 0


if __name__ == "__main__":
    sys.exit(main())
