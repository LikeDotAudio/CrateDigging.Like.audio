-- ============================================================================
-- MusicBrainz NGS (Next Generation Schema) + CrateDigging Unified Database
-- ============================================================================

CREATE EXTENSION IF NOT EXISTS "uuid-ossp";
CREATE EXTENSION IF NOT EXISTS "pg_trgm";

CREATE SCHEMA IF NOT EXISTS musicbrainz;
CREATE SCHEMA IF NOT EXISTS cratedigging;

-- ============================================================================
-- 1. CORE MUSICBRAINZ NGS TABLES (Canonical Metadata Authority)
-- ============================================================================

-- Artist
CREATE TABLE IF NOT EXISTS musicbrainz.artist (
    id SERIAL PRIMARY KEY,
    gid UUID UNIQUE NOT NULL DEFAULT uuid_generate_v4(),
    name VARCHAR(500) NOT NULL,
    sort_name VARCHAR(500) NOT NULL,
    type VARCHAR(50), -- 'Person', 'Group', 'Orchestra', 'Choir', 'Other'
    country VARCHAR(10),
    area_name VARCHAR(255),
    comment VARCHAR(255) DEFAULT '',
    edits_pending INT DEFAULT 0,
    created_at TIMESTAMPTZ DEFAULT NOW(),
    last_updated TIMESTAMPTZ DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_mb_artist_gid ON musicbrainz.artist(gid);
CREATE INDEX IF NOT EXISTS idx_mb_artist_name_trgm ON musicbrainz.artist USING gin (name gin_trgm_ops);

-- Artist Credit (e.g. "Queen & David Bowie", "Feat. X")
CREATE TABLE IF NOT EXISTS musicbrainz.artist_credit (
    id SERIAL PRIMARY KEY,
    name VARCHAR(500) NOT NULL,
    artist_count SMALLINT NOT NULL DEFAULT 1,
    ref_count INT DEFAULT 0,
    created TIMESTAMPTZ DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_mb_artist_credit_name_trgm ON musicbrainz.artist_credit USING gin (name gin_trgm_ops);

CREATE TABLE IF NOT EXISTS musicbrainz.artist_credit_name (
    artist_credit INT REFERENCES musicbrainz.artist_credit(id) ON DELETE CASCADE,
    position SMALLINT NOT NULL,
    artist INT REFERENCES musicbrainz.artist(id) ON DELETE CASCADE,
    name VARCHAR(500) NOT NULL,
    join_phrase VARCHAR(100) DEFAULT '',
    PRIMARY KEY (artist_credit, position)
);

-- Release Group (Abstract Album / Opus / Concept)
CREATE TABLE IF NOT EXISTS musicbrainz.release_group (
    id SERIAL PRIMARY KEY,
    gid UUID UNIQUE NOT NULL DEFAULT uuid_generate_v4(),
    name VARCHAR(500) NOT NULL,
    artist_credit INT REFERENCES musicbrainz.artist_credit(id),
    primary_type VARCHAR(50) DEFAULT 'Album', -- 'Album', 'Single', 'EP', 'Broadcast', 'Other'
    first_release_date_year SMALLINT,
    comment VARCHAR(255) DEFAULT '',
    last_updated TIMESTAMPTZ DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_mb_rg_gid ON musicbrainz.release_group(gid);
CREATE INDEX IF NOT EXISTS idx_mb_rg_name_trgm ON musicbrainz.release_group USING gin (name gin_trgm_ops);

-- Release (Specific Commercial Pressing / Digital Release)
CREATE TABLE IF NOT EXISTS musicbrainz.release (
    id SERIAL PRIMARY KEY,
    gid UUID UNIQUE NOT NULL DEFAULT uuid_generate_v4(),
    name VARCHAR(500) NOT NULL,
    artist_credit INT REFERENCES musicbrainz.artist_credit(id),
    release_group INT REFERENCES musicbrainz.release_group(id) ON DELETE SET NULL,
    status VARCHAR(50) DEFAULT 'Official',
    packaging VARCHAR(50), -- 'Jewel Case', 'Digipak', 'Gatefold', 'Cardboard Sleeve'
    country VARCHAR(10),
    date_year SMALLINT,
    date_month SMALLINT,
    date_day SMALLINT,
    barcode VARCHAR(255),
    comment VARCHAR(255) DEFAULT '',
    last_updated TIMESTAMPTZ DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_mb_release_gid ON musicbrainz.release(gid);
CREATE INDEX IF NOT EXISTS idx_mb_release_name_trgm ON musicbrainz.release USING gin (name gin_trgm_ops);
CREATE INDEX IF NOT EXISTS idx_mb_release_barcode ON musicbrainz.release(barcode);

-- Medium (Disc 1, Disc 2, Vinyl Side A/B)
CREATE TABLE IF NOT EXISTS musicbrainz.medium (
    id SERIAL PRIMARY KEY,
    release INT REFERENCES musicbrainz.release(id) ON DELETE CASCADE,
    position INT NOT NULL DEFAULT 1,
    format VARCHAR(50) DEFAULT '12" Vinyl', -- '12" Vinyl', 'CD', 'Digital Media', 'Cassette'
    name VARCHAR(255) DEFAULT '',
    track_count INT NOT NULL DEFAULT 0,
    last_updated TIMESTAMPTZ DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_mb_medium_release ON musicbrainz.medium(release, position);

-- Recording (Audio Master Take / Mix)
CREATE TABLE IF NOT EXISTS musicbrainz.recording (
    id SERIAL PRIMARY KEY,
    gid UUID UNIQUE NOT NULL DEFAULT uuid_generate_v4(),
    name VARCHAR(500) NOT NULL,
    artist_credit INT REFERENCES musicbrainz.artist_credit(id),
    length INT, -- Duration in milliseconds
    comment VARCHAR(255) DEFAULT '',
    video BOOLEAN DEFAULT FALSE,
    last_updated TIMESTAMPTZ DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_mb_rec_gid ON musicbrainz.recording(gid);
CREATE INDEX IF NOT EXISTS idx_mb_rec_name_trgm ON musicbrainz.recording USING gin (name gin_trgm_ops);

-- Track (Specific Slot on a Medium)
CREATE TABLE IF NOT EXISTS musicbrainz.track (
    id SERIAL PRIMARY KEY,
    gid UUID UNIQUE NOT NULL DEFAULT uuid_generate_v4(),
    recording INT REFERENCES musicbrainz.recording(id) ON DELETE SET NULL,
    medium INT REFERENCES musicbrainz.medium(id) ON DELETE CASCADE,
    position INT NOT NULL,
    number TEXT NOT NULL, -- e.g. 'A1', 'B2', '1', '2'
    name VARCHAR(500) NOT NULL,
    artist_credit INT REFERENCES musicbrainz.artist_credit(id),
    length INT, -- Duration in milliseconds
    is_data_track BOOLEAN DEFAULT FALSE,
    last_updated TIMESTAMPTZ DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_mb_track_gid ON musicbrainz.track(gid);
CREATE INDEX IF NOT EXISTS idx_mb_track_recording ON musicbrainz.track(recording);

-- Cover Art Archive Reference
CREATE TABLE IF NOT EXISTS musicbrainz.cover_art (
    id BIGSERIAL PRIMARY KEY,
    release INT REFERENCES musicbrainz.release(id) ON DELETE CASCADE,
    is_front BOOLEAN DEFAULT FALSE,
    is_back BOOLEAN DEFAULT FALSE,
    filesize BIGINT,
    mime_type VARCHAR(100) DEFAULT 'image/jpeg',
    image_url TEXT,
    created_at TIMESTAMPTZ DEFAULT NOW()
);

-- ============================================================================
-- 2. CRATEDIGGING LOCAL EXTENSION TABLES (Files, Shelves, Audio Palettes)
-- ============================================================================

-- Local File Assets & Cloud Storage (Links real MP3/WAV/FLAC to MB Recording)
CREATE TABLE IF NOT EXISTS cratedigging.local_files (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    recording_id INT REFERENCES musicbrainz.recording(id) ON DELETE SET NULL,
    release_id INT REFERENCES musicbrainz.release(id) ON DELETE SET NULL,
    track_id INT REFERENCES musicbrainz.track(id) ON DELETE SET NULL,
    song_title VARCHAR(500) NOT NULL,
    artist_name VARCHAR(500) NOT NULL,
    album_name VARCHAR(500),
    status VARCHAR(50) NOT NULL, -- 'in_both', 'only_hdd', 'only_gdrive'
    exact_match BOOLEAN DEFAULT FALSE,
    hdd_path TEXT UNIQUE,
    gdrive_path TEXT,
    format VARCHAR(20),
    duration_seconds REAL,
    hdd_size_mb REAL,
    gdrive_size_mb REAL,
    md5_checksum CHAR(32),
    raw_metadata JSONB DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ DEFAULT NOW(),
    updated_at TIMESTAMPTZ DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_lf_status ON cratedigging.local_files(status);
CREATE INDEX IF NOT EXISTS idx_lf_title_trgm ON cratedigging.local_files USING gin (song_title gin_trgm_ops);
CREATE INDEX IF NOT EXISTS idx_lf_artist_trgm ON cratedigging.local_files USING gin (artist_name gin_trgm_ops);
-- idx_lf_md5 dropped (D-07): md5_checksum is never filled and the index was never scanned

-- Dominant Color Spectrum & Extracted Artwork Palettes
CREATE TABLE IF NOT EXISTS cratedigging.cover_artwork (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    local_file_id UUID REFERENCES cratedigging.local_files(id) ON DELETE SET NULL,
    release_id INT REFERENCES musicbrainz.release(id) ON DELETE SET NULL,
    cover_path TEXT UNIQUE NOT NULL,
    cover_type VARCHAR(50) NOT NULL, -- 'album', 'song', 'scan_shelves'
    artist VARCHAR(500),
    album VARCHAR(500),
    song_title VARCHAR(500),
    width INT,
    height INT,
    file_size_bytes BIGINT,
    dominant_hex CHAR(7) NOT NULL,
    rgb_r SMALLINT NOT NULL,
    rgb_g SMALLINT NOT NULL,
    rgb_b SMALLINT NOT NULL,
    hue REAL NOT NULL,
    saturation REAL NOT NULL,
    brightness REAL NOT NULL,
    color_family VARCHAR(50) NOT NULL,
    palette JSONB NOT NULL,
    indexed_at TIMESTAMPTZ DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_ca_color_family ON cratedigging.cover_artwork(color_family);
CREATE INDEX IF NOT EXISTS idx_ca_hue_sat ON cratedigging.cover_artwork(hue, saturation, brightness);
CREATE INDEX IF NOT EXISTS idx_ca_artist ON cratedigging.cover_artwork(artist);
CREATE INDEX IF NOT EXISTS idx_ca_album ON cratedigging.cover_artwork(album);

-- Physical Record Shelves (Kallax & Credenza 16 Cubbies)
CREATE TABLE IF NOT EXISTS cratedigging.physical_shelves (
    id VARCHAR(50) PRIMARY KEY, -- 'Shelf 01' .. 'Shelf 16'
    unit VARCHAR(50) NOT NULL,   -- 'tower', 'credenza'
    grid_row INT NOT NULL,
    grid_col INT NOT NULL,
    photo_path TEXT,
    needs_redo BOOLEAN DEFAULT FALSE
);

CREATE TABLE IF NOT EXISTS cratedigging.physical_records (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    shelf_id VARCHAR(50) REFERENCES cratedigging.physical_shelves(id) ON DELETE CASCADE,
    release_id INT REFERENCES musicbrainz.release(id) ON DELETE SET NULL,
    position INT NOT NULL,
    spine_text TEXT,
    artist VARCHAR(500),
    title VARCHAR(500),
    catalog_number VARCHAR(100),
    label VARCHAR(255),
    notes TEXT,
    confidence VARCHAR(20) DEFAULT 'unidentified',
    user_edited BOOLEAN DEFAULT FALSE,
    box_id INT,
    original_spine_text TEXT,
    created_at TIMESTAMPTZ DEFAULT NOW(),
    updated_at TIMESTAMPTZ DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_pr_shelf_pos ON cratedigging.physical_records(shelf_id, position);
CREATE INDEX IF NOT EXISTS idx_pr_conf ON cratedigging.physical_records(confidence);

-- Online Playlists & Tracks
CREATE TABLE IF NOT EXISTS cratedigging.online_playlists (
    id VARCHAR(255) PRIMARY KEY,
    title VARCHAR(500) NOT NULL,
    url TEXT,
    channel VARCHAR(255),
    total_items INT DEFAULT 0,
    metadata_path TEXT,
    created_at TIMESTAMPTZ DEFAULT NOW(),
    updated_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS cratedigging.online_playlist_tracks (
    id SERIAL PRIMARY KEY,
    playlist_id VARCHAR(255) REFERENCES cratedigging.online_playlists(id) ON DELETE CASCADE,
    video_id VARCHAR(100) NOT NULL,
    title VARCHAR(500) NOT NULL,
    uploader VARCHAR(255),
    duration_seconds INT,
    url TEXT,
    downloaded BOOLEAN DEFAULT FALSE,
    local_path TEXT,
    stream_url TEXT,
    cover_url TEXT,
    created_at TIMESTAMPTZ DEFAULT NOW(),
    updated_at TIMESTAMPTZ DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_opl_tracks_pl ON cratedigging.online_playlist_tracks(playlist_id);
CREATE INDEX IF NOT EXISTS idx_opl_tracks_dl ON cratedigging.online_playlist_tracks(downloaded);

-- MusicBrainz Continuous Crawler & Sidecar Queue
CREATE TABLE IF NOT EXISTS cratedigging.crawler_queue (
    id SERIAL PRIMARY KEY,
    entity_type VARCHAR(50) NOT NULL, -- 'recording', 'release', 'artist'
    entity_id UUID,
    query_payload JSONB NOT NULL,
    priority INT DEFAULT 10,
    status VARCHAR(20) DEFAULT 'pending', -- 'pending', 'processing', 'completed', 'failed'
    attempts INT DEFAULT 0,
    last_error TEXT,
    scheduled_at TIMESTAMPTZ DEFAULT NOW(),
    processed_at TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS idx_crawler_queue_pop ON cratedigging.crawler_queue(status, priority, scheduled_at) WHERE status = 'pending';

-- ============================================================================
-- 3. COMPATIBILITY VIEWS (Zero-Breakage for Existing Web UI Endpoints)
-- ============================================================================

CREATE OR REPLACE VIEW public.v_library_tracks AS
SELECT 
    lf.id,
    lf.song_title AS "Song Title",
    lf.artist_name AS "Artist",
    lf.album_name AS "Album",
    lf.status AS "Status",
    lf.exact_match AS "Exact File Match",
    lf.hdd_path AS "HDD Path",
    lf.gdrive_path AS "GDrive Path",
    lf.format AS "Format",
    lf.duration_seconds AS "Duration (s)",
    lf.hdd_size_mb AS "HDD Size (MB)",
    lf.gdrive_size_mb AS "GDrive Size (MB)",
    lf.md5_checksum AS "MD5 Checksum",
    r.gid AS "MBID",
    lf.raw_metadata AS "Metadata"
FROM cratedigging.local_files lf
LEFT JOIN musicbrainz.recording r ON lf.recording_id = r.id;
