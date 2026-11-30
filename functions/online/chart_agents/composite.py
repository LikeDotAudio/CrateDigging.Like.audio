"""
🌐 World Composite — the world's charts merged into one: the same recording on many charts becomes one entry and is
scored for depth, authority and breadth (the cross-chart aggregation in the chart research the user shared).

  1. canonical keys  — NFKD + accents off, "(feat …)", "[Explicit]", "- Remastered" … stripped from the title; the
                       featured artists in a title join the artist set; artists split on & , feat ft x with / |,
                       "the " dropped, sorted into a token set.
  2. resolution Φ    — Jaro-Winkler on titles (≥ 0.72 gate) and Jaccard on the artist sets (≥ 0.50 floor):
                       Φ = 0.65·JW + 0.35·Jaccard; merged when Φ ≥ τ = 0.86. Two places on the same chart never merge.
  3. clusters        — Disjoint-Set Union (union-find with path compression): no chains of weak links.
  4. score Ψ         — per chart s = 100·(1 − (rank−1)/depth)^γ, γ = 1.5 (rank 1 = 100 on any depth);
                       Ψ = (Σ weight·s) · (1 + β·ln(charts)), β = 0.25 (breadth bonus).

Saved as the chart "composite:world" (top 100) with every placement kept in each entry's extra.
"""
import json
import math
import re
import time
import unicodedata

from . import store

TAU, GAMMA, BETA, ALPHA = 0.86, 1.5, 0.25, 0.65
# which charts take part, and how much each counts (market coverage and breadth of what it measures)
WEIGHTS = {
    "billboard:billboard-global-200": 1.50, "billboard:billboard-global-excl-us": 1.30, "billboard:hot100": 1.30,
    "uk:singles-chart": 1.20, "spotify:global-weekly": 1.20, "apple:us": 1.10, "mediatraffic:tracks": 1.00,
    "ytmusic:zz:top-100-music-videos": 1.00, "deezer:world": 0.90, "billboard-japan:hot100": 0.90,
    "oricon:singles-weekly": 0.80, "shazam:world-200": 0.90, "circle:digital-weekly": 0.80, "apple:gb": 0.80, "apple:ca": 0.70, "ytmusic:us:top-100-music-videos": 0.70,
}
_FEAT = re.compile(r"[\(\[]\s*(?:feat\.?|ft\.?|with)\s+([^\)\]]+)[\)\]]", re.I)
_NOISE = re.compile(r"\s*[\(\[][^\)\]]*(?:feat\.?|ft\.?|with |remaster|radio edit|clean|explicit|deluxe|bonus|version|edit|mix|from |official|video|audio|lyric|visuali[sz]er|live)[^\)\]]*[\)\]]", re.I)
_SPLIT = re.compile(r"\s*(?:&|,|\bfeat\.?\b|\bft\.?\b|\bwith\b|\bx\b|\+|/|\||\band\b)\s*", re.I)


def _norm(s):
    s = unicodedata.normalize("NFKD", s or "")
    s = "".join(c for c in s if not unicodedata.combining(c)).lower()
    s = re.sub(r"['’`]", "", s)
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9\s]", " ", s)).strip()


def clean_title(t):
    t = _NOISE.sub("", t or "")
    t = re.sub(r"\s+-\s+(?:remaster(?:ed)?|radio edit|single version|from\s+.*|official.*)$", "", t, flags=re.I)
    return _norm(t)


def artist_tokens(artist, title):
    feats = _FEAT.findall(title or "")
    toks = [re.sub(r"^the\s+", "", _norm(x)) for x in _SPLIT.split(" & ".join([artist or ""] + feats))]
    return sorted({x for x in toks if x})


def jaro_winkler(a, b):
    if a == b:
        return 1.0
    la, lb = len(a), len(b)
    if not la or not lb:
        return 0.0
    md = max(la, lb) // 2 - 1
    ma, mb = [False] * la, [False] * lb
    m = 0
    for i in range(la):
        for j in range(max(0, i - md), min(i + md + 1, lb)):
            if not mb[j] and a[i] == b[j]:
                ma[i] = mb[j] = True
                m += 1
                break
    if not m:
        return 0.0
    k = t = 0
    for i in range(la):
        if ma[i]:
            while not mb[k]:
                k += 1
            t += a[i] != b[k]
            k += 1
    j = (m / la + m / lb + (m - t / 2) / m) / 3
    p = 0
    for i in range(min(4, la, lb)):
        if a[i] != b[i]:
            break
        p += 1
    return j + p * 0.1 * (1 - j)


def jaccard(x, y):
    if not x and not y:
        return 1.0
    sx, sy = set(x), set(y)
    inter = len(sx & sy) + sum(0.9 for a in sx - sy if any(jaro_winkler(a, b) >= 0.92 for b in sy - sx))
    union = len(sx) + len(sy) - inter
    return min(1.0, inter / union) if union else 0.0


def similarity(a, b):
    jw = jaro_winkler(a["t"], b["t"])
    if jw < 0.72:
        return 0.0
    jc = jaccard(a["a"], b["a"])
    if jc < 0.50:
        return 0.0                                          # same title, different artist: different songs
    return ALPHA * jw + (1 - ALPHA) * jc


class DSU:
    def __init__(self, n):
        self.p = list(range(n))

    def find(self, i):
        while self.p[i] != i:
            self.p[i] = self.p[self.p[i]]
            i = self.p[i]
        return i

    def union(self, i, j):
        ri, rj = self.find(i), self.find(j)
        if ri != rj:
            self.p[rj] = ri


def build(top=100):
    t0 = time.time()
    charts, raw = store.load(list(WEIGHTS))
    rows = []
    for e in raw:
        if store.extra(e).get("kind") in ("album", "artist"):
            continue
        rows.append({"chart": e["chart_id"], "rank": e["rank"], "title": e["title"], "artist": e["artist"], "artwork": e["artwork"],
                     "url": e["url"], "t": clean_title(e["title"]), "a": artist_tokens(e["artist"], e["title"])})
    depth = {cid: max([r["rank"] for r in rows if r["chart"] == cid] or [100]) for cid in charts}
    n = len(rows)
    dsu = DSU(n)
    exact = {}
    for i, r in enumerate(rows):                            # exact canonical key first (cheap), fuzzy across the rest
        k = r["t"] + "|" + ",".join(r["a"])
        if k in exact:
            dsu.union(exact[k], i)
        else:
            exact[k] = i
    reps = list(exact.values())
    for x in range(len(reps)):
        for y in range(x + 1, len(reps)):
            i, j = reps[x], reps[y]
            if rows[i]["chart"] != rows[j]["chart"] and similarity(rows[i], rows[j]) >= TAU:
                dsu.union(i, j)
    clusters = {}
    for i in range(n):
        clusters.setdefault(dsu.find(i), []).append(rows[i])
    scored = []
    for members in clusters.values():
        best = {}
        for m in members:                                   # one place per chart (its best)
            if m["chart"] not in best or m["rank"] < best[m["chart"]]["rank"]:
                best[m["chart"]] = m
        total, places = 0.0, []
        for cid, m in best.items():
            d = depth.get(cid) or 100
            s = 100 * (1 - (min(m["rank"], d) - 1) / d) ** GAMMA
            total += WEIGHTS[cid] * s
            places.append({"chart": cid, "label": f"{charts[cid]['region']} · {charts[cid]['source']} {charts[cid]['name']}",
                           "rank": m["rank"], "points": round(s, 1)})
        psi = total * (1 + BETA * math.log(len(best)))
        lead = max(members, key=lambda m: WEIGHTS[m["chart"]])
        places.sort(key=lambda p: p["rank"])
        scored.append({"title": lead["title"], "artist": lead["artist"], "artwork": next((m["artwork"] for m in members if m["artwork"]), ""),
                       "url": lead["url"], "score": round(psi, 1), "charts": len(best), "places": places,
                       "variants": sorted({f"{m['title']} — {m['artist']}" for m in members})[:8]})
    if len(charts) < 3 or not rows:
        return {"charts": len(charts), "places": n, "skipped": "too few charts to build a composite — kept the last one"}
    scored.sort(key=lambda s: -s["score"])
    entries = [{"rank": i + 1, "title": s["title"], "artist": s["artist"], "album": "", "url": s["url"], "artwork": s["artwork"],
                "extra": {"score": s["score"], "charts": s["charts"], "places": s["places"], "variants": s["variants"]}}
               for i, s in enumerate(scored[:top])]
    store.save("composite:world", "CrateDigging", "world", "Worldwide", "🌐 World Composite", time.strftime("%Y-%m-%d"), entries)
    return {"charts": len(charts), "places": n, "songs": len(clusters), "merged": n - len(clusters), "saved": len(entries), "secs": round(time.time() - t0, 2)}
