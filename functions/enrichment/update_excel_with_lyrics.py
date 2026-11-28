#!/usr/bin/env python3
import os, sys
for _d in [
    os.path.dirname(os.path.abspath(__file__)),
    os.path.dirname(os.path.realpath(__file__)),
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.realpath(__file__)))),
    "/home/anthony/Music/CrateDigging.Like.audio"
]:
    if os.path.exists(os.path.join(_d, "config.py")) and _d not in sys.path:
        sys.path.insert(0, _d)
import config
"""
Appends/Refreshes the 'Lyrics_Library' sheet in Music_Comparison_Library.xlsx
and exports csv_deltas/Lyrics_Library.csv.
"""

import os, sys
for _d in [
    os.path.dirname(os.path.abspath(__file__)),
    os.path.dirname(os.path.realpath(__file__)),
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.realpath(__file__)))),
    "/home/anthony/Music/CrateDigging.Like.audio"
]:
    if os.path.exists(os.path.join(_d, "config.py")) and _d not in sys.path:
        sys.path.insert(0, _d)
import config
import sqlite3
import pandas as pd
import openpyxl

APP_DIR = config.PROJECT_ROOT
DB_PATH = os.path.join(APP_DIR, "musicbrainz_cache.db")
EXCEL_PATH = os.path.join(APP_DIR, "Music_Comparison_Library.xlsx")
CSV_PATH = os.path.join(APP_DIR, "csv_deltas", "Lyrics_Library.csv")

def update_lyrics_tab():
    if not os.path.exists(DB_PATH):
        print("No database found.")
        return

    with sqlite3.connect(DB_PATH) as conn:
        conn.row_factory = sqlite3.Row
        cur = conn.cursor()
        cur.execute("""
            SELECT artist, title, album, plain_lyrics, synced_lyrics, created_at
            FROM lyrics_cache
            WHERE found = 1
            ORDER BY artist, title
        """)
        rows = cur.fetchall()

    data = []
    for r in rows:
        plain = r["plain_lyrics"] or ""
        synced = r["synced_lyrics"] or ""
        snippet = plain[:120].replace('\n', ' ') if plain else (synced[:120].replace('\n', ' ') if synced else '')
        fmt = "Synced (LRC)" if synced else "Plain Text"
        data.append({
            "Artist": r["artist"],
            "Song Title": r["title"],
            "Album": r["album"] or "",
            "Lyrics Format": fmt,
            "Snippet": snippet,
            "Plain Lyrics": plain,
            "Synced LRC Lyrics": synced,
            "Cached Date": str(r["created_at"])
        })

    df_lyrics = pd.DataFrame(data)
    if df_lyrics.empty:
        df_lyrics = pd.DataFrame(columns=[
            "Artist", "Song Title", "Album", "Lyrics Format", "Snippet", "Plain Lyrics", "Synced LRC Lyrics", "Cached Date"
        ])

    # Save CSV
    os.makedirs(os.path.dirname(CSV_PATH), exist_ok=True)
    df_lyrics.to_csv(CSV_PATH, index=False)
    print(f"Exported {len(df_lyrics)} lyrics to CSV: {CSV_PATH}")

    # Append to Excel
    if os.path.exists(EXCEL_PATH):
        print(f"Updating Excel workbook: {EXCEL_PATH} ...")
        # Load all existing sheets
        xls = pd.ExcelFile(EXCEL_PATH)
        existing_sheets = {}
        for s in xls.sheet_names:
            if s != "Lyrics_Library":
                existing_sheets[s] = pd.read_excel(xls, sheet_name=s)

        with pd.ExcelWriter(EXCEL_PATH, engine='xlsxwriter') as writer:
            workbook = writer.book
            
            # Write original sheets
            for s, df in existing_sheets.items():
                df.to_excel(writer, sheet_name=s, index=False)
                ws = writer.sheets[s]
                for col_num, col_name in enumerate(df.columns):
                    max_len = max(df[col_name].astype(str).str.len().max() if len(df) > 0 else 0, len(str(col_name))) + 3
                    ws.set_column(col_num, col_num, min(max(max_len, 12), 45))
                ws.freeze_panes(1, 0)

            # Write Lyrics_Library sheet
            df_lyrics.to_excel(writer, sheet_name="Lyrics_Library", index=False)
            ws = writer.sheets["Lyrics_Library"]
            for col_num, col_name in enumerate(df_lyrics.columns):
                max_len = max(df_lyrics[col_name].astype(str).str.len().max() if len(df_lyrics) > 0 else 0, len(str(col_name))) + 3
                ws.set_column(col_num, col_num, min(max(max_len, 12), 50))
            ws.freeze_panes(1, 0)

        print(f"Successfully added/updated 'Lyrics_Library' sheet in {EXCEL_PATH} ({len(df_lyrics)} rows).")

if __name__ == '__main__':
    update_lyrics_tab()
