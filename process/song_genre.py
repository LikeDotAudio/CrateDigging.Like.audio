"""One genre per song, for the radio views' genre filters (asked for 2026-11-30: genre filters on the Weaver, all on by
default except Holiday).

Holiday first (Christmas / holiday songs, from the title or the MusicBrainz tags), then the MusicBrainz tags of the
recording, then those of the artist, mapped to the app's genre families (process/genre_playlist_creator.GENRE_RULES).
Songs with nothing to go on are "Other". The site gets the same answers: build_db writes radio_genres (song → genre).
"""
import json
import re
import sqlite3
import threading
import time

HOLIDAY_RE = re.compile(
    r"\b(christmas|xmas|x-mas|santa|jingle|sleigh|reindeer|mistletoe|noel|navidad|holly jolly|winter wonderland|let it snow|"
    r"silent night|holy night|deck the hall|frosty|rudolph|little drummer|hanukkah|chanukah|auld lang syne|happy holidays|"
    r"merry|nutcracker|yuletide|feliz navidad|o come all ye|joy to the world|hark the herald|silver bells|the first noel)\b", re.I)
HOLIDAY_TAGS = ("christmas", "holiday", "xmas")
ORDER = ["Rock", "Alternative", "Pop", "Hip-Hop", "Soul/R&B", "Electronic", "Folk/Country", "Metal", "Punk", "Jazz", "Blues", "Reggae/Ska",
         "Classical", "Soundtrack", "Ambient", "World/International", "Spoken/Podcast", "Other", "Holiday"]

_cache = {"t": 0, "track": {}, "artist": {}}
_lock = threading.Lock()


def _main(a):
    return re.split(r",| & | feat\.? | ft\.? | and | with | x ", a or "", flags=re.I)[0].strip().lower()


def _load():
    with _lock:
        if time.time() - _cache["t"] < 900:
            return _cache
        track, artist = {}, {}
        try:
            import config
            with sqlite3.connect(config.MB_CACHE_DB, timeout=30) as c:
                for a, t, g in c.execute("SELECT lower(trim(artist)), lower(trim(title)), genres FROM recording_cache "
                                         "WHERE found = 1 AND genres NOT IN ('', '[]')"):
                    try:
                        tags = json.loads(g)
                    except Exception:
                        continue
                    track.setdefault((a, t), tags)
                    artist.setdefault(_main(a), tags)
                for k, g in c.execute("SELECT artist_key, genres FROM artist_cache WHERE found = 1 AND genres NOT IN ('', '[]')"):
                    try:
                        artist[k] = json.loads(g)
                    except Exception:
                        pass
        except Exception:
            pass
        _cache.update(t=time.time(), track=track, artist=artist)
        return _cache


# no tags: the formats of the stations that played it (a song on Rock / Classic Rock stations is Rock …)
STYLE_GENRE = {"Alternative": "Alternative", "Rock": "Rock", "Classic Rock": "Rock", "Classic Hits": "Pop", "Pop / CHR": "Pop",
               "Hot AC": "Pop", "AC": "Pop"}


def genre(artist, title, styles=None):
    """styles: {station style: plays} of the stations that played it (the fallback when MusicBrainz has no tags)."""
    if HOLIDAY_RE.search(title or ""):
        return "Holiday"
    from process.genre_playlist_creator import classify_genre_list
    c = _load()
    a, t = (artist or "").strip().lower(), (title or "").strip().lower()
    tags = c["track"].get((a, t)) or []
    if any(h in str(x).lower() for x in tags for h in HOLIDAY_TAGS):
        return "Holiday"
    g = classify_genre_list(tags) or classify_genre_list(c["artist"].get(_main(a)) or [])
    if not g and styles:
        votes = {}
        for st, n in styles.items():
            if STYLE_GENRE.get(st):
                votes[STYLE_GENRE[st]] = votes.get(STYLE_GENRE[st], 0) + n
        if votes:
            g = max(votes, key=votes.get)
    return g or "Other"
