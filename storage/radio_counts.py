"""Radio play counters + the 4-week prune (asked for 2026-11-30).

Every song heard on the radio carries a running play counter: cratedigging.radio_song_counts (song_key → plays). No date,
time or station — just how many times it has been played. The database counts by itself: a trigger on
cratedigging.cbc_playlogs adds 1 to the song's counter for every new play saved, whichever collector saved it. So the
counting is already done when a prune comes.

Prune: every 4 weeks the plays of the live stations older than 4 weeks may be removed from the play log (their counts stay
on the songs). The app only PROPOSES it (a row in radio_prune, shown in the app); nothing is deleted until a person
presses Approve. CBC Music shows are not pruned.
"""
import datetime
import time

from storage.db_pg import get_db_cursor, query_all, query_one

KEEP_DAYS = 28                       # the play log keeps 4 weeks
EVERY_DAYS = 28                      # a prune is proposed every 4 weeks

DDL = """
CREATE TABLE IF NOT EXISTS cratedigging.radio_song_counts (
    song_key TEXT PRIMARY KEY, artist TEXT, title TEXT, plays BIGINT NOT NULL DEFAULT 0,
    first_counted TIMESTAMPTZ DEFAULT now(), last_counted TIMESTAMPTZ DEFAULT now());
CREATE TABLE IF NOT EXISTS cratedigging.radio_prune (
    id SERIAL PRIMARY KEY, proposed_at TIMESTAMPTZ DEFAULT now(), cutoff DATE NOT NULL, plays BIGINT, stations INTEGER,
    status TEXT NOT NULL DEFAULT 'pending',            -- pending → approved → done | dismissed
    decided_at TIMESTAMPTZ, done_at TIMESTAMPTZ, removed BIGINT, note TEXT);
CREATE OR REPLACE FUNCTION cratedigging.radio_count_play() RETURNS trigger AS $$
BEGIN
    IF NEW.artist IS NULL OR NEW.song_title IS NULL OR btrim(NEW.artist) = '' OR btrim(NEW.song_title) = '' THEN RETURN NEW; END IF;
    INSERT INTO cratedigging.radio_song_counts (song_key, artist, title, plays)
    VALUES (lower(btrim(NEW.artist)) || '|' || lower(btrim(NEW.song_title)), NEW.artist, NEW.song_title, 1)
    ON CONFLICT (song_key) DO UPDATE SET plays = cratedigging.radio_song_counts.plays + 1, last_counted = now();
    RETURN NEW;
END $$ LANGUAGE plpgsql;
DROP TRIGGER IF EXISTS radio_count_play ON cratedigging.cbc_playlogs;
CREATE TRIGGER radio_count_play AFTER INSERT ON cratedigging.cbc_playlogs FOR EACH ROW EXECUTE FUNCTION cratedigging.radio_count_play();
"""


def song_key(artist, title):
    return f"{(artist or '').strip().lower()}|{(title or '').strip().lower()}"


_ready = False


def ensure():
    """Tables + the counting trigger, set up once (re-creating it on every call would race with plays being saved).
    The first time, the counters start from every play already in the log."""
    global _ready
    if _ready:
        return False
    first = not query_one("SELECT to_regclass('cratedigging.radio_song_counts') t", as_dict=True)["t"]
    has_trigger = query_one("SELECT 1 x FROM pg_trigger WHERE tgname = 'radio_count_play' AND NOT tgisinternal", as_dict=True)
    if not first and has_trigger and query_one("SELECT to_regclass('cratedigging.radio_prune') t", as_dict=True)["t"]:
        _ready = True
        return False
    with get_db_cursor(commit=True) as cur:
        if first:                                         # one transaction: no play is counted twice or missed
            cur.execute("LOCK TABLE cratedigging.cbc_playlogs IN SHARE ROW EXCLUSIVE MODE")
        cur.execute(DDL)
        if first:
            cur.execute("""
                INSERT INTO cratedigging.radio_song_counts (song_key, artist, title, plays)
                SELECT lower(btrim(artist)) || '|' || lower(btrim(song_title)), min(artist), min(song_title), count(*)
                FROM cratedigging.cbc_playlogs
                WHERE artist IS NOT NULL AND song_title IS NOT NULL AND btrim(artist) <> '' AND btrim(song_title) <> ''
                GROUP BY 1
                ON CONFLICT (song_key) DO UPDATE SET plays = EXCLUDED.plays""")
    _ready = True
    return first


def _stations():
    from ingest.radio.radio_fetch import STATIONS
    return list(STATIONS)


def due():
    """What a prune would remove today: the live stations' plays older than 4 weeks."""
    cutoff = datetime.date.today() - datetime.timedelta(days=KEEP_DAYS)
    r = query_one("""SELECT count(*) n, count(DISTINCT show_name) s FROM cratedigging.cbc_playlogs
                     WHERE play_date < %s AND show_name = ANY(%s)""", (cutoff, _stations()), as_dict=True)
    return {"cutoff": cutoff.isoformat(), "plays": r["n"], "stations": r["s"]}


def propose_if_due():
    """Every 4 weeks (and only if there is something to remove), put a prune up for a person to approve."""
    ensure()
    if query_one("SELECT id FROM cratedigging.radio_prune WHERE status IN ('pending', 'approved') LIMIT 1", as_dict=True):
        return None                                       # one waiting already
    last = query_one("SELECT max(proposed_at) t FROM cratedigging.radio_prune", as_dict=True)["t"]
    if last and (datetime.datetime.now(last.tzinfo) - last).days < EVERY_DAYS:
        return None
    d = due()
    if not d["plays"]:
        return None
    with get_db_cursor(commit=True) as cur:
        cur.execute("INSERT INTO cratedigging.radio_prune (cutoff, plays, stations) VALUES (%s, %s, %s) RETURNING id",
                    (d["cutoff"], d["plays"], d["stations"]))
        return cur.fetchone()[0]


def status():
    ensure()
    p = query_one("SELECT * FROM cratedigging.radio_prune WHERE status IN ('pending', 'approved') ORDER BY id DESC LIMIT 1", as_dict=True)
    last = query_one("SELECT * FROM cratedigging.radio_prune WHERE status = 'done' ORDER BY done_at DESC LIMIT 1", as_dict=True)
    c = query_one("SELECT count(*) songs, coalesce(sum(plays), 0) plays FROM cratedigging.radio_song_counts", as_dict=True)
    j = lambda r: {k: (v.isoformat() if hasattr(v, "isoformat") else v) for k, v in r.items()} if r else None
    return {"pending": j(p), "last_done": j(last), "counters": {"songs": c["songs"], "plays": int(c["plays"])},
            "keep_days": KEEP_DAYS, "every_days": EVERY_DAYS}


def decide(prune_id, approve):
    """A person's answer. Approve: remove the plays before the cutoff — counters are checked first (they must already
    hold at least every play being removed)."""
    ensure()
    p = query_one("SELECT * FROM cratedigging.radio_prune WHERE id = %s AND status = 'pending'", (prune_id,), as_dict=True)
    if not p:
        return {"error": "no pending prune with that id"}
    if not approve:
        with get_db_cursor(commit=True) as cur:
            cur.execute("UPDATE cratedigging.radio_prune SET status = 'dismissed', decided_at = now() WHERE id = %s", (prune_id,))
        return {"dismissed": True}
    st = _stations()
    with get_db_cursor(commit=True) as cur:
        cur.execute("UPDATE cratedigging.radio_prune SET status = 'approved', decided_at = now() WHERE id = %s", (prune_id,))
        # safety: every song about to leave the log has a counter at least as big as its plays being removed
        cur.execute("""SELECT count(*) n FROM (
                           SELECT lower(btrim(artist)) || '|' || lower(btrim(song_title)) k, count(*) n FROM cratedigging.cbc_playlogs
                           WHERE play_date < %s AND show_name = ANY(%s) AND btrim(coalesce(artist, '')) <> '' AND btrim(coalesce(song_title, '')) <> ''
                           GROUP BY 1) old
                       LEFT JOIN cratedigging.radio_song_counts c ON c.song_key = old.k
                       WHERE coalesce(c.plays, 0) < old.n""", (p["cutoff"], st))
        short = cur.fetchone()[0]
        if short:
            cur.execute("UPDATE cratedigging.radio_prune SET status = 'pending', note = %s WHERE id = %s",
                        (f"not pruned: {short} songs' counters are behind their plays", prune_id))
            return {"error": f"{short} songs' counters are behind — nothing removed"}
        cur.execute("DELETE FROM cratedigging.cbc_playlogs WHERE play_date < %s AND show_name = ANY(%s)", (p["cutoff"], st))
        n = cur.rowcount
        cur.execute("UPDATE cratedigging.radio_prune SET status = 'done', done_at = now(), removed = %s WHERE id = %s", (n, prune_id))
    return {"done": True, "removed": n, "cutoff": str(p["cutoff"])}


def counts_for(pairs):
    """{(artist, title): plays} for the given songs."""
    keys = [song_key(a, t) for a, t in pairs]
    rows = query_all("SELECT song_key, plays FROM cratedigging.radio_song_counts WHERE song_key = ANY(%s)", (keys,), as_dict=True)
    m = {r["song_key"]: int(r["plays"]) for r in rows}
    return {(a, t): m.get(song_key(a, t), 0) for a, t in pairs}
