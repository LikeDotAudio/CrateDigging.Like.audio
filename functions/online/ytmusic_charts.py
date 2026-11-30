"""
YouTube Music charts — the charts page of music.youtube.com, stored in World Charts (charts.db) like every other source.

For each country: one request for the charts page (it lists that country's chart playlists: Top 100 Music Videos,
Daily Top Music Videos, Trending 20, Top 100 Live Performances, Top songs where YouTube has them …), then one request
per chart playlist for its entries. Entries carry the YouTube video id, so playing / submitting them needs no search.

Gentle by design: public pages, no sign-in, one request at a time ~1.5 s apart, and each country at most once a day
(a chart fetched today is not fetched again). Default countries: Canada, Global, United States, United Kingdom.

  fetch_country(cc)          one country (cc = ISO code, 'zz' = Global)
  fetch_all(countries=None)  the default set (or the ones given)
  list_countries()           every country YouTube Music has charts for (from the page's own picker)
"""
import json
import re
import time

import requests

from functions.online import world_charts as wc

API = "https://music.youtube.com/youtubei/v1/browse?prettyPrint=false"
CLIENT = {"clientName": "WEB_REMIX", "clientVersion": "1.20261120.01.00", "hl": "en"}
HEADERS = {"Content-Type": "application/json", "Origin": "https://music.youtube.com",
           "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"}
DEFAULT_COUNTRIES = ["ca", "zz", "us", "gb"]
GAP = 1.5
_last = [0.0]


def _browse(body, gl="CA"):
    wait = _last[0] + GAP - time.time()
    if wait > 0:
        time.sleep(wait)
    _last[0] = time.time()
    r = requests.post(API, headers=HEADERS, timeout=30,
                      json=dict(body, context={"client": dict(CLIENT, gl=gl.upper() if gl != "zz" else "US")}))
    r.raise_for_status()
    return r.json()


def _walk(o, key):
    """Every dict found under `key` anywhere in a response."""
    if isinstance(o, dict):
        for k, v in o.items():
            if k == key:
                yield v
            else:
                yield from _walk(v, key)
    elif isinstance(o, list):
        for x in o:
            yield from _walk(x, key)


def _text(t):
    return "".join(r.get("text", "") for r in (t or {}).get("runs", []))


def list_countries():
    j = _browse({"browseId": "FEmusic_charts"})
    return [_text(o.get("title")) for o in _walk(j, "musicMultiSelectMenuItemRenderer")]


def _chart_playlists(cc):
    j = _browse({"browseId": "FEmusic_charts", "formData": {"selectedValues": [cc.upper() if cc != "zz" else "ZZ"]}}, cc)
    out = []
    for r in _walk(j, "musicTwoRowItemRenderer"):
        bid = ((r.get("navigationEndpoint") or {}).get("browseEndpoint") or {}).get("browseId", "")
        name = _text(r.get("title"))
        if bid.startswith("VL") and name:
            out.append((name, bid))
    return out


def _entries(bid, cc):
    j = _browse({"browseId": bid}, cc)
    out = []
    for it in _walk(j, "musicResponsiveListItemRenderer"):
        cols = [_text(c.get("musicResponsiveListItemFlexColumnRenderer", {}).get("text")) for c in it.get("flexColumns", [])]
        vid = (it.get("playlistItemData") or {}).get("videoId")
        if not vid or not cols or not cols[0]:
            continue
        thumbs = next(iter(_walk(it.get("thumbnail") or {}, "thumbnails")), []) or []
        art = thumbs[-1]["url"] if thumbs else f"https://i.ytimg.com/vi/{vid}/hqdefault.jpg"
        artist = re.split(r"\s+(?:&|,|x|feat\.?|ft\.?)\s+", cols[1])[0] if len(cols) > 1 else ""
        third = cols[2] if len(cols) > 2 else ""
        is_views = bool(re.search(r"\b(views?|plays?)\b", third, re.I))
        out.append({"rank": len(out) + 1, "title": cols[0], "artist": cols[1] if len(cols) > 1 else "",
                    "album": "" if is_views else third, "url": f"https://music.youtube.com/watch?v={vid}", "artwork": art,
                    "extra": {"video_id": vid, "main_artist": artist, "views": third if is_views else ""}})
    return out


def _fresh_today(chart_id):
    try:
        with wc._db() as c:
            row = c.execute("SELECT fetched_at FROM charts WHERE chart_id = ?", (chart_id,)).fetchone()
        return bool(row) and time.strftime("%Y-%m-%d", time.localtime(row[0])) == time.strftime("%Y-%m-%d")
    except Exception:
        return False


def _slug(name):
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


def fetch_country(cc):
    cc = cc.lower()
    region = "Global" if cc == "zz" else wc.APPLE_COUNTRIES.get(cc, cc.upper())
    saved = 0
    for name, bid in _chart_playlists(cc):
        short = re.sub(r"\s*[-–]?\s*(?:%s|Global)\s*$" % re.escape(region), "", name).strip() or name
        cid = f"ytmusic:{cc}:{_slug(short)}"
        if _fresh_today(cid):
            continue
        entries = _entries(bid, cc)
        if entries:
            wc._save(cid, "YouTube Music", "world" if cc == "zz" else cc, region, short, time.strftime("%Y-%m-%d"), entries)
            saved += 1
    return saved


def fetch_all(countries=None):
    n = 0
    for cc in countries or DEFAULT_COUNTRIES:
        n += fetch_country(cc)
    return n
