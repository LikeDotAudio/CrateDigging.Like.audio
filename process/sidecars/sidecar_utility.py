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
Sidecar JSON Generator for Audio Files
Extracts file metadata, audio technical properties, tags via Mutagen,
and links MusicBrainz metadata to create `<filename>.json` sidecars.
"""

import os
import sys
import json
import hashlib
import time
import re
from typing import Optional, Dict, Any, List
from datetime import datetime
import mutagen
from mutagen.easyid3 import EasyID3
from mutagen.mp3 import MP3
from mutagen.mp4 import MP4
from mutagen.flac import FLAC

AUDIO_EXTS = {'.mp3', '.m4a', '.wav', '.wma', '.flac', '.aiff', '.aif', '.m4p', '.ogg', '.aac'}

def compute_file_hash(filepath: str, max_bytes: int = 2 * 1024 * 1024) -> str:
    """Compute fast MD5 hash sampled up to 2MB for speed."""
    hasher = hashlib.md5()
    try:
        read_total = 0
        with open(filepath, 'rb') as f:
            while chunk := f.read(65536):
                hasher.update(chunk)
                read_total += len(chunk)
                if read_total >= max_bytes:
                    break
        return hasher.hexdigest()
    except Exception:
        return ""

def format_duration(seconds: float) -> str:
    if not seconds:
        return "00:00"
    m, s = divmod(int(seconds), 60)
    h, m = divmod(m, 60)
    if h > 0:
        return f"{h:02d}:{m:02d}:{s:02d}"
    return f"{m:02d}:{s:02d}"

def generate_sidecar_dict(filepath: str, mb_data: dict = None, extra_meta: dict = None) -> dict:
    stat = os.stat(filepath)
    ext = os.path.splitext(filepath)[1].lower()
    
    file_info = {
        "filename": os.path.basename(filepath),
        "extension": ext,
        "size_bytes": stat.st_size,
        "size_mb": round(stat.st_size / (1024 * 1024), 2),
        "md5_checksum": compute_file_hash(filepath),
        "created_at": datetime.fromtimestamp(stat.st_ctime).isoformat(),
        "modified_at": datetime.fromtimestamp(stat.st_mtime).isoformat()
    }

    audio_props = {
        "duration_seconds": None,
        "duration_formatted": None,
        "bitrate_kbps": None,
        "sample_rate_hz": None,
        "channels": None
    }

    tags_extracted = {
        "artist": "",
        "album": "",
        "title": "",
        "track_number": "",
        "year": "",
        "genre": ""
    }

    try:
        audio = mutagen.File(filepath)
        if audio and hasattr(audio, 'info'):
            info = audio.info
            length = getattr(info, 'length', 0.0)
            audio_props["duration_seconds"] = round(length, 2)
            audio_props["duration_formatted"] = format_duration(length)
            bitrate = getattr(info, 'bitrate', 0)
            if bitrate:
                audio_props["bitrate_kbps"] = int(bitrate / 1000)
            audio_props["sample_rate_hz"] = getattr(info, 'sample_rate', None)
            audio_props["channels"] = getattr(info, 'channels', None)

        # Easy tag extraction
        easy = mutagen.File(filepath, easy=True)
        if easy and hasattr(easy, 'tags') and easy.tags:
            for k in tags_extracted.keys():
                val = easy.tags.get(k)
                if val:
                    tags_extracted[k] = val[0] if isinstance(val, list) else str(val)
    except Exception:
        pass

    musicbrainz_section = {
        "canonical_artist": "",
        "canonical_album": "",
        "canonical_title": "",
        "release_date": "",
        "recording_mbid": "",
        "release_mbid": "",
        "genres": []
    }

    if mb_data:
        musicbrainz_section.update({
            "canonical_artist": mb_data.get("artist") or mb_data.get("canonical_artist", ""),
            "canonical_album": mb_data.get("album") or mb_data.get("canonical_album", ""),
            "canonical_title": mb_data.get("title") or mb_data.get("canonical_title", ""),
            "release_date": mb_data.get("release_date", ""),
            "recording_mbid": mb_data.get("recording_mbid", ""),
            "release_mbid": mb_data.get("release_mbid", ""),
            "genres": mb_data.get("genres", [])
        })

    sidecar = {
        "file_info": file_info,
        "audio_properties": audio_props,
        "tags": tags_extracted,
        "musicbrainz": musicbrainz_section,
        "metadata_sidecar": {
            "version": "1.0",
            "schema": "antigravity.musicsort.sidecar",
            "managed_by": "ADDED BY MUSIC LIBRARY MANAGER",
            "provenance": "ADDED BY MUSIC LIBRARY MANAGER",
            "generated_at": datetime.utcnow().isoformat() + "Z"
        }
    }

    if extra_meta:
        sidecar["extra"] = extra_meta

    return sidecar

def write_sidecar(filepath: str, mb_data: dict = None, extra_meta: dict = None, generate_lyrics: bool = False, overwrite: bool = False) -> str:
    """Writes `<filepath>.json` alongside the audio file. Skips if already exists."""
    sidecar_path = filepath + ".json"
    if not overwrite and os.path.exists(sidecar_path):
        if generate_lyrics:
            write_lyrics_sidecar(filepath, overwrite=overwrite)
        return sidecar_path

    sidecar_dict = generate_sidecar_dict(filepath, mb_data, extra_meta)
    with open(sidecar_path, "w", encoding="utf-8") as f:
        json.dump(sidecar_dict, f, indent=2)
        
    if generate_lyrics:
        tags = sidecar_dict.get('tags', {})
        mb = sidecar_dict.get('musicbrainz', {})
        a = mb.get('canonical_artist') or tags.get('artist')
        t = mb.get('canonical_title') or tags.get('title')
        al = mb.get('canonical_album') or tags.get('album')
        props = sidecar_dict.get('audio_properties', {})
        dur = props.get('duration_seconds')
        try:
            write_lyrics_sidecar(filepath, artist=a, title=t, album=al, duration=dur)
        except Exception:
            pass
            
    return sidecar_path

def write_lyrics_sidecar(filepath: str, artist: str = None, title: str = None, album: str = None, duration: float = None, overwrite: bool = False) -> str:
    """
    Attempts to fetch lyrics for the audio file and writes a secondary
    `<filepath>.lyrics.json` companion file. Skips if already exists.
    """
    lyrics_path = filepath + ".lyrics.json"
    if not overwrite and os.path.exists(lyrics_path):
        return lyrics_path

    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from ingest import lyrics_service
    # If artist/title not provided, read from primary sidecar or mutagen
    if not artist or not title:
        sidecar_path = filepath + ".json"
        if os.path.exists(sidecar_path):
            try:
                with open(sidecar_path, 'r', encoding='utf-8') as f:
                    sc = json.load(f)
                    tags = sc.get('tags', {})
                    mb = sc.get('musicbrainz', {})
                    artist = mb.get('canonical_artist') or tags.get('artist') or ""
                    title = mb.get('canonical_title') or tags.get('title') or ""
                    album = mb.get('canonical_album') or tags.get('album') or ""
            except Exception:
                pass

    if not artist or not title:
        fname = os.path.splitext(os.path.basename(filepath))[0]
        if " - " in fname:
            parts = fname.split(" - ", 1)
            artist = artist or parts[0].strip()
            title = title or parts[1].strip()
        else:
            title = title or fname

    res = lyrics_service.get_lyrics(artist or "", title or "", album or "", duration)
    
    lyrics_sidecar = {
        "audio_file": os.path.basename(filepath),
        "filepath": filepath,
        "query": {
            "artist": artist,
            "title": title,
            "album": album or ""
        },
        "lyrics_found": bool(res.get("found")),
        "format": "synced_lrc" if res.get("synced_lyrics") else ("plain_text" if res.get("plain_lyrics") else "none"),
        "plain_lyrics": res.get("plain_lyrics") or "",
        "synced_lyrics": res.get("synced_lyrics") or "",
        "cached": bool(res.get("cached")),
        "metadata_sidecar": {
            "version": "1.0",
            "type": "secondary.lyrics",
            "schema": "antigravity.musicsort.lyrics.sidecar",
            "managed_by": "ADDED BY MUSIC LIBRARY MANAGER",
            "provenance": "ADDED BY MUSIC LIBRARY MANAGER",
            "companion_primary": os.path.basename(filepath) + ".json",
            "generated_at": datetime.utcnow().isoformat() + "Z"
        }
    }

    lyrics_path = filepath + ".lyrics.json"
    with open(lyrics_path, "w", encoding="utf-8") as f:
        json.dump(lyrics_sidecar, f, indent=2)
    return lyrics_path

def write_album_sidecar(album_dir: str, album_name: str = None, artist: str = None, mb_data: dict = None, overwrite: bool = False) -> Optional[str]:
    """
    Creates an `album.json` sidecar inside an album folder if an album is associated.
    Aggregates tracks, duration, total size, release year, and MusicBrainz metadata.
    """
    if not os.path.isdir(album_dir):
        return None

    album_json_path = os.path.join(album_dir, "album.json")
    if not overwrite and os.path.exists(album_json_path):
        return album_json_path

    # Collect audio files in album_dir
    files = sorted(os.listdir(album_dir))
    audio_files = [f for f in files if os.path.splitext(f)[1].lower() in AUDIO_EXTS]
    if not audio_files:
        return None

    # Gather track info and determine album & artist
    detected_albums = []
    detected_artists = []
    detected_years = []
    tracks_list = []
    total_seconds = 0.0
    total_bytes = 0

    for af in audio_files:
        af_path = os.path.join(album_dir, af)
        size = os.path.getsize(af_path)
        total_bytes += size

        # Check existing sidecar
        sidecar_path = af_path + ".json"
        sc_data = {}
        if os.path.exists(sidecar_path):
            try:
                with open(sidecar_path, 'r', encoding='utf-8') as f:
                    sc_data = json.load(f)
            except Exception:
                pass

        tags = sc_data.get('tags', {})
        mb = sc_data.get('musicbrainz', {})
        props = sc_data.get('audio_properties', {})

        t_album = mb.get('canonical_album') or tags.get('album')
        t_artist = mb.get('canonical_artist') or tags.get('artist')
        t_title = mb.get('canonical_title') or tags.get('title') or os.path.splitext(af)[0]
        t_track_no = tags.get('track_number') or ""
        t_dur_sec = props.get('duration_seconds', 0.0) or 0.0
        t_dur_fmt = props.get('duration_formatted', "-")
        t_year = tags.get('year') or (mb.get('release_date') or '')[:4]

        # Check lyrics companion
        lyrics_path = af_path + ".lyrics.json"
        has_lyrics = os.path.exists(lyrics_path)
        lyrics_fmt = "none"
        if has_lyrics:
            try:
                with open(lyrics_path, 'r', encoding='utf-8') as lf:
                    lyrics_data = json.load(lf)
                    lyrics_fmt = lyrics_data.get('format', 'none')
            except Exception:
                pass

        total_seconds += t_dur_sec

        if t_album: detected_albums.append(t_album)
        if t_artist: detected_artists.append(t_artist)
        if t_year: detected_years.append(t_year)

        tracks_list.append({
            "filename": af,
            "track_number": t_track_no,
            "title": t_title,
            "artist": t_artist or "",
            "duration": t_dur_fmt,
            "duration_seconds": t_dur_sec,
            "size_mb": round(size / (1024 * 1024), 2),
            "has_sidecar": os.path.exists(sidecar_path),
            "has_lyrics": has_lyrics,
            "lyrics_format": lyrics_fmt,
            "recording_mbid": mb.get('recording_mbid', "")
        })

    # Determine Album Name
    if not album_name:
        from collections import Counter
        if detected_albums:
            album_name = Counter(detected_albums).most_common(1)[0][0]
        else:
            folder_basename = os.path.basename(album_dir)
            clean_folder = re.sub(r'^\[\d{4}\]\s*', '', folder_basename).strip()
            album_name = clean_folder

    # Determine Artist Name
    if not artist:
        from collections import Counter
        if detected_artists:
            artist = Counter(detected_artists).most_common(1)[0][0]
        else:
            parent_name = os.path.basename(os.path.dirname(album_dir))
            if parent_name and parent_name.lower() not in ('music', 'itunes music', 'itunes and wav files'):
                artist = parent_name
            else:
                artist = "Various Artists"

    # Strict check: is an album associated? Skip if empty or unknown
    if not album_name or album_name.lower() in ("unknown", "unknown album", "", "."):
        return None

    # Determine release year
    release_date = ""
    if detected_years:
        from collections import Counter
        release_date = Counter(detected_years).most_common(1)[0][0]
    else:
        m = re.match(r'^\[(\d{4})\]', os.path.basename(album_dir))
        if m:
            release_date = m.group(1)

    # MusicBrainz metadata
    mb_section = {
        "release_mbid": (mb_data.get("release_mbid") or "") if mb_data else "",
        "canonical_album": album_name,
        "genres": (mb_data.get("genres") or []) if mb_data else []
    }

    album_sidecar = {
        "album_name": album_name,
        "artist": artist,
        "folder_path": album_dir,
        "rel_folder_path": os.path.relpath(album_dir, "/home/anthony/Music"),
        "total_tracks_in_folder": len(tracks_list),
        "total_duration": format_duration(total_seconds),
        "total_duration_seconds": round(total_seconds, 2),
        "total_size_mb": round(total_bytes / (1024 * 1024), 2),
        "release_date": release_date,
        "musicbrainz": mb_section,
        "tracks": tracks_list,
        "metadata_sidecar": {
            "version": "1.0",
            "type": "album.sidecar",
            "schema": "antigravity.musicsort.album",
            "managed_by": "ADDED BY MUSIC LIBRARY MANAGER",
            "provenance": "ADDED BY MUSIC LIBRARY MANAGER",
            "generated_at": datetime.utcnow().isoformat() + "Z"
        }
    }

    with open(album_json_path, "w", encoding="utf-8") as f:
        json.dump(album_sidecar, f, indent=2)

    return album_json_path

if __name__ == "__main__":
    if len(sys.argv) > 1:
        target = sys.argv[1]
        if os.path.isfile(target):
            out = write_sidecar(target)
            print(f"Sidecar written: {out}")
        else:
            print(f"File not found: {target}")
    else:
        print("Usage: python3 sidecar_utility.py <audio_file>")
