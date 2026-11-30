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
Online Playlist Manager & Downloader (Google / YouTube Music)
Connects with online Google / YouTube accounts via authenticated session,
exports playlist metadata (M3U, JSON, CSV), downloads audio as MP3,
and generates primary .json sidecars, secondary .lyrics.json companion files,
and album.json sidecars.
"""

import os
import sys
import json
import csv
import subprocess
import time
import sqlite3
import urllib.parse
from typing import List, Dict, Any, Optional

APP_DIR = config.PROJECT_ROOT
BASE_PLAYLIST_DIR = "/home/anthony/Music/ONLINE PLAYLISTS"
METADATA_DIR = os.path.join(BASE_PLAYLIST_DIR, "metadata")
DOWNLOADS_DIR = os.path.join(BASE_PLAYLIST_DIR, "downloads")
DB_PATH = os.path.join(APP_DIR, "musicbrainz_cache.db")
NODE_PATH = "/home/anthony/.nvm/versions/node/v24.11.1/bin/node"

os.makedirs(METADATA_DIR, exist_ok=True)
os.makedirs(DOWNLOADS_DIR, exist_ok=True)

# Add app dir to path to import sidecar_utility
if APP_DIR not in sys.path:
    sys.path.insert(0, APP_DIR)

from process.sidecars.sidecar_utility import write_sidecar, write_lyrics_sidecar, write_album_sidecar
from process.core import proc as _proc   # B-05: timeouts + kill on timeout, stderr can't fill a pipe

# B-05 time limits for yt-dlp runs (seconds)
LIST_TIMEOUT = 180            # account playlist list
TRACKS_TIMEOUT = 600          # one playlist's flat track list
PLAYLIST_DL_TIMEOUT = 4 * 3600
TRACK_DL_TIMEOUT = 900


def _run_ytdlp(cmd, timeout, capture_stderr=False):
    """Run yt-dlp; on timeout the child is killed and a CompletedProcess with returncode -9 is returned."""
    try:
        return _proc.run(cmd, timeout=timeout, capture_stderr=capture_stderr)
    except subprocess.TimeoutExpired:
        print(f"yt-dlp timed out after {timeout}s and was killed: {' '.join(cmd[-1:])}")
        return subprocess.CompletedProcess(cmd, -9, "", f"ERROR: yt-dlp timed out after {timeout}s")

def get_ytdlp_cmd() -> List[str]:
    cmd = ["yt-dlp"]
    if os.path.exists(NODE_PATH):
        cmd.extend(["--js-runtimes", f"node:{NODE_PATH}"])
    cmd.extend(["--cookies-from-browser", "chrome"])
    return cmd

def _hidden(p) -> bool:
    """data/online_playlists_hidden.json: playlist titles / ids you removed from CrateDigging (YouTube itself is untouched)."""
    import json as _json
    path = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "data", "online_playlists_hidden.json")
    try:
        hidden = set(_json.load(open(path)))
    except (OSError, ValueError):
        return False
    pid = str(p.get("id") or (p.get("url") or "").split("list=")[-1])
    return p.get("title") in hidden or pid in hidden


def fetch_online_playlists() -> List[Dict[str, Any]]:
    """
    Fetches the list of all online playlists in the user's account.
    """
    cmd = get_ytdlp_cmd() + [
        "--flat-playlist",
        "--dump-json",
        "https://www.youtube.com/feed/playlists"
    ]
    try:
        res = _run_ytdlp(cmd, LIST_TIMEOUT)
        playlists = []
        for line in (res.stdout or "").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                data = json.loads(line)
                pid = data.get("id")
                title = data.get("title") or f"Playlist {pid}"
                url = data.get("url") or f"https://www.youtube.com/playlist?list={pid}"
                is_crate = title.startswith("CRATE.")
                playlists.append({
                    "id": pid,
                    "title": title,
                    "url": url,
                    "count": data.get("playlist_count"),
                    "uploader": data.get("uploader") or data.get("channel"),
                    "is_crate_derived": is_crate
                })
            except Exception:
                pass
        # Always include YouTube Music Liked Music (LM)
        if not any(p.get("id") == "LM" for p in playlists):
            playlists.insert(0, {
                "id": "LM",
                "title": "Liked Music (YouTube Music)",
                "url": "https://music.youtube.com/playlist?list=LM",
                "count": 600,
                "uploader": "YouTube Music"
            })
        return [p for p in playlists if not _hidden(p)]      # playlists you removed (videos, not music) never come back
    except Exception as e:
        print(f"Error fetching playlists: {e}")
        return []

def get_playlist_tracks(playlist_id_or_url: str) -> Dict[str, Any]:
    """
    Fetches all track items in a playlist.
    """
    pid = playlist_id_or_url.strip()
    if pid == "LM" or "list=LM" in pid:
        url = "https://music.youtube.com/playlist?list=LM"
    elif pid.startswith("http"):
        url = pid
    else:
        url = f"https://www.youtube.com/playlist?list={pid}"
    cmd = get_ytdlp_cmd() + [
        "--flat-playlist",
        "--dump-json",
        url
    ]
    res = _run_ytdlp(cmd, TRACKS_TIMEOUT)
    tracks = []
    playlist_title = None

    for line in (res.stdout or "").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            d = json.loads(line)
            if not playlist_title:
                playlist_title = d.get("playlist_title") or d.get("playlist")
            tracks.append({
                "id": d.get("id"),
                "title": d.get("title"),
                "duration": d.get("duration"),
                "duration_formatted": d.get("duration_string"),
                "uploader": d.get("uploader") or d.get("channel"),
                "url": d.get("url") or f"https://www.youtube.com/watch?v={d.get('id')}"
            })
        except Exception:
            pass
    return {
        "playlist_title": playlist_title or "Playlist",
        "url": url,
        "tracks": tracks
    }

def export_playlist_metadata(playlist_id_or_url: str) -> Dict[str, str]:
    """
    Exports playlist tracks to JSON, CSV, and M3U files.
    """
    data = get_playlist_tracks(playlist_id_or_url)
    title = data["playlist_title"]
    clean_title = "".join(c for c in title if c.isalnum() or c in " ._-").strip() or "Playlist"
    tracks = data["tracks"]

    json_path = os.path.join(METADATA_DIR, f"{clean_title}.json")
    csv_path = os.path.join(METADATA_DIR, f"{clean_title}.csv")
    m3u_path = os.path.join(METADATA_DIR, f"{clean_title}.m3u")

    data["managed_by"] = "ADDED BY MUSIC LIBRARY MANAGER"
    data["provenance"] = "ADDED BY MUSIC LIBRARY MANAGER"

    # 1. JSON
    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)

    # 2. CSV
    with open(csv_path, "w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["Track #", "Title", "Artist / Uploader", "Duration", "URL", "Video ID", "Managed By"])
        for idx, t in enumerate(tracks, 1):
            writer.writerow([idx, t.get("title"), t.get("uploader"), t.get("duration_formatted"), t.get("url"), t.get("id"), "ADDED BY MUSIC LIBRARY MANAGER"])

    # 3. M3U
    with open(m3u_path, "w", encoding="utf-8") as f:
        f.write("#EXTM3U\n")
        f.write(f"#PLAYLIST:{title}\n")
        f.write("#COMMENT:ADDED BY MUSIC LIBRARY MANAGER\n\n")
        for t in tracks:
            dur = t.get("duration") or -1
            f.write(f"#EXTINF:{dur},{t.get('title')}\n")
            f.write(f"{t.get('url')}\n")

    return {
        "title": title,
        "track_count": len(tracks),
        "json": json_path,
        "csv": csv_path,
        "m3u": m3u_path
    }

def download_playlist_audio(playlist_id_or_url: str, custom_name: str = None) -> Dict[str, Any]:
    """
    Downloads all tracks in a playlist as high-quality MP3s,
    and automatically generates sidecars, lyrics sidecars, and album.json.
    """
    pid = playlist_id_or_url.strip()
    if pid == "LM" or "list=LM" in pid:
        url = "https://music.youtube.com/playlist?list=LM"
    elif pid.startswith("http"):
        url = pid
    else:
        url = f"https://www.youtube.com/playlist?list={pid}"
    
    # Get title first if not given
    info = get_playlist_tracks(url)
    title = custom_name or info.get("playlist_title") or "Playlist"
    clean_title = "".join(c for c in title if c.isalnum() or c in " ._-").strip() or "Playlist"
    
    target_dir = os.path.join(DOWNLOADS_DIR, clean_title)
    os.makedirs(target_dir, exist_ok=True)

    out_template = os.path.join(target_dir, "%(artist,creator,uploader)s - %(album,playlist_title)s - %(title)s.%(ext)s")

    archive_file = os.path.join(target_dir, ".download_archive.txt")
    cmd = get_ytdlp_cmd() + [
        "--extract-audio",
        "--audio-format", "mp3",
        "--audio-quality", "0",
        "--add-metadata",
        "--embed-thumbnail",
        "--ignore-errors",
        "--no-overwrites",
        "--download-archive", archive_file,
        "-o", out_template,
        url
    ]

    print(f"Starting download for playlist '{title}' into: {target_dir}")
    proc = _run_ytdlp(cmd, PLAYLIST_DL_TIMEOUT)
    
    # Standardize filenames to "Artist - Album - Song Name.mp3" using embedded ID3 tags
    for f in list(os.listdir(target_dir)):
        if f.endswith(".mp3"):
            old_path = os.path.join(target_dir, f)
            try:
                from mutagen.easyid3 import EasyID3
                tags = EasyID3(old_path)
                art = (tags.get('artist', [''])[0]).strip() or 'Unknown Artist'
                alb = (tags.get('album', [''])[0]).strip() or clean_title
                tit = (tags.get('title', [''])[0]).strip() or os.path.splitext(f)[0]
                std_name = f"{art} - {alb} - {tit}.mp3"
                clean_name = "".join(c for c in std_name if c not in '<>:"/\\|?*').strip()
                if clean_name and clean_name != f:
                    new_path = os.path.join(target_dir, clean_name)
                    if not os.path.exists(new_path):
                        os.rename(old_path, new_path)
                        for ext in [".json", ".lyrics.json", ".COVER.jpg"]:
                            if os.path.exists(old_path + ext):
                                os.rename(old_path + ext, new_path + ext)
            except Exception as e:
                print(f"Rename check error on {f}: {e}")

    # Generate sidecars for downloaded files
    generated_sidecars = 0
    generated_lyrics = 0
    downloaded_files = []

    for f in os.listdir(target_dir):
        if f.endswith(".mp3"):
            fpath = os.path.join(target_dir, f)
            downloaded_files.append(fpath)
            try:
                # Stamp ID3 tag comment provenance
                try:
                    from mutagen.id3 import ID3, COMM
                    id3 = ID3(fpath)
                    id3.add(COMM(encoding=3, lang='eng', desc='', text='ADDED BY MUSIC LIBRARY MANAGER'))
                    id3.save(v2_version=3)
                except Exception:
                    pass

                write_sidecar(fpath, generate_lyrics=True)
                generated_sidecars += 1
            except Exception as e:
                print(f"Sidecar error on {f}: {e}")

    # Generate album.json for the playlist folder
    write_album_sidecar(target_dir)

    return {
        "playlist_title": title,
        "directory": target_dir,
        "total_mp3s": len(downloaded_files),
        "sidecars_created": generated_sidecars,
        "status": "success" if proc.returncode == 0 else "completed_with_warnings"
    }

BATCH_STATUS = {
    "running": False,
    "action": None,
    "current_index": 0,
    "total_playlists": 0,
    "current_title": "",
    "total_mp3s": 0,
    "errors": []
}

def export_all_playlists() -> Dict[str, Any]:
    global BATCH_STATUS
    BATCH_STATUS["running"] = True
    BATCH_STATUS["action"] = "export_all"
    BATCH_STATUS["errors"] = []
    playlists = fetch_online_playlists()
    BATCH_STATUS["total_playlists"] = len(playlists)
    results = []

    for idx, pl in enumerate(playlists, 1):
        BATCH_STATUS["current_index"] = idx
        BATCH_STATUS["current_title"] = pl.get("title", "")
        try:
            r = export_playlist_metadata(pl["id"])
            results.append(r)
        except Exception as e:
            BATCH_STATUS["errors"].append(f"{pl.get('title')}: {e}")

    BATCH_STATUS["running"] = False
    return {"total_exported": len(results), "errors": BATCH_STATUS["errors"]}

def download_single_track(video_id_or_url: str, playlist_title: str = "Liked Music") -> Dict[str, Any]:
    """
    Downloads a single track as MP3 and generates companion sidecars.
    Returns status: 'downloaded' or 'error' with descriptive message.
    """
    clean_title = "".join(c for c in playlist_title if c.isalnum() or c in " ._-").strip() or "Liked Music"
    target_dir = os.path.join(DOWNLOADS_DIR, clean_title)
    os.makedirs(target_dir, exist_ok=True)

    if video_id_or_url.startswith("http"):
        url = video_id_or_url
    else:
        url = f"https://www.youtube.com/watch?v={video_id_or_url}"

    # Snapshot existing files before download
    before_files = set(os.listdir(target_dir)) if os.path.exists(target_dir) else set()

    out_template = os.path.join(target_dir, "%(artist,creator,uploader)s - %(album,playlist_title)s - %(title)s.%(ext)s")
    archive_file = os.path.join(target_dir, ".download_archive.txt")

    cmd = get_ytdlp_cmd() + [
        "--extract-audio",
        "--audio-format", "mp3",
        "--audio-quality", "0",
        "--add-metadata",
        "--embed-thumbnail",
        "--no-overwrites",
        "--download-archive", archive_file,
        "-o", out_template,
        url
    ]

    print(f"Downloading single track {url} into {target_dir}...")
    proc = _run_ytdlp(cmd, TRACK_DL_TIMEOUT, capture_stderr=True)

    after_files = set(os.listdir(target_dir)) if os.path.exists(target_dir) else set()
    new_files = [os.path.join(target_dir, f) for f in (after_files - before_files) if f.endswith(".mp3")]

    # Check for download failure
    if proc.returncode != 0 and not new_files:
        err_msg = ""
        output_text = (proc.stderr or "") + "\n" + (proc.stdout or "")
        for line in output_text.splitlines():
            line_str = line.strip()
            if "ERROR:" in line_str:
                err_msg = line_str
                break
        if not err_msg:
            err_msg = (proc.stderr or proc.stdout or "").strip()[:350] or "yt-dlp exited with non-zero status"
        print(f"Download single track failed: {err_msg}")
        return {
            "status": "error",
            "success": False,
            "error": err_msg,
            "stderr": proc.stderr,
            "url": url,
            "playlist": clean_title
        }

    # Find the downloaded file
    new_file = new_files[0] if new_files else None
    if not new_file:
        # Check if already present in archive
        for f in after_files:
            if f.endswith(".mp3") and (video_id_or_url in f or (video_id_or_url not in ("LM", "LL") and len(video_id_or_url) == 11 and video_id_or_url in open(archive_file, "r", errors="ignore").read())):
                new_file = os.path.join(target_dir, f)
                break

    if not new_file:
        # Fallback to the newest mp3 in target_dir if modified in the last 60 seconds
        now = time.time()
        recent = [os.path.join(target_dir, f) for f in after_files if f.endswith(".mp3") and (now - os.path.getmtime(os.path.join(target_dir, f))) < 60]
        if recent:
            recent.sort(key=lambda p: os.path.getmtime(p), reverse=True)
            new_file = recent[0]

    if new_file and os.path.exists(new_file):
        try:
            from mutagen.easyid3 import EasyID3
            tags = EasyID3(new_file)
            art = (tags.get('artist', [''])[0]).strip() or 'Unknown Artist'
            alb = (tags.get('album', [''])[0]).strip() or clean_title
            tit = (tags.get('title', [''])[0]).strip() or os.path.splitext(os.path.basename(new_file))[0]
            std_name = f"{art} - {alb} - {tit}.mp3"
            clean_name = "".join(c for c in std_name if c not in '<>:"/\\|?*').strip()
            if clean_name and clean_name != os.path.basename(new_file):
                renamed_path = os.path.join(target_dir, clean_name)
                if not os.path.exists(renamed_path):
                    os.rename(new_file, renamed_path)
                    for ext in [".json", ".lyrics.json", ".COVER.jpg"]:
                        if os.path.exists(new_file + ext):
                            os.rename(new_file + ext, renamed_path + ext)
                    new_file = renamed_path
        except Exception:
            pass

        try:
            from mutagen.id3 import ID3, COMM
            id3 = ID3(new_file)
            id3.add(COMM(encoding=3, lang='eng', desc='', text='ADDED BY MUSIC LIBRARY MANAGER'))
            id3.save(v2_version=3)
        except Exception:
            pass

        write_sidecar(new_file, generate_lyrics=True)
        write_album_sidecar(target_dir)

        # Update PostgreSQL cratedigging.online_playlist_tracks
        try:
            from storage.db_pg import execute_query
            execute_query("""
                UPDATE cratedigging.online_playlist_tracks
                SET downloaded = TRUE, local_path = %s, updated_at = NOW()
                WHERE video_id = %s OR url LIKE %s
            """, (new_file, video_id_or_url, f"%{video_id_or_url}%"))
        except Exception:
            pass

        # Extract embedded artwork to <Artist>.<Album>.Album.Cover.jpg
        try:
            from mutagen import File as MutagenFile
            mf = MutagenFile(new_file)
            art_bytes = None
            if mf and hasattr(mf, "tags") and mf.tags:
                for k in ["APIC:", "APIC:Cover", "APIC:front"]:
                    if k in mf.tags:
                        art_bytes = mf.tags[k].data
                        break
            if art_bytes:
                from mutagen.easyid3 import EasyID3
                tags = EasyID3(new_file)
                c_art = "".join(c for c in (tags.get('artist', [''])[0] or 'Unknown Artist') if c not in '<>:"/\\|?*').strip()
                c_alb = "".join(c for c in (tags.get('album', [''])[0] or clean_title) if c not in '<>:"/\\|?*').strip()
                cov_name = f"{c_art}.{c_alb}.Album.Cover.jpg"
                cov_path = os.path.join(target_dir, cov_name)
                if not os.path.exists(cov_path):
                    with open(cov_path, "wb") as cf:
                        cf.write(art_bytes)
        except Exception:
            pass

        # Auto-sync downloaded track and companion files to Google Drive
        try:
            import shutil
            gdrive_folder = os.path.join("/home/anthony/GoogleDrive/CrateDigging Downloads", clean_title)
            os.makedirs(gdrive_folder, exist_ok=True)
            if new_file and os.path.exists(new_file):
                shutil.copy2(new_file, os.path.join(gdrive_folder, os.path.basename(new_file)))
                for ext in [".json", ".lyrics.json", ".COVER.jpg", ".Album.Cover.jpg"]:
                    cand_sidecar = new_file + ext
                    if os.path.exists(cand_sidecar):
                        shutil.copy2(cand_sidecar, os.path.join(gdrive_folder, os.path.basename(cand_sidecar)))
            print(f"Auto-synced download to Google Drive: {gdrive_folder}")
        except Exception as ge:
            print(f"Google Drive auto-sync skipped: {ge}")

    return {
        "status": "downloaded" if new_file else ("already_downloaded" if proc.returncode == 0 else "error"),
        "success": proc.returncode == 0 or (new_file is not None),
        "file": new_file,
        "playlist": clean_title,
        "url": url
    }

def _tracks_cache_path(playlist_id_or_url: str) -> str:
    key = "".join(c for c in playlist_id_or_url if c.isalnum() or c in "_-")[-80:] or "playlist"
    return os.path.join(METADATA_DIR, "_tracks", f"{key}.json")


def get_cached_or_live_playlist_tracks(playlist_id_or_url: str, title: str = "", mode: str = "auto") -> List[Dict[str, Any]]:
    """mode: "cached" = stored copy only (instant, [] if none) · "live" = ask YouTube and refresh the stored copy ·
    "auto" = stored copy if there is one, else live."""
    """
    Returns tracks for a playlist, using cached JSON metadata if available,
    annotating whether each track has already been downloaded to disk.
    """
    clean_title = "".join(c for c in title if c.isalnum() or c in " ._-").strip() if title else ""
    candidates = []
    if clean_title:
        candidates.append(os.path.join(METADATA_DIR, f"{clean_title}.json"))
    if playlist_id_or_url == "LM" or "list=LM" in playlist_id_or_url:
        candidates.append(os.path.join(METADATA_DIR, "Liked Music.json"))
        candidates.append(os.path.join(METADATA_DIR, "Liked Music (YouTube Music).json"))

    tracks = []
    target_playlist_name = clean_title or "Liked Music"
    candidates.insert(0, _tracks_cache_path(playlist_id_or_url))   # last live fetch, newest stored copy
    if mode == "live":
        candidates = []
    for c in candidates:
        if os.path.exists(c):
            try:
                with open(c, "r", encoding="utf-8") as f:
                    d = json.load(f)
                    tracks = d.get("tracks", [])
                    target_playlist_name = d.get("playlist_title") or target_playlist_name
                    if tracks:
                        break
            except Exception:
                pass

    if not tracks and mode == "cached":
        return []
    if not tracks:
        data = get_playlist_tracks(playlist_id_or_url)
        tracks = data.get("tracks", [])
        target_playlist_name = data.get("playlist_title") or target_playlist_name
        if tracks:   # keep a stored copy so next time the list shows instantly
            try:
                cp = _tracks_cache_path(playlist_id_or_url)
                os.makedirs(os.path.dirname(cp), exist_ok=True)
                with open(cp + ".tmp", "w", encoding="utf-8") as f:
                    json.dump({"playlist_title": target_playlist_name, "tracks": tracks}, f)
                os.replace(cp + ".tmp", cp)
            except Exception:
                pass

    # Check downloads folder
    clean_dl_name = "".join(c for c in target_playlist_name if c.isalnum() or c in " ._-").strip()
    possible_dirs = [
        os.path.join(DOWNLOADS_DIR, clean_dl_name),
        os.path.join(DOWNLOADS_DIR, "Liked Music"),
        os.path.join(DOWNLOADS_DIR, "Liked Music YouTube Music")
    ]
    if os.path.exists(DOWNLOADS_DIR):
        for entry in os.listdir(DOWNLOADS_DIR):
            ep = os.path.join(DOWNLOADS_DIR, entry)
            if os.path.isdir(ep) and ep not in possible_dirs:
                possible_dirs.append(ep)

    for t in tracks:
        t_id = t.get("id", "")
        t_title = (t.get("title") or "").strip().lower()
        is_dl = False
        local_path = None
        for d in possible_dirs:
            if not os.path.exists(d):
                continue
            for f in os.listdir(d):
                if not f.lower().endswith((".mp3", ".m4a", ".opus", ".wav", ".flac", ".aac")):
                    continue
                fl = f.lower()
                if (t_id and t_id in f) or (t_title and t_title in fl):
                    is_dl = True
                    local_path = os.path.join(d, f)
                    break
            if is_dl:
                break
                
        t["downloaded"] = is_dl
        t["local_path"] = local_path
        t["stream_url"] = f"/api/audio/stream?path={urllib.parse.quote(local_path)}" if local_path else None
        cover_url = None
        if local_path:
            tdir = os.path.dirname(local_path)
            try:
                for cf in os.listdir(tdir):
                    if cf.endswith(".Album.Cover.jpg") or cf.endswith(".COVER.jpg"):
                        cover_url = f"/api/cover?path={urllib.parse.quote(os.path.join(tdir, cf))}"
                        break
            except Exception:
                pass
        t["cover_url"] = cover_url
        t["playlist_title"] = target_playlist_name

    return tracks

def download_all_playlists() -> Dict[str, Any]:
    global BATCH_STATUS
    BATCH_STATUS["running"] = True
    BATCH_STATUS["action"] = "download_all"
    BATCH_STATUS["errors"] = []
    playlists = fetch_online_playlists()
    BATCH_STATUS["total_playlists"] = len(playlists)
    total_mp3s = 0
    results = []

    for idx, pl in enumerate(playlists, 1):
        BATCH_STATUS["current_index"] = idx
        BATCH_STATUS["current_title"] = pl.get("title", "")
        try:
            r = download_playlist_audio(pl["id"], custom_name=pl.get("title"))
            total_mp3s += r.get("total_mp3s", 0)
            BATCH_STATUS["total_mp3s"] = total_mp3s
            results.append(r)
        except Exception as e:
            BATCH_STATUS["errors"].append(f"{pl.get('title')}: {e}")

    BATCH_STATUS["running"] = False
    return {"total_playlists_downloaded": len(results), "total_mp3s": total_mp3s, "errors": BATCH_STATUS["errors"]}

if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--list":
        pl = fetch_online_playlists()
        print(json.dumps(pl, indent=2))
    elif len(sys.argv) > 1 and sys.argv[1] == "--download-all":
        res = download_all_playlists()
        print(json.dumps(res, indent=2))
    elif len(sys.argv) > 1 and sys.argv[1] == "--export-all":
        res = export_all_playlists()
        print(json.dumps(res, indent=2))
    elif len(sys.argv) > 2 and sys.argv[1] == "--export":
        res = export_playlist_metadata(sys.argv[2])
        print(json.dumps(res, indent=2))
    elif len(sys.argv) > 2 and sys.argv[1] == "--download":
        res = download_playlist_audio(sys.argv[2])
        print(json.dumps(res, indent=2))
    else:
        print("Usage: playlist_downloader.py [--list | --download-all | --export-all | --export <id/url> | --download <id/url>]")
