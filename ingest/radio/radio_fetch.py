"""
Radio fetchers with no database: CBC Listen playlogs per show and day, Indie88 (SoCast, with OnlineRadioBox as the
fallback). The app saves what they return into PostgreSQL (cbc_playlogs.py, indie88_capture.py); the host cron
(export_sync/publish/host_cron/run_agents.py) saves the same rows into the hosted MariaDB. One fetcher, two places to keep it.
"""
import datetime
import html
import json
import logging
import re
import urllib.request
from typing import Any, Dict, List

import requests

from process.text_case import smart_title

logger = logging.getLogger("radio_fetch")

SHOWS_CONFIG = {
    "Mornings": {"id": "280", "color": "#f59e0b", "icon": "🌅"},
    "Drive": {"id": "259", "color": "#3b82f6", "icon": "🚗"},
    "Nightstream": {"id": "284", "color": "#8b5cf6", "icon": "🌙"},
    "After Dark": {"id": "1051", "color": "#ec4899", "icon": "🌌"},
    "CBC Music Top 20": {"id": "213", "color": "#ef4444", "icon": "🏆"},
    "Indie88": {"id": "indie88", "color": "#38bdf8", "icon": "🎸"},
    "CBC Radio 3": {"id": "r3", "color": "#06b6d4", "icon": "🍁"},
    "CBC Radio 3 Classic": {"id": "r3_classic", "color": "#06b6d4", "icon": "🍁"},
    "SIRIUS-R3-CLASSIC": {"id": "r3_classic", "color": "#06b6d4", "icon": "🍁"},
    "Boom 97.3": {"id": "chbm", "color": "#f59e0b", "icon": "💥"},
    "Q107": {"id": "cilq", "color": "#ef4444", "icon": "🤘"},
    "CHUM 104.5": {"id": "chum", "color": "#a855f7", "icon": "📻"},
    "QC Indie": {"id": "qcindie", "color": "#22c55e", "icon": "🌾"},
    "Rock 102": {"id": "rock102", "color": "#64748b", "icon": "🎸"},
    "Prog Frog": {"id": "progfrog", "color": "#84cc16", "icon": "🐸"},
    "101.3 Giant FM": {"id": "ckot", "color": "#0ea5e9", "icon": "🗻"},
    "X 92.9": {"id": "x", "color": "#e11d48", "icon": "❌"},
    "Mix 97.1": {"id": "cigl", "color": "#d946ef", "icon": "🎶"},
    "The Fox 99.9": {"id": "cfgx", "color": "#f97316", "icon": "🦊"},
}


CANADIAN_ARTISTS = {
    'the weeknd', 'drake', 'justin bieber', 'celine dion', 'shania twain', 'joni mitchell',
    'neil young', 'leonard cohen', 'rush', 'the tragically hip', 'charlotte cardin',
    'tegan and sara', 'feist', 'arcade fire', 'alessia cara', 'shawn mendes', 'bryan adams',
    'alanis morissette', 'sarah mclachlan', 'avril lavigne', 'carly rae jepsen', 'michael buble',
    'gordon lightfoot', 'deadmau5', 'kaytranada', 'mac demarco', 'wyatt c. louis', 'nuela charles',
    'odario', 'dawn pemberton', 'badbadnotgood', 'metric', 'city and colour', 'broken social scene',
    'k-os', 'daniel caesar', 'jessie reyez', 'jonita gandhi', 'fxrrvst', 'chad vangaalen',
    'kiesza', 'the guess who', 'lights', 'tanya tagaq', 'simple plan', 'sum 41', 'billy talent'
}

USER_AGENT = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
SOCAST_API_URL = "https://www.indie88.com/api/v1/music/broadcastHistory"
SOCAST_PLAYER_ID = "3446"
ORB_BASE_URL = "https://onlineradiobox.com/ca/cind/playlist"


def norm_hour(hour, epoch=None):
    """One way to write when a song played: "HH:MM AM/PM" (CBC's own style). From the broadcast time when we have it
    (Toronto time — the stations' time), else parsed from "10:58", "10:58 AM" or "22:58"; "" when unknown ("Live")."""
    if epoch:
        try:
            ts = float(epoch)
            ts = ts / 1000 if ts > 1e11 else ts                          # CBC sends milliseconds, SoCast seconds
            try:
                from zoneinfo import ZoneInfo
                return datetime.datetime.fromtimestamp(ts, ZoneInfo("America/Toronto")).strftime("%I:%M %p")
            except Exception:
                return datetime.datetime.fromtimestamp(ts).strftime("%I:%M %p")
        except (TypeError, ValueError):
            pass
    m = re.match(r"^\s*(\d{1,2}):(\d{2})\s*([AaPp][Mm])?", str(hour or ""))
    if not m:
        return ""
    h, mi, ap = int(m.group(1)), m.group(2), (m.group(3) or "").upper()
    if not ap:
        ap = "PM" if h >= 12 else "AM"
        h = h - 12 if h > 12 else (12 if h == 0 else h)
    return f"{h:02d}:{mi} {ap}"


def clean_text(s):
    """Titles and names as people write them: HTML codes (&#39; &amp;) turned back into characters."""
    return html.unescape(html.unescape(str(s or ""))).strip()


def play_key(show, day, hour, title, artist, epoch=None):
    """Same play = same key, at home (export_sync/publish/build_db.py) and on the host (export_sync/publish/host_cron/run_agents.py):
    the same show, day, minute, title and artist, however each source wrote the time or the apostrophes."""
    import hashlib
    parts = (show, day, norm_hour(hour, epoch) or str(hour or ""), clean_text(title), clean_text(artist))
    return hashlib.sha1("|".join(str(x or "").strip().lower() for x in parts).encode()).hexdigest()


def _season(m):
    return "Winter" if m in (12, 1, 2) else ("Spring" if m in (3, 4, 5) else ("Summer" if m in (6, 7, 8) else "Fall"))


def fetch_cbc_day(show_name: str, target_date: datetime.date) -> Dict[str, Any]:
    """One show's playlog for one day from the CBC Listen API → {status, web_url, plays: [ {…} ]} (Title Case)."""
    show_cfg = SHOWS_CONFIG.get(show_name)
    show_id = show_cfg["id"] if show_cfg else "280"
    date_str = target_date.strftime("%Y%m%d")
    pretty_date = target_date.strftime("%A, %B %d, %Y")
    api_url = f"https://www.cbc.ca/listen/api/v1/shows/1/{show_id}/playlogs/day/{date_str}?withWebURL=true&locationKey=toronto&xcountry=INT"
    resp = requests.get(api_url, headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
                                          "Accept": "application/json"}, timeout=12)
    if resp.status_code == 404:
        return {"status": 404, "plays": [], "web_url": ""}
    if resp.status_code != 200:
        return {"status": resp.status_code, "plays": [], "web_url": ""}
    data = resp.json().get("data", {}) or {}
    plays = []
    for t in data.get("tracks", []) or []:
        raw_time = t.get("broadcastedTime")
        played_time = "Unknown Time"
        if raw_time:
            try:
                played_time = datetime.datetime.fromtimestamp(raw_time / 1000.0).strftime("%I:%M %p")
            except Exception:
                pass
        title = (t.get("title") or "Unknown Title").strip()
        artist = (t.get("artists") or t.get("artist") or "Unknown Artist").strip()
        album = (t.get("album") or "").strip()
        composers = (t.get("composers") or "").strip()
        is_cancon = (artist.lower() in CANADIAN_ARTISTS) or ("canada" in artist.lower()) or ("canada" in album.lower())
        # Playlogs arrive in ALL CAPS: store titles / artists / albums in Title Case
        plays.append({"show_name": show_name, "play_date": target_date, "date_played_raw": pretty_date, "hour_played": played_time,
                      "song_title": smart_title(title), "artist": smart_title(artist), "album": smart_title(album),
                      "composers": smart_title(composers), "broadcast_epoch": raw_time, "is_cancon": is_cancon,
                      "season": _season(target_date.month), "play_year": target_date.year, "play_month": target_date.month,
                      "raw": t})
    return {"status": 200, "plays": plays, "web_url": data.get("webURL") or ""}


# Commercial stations with a public playlist: SoCast (the station's own site) or OnlineRadioBox (orb).
# key: show name in the radio playlists · station: the code stored with each play
STATIONS = {
    "Indie88": {"station": "INDIE88", "call": "CIND", "socast": ("https://www.indie88.com", "3446"), "orb": "cind", "icon": "🎸", "color": "#38bdf8"},
    "Boom 97.3": {"station": "CHBM", "call": "CHBM", "socast": ("https://www.boom973.com", "749"), "orb": None, "icon": "💥", "color": "#f59e0b"},
    "Q107": {"station": "CILQ", "call": "CILQ", "socast": None, "orb": "cilq", "icon": "🤘", "color": "#ef4444"},
    "CHUM 104.5": {"station": "CHUM", "call": "CHUM", "socast": None, "orb": "chum", "icon": "📻", "color": "#a855f7"},
    "QC Indie": {"station": "QCINDIE", "call": "online", "socast": None, "orb": "qcindiecom", "icon": "🌾", "color": "#22c55e"},
    "Rock 102": {"station": "CJDJ", "call": "CJDJ", "socast": None, "orb": "rock102", "icon": "🎸", "color": "#64748b"},
    "Prog Frog": {"station": "PROGFROG", "call": "online", "socast": None, "orb": "progfrog", "icon": "🐸", "color": "#84cc16"},
    "101.3 Giant FM": {"station": "CKOT", "call": "CKOT", "socast": None, "orb": "ckot", "icon": "🗻", "color": "#0ea5e9"},
    "X 92.9": {"station": "CFEX", "call": "CFEX", "socast": None, "orb": "x", "icon": "❌", "color": "#e11d48"},
    "Mix 97.1": {"station": "CIGL", "call": "CIGL", "socast": None, "orb": "cigl", "icon": "🎶", "color": "#d946ef"},
    "The Fox 99.9": {"station": "CFGX", "call": "CFGX", "socast": None, "orb": "cfgx", "icon": "🦊", "color": "#f97316"},
    # USA (OnlineRadioBox US)
    "Magic 106.7": {"station": "WMJX", "socast": None, "orb": "us/wmjx", "icon": "✨", "color": "#c084fc", "country": "US", "city": "Boston"},
    "Easy 93.1": {"station": "WFEZ", "socast": None, "orb": "us/wfez", "icon": "🌴", "color": "#2dd4bf", "country": "US", "city": "Miami"},
    "KOSI 101.1": {"station": "KOSI", "socast": None, "orb": "us/kosi", "icon": "🏔", "color": "#93c5fd", "country": "US", "city": "Denver"},
    "Q99.7": {"station": "WWWQ", "socast": None, "orb": "us/wwwq", "icon": "🍑", "color": "#fb7185", "country": "US", "city": "Atlanta"},
    "95.5 KLOS": {"station": "KLOS", "socast": None, "orb": "us/klos", "icon": "🎸", "color": "#b91c1c", "country": "US", "city": "Los Angeles"},
    "106.7 KROQ": {"station": "KROQ", "socast": None, "orb": "us/kroq", "icon": "🌀", "color": "#facc15", "country": "US", "city": "Los Angeles"},
    "101 WKQX": {"station": "WKQX", "socast": None, "orb": "us/wkqx", "icon": "🌬", "color": "#60a5fa", "country": "US", "city": "Chicago"},
    "KISW 99.9": {"station": "KISW", "socast": None, "orb": "us/kisw", "icon": "🤘", "color": "#78716c", "country": "US", "city": "Seattle"},
    "KEXP 90.3": {"station": "KEXP", "socast": None, "orb": "us/kexpfm", "icon": "🎧", "color": "#f472b6", "country": "US", "city": "Seattle"},
}
# USA, asked for but OnlineRadioBox's playlist is empty (mostly iHeart / Audacy stations): WLTW, KOST, WBEB, KOIT,
# WASH, KRWM, WLYF, WHTZ, KIIS, WBBM, WHYI, KRBE, WXKS, WIOQ, KHKS, WKQI, WAXQ, WMMR, WRIF, WDRV, WZLX
# asked for, but no public playlist we can read (OnlineRadioBox has only their live stream): KiSS 92.5 (CKIS),
# Jack FM (CJAX), Moose FM (moose1065), C95 (CFMC), Z99, The Eagle (CKLR)


_NOISE = re.compile(r"black friday|cyber monday|boxing day sale|\bon sale\b|shop canadian|shop local|\bsponsored\b|commercial break|"
                    r"\bpromo\b|station id|\bjingle\b|mcdonald'?s|money mart|cabela'?s|ozoon|fan days|today'?s best music|"
                    r"\bcontest\b|advertis|^ad break$|traffic and weather|\bnews update\b", re.I)
# (words like save / shop / news / traffic are in real song titles and band names: the rule "one station airs it
#  more than 12 times a day" in radio_views catches the rest of the ads and IDs)


def is_noise(title, artist, show=None):
    """An ad, a station ID or a jingle that a play log lists as if it were a song (OnlineRadioBox logs those too)."""
    t, a = str(title or ""), str(artist or "")
    if not t.strip() or not a.strip():
        return True
    if show and (show.lower() in a.lower() or show.lower() in t.lower()):
        return True
    return bool(_NOISE.search(t) or _NOISE.search(a))


def station_day(name, day_offset=0):
    """One station's plays for a day (0 = today, 1 = yesterday …): its own SoCast history first, OnlineRadioBox if not."""
    cfg = STATIONS[name]
    plays = []
    if cfg.get("socast"):
        plays = rip_indie88_socast(-day_offset, site=cfg["socast"][0], player=cfg["socast"][1], album=f"{name} Broadcast")
    if cfg.get("orb"):                                      # both sources together: each fills the other's gaps
        seen = {play_key(name, p["play_date"], p["hour_played"], p["song_title"], p["artist"], p.get("broadcast_epoch")) for p in plays}
        for p in rip_onlineradiobox_day(day_offset, slug=cfg["orb"], album=f"{name} Broadcast"):
            k = play_key(name, p["play_date"], p["hour_played"], p["song_title"], p["artist"])
            if k not in seen:
                seen.add(k); plays.append(p)
    plays = [p for p in plays if norm_hour(p.get("hour_played"), p.get("broadcast_epoch"))   # "Live" (still playing) comes back with its time
             and not is_noise(p.get("song_title"), p.get("artist"), name)]                    # ads and station IDs aren't songs
    for p in plays:
        p["show_name"], p["station"] = name, cfg["station"]
    return plays


def rip_indie88_socast(day_offset: int = 0, site: str = "https://www.indie88.com", player: str = "3446", album: str = "Indie88 Broadcast") -> List[Dict[str, Any]]:
    """
    Rips recently played songs from Indie88's SoCast API.
    day_offset=0 for today, -1 for yesterday, -2 for 2 days ago, etc.
    """
    url = f"{site}/api/v1/music/broadcastHistory?playerID={player}&tz=America/Toronto&day={day_offset}"
    headers = {
        "User-Agent": USER_AGENT,
        "Referer": f"{site}/recently-played/",
        "X-Requested-With": "XMLHttpRequest"
    }
    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="ignore"))
            songs = data.get("data", {}).get("songs", [])
            extracted = []
            for s in songs:
                artist = clean_text(s.get("artist_name"))
                title = clean_text(s.get("song_name"))
                if not artist or not title:
                    continue
                # Ignore generic commercial break placeholders
                if "commercial" in artist.lower() or "sponsor" in artist.lower():
                    continue

                epoch = s.get("last_played")
                if epoch:
                    try:
                        p_dt = datetime.datetime.fromtimestamp(int(epoch))
                        p_date = p_dt.date()
                    except Exception:
                        p_date = datetime.date.today() - datetime.timedelta(days=abs(day_offset))
                else:
                    p_date = datetime.date.today() - datetime.timedelta(days=abs(day_offset))

                h_str = norm_hour(s.get("locale_time") or s.get("locale_hour"), epoch) or "Live"
                cover = s.get("image") or s.get("itunes_img") or ""
                itunes_link = s.get("itunes_url") or ""

                extracted.append({
                    "artist": artist,
                    "song_title": title,
                    "album": album,
                    "play_date": p_date,
                    "hour_played": h_str,
                    "broadcast_epoch": epoch,
                    "cover_url": cover,
                    "itunes_url": itunes_link,
                    "source": "indie88.com"
                })
            return extracted
    except Exception as e:
        logger.error(f"Error fetching Indie88 SoCast day {day_offset}: {e}")
        return []


def rip_onlineradiobox_day(day_offset: int = 0, slug: str = "cind", album: str = "Indie88 Broadcast") -> List[Dict[str, Any]]:
    """
    Rips track logs from OnlineRadioBox (https://onlineradiobox.com/ca/cind/playlist/{day}).
    day_offset=0 for today, 1 for yesterday, 2 for 2 days ago, etc.
    """
    base = f"https://onlineradiobox.com/{slug if '/' in slug else 'ca/' + slug}/playlist"   # "cind" = Canada, "us/kroq" = another country
    url = f"{base}/{day_offset}" if day_offset > 0 else f"{base}/"
    headers = {"User-Agent": USER_AGENT}
    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            html = resp.read().decode("utf-8", errors="ignore")
            rows = re.findall(r'<tr[^>]*>(.*?)</tr>', html, re.S)
            extracted = []
            target_date = datetime.date.today() - datetime.timedelta(days=day_offset)

            for r in rows:
                time_m = re.search(r'class=[\'\"][^\'\"]*time--schedule[^\'\"]*[\'\"][^>]*>([^<]+)<', r)
                track_m = re.search(r'class=[\'\"][^\'\"]*track_history_item[^\'\"]*[\'\"][^>]*>(.*?)</td>', r, re.S)
                if time_m and track_m:
                    h_str = norm_hour(time_m.group(1).strip()) or time_m.group(1).strip()
                    raw_text = re.sub(r"\s+-\s*\.?\s*$", "", clean_text(re.sub(r'<[^>]+>', '', track_m.group(1))))   # "Artist - Title - ."
                    if '-' in raw_text:
                        parts = raw_text.split('-', 1)
                        artist = parts[0].strip()
                        title = parts[1].strip()
                        if "commercial" in artist.lower():
                            continue
                        extracted.append({
                            "artist": artist,
                            "song_title": title,
                            "album": album,
                            "play_date": target_date,
                            "hour_played": h_str,
                            "broadcast_epoch": None,
                            "cover_url": "",
                            "itunes_url": "",
                            "source": "onlineradiobox.com"
                        })
            return extracted
    except Exception as e:
        logger.error(f"Error fetching OnlineRadioBox day {day_offset}: {e}")
        return []


