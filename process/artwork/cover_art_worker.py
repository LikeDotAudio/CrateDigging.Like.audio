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
"""Album artwork worker: writes cover-art sidecars next to the local music files.

For every folder that holds audio files:
  album.COVER.jpg          the album's cover
For every song whose own artwork differs from its album's cover:
  <song file>.COVER.jpg    e.g. "1-02 Simple Song.mp3.COVER.jpg"

Where the artwork comes from, best first:
  1. artwork embedded in the audio files (the most common picture in the folder is the album's)
  2. an image already in the folder (cover/folder/front/album.*, else the largest image)
  3. the Cover Art Archive, using the folder's MusicBrainz release id (album.json or song sidecars)

Existing .COVER.jpg files are kept unless --force. Progress: cover_worker_state.json.
Usage: cover_art_worker.py --run [--force] [--no-network]
"""
import hashlib
import io
import json
import os
import sys
import time
import random
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from collections import Counter

import requests
from mutagen import File as MutagenFile
from PIL import Image

BASE_DIR = config.PROJECT_ROOT
ROOTS = [
    "/home/anthony/Music/SORTED LIBRARY",
    "/home/anthony/Music/itunes and wav files",
    "/home/anthony/Music/ONLINE PLAYLISTS/downloads"
]
STATE_FILE = os.path.join(BASE_DIR, "cover_worker_state.json")
PID_FILE = os.path.join(BASE_DIR, "cover_worker.pid")
AUDIO = {".mp3", ".m4a", ".m4b", ".mp4", ".aac", ".flac", ".ogg", ".oga", ".opus", ".wav",
         ".aif", ".aiff", ".wma", ".alac", ".ape", ".wv"}
IMAGES = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp"}
PREFERRED = ("cover", "folder", "front", "album", "albumart")
UA = "MusicSortCoverArt/1.0 ( https://musicbrainz.org )"
ALBUM_COVER = "album.COVER.jpg"


def get_folder_artist_album(folder, files=None):
    """Determine clean artist and album names for a folder."""
    if files is None:
        try: files = os.listdir(folder)
        except OSError: files = []
    artist, album = None, None
    audio = [f for f in files if os.path.splitext(f)[1].lower() in AUDIO]
    for f in audio:
        try:
            from mutagen.easyid3 import EasyID3
            t = EasyID3(os.path.join(folder, f))
            if not artist:
                artist = (t.get("albumartist", [""])[0] or t.get("artist", [""])[0]).strip()
            if not album:
                album = (t.get("album", [""])[0]).strip()
            if artist and album:
                break
        except Exception:
            try:
                mf = MutagenFile(os.path.join(folder, f))
                if mf and mf.tags:
                    if not artist:
                        for k in ["albumartist", "album artist", "artist", "ARTIST"]:
                            if k in mf.tags:
                                v = mf.tags[k]
                                artist = str(v[0] if isinstance(v, list) else v).strip()
                                break
                    if not album:
                        for k in ["album", "ALBUM"]:
                            if k in mf.tags:
                                v = mf.tags[k]
                                album = str(v[0] if isinstance(v, list) else v).strip()
                                break
                if artist and album:
                    break
            except Exception:
                pass

    if not album:
        album = os.path.basename(folder)
    if not artist:
        parent = os.path.basename(os.path.dirname(folder))
        artist = parent if parent and parent not in ("Music", "downloads", "iTunes Music", "SORTED LIBRARY") else "Various Artists"

    def clean(s):
        return "".join(c for c in s if c not in '<>:"/\\|?*').strip() or "Unknown"

    return clean(artist), clean(album)


def get_album_cover_path(folder, files=None):
    """
    Returns path to <Artist>.<Album>.Album.Cover.jpg for the folder.
    Migrates legacy album.COVER.jpg if found.
    """
    if files is None:
        try: files = os.listdir(folder)
        except OSError: files = []
    # If already named *.Album.Cover.jpg
    for f in files:
        if f.endswith(".Album.Cover.jpg"):
            return os.path.join(folder, f)
    artist, album = get_folder_artist_album(folder, files)
    target = os.path.join(folder, f"{artist}.{album}.Album.Cover.jpg")
    legacy = os.path.join(folder, "album.COVER.jpg")
    if os.path.exists(legacy) and not os.path.exists(target):
        try:
            os.rename(legacy, target)
        except OSError:
            pass
    return target


def embedded_art(path):
    """Raw bytes of the front-cover picture embedded in an audio file, or None."""
    try:
        f = MutagenFile(path)
    except Exception:
        return None
    if f is None:
        return None
    tags = getattr(f, "tags", None)
    pics = getattr(f, "pictures", None)  # FLAC
    if pics:
        front = [p for p in pics if getattr(p, "type", 0) == 3] or list(pics)
        return front[0].data
    if tags is None:
        return None
    try:  # ID3 (mp3, aiff, wav)
        apic = [tags[k] for k in tags.keys() if k.startswith("APIC")]
        if apic:
            front = [a for a in apic if getattr(a, "type", 0) == 3] or apic
            return front[0].data
    except Exception:
        pass
    try:  # MP4 / M4A
        covr = tags.get("covr")
        if covr:
            return bytes(covr[0])
    except Exception:
        pass
    try:  # Ogg/Opus METADATA_BLOCK_PICTURE
        import base64
        from mutagen.flac import Picture
        for b64 in tags.get("metadata_block_picture", []) or []:
            return Picture(base64.b64decode(b64)).data
    except Exception:
        pass
    try:  # ASF / WMA
        from mutagen.asf import ASFByteArrayAttribute  # noqa: F401
        for v in tags.get("WM/Picture", []) or []:
            raw = v.value
            # type(1) size(4) mime(utf16z) desc(utf16z) data
            i = 5
            for _ in range(2):
                while raw[i:i + 2] != b"\x00\x00":
                    i += 2
                i += 2
            return raw[i:]
    except Exception:
        pass
    return None


def to_jpeg(data):
    """Normalise any image bytes to JPEG bytes; None if it isn't a usable picture."""
    try:
        im = Image.open(io.BytesIO(data))
        im.load()
    except Exception:
        return None
    if im.width < 50 or im.height < 50:
        return None
    if im.format == "JPEG" and im.mode in ("RGB", "L"):
        return data
    if im.mode not in ("RGB", "L"):
        bg = Image.new("RGB", im.size, (255, 255, 255))
        im = im.convert("RGBA")
        bg.paste(im, mask=im.split()[-1])
        im = bg
    out = io.BytesIO()
    im.save(out, "JPEG", quality=92)
    return out.getvalue()


def pixels_key(jpeg):
    """Same picture at a different encoding still counts as the same cover."""
    try:
        im = Image.open(io.BytesIO(jpeg)).convert("L").resize((16, 16))
        return hashlib.md5(im.tobytes()).hexdigest()
    except Exception:
        return hashlib.md5(jpeg).hexdigest()


def small_gray(jpeg):
    try:
        return Image.open(io.BytesIO(jpeg)).convert("L").resize((32, 32))
    except Exception:
        return None


def same_picture(album_small, jpeg):
    """True when the song's artwork is the album cover (allowing for re-encoding/resizing)."""
    if album_small is None:
        return False
    from PIL import ImageChops, ImageStat
    other = small_gray(jpeg)
    if other is None:
        return False
    return ImageStat.Stat(ImageChops.difference(album_small, other)).mean[0] < 12


def folder_image(folder, files):
    imgs = [f for f in files if os.path.splitext(f)[1].lower() in IMAGES and ".COVER." not in f]
    if not imgs:
        return None
    pref = [f for f in imgs if os.path.splitext(f)[0].lower().split(" ")[0] in PREFERRED]
    pick = pref[0] if pref else max(imgs, key=lambda f: os.path.getsize(os.path.join(folder, f)))
    with open(os.path.join(folder, pick), "rb") as fh:
        return to_jpeg(fh.read())


def release_mbid(folder, files):
    p = os.path.join(folder, "album.json")
    if os.path.exists(p):
        try:
            with open(p, encoding="utf-8") as fh:
                r = (json.load(fh).get("musicbrainz") or {}).get("release_mbid")
            if r:
                return r
        except Exception:
            pass
    for f in files:
        if f.endswith(".json") and not f.endswith(".lyrics.json") and f != "album.json":
            try:
                with open(os.path.join(folder, f), encoding="utf-8") as fh:
                    r = (json.load(fh).get("musicbrainz") or {}).get("release_mbid")
                if r:
                    return r
            except Exception:
                continue
    return None


_last_net = [0.0]


def cover_art_archive(mbid, session):
    wait = 1.0 - (time.time() - _last_net[0])
    if wait > 0:
        time.sleep(wait)
    _last_net[0] = time.time()
    try:
        r = session.get(f"https://coverartarchive.org/release/{mbid}/front-500", timeout=30)
        if r.status_code == 200:
            return to_jpeg(r.content)
    except requests.RequestException:
        pass
    return None


def write(path, data):
    tmp = path + ".tmp"
    with open(tmp, "wb") as fh:
        fh.write(data)
    os.replace(tmp, path)


def ingest_cover_to_pg(cover_path, img_bytes, artist=None, album=None, song_title=None, cover_type="album"):
    """Directly ingests the cover image into PostgreSQL cratedigging.cover_artwork as binary BYTEA."""
    if not img_bytes:
        return
    try:
        from process.artwork import artwork_manager
        import psycopg2
        from storage.db_pg import get_db_cursor
        
        color_data = artwork_manager.analyze_image_color(cover_path)
        if not color_data:
            return

        with get_db_cursor(commit=True) as cur:
            cur.execute("""
                INSERT INTO cratedigging.cover_artwork (
                    cover_type, artist, album, song_title, folder_path,
                    cover_path, file_size_bytes, width, height, dominant_hex,
                    rgb_r, rgb_g, rgb_b, hue, saturation, brightness,
                    color_family, palette, image_blob, mime_type, indexed_at
                ) VALUES (
                    %s, %s, %s, %s, %s,
                    %s, %s, %s, %s, %s,
                    %s, %s, %s, %s, %s, %s,
                    %s, %s, %s, %s, NOW()
                )
                ON CONFLICT (cover_path) DO UPDATE SET
                    dominant_hex = EXCLUDED.dominant_hex,
                    hue = EXCLUDED.hue,
                    saturation = EXCLUDED.saturation,
                    brightness = EXCLUDED.brightness,
                    color_family = EXCLUDED.color_family,
                    palette = EXCLUDED.palette,
                    image_blob = EXCLUDED.image_blob,
                    file_size_bytes = EXCLUDED.file_size_bytes,
                    width = EXCLUDED.width,
                    height = EXCLUDED.height,
                    indexed_at = NOW()
                -- Skip no-op rewrites: rewriting the ~300 KB blob every cycle bloated the table (D-08).
                WHERE cratedigging.cover_artwork.image_blob IS NULL
                   OR cratedigging.cover_artwork.file_size_bytes IS DISTINCT FROM EXCLUDED.file_size_bytes
                   OR cratedigging.cover_artwork.width IS DISTINCT FROM EXCLUDED.width
                   OR cratedigging.cover_artwork.height IS DISTINCT FROM EXCLUDED.height
                   OR cratedigging.cover_artwork.dominant_hex IS DISTINCT FROM EXCLUDED.dominant_hex
                   OR cratedigging.cover_artwork.color_family IS DISTINCT FROM EXCLUDED.color_family
                   OR cratedigging.cover_artwork.palette IS DISTINCT FROM EXCLUDED.palette
                   OR cratedigging.cover_artwork.hue IS DISTINCT FROM EXCLUDED.hue
                   OR cratedigging.cover_artwork.saturation IS DISTINCT FROM EXCLUDED.saturation
                   OR cratedigging.cover_artwork.brightness IS DISTINCT FROM EXCLUDED.brightness;
            """, (
                cover_type, artist or "Unknown Artist", album or "Unknown Album", song_title or "", os.path.dirname(cover_path),
                cover_path, len(img_bytes), color_data["width"], color_data["height"], color_data["dominant_hex"],
                color_data["r"], color_data["g"], color_data["b"], color_data["hue"], color_data["saturation"], color_data["brightness"],
                color_data["color_family"], json.dumps(color_data["palette"]), psycopg2.Binary(img_bytes), "image/jpeg"
            ))
    except Exception:
        pass


def save_state(st):
    st["last_updated"] = time.strftime("%Y-%m-%d %H:%M:%S")
    tmp = STATE_FILE + ".tmp"
    with open(tmp, "w") as fh:
        json.dump(st, fh, indent=2)
    os.replace(tmp, STATE_FILE)
    try:
        from storage.db_pg import execute_query
        cur_job = json.dumps({"current_folder": st.get("current", "")})
        metrics = json.dumps({
            "total_folders": st.get("total_folders", 0),
            "done_folders": st.get("done_folders", 0),
            "album_covers": st.get("album_covers", 0),
            "song_covers": st.get("song_covers", 0)
        })
        status_str = "running" if st.get("running") else "idle"
        execute_query("""
            INSERT INTO cratedigging.worker_telemetry (worker_name, pid, status, current_job, last_heartbeat, metrics)
            VALUES ('cover_art_worker', %s, %s, %s, NOW(), %s)
            ON CONFLICT (worker_name) DO UPDATE SET
                pid = EXCLUDED.pid,
                status = EXCLUDED.status,
                current_job = EXCLUDED.current_job,
                last_heartbeat = NOW(),
                metrics = EXCLUDED.metrics
        """, (st.get("pid"), status_str, cur_job, metrics))
    except Exception:
        pass


def process_single_folder(folder, files, session, force, network, st, lock):
    """Processes a single folder asynchronously: extracts, writes, and ingests directly to PostgreSQL."""
    try:
        audio = [f for f in files if os.path.splitext(f)[1].lower() in AUDIO]
        if not audio:
            return
        album_path = get_album_cover_path(folder, files)
        f_artist, f_album = get_folder_artist_album(folder, files)

        # 1. Inspect audio files for embedded artwork
        song_art = {}
        for f in audio:
            raw = embedded_art(os.path.join(folder, f))
            jpg = to_jpeg(raw) if raw else None
            if jpg:
                song_art[f] = (jpg, pixels_key(jpg))

        # 2. Extract or discover album cover
        album_jpg, source = None, None
        if os.path.exists(album_path) and not force:
            with open(album_path, "rb") as fh:
                album_jpg = fh.read()
            with lock:
                st["album_covers_existing"] += 1
        else:
            if song_art:
                common = Counter(k for _j, k in song_art.values()).most_common(1)[0][0]
                album_jpg = next(j for j, k in song_art.values() if k == common)
                source = "from_embedded"
            if album_jpg is None:
                album_jpg = folder_image(folder, files)
                source = "from_folder_image" if album_jpg else None
            if album_jpg is None and network:
                mbid = release_mbid(folder, files)
                if mbid:
                    album_jpg = cover_art_archive(mbid, session)
                    source = "from_cover_art_archive" if album_jpg else None
            if album_jpg:
                write(album_path, album_jpg)
                ingest_cover_to_pg(album_path, album_jpg, artist=f_artist, album=f_album, cover_type="album")
                with lock:
                    st["album_covers"] += 1
                    st[source] = st.get(source, 0) + 1
            else:
                with lock:
                    st["no_artwork"] += 1

        # 3. Process standalone song covers that differ from album cover
        album_small = small_gray(album_jpg) if album_jpg else None
        for f, (jpg, key) in song_art.items():
            out = os.path.join(folder, f + ".COVER.jpg")
            if not same_picture(album_small, jpg) and (force or not os.path.exists(out)):
                write(out, jpg)
                ingest_cover_to_pg(out, jpg, artist=f_artist, album=f_album, song_title=os.path.splitext(f)[0], cover_type="song")
                with lock:
                    st["song_covers"] += 1
    except Exception:
        pass
    finally:
        with lock:
            st["done_folders"] += 1
            st["current"] = os.path.relpath(folder, "/home/anthony/Music")


def run(force=False, network=True, continuous=True, batch_size=20, workers=4):
    with open(PID_FILE, "w") as fh:
        fh.write(str(os.getpid()))
    session = requests.Session()
    session.headers["User-Agent"] = UA
    lock = threading.Lock()

    cycle = 0
    try:
        while True:
            cycle += 1
            folders = []
            for root in ROOTS:
                if os.path.exists(root):
                    for d, _dirs, files in os.walk(root):
                        if any(os.path.splitext(f)[1].lower() in AUDIO for f in files):
                            folders.append((d, sorted(files)))

            # Randomize candidate folders so we start at random places each cycle (asynchronous batching)
            random.shuffle(folders)

            st = {
                "running": True, "pid": os.getpid(), "cycle": cycle,
                "mode": "asynchronous_random_batch",
                "total_folders": len(folders), "done_folders": 0,
                "album_covers": 0, "album_covers_existing": 0, "song_covers": 0, "no_artwork": 0,
                "from_embedded": 0, "from_folder_image": 0, "from_cover_art_archive": 0,
                "current": f"Cycle {cycle}: Randomized batch processing across {len(folders)} directories",
                "started": time.strftime("%Y-%m-%d %H:%M:%S")
            }
            save_state(st)

            # Process folders in asynchronous concurrent batches
            with ThreadPoolExecutor(max_workers=workers) as executor:
                for i in range(0, len(folders), batch_size):
                    if not os.path.exists(PID_FILE):
                        return
                    batch = folders[i:i + batch_size]
                    futures = [
                        executor.submit(process_single_folder, folder, files, session, force, network, st, lock)
                        for folder, files in batch
                    ]
                    for fut in as_completed(futures):
                        try:
                            fut.result()
                        except Exception:
                            pass
                    # Save state telemetry after each batch
                    save_state(st)

            # Sync any new or modified covers into PostgreSQL cratedigging.cover_artwork
            try:
                from process.artwork import artwork_manager
                artwork_manager.index_all_covers()
            except Exception:
                pass

            if not continuous:
                break

            # Continuous mode: wait 30 seconds before next random batch pass
            st["current"] = f"Cycle {cycle} complete. Continuous mode active (next random batch in 30s)..."
            save_state(st)
            for _ in range(30):
                time.sleep(1)
                if not os.path.exists(PID_FILE):
                    return
    finally:
        st["running"] = False
        st["current"] = "Stopped"
        save_state(st)
        try:
            os.remove(PID_FILE)
        except OSError:
            pass


def status():
    st = {}
    if os.path.exists(STATE_FILE):
        try:
            with open(STATE_FILE) as fh:
                st = json.load(fh)
        except Exception:
            st = {}
    alive = False
    if os.path.exists(PID_FILE):
        try:
            with open(PID_FILE) as fh:
                pid = int(fh.read().strip())
            with open(f"/proc/{pid}/status") as sf:
                lines = sf.read().splitlines()
                state_line = next((l for l in lines if l.startswith("State:")), "")
                if "Z" not in state_line:
                    alive = True
                else:
                    try:
                        os.remove(PID_FILE)
                    except OSError:
                        pass
        except (OSError, ValueError):
            try:
                os.remove(PID_FILE)
            except OSError:
                pass
    st["running"] = alive
    return st


if __name__ == "__main__":
    if "--run" in sys.argv:
        continuous = "--once" not in sys.argv
        run(force="--force" in sys.argv, network="--no-network" not in sys.argv, continuous=continuous)
    else:
        print(json.dumps(status(), indent=2))
