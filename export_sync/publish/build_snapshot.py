#!/usr/bin/env python3
"""
Build the published library for library.like.audio → export_sync/publish/out/

  out/data/songs.json   every song: title, artist, album, category, format, where it is, the local path, the Drive path
                        and Drive file id (→ https://drive.google.com/file/d/<id>/view), size, date added, awards
  out/data/meta.json    build time, counts
  out/index.html, app.js, style.css   the static, read-only viewer (search, filters, sorting, links)

Drive ids come from export_sync/publish/cache/drive_ids.json (rclone lsjson -R of #Music, which carries each file's ID).
Nothing private goes out: no lyrics text, no history, no cart, no credentials. Run by export_sync/publish/deploy.py.
"""
import json
import os
import re
import shutil
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, ROOT)
os.chdir(ROOT)
OUT = os.path.join(HERE, "out")
SITE = os.path.join(HERE, "site")                 # the viewer's own files (copied into out/)


def drive_ids():
    p = os.path.join(HERE, "cache", "drive_ids.json")
    if not os.path.exists(p):
        print("⚠ no Drive id listing yet (export_sync/publish/cache/drive_ids.json) — Drive links will be missing")
        return {}
    with open(p) as fh:
        return {d["Path"]: d.get("ID") for d in json.load(fh) if d.get("ID")}


def awards_index():
    try:
        from ingest.awards import awards as aw
        with aw._db() as c:
            rows = c.execute("SELECT family, category, year, title, artist FROM wins WHERE title <> '' AND artist <> ''").fetchall()
    except Exception:
        return {}
    k = lambda x: re.sub(r"[^\w]+", "", (x or "").lower())
    main = lambda a: re.split(r",| & | feat\.? | ft\.? | and ", a or "", flags=re.I)[0]
    idx = {}
    for f, cat, y, t, a in rows:
        idx.setdefault(k(t), []).append((k(main(a)), f"{aw.FAMILIES[f][2]} {y or ''} {aw.FAMILIES[f][0]} · {cat}".strip()))
    return idx, k, main


def main():
    t0 = time.time()
    from visualize import library_view as lv
    tracks, _ = lv.get_tracks()
    ids = drive_ids()
    aw = awards_index()
    artists, albums, cats, fmts = {}, {}, {}, {}
    def ix(d, v):
        v = v or ""
        if v not in d:
            d[v] = len(d)
        return d[v]
    # 📀 the record shelves: a song is "on vinyl" when its artist + album match a record on a shelf
    records, shelves, vinyl = [], [], {}
    try:
        import requests as _rq
        rs = None
        for port in (33333, 33444):                    # the app at home, else the publish's own read-only copy
            try:
                rs = _rq.get(f"http://127.0.0.1:{port}/api/records", timeout=60).json()
                break
            except Exception:
                continue
        if rs is None:
            raise RuntimeError("neither the app (33333) nor the read-only copy (33444) answered /api/records")
        for sh in rs.get("shelves") or []:
            lay = sh.get("room_layout") or {}
            shelves.append({"shelf": sh.get("shelf"), "where": lay.get("cubby_label") or "", "unit": lay.get("unit_name") or "",
                            "count": sh.get("record_count") or 0, "photo": (sh.get("photos") or [None])[0]})
        for it in rs.get("items") or []:
            records.append([it.get("shelf"), str(it.get("position") or ""), it.get("artist") or "", it.get("title") or "", it.get("label") or "",
                            it.get("catalog_number") or "", it.get("spine_text") or "", it.get("confidence") or ""])
            if it.get("artist") and it.get("title"):
                vinyl[(lv.artist_key(it["artist"]), lv.norm(it["title"]))] = f"{it.get('shelf')} #{it.get('position')}"
    except Exception as e:
        print(f"⚠ record shelves not exported: {e}")
    rows, with_id = [], 0
    cols = ["Song Title", "Artist", "Album", "Category", "Format", "Status", "HDD Path", "GDrive Path", "HDD Size (MB)", "GDrive Size (MB)", "Date Added", "Has Lyrics"]
    for r in tracks[cols].itertuples(index=False):
        title, artist, album, cat, fmt, status, hdd, gd, hsz, gsz, added, lyr = [("" if str(v) == "nan" else v) for v in r]
        gd = str(gd or "")
        did = ids.get(gd) if gd and not gd.startswith("http") else None
        with_id += 1 if did else 0
        badges = []
        if aw:
            idx, k, mainf = aw
            ak = k(mainf(artist))
            badges = [l for a2, l in idx.get(k(title), []) if ak and a2 and (ak in a2 or a2 in ak)]
        rows.append([str(title), ix(artists, str(artist)), ix(albums, str(album)), ix(cats, str(cat)), ix(fmts, str(fmt)),
                     {"In Both Collections": 3, "HDD Only": 1, "Google Drive Only": 2}.get(str(status), 0),
                     str(hdd or ""), gd if not gd.startswith("http") else "", did or "",
                     round(float(hsz or gsz or 0), 2), str(added or "")[:16], 1 if lyr else 0, badges,
                     vinyl.get((lv.artist_key(str(artist)), lv.norm(str(album))), "")])
    if os.path.isdir(OUT):
        for f in os.listdir(OUT):
            if f in ("app", "static", "_snap"):            # the app's own pages (export_sync/publish/build_app.py) stay
                continue
            p = os.path.join(OUT, f)
            shutil.rmtree(p) if os.path.isdir(p) else os.remove(p)
    os.makedirs(os.path.join(OUT, "data"), exist_ok=True)
    data = {"cols": ["title", "artist", "album", "category", "format", "where", "local_path", "drive_path", "drive_id", "mb", "added", "lyrics", "awards", "vinyl"],
            "where": ["?", "This computer", "Google Drive", "Both"],
            "artists": list(artists), "albums": list(albums), "categories": list(cats), "formats": list(fmts), "rows": rows}
    with open(os.path.join(OUT, "data", "songs.json"), "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, separators=(",", ":"))
    meta = {"built": time.strftime("%Y-%m-%d %H:%M"), "songs": len(rows), "artists": len(artists), "albums": len(albums),
            "on_drive": sum(1 for r in rows if r[7]), "drive_links": with_id, "local": sum(1 for r in rows if r[6])}
    with open(os.path.join(OUT, "data", "meta.json"), "w") as fh:
        json.dump(meta, fh)
    # ---- charts + awards, each song matched to the library (local path + Drive id)
    from ingest.charts import world_charts as wc
    lib = {}
    for r in rows:
        k = (lv.artist_key(data["artists"][r[1]]), wc._tnorm(r[0]))
        if k not in lib or (r[8] and not lib[k][1]) or (r[6] and not lib[k][0]):
            lib[k] = (r[6], r[8])
    def link(artist, title):
        first = re.split(r",| & | x | feat\.? | ft\.? | with ", artist or "", flags=re.I)[0]
        return lib.get((lv.artist_key(artist), wc._tnorm(title))) or lib.get((lv.artist_key(first), wc._tnorm(title)))
    with wc._db() as c:
        charts = [dict(r) for r in c.execute("SELECT * FROM charts ORDER BY continent, region, source, name")]
        keep = [ch for ch in charts if not re.search(r":\d{4}-\d{2}-\d{2}$", ch["chart_id"])]   # current charts, not every past week
        cbc = sorted((ch for ch in keep if re.match(r"cbc:top20:\d+$", ch["chart_id"])), key=lambda ch: ch["chart_date"] or "")
        keep = [ch for ch in keep if not re.match(r"cbc:top20:\d+$", ch["chart_id"])] + cbc[-1:]   # only the latest countdown
        entries = {}
        for ch in keep:
            entries[ch["chart_id"]] = [dict(e) for e in c.execute("SELECT rank, title, artist, album, url, artwork, extra FROM chart_entries WHERE chart_id = ? ORDER BY rank", (ch["chart_id"],))]
    out_charts, n_ent = [], 0
    for ch in keep:
        ents = []
        for e in entries[ch["chart_id"]]:
            x = json.loads(e["extra"] or "{}")
            hit = link(e["artist"], e["title"])
            ents.append([e["rank"], e["title"], e["artist"], e["url"] or "", x.get("video_id", ""), (hit or ("", ""))[0], (hit or ("", ""))[1], 1 if hit else 0,
                         e["album"] or "", e["artwork"] or "", e["extra"] or "{}"])
        n_ent += len(ents)
        out_charts.append({"id": ch["chart_id"], "source": ch["source"], "region": ch["region"], "region_code": ch["region_code"], "continent": ch["continent"],
                           "name": ch["name"], "date": ch["chart_date"], "fetched_at": ch["fetched_at"], "entries": ents})
    with open(os.path.join(OUT, "data", "charts.json"), "w", encoding="utf-8") as fh:
        json.dump({"cols": ["rank", "title", "artist", "url", "video_id", "local_path", "drive_id", "have", "album", "artwork", "extra"], "charts": out_charts}, fh, ensure_ascii=False, separators=(",", ":"))
    from ingest.awards import awards as awm
    aw_rows = []
    for fam, cat, year, kind, title, artist, result in awm.export_rows():
        hit = link(artist, title) if title and kind == "song" else None
        aw_rows.append([fam, cat, year, kind, title, artist, (hit or ("", ""))[0], (hit or ("", ""))[1], 1 if hit else 0, result])
    with open(os.path.join(OUT, "data", "awards.json"), "w", encoding="utf-8") as fh:
        json.dump({"cols": ["family", "category", "year", "kind", "title", "artist", "local_path", "drive_id", "have", "result"],
                   "families": {k: [v[0], v[2], awm.REGION.get(k, "International"), awm.COUNTRY.get(k, "")] for k, v in awm.FAMILIES.items()}, "wins": aw_rows}, fh, ensure_ascii=False, separators=(",", ":"))
    # records + one small photo per shelf (personal room photos stay home; only the shelf itself, 900 px)
    os.makedirs(os.path.join(OUT, "shelves"), exist_ok=True)
    try:
        from PIL import Image
        from ingest.records.record_collection import RECORD_COLLECTION_DIR
        for sh in shelves:
            if sh["photo"]:
                src = os.path.join(RECORD_COLLECTION_DIR, sh["shelf"], sh["photo"])
                name = re.sub(r"[^\w]+", "-", sh["shelf"]).strip("-").lower() + ".webp"
                with Image.open(src) as im:
                    im = im.convert("RGB"); im.thumbnail((900, 900))
                    im.save(os.path.join(OUT, "shelves", name), "WEBP", quality=72)
                sh["photo"] = "shelves/" + name
    except Exception as e:
        print(f"⚠ shelf photos not exported: {e}")
    with open(os.path.join(OUT, "data", "records.json"), "w", encoding="utf-8") as fh:
        json.dump({"cols": ["shelf", "position", "artist", "title", "label", "catno", "spine", "confidence"], "shelves": shelves, "records": records},
                  fh, ensure_ascii=False, separators=(",", ":"))
    meta.update(charts=len(out_charts), chart_entries=n_ent, awards=len(aw_rows), records=len(records),
                on_vinyl=sum(1 for r in rows if r[13]))
    with open(os.path.join(OUT, "data", "meta.json"), "w") as fh:
        json.dump(meta, fh)
    print(f"✓ {len(out_charts)} charts ({n_ent:,} places) · {len(aw_rows):,} award wins")

    # library.like.audio IS the app (read-only): its page (export_sync/publish/build_app.py) at the root, plus the site's server
    # rules (.htaccess: compression, caching, /api → _api/app.php). The old separate viewer (export_sync/publish/site/*.js) is retired.
    shutil.copy(os.path.join(SITE, ".htaccess"), os.path.join(OUT, ".htaccess"))
    app_page = os.path.join(OUT, "app", "index.html")
    if os.path.exists(app_page):
        shutil.copy(app_page, os.path.join(OUT, "index.html"))
    size = os.path.getsize(os.path.join(OUT, "data", "songs.json")) / 1e6
    print(f"✓ {meta['songs']:,} songs ({meta['on_drive']:,} on Drive, {with_id:,} with a Drive link, {meta['local']:,} local) "
          f"· songs.json {size:.1f} MB · {time.time() - t0:.1f} s")


if __name__ == "__main__":
    main()
    import build_db                                       # the published database (SQLite) + the PostgreSQL chunks
    build_db.main()
