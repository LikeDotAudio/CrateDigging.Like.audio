#!/usr/bin/env python3
"""
One-time Title Case pass over the radio playlog tables (they were imported in ALL CAPS).

  python3 process/scripts/titlecase_playlogs.py            # dry run: counts only
  python3 process/scripts/titlecase_playlogs.py --apply    # back up originals, then convert
  python3 process/scripts/titlecase_playlogs.py --undo     # put the backed-up originals back

Originals are kept in cratedigging.<table>_case_backup. A row whose Title Case version would collide with
an existing row (same show/date/hour/title/artist) is skipped and reported, never merged or deleted.
New imports are cased on the way in (functions/text_case.smart_title), so this only needs to run once.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from psycopg2.extras import execute_values  # noqa: E402

from storage.db_pg import get_db_cursor  # noqa: E402
from process.text_case import smart_title  # noqa: E402

TABLES = {
    # table: (key columns of its unique constraint, text columns to case)
    "cbc_playlogs": (["show_name", "play_date", "hour_played", "song_title", "artist"], ["song_title", "artist", "album", "composers"]),
    "indie88_playlogs": (["play_date", "hour_played", "song_title", "artist"], ["song_title", "artist", "album"]),
}


def _cols(cur, table):
    cur.execute("SELECT column_name FROM information_schema.columns WHERE table_schema='cratedigging' AND table_name=%s", (table,))
    return {r[0] for r in cur.fetchall()}


def run(apply=False, undo=False):
    for table, (keys, text_cols) in TABLES.items():
        with get_db_cursor() as cur:
            have = _cols(cur, table)
            if not have:
                print(f"{table}: not found, skipped"); continue
            text_cols = [c for c in text_cols if c in have]
            backup = f"cratedigging.{table}_case_backup"

            if undo:
                cur.execute(f"SELECT to_regclass('{backup}')")
                if not cur.fetchone()[0]:
                    print(f"{table}: no backup to undo"); continue
                sets = ", ".join(f"{c} = b.{c}" for c in text_cols)
                cur.execute(f"UPDATE cratedigging.{table} t SET {sets} FROM {backup} b WHERE t.id = b.id")
                print(f"{table}: restored {cur.rowcount} rows from {backup}")
                continue

            cur.execute(f"SELECT id, {', '.join(dict.fromkeys(keys + text_cols))} FROM cratedigging.{table}")
            rows = cur.fetchall()
            names = ["id"] + list(dict.fromkeys(keys + text_cols))
            existing = set()
            for r in rows:
                d = dict(zip(names, r))
                existing.add(tuple(d[k] for k in keys))
            changes, collisions = [], 0
            for r in rows:
                d = dict(zip(names, r))
                new = {c: smart_title(d[c]) if isinstance(d[c], str) else d[c] for c in text_cols}
                if all(new[c] == d[c] for c in text_cols):
                    continue
                old_key = tuple(d[k] for k in keys)
                new_key = tuple(new.get(k, d[k]) for k in keys)
                if new_key != old_key and new_key in existing:
                    collisions += 1
                    continue
                existing.discard(old_key); existing.add(new_key)
                changes.append((d["id"], *[new[c] for c in text_cols], *[d[c] for c in text_cols]))
            print(f"{table}: {len(rows):,} rows · {len(changes):,} to Title Case · {collisions:,} skipped (would duplicate an existing row)")
            if not apply or not changes:
                continue

            cur.execute(f"CREATE TABLE IF NOT EXISTS {backup} AS SELECT id, {', '.join(text_cols)} FROM cratedigging.{table} WHERE false")
            cur.execute(f"CREATE UNIQUE INDEX IF NOT EXISTS {table}_case_backup_id ON {backup}(id)")
            n = len(text_cols)
            execute_values(cur, f"INSERT INTO {backup} (id, {', '.join(text_cols)}) VALUES %s ON CONFLICT (id) DO NOTHING",
                           [(c[0], *c[1 + n:]) for c in changes], page_size=5000)
            cur.execute(f"CREATE TEMP TABLE _case_fix (id integer, {', '.join(f'{c} text' for c in text_cols)}) ON COMMIT DROP")
            execute_values(cur, f"INSERT INTO _case_fix VALUES %s", [c[:1 + n] for c in changes], page_size=5000)
            sets = ", ".join(f"{c} = f.{c}" for c in text_cols)
            cur.execute(f"UPDATE cratedigging.{table} t SET {sets} FROM _case_fix f WHERE t.id = f.id")
            print(f"{table}: updated {cur.rowcount:,} rows (originals in {backup})")


if __name__ == "__main__":
    run(apply="--apply" in sys.argv, undo="--undo" in sys.argv)
