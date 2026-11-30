// ==========================================
// Track Card Modal & Shareable Inspector
// ==========================================
let activeTrackCardData = null;

async function openTrackCard(trackId, updateUrl = true) {
    const m = document.getElementById('trackCardModal');
    if (!m) return;
    m.style.display = 'flex';

    if (updateUrl && typeof updateAppUrl === 'function') {
        updateAppUrl(currentTab || 'cbc_playlogs', {
            station: (currentTab === 'cbc_playlogs' ? activePlaylogsStation : undefined),
            track: trackId
        });
    }

    // Loading state
    document.getElementById('tcTitle').textContent = 'Loading broadcast track...';
    document.getElementById('tcArtist').textContent = '';
    document.getElementById('tcAlbumYear').textContent = '';
    document.getElementById('tcTrackIdBadge').textContent = `Track ID: ${trackId}`;

    const shareUrl = `${window.location.origin}/#/track/${trackId}`;
    const shareInput = document.getElementById('tcShareUrlInput');
    if (shareInput) shareInput.value = shareUrl;

    try {
        const res = await fetch(`/api/cbc_playlogs/track/${trackId}`);
        const data = await res.json();
        if (!data.success || !data.track) {
            document.getElementById('tcTitle').textContent = 'Track Not Found';
            return;
        }
        const tr = data.track;
        activeTrackCardData = tr;

        document.getElementById('tcTitle').textContent = tr.song_title || 'Untitled';
        document.getElementById('tcArtist').textContent = tr.artist || 'Unknown Artist';
        document.getElementById('tcAlbumYear').textContent = `${tr.album || 'Unknown Album'}${tr.play_year ? ' (' + tr.play_year + ')' : ''}`;

        const badge = document.getElementById('tcShowBadge');
        if (badge) {
            badge.textContent = `📦 CRATE: ${tr.show_name || 'Broadcast'}`;
            badge.style.background = (tr.show_color || '#f4902c') + '25';
            badge.style.borderColor = tr.show_color || '#f4902c';
            badge.style.color = tr.show_color || '#f4902c';
        }

        const mapl = document.getElementById('tcMaplBadge');
        if (mapl) mapl.style.display = tr.is_cancon ? 'inline-flex' : 'none';

        const img = document.getElementById('tcCoverImg');
        if (img) img.src = tr.cover_url || `/api/cover?artist=${encodeURIComponent(tr.artist)}&album=${encodeURIComponent(tr.album || '')}`;

        document.getElementById('tcLabel').textContent = tr.label || '—';
        document.getElementById('tcCatalogNo').textContent = tr.catalog_no || '—';
        document.getElementById('tcIsrc').textContent = tr.isrc || '—';
        document.getElementById('tcDuration').textContent = tr.duration || '—';
        document.getElementById('tcChannel').textContent = tr.channel || tr.station || tr.show_name || '—';
        document.getElementById('tcAirDateTime').textContent = `${tr.play_date || '—'} • ${tr.hour_played || '—'} ${tr.season ? '• ' + tr.season : ''}`;
        document.getElementById('tcDirectLicense').textContent = tr.direct_license || '—';
        document.getElementById('tcRadioText').textContent = tr.radio_text || '—';

        const isDownloaded = tr.download_status === 'Downloaded' || tr.has_local_file;
        const stEl = document.getElementById('tcStorageStatus');
        if (stEl) {
            stEl.innerHTML = isDownloaded 
                ? `<span style="color: #34d399;">✓ Local MP3 on Disk (${escapeHtml(tr.local_path || '')})</span>`
                : `<span style="color: #38bdf8;">☁️ Cloud Stream available via YouTube Music</span>`;
        }

        const rawEl = document.getElementById('tcRawJson');
        if (rawEl) {
            rawEl.textContent = JSON.stringify(tr.raw_json || tr, null, 2);
        }

        const btnDl = document.getElementById('tcBtnDownload');
        if (btnDl) {
            btnDl.innerHTML = isDownloaded ? '✓ Saved' : '⬇ Download';
            btnDl.style.color = isDownloaded ? '#34d399' : '';
        }
    } catch (e) {
        console.error("Error loading track card:", e);
        document.getElementById('tcTitle').textContent = 'Error Loading Track';
    }
}

function closeTrackCard() {
    const m = document.getElementById('trackCardModal');
    if (m) m.style.display = 'none';
    activeTrackCardData = null;
    if (typeof updateAppUrl === 'function') {
        updateAppUrl(currentTab || 'cbc_playlogs', {
            station: (currentTab === 'cbc_playlogs' ? activePlaylogsStation : undefined)
        });
    }
}

function copyTrackShareLink() {
    const shareInput = document.getElementById('tcShareUrlInput');
    if (!shareInput) return;
    shareInput.select();
    if (navigator.clipboard && navigator.clipboard.writeText) {
        navigator.clipboard.writeText(shareInput.value).then(() => {
            showToast('📋 Copied Track Card link to clipboard!');
        }).catch(() => {
            showToast('📋 Link: ' + shareInput.value);
        });
    } else {
        showToast('📋 Link: ' + shareInput.value);
    }
}

function playCurrentTrackCard() {
    if (!activeTrackCardData) return;
    const singleTrack = {
        id: activeTrackCardData.id,
        title: activeTrackCardData.song_title,
        artist: activeTrackCardData.artist,
        album: activeTrackCardData.album,
        cover_url: activeTrackCardData.cover_url,
        stream_url: activeTrackCardData.stream_url
    };
    startPlaybackQueue([singleTrack], 0);
    showToast(`▶ Playing: ${activeTrackCardData.artist} - ${activeTrackCardData.song_title}`);
}

function queueCurrentTrackCard() {
    if (!activeTrackCardData) return;
    const item = {
        id: activeTrackCardData.id,
        title: activeTrackCardData.song_title,
        artist: activeTrackCardData.artist,
        album: activeTrackCardData.album,
        cover_url: activeTrackCardData.cover_url,
        stream_url: activeTrackCardData.stream_url
    };
    if (!playbackQueue) playbackQueue = [];
    playbackQueue.push(item);
    renderRackDiscsQueue();
    showToast(`➕ Added "${activeTrackCardData.song_title}" to playback queue!`);
}

function crateCurrentTrackCard() {
    if (!activeTrackCardData) return;
    addCbcTrackToCrate(
        activeTrackCardData.id,
        activeTrackCardData.song_title,
        activeTrackCardData.artist,
        activeTrackCardData.album || '',
        activeTrackCardData.show_name || ''
    );
}

function downloadCurrentTrackCard() {
    if (!activeTrackCardData) return;
    downloadCbcTrack(activeTrackCardData.id);
}

function lyricsCurrentTrackCard() {
    if (!activeTrackCardData) return;
    breakoutTrackToLyrics(
        activeTrackCardData.song_title,
        activeTrackCardData.artist,
        activeTrackCardData.album || ''
    );
}
