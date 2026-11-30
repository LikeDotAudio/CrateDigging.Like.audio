// playlists/youtube-playlists.js: module (IIFE). Shared state playlistsCache / playlistFilterMode lives in
// records/record-viewer-photo.js (top-level let). Exports only what templates, data-action="call"
// buttons (callAttrs) and core/state-and-boot.js use; everything else is private.
(function () {
function setPlaylistFilter(mode) {
    playlistFilterMode = mode;
    document.querySelectorAll('.pl-filter-btn').forEach(btn => {
        btn.style.background = 'rgba(255,255,255,0.05)';
        btn.style.borderColor = 'var(--border-color)';
        btn.style.color = 'var(--text-secondary)';
    });
    const active = document.getElementById(`plFilter${mode.charAt(0).toUpperCase() + mode.slice(1)}`);
    if (active) {
        active.style.background = 'rgba(244, 144, 44, 0.2)';
        active.style.borderColor = '#f4902c';
        active.style.color = '#f4902c';
    }
    renderPlaylistsTable();
}

// Show the locally stored list right away, then replace it with the live list from YouTube when that arrives
async function loadPlaylistsData() {
    pollPlaylistBatchStatus();
    const show = data => {
        playlistsCache = data.playlists || [];
        const b = document.getElementById('countPlaylistsBadge');
        if (b) b.textContent = (data.total || 0).toLocaleString();
        renderPlaylistsTable();
    };
    let haveCached = false;
    try {
        const c = await (await fetch('/api/online_playlists?cached=1')).json();
        if ((c.playlists || []).length) {
            show(c); haveCached = true;
            if (c.cached_at) showToast(`☁️ Showing playlists saved ${new Date(c.cached_at * 1000).toLocaleString()} — updating from YouTube…`);
        }
    } catch (e) {}
    try {
        const live = await (await fetch('/api/online_playlists')).json();
        if ((live.playlists || []).length || !haveCached) show(live);
        setTimeout(pollPlaylistCollector, 1500);   // the live list starts the tracklist collector
    } catch (e) {
        if (haveCached) return;   // keep showing the saved list
        const tbody = document.getElementById('playlistsTableBody');
        if (tbody) tbody.innerHTML = `<tr><td colspan="6" style="text-align: center; color: var(--accent-red); padding: 1.5rem;">Error loading playlists: ${escapeHtml(e.message)}</td></tr>`;
    }
}

function renderPlaylistsTable() {
    const tbody = document.getElementById('playlistsTableBody');
    if (!tbody) return;

    const allCount = playlistsCache.length;
    const derivedCount = playlistsCache.filter(p => p.is_crate_derived || (p.title && p.title.startsWith('CRATE.'))).length;
    const personalCount = allCount - derivedCount;

    const cAll = document.getElementById('plCountAll');
    const cPersonal = document.getElementById('plCountPersonal');
    const cDerived = document.getElementById('plCountDerived');
    if (cAll) cAll.textContent = allCount;
    if (cPersonal) cPersonal.textContent = personalCount;
    if (cDerived) cDerived.textContent = derivedCount;

    const filtered = playlistsCache.filter(p => {
        const isCrate = p.is_crate_derived || (p.title && p.title.startsWith('CRATE.'));
        if (playlistFilterMode === 'personal') return !isCrate;
        if (playlistFilterMode === 'derived') return isCrate;
        return true;
    });

    tbody.innerHTML = filtered.map(p => {
        const total = p.count || 0;
        const done = p.downloaded_count || 0;
        const isComplete = total > 0 && done >= total;
        const isPartial = done > 0 && !isComplete;
        const isCrate = p.is_crate_derived || (p.title && p.title.startsWith('CRATE.'));

        let statusTagHtml = '';
        if (p.is_downloading) {
            statusTagHtml = `<span class="status-tag status-both" style="font-size: 0.7rem; animation: pulse 1.5s infinite;">⏳ Downloading (${done}/${total || '?'})...</span>`;
        } else if (isComplete) {
            statusTagHtml = `<span class="status-tag status-both" style="font-size: 0.7rem; background: rgba(34, 197, 94, 0.2); color: #4ade80; border: 1px solid #22c55e;">✓ Complete (${done} MP3s + Sidecars)</span>`;
        } else if (isPartial) {
            const pct = total ? Math.round((done / total) * 100) : 0;
            statusTagHtml = `<span class="status-tag" style="font-size: 0.7rem; background: rgba(234, 179, 8, 0.15); color: #facc15; border: 1px solid #eab308;" title="${total - done} tracks remaining">⏳ Partial (${done} / ${total || '?'} MP3s · ${pct}%)</span>`;
        } else {
            statusTagHtml = `<span style="color: var(--text-muted); font-size: 0.75rem;">Not downloaded</span>`;
        }

        let dlBtnHtml = '';
        if (p.is_downloading) {
            dlBtnHtml = `<button class="btn btn-secondary btn-sm" style="font-size: 0.75rem; opacity: 0.7;" disabled>⏳ In Progress...</button>`;
        } else if (isPartial) {
            dlBtnHtml = `<button class="btn btn-primary btn-sm" style="font-size: 0.75rem; background: linear-gradient(135deg, #f4902c, #d97706); font-weight: 600;" ${callAttrs('downloadPlaylist', [p.id || '', p.title || ''])}>🛒 Add to cart (${total - done} left)</button>`;
        } else if (isComplete) {
            dlBtnHtml = `<button class="btn btn-secondary btn-sm" style="font-size: 0.75rem;" ${callAttrs('downloadPlaylist', [p.id || '', p.title || '', false])}>🛒 Re-add all to cart</button>`;
        } else {
            dlBtnHtml = `<button class="btn btn-primary btn-sm" style="font-size: 0.75rem;" ${callAttrs('downloadPlaylist', [p.id || '', p.title || ''])}>🛒 Add all to cart</button>`;
        }

        const derivedBadge = isCrate ? `<span class="status-tag" style="background: rgba(244, 144, 44, 0.15); border: 1px solid rgba(244, 144, 44, 0.5); color: #f4902c; font-size: 0.68rem; margin-left: 0.4rem; text-transform: uppercase; font-weight: 700; border-radius: 4px; padding: 2px 6px;" title="App-derived crate playlist synced with YouTube Music. Excluded from core library scans to prevent recursive feedback.">🏷️ SYNCED CRATE (DERIVED)</span>` : '';

        return `
        <tr>
            <td>
                <strong style="color: ${isCrate ? '#f4902c' : '#38bdf8'}; font-size: 0.9rem;">${escapeHtml(p.title)}</strong>
                ${derivedBadge}
                ${p.count ? `<span style="font-size: 0.75rem; color: var(--text-muted); margin-left: 0.4rem;">(${p.count} items)</span>` : ''}
            </td>
            <td>
                <a href="${escapeHtml(p.url)}" target="_blank" style="color: var(--accent-blue); font-family: var(--font-mono); font-size: 0.75rem; text-decoration: none;">
                    ${escapeHtml(p.id)} &nearr;
                </a>
            </td>
            <td style="color: var(--text-secondary); font-size: 0.8rem;">
                ${escapeHtml(p.uploader || (isCrate ? 'CrateDigging Engine' : 'Account Library'))}
            </td>
            <td>
                ${p.exported ? `
                    <span class="status-tag status-both" style="font-size: 0.7rem;">✓ Exported (M3U/JSON/CSV)</span>
                ` : (p.tracks_stored ? `<span class="status-tag status-gdrive" style="font-size: 0.68rem;" title="Tracklist stored locally ${p.tracks_stored_at ? new Date(p.tracks_stored_at * 1000).toLocaleString() : ''}">📋 ${p.tracks_stored} tracks stored</span>`
                    : '<span style="color: var(--text-muted); font-size: 0.75rem;">Not collected yet</span>')}
            </td>
            <td>
                ${statusTagHtml}
            </td>
            <td style="text-align: right;">
                <div style="display: flex; gap: 0.4rem; justify-content: flex-end; align-items: center;">
                    <button class="btn btn-secondary btn-sm" id="btnToggle_${escapeHtml(p.id)}" style="font-size: 0.75rem; color: #38bdf8; border-color: #0284c7; font-weight: 500;" ${callAttrs('togglePlaylistTracks', [p.id || '', p.title || ''])}>
                        👁 View Tracks
                    </button>
                    <button class="btn btn-secondary btn-sm" style="font-size: 0.75rem;" ${callAttrs('exportPlaylist', [p.id || '', p.title || ''])}>
                        Export
                    </button>
                    ${dlBtnHtml}
                </div>
            </td>
        </tr>
        <tr id="tracksRow_${escapeHtml(p.id)}" style="display: none; background: #0b1120;">
            <td colspan="6" class="pl-tracks-cell" style="padding: 0.75rem 1rem; border-top: 1px dashed #1e293b; border-bottom: 2px solid #0284c7;">
                <div id="tracksContainer_${escapeHtml(p.id)}">
                    <div style="color: var(--text-muted); font-size: 0.85rem;">Loading tracks...</div>
                </div>
            </td>
        </tr>
    `;
    }).join('') || '<tr><td colspan="6" style="text-align: center; color: var(--text-muted);">No playlists found matching criteria.</td></tr>';
}

const playlistTracksCache = {};

async function togglePlaylistTracks(pid, title) {
    const row = document.getElementById(`tracksRow_${pid}`);
    const btn = document.getElementById(`btnToggle_${pid}`);
    if (!row) return;

    if (row.style.display !== 'none') {
        row.style.display = 'none';
        if (btn) btn.innerHTML = '👁 View Tracks';
        return;
    }

    row.style.display = 'table-row';
    if (btn) btn.innerHTML = '▲ Hide Tracks';

    const container = document.getElementById(`tracksContainer_${pid}`);
    if (!container) return;

    if (playlistTracksCache[pid]) {
        renderPlaylistTracks(pid, title, playlistTracksCache[pid]);
        return;
    }

    container.innerHTML = `<div style="color: #38bdf8; font-size: 0.85rem; padding: 0.75rem 0; display: flex; align-items: center; gap: 0.5rem;">
        <span style="display: inline-block; animation: pulse 1.5s infinite;">⏳</span> Loading tracklist for <b>${escapeHtml(title)}</b>...
    </div>`;

    // 1) the stored copy, instantly; 2) the live list from YouTube, which replaces it when it arrives
    const url = mode => `/api/online_playlists/tracks?id=${encodeURIComponent(pid)}&title=${encodeURIComponent(title)}&mode=${mode}`;
    let shown = false;
    try {
        const stored = (await (await fetch(url('cached'))).json()).tracks || [];
        if (stored.length) {
            playlistTracksCache[pid] = stored;
            renderPlaylistTracks(pid, title, stored);
            shown = true;
            container.insertAdjacentHTML('afterbegin', `<div class="pl-refresh-note" style="color:#38bdf8;font-size:0.72rem;padding:0.2rem 0;">↻ Showing the stored tracklist — checking YouTube for changes…</div>`);
        }
    } catch (e) {}
    try {
        const live = (await (await fetch(url('live'))).json()).tracks || [];
        if (live.length || !shown) {
            playlistTracksCache[pid] = live;
            if (row.style.display !== 'none') renderPlaylistTracks(pid, title, live);
        } else {
            const n = container.querySelector('.pl-refresh-note'); if (n) n.remove();
        }
    } catch (err) {
        if (!shown) container.innerHTML = `<div style="color: var(--accent-red); font-size: 0.85rem; padding: 0.5rem 0;">Error loading tracks: ${escapeHtml(err.message)}</div>`;
        else { const n = container.querySelector('.pl-refresh-note'); if (n) n.textContent = '⚠ Could not reach YouTube — showing the stored tracklist'; }
    }
}

function filterPlaylistTracks(pid, title) {
    const input = document.getElementById(`trackSearch_${pid}`);
    const q = (input ? input.value : '').toLowerCase().trim();
    const tracks = playlistTracksCache[pid] || [];
    const filtered = q ? tracks.filter(t => (t.title || '').toLowerCase().includes(q) || (t.uploader || '').toLowerCase().includes(q)) : tracks;
    renderPlaylistTracksTableBody(pid, title, filtered);
}

function renderPlaylistTracks(pid, title, tracks) {
    const container = document.getElementById(`tracksContainer_${pid}`);
    if (!container) return;

    container.innerHTML = `
        <div style="background: rgba(10, 10, 14, 0.95); border: 1px solid #1f1f26; border-radius: 8px; padding: 0.9rem; box-shadow: 0 4px 12px rgba(0,0,0,0.4);">
            <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 0.75rem; flex-wrap: wrap; gap: 0.75rem;">
                <div style="display: flex; align-items: center; gap: 0.5rem;">
                    <span style="font-weight: 700; color: #38bdf8; font-size: 0.95rem;">${escapeHtml(title)} Tracks</span>
                    <span class="status-tag status-both" style="font-size: 0.75rem;">${tracks.length} items</span>
                    <span style="font-size: 0.75rem; color: var(--text-muted);">See items in playlist and download 1-by-1 as needed</span>
                </div>
                <div style="display: flex; gap: 0.5rem; align-items: center;">
                    <input type="text" id="trackSearch_${escapeHtml(pid)}" ${callAttrs('filterPlaylistTracks', [pid || '', title || ''], {on: 'input'})}
                        placeholder="Search title or artist..." class="search-input" style="padding: 0.25rem 0.6rem; font-size: 0.8rem; width: 220px;">
                    <button class="btn btn-secondary btn-sm" style="font-size: 0.75rem;" ${callAttrs('refreshPlaylistTracks', [pid || '', title || ''])}>&#8635; Reload</button>
                </div>
            </div>
            <div style="max-height: 420px; overflow-y: auto; border: 1px solid #1f1f26; border-radius: 6px;">
                <table class="data-table" style="margin: 0; font-size: 0.8rem; width: 100%;">
                    <thead>
                        <tr style="position: sticky; top: 0; background: #0a0a0d; z-index: 2;">
                            <th style="width: 45px; text-align: center;">#</th>
                            <th>Track Title</th>
                            <th>Artist / Channel</th>
                            <th style="width: 80px;">Duration</th>
                            <th style="width: 140px;">Status</th>
                            <th style="width: 155px; text-align: right;">Action</th>
                        </tr>
                    </thead>
                    <tbody id="tracklistTbody_${escapeHtml(pid)}">
                    </tbody>
                </table>
            </div>
        </div>
    `;
    renderPlaylistTracksTableBody(pid, title, tracks);
}

function renderPlaylistTracksTableBody(pid, title, tracks) {
    const tbody = document.getElementById(`tracklistTbody_${pid}`);
    if (!tbody) return;
    if (!tracks || tracks.length === 0) {
        tbody.innerHTML = `<tr><td colspan="6" style="text-align: center; color: var(--text-muted); padding: 1.5rem;">No tracks match the search.</td></tr>`;
        return;
    }
    const inCart = window._cartVids || new Set();               // ✓ In cart: songs already in the Download Cart
    if (!window._cartVids) fetch('/api/download_cart/video_ids').then(r => r.json()).then(d => {
        window._cartVids = new Set(d.video_ids || []); renderPlaylistTracksTableBody(pid, title, tracks); }).catch(() => {});
    tbody.innerHTML = tracks.map((t, idx) => {
        const streamUrl = t.stream_url || `/api/audio/stream?video_id=${encodeURIComponent(t.id || '')}&title=${encodeURIComponent(t.title || '')}&playlist=${encodeURIComponent(title)}`;
        const coverUrl = t.cover_url || '';
        return `
        <tr id="trackRow_${escapeHtml(pid)}_${escapeHtml(t.id || idx)}">
            <td style="text-align: center; color: var(--text-muted); font-size: 0.75rem;">${idx + 1}</td>
            <td>
                <strong style="color: #f1f5f9;">${escapeHtml(t.title || 'Untitled')}</strong>
                ${t.url ? `<a href="${escapeHtml(t.url)}" target="_blank" style="color: var(--accent-blue); font-size: 0.7rem; margin-left: 0.4rem; text-decoration: none;" title="Open in YouTube">&nearr;</a>` : ''}
            </td>
            <td style="color: var(--text-secondary);">${escapeHtml(t.uploader || '-')}</td>
            <td style="font-family: var(--font-mono); font-size: 0.75rem; color: var(--text-muted);">${escapeHtml(t.duration_formatted || (t.duration ? Math.floor(t.duration/60) + ':' + String(t.duration%60).padStart(2, '0') : '-'))}</td>
            <td id="trackStatus_${escapeHtml(pid)}_${escapeHtml(t.id || idx)}">
                ${t.downloaded ? `
                    <span class="status-tag status-both" style="font-size: 0.7rem;">✓ Downloaded</span>
                ` : `
                    <span style="color: var(--text-muted); font-size: 0.75rem;">Not downloaded</span>
                `}
            </td>
            <td style="text-align: right; white-space: nowrap;">
                <div style="display: flex; gap: 0.35rem; justify-content: flex-end; align-items: center;">
                    ${t.downloaded ? `
                        <button class="btn btn-sm btn-primary"
                                style="font-size: 0.72rem; padding: 0.2rem 0.65rem; background: #10b981; border-color: #059669; color: white; font-weight: 600;"
                                ${callAttrs('playAudioTrack', [streamUrl || '', (t.title || '') || '', (t.uploader || '') || '', coverUrl || ''])}
                                title="Play song in footer player">
                            ▶ Play
                        </button>
                    ` : ''}
                    ${!t.downloaded && inCart.has(t.id) ? `<button class="btn btn-sm btn-secondary" disabled style="font-size: 0.72rem; padding: 0.2rem 0.55rem; white-space: nowrap;">✓ In cart</button>` : `<button class="btn btn-sm ${t.downloaded ? 'btn-secondary' : 'btn-primary'}"
                            id="btnDlTrack_${escapeHtml(pid)}_${escapeHtml(t.id || idx)}"
                            style="font-size: 0.72rem; padding: 0.2rem 0.55rem; white-space: nowrap;"
                            ${callAttrs('downloadSingleTrackOneByOne', [pid || '', title || '', (t.id || '') || '', (t.title || '') || '', '$this', `trackStatus_${pid}_${t.id || idx}`])}>
                        ${t.downloaded ? '🛒 Re-add' : '🛒 Add to cart'}
                    </button>`}
                </div>
            </td>
        </tr>
    `;
    }).join('');
}

async function refreshPlaylistTracks(pid, title) {
    delete playlistTracksCache[pid];
    const row = document.getElementById(`tracksRow_${pid}`);
    if (row) row.style.display = 'none';
    togglePlaylistTracks(pid, title);
}

// Playlist track button: put it in the Download Cart (nothing downloads outside the cart)
async function downloadSingleTrackOneByOne(pid, plTitle, videoId, trackTitle, btn, statusElId) {
    if (!videoId) { showToast('No video ID found for this track.'); return; }
    await addToDownloadCart({ title: trackTitle, kind: 'yt_track', ref: videoId, group_name: plTitle, album: plTitle,
                              reason: `Playlist: ${plTitle}` });
    const statusEl = document.getElementById(statusElId);
    if (statusEl) statusEl.innerHTML = '<span class="status-tag status-gdrive" style="font-size: 0.7rem;">🛒 In cart</span>';
    if (btn) { btn.innerHTML = '🛒 In cart'; btn.disabled = true; }
}

async function exportPlaylist(pid, title) {
    try {
        const res = await fetch('/api/online_playlists/export', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ playlist_id: pid })
        });
        const text = await res.text();
        let data;
        try { data = JSON.parse(text); } catch (e) { throw new Error(`Server returned (${res.status}): ${text.slice(0, 150)}`); }
        if (data.status === 'success') {
            toast(`Exported '${title}' successfully!\nFiles saved in /home/anthony/Music/ONLINE PLAYLISTS/metadata/:\n- ${data.result.json}\n- ${data.result.csv}\n- ${data.result.m3u}`, { type: 'ok' });
            loadPlaylistsData();
        } else {
            toast('Export failed: ' + (data.error || 'Unknown error'), { type: 'error' });
        }
    } catch (e) {
        toast('Export failed: ' + e.message, { type: 'error' });
    }
}

// Playlist button: add its tracks (by default only the missing ones) to the Download Cart
async function downloadPlaylist(pid, title, onlyMissing = true) {
    try {
        const d = await (await fetch('/api/download_cart/add_playlist', { method: 'POST', headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ playlist_id: pid, title, only_missing: onlyMissing }) })).json();
        if (!d.success) throw new Error(d.error || 'failed');
        showToast(`🛒 ${d.added} tracks from '${title}' added to the Download Cart — press "Download all" there to start`);
        window._cartVids = null;                                  // the tracks panel and its row button show "✓ In cart" now
        const c = document.getElementById(`tracklistTbody_${pid}`);
        if (c) c.querySelectorAll('button[id^="btnDlTrack_"]').forEach(b => { if (!/Re-add/.test(b.textContent)) { b.textContent = '✓ In cart'; b.disabled = true; b.className = 'btn btn-sm btn-secondary'; } });
        document.querySelectorAll('button').forEach(b => { if ((b.getAttribute('onclick') || b.dataset.args || '').includes(pid) && /Add (all )?to cart/.test(b.textContent)) { b.textContent = '✓ In cart'; b.disabled = true; } });
        if (typeof loadDownloadCart === 'function') loadDownloadCart();
    } catch (e) {
        showToast('Could not add the playlist to the cart: ' + e.message);
    }
}

async function exportCustomPlaylist() {
    const input = document.getElementById('customPlaylistInput');
    const url = input ? input.value.trim() : '';
    if (!url) { toast('Please enter a YouTube / YouTube Music playlist URL', { type: 'warn' }); return; }
    exportPlaylist(url, 'Custom Playlist');
}

async function downloadCustomPlaylist() {
    const input = document.getElementById('customPlaylistInput');
    const url = input ? input.value.trim() : '';
    if (!url) { toast('Please enter a YouTube / YouTube Music playlist URL', { type: 'warn' }); return; }
    downloadPlaylist(url, 'Custom Playlist');
}

// ---- Batch "Get Them All" Handlers ----
let batchPollTimer = null;
async function downloadAllPlaylists() {
    try {
        const d = await (await fetch('/api/download_cart/add_all_playlists', { method: 'POST' })).json();
        showToast(d.status === 'already_running' ? 'Already adding playlists to the cart…' : '🛒 Adding the missing tracks of every playlist to the Download Cart…');
        const poll = setInterval(async () => {
            let st;
            try { st = await (await fetch('/api/download_cart/add_all_playlists/status')).json(); }
            catch (e) { return; }   // server briefly unreachable (restart): try again next tick
            if (!st.running) {
                clearInterval(poll);
                showToast(`🛒 ${st.added} tracks from ${st.playlists} playlists are in the Download Cart`);
                if (typeof loadDownloadCart === 'function') loadDownloadCart();
            }
        }, 3000);
    } catch (e) {
        showToast('Could not add playlists to the cart: ' + e.message);
    }
}

async function exportAllPlaylists() {
    if (!confirm("Export tracklists (M3U / CSV / JSON) for all online playlists?")) return;
    try {
        const res = await fetch('/api/online_playlists/export_all', { method: 'POST' });
        const data = await res.json();
        if (data.status === 'started') {
            toast("Exporting all playlist metadata in background...", { type: 'info' });
            startBatchPolling();
        } else if (data.status === 'already_running') {
            toast("A batch operation is already in progress.", { type: 'warn' });
            startBatchPolling();
        }
    } catch (e) {
        toast("Failed to start batch export: " + e.message, { type: 'error' });
    }
}

function startBatchPolling() {
    if (batchPollTimer) clearInterval(batchPollTimer);
    pollPlaylistBatchStatus();
    batchPollTimer = setInterval(pollPlaylistBatchStatus, 3000);
}

async function pollPlaylistBatchStatus() {
    try {
        const res = await fetch('/api/online_playlists/status');
        const data = await res.json();
        const b = data.batch || {};
        const banner = document.getElementById('batchProgressBanner');
        if (!banner) return;

        if (b.running) {
            banner.style.display = 'block';
            const cur = b.current_index || 0;
            const tot = b.total_playlists || 1;
            const pct = Math.round((cur / tot) * 100);
            document.getElementById('batchProgressText').textContent = b.action === 'download_all' ? 'Downloading all playlists (audio + sidecars)...' : 'Exporting playlist tracklists (M3U/CSV/JSON)...';
            document.getElementById('batchCountsText').textContent = `${cur} / ${tot} (${pct}%)`;
            document.getElementById('plBatchProgressBar').style.width = `${pct}%`;
            document.getElementById('batchCurrentPlaylist').textContent = `Currently processing: ${b.current_title || 'Preparing...'}`;
            document.getElementById('batchMp3Count').textContent = `Total MP3s downloaded: ${b.total_mp3s || 0}`;
        } else {
            if (banner.style.display === 'block') {
                banner.style.display = 'none';
                loadPlaylistsData();
            }
            if (batchPollTimer && !b.running) {
                clearInterval(batchPollTimer);
                batchPollTimer = null;
            }
        }
    } catch (e) {}
}


// Show the background tracklist collector's progress above the playlists table
async function pollPlaylistCollector() {
    let st;
    try { st = await (await fetch('/api/online_playlists/collect_status')).json(); } catch (e) { return; }
    let el = document.getElementById('plCollectStatus');
    const host = document.getElementById('playlistsTableBody');
    if (!el && host) {
        el = document.createElement('div');
        el.id = 'plCollectStatus';
        el.style.cssText = 'font-size:0.75rem;font-family:var(--font-mono);color:#38bdf8;padding:0.3rem 0.6rem;';
        const table = host.closest('.table-container') || host.closest('table');
        table.parentElement.insertBefore(el, table);
    }
    if (!el) return;
    el.textContent = st.running ? `📋 Collecting tracklists ${st.done}/${st.total}: ${st.current}…`
        : (st.finished_at ? `📋 All tracklists stored (${st.total}) · ${new Date(st.finished_at * 1000).toLocaleTimeString()}${st.errors.length ? ` · ${st.errors.length} failed` : ''}` : '');
    if (st.running && window.currentTab === 'playlists') setTimeout(pollPlaylistCollector, 3000);   // F-05: only while its tab shows (loadPlaylistsData restarts it)
    else if (st.finished_at && typeof loadPlaylistsData === 'function' && !pollPlaylistCollector.reloaded) { pollPlaylistCollector.reloaded = true; }
}
document.addEventListener('DOMContentLoaded', () => setTimeout(pollPlaylistCollector, 4000));

// ---- exports ----
const api = { setPlaylistFilter, loadPlaylistsData, exportCustomPlaylist, downloadCustomPlaylist, downloadAllPlaylists, exportAllPlaylists, pollPlaylistBatchStatus, downloadPlaylist, downloadSingleTrackOneByOne, exportPlaylist, filterPlaylistTracks, refreshPlaylistTracks, togglePlaylistTracks };
Object.assign(window, api);
window.App = window.App || {};
window.App.playlists = api;
})();
