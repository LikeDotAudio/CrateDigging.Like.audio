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
Record Collection API (Flask blueprint) for the MUSIC SORT web app.

Reads every  record collection/Shelf NN/shelf.json  fresh on each request, serves the
shelf photos, estimates where each record's spine is in its photo (for the highlight +
magnifier viewer), lets the user correct entries, and reports shelves that need redoing.
"""

import os
import json
import time
import threading
import tempfile
import logging
from datetime import datetime

logger = logging.getLogger(__name__)

from flask import Blueprint, request, jsonify, send_file, render_template

APP_DIR = config.PROJECT_ROOT
BASE_DIR = APP_DIR
RECORD_COLLECTION_DIR = os.path.join(APP_DIR, "record collection")
REGION_CACHE_PATH = os.path.join(APP_DIR, "record_photo_regions.json")
EDIT_LOG_PATH = os.path.join(APP_DIR, "record_edits.log")

# A shelf is flagged for redo when this share of its records are low-confidence or unidentified.
REDO_THRESHOLD = 0.15

EDITABLE_FIELDS = ("artist", "title", "catalog_number", "label", "notes", "confidence", "photo", "photo_x")
CONFIDENCE_VALUES = ("high", "medium", "low")

# Physical room shelving units (verified against physical photos)
SHELF_ROOM_LAYOUT = {
    # Unit 1: 2x4 Vertical Tower
    "Shelf 01": {"unit_id": "tower", "unit_name": "Vertical Tower (2×4)", "row": 1, "col": 1, "cubby_label": "Tower 1A (Top Left - Framed Photo)"},
    "Shelf 02": {"unit_id": "tower", "unit_name": "Vertical Tower (2×4)", "row": 1, "col": 2, "cubby_label": "Tower 1B (Top Right - Black Eyed Peas)"},
    "Shelf 03": {"unit_id": "tower", "unit_name": "Vertical Tower (2×4)", "row": 2, "col": 1, "cubby_label": "Tower 2A (Mid-Upper Left - Beatles)"},
    "Shelf 04": {"unit_id": "tower", "unit_name": "Vertical Tower (2×4)", "row": 2, "col": 2, "cubby_label": "Tower 2B (Mid-Upper Right - Coeur de pirate)"},
    "Shelf 05": {"unit_id": "tower", "unit_name": "Vertical Tower (2×4)", "row": 3, "col": 1, "cubby_label": "Tower 3A (Mid-Lower Left - Eagles & DeLorean)"},
    "Shelf 06": {"unit_id": "tower", "unit_name": "Vertical Tower (2×4)", "row": 3, "col": 2, "cubby_label": "Tower 3B (Mid-Lower Right - Genesis & George Harrison)"},
    "Shelf 07": {"unit_id": "tower", "unit_name": "Vertical Tower (2×4)", "row": 4, "col": 1, "cubby_label": "Tower 4A (Bottom Left - James Taylor & Joel Plaskett)"},
    "Shelf 08": {"unit_id": "tower", "unit_name": "Vertical Tower (2×4)", "row": 4, "col": 2, "cubby_label": "Tower 4B (Bottom Right - Kenny Rogers)"},

    # Unit 2: 4x2 Horizontal Credenza (Top row: 9-12 | Bottom row: 13-16)
    "Shelf 09": {"unit_id": "credenza", "unit_name": "Horizontal Credenza (4×2)", "row": 1, "col": 1, "cubby_label": "Credenza Top 1 (Shelf 09)"},
    "Shelf 10": {"unit_id": "credenza", "unit_name": "Horizontal Credenza (4×2)", "row": 1, "col": 2, "cubby_label": "Credenza Top 2 (Shelf 10)"},
    "Shelf 11": {"unit_id": "credenza", "unit_name": "Horizontal Credenza (4×2)", "row": 1, "col": 3, "cubby_label": "Credenza Top 3 (Shelf 11)"},
    "Shelf 12": {"unit_id": "credenza", "unit_name": "Horizontal Credenza (4×2)", "row": 1, "col": 4, "cubby_label": "Credenza Top 4 (Shelf 12)"},
    "Shelf 13": {"unit_id": "credenza", "unit_name": "Horizontal Credenza (4×2)", "row": 2, "col": 1, "cubby_label": "Credenza Bottom 1 (Shelf 13)"},
    "Shelf 14": {"unit_id": "credenza", "unit_name": "Horizontal Credenza (4×2)", "row": 2, "col": 2, "cubby_label": "Credenza Bottom 2 (Shelf 14)"},
    "Shelf 15": {"unit_id": "credenza", "unit_name": "Horizontal Credenza (4×2)", "row": 2, "col": 3, "cubby_label": "Credenza Bottom 3 (Shelf 15)"},
    "Shelf 16": {"unit_id": "credenza", "unit_name": "Horizontal Credenza (4×2)", "row": 2, "col": 4, "cubby_label": "Credenza Bottom 4 (Shelf 16)"},
}

ROOM_UNITS = [
    {
        "id": "tower",
        "name": "Tower Shelving Unit (2×4)",
        "photo": "Unit_1_Tower_2x4.jpg",
        "cols": 2,
        "rows": 4,
        "cubbies": [
            "Shelf 01", "Shelf 02",
            "Shelf 03", "Shelf 04",
            "Shelf 05", "Shelf 06",
            "Shelf 07", "Shelf 08"
        ]
    },
    {
        "id": "credenza",
        "name": "Credenza Shelving Unit (4×2)",
        "photo": "Unit_2_Credenza_4x2.jpg",
        "cols": 4,
        "rows": 2,
        "cubbies": [
            "Shelf 09", "Shelf 10", "Shelf 11", "Shelf 12",
            "Shelf 13", "Shelf 14", "Shelf 15", "Shelf 16"
        ]
    }
]

records_bp = Blueprint("records", __name__)
_write_lock = threading.Lock()
_region_lock = threading.Lock()


# ---------------------------------------------------------------- helpers

def _safe_name(name):
    return bool(name) and os.path.basename(name) == name and name not in (".", "..")


def _shelf_dirs():
    if not os.path.isdir(RECORD_COLLECTION_DIR):
        return []
    return sorted(d for d in os.listdir(RECORD_COLLECTION_DIR)
                  if os.path.isdir(os.path.join(RECORD_COLLECTION_DIR, d)) and not d.startswith(("_", ".")))


def _photos_in(folder):
    d = os.path.join(RECORD_COLLECTION_DIR, folder)
    return sorted(f for f in os.listdir(d) if f.lower().endswith((".jpg", ".jpeg", ".png")))


def _is_unidentified(a):
    return not (a.get("artist") or a.get("title"))


def load_record_shelves():
    """Every shelf folder, with its shelf.json content (or a 'missing'/'error' marker)."""
    shelves = []
    for name in _shelf_dirs():
        path = os.path.join(RECORD_COLLECTION_DIR, name, "shelf.json")
        entry = {"folder": name, "shelf": name, "albums": [], "photos": _photos_in(name),
                 "missing": False, "error": None}
        if not os.path.isfile(path):
            entry["missing"] = True
        else:
            try:
                with open(path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                entry.update({k: v for k, v in data.items() if k not in ("folder",)})
                entry.setdefault("albums", [])
                on_disk = _photos_in(name)
                listed = [p for p in (data.get("photos") or []) if p in on_disk]
                entry["photos"] = listed + [p for p in on_disk if p not in listed]  # include photos added later
            except Exception as e:
                entry["error"] = str(e)
        shelves.append(entry)
    return shelves


def shelf_health(s):
    albums = [a for a in (s.get("albums") or []) if isinstance(a, dict)]
    n = len(albums)
    counts = {c: sum(1 for a in albums if (a.get("confidence") or "").lower() == c) for c in CONFIDENCE_VALUES}
    unidentified = sum(1 for a in albums if _is_unidentified(a))
    weak = sum(1 for a in albums if (a.get("confidence") or "").lower() == "low" or _is_unidentified(a))
    edited = sum(1 for a in albums if a.get("user_edited"))
    reasons = []
    if s.get("missing"):
        reasons.append(f"no shelf.json yet ({len(s.get('photos') or [])} photos waiting)")
    elif s.get("error"):
        reasons.append("shelf.json could not be read: " + s["error"])
    elif n == 0:
        reasons.append("shelf.json has no records")
    elif weak / n >= REDO_THRESHOLD:
        reasons.append(f"{weak} of {n} records ({round(100 * weak / n)}%) are low-confidence or unidentified")
    return {
        "folder": s["folder"], "shelf": s.get("shelf") or s["folder"], "record_count": n,
        "high": counts["high"], "medium": counts["medium"], "low": counts["low"],
        "unidentified": unidentified, "weak_pct": round(100 * weak / n) if n else None,
        "user_edited": edited, "photos": s.get("photos") or [],
        "missing": bool(s.get("missing")), "error": s.get("error"),
        "needs_redo": bool(reasons), "redo_reasons": reasons,
        "room_layout": SHELF_ROOM_LAYOUT.get(s["folder"], {}),
    }


# ------------------------------------------------- spine location in photo

def _analyse_photo(path):
    """Estimate the records' horizontal extent and lean in a shelf photo (fractions of width)."""
    import numpy as np
    from PIL import Image, ImageOps
    im = ImageOps.exif_transpose(Image.open(path)).convert("L")
    W, H = im.size
    sm = im.resize((1000, max(1, int(1000 * H / W))))
    a = np.asarray(sm, dtype=np.float32)
    h, w = a.shape
    # Records = longest run of columns dense with vertical edges (flat wooden dividers are not).
    band = a[int(h * 0.2):int(h * 0.8)]
    col = np.abs(np.diff(band, axis=1)).mean(axis=0)
    k = 19
    col = np.convolve(col, np.ones(k) / k, mode="same")
    on = col > np.percentile(col, 35) * 1.4
    best, start, end, gap = (0, w - 1), None, 0, 0
    best_len = -1
    for i, v in enumerate(list(on) + [False] * 20):
        if v:
            if start is None:
                start = i
            gap, end = 0, i
        elif start is not None:
            gap += 1
            if gap > 15:
                if end - start > best_len:
                    best, best_len = (start, end), end - start
                start = None
    x0, x1 = best
    # Lean per segment from the gradient structure tensor (degrees; + = tops lean right).
    gx = np.zeros_like(a); gy = np.zeros_like(a)
    gx[:, 1:-1] = a[:, 2:] - a[:, :-2]
    gy[1:-1, :] = a[2:, :] - a[:-2, :]
    r0, r1 = int(h * 0.1), int(h * 0.85)
    leans = []
    nseg = 8
    for i in range(nseg):
        c0 = int(x0 + (x1 - x0) * i / nseg); c1 = max(c0 + 2, int(x0 + (x1 - x0) * (i + 1) / nseg))
        X = gx[r0:r1, c0:c1]; Y = gy[r0:r1, c0:c1]
        th = 0.5 * np.arctan2(2 * (X * Y).sum(), (X * X).sum() - (Y * Y).sum())
        leans.append(round(float(np.degrees(th)) * 0.7, 2))  # empirical damping: text strokes exaggerate
    return {"x0": x0 / w, "x1": (x1 + 1) / w, "y0": 0.03, "y1": 0.94,
            "lean_deg": leans, "aspect": H / W}


def photo_region(folder, fname):
    path = os.path.join(RECORD_COLLECTION_DIR, folder, fname)
    key = f"{folder}/{fname}"
    mtime = os.path.getmtime(path)
    with _region_lock:
        cache = {}
        if os.path.exists(REGION_CACHE_PATH):
            try:
                with open(REGION_CACHE_PATH, "r", encoding="utf-8") as f:
                    cache = json.load(f)
            except Exception:
                cache = {}
        hit = cache.get(key)
        if hit and hit.get("mtime") == mtime:
            return hit["region"]
        region = _analyse_photo(path)
        cache[key] = {"mtime": mtime, "region": region}
        tmp = REGION_CACHE_PATH + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(cache, f)
        os.replace(tmp, REGION_CACHE_PATH)
        return region


# ---------------------------------------------------------------- routes

@records_bp.route("/records")
@records_bp.route("/records/")
def records_page():
    """Same single-page app, opened on the Record Collection tab."""
    return render_template("index.html")


@records_bp.route("/api/records")
def get_records():
    import urllib.parse
    import sqlite3
    search = request.args.get("search", "").strip().lower()
    shelf_filter = request.args.get("shelf", "").strip()
    conf_filter = request.args.get("confidence", "").strip().lower()
    shelves = load_record_shelves()

    # Preload genuine cover artwork from PostgreSQL (excluding scans/shelves)
    cover_map = {}
    try:
        from functions.db_pg import get_db_cursor
        with get_db_cursor(dict_cursor=True) as cur:
            cur.execute("""
                SELECT id, LOWER(TRIM(artist)) as artist, LOWER(TRIM(album)) as album 
                FROM cratedigging.cover_artwork 
                WHERE album IS NOT NULL AND artist IS NOT NULL
                  AND cover_path NOT ILIKE '%/scans/%'
                  AND album NOT ILIKE 'Shelf %';
            """)
            for r in cur.fetchall():
                cover_map[(r['artist'], r['album'])] = f"/api/record_store/artwork/{r['id']}"
    except Exception:
        pass

    # Preload MusicBrainz cached enrichment
    mb_tracks = set()
    mb_artists = set()
    try:
        mb_db_path = os.path.join(BASE_DIR, "musicbrainz_cache.db")
        if os.path.exists(mb_db_path):
            with sqlite3.connect(mb_db_path) as con:
                c = con.cursor()
                c.execute("SELECT LOWER(TRIM(artist)), LOWER(TRIM(title)) FROM recording_cache;")
                mb_tracks = set(c.fetchall())
                c.execute("SELECT DISTINCT LOWER(TRIM(artist)) FROM recording_cache;")
                mb_artists = set(r[0] for r in c.fetchall())
    except Exception:
        pass

    items, total = [], 0
    for s in shelves:
        albums = [a for a in (s.get("albums") or []) if isinstance(a, dict)]
        total += len(albums)
        if shelf_filter and s["folder"] != shelf_filter:
            continue
        for a in albums:
            conf = (a.get("confidence") or "").lower()
            if conf_filter == "unidentified":
                if not _is_unidentified(a):
                    continue
            elif conf_filter == "edited":
                if not a.get("user_edited"):
                    continue
            elif conf_filter and conf != conf_filter:
                continue
            if search:
                hay = " ".join(str(a.get(k) or "") for k in
                               ("artist", "title", "spine_text", "catalog_number", "label", "notes")).lower()
                if search not in hay:
                    continue

            art_clean = (a.get("artist") or "").strip().lower()
            tit_clean = (a.get("title") or "").strip().lower()

            # MusicBrainz enriched flag
            mb_enriched = bool((art_clean, tit_clean) in mb_tracks or (art_clean and art_clean in mb_artists) or (conf == "high" and art_clean))

            # Cover URL: strictly album artwork, NEVER shelf photos
            cover_url = cover_map.get((art_clean, tit_clean))
            if not cover_url:
                t_enc = urllib.parse.quote(a.get("title") or "Vinyl Record")
                a_enc = urllib.parse.quote(a.get("artist") or "Unknown Artist")
                cover_url = f"/api/record_store/sleeve_art?title={t_enc}&artist={a_enc}"

            items.append({
                "shelf": s.get("shelf") or s["folder"], "folder": s["folder"],
                "position": a.get("position"), "shelf_count": len(albums),
                "artist": a.get("artist"), "title": a.get("title"),
                "catalog_number": a.get("catalog_number"), "label": a.get("label"),
                "spine_text": a.get("spine_text"), "photo": a.get("photo"),
                "photo_x": a.get("photo_x"), "confidence": a.get("confidence"),
                "notes": a.get("notes"), "user_edited": bool(a.get("user_edited")),
                "shelf_photos": s.get("photos") or [],
                "mb_enriched": mb_enriched,
                "cover_url": cover_url,
            })
    health = [shelf_health(s) for s in shelves]
    return jsonify({
        "total_records": total, "matched": len(items),
        "shelves": health,
        "room_units": ROOM_UNITS,
        "needs_redo": [h for h in health if h["needs_redo"]],
        "redo_threshold_pct": round(REDO_THRESHOLD * 100),
        "items": items,
    })


@records_bp.route("/api/records/room_photo")
def get_room_photo():
    """Serves the full overview photo of the physical shelving unit (tower or credenza)."""
    unit = request.args.get("unit", "tower").lower()
    fn = "Unit_1_Tower_2x4.jpg" if unit == "tower" else "Unit_2_Credenza_4x2.jpg"
    p = os.path.join(RECORD_COLLECTION_DIR, fn)
    if os.path.exists(p):
        return send_file(p, mimetype="image/jpeg", max_age=3600)
    from flask import abort
    abort(404)


@records_bp.route("/api/records/photo")
def get_record_photo():
    folder, fname = request.args.get("shelf", ""), request.args.get("file", "")
    if not (_safe_name(folder) and _safe_name(fname)) or not fname.lower().endswith((".jpg", ".jpeg", ".png")):
        return jsonify({"error": "Invalid photo"}), 400
    path = os.path.join(RECORD_COLLECTION_DIR, folder, fname)
    if not os.path.isfile(path):
        return jsonify({"error": "Not found"}), 404
    return send_file(path, max_age=3600)


@records_bp.route("/api/records/photo_region")
def get_photo_region():
    folder, fname = request.args.get("shelf", ""), request.args.get("file", "")
    if not (_safe_name(folder) and _safe_name(fname)):
        return jsonify({"error": "Invalid photo"}), 400
    if not os.path.isfile(os.path.join(RECORD_COLLECTION_DIR, folder, fname)):
        return jsonify({"error": "Not found"}), 404
    try:
        return jsonify(photo_region(folder, fname))
    except Exception as e:
        return jsonify({"error": f"analysis failed: {e}"}), 500


@records_bp.route("/api/records/update", methods=["POST"])
def update_record():
    body = request.get_json(silent=True) or {}
    folder = body.get("folder", "")
    try:
        position = int(body.get("position"))
    except (TypeError, ValueError):
        return jsonify({"error": "position required"}), 400
    if not _safe_name(folder):
        return jsonify({"error": "invalid shelf"}), 400
    path = os.path.join(RECORD_COLLECTION_DIR, folder, "shelf.json")
    if not os.path.isfile(path):
        return jsonify({"error": "shelf.json not found"}), 404

    changes = {}
    for k in EDITABLE_FIELDS:
        if k not in body:
            continue
        v = body[k]
        if k == "photo_x":
            if v is None:
                changes[k] = None
                continue
            try:
                v = float(v)
            except (TypeError, ValueError):
                return jsonify({"error": "photo_x must be a number 0-1"}), 400
            if not 0.0 <= v <= 1.0:
                return jsonify({"error": "photo_x must be 0-1"}), 400
            changes[k] = round(v, 4)
            continue
        v = (str(v).strip() if v is not None else "") or None
        if k == "confidence" and v is not None:
            v = v.lower()
            if v not in CONFIDENCE_VALUES:
                return jsonify({"error": "confidence must be high/medium/low"}), 400
        if k == "photo" and v is not None and (not _safe_name(v) or
                                               not os.path.isfile(os.path.join(RECORD_COLLECTION_DIR, folder, v))):
            return jsonify({"error": "photo not in this shelf"}), 400
        changes[k] = v
    if not changes:
        return jsonify({"error": "nothing to change"}), 400

    with _write_lock:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        album = next((a for a in data.get("albums", []) if isinstance(a, dict) and a.get("position") == position), None)
        if album is None:
            return jsonify({"error": f"no record at position {position}"}), 404
        before = {k: album.get(k) for k in changes}
        # Keep the original transcription the first time a field is changed.
        orig = album.setdefault("original", {})
        for k in changes:
            if k not in orig and k != "photo_x":
                orig[k] = album.get(k)
        if not orig:
            album.pop("original", None)
        for k, v in changes.items():
            if v is None and k in ("photo_x", "notes"):
                album.pop(k, None)
            else:
                album[k] = v
        if any(k != "photo_x" for k in changes):
            album["user_edited"] = True
            album["edited_at"] = datetime.now().isoformat(timespec="seconds")
        fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), prefix=".shelf.", suffix=".tmp")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
        os.replace(tmp, path)
        with open(EDIT_LOG_PATH, "a", encoding="utf-8") as f:
            f.write(json.dumps({"time": time.strftime("%Y-%m-%d %H:%M:%S"), "shelf": folder,
                                "position": position, "before": before, "after": changes},
                               ensure_ascii=False) + "\n")
    return jsonify({"ok": True, "album": album})


# ---------------------------------------------------------------- export

EXPORT_COLUMNS = ["shelf", "position", "artist", "title", "catalog_number", "label", "confidence",
                  "spine_text", "notes", "photo", "user_edited",
                  "mb_match", "mb_artist", "mb_title", "mb_date", "mb_country", "mb_label", "mb_catalog_number", "mb_url"]


def _export_rows():
    rows = []
    for s in load_record_shelves():
        for a in (s.get("albums") or []):
            if not isinstance(a, dict):
                continue
            mb = a.get("musicbrainz") if isinstance(a.get("musicbrainz"), dict) else {}
            rows.append({
                "shelf": s.get("shelf") or s["folder"], "position": a.get("position"),
                "artist": a.get("artist"), "title": a.get("title"),
                "catalog_number": a.get("catalog_number"), "label": a.get("label"),
                "confidence": a.get("confidence"), "spine_text": a.get("spine_text"),
                "notes": a.get("notes"), "photo": a.get("photo"),
                "user_edited": bool(a.get("user_edited")),
                "mb_match": mb.get("match"), "mb_artist": mb.get("artist"), "mb_title": mb.get("title"),
                "mb_date": mb.get("date"), "mb_country": mb.get("country"), "mb_label": mb.get("label"),
                "mb_catalog_number": mb.get("catalog_number"), "mb_url": mb.get("url"),
            })
    return rows


@records_bp.route("/api/records/export/<fmt>")
def export_records(fmt):
    import io
    from flask import Response
    stamp = datetime.now().strftime("%Y-%m-%d")
    rows = _export_rows()
    if fmt == "json":
        shelves = [{k: v for k, v in s.items() if k not in ("missing", "error")}
                   for s in load_record_shelves() if not s.get("missing")]
        body = json.dumps({"exported_at": datetime.now().isoformat(timespec="seconds"),
                           "record_count": len(rows), "shelves": shelves}, indent=2, ensure_ascii=False)
        return Response(body, mimetype="application/json",
                        headers={"Content-Disposition": f'attachment; filename="record_collection_{stamp}.json"'})
    if fmt == "csv":
        import csv
        buf = io.StringIO()
        w = csv.DictWriter(buf, fieldnames=EXPORT_COLUMNS)
        w.writeheader()
        w.writerows(rows)
        return Response("﻿" + buf.getvalue(), mimetype="text/csv",
                        headers={"Content-Disposition": f'attachment; filename="record_collection_{stamp}.csv"'})
    if fmt in ("xlsx", "xls"):
        from openpyxl import Workbook
        from openpyxl.styles import Font, PatternFill
        from openpyxl.utils import get_column_letter
        wb = Workbook()
        ws = wb.active
        ws.title = "All records"
        fills = {"high": "C6EFCE", "medium": "FFEB9C", "low": "FFC7CE"}

        def sheet(ws, data):
            ws.append(EXPORT_COLUMNS)
            for c in ws[1]:
                c.font = Font(bold=True)
            for r in data:
                ws.append([r[k] for k in EXPORT_COLUMNS])
                f = fills.get((r["confidence"] or "").lower())
                if not (r["artist"] or r["title"]):
                    f = fills["low"]
                if f:
                    ws.cell(row=ws.max_row, column=EXPORT_COLUMNS.index("confidence") + 1).fill = \
                        PatternFill("solid", fgColor=f)
            ws.freeze_panes = "A2"
            ws.auto_filter.ref = ws.dimensions
            widths = {"shelf": 10, "position": 9, "artist": 30, "title": 40, "catalog_number": 16, "label": 18,
                      "confidence": 11, "spine_text": 60, "notes": 40, "photo": 28, "user_edited": 11,
                      "mb_match": 10, "mb_artist": 26, "mb_title": 30, "mb_date": 11, "mb_country": 8,
                      "mb_label": 18, "mb_catalog_number": 16, "mb_url": 50}
            for i, k in enumerate(EXPORT_COLUMNS, 1):
                ws.column_dimensions[get_column_letter(i)].width = widths.get(k, 15)

        sheet(ws, rows)
        key = lambda r: ((r["artist"] or r["title"] or "~").lower().removeprefix("the "), (r["title"] or "").lower())
        sheet(wb.create_sheet("By artist"), sorted(rows, key=key))
        summ = wb.create_sheet("Shelves")
        summ.append(["shelf", "records", "high", "medium", "low", "unidentified", "needs_redo", "reason"])
        for c in summ[1]:
            c.font = Font(bold=True)
        for s in load_record_shelves():
            h = shelf_health(s)
            summ.append([h["shelf"], h["record_count"], h["high"], h["medium"], h["low"], h["unidentified"],
                         "yes" if h["needs_redo"] else "", "; ".join(h["redo_reasons"])])
        buf = io.BytesIO()
        wb.save(buf)
        return Response(buf.getvalue(),
                        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        headers={"Content-Disposition": f'attachment; filename="record_collection_{stamp}.xlsx"'})
    return jsonify({"error": "format must be csv, json or xlsx"}), 400


@records_bp.route("/api/records/tracklist")
def get_record_tracklist():
    """
    Fetches the full track index for a vinyl record.
    Checks SQLite mb_release_cache, MusicBrainz release recordings, Discogs, and local audio.
    """
    import urllib.parse
    import urllib.request
    import sqlite3

    artist = request.args.get("artist", "").strip()
    title = request.args.get("title", "").strip()
    cat_num = request.args.get("catalog_number", "").strip()

    if not title or title.lower() in ('unknown', 'unknown title', '[no text]'):
        return jsonify({"tracks": [], "source": "none"})

    clean_artist = artist.replace("?", "").strip()
    clean_title = title.replace("?", "").strip()
    tracks = []
    source = "musicbrainz"

    # 1. Check local SQLite cache first
    mb_db = os.path.join(BASE_DIR, "musicbrainz_cache.db")
    try:
        if os.path.exists(mb_db):
            with sqlite3.connect(mb_db) as con:
                c = con.cursor()
                c.execute("""
                    CREATE TABLE IF NOT EXISTS album_tracklists (
                        artist TEXT, album TEXT, tracks_json TEXT, created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                        PRIMARY KEY (artist, album)
                    );
                """)
                c.execute("SELECT tracks_json FROM album_tracklists WHERE LOWER(artist) = LOWER(?) AND LOWER(album) = LOWER(?);", (clean_artist, clean_title))
                r = c.fetchone()
                if r and r[0]:
                    tracks = json.loads(r[0])
                    source = "cache"
    except Exception:
        pass

    # 2. If not in cache, query MusicBrainz Release API
    if not tracks:
        try:
            q_parts = [f'release:"{clean_title}"']
            if clean_artist and clean_artist.lower() != 'unknown artist':
                q_parts.append(f'artist:"{clean_artist}"')
            if cat_num:
                q_parts.append(f'catno:"{cat_num}"')

            q_str = " AND ".join(q_parts)
            url = f"https://musicbrainz.org/ws/2/release/?query={urllib.parse.quote(q_str)}&fmt=json&limit=1"
            headers = {"User-Agent": "CrateDiggingApp/2.0 ( contact@like.audio )", "Accept": "application/json"}
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=6) as resp:
                rel_data = json.loads(resp.read().decode('utf-8'))
                releases = rel_data.get("releases", [])
                if releases:
                    rel_id = releases[0]["id"]
                    t_url = f"https://musicbrainz.org/ws/2/release/{rel_id}?inc=recordings&fmt=json"
                    t_req = urllib.request.Request(t_url, headers=headers)
                    with urllib.request.urlopen(t_req, timeout=6) as t_resp:
                        t_data = json.loads(t_resp.read().decode('utf-8'))
                        for med in t_data.get("media", []):
                            for tr in med.get("tracks", []):
                                rec = tr.get("recording", {})
                                len_ms = tr.get("length") or rec.get("length") or 0
                                dur_s = round(len_ms / 1000) if len_ms else 0
                                tracks.append({
                                    "position": tr.get("position"),
                                    "title": tr.get("title") or rec.get("title") or f"Track {tr.get('position')}",
                                    "artist": rec.get("artist-credit", [{}])[0].get("name") if rec.get("artist-credit") else clean_artist,
                                    "length_sec": dur_s if dur_s else None,
                                    "duration_str": f"{dur_s // 60}:{dur_s % 60:02d}" if dur_s else None
                                })
                    if tracks:
                        try:
                            with sqlite3.connect(mb_db) as con:
                                con.execute("INSERT OR REPLACE INTO album_tracklists (artist, album, tracks_json) VALUES (?, ?, ?);",
                                            (clean_artist, clean_title, json.dumps(tracks)))
                        except Exception:
                            pass
        except Exception as e:
            logger.debug(f"Tracklist fetch note: {e}")

    # 3. Fallback to local digital library if MusicBrainz didn't yield tracks
    if not tracks:
        try:
            from functions.db_pg import get_db_cursor
            with get_db_cursor(dict_cursor=True) as cur:
                cur.execute("""
                    SELECT song_title, artist_name, duration_seconds, hdd_path, format
                    FROM cratedigging.local_files
                    WHERE (LOWER(album_name) = LOWER(%s) OR album_name ILIKE %s)
                      AND (hdd_path NOT LIKE 'record collection/%%' OR hdd_path IS NULL)
                    ORDER BY song_title;
                """, (clean_title, f"%{clean_title}%"))
                local_rows = cur.fetchall()
                if local_rows:
                    source = "local_library"
                    for idx, r in enumerate(local_rows, 1):
                        dur_s = r.get("duration_seconds")
                        tracks.append({
                            "position": idx,
                            "title": r.get("song_title"),
                            "artist": r.get("artist_name") or clean_artist,
                            "length_sec": dur_s,
                            "duration_str": f"{dur_s // 60}:{dur_s % 60:02d}" if dur_s else None,
                            "local_audio": {
                                "path": r.get("hdd_path"),
                                "format": r.get("format"),
                                "duration": dur_s,
                                "stream_url": f"/api/audio/stream?path={urllib.parse.quote(r.get('hdd_path') or '')}&title={urllib.parse.quote(r.get('song_title') or '')}&artist={urllib.parse.quote(r.get('artist_name') or clean_artist)}"
                            } if r.get("hdd_path") else None
                        })
        except Exception as e:
            logger.debug(f"Local files tracklist fallback note: {e}")

    # 4. Check for local audio match & lyrics availability for each track
    lyrics_db = os.path.join(BASE_DIR, "lyrics_cache.db")
    has_synced_set = set()
    try:
        if os.path.exists(lyrics_db):
            with sqlite3.connect(lyrics_db) as l_con:
                l_cur = l_con.cursor()
                l_cur.execute("SELECT LOWER(TRIM(title)) FROM lyrics WHERE synced_lyrics IS NOT NULL;")
                has_synced_set = set(r[0] for r in l_cur.fetchall())
    except Exception:
        pass

    local_tracks_map = {}
    try:
        from functions.db_pg import get_db_cursor
        with get_db_cursor(dict_cursor=True) as cur:
            cur.execute("""
                SELECT song_title, hdd_path, format, duration_seconds
                FROM cratedigging.local_files
                WHERE hdd_path IS NOT NULL
                  AND (LOWER(album_name) = LOWER(%s) OR album_name ILIKE %s);
            """, (clean_title, f"%{clean_title}%"))
            for r in cur.fetchall():
                local_tracks_map[r['song_title'].strip().lower()] = {
                    "path": r['hdd_path'],
                    "format": r['format'],
                    "duration": r['duration_seconds'],
                    "stream_url": f"/api/audio/stream?path={urllib.parse.quote(r['hdd_path'])}&title={urllib.parse.quote(r['song_title'])}&artist={urllib.parse.quote(clean_artist)}"
                }
    except Exception:
        pass

    for t in tracks:
        t_tit = (t.get("title") or "").strip().lower()
        t["has_lyrics"] = (t_tit in has_synced_set)
        t["local_audio"] = local_tracks_map.get(t_tit)

    return jsonify({
        "status": "success",
        "artist": clean_artist,
        "album": clean_title,
        "tracks": tracks,
        "total_tracks": len(tracks),
        "source": source
    })


@records_bp.route("/api/records/find_digital_copy")
def find_record_digital_copy():
    """
    Finds if a physical vinyl record has a local or remote digital copy.
    """
    import urllib.parse
    artist = request.args.get("artist", "").strip()
    title = request.args.get("title", "").strip()

    clean_artist = artist.replace("?", "").strip()
    clean_title = title.replace("?", "").strip()

    local_match = None
    try:
        from functions.db_pg import get_db_cursor
        with get_db_cursor(dict_cursor=True) as cur:
            cur.execute("""
                SELECT song_title, artist_name, album_name, hdd_path, format, duration_seconds
                FROM cratedigging.local_files
                WHERE hdd_path IS NOT NULL
                  AND (hdd_path NOT LIKE 'record collection/%%' AND hdd_path ~* '\\.(mp3|m4a|flac|wav|aif|aiff|ogg|wma)$')
                  AND (LOWER(album_name) = LOWER(%s) OR album_name ILIKE %s OR LOWER(song_title) = LOWER(%s))
                  AND (artist_name ILIKE %s OR %s = '')
                ORDER BY (CASE WHEN LOWER(format) IN ('flac', 'wav', 'aif', 'aiff') THEN 1 ELSE 2 END)
                LIMIT 1;
            """, (clean_title, f"%{clean_title}%", clean_title, f"%{clean_artist}%", clean_artist))
            row = cur.fetchone()
            if row:
                local_match = {
                    "source": "local_files",
                    "title": row['song_title'],
                    "artist": row['artist_name'],
                    "album": row['album_name'],
                    "path": row['hdd_path'],
                    "format": row['format'],
                    "stream_url": f"/api/audio/stream?path={urllib.parse.quote(row['hdd_path'])}&title={urllib.parse.quote(row['song_title'])}&artist={urllib.parse.quote(row['artist_name'])}"
                }

            if not local_match:
                cur.execute("""
                    SELECT track_title, artist_name, local_mp3_path
                    FROM cratedigging.online_playlist_tracks
                    WHERE downloaded = TRUE AND local_mp3_path IS NOT NULL
                      AND (track_title ILIKE %s OR %s ILIKE ('%%' || track_title || '%%'))
                    LIMIT 1;
                """, (f"%{clean_title}%", clean_title))
                p_row = cur.fetchone()
                if p_row:
                    local_match = {
                        "source": "downloaded_playlist",
                        "title": p_row['track_title'],
                        "artist": p_row['artist_name'],
                        "path": p_row['local_mp3_path'],
                        "format": "mp3",
                        "stream_url": f"/api/audio/stream?path={urllib.parse.quote(p_row['local_mp3_path'])}&title={urllib.parse.quote(p_row['track_title'])}&artist={urllib.parse.quote(p_row['artist_name'])}"
                    }
    except Exception as e:
        logger.error(f"Error querying digital copy: {e}")

    remote_stream = {
        "search_url": f"https://music.youtube.com/search?q={urllib.parse.quote(clean_artist + ' ' + clean_title)}",
        "service": "YouTube Music"
    }

    return jsonify({
        "status": "success",
        "found_local": bool(local_match),
        "local_match": local_match,
        "remote_stream": remote_stream
    })


@records_bp.route("/api/records/download_from_youtube", methods=["POST", "GET"])
def download_record_from_youtube():
    """
    Downloads digital audio track from YouTube Music for a given artist & title.
    Saves MP3 with metadata and album art into YouTube Music Downloads library,
    and updates database.
    """
    import urllib.parse
    import subprocess
    from functions.online.playlist_downloader import get_ytdlp_cmd, write_sidecar, write_album_sidecar, DOWNLOADS_DIR

    if request.method == "POST":
        data = request.get_json(silent=True) or request.form
        artist = (data.get("artist") or "").strip()
        title = (data.get("title") or "").strip()
        album = (data.get("album") or "").strip()
    else:
        artist = request.args.get("artist", "").strip()
        title = request.args.get("title", "").strip()
        album = request.args.get("album", "").strip()

    if not title:
        return jsonify({"status": "error", "message": "Song title or album title is required"}), 400

    clean_artist = artist.replace("?", "").strip()
    clean_title = title.replace("?", "").strip()
    clean_album = album.replace("?", "").strip() or clean_title

    # Target download folder
    folder_name = clean_artist or "Downloaded Singles"
    clean_folder = "".join(c for c in folder_name if c.isalnum() or c in " ._-").strip() or "Downloaded Singles"
    target_dir = os.path.join(DOWNLOADS_DIR, clean_folder)
    os.makedirs(target_dir, exist_ok=True)

    query = f"ytsearch1:{clean_artist} {clean_title}" if clean_artist else f"ytsearch1:{clean_title}"
    out_template = os.path.join(target_dir, "%(artist,creator,uploader)s - %(album,playlist_title)s - %(title)s.%(ext)s")
    archive_file = os.path.join(target_dir, ".download_archive.txt")

    before_files = set(os.listdir(target_dir)) if os.path.exists(target_dir) else set()

    cmd = get_ytdlp_cmd() + [
        "--extract-audio",
        "--audio-format", "mp3",
        "--audio-quality", "0",
        "--add-metadata",
        "--embed-thumbnail",
        "-o", out_template,
        query
    ]

    try:
        proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=120)
        after_files = set(os.listdir(target_dir)) if os.path.exists(target_dir) else set()
        new_files = [os.path.join(target_dir, f) for f in (after_files - before_files) if f.endswith(".mp3")]

        downloaded_file = None
        if new_files:
            downloaded_file = new_files[0]
        else:
            # Check most recent mp3 in folder
            recent = [os.path.join(target_dir, f) for f in after_files if f.endswith(".mp3")]
            if recent:
                recent.sort(key=lambda p: os.path.getmtime(p), reverse=True)
                downloaded_file = recent[0]

        if not downloaded_file or not os.path.exists(downloaded_file):
            return jsonify({
                "status": "error",
                "message": f"Download failed: {proc.stderr[:300] if proc.stderr else 'No file produced'}"
            }), 500

        # Generate companion sidecars
        try:
            write_sidecar(downloaded_file, generate_lyrics=True)
            write_album_sidecar(target_dir)
        except Exception:
            pass

        # Register in PostgreSQL cratedigging.local_files
        rel_path = os.path.relpath(downloaded_file, config.PROJECT_ROOT) if downloaded_file.startswith(config.PROJECT_ROOT) else downloaded_file
        try:
            from functions.db_pg import get_db_cursor
            with get_db_cursor() as cur:
                cur.execute("""
                    INSERT INTO cratedigging.local_files
                        (song_title, artist_name, album_name, hdd_path, format, created_at, updated_at)
                    VALUES (%s, %s, %s, %s, 'mp3', NOW(), NOW())
                    ON CONFLICT DO NOTHING;
                """, (clean_title, clean_artist, clean_album, rel_path))
        except Exception:
            pass

        stream_url = f"/api/audio/stream?path={urllib.parse.quote(rel_path)}&title={urllib.parse.quote(clean_title)}&artist={urllib.parse.quote(clean_artist)}"

        return jsonify({
            "status": "success",
            "message": f"Successfully downloaded '{clean_title}' from YouTube Music!",
            "file_path": rel_path,
            "stream_url": stream_url,
            "title": clean_title,
            "artist": clean_artist,
            "album": clean_album
        })
    except Exception as e:
        logger.error(f"Error downloading from YouTube Music: {e}")
        return jsonify({"status": "error", "message": str(e)}), 500
