"""iHeartRadio stations: their public "recently played" list (no sign-in), turned into play-log rows.

  https://us.api.iheart.com/api/v3/live-meta/stream/{station id}/trackHistory?limit=2000
  → the station's last ~1,300–2,100 tracks (about 7 days), newest first, each with its start time (epoch seconds).
  iHeart ignores `offset`, so one request with a big `limit` is the whole history.

Station ids come from iHeart's search:  find("WHTZ") → [{"id": 1469, "call": "WHTZ", "name": "Z100"}].
radio_fetch.STATIONS names a station's id as "iheart": 1469; radio_fetch.station_day() calls day() for it.
"""
import datetime
import json
import logging
import time
import urllib.parse
import urllib.request
from zoneinfo import ZoneInfo

logger = logging.getLogger(__name__)
API = "https://us.api.iheart.com/api/v3"
USER_AGENT = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
TZ = ZoneInfo("America/Toronto")          # every play log is kept in Toronto time
_cache = {}                                # station id → (read at, rows): asking for several days costs one read
CACHE_S = 600


def _get(url, timeout=30):
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": USER_AGENT}), timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8", "ignore"))


def find(call_letters):
    """iHeart stations whose call letters match ("WHTZ" → Z100's id)."""
    q = urllib.parse.urlencode({"keywords": call_letters, "maxRows": 5, "bundle": "false", "station": "true", "artist": "false",
                                "track": "false", "playlist": "false", "podcast": "false"})
    st = (_get(f"{API}/search/all?{q}").get("results") or {}).get("stations") or []
    return [{"id": s["id"], "call": (s.get("callLetters") or "").split("-")[0], "name": s.get("name")} for s in st
            if (s.get("callLetters") or "").split("-")[0].upper() == call_letters.upper()]


def history(station_id):
    """The station's whole recently-played list (newest first), cached for 10 minutes."""
    hit = _cache.get(station_id)
    if hit and time.time() - hit[0] < CACHE_S:
        return hit[1]
    try:
        rows = _get(f"{API}/live-meta/stream/{station_id}/trackHistory?limit=2000").get("data") or []
    except Exception as e:
        logger.warning(f"iHeart station {station_id}: {e}")
        return hit[1] if hit else []
    _cache[station_id] = (time.time(), rows)
    return rows


def day(station_id, day_offset=0, album=""):
    """One Toronto-time day (0 = today, 1 = yesterday …) as play-log rows, oldest first."""
    from ingest.radio.radio_fetch import clean_text, norm_hour
    want = datetime.datetime.now(TZ).date() - datetime.timedelta(days=day_offset)
    out, seen = [], set()
    for x in history(station_id):
        ts = x.get("startTime")
        if not ts or not x.get("title") or not x.get("artist"):
            continue
        ts = ts / 1000 if ts > 1e11 else ts
        if datetime.datetime.fromtimestamp(ts, TZ).date() != want or (ts, x["title"]) in seen:
            continue
        seen.add((ts, x["title"]))
        out.append({"artist": clean_text(x["artist"]), "song_title": clean_text(x["title"]), "album": album or x.get("album") or "",
                    "play_date": want, "hour_played": norm_hour(None, ts), "broadcast_epoch": int(ts),
                    "cover_url": x.get("imagePath") or "", "itunes_url": "", "source": "iheart.com"})
    out.sort(key=lambda r: r["broadcast_epoch"])
    return out
