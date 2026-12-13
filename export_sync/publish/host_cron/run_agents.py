#!/usr/bin/env python3
"""
Host cron runner — runs the SAME chart agents (functions/online/chart_agents) on library.like.audio's host and saves
straight into the hosted MariaDB, so the charts stay fresh even when the home machine is off.

Twice a day it fetches every chart (Apple Music per country, Deezer, Billboard Hot 100, CBC Music Top 20, YouTube Music,
then the site agents and the 🌐 World Composite); once a week it also refreshes the awards from Wikidata.
cPanel → Cron Jobs (two lines):
  0 0,12 * * *  /opt/alt/python311/bin/python3 <site folder>/_cron/run_agents.py              ← midnight and noon
  */5 * * * *   /opt/alt/python311/bin/python3 <site folder>/_cron/run_agents.py --on-request ← "run now" requests,
                                                                                    the radio round robin, weekly awards
"Run now": the gateway (/_api/charts.php?action=refresh, token) drops _cron/request.flag; the 5-minute check runs the
agents only when that flag is there (and removes it), otherwise it exits at once.
It writes _cron/last_run.txt (what every agent did). db.ini (DB_NAME / DB_USER / DB_PASS) sits beside it; the folder is
never served (.htaccess: Require all denied). Installed and refreshed by export_sync/publish/db_sync.py.
"""
import configparser
import re
import json
import os
import sys
import time
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(HERE, "lib"), os.path.join(HERE, "app")]   # vendored requests + pymysql; the app's agent code

LOG = os.path.join(HERE, "last_run.txt")
try:
    import pymysql                                                       # noqa: E402
    from ingest.charts import chart_agents# noqa: E402
    from ingest.charts.chart_agents import store                      # noqa: E402
except Exception:                                                        # report a broken install instead of failing silently
    with open(LOG, "w") as fh:
        fh.write(time.strftime("%Y-%m-%d %H:%M:%S") + f" could not load (python {sys.version.split()[0]} at {sys.executable})\n"
                 + traceback.format_exc())
    raise

CONTINENT = {"world": "Worldwide", "us": "North America", "ca": "North America", "gb": "Europe", "de": "Europe",
             "jp": "Asia", "kr": "Asia"}


def connect():
    cp = configparser.ConfigParser()
    with open(os.path.join(HERE, "db.ini")) as fh:
        cp.read_string("[db]\n" + fh.read())
    d = {k.upper(): v.strip().strip("'\"") for k, v in cp["db"].items()}
    return pymysql.connect(host="localhost", user=d["DB_USER"], password=d["DB_PASS"], database=d["DB_NAME"],
                           charset="utf8mb4", autocommit=False, cursorclass=pymysql.cursors.DictCursor)


class MySQL:
    def __init__(self, conn):
        self.c = conn

    def save(self, chart_id, source, region_code, region, name, chart_date, entries):
        try:
            from process.dates import to_iso_date
            chart_date = to_iso_date(chart_date) or chart_date          # Apple sends RFC-822 dates
        except Exception:
            pass
        if re.search(r":\d{4}-\d{2}-\d{2}$", chart_id) or re.match(r"cbc:top20:\d+$", chart_id):
            return                                                       # past weeks stay at home; the site shows current charts
        self.c.ping(reconnect=True)
        with self.c.cursor() as cur:
            cur.execute("DELETE FROM chart_entries WHERE chart_id = %s", (chart_id,))
            from process.song_keys import chart_song_key       # the same keys the publish stores (the site's chart Venn)
            cur.executemany("INSERT INTO chart_entries (chart_id, `rank`, title, artist, url, album, artwork, extra, in_library, skey) "
                            "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,0,%s)",
                            [(chart_id, e["rank"], e["title"], e["artist"], e.get("url", ""), e.get("album", ""), e.get("artwork", ""),
                              json.dumps(e.get("extra") or {}), chart_song_key(e["artist"], e["title"])) for e in entries])
            cur.execute("UPDATE chart_entries ce JOIN songs s ON LOWER(s.title) = LOWER(ce.title) AND LOWER(s.artist) = LOWER(ce.artist) "
                        "SET ce.in_library = 1, ce.local_path = s.local_path, ce.drive_id = s.drive_id WHERE ce.chart_id = %s", (chart_id,))
            cur.execute("REPLACE INTO charts (id, source, region, region_code, continent, name, chart_date, fetched_at, entry_count) "
                        "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                        (chart_id, source, region, region_code, CONTINENT.get(region_code, "Worldwide"), name,
                         chart_date or time.strftime("%Y-%m-%d"), time.time(), len(entries)))
        self.c.commit()

    def load(self, chart_ids):
        ph = ",".join(["%s"] * len(chart_ids))
        with self.c.cursor() as cur:
            cur.execute(f"SELECT id AS chart_id, source, region, region_code, continent, name, chart_date FROM charts WHERE id IN ({ph})", chart_ids)
            charts = {r["chart_id"]: r for r in cur.fetchall()}
            cur.execute(f"SELECT chart_id, `rank`, title, artist, album, url, artwork, extra FROM chart_entries WHERE chart_id IN ({ph}) "
                        f"ORDER BY chart_id, `rank`", chart_ids)
            rows = cur.fetchall()
        return charts, rows


def awards_lane():
    """The weekly awards refresh (Wikidata + Wikipedia shortlists, every award) — slow, so it has its own lock and its own
    log and never holds up the chart runs or a database reload. Started from the 5-minute check when it is due."""
    lock = os.path.join(HERE, "awards.lock")
    if os.path.exists(lock) and time.time() - os.path.getmtime(lock) < 6 * 3600:
        return
    stamp = os.path.join(HERE, "awards_ok.txt")
    if os.path.exists(stamp) and time.time() - os.path.getmtime(stamp) < 7 * 86400 and "--awards" not in sys.argv:
        return
    open(lock, "w").write(str(os.getpid()))
    lines = [time.strftime("%Y-%m-%d %H:%M:%S") + " host awards (weekly)"]
    try:
        conn = connect()
        run_awards(lines, conn)
        conn.close()
    except Exception:
        lines.append(traceback.format_exc()[-600:])
    finally:
        os.remove(lock)
        with open(os.path.join(HERE, "last_awards.txt"), "w") as fh:
            fh.write("\n".join(lines) + "\n")


RR_TICKS = 6                     # the 5-minute check reads 1/6 of the radio sources each time: every one every 30 min


def radio_lane():
    """Round robin: every 5 minutes the next slice of the radio sources (CBC Music shows + every station), so each one is
    read every 30 minutes and no run hits them all at once. Its own lock; stays out of the way of a full run."""
    import math
    lock, cur_f = os.path.join(HERE, "radio.lock"), os.path.join(HERE, "radio_rr.json")
    if os.path.exists(lock) and time.time() - os.path.getmtime(lock) < 1800:
        return
    run = os.path.join(HERE, "running.lock")
    if os.path.exists(run) and time.time() - os.path.getmtime(run) < 1800:
        return
    from ingest.radio import radio_fetch as rf
    sources = [s for s, c in rf.SHOWS_CONFIG.items() if str(c["id"]).isdigit()] + list(rf.STATIONS)
    try:
        i = int(json.load(open(cur_f)).get("i", 0)) % len(sources)
    except Exception:
        i = 0
    n = math.ceil(len(sources) / RR_TICKS)
    pick = (sources + sources)[i:i + n]
    open(lock, "w").write(str(os.getpid()))
    lines = [time.strftime("%Y-%m-%d %H:%M:%S") + f" host radio (round robin {i // n + 1}/{RR_TICKS}): " + ", ".join(pick)]
    try:
        conn = connect()
        run_radio(lines, conn, days=2 if time.localtime().tm_hour < 1 else 1, only=set(pick))   # after midnight: yesterday's end too
        conn.close()
        json.dump({"i": (i + n) % len(sources), "at": time.time()}, open(cur_f, "w"))
    except Exception:
        lines.append(traceback.format_exc()[-600:])
    finally:
        os.remove(lock)
        with open(os.path.join(HERE, "last_radio.txt"), "w") as fh:
            fh.write("\n".join(lines) + "\n")


def main():
    flag = os.path.join(HERE, "request.flag")
    if "--on-request" in sys.argv:
        if not os.path.exists(flag):
            if os.path.exists(os.path.join(HERE, "pause.flag")) and time.time() - os.path.getmtime(os.path.join(HERE, "pause.flag")) < 1800:
                return
            radio_lane()                             # every 5 min: the next 1/6 of the radio sources (round robin)
            awards_lane()                            # weekly, when due (its own lock)
            return                                   # nothing asked for: exit
    if os.path.exists(flag):
        os.remove(flag)
    pause = os.path.join(HERE, "pause.flag")                  # a database reload from home is in progress
    if os.path.exists(pause) and time.time() - os.path.getmtime(pause) < 1800:
        return
    ok = os.path.join(HERE, "last_ok.txt")
    if "--on-request" not in sys.argv and os.path.exists(ok) and time.time() - os.path.getmtime(ok) < 5 * 3600:
        return                                       # scheduled runs: at most once per 5 hours (midnight / noon)
    lock = os.path.join(HERE, "running.lock")
    if os.path.exists(lock) and time.time() - os.path.getmtime(lock) < 1800:
        return                                       # a run is already going
    open(lock, "w").write(str(os.getpid()))
    rl = os.path.join(HERE, "radio.lock")                     # an hourly radio pass still going: let it finish first
    for _ in range(60):
        if not (os.path.exists(rl) and time.time() - os.path.getmtime(rl) < 1800):
            break
        time.sleep(10)
    with open(LOG, "w") as fh:
        fh.write(time.strftime("%Y-%m-%d %H:%M:%S") + " started …\n")
    try:
        if _run("on request" if "--on-request" in sys.argv else "scheduled"):
            open(ok, "w").write(time.strftime("%Y-%m-%d %H:%M:%S"))
    finally:
        os.remove(lock)


def run_sources(lines):
    """The app's own chart fetchers (Apple Music per country, Deezer, Billboard Hot 100, CBC Music Top 20, YouTube Music)."""
    from ingest.charts import world_charts as wc, ytmusic_charts as yt
    wc._save = store.save                                            # → the hosted database
    jobs = [(f"Apple Music {n}", lambda cc=cc: wc.fetch_apple(cc)) for cc, n in wc.APPLE_COUNTRIES.items()]
    jobs += [("Deezer Worldwide", wc.fetch_deezer), ("Billboard Hot 100", wc.fetch_hot100), ("CBC Music Top 20", wc.fetch_cbc_top20_latest)]
    jobs += [("YouTube Music " + cc, lambda cc=cc: yt.fetch_country(cc)) for cc in yt.DEFAULT_COUNTRIES]
    ok = bad = 0
    for name, fn in jobs:
        for attempt in range(2):
            try:
                fn()
                ok += 1
                break
            except Exception as e:
                if attempt:
                    bad += 1
                    lines.append(f"✗ {name}: {str(e)[:120]}")
                time.sleep(3)
        time.sleep(0.5)
    lines.append(f"✓ chart sources: {ok} fetched, {bad} failed")


def run_radio(lines, conn, days=2, only=None):
    """Radio playlists: yesterday + today for every CBC Music show and Indie88 → radio_plays (new plays only)."""
    import datetime
    from ingest.radio import radio_fetch as rf
    today = datetime.date.today()
    rows = []
    for show, cfg in rf.SHOWS_CONFIG.items():
        if not str(cfg["id"]).isdigit():
            continue                                             # Indie88 below; Radio 3 archives are history only
        if only is not None and show not in only:
            continue
        for d in range(days):
            day = today - datetime.timedelta(days=d)
            try:
                got = rf.fetch_cbc_day(show, day)
                rows += [("CBC", show, p["play_date"].isoformat(), rf.norm_hour(p["hour_played"], p["broadcast_epoch"]) or p["hour_played"],
                          rf.clean_text(p["song_title"]), rf.clean_text(p["artist"]), rf.clean_text(p["album"]),
                          int(bool(p["is_cancon"])), p["broadcast_epoch"]) for p in got["plays"]]
            except Exception as e:
                lines.append(f"✗ radio {show} {day}: {str(e)[:100]}")
            time.sleep(1)
    from process.text_case import smart_title
    known = None                                                 # artists heard elsewhere or in the library (CFOX lists its ads too)
    names = [n for n in rf.STATIONS if only is None or n in only]
    try:
        if not any(rf.STATIONS[n].get("ads_in_log") for n in names):
            raise LookupError("not needed")
        conn.ping(reconnect=True)
        with conn.cursor() as cur:
            ads = [k for k, v in rf.STATIONS.items() if v.get("ads_in_log")]
            cur.execute("SELECT DISTINCT artist FROM radio_plays WHERE play_date > CURDATE() - INTERVAL 180 DAY"
                        + (" AND show_name NOT IN (" + ",".join(["%s"] * len(ads)) + ")" if ads else ""), ads)
            known = {rf.artist_tag(r[0] if not isinstance(r, dict) else r["artist"]) for r in cur.fetchall()}
            cur.execute("SELECT DISTINCT artist FROM songs")
            known |= {rf.artist_tag(r[0] if not isinstance(r, dict) else r["artist"]) for r in cur.fetchall()}
    except LookupError:
        pass
    except Exception as e:
        lines.append(f"· radio: known artists: {str(e)[:80]}")
    for name in names:                                     # Indie88, Boom 97.3, Q107, CHUM 104.5, QC Indie, Rock 102 …
        for off in range(days):
            try:
                plays = rf.station_day(name, off, known=known)
            except Exception as e:
                lines.append(f"✗ radio {name}: {str(e)[:100]}")
                continue
            rows += [(p["station"], name, p["play_date"].isoformat(), rf.norm_hour(p["hour_played"], p.get("broadcast_epoch")) or p["hour_played"],
                      rf.clean_text(smart_title(p["song_title"])), rf.clean_text(smart_title(p["artist"])),
                      rf.clean_text(smart_title(p.get("album") or "")), None, p.get("broadcast_epoch")) for p in plays]
            time.sleep(1)
    for off in range(0):
        plays = []
        rows += [("INDIE88", "Indie88", p["play_date"].isoformat(), rf.norm_hour(p["hour_played"], p.get("broadcast_epoch")) or p["hour_played"],
                  rf.clean_text(smart_title(p["song_title"])), rf.clean_text(smart_title(p["artist"])),
                  rf.clean_text(smart_title(p.get("album") or "")), None, p.get("broadcast_epoch")) for p in plays]
        time.sleep(1)
    if not rows:
        lines.append("· radio: nothing new")
        return
    conn.ping(reconnect=True)
    with conn.cursor() as cur:
        cur.execute("SHOW TABLES LIKE 'radio_plays'")
        if not cur.fetchone():
            lines.append("· radio: the hosted database has no radio table yet (publish once from home)")
            return
        cur.execute("SHOW COLUMNS FROM radio_plays LIKE 'added'")   # when each play arrived: home pulls the new ones by it
        if not cur.fetchone():
            cur.execute("ALTER TABLE radio_plays ADD COLUMN added DOUBLE NULL, ADD INDEX radio_added (added)")
        now = time.time()
        keyed = [(rf.play_key(r[1], r[2], r[3], r[4], r[5], r[8]), *r, now) for r in rows]
        have = set()                                         # which of these plays are new: only those add to the counters
        for i in range(0, len(keyed), 500):
            ks = [k[0] for k in keyed[i:i + 500]]
            cur.execute("SELECT play_key FROM radio_plays WHERE play_key IN (" + ",".join(["%s"] * len(ks)) + ")", ks)
            have |= {(x[0] if not isinstance(x, dict) else x["play_key"]) for x in cur.fetchall()}
        # the same play read again a minute off ("Live", "00:19" vs "12:19 AM", 12:32 → 12:33) is not a new play
        rep = rf.RepeatFilter()
        shows = sorted({k[2] for k in keyed}); first_day = min(k[3] for k in keyed)
        cur.execute("SELECT show_name, play_date, hour_played, broadcast_epoch, artist, title FROM radio_plays WHERE play_date >= %s AND show_name IN ("
                    + ",".join(["%s"] * len(shows)) + ")", [first_day] + shows)
        for x in cur.fetchall():
            x = list(x.values()) if isinstance(x, dict) else x
            rep.add(x[0], x[1], x[4], x[5], x[2], x[3])
        before = len(keyed)
        keyed = [k for k in keyed if k[0] in have or rep.keep(k[2], k[3], k[6], k[5], k[4], k[9])]
        if before - len(keyed):
            lines.append(f"· radio: {before - len(keyed)} repeat reads of plays already saved, skipped")
        n = cur.executemany("INSERT IGNORE INTO radio_plays (play_key, station, show_name, play_date, hour_played, title, artist, album, "
                            "is_cancon, broadcast_epoch, added, in_library) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,0)", keyed)
        new = {}                                             # song → its new plays (artist + title, like the home counters)
        for k in keyed:
            if k[0] in have or not (k[6] or "").strip() or not (k[5] or "").strip():
                continue
            have.add(k[0])
            sk = f"{k[6].strip().lower()}|{k[5].strip().lower()}"[:255]
            a = new.setdefault(sk, [k[6], k[5], 0]); a[2] += 1
        cur.execute("SHOW TABLES LIKE 'radio_song_counts'")
        if new and cur.fetchone():
            cur.executemany("INSERT INTO radio_song_counts (song_key, artist, title, plays) VALUES (%s,%s,%s,%s) "
                            "ON DUPLICATE KEY UPDATE plays = plays + VALUES(plays)", [(sk, a, t, c) for sk, (a, t, c) in new.items()])
            lines.append(f"✓ radio counters: +{sum(v[2] for v in new.values())} plays on {len(new)} songs")
        since = (today - datetime.timedelta(days=days)).isoformat()
        cur.execute("UPDATE radio_plays r JOIN songs s ON LOWER(s.title) = LOWER(r.title) AND LOWER(s.artist) = LOWER(r.artist) "
                    "SET r.in_library = 1, r.local_path = s.local_path, r.drive_id = s.drive_id WHERE r.play_date >= %s AND r.in_library = 0", (since,))
        cur.execute("REPLACE INTO about VALUES ('radio_checked', %s)", (str(time.time()),))
    conn.commit()
    lines.append(f"✓ radio: {len(rows)} plays read, {n} new")


def run_awards(lines, conn):
    """Weekly: the award winners from Wikidata (awards.refresh), then into the hosted database."""
    stamp = os.path.join(HERE, "awards_ok.txt")
    if os.path.exists(stamp) and time.time() - os.path.getmtime(stamp) < 7 * 86400 and "--awards" not in sys.argv:
        return
    from ingest.awards import awards as aw
    if not aw.refresh(force=True):
        lines.append("· awards: already refreshing")
        return
    time.sleep(2)
    t0 = time.time()
    while aw._status.get("running") and time.time() - t0 < 3 * 3600:
        time.sleep(5)
    rows = aw.export_rows()
    lines += [f"  awards {x}" for x in aw._status.get("done", [])] + [f"✗ awards {x}" for x in aw._status.get("errors", [])]
    if len(rows) < 500:
        lines.append(f"✗ awards: only {len(rows)} rows — kept the hosted copy")
        return
    conn.ping(reconnect=True)
    with conn.cursor() as cur:
        cur.execute("DELETE FROM awards")
        cur.execute("SHOW COLUMNS FROM awards LIKE 'result'")
        if not cur.fetchone():
            cur.execute("ALTER TABLE awards ADD COLUMN result TEXT")
        cur.execute("SHOW COLUMNS FROM awards LIKE 'family'")
        if not cur.fetchone():
            cur.execute("ALTER TABLE awards ADD COLUMN family TEXT")
        cur.executemany("INSERT INTO awards (id, award, category, year, kind, title, artist, local_path, drive_id, in_library, result, family) "
                        "VALUES (%s,%s,%s,%s,%s,%s,%s,NULL,NULL,0,%s,%s)",
                        [(i, aw.FAMILIES[f][0] if f in aw.FAMILIES else f, cat, year, kind, title or None, artist or None, result, f)
                         for i, (f, cat, year, kind, title, artist, result) in enumerate(rows, 1)])
        cur.execute("UPDATE awards a JOIN songs s ON LOWER(s.title) = LOWER(a.title) AND LOWER(s.artist) = LOWER(a.artist) "
                    "SET a.in_library = 1, a.local_path = s.local_path, a.drive_id = s.drive_id WHERE a.kind = 'song'")
    conn.commit()
    open(stamp, "w").write(time.strftime("%Y-%m-%d %H:%M:%S"))
    lines.append(f"✓ awards: {len(rows)} wins saved")


def _run(why):
    good = False
    lines = [time.strftime("%Y-%m-%d %H:%M:%S") + f" host chart agents ({why})"]
    try:
        conn = connect()
        store.use(MySQL(conn))
        run_sources(lines)
        res = chart_agents.run_all(log=lines.append)          # the site agents, then the 🌐 World Composite
        try:
            run_radio(lines, conn)
        except Exception:
            lines.append("✗ radio: " + traceback.format_exc()[-300:])

        lines.append("composite: " + json.dumps(res.get("composite")))
        conn.close()
        good = True
    except Exception:
        lines.append(traceback.format_exc())
        good = False
    with open(LOG, "w") as fh:
        fh.write("\n".join(lines) + "\n")
    return good


if __name__ == "__main__":
    main()
