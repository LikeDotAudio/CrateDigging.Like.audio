#!/usr/bin/env python3
"""
The app itself as the published site — same templates, same JavaScript, every menu — with no server needed on the host.

  1. the app runs here in read-only, no-audio mode (CRATE_READONLY=1, port 33444)
  2. a headless browser opens every menu item and records each answer the app gives (export_sync/publish/app_record.js)
  3. out/app/index.html + out/static/ + out/_snap/ (the answers, by address) are written for deploy.py
  4. every library view's rows (the app's own JSON) go to export_sync/publish/out/app_rows.json.gz → build_db.py → the hosted
     database, where _api/app.php only searches, filters and pages them (the app's code made every row)

On the site /api/* goes to _api/app.php: a recorded answer when there is one, the hosted database for library views
and charts, a 🔒 "can't be done remotely" answer for anything that changes something.
"""
import base64
import gzip
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
OUT = os.path.join(HERE, "out")
WORK = os.path.join(HERE, "work")                 # the builder's own files (never uploaded)
RO = "http://127.0.0.1:33444"
TABS = ("recent,record_store,records,pristine,vinyl_exclusives,timeline,analytics,thumbs_up_bin,cbc_playlogs,all,albums,artists,"
        "playlists,genre_playlists,awards,awardsvenn,online_stream,world_charts,chartsvenn,artwork,lyrics,discoveries,download_cart,"
        "musicbrainz,data_model,playlist_sync,in_both,only_gdrive,only_hdd,exact_matches,duplicates,queue,audible,audiobooks,radio_venn,radio_weaver,chartscross,radiocross,awardscross")
VIEWS = ["all", "recent", "albums", "artists", "in_both", "only_gdrive", "only_hdd", "exact_matches", "duplicates", "audiobooks", "audible"]
AUDIO = re.compile(r"\.(mp3|m4a|flac|wav|ogg|opus|aac|aiff?|wma|mp4|m4b)$", re.I)


def _up():
    try:
        import socket                                       # is anything listening? (a busy app is still the same app)
        with socket.create_connection(("127.0.0.1", 33444), timeout=3):
            pass
        return urllib.request.urlopen(RO + "/api/status", timeout=60).status == 200
    except Exception:
        return False


def ensure_readonly_app():
    if _up():
        return None
    env = dict(os.environ, CRATE_READONLY="1", PORT="33444", CRATE_FREEZE="1",          # one library snapshot for build + parity,
               CRATE_FREEZE_FILE=os.path.join(WORK, "library-frozen.pkl"))            # kept on disk so a restart sees the same one
    os.makedirs(WORK, exist_ok=True)
    log = open(os.path.join(WORK, "readonly-app.log"), "a")
    p = subprocess.Popen([sys.executable, os.path.join(ROOT, "app.py")], cwd=ROOT, env=env, stdout=log, stderr=log, start_new_session=True)
    for _ in range(90):
        if _up():
            return p
        time.sleep(2)
    raise RuntimeError("the read-only app did not start on port 33444")


def snap_name(key, ctype):
    ext = ".json" if "json" in ctype else ".jpg" if "jpeg" in ctype else ".png" if "png" in ctype else ".webp" if "webp" in ctype \
        else ".svg" if "svg" in ctype else ".txt"
    return hashlib.sha1(key.encode()).hexdigest()[:20] + ext


def _enc(v):
    """encodeURIComponent, so the address matches what the page asks for"""
    return urllib.parse.quote(str(v), safe="-_.!~*'()")


def record_assets(manifest, sdir):
    from concurrent.futures import ThreadPoolExecutor
    d = json.load(urllib.request.urlopen(RO + "/api/records", timeout=120))
    keys = {"/api/records/room_photo?unit=tower", "/api/records/room_photo?unit=credenza"}
    for r in d.get("items", []):
        folder = r.get("folder") or r.get("shelf") or ""
        photos = list(r.get("shelf_photos") or []) + ([r["photo"]] if r.get("photo") else [])
        for ph in photos:
            keys.add(f"/api/records/photo?shelf={_enc(folder)}&file={_enc(ph)}")
            keys.add(f"/api/records/photo_region?shelf={_enc(folder)}&file={_enc(ph)}")
        if r.get("cover_url", "").startswith("/api/"):
            keys.add(r["cover_url"])
        keys.add(f"/api/records/tracklist?artist={_enc(r.get('artist') or '')}&title={_enc(r.get('title') or '')}&catalog_number={_enc(r.get('catalog_number') or '')}")
    keys = [k for k in keys if k not in manifest]

    def one(key):
        try:
            with urllib.request.urlopen(RO + key, timeout=45) as resp:
                body, ctype = resp.read(), resp.headers.get("Content-Type", "application/octet-stream").split(";")[0]
        except Exception:
            return None
        if ctype.startswith("image/") and len(body) > 600_000:          # phone photos: 2400 px is plenty for the magnifier
            try:
                from io import BytesIO
                from PIL import Image
                im = Image.open(BytesIO(body)); im = im.convert("RGB"); im.thumbnail((2400, 2400))
                out = BytesIO(); im.save(out, "JPEG", quality=82, optimize=True); body, ctype = out.getvalue(), "image/jpeg"
            except Exception:
                pass
        name = snap_name(key, ctype)
        open(os.path.join(sdir, name), "wb").write(body)
        return key, [name, ctype]

    with ThreadPoolExecutor(max_workers=4) as pool:
        for got in pool.map(one, keys):
            if got:
                manifest[got[0]] = got[1]


def main():
    t0 = time.time()
    os.makedirs(OUT, exist_ok=True)
    started = ensure_readonly_app()
    try:
        # 1. the page itself (the app's own template, rendered read-only)
        page = urllib.request.urlopen(RO + "/", timeout=60).read().decode("utf-8")
        page = page.replace("<head>", "<head>\n<script>window.CRATE_SNAPSHOT = true;</script>", 1)
        os.makedirs(os.path.join(OUT, "app"), exist_ok=True)
        open(os.path.join(OUT, "app", "index.html"), "w", encoding="utf-8").write(page)
        # 2. the static files (JS / CSS / images — never audio)
        dst = os.path.join(OUT, "static")
        shutil.rmtree(dst, ignore_errors=True)
        shutil.copytree(os.path.join(ROOT, "visualize", "static"), dst, ignore=lambda d, names: [n for n in names if AUDIO.search(n) or n == "__pycache__"])
        # 3. every menu item's answers
        os.makedirs(WORK, exist_ok=True)
        rec = os.path.join(WORK, "app_rec.json")
        prof = os.path.join(WORK, f".chrome-record-{os.getpid()}")       # a fresh browser profile per run
        try:
            subprocess.run(["node", os.path.join(HERE, "app_record.js"), prof, TABS, rec], cwd=ROOT, check=True, timeout=1200)
        finally:
            shutil.rmtree(prof, ignore_errors=True)
        R = json.load(open(rec))
        sdir = os.path.join(OUT, "_snap")
        shutil.rmtree(sdir, ignore_errors=True)
        os.makedirs(sdir, exist_ok=True)
        for f in os.listdir(sdir):                         # whatever rmtree left behind
            try:
                os.remove(os.path.join(sdir, f))
            except OSError:
                pass
        manifest = {}
        for key, v in R["api"].items():
            if v["status"] != 200 or key.startswith("/api/library?") or key.startswith("/api/audio"):
                continue                                     # library views come from the database; never audio
            name = snap_name(key, v["type"])
            body = v["body"]
            data = base64.b64decode(body) if v.get("binary") else body.encode("utf-8")
            open(os.path.join(sdir, name), "wb").write(data)
            manifest[key] = [name, v["type"].split(";")[0] or "application/json"]
        ensure_readonly_app()
        # 3b. the record shelves: every shelf photo, its regions, the room photos, each record's sleeve and tracklist
        n0 = len(manifest)
        record_assets(manifest, sdir)
        print(f"  record browser: {len(manifest) - n0} photos, sleeves and tracklists")
        json.dump(manifest, open(os.path.join(sdir, "manifest.json"), "w"))
        ensure_readonly_app()                              # (if it stopped, start it again before the next step)
        # 4. library rows, made by the app's own code, for the hosted database
        rows, views = {}, []
        for view in VIEWS:
            d = json.load(urllib.request.urlopen(f"{RO}/api/library?view={view}&limit=0", timeout=600))
            for pos, it in enumerate(d["items"]):
                js = json.dumps(it, ensure_ascii=False, separators=(",", ":"))
                rid = hashlib.sha1(js.encode()).hexdigest()
                rows[rid] = js
                views.append([view, pos, rid, it.get("Status") if view == "audible" else it.get("Category"),   # Audible counts by status
                              it.get("Status"), it.get("Artist") or it.get("Author") or "", it.get("Album") or "", (it.get("Date Added") or "")[:16]])
        with gzip.open(os.path.join(WORK, "app_rows.json.gz"), "wt", encoding="utf-8") as fh:
            json.dump({"rows": rows, "views": views, "built": time.strftime("%Y-%m-%d %H:%M"),
                       "ids": {v: [json.loads(rows[r]).get("id") for vv, _, r, *_ in views if vv == v] for v in VIEWS}}, fh, ensure_ascii=False)
        print(f"✓ app snapshot: {len(manifest)} recorded answers, {len(rows):,} library rows in {len(VIEWS)} views · {time.time() - t0:.0f} s")
    finally:
        if started and os.environ.get("CRATE_KEEP_READONLY") != "1":
            started.terminate()


if __name__ == "__main__":
    main()
