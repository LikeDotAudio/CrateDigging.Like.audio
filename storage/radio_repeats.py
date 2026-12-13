#!/usr/bin/env python3
"""
One play stays one play in cratedigging.cbc_playlogs (asked for 2026-12-12).

The radio is read again and again (the site's round robin every 30 minutes, the home capture, the pull of the site's
plays), and a station's log can give the same play as "Live", "00:19" / "12:19 AM", or a minute later each time. The
unique index only catches the exact same time text, so those reads were saved as new plays (and counted again).

  * a BEFORE INSERT trigger skips a play when the same song is already saved on that station that day within
    REPEAT_MINUTES (ingest/radio/radio_fetch.RepeatFilter is the same rule for the host and the site build)
  * cleanup() removes the repeats already saved (the earliest copy stays) and takes them off the song play counters

Usage:
    python3 storage/radio_repeats.py             count the repeats already saved
    python3 storage/radio_repeats.py --fix       install the trigger, remove them, correct the counters
"""
import argparse
import os
import sys

if __name__ == "__main__":
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from ingest.radio.radio_fetch import REPEAT_MINUTES
from storage.db_pg import get_db_cursor, query_one

DDL = f"""
CREATE OR REPLACE FUNCTION cratedigging.play_minute(h TEXT, e BIGINT) RETURNS INTEGER AS $$
DECLARE m TEXT[]; hh INTEGER; ts TIMESTAMP;
BEGIN
    IF e IS NOT NULL THEN
        ts := to_timestamp(CASE WHEN e > 100000000000 THEN e / 1000.0 ELSE e END) AT TIME ZONE 'America/Toronto';
        RETURN extract(hour FROM ts)::INTEGER * 60 + extract(minute FROM ts)::INTEGER;
    END IF;
    m := regexp_match(coalesce(h, ''), '^\\s*(\\d{{1,2}}):(\\d{{2}})\\s*([AaPp][Mm])?');
    IF m IS NULL THEN RETURN NULL; END IF;
    hh := m[1]::INTEGER;
    IF m[3] IS NOT NULL THEN hh := hh % 12 + CASE WHEN upper(m[3]) = 'PM' THEN 12 ELSE 0 END; END IF;
    RETURN hh * 60 + m[2]::INTEGER;
END $$ LANGUAGE plpgsql STABLE;

CREATE OR REPLACE FUNCTION cratedigging.radio_skip_repeat() RETURNS trigger AS $$
DECLARE nm INTEGER := cratedigging.play_minute(NEW.hour_played, NEW.broadcast_epoch);
BEGIN
    IF EXISTS (SELECT 1 FROM cratedigging.cbc_playlogs p
               WHERE p.show_name = NEW.show_name AND p.play_date = NEW.play_date
                 AND lower(p.artist) = lower(NEW.artist) AND lower(p.song_title) = lower(NEW.song_title)
                 AND p.hour_played IS DISTINCT FROM NEW.hour_played          -- the exact same row: ON CONFLICT handles it
                 AND (nm IS NULL OR cratedigging.play_minute(p.hour_played, p.broadcast_epoch) IS NULL
                      OR abs(cratedigging.play_minute(p.hour_played, p.broadcast_epoch) - nm) <= {REPEAT_MINUTES})) THEN
        RETURN NULL;                                                         -- a repeat read: not saved, not counted
    END IF;
    RETURN NEW;
END $$ LANGUAGE plpgsql;
DROP TRIGGER IF EXISTS radio_skip_repeat ON cratedigging.cbc_playlogs;
CREATE TRIGGER radio_skip_repeat BEFORE INSERT ON cratedigging.cbc_playlogs FOR EACH ROW EXECUTE FUNCTION cratedigging.radio_skip_repeat();
"""

# a play is a repeat when an earlier-saved play (smaller id) of the same song, station and day is within the window,
# or either of them has no time
REPEATS = f"""
WITH p AS (SELECT id, show_name, play_date, lower(artist) a, lower(song_title) t, artist, song_title,
                  cratedigging.play_minute(hour_played, broadcast_epoch) m
           FROM cratedigging.cbc_playlogs)
SELECT DISTINCT ON (b.id) b.id, b.artist, b.song_title FROM p b JOIN p a
  ON a.show_name = b.show_name AND a.play_date = b.play_date AND a.a = b.a AND a.t = b.t AND a.id < b.id
 AND (a.m IS NULL OR b.m IS NULL OR abs(a.m - b.m) <= {REPEAT_MINUTES})
"""

_ready = False


def ensure():
    """The trigger, installed once per process (cheap check first)."""
    global _ready
    if _ready:
        return
    if not query_one("SELECT 1 x FROM pg_trigger WHERE tgname = 'radio_skip_repeat' AND NOT tgisinternal", as_dict=True):
        with get_db_cursor(commit=True) as cur:
            cur.execute(DDL)
    _ready = True


def count():
    with get_db_cursor() as cur:
        cur.execute(DDL.split("CREATE OR REPLACE FUNCTION cratedigging.radio_skip_repeat")[0])   # play_minute only
        cur.execute(f"SELECT count(*) n FROM ({REPEATS}) r")
        n = cur.fetchone()
        n = n["n"] if isinstance(n, dict) else n[0]
        cur.execute(f"SELECT r.show_name, count(*) n FROM ({REPEATS.replace('SELECT DISTINCT ON (b.id) b.id, b.artist, b.song_title', 'SELECT DISTINCT ON (b.id) b.id, b.show_name')}) r GROUP BY 1 ORDER BY 2 DESC LIMIT 12")
        per = [tuple(x.values()) if isinstance(x, dict) else tuple(x) for x in cur.fetchall()]
    return n, per


def cleanup():
    """Remove the repeats already saved (earliest copy stays) and take them off the play counters. Returns rows removed."""
    with get_db_cursor(commit=True) as cur:
        cur.execute(DDL)
        cur.execute(f"CREATE TEMP TABLE _rep ON COMMIT DROP AS {REPEATS}")
        cur.execute("""UPDATE cratedigging.radio_song_counts c SET plays = GREATEST(0, c.plays - r.n)
                       FROM (SELECT lower(btrim(artist)) || '|' || lower(btrim(song_title)) k, count(*) n FROM _rep
                             WHERE btrim(coalesce(artist, '')) <> '' AND btrim(coalesce(song_title, '')) <> '' GROUP BY 1) r
                       WHERE c.song_key = r.k""")
        cur.execute("DELETE FROM cratedigging.cbc_playlogs WHERE id IN (SELECT id FROM _rep)")
        return cur.rowcount


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[1], formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--fix", action="store_true", help="install the trigger, remove the saved repeats, correct the counters")
    a = ap.parse_args()
    n, per = count()
    print(f"{n:,} repeat plays saved (same song, station and day within {REPEAT_MINUTES} min of an earlier copy)")
    for show, k in per:
        print(f"  {show:28} {k:,}")
    if a.fix:
        print(f"✓ removed {cleanup():,} repeats; trigger installed — new repeats are skipped")


if __name__ == "__main__":
    main()
