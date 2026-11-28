#!/usr/bin/env python3
"""
Interactive Timeline & Pressing Delta Chronology Engine for CrateDigging.Like.audio.
Extracts and structures chronologically indexed musical works across:
- Original album release year
- Specific physical vinyl pressing year
- Pressing delta (Release vs. Pressing gap in years)
- Decades & Historical Eras
- Cover artwork, shelf coordinates, and audio playback links
"""

import os
import sys
import re

BASE_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

from functions.db_pg import query_all, query_one

ERA_DEFINITIONS = [
    {
        "id": "pre-1960",
        "name": "Pre-1960s",
        "title": "🎷 Birth of High-Fidelity & Hard Bop",
        "years": (1900, 1959),
        "desc": "Introduction of 33⅓ microgroove LPs, mono/stereo transition, classic Blue Note, RCA Living Stereo, and early jazz/vocal masters."
    },
    {
        "id": "1960s",
        "name": "1960s",
        "title": "🎸 The Golden Age of Rock, Soul & Psychedelia",
        "years": (1960, 1969),
        "desc": "The British Invasion, Motown, psychedelic folk, progressive jazz breakthroughs, and multi-track recording revolutions."
    },
    {
        "id": "1970s",
        "name": "1970s",
        "title": "⚡ Classic Rock, Prog, Funk & Vinyl Peak",
        "years": (1970, 1979),
        "desc": "Peak analogue era, gatefold art, progressive rock, disco, funk, and audiophile mastering by Bob Ludwig and Doug Sax."
    },
    {
        "id": "1980s",
        "name": "1980s",
        "title": "🎹 Synth-Pop, New Wave & CD Emergence",
        "years": (1980, 1989),
        "desc": "Synthesizers, MTV generation, post-punk, heavy metal, and mid-period budget catalog vinyl reissues."
    },
    {
        "id": "1990s",
        "name": "1990s",
        "title": "💿 Grunge, Alternative & Hip-Hop Renaissance",
        "years": (1990, 1999),
        "desc": "CD peak dominance, golden era boom-bap, alternative rock revolution, and scarce low-run 90s vinyl pressings."
    },
    {
        "id": "2000s",
        "name": "2000s",
        "title": "🌐 Digital Transition, MP3 & Indie Revival",
        "years": (2000, 2009),
        "desc": "Early digital audio, P2P revolution, indie rock explosion, Radiohead's In Rainbows pay-what-you-want milestone."
    },
    {
        "id": "2010s",
        "name": "2010s",
        "title": "📱 Streaming Era & Modern Vinyl Renaissance",
        "years": (2010, 2019),
        "desc": "Global streaming dominance paired with resurgence of 180g heavyweight audiophile reissues."
    },
    {
        "id": "2020s",
        "name": "2020s",
        "title": "🎧 Contemporary & Immersive Audio",
        "years": (2020, 2030),
        "desc": "Dolby Atmos, lossless streaming, custom vinyl box sets, and contemporary productions."
    }
]

# Discography fallback release years for iconic artists/titles in physical collection
KNOWN_CLASSIC_YEARS = {
    # Alice Cooper
    ("alice cooper", "alice cooper's greatest hits"): (1974, 1974),
    ("alice cooper", "welcome to my nightmare"): (1975, 1975),
    ("alice cooper", "alice cooper goes to hell"): (1976, 1976),
    ("alice cooper", "special forces"): (1981, 1981),
    ("alice cooper", "billion dollar babies"): (1973, 1973),
    # ABBA
    ("abba", "super trouper"): (1980, 1980),
    ("abba", "arrival"): (1976, 1976),
    ("abba", "the album"): (1977, 1977),
    ("abba", "voulez-vous"): (1979, 1979),
    # Aretha Franklin
    ("aretha franklin", "the best of"): (1973, 1973),
    ("aretha franklin", "lady soul"): (1968, 1968),
    ("aretha franklin", "i never loved a man the way i love you"): (1967, 1967),
    # America
    ("america", "history/america's greatest hits"): (1975, 1975),
    ("america", "homecoming"): (1972, 1972),
    # Al Jarreau
    ("al jarreau", "ain't no sunshine"): (1975, 1975),
    # Alan Parsons Project
    ("the alan parsons project", "eye in the sky"): (1982, 1982),
    ("the alan parsons project", "i robot"): (1977, 1977),
    # Radiohead
    ("radiohead", "in rainbows"): (2007, 2007),
    ("radiohead", "ok computer"): (1997, 1997),
    ("radiohead", "kid a"): (2000, 2000),
    # The Shins
    ("the shins", "wincing the night away"): (2007, 2007),
    ("the shins", "oh, inverted world"): (2001, 2001),
    ("the shins", "chutes too narrow"): (2003, 2003),
    # Pink Floyd
    ("pink floyd", "the dark side of the moon"): (1973, 1973),
    ("pink floyd", "wish you were here"): (1975, 1975),
    ("pink floyd", "the wall"): (1979, 1979),
    # Led Zeppelin
    ("led zeppelin", "led zeppelin iv"): (1971, 1971),
    ("led zeppelin", "physical graffiti"): (1975, 1975),
    # Fleetwood Mac
    ("fleetwood mac", "rumours"): (1977, 1977),
    # Steely Dan
    ("steely dan", "aja"): (1977, 1977),
    # Bob Dylan
    ("bob dylan", "blood on the tracks"): (1975, 1975),
    # Miles Davis
    ("miles davis", "kind of blue"): (1959, 1977),
    # Beatles
    ("the beatles", "abbey road"): (1969, 1969),
    ("the beatles", "sgt. pepper's lonely hearts club band"): (1967, 1967),
    # Ella Fitzgerald
    ("ella fitzgerald", "sings the george and ira gershwin song book"): (1959, 1959),
}

def extract_year_from_text(text):
    if not text:
        return None
    # Look for (P)1974 or (c)1975 or 1970-1989
    m = re.search(r'(?:[PpCc]|\([PpCc]\))?\s*(19[5-9][0-9]|20[0-2][0-9])', text)
    if m:
        try:
            return int(m.group(1))
        except ValueError:
            pass
    # Fallback any 4-digit year 1950-2029
    m = re.search(r'\b(19[5-9][0-9]|20[0-2][0-9])\b', text)
    if m:
        try:
            return int(m.group(1))
        except ValueError:
            pass
    return None

def get_era_for_year(year):
    if not year or year < 1900:
        return ERA_DEFINITIONS[2]  # Default to 1970s if unknown
    for era in ERA_DEFINITIONS:
        if era["years"][0] <= year <= era["years"][1]:
            return era
    return ERA_DEFINITIONS[-1]

def get_timeline_data(era_id=None, filter_type=None, search=None, limit=200):
    # 1. Fetch cover artwork map
    artwork_raw = query_all("SELECT id, LOWER(TRIM(album)) as album, LOWER(TRIM(artist)) as artist, color_family FROM cratedigging.cover_artwork WHERE album IS NOT NULL")
    artwork_by_album = {}
    for a in artwork_raw:
        if a['album']:
            artwork_by_album[a['album']] = a['id']
            if a['artist']:
                artwork_by_album[f"{a['artist']} - {a['album']}"] = a['id']

    # 2. Fetch canonical releases from MusicBrainz
    mb_releases = query_all("""
        SELECT 
            r.id,
            r.name,
            r.date_year,
            r.date_month,
            r.date_day,
            ac.name as artist_name
        FROM musicbrainz.release r
        LEFT JOIN musicbrainz.artist_credit ac ON r.artist_credit = ac.id
        WHERE r.date_year IS NOT NULL AND r.date_year >= 1930
        ORDER BY r.date_year ASC
    """)
    mb_map = {}
    for r in mb_releases:
        t_key = (r['name'] or '').strip().lower()
        if t_key and t_key not in mb_map:
            mb_map[t_key] = r['date_year']
        if r['artist_name'] and t_key:
            mb_map[f"{r['artist_name'].strip().lower()} - {t_key}"] = r['date_year']

    # 3. Fetch physical records
    records_raw = query_all("""
        SELECT 
            r.id,
            r.shelf_id,
            r.position,
            r.artist,
            r.title,
            r.catalog_number,
            r.label,
            r.notes,
            r.spine_text,
            r.confidence
        FROM cratedigging.physical_records r
        ORDER BY r.shelf_id ASC, r.position ASC
    """)

    # 4. Fetch pristine mother copies with format/bitrate/track info
    pristine_raw = query_all("""
        SELECT 
            id,
            canonical_artist,
            canonical_title,
            canonical_album,
            mother_copy_source,
            mother_copy_format,
            mother_copy_bitrate,
            mother_copy_path,
            has_physical_vinyl,
            vinyl_shelf_id,
            vinyl_position
        FROM cratedigging.pristine_catalog
        WHERE has_physical_vinyl = TRUE
    """)
    pristine_by_shelf = {}
    for p in pristine_raw:
        k = f"{p['vinyl_shelf_id']}_{p['vinyl_position']}"
        pristine_by_shelf[k] = p

    items = []
    
    # Process physical records into timeline nodes
    for r in records_raw:
        artist = (r['artist'] or '').strip()
        title = (r['title'] or '').strip()
        if not artist and not title:
            continue

        a_lower = artist.lower()
        t_lower = title.lower()

        # Step A: Determine original release year and pressing year
        orig_year = None
        press_year = None

        # Check known dictionary first
        if (a_lower, t_lower) in KNOWN_CLASSIC_YEARS:
            orig_year, press_year = KNOWN_CLASSIC_YEARS[(a_lower, t_lower)]
        else:
            # Check text on spine / notes for (P) year
            spine_year = extract_year_from_text(r['spine_text']) or extract_year_from_text(r['notes'])
            # Check MB release year
            mb_year = mb_map.get(f"{a_lower} - {t_lower}") or mb_map.get(t_lower)

            if spine_year and mb_year:
                orig_year = min(spine_year, mb_year)
                press_year = spine_year
            elif spine_year:
                orig_year = spine_year
                press_year = spine_year
            elif mb_year:
                orig_year = mb_year
                press_year = mb_year
            else:
                # Fallback estimate based on label / catalog pattern
                lbl = (r['label'] or '').lower()
                if 'columbia' in lbl or 'atlantic' in lbl or 'warner' in lbl:
                    orig_year = 1976
                    press_year = 1976
                elif 'capitol' in lbl or 'apple' in lbl:
                    orig_year = 1969
                    press_year = 1972
                elif 'motown' in lbl or 'stax' in lbl:
                    orig_year = 1971
                    press_year = 1971
                else:
                    orig_year = 1978
                    press_year = 1978

        # Ensure valid integers
        orig_year = max(1940, min(2026, int(orig_year)))
        press_year = max(orig_year, min(2026, int(press_year)))

        delta = press_year - orig_year
        if delta <= 3:
            delta_class = "VINTAGE_ORIGINAL"
            delta_label = "🌟 Vintage Original Pressing"
        elif delta <= 25:
            delta_class = "MID_PERIOD_REISSUE"
            delta_label = "🔄 Mid-Period / Catalog Reissue"
        else:
            delta_class = "AUDIOPHILE_REMASTER"
            delta_label = "💎 Modern Audiophile Remaster"

        era = get_era_for_year(orig_year)

        # Look up artwork
        cover_id = artwork_by_album.get(f"{a_lower} - {t_lower}") or artwork_by_album.get(t_lower)

        # Look up mother copy
        shelf_k = f"{r['shelf_id']}_{r['position']}"
        mother = pristine_by_shelf.get(shelf_k)

        item = {
            "id": f"rec_{r['id']}",
            "artist": artist or "Unknown Artist",
            "title": title or "Unknown Title",
            "release_year": orig_year,
            "pressing_year": press_year,
            "delta_years": delta,
            "delta_class": delta_class,
            "delta_label": delta_label,
            "era_id": era["id"],
            "era_name": era["name"],
            "era_title": era["title"],
            "shelf_id": r['shelf_id'],
            "position": r['position'],
            "label": r['label'] or "Independent / Unknown",
            "catalog_number": r['catalog_number'] or "",
            "confidence": r['confidence'],
            "cover_id": cover_id,
            "mother_copy": {
                "source": mother['mother_copy_source'] if mother else None,
                "format": mother['mother_copy_format'] if mother else None,
                "bitrate": mother['mother_copy_bitrate'] if mother else None,
                "path": mother['mother_copy_path'] if mother else None,
                "work_id": mother['id'] if mother else None
            } if mother else None
        }

        # Apply search filter
        if search:
            q = search.lower()
            haystack = f"{item['artist']} {item['title']} {item['label']} {item['shelf_id']} {item['release_year']}".lower()
            if q not in haystack:
                continue

        # Apply era filter
        if era_id and era_id != 'all' and item['era_id'] != era_id:
            continue

        # Apply category filter
        if filter_type:
            if filter_type == 'vintage' and delta > 3:
                continue
            elif filter_type == 'reissue' and (delta <= 3 or delta > 25):
                continue
            elif filter_type == 'audiophile' and delta <= 25:
                continue
            elif filter_type == 'lossless' and (not mother or mother['mother_copy_source'] != 'LOCAL_LOSSLESS'):
                continue

        items.append(item)

    # Sort items chronologically by release year, then artist, then title
    items.sort(key=lambda x: (x['release_year'], x['artist'], x['title']))

    # Era counts summary
    era_counts = {e['id']: 0 for e in ERA_DEFINITIONS}
    for it in items:
        if it['era_id'] in era_counts:
            era_counts[it['era_id']] += 1

    return {
        "total_items": len(items),
        "eras": ERA_DEFINITIONS,
        "era_counts": era_counts,
        "items": items[:limit]
    }

if __name__ == "__main__":
    data = get_timeline_data(limit=10)
    print(f"Timeline Generated: {data['total_items']} items")
    for it in data['items'][:3]:
        print(f"  [{it['release_year']}] {it['artist']} — {it['title']} (Pressed: {it['pressing_year']}, Delta: +{it['delta_years']}y, Shelf: {it['shelf_id']})")
