"""Home pulls the radio plays the host collected (asked for 2026-11-30: only the site grabs the station playlists, every
30 minutes in a round robin; home and the site share the plays).

The host cron stamps every play it saves with `added`; the gateway's radio_since hands over the ones after a point.
They go into cratedigging.cbc_playlogs (the counting trigger adds them to the song counters). Run every 10 minutes by
the app, and right before a publish builds the hosted database (so a reload never drops plays the host had collected).
"""
import datetime
import json
import os

import config
from storage import hosted_db
from process.dates import season_for_date as _season
from storage.db_pg import get_db_cursor

CURSOR = os.path.join(config.DATABASES_DIR, "radio_pull.json")


def pull(max_pages=200):
    """New host plays → cbc_playlogs. Returns {read, new} or None when the host can't be reached."""
    try:                                                   # repeat reads of a play already saved are skipped (storage/radio_repeats.py)
        from storage import radio_repeats
        radio_repeats.ensure()
    except Exception as e:
        print(f"radio repeats trigger: {e}")
    try:
        cur_ = json.load(open(CURSOR))
    except Exception:
        cur_ = {"t": 0, "k": ""}
    read = new = 0
    for _ in range(max_pages):
        d = hosted_db.charts_call("radio_since", ttl=0, t=repr(float(cur_["t"])), k=cur_["k"])
        if d is None:
            return None if not read else {"read": read, "new": new}
        plays = d.get("plays") or []
        if not plays:
            break
        with get_db_cursor(commit=True) as cur:
            for key, station, show, day, hour, title, artist, album, cancon, epoch, added in plays:
                try:
                    pd = datetime.date.fromisoformat(str(day)[:10])
                except Exception:
                    continue
                cur.execute("""INSERT INTO cratedigging.cbc_playlogs
                               (show_name, play_date, hour_played, song_title, artist, album, station, is_cancon, mapl_status, season,
                                play_year, play_month, cover_url, broadcast_epoch)
                               VALUES (%s, %s, %s, %s, %s, %s, %s, %s, NULL, %s, %s, %s, '', %s)
                               ON CONFLICT (show_name, play_date, hour_played, song_title, artist) DO NOTHING""",
                            (show, pd, hour, title, artist, album or "", station,
                             None if cancon is None else bool(int(cancon)), _season(pd), pd.year, pd.month, epoch))
                new += cur.rowcount
        read += len(plays)
        cur_ = {"t": float(plays[-1][10]), "k": plays[-1][0]}
        os.makedirs(os.path.dirname(CURSOR), exist_ok=True)
        json.dump(cur_, open(CURSOR, "w"))
        if len(plays) < 4000:
            break
    return {"read": read, "new": new}
