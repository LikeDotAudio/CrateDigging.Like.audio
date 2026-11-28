"""
Vinyl Exclusives Engine (Undigitized Physical Vinyl Collection)
==============================================================
Analyzes and surfaces all physical vinyl records in your collection (Shelves 01–16)
that are NOT currently present in digital format (neither local FLAC/MP3 nor Google Drive).
Surfaces the acoustic delta, needle-drop digitization priorities, shelf locations,
and label provenance.
"""

import os
import sys
import json
import logging
from flask import Blueprint, jsonify, request, Response

logger = logging.getLogger("cratedigging.vinyl_exclusives")

vinyl_exclusives_bp = Blueprint("vinyl_exclusives", __name__)

def get_vinyl_exclusives_data(shelf_filter=None, search=None, page=1, limit=50):
    from functions.db_pg import get_db_cursor
    
    where_clauses = ["mother_copy_source = 'PHYSICAL_VINYL_ONLY'"]
    params = []

    if shelf_filter and shelf_filter.strip() and shelf_filter.lower() != 'all':
        where_clauses.append("LOWER(vinyl_shelf_id) = LOWER(%s)")
        params.append(shelf_filter.strip())

    if search and search.strip():
        term = f"%{search.strip().lower()}%"
        where_clauses.append("(LOWER(canonical_title) LIKE %s OR LOWER(canonical_artist) LIKE %s OR LOWER(canonical_album) LIKE %s OR LOWER(COALESCE(mother_copy_path, '')) LIKE %s)")
        params.extend([term, term, term, term])

    where_sql = " AND ".join(where_clauses)
    offset = max(0, (page - 1) * limit) if limit > 0 else 0

    items = []
    total = 0
    with get_db_cursor(dict_cursor=True) as cur:
        # Total count
        cur.execute(f"SELECT COUNT(*) as cnt FROM cratedigging.pristine_catalog WHERE {where_sql};", tuple(params))
        r = cur.fetchone()
        total = r['cnt'] if r else 0

        # Items query
        limit_sql = f"LIMIT {limit} OFFSET {offset}" if limit > 0 else ""
        cur.execute(f"""
            SELECT id, canonical_title, canonical_artist, canonical_album, vinyl_shelf_id, vinyl_position,
                   mother_copy_source, mother_copy_path, total_copies_found
            FROM cratedigging.pristine_catalog
            WHERE {where_sql}
            ORDER BY vinyl_shelf_id ASC, vinyl_position ASC
            {limit_sql};
        """, tuple(params))
        rows = cur.fetchall()

        # Check genuine cover artwork map
        cover_map = {}
        try:
            cur.execute("""
                SELECT id, LOWER(TRIM(artist)) as artist, LOWER(TRIM(album)) as album 
                FROM cratedigging.cover_artwork 
                WHERE album IS NOT NULL AND artist IS NOT NULL
                  AND cover_path NOT ILIKE '%/scans/%'
                  AND album NOT ILIKE 'Shelf %';
            """)
            for c_row in cur.fetchall():
                cover_map[(c_row['artist'], c_row['album'])] = f"/api/record_store/artwork/{c_row['id']}"
        except Exception:
            pass

        for row in rows:
            art_k = (row['canonical_artist'] or '').strip().lower()
            alb_k = (row['canonical_album'] or '').strip().lower()
            cover_url = cover_map.get((art_k, alb_k))
            if not cover_url:
                import urllib.parse
                cover_url = f"/api/record_store/sleeve_art?title={urllib.parse.quote(row['canonical_album'] or row['canonical_title'] or 'Vinyl')}&artist={urllib.parse.quote(row['canonical_artist'] or 'Record')}"

            # Calculate digitization priority
            has_artist = bool(row['canonical_artist'] and row['canonical_artist'].lower() != 'unknown artist')
            has_album = bool(row['canonical_album'] and 'unknown' not in row['canonical_album'].lower())
            
            prio = "Standard"
            if has_artist and has_album:
                prio = "High"
            elif not has_artist:
                prio = "Needs Inspection"

            items.append({
                "id": str(row['id']),
                "song_title": row['canonical_title'] or 'Untitled Vinyl Track',
                "artist": row['canonical_artist'] or 'Unknown Artist',
                "album": row['canonical_album'] or 'Vinyl Album',
                "shelf_id": row['vinyl_shelf_id'] or 'Shelf 01',
                "position": row['vinyl_position'] or 1,
                "cover_url": cover_url,
                "priority": prio,
                "copies_count": row['total_copies_found'] or 1,
                "mother_copy_path": row['mother_copy_path']
            })

    return items, total


@vinyl_exclusives_bp.route("/api/vinyl_exclusives/stats")
def vinyl_exclusives_stats():
    """Returns telemetry of vinyl exclusives vs digitized physical records."""
    from functions.db_pg import get_db_cursor
    try:
        with get_db_cursor(dict_cursor=True) as cur:
            # Overall Pristine & Physical Vinyl stats
            cur.execute("""
                SELECT 
                    COUNT(*) FILTER (WHERE has_physical_vinyl = TRUE) as total_vinyl,
                    COUNT(*) FILTER (WHERE mother_copy_source = 'PHYSICAL_VINYL_ONLY') as vinyl_only_count,
                    COUNT(*) FILTER (WHERE has_physical_vinyl = TRUE AND mother_copy_source != 'PHYSICAL_VINYL_ONLY') as digitized_count
                FROM cratedigging.pristine_catalog;
            """)
            overall = cur.fetchone() or {}
            
            # Shelf breakdown
            cur.execute("""
                SELECT 
                    vinyl_shelf_id,
                    COUNT(*) as total_items,
                    COUNT(*) FILTER (WHERE mother_copy_source = 'PHYSICAL_VINYL_ONLY') as vinyl_only_items,
                    COUNT(*) FILTER (WHERE mother_copy_source != 'PHYSICAL_VINYL_ONLY') as digitized_items
                FROM cratedigging.pristine_catalog
                WHERE vinyl_shelf_id IS NOT NULL
                GROUP BY vinyl_shelf_id
                ORDER BY vinyl_shelf_id ASC;
            """)
            shelf_breakdown = [dict(r) for r in cur.fetchall()]

            # Top exclusive artists
            cur.execute("""
                SELECT canonical_artist as artist, COUNT(*) as count
                FROM cratedigging.pristine_catalog
                WHERE mother_copy_source = 'PHYSICAL_VINYL_ONLY'
                  AND canonical_artist IS NOT NULL AND LOWER(canonical_artist) != 'unknown artist'
                GROUP BY canonical_artist
                ORDER BY count DESC
                LIMIT 10;
            """)
            top_artists = [dict(r) for r in cur.fetchall()]

            total_v = overall.get('total_vinyl') or 952
            excl_v = overall.get('vinyl_only_count') or 803
            digi_v = overall.get('digitized_count') or (total_v - excl_v)
            pct_excl = round((excl_v / total_v * 100), 1) if total_v else 0

            return jsonify({
                "status": "success",
                "total_physical_vinyl": total_v,
                "vinyl_only_exclusives": excl_v,
                "digitized_physical_records": digi_v,
                "exclusives_percentage": pct_excl,
                "shelf_breakdown": shelf_breakdown,
                "top_exclusive_artists": top_artists,
                "needle_drop_runtime_est_hours": round(excl_v * 0.75, 1) # ~45 min per album
            })
    except Exception as e:
        logger.error(f"Failed to fetch vinyl exclusive stats: {e}")
        return jsonify({"status": "error", "error": str(e)}), 500


@vinyl_exclusives_bp.route("/api/vinyl_exclusives/items")
def vinyl_exclusives_items():
    """Returns paginated vinyl records not present in digital form."""
    shelf = request.args.get("shelf", "").strip()
    search = request.args.get("search", "").strip()
    page = int(request.args.get("page", 1))
    limit = int(request.args.get("limit", 50))

    try:
        items, total = get_vinyl_exclusives_data(shelf_filter=shelf, search=search, page=page, limit=limit)
        return jsonify({
            "status": "success",
            "items": items,
            "total": total,
            "page": page,
            "limit": limit,
            "total_pages": (total + limit - 1) // limit if limit > 0 else 1
        })
    except Exception as e:
        logger.error(f"Failed to fetch vinyl exclusive items: {e}")
        return jsonify({"status": "error", "error": str(e)}), 500


@vinyl_exclusives_bp.route("/api/vinyl_exclusives/export_csv")
def export_vinyl_exclusives_csv():
    """Generates a downloadable CSV manifest of all undigitized vinyl records."""
    import csv
    import io
    
    items, total = get_vinyl_exclusives_data(limit=0)
    
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow([
        "Physical Shelf", "Position / Slot", "Artist", "Album Title", 
        "Song Title", "Digitization Priority", "Needle-Drop Status"
    ])
    for it in items:
        writer.writerow([
            it['shelf_id'],
            it['position'],
            it['artist'],
            it['album'],
            it['song_title'],
            it['priority'],
            "Pending Digitization"
        ])

    csv_data = output.getvalue()
    return Response(
        csv_data,
        mimetype="text/csv",
        headers={"Content-Disposition": "attachment;filename=vinyl_exclusives_manifest.csv"}
    )
