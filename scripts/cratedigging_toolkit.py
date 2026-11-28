#!/usr/bin/env python3
"""
CrateDigging Master Helper Toolkit (CLI)
Unified command-line controller to sort, modify, create, and archive music assets.

Usage:
  python3 scripts/cratedigging_toolkit.py [command] [options]

Commands:
  status     Show live PostgreSQL and worker health status
  sort       Run music sort delta engine (HDD vs GDrive vs Playlists)
  modify     Batch tag files, generate sidecars, and fetch lyrics
  create     Auto-create genre playlists (M3U + JSON) and export
  pristine   Run Pristine Clean / Mother Copy provenance resolution
  ingest     Ingest CSVs, artwork blobs, and shelves into PostgreSQL
  archive    Merge CSVs into master archive and package compressed tarballs
"""

import os
import sys
import argparse
import subprocess

PROJECT_ROOT = "/home/anthony/Music/CrateDigging.Like.audio"
sys.path.insert(0, PROJECT_ROOT)

def cmd_status(args):
    print("=" * 60)
    print("CRATEDIGGING PLATFORM STATUS")
    print("=" * 60)
    try:
        from functions.db_pg import query_all, query_one
        tables = query_all("""
            SELECT table_schema, table_name 
            FROM information_schema.tables 
            WHERE table_schema IN ('cratedigging', 'musicbrainz')
            ORDER BY table_schema, table_name;
        """)
        total_rows = 0
        print("PostgreSQL Database Inventory:")
        for t in tables:
            sch = t['table_schema']
            tbl = t['table_name']
            cnt = query_all(f"SELECT count(*) as c FROM {sch}.{tbl}")[0]['c']
            total_rows += cnt
            print(f"  {sch}.{tbl:<28}: {cnt:>8,} rows")
        print(f"Total Database Rows: {total_rows:,}\n")

        telemetry = query_all("SELECT * FROM cratedigging.worker_telemetry")
        print("Background Daemons & Workers:")
        for w in telemetry:
            print(f"  [{w['worker_name']}] Status: {w['status']} | PID: {w['pid']} | Heartbeat: {w['last_heartbeat']}")

        queue = query_all("SELECT status, count(*) as c FROM cratedigging.pipeline_queue GROUP BY status")
        q_items = [f"{r['status']}: {r['c']}" for r in queue]
        print(f"\nPipeline Queue Breakdown: {q_items}")
    except Exception as e:
        print(f"Database error: {e}")

def cmd_sort(args):
    print("Executing Music Sort & Delta Comparison Engine...")
    script = os.path.join(PROJECT_ROOT, "functions", "pipeline", "music_sort_engine.py")
    subprocess.run([sys.executable, script])

def cmd_modify(args):
    print("Running Audio Modification & Sidecar Utility...")
    script = os.path.join(PROJECT_ROOT, "functions", "enrichment", "sidecar_utility.py")
    cmd = [sys.executable, script]
    if args.target:
        cmd.extend(["--path", args.target])
    subprocess.run(cmd)

def cmd_create(args):
    print("Auto-generating Genre Cloud & Local Playlists...")
    from functions.online.genre_playlist_creator import scan_and_generate_genre_playlists
    res = scan_and_generate_genre_playlists()
    print(f"✓ Created {len(res.get('playlists', []))} genre playlists ({res.get('total_tracks', 0):,} tracks).")

def cmd_pristine(args):
    print("Running Pristine Clean & Mother Copy Resolution Engine...")
    from functions.library.pristine_mother_copy import resolve_pristine_catalog, get_pristine_summary
    resolve_pristine_catalog()
    s = get_pristine_summary()
    m = s.get("metrics", {})
    print(f"✓ Resolved {m.get('total_works', 0):,} unique works.")
    print(f"  - Physical Vinyl Provenance Wins: {m.get('vinyl_wins', 0):,}")
    print(f"  - Lossless Mother Copies:         {m.get('lossless_mothers', 0):,}")
    print(f"  - 320k High MP3 Mothers:          {m.get('bitrate_320_count', 0):,}")

def cmd_ingest(args):
    print("Ingesting Data and Artwork Blobs to PostgreSQL...")
    if args.artwork_only:
        script = os.path.join(PROJECT_ROOT, "scripts", "ingest_artwork_blobs_to_pg.py")
    else:
        script = os.path.join(PROJECT_ROOT, "scripts", "ingest_to_postgres.py")
    subprocess.run([sys.executable, script])

def cmd_archive(args):
    print("Executing Comprehensive CSV & Script Archive...")
    script = os.path.join(PROJECT_ROOT, "scripts", "archive_and_merge_csvs.py")
    subprocess.run([sys.executable, script])

def main():
    parser = argparse.ArgumentParser(description="CrateDigging Master Helper Toolkit (CLI)")
    subparsers = parser.add_subparsers(dest="command", help="Available subcommands")

    # status
    subparsers.add_parser("status", help="Show live database and worker status")

    # sort
    subparsers.add_parser("sort", help="Run music sort & delta comparison engine")

    # modify
    modify_p = subparsers.add_parser("modify", help="Apply tags, lyrics, and generate companion sidecars")
    modify_p.add_argument("--path", dest="target", help="Specific file or directory to tag/modify")

    # create
    subparsers.add_parser("create", help="Create genre cloud/local playlists (M3U + JSON)")

    # pristine
    subparsers.add_parser("pristine", help="Run Pristine Clean / Mother Copy resolution")

    # ingest
    ingest_p = subparsers.add_parser("ingest", help="Ingest datasets or artwork blobs to PostgreSQL")
    ingest_p.add_argument("--artwork-only", action="store_true", help="Ingest only binary artwork blobs")

    # archive
    subparsers.add_parser("archive", help="Merge CSVs and create tarball archives")

    args = parser.parse_args()
    if not args.command:
        parser.print_help()
        sys.exit(1)

    cmds = {
        "status": cmd_status,
        "sort": cmd_sort,
        "modify": cmd_modify,
        "create": cmd_create,
        "pristine": cmd_pristine,
        "ingest": cmd_ingest,
        "archive": cmd_archive
    }

    cmds[args.command](args)

if __name__ == "__main__":
    main()
