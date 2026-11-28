-- ============================================================================
-- CrateDigging.Like.audio — PostgreSQL Unified Music Library Schema
-- ============================================================================

CREATE EXTENSION IF NOT EXISTS "uuid-ossp";
CREATE EXTENSION IF NOT EXISTS "pg_trgm";

-- 1. Artists
CREATE TABLE IF NOT EXISTS artists (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    name VARCHAR(500) NOT NULL,
    clean_name VARCHAR(500) NOT NULL,
    mbid UUID UNIQUE,
    created_at TIMESTAMPTZ DEFAULT NOW(),
    updated_at TIMESTAMPTZ DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_artists_clean_trgm ON artists USING gin (clean_name gin_trgm_ops);

-- 2. Releases / Albums
CREATE TABLE IF NOT EXISTS releases (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    artist_id UUID REFERENCES artists(id) ON DELETE SET NULL,
    title VARCHAR(500) NOT NULL,
    clean_title VARCHAR(500) NOT NULL,
    year INT,
    format VARCHAR(50) DEFAULT 'Digital',
    mbid UUID UNIQUE,
    track_count INT DEFAULT 1,
    created_at TIMESTAMPTZ DEFAULT NOW(),
    updated_at TIMESTAMPTZ DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_releases_clean_trgm ON releases USING gin (clean_title gin_trgm_ops);

-- 3. Master Library Tracks
CREATE TABLE IF NOT EXISTS tracks (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    release_id UUID REFERENCES releases(id) ON DELETE SET NULL,
    artist_id UUID REFERENCES artists(id) ON DELETE SET NULL,
    title VARCHAR(500) NOT NULL,
    clean_title VARCHAR(500) NOT NULL,
    artist_name VARCHAR(500) NOT NULL,
    album_name VARCHAR(500),
    status VARCHAR(50) NOT NULL, -- 'in_both', 'only_hdd', 'only_gdrive'
    exact_match BOOLEAN DEFAULT FALSE,
    local_path TEXT,
    gdrive_path TEXT,
    format VARCHAR(20),
    duration_seconds REAL,
    file_size_bytes BIGINT,
    md5_checksum CHAR(32),
    mbid UUID,
    metadata JSONB DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ DEFAULT NOW(),
    updated_at TIMESTAMPTZ DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_tracks_status ON tracks(status);
CREATE INDEX IF NOT EXISTS idx_tracks_exact ON tracks(exact_match);
CREATE INDEX IF NOT EXISTS idx_tracks_clean_trgm ON tracks USING gin (clean_title gin_trgm_ops);
CREATE INDEX IF NOT EXISTS idx_tracks_artist_trgm ON tracks USING gin (artist_name gin_trgm_ops);
CREATE INDEX IF NOT EXISTS idx_tracks_md5 ON tracks(md5_checksum);
CREATE INDEX IF NOT EXISTS idx_tracks_metadata ON tracks USING gin (metadata);

-- 4. Album & Song Artwork Palettes
CREATE TABLE IF NOT EXISTS cover_artwork (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    track_id UUID REFERENCES tracks(id) ON DELETE SET NULL,
    release_id UUID REFERENCES releases(id) ON DELETE SET NULL,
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
CREATE INDEX IF NOT EXISTS idx_artwork_color_family ON cover_artwork(color_family);
CREATE INDEX IF NOT EXISTS idx_artwork_hue_sat ON cover_artwork(hue, saturation, brightness);
CREATE INDEX IF NOT EXISTS idx_artwork_artist ON cover_artwork(artist);
CREATE INDEX IF NOT EXISTS idx_artwork_album ON cover_artwork(album);

-- 5. Physical Shelves & Vinyl Records (Kallax & Credenza)
CREATE TABLE IF NOT EXISTS physical_shelves (
    id VARCHAR(50) PRIMARY KEY, -- 'Shelf 01' .. 'Shelf 16'
    unit VARCHAR(50) NOT NULL,   -- 'tower', 'credenza'
    grid_row INT NOT NULL,
    grid_col INT NOT NULL,
    photo_path TEXT,
    needs_redo BOOLEAN DEFAULT FALSE
);

CREATE TABLE IF NOT EXISTS physical_records (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    shelf_id VARCHAR(50) REFERENCES physical_shelves(id) ON DELETE CASCADE,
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
CREATE INDEX IF NOT EXISTS idx_physical_shelf_pos ON physical_records(shelf_id, position);
CREATE INDEX IF NOT EXISTS idx_physical_confidence ON physical_records(confidence);

-- 6. Online Playlists & Tracks
CREATE TABLE IF NOT EXISTS online_playlists (
    id VARCHAR(255) PRIMARY KEY,
    title VARCHAR(500) NOT NULL,
    url TEXT,
    channel VARCHAR(255),
    total_items INT DEFAULT 0,
    metadata_path TEXT,
    created_at TIMESTAMPTZ DEFAULT NOW(),
    updated_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS online_playlist_tracks (
    id SERIAL PRIMARY KEY,
    playlist_id VARCHAR(255) REFERENCES online_playlists(id) ON DELETE CASCADE,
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
CREATE INDEX IF NOT EXISTS idx_opl_tracks_pl ON online_playlist_tracks(playlist_id);
CREATE INDEX IF NOT EXISTS idx_opl_tracks_dl ON online_playlist_tracks(downloaded);

-- 7. Continuous MusicBrainz Crawler Queue
CREATE TABLE IF NOT EXISTS crawler_queue (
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
CREATE INDEX IF NOT EXISTS idx_crawler_queue_pop ON crawler_queue(status, priority, scheduled_at) WHERE status = 'pending';
