async function triggerPlaylogsRipLive() {
    if (activePlaylogsStation === 'INDIE88') {
        const btn = document.getElementById('btnPlaylogsRipLive');
        if (btn) btn.textContent = '⏳ Ripping Indie88 Live...';
        try {
            const res = await fetch('/api/indie88/rip_today', { method: 'POST' });
            const d = await res.json();
            toast(`🎸 Ripped Indie88 Today: Found ${d.tracks_found} tracks, stored ${d.tracks_saved} songs!`, { type: 'ok' });
            loadCbcPlaylogsSummary();
            loadCbcPlaylogTracks(1);
        } catch (e) {
            toast('Error ripping Indie88: ' + e, { type: 'error' });
        } finally {
            if (btn) btn.textContent = "🔄 Rip Today's Live Playlog";
        }
    } else {
        triggerCbcRipLive();
    }
}

async function triggerPlaylogsRipArchive() {
    if (activePlaylogsStation === 'INDIE88') {
        const btn = document.getElementById('btnPlaylogsRipArchive');
        if (btn) btn.textContent = '⏳ Ripping 7-Day Archive...';
        try {
            const res = await fetch('/api/indie88/rip_archive?days=7', { method: 'POST' });
            const d = await res.json();
            toast('🎸 7-Day Indie88 archive capture running in background across SoCast and OnlineRadioBox!', { type: 'info' });
            setTimeout(() => { loadCbcPlaylogsSummary(); loadCbcPlaylogTracks(1); }, 3000);
        } catch (e) {
            toast('Error starting Indie88 archive rip: ' + e, { type: 'error' });
        } finally {
            if (btn) btn.textContent = '⚡ Rip 7-Day Archive';
        }
    } else {
        triggerCbcImport();
    }
}

// D-15: the Year filter is built from the data (current year back to the earliest play_year stored),
// not typed into radio-playlogs.html. The summary endpoint has no years, so ask for the oldest track once.
let cbcYearOptionsBuilt = false;
async function populateCbcYearOptions() {
    if (cbcYearOptionsBuilt) return;
    const sel = document.getElementById('cbcFilterYear');
    if (!sel) return;
    try {
        const d = await (await fetch('/api/cbc_playlogs/tracks?station=all&sort_by=date_asc&limit=1&page=1')).json();
        const first = d && d.tracks && d.tracks[0];
        const earliest = first ? parseInt(first.play_year || String(first.play_date || '').slice(0, 4), 10) : NaN;
        const now = new Date().getFullYear();
        if (!earliest || earliest > now) return;
        const keep = sel.value;
        sel.querySelectorAll('option:not([value="all"])').forEach(o => o.remove());
        for (let y = now; y >= earliest; y--) sel.add(new Option(String(y), String(y)));
        sel.value = [...sel.options].some(o => o.value === keep) ? keep : 'all';
        cbcYearOptionsBuilt = true;
    } catch (e) { /* leave "All Years" only */ }
}

async function loadCbcPlaylogsSummary() {
    populateCbcYearOptions();
    try {
        const res = await fetch('/api/cbc_playlogs/summary');
        const data = await res.json();
        if (!data.success) return;

        // the sidebar has two Radio entries (countCbcDiggingBadge, countPlaylogsBadge); the old id countCbcPlaylogsBadge no longer exists
        const tTxt = (data.total_tracks > 1000 ? Math.round(data.total_tracks / 1000) + 'k' : data.total_tracks);
        ['countCbcPlaylogsBadge', 'countPlaylogsBadge', 'countCbcDiggingBadge'].forEach(id => { const b = document.getElementById(id); if (b) b.textContent = tTxt; });

        // Fetch Indie88 status to update Indie88 count badge
        fetch('/api/indie88/status').then(r => r.json()).then(id88 => {
            if (id88 && id88.success) {
                const iBadge = document.getElementById('countIndie88Badge');
                if (iBadge) iBadge.textContent = id88.total_tracks > 1000 ? (id88.total_tracks / 1000).toFixed(1) + 'k' : id88.total_tracks;
            }
        }).catch(() => {});

        // Update CBC Radio 3 count badge if present
        const r3Show = (data.shows || []).find(s => s.show_name === 'CBC Radio 3');
        const r3Btn = document.getElementById('btnStationCbcR3');
        if (r3Btn && r3Show) {
            r3Btn.textContent = `🍁 CBC Radio 3 (${r3Show.total_tracks})`;
        }

        // Dynamically populate cbcFilterShow dropdown options if new shows exist
        const showSelect = document.getElementById('cbcFilterShow');
        if (showSelect && data.shows) {
            const currentVal = showSelect.value;
            const existingOptions = new Set(Array.from(showSelect.options).map(o => o.value));
            data.shows.forEach(s => {
                if (!existingOptions.has(s.show_name)) {
                    const opt = document.createElement('option');
                    opt.value = s.show_name;
                    opt.textContent = `${s.icon} ${s.show_name} (${Number(s.total_tracks).toLocaleString()})`;
                    showSelect.appendChild(opt);
                }
            });
            showSelect.value = currentVal;
        }

        const mTotal = document.getElementById('cbcMetricTotalTracks');
        if (mTotal) mTotal.textContent = Number(data.total_tracks).toLocaleString();
        const mShows = document.getElementById('cbcMetricTotalShows');
        if (mShows) mShows.textContent = data.total_shows;
        const mDl = document.getElementById('cbcMetricTotalDownloaded');
        if (mDl) mDl.textContent = Number(data.total_downloaded).toLocaleString();

        // Shows nested under their parent station in the filter drawer
        if (data.shows) {
            // 🎙 shows (CBC Music programs, not live) vs 📡 stations (live play logs: Indie88, Q107, CHUM …)
            const CBC_SHOWS = new Set(['Mornings', 'Drive', 'Nightstream', 'After Dark', 'CBC Music Top 20', 'CBC Radio 3 Classic', 'SIRIUS-R3-CLASSIC']);
            const stationOf = n => n === 'CBC Radio 3' ? 'CBC_R3' : CBC_SHOWS.has(n) ? 'CBC' : 'STATIONS';   // Indie88 is a station like the rest
            document.querySelectorAll('.cbc-station-shows').forEach(box => {
                const st = box.dataset.station;
                box.innerHTML = data.shows.filter(s => stationOf(s.show_name) === st).sort((a, b) => b.total_tracks - a.total_tracks).map(s => {
                    const full = st === 'CBC_R3';
                    const stn = st === 'STATIONS';                 // each station: its whole play log
                    return `<div class="cbc-show-node" style="--c: ${s.color};" title="${escapeHtml(s.show_name)} • ${s.unique_artists} artists • ${s.earliest_date} → ${s.latest_date}"
                                data-st="${stn ? 'ALL' : st}" data-show="${full ? 'all' : escapeHtml(s.show_name)}" onclick="selectCbcStationShow(this.dataset.st, this.dataset.show)">
                            <span>${s.icon}</span><span class="cbc-show-name">${full ? 'Full playlist' : escapeHtml(s.show_name)}</span>${stn ? '<span class="cbc-show-live" title="Live station">LIVE</span>' : ''}
                            <span class="cbc-show-count">${Number(s.total_tracks).toLocaleString()}</span>
                            ${s.downloaded_tracks > 0 ? `<span class="cbc-show-off" title="Offline MP3s">✓${s.downloaded_tracks}</span>` : ''}
                        </div>`;
                }).join('');
            });
        }
        const grid = document.getElementById('cbcShowsCardsGrid');
        if (grid && data.shows) {
            grid.innerHTML = data.shows.map(s => `
                <div class="stat-card" style="background: rgba(10, 10, 14, 0.7); border: 1px solid ${s.color}40; border-radius: 8px; padding: 0.9rem 1rem; cursor: pointer; transition: transform 0.2s, border-color 0.2s;" ${callAttrs('selectCbcShow', [s.show_name || ''])}>
                    <div style="display: flex; justify-content: space-between; align-items: flex-start; margin-bottom: 0.35rem;">
                        <div style="display: flex; align-items: center; gap: 0.4rem;">
                            <span style="font-size: 1.25rem;">${s.icon}</span>
                            <strong style="color: ${s.color}; font-size: 1rem;">${escapeHtml(s.show_name)}</strong>
                        </div>
                        <span class="status-tag" style="background: ${s.color}20; color: ${s.color}; border: 1px solid ${s.color}60; font-size: 0.7rem;">${Number(s.total_tracks).toLocaleString()} tracks</span>
                    </div>
                    <div style="font-size: 0.75rem; color: var(--text-secondary); margin-bottom: 0.5rem;">
                        ${s.unique_artists} unique artists &bull; ${s.earliest_date} to ${s.latest_date}
                    </div>
                    <div style="display: flex; justify-content: space-between; align-items: center; font-size: 0.75rem;">
                        <span style="color: ${s.downloaded_tracks > 0 ? '#10b981' : 'var(--text-muted)'}; font-family: var(--font-mono);">
                            ${s.downloaded_tracks > 0 ? `✓ ${s.downloaded_tracks} offline` : '0 offline MP3s'}
                        </span>
                        <span style="color: #38bdf8; font-size: 0.75rem;">Browse &rarr;</span>
                    </div>
                </div>
            `).join('');
        }
    } catch (err) {
        console.error("Error loading CBC playlogs summary:", err);
    }
}

let cbcFilterCanConOnly = false;
function toggleCbcCanCon() {
    cbcFilterCanConOnly = !cbcFilterCanConOnly;
    const btn = document.getElementById('btnCbcCanCon');
    if (btn) {
        btn.style.background = cbcFilterCanConOnly ? 'rgba(220, 38, 38, 0.4)' : 'rgba(220, 38, 38, 0.1)';
        btn.style.borderColor = cbcFilterCanConOnly ? '#ef4444' : 'rgba(220, 38, 38, 0.4)';
        btn.textContent = cbcFilterCanConOnly ? '✓ 🍁 MAPL / CanCon Active' : '🍁 MAPL / CanCon';
    }
    loadCbcPlaylogTracks(1);
}

async function loadCbcPlaylogTracks(page = 1) {
    cbcCurrentPage = page;
    const tbody = document.getElementById('cbcTracksTableBody');
    if (tbody) tbody.innerHTML = `<tr><td colspan="10" style="text-align: center; color: var(--text-muted); padding: 2rem;">Loading broadcast playlogs (Page ${page})...</td></tr>`;

    const show = document.getElementById('cbcFilterShow') ? document.getElementById('cbcFilterShow').value : 'all';
    const season = document.getElementById('cbcFilterSeason') ? document.getElementById('cbcFilterSeason').value : 'all';
    const year = document.getElementById('cbcFilterYear') ? document.getElementById('cbcFilterYear').value : 'all';
    const month = document.getElementById('cbcFilterMonth') ? document.getElementById('cbcFilterMonth').value : 'all';
    const sortBy = document.getElementById('cbcFilterSort') ? document.getElementById('cbcFilterSort').value : 'date_desc';
    const status = document.getElementById('cbcFilterStatus') ? document.getElementById('cbcFilterStatus').value : 'all';
    const search = document.getElementById('cbcFilterSearch') ? document.getElementById('cbcFilterSearch').value.trim() : '';

    const params = new URLSearchParams({
        show: show,
        station: activePlaylogsStation,
        download_status: status,
        season: season,
        year: year,
        month: month,
        sort_by: sortBy,
        cancon: cbcFilterCanConOnly ? 'true' : 'false',
        search: search,
        page: page,
        limit: cbcPageSize()
    });
    const nz = document.getElementById('cbcHideNoise');                 // station IDs & ads: hidden unless unticked
    if (nz && !nz.checked) params.set('noise', 'show');

    try {
        const res = await fetch(`/api/cbc_playlogs/tracks?${params.toString()}`);
        const data = await res.json();
        if (!data.success) {
            if (tbody) tbody.innerHTML = `<tr><td colspan="10" style="text-align: center; color: var(--accent-red); padding: 1.5rem;">Error: ${escapeHtml(data.error || 'Failed to load tracks')}</td></tr>`;
            return;
        }

        cbcTotalTracksCount = data.total || 0;
        const countDisplay = document.getElementById('cbcFilterCountDisplay');
        if (countDisplay) countDisplay.textContent = `Showing ${(data.tracks || []).length} of ${Number(cbcTotalTracksCount).toLocaleString()} tracks`;

        const totalPages = Math.ceil(cbcTotalTracksCount / cbcPageSize()) || 1;
        const pageText = document.getElementById('cbcPaginationText');
        if (pageText) pageText.textContent = `Page ${page} of ${totalPages} (${Number(cbcTotalTracksCount).toLocaleString()} total tracks)`;

        const btnPrev = document.getElementById('btnCbcPrev');
        const btnNext = document.getElementById('btnCbcNext');
        if (btnPrev) btnPrev.disabled = (page <= 1);
        if (btnNext) btnNext.disabled = (page >= totalPages);

        if (!tbody) return;
        if (!data.tracks || data.tracks.length === 0) {
            tbody.innerHTML = `<tr><td colspan="10" style="text-align: center; color: var(--text-muted); padding: 2rem;">No CBC playlog tracks found matching criteria.</td></tr>`;
            return;
        }

        // Store current tracks for queue playback
        window.lastCbcTracks = data.tracks;

        tbody.innerHTML = data.tracks.map((t, idx) => {
            const isDownloaded = t.download_status === 'Downloaded' || t.has_local_file;
            const playAction = `playCbcTrackFromList(${idx})`;
            const statusHtml = isDownloaded
                ? `<span class="status-tag status-both" style="font-size: 0.72rem; cursor: pointer;" onclick="${playAction}" title="Click to play offline MP3 directly">✓ Offline MP3</span>`
                : `<span style="font-size: 0.72rem; color: var(--text-muted); cursor: pointer;" ${callAttrs('cartAddCbcRow', [idx])} title="Not downloaded yet — click to add to the Download Cart">☁️ Not downloaded</span>`;
            const dlErr = (!isDownloaded && (t.download_status === 'Failed' || (typeof downloadErrorFlag === 'function' && downloadErrorFlag(t.artist, t.song_title))))
                ? ((typeof downloadErrorFlag === 'function' && downloadErrorFlag(t.artist, t.song_title)) || '<span class="status-tag status-hdd dl-error-flag" title="The last download attempt failed">⚠ DL error</span>')
                : '';

            const maplBadge = t.is_cancon ? `<span class="status-tag" style="background: rgba(239, 68, 68, 0.2); border: 1px solid #ef4444; color: #f87171; font-size: 0.68rem; margin-left: 0.35rem;" title="Canadian Content (MAPL Certified)">🍁 MAPL</span>` : '';
            const seasonIcon = t.season === 'Winter' ? '❄️' : (t.season === 'Spring' ? '🌱' : (t.season === 'Summer' ? '☀️' : (t.season === 'Fall' ? '🍁' : '📅')));

            return `
                <tr>
                    <td>
                        <img src="${t.cover_url}" style="width: 38px; height: 38px; border-radius: 4px; object-fit: cover; background: #0c0d12; border: 1px solid rgba(255,255,255,0.08); cursor: pointer;" loading="lazy" alt="Art" data-fallback="${escapeHtml('/api/cover?artist=' + encodeURIComponent(t.artist || '') + '&title=' + encodeURIComponent(t.song_title || '') + '&album=' + encodeURIComponent(t.album || ''))}" onerror="this.onerror=null; this.src=this.dataset.fallback;" onclick="${isDownloaded ? playAction : `cartAddCbcRow(${idx})`}" title="Click to play track">
                    </td>
                    <td>
                        <span class="status-tag" style="background: ${t.show_color}25; border: 1px solid ${t.show_color}80; color: ${t.show_color}; font-size: 0.74rem; display: inline-flex; align-items: center; gap: 0.35rem; font-weight: 700; cursor: pointer;" ${callAttrs('selectCbcShow', [t.show_name || ''])} title="Filter to CRATE: ${escapeHtml(t.show_name)}">
                            📦 CRATE: ${escapeHtml(t.show_name)}
                        </span>
                    </td>
                    <td style="font-family: var(--font-mono); font-size: 0.75rem; color: var(--text-secondary);">
                        <div>${seasonIcon} ${escapeHtml(t.play_date)}</div>
                        <div style="color: var(--text-muted); font-size: 0.7rem;">${escapeHtml(t.hour_played || '')} ${t.season ? '• ' + t.season : ''}</div>
                    </td>
                    <td>
                        <div style="display: flex; align-items: center; gap: 0.4rem;">
                            <strong style="color: #f8fafc; font-size: 0.9rem; cursor: pointer; text-decoration: underline; text-decoration-color: rgba(6, 182, 212, 0.4); transition: color 0.15s;" 
                                    onmouseover="this.style.color='#38bdf8'" 
                                    onmouseout="this.style.color='#f8fafc'" 
                                    ${callAttrs('openTrackCard', [t.id])} 
                                    title="Click to open Track Card with full broadcast metadata">
                                ${escapeHtml(t.song_title)}
                            </strong>
                            ${maplBadge}
                        </div>
                    </td>
                    <td>
                        <div style="color: #38bdf8; font-size: 0.86rem; font-weight: 600; cursor: pointer; text-decoration: underline; text-decoration-color: rgba(56, 189, 248, 0.4); transition: color 0.15s;" 
                             onmouseover="this.style.color='#7dd3fc'" 
                             onmouseout="this.style.color='#38bdf8'" 
                             data-a="${escapeHtml(t.artist)}" onclick="openArtistCard(this.dataset.a, () => filterCbcByArtist(this.dataset.a))" 
                             title="Click to filter CBC tracks by artist: ${escapeHtml(t.artist)}">
                            ${escapeHtml(t.artist)}
                        </div>
                        ${t.composers ? `<div style="font-size: 0.7rem; color: var(--text-muted); overflow: hidden; text-overflow: ellipsis; max-width: 250px;">Comp: ${escapeHtml(t.composers)}</div>` : ''}
                    </td>
                    <td style="color: var(--text-muted); font-size: 0.8rem;">
                        <span style="cursor: pointer; text-decoration: underline; text-decoration-color: rgba(255, 255, 255, 0.2); transition: color 0.15s;" 
                              onmouseover="this.style.color='#f8fafc'" 
                              onmouseout="this.style.color='var(--text-muted)'" 
                              ${callAttrs('filterCbcByAlbum', [(t.album || '') || ''])} 
                              title="Click to filter CBC tracks by album: ${escapeHtml(t.album || '')}">
                            ${escapeHtml(t.album || '-')}
                        </span>
                    </td>
                    <td>
                        ${t.label ? `<div style="font-size:0.78rem; font-weight:600; color:#e2e8f0; max-width:130px; overflow:hidden; text-overflow:ellipsis; white-space:nowrap;" title="${escapeHtml(t.label)}">${escapeHtml(t.label)}</div>` : '<span style="color:var(--text-muted); font-size:0.75rem;">-</span>'}
                        ${t.catalog_no ? `<div style="font-size:0.68rem; color:var(--text-muted); font-family:var(--font-mono); max-width:130px; overflow:hidden; text-overflow:ellipsis; white-space:nowrap;" title="${escapeHtml(t.catalog_no)}">${escapeHtml(t.catalog_no)}</div>` : ''}
                    </td>
                    <td style="font-family: var(--font-mono); font-size: 0.75rem; color: #a1a1aa;">
                        ${escapeHtml(t.duration || '-')}
                    </td>
                    <td>
                        ${statusHtml}${dlErr ? '<div style="margin-top: 3px;">' + dlErr + '</div>' : ''}
                    </td>
                    <td style="text-align: right;">
                        <div style="display: flex; gap: 0.35rem; justify-content: flex-end; align-items: center; flex-wrap: wrap;">
                            ${isDownloaded ? `<button class="btn btn-primary btn-sm" style="font-size: 0.74rem; padding: 0.2rem 0.55rem; background: rgb(244, 144, 44); color: #000; border: none; font-weight: 700; box-shadow: 0 0 8px rgba(244, 144, 44, 0.35);" onclick="${playAction}" title="Play track right now">
                                ▶ Play
                            </button>` : `<button class="btn btn-primary btn-sm" style="font-size: 0.74rem; padding: 0.2rem 0.55rem; background: #f4902c; color: #000; border: none; font-weight: 700;" ${callAttrs('cartAddCbcRow', [idx])} title="Not downloaded yet: add to the Download Cart (Play appears once it is downloaded)">🛒 Add to cart</button>`}
                            ${isDownloaded ? `<button class="btn btn-secondary btn-sm" style="font-size: 0.74rem; padding: 0.2rem 0.5rem; color: #38bdf8; border-color: rgba(56, 189, 248, 0.4); background: rgba(56, 189, 248, 0.08); font-weight: 600;" ${callAttrs('addCbcTrackToQueueFromList', [idx])} title="Add to current player queue without stopping active song">
                                ➕ Add
                            </button>` : ''}
                            <button class="btn btn-secondary btn-sm" style="font-size: 0.74rem; padding: 0.2rem 0.45rem; color: #06b6d4; border-color: rgba(6, 182, 212, 0.4); background: rgba(6, 182, 212, 0.08); font-weight: 600;" ${callAttrs('openTrackCard', [t.id])} title="Open Track Card with full broadcast metadata">
                                🎴 Card
                            </button>
                            ${isDownloaded ? `<button class="btn btn-secondary btn-sm" ${callAttrs('cartAddCbcRow', [idx])} title="Add to Download Cart to replace this file">♻🛒</button>` : ''}
                            ${isDownloaded ? `
                                <button class="btn btn-secondary btn-sm" id="btnDlCbc_${t.id}" style="font-size: 0.74rem; padding: 0.2rem 0.5rem; background: #0c1a14; border-color: #059669; color: #34d399; cursor: pointer;" onclick="${playAction}" title="Track is saved on disk. Click to play offline MP3">
                                    ✓ Saved
                                </button>
                            ` : `
                                <button class="btn btn-secondary btn-sm" id="btnDlCbc_${t.id}" style="font-size: 0.74rem; padding: 0.2rem 0.5rem;" ${callAttrs('downloadCbcTrack', [t.id])} title="Download offline MP3 to library & Google Drive">
                                    ⬇ MP3
                                </button>
                            `}
                            <button class="btn btn-secondary btn-sm" style="font-size: 0.74rem; padding: 0.2rem 0.45rem; color: #fbbf24; border-color: rgba(251, 191, 36, 0.35);" ${callAttrs('addCbcTrackToCrate', [t.id, t.song_title || '', t.artist || '', (t.album || '') || '', t.show_name || ''])} title="Add track to Crate Digging Bin">
                                📦
                            </button>
                            <button class="btn btn-secondary btn-sm" style="font-size: 0.74rem; padding: 0.2rem 0.45rem;" ${callAttrs('breakoutTrackToLyrics', [t.song_title || '', t.artist || '', (t.album || '') || ''])} title="Breakout to Lyrics Prompter Overlay">
                                📝
                            </button>
                        </div>
                    </td>
                </tr>
            `;
        }).join('');

    } catch (err) {
        console.error("Error loading CBC playlog tracks:", err);
        if (tbody) tbody.innerHTML = `<tr><td colspan="10" style="text-align: center; color: var(--accent-red); padding: 1.5rem;">Network error fetching CBC tracks.</td></tr>`;
    }
}

function playCbcTrackFromList(trackIndex) {
    if (!window.lastCbcTracks || !window.lastCbcTracks[trackIndex]) return;
    // queue only songs that have a file (plus the one clicked)
    const list = window.lastCbcTracks.filter((t, i) => i === trackIndex || t.download_status === 'Downloaded' || t.has_local_file);
    trackIndex = list.indexOf(window.lastCbcTracks[trackIndex]);
    const q = list.map(t => ({
        id: t.id,
        title: t.song_title,
        artist: t.artist,
        album: t.album,
        cover_url: t.cover_url,
        stream_url: t.stream_url
    }));
    startPlaybackQueue(q, trackIndex);
}

function addCbcTrackToQueueFromList(trackIndex) {
    if (!window.lastCbcTracks || !window.lastCbcTracks[trackIndex]) return;
    const t = window.lastCbcTracks[trackIndex];
    const tr = {
        id: t.id,
        title: t.song_title,
        artist: t.artist,
        album: t.album,
        cover_url: t.cover_url,
        stream_url: t.stream_url
    };
    initFooterAudioPlayer();
    const aud = getActiveDeckAudio();
    if (!playbackQueue || playbackQueue.length === 0 || !aud || !aud.src) {
        startPlaybackQueue([tr], 0);
        showShelfToast(`▶ Playing: ${tr.title}`);
    } else {
        playbackQueue.push(tr);
        renderRackDiscsQueue();
        showShelfToast(`➕ Added to Player Queue (#${playbackQueue.length}): ${tr.title}`);
    }
}

function filterCbcByArtist(artist) {
    if (!artist) return;
    const searchInput = document.getElementById('cbcFilterSearch');
    if (searchInput) {
        searchInput.value = artist;
        applyCbcFilters();
        showToast(`Filtered CBC playlogs by artist: ${artist}`);
    }
}

function filterCbcByAlbum(album) {
    if (!album || album === '-') return;
    const searchInput = document.getElementById('cbcFilterSearch');
    if (searchInput) {
        searchInput.value = album;
        applyCbcFilters();
        showToast(`Filtered CBC playlogs by album: ${album}`);
    }
}

async function addCbcTrackToCrate(playlogId, title, artist, album, showName) {
    try {
        await fetch('/api/player/rate', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                title: title,
                artist: artist,
                rating: 1
            })
        });
        await loadThumbsUpBinCount();
        showToast(`📦 Added "${title}" to Thumbs Up Crate!`);
    } catch (e) {
        console.warn('Error adding track to crate:', e);
        showToast(`📦 Saved "${title}" to Crate`);
    }
}

function playCbcTrack(playlogId, title, artist, streamUrl) {
    const coverUrl = `/api/cover?artist=${encodeURIComponent(artist)}&album=`;
    playAudioTrack(streamUrl, title, artist, coverUrl);
    showToast(`🎵 Streaming CBC playlog: ${artist} - ${title}`);
}

async function downloadCbcTrack(playlogId) {
    const btn = document.getElementById(`btnDlCbc_${playlogId}`);
    if (btn) {
        btn.disabled = true;
        btn.innerHTML = '⏳ Downloading...';
    }
    try {
        const res = await fetch('/api/cbc_playlogs/download_track', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ track_id: playlogId })
        });
        const data = await res.json();
        if (data.success) {
            if (btn) {
                btn.innerHTML = '✓ Saved';
                btn.style.color = '#10b981';
                btn.disabled = true;
            }
            showToast(`✅ Successfully downloaded high quality MP3 to /Music/CBC Playlogs!`);
            loadCbcPlaylogsSummary();
        } else {
            if (btn) {
                btn.disabled = false;
                btn.innerHTML = '⬇ Retry';
            }
            toast(`Download failed: ${data.error || 'Unknown error'}`, { type: 'error' });
        }
    } catch (err) {
        console.error("Error downloading CBC track:", err);
        if (btn) {
            btn.disabled = false;
            btn.innerHTML = '⬇ Retry';
        }
    }
}

function selectCbcStationShow(station, showName) {
    if (typeof activePlaylogsStation === 'undefined' || activePlaylogsStation !== station) setPlaylogsStation(station);
    const filter = document.getElementById('cbcFilterShow');
    if (filter) filter.value = showName;
    document.querySelectorAll('.cbc-show-node').forEach(n => n.classList.toggle('active', n.dataset.st === station && n.dataset.show === showName));
    applyCbcFilters();
}

function selectCbcShow(showName) {
    const filter = document.getElementById('cbcFilterShow');
    if (filter) filter.value = showName;
    applyCbcFilters();
}

function applyCbcFilters() {
    loadCbcPlaylogTracks(1);
}

function resetCbcFilters() {
    const show = document.getElementById('cbcFilterShow');
    if (show) show.value = 'all';
    const status = document.getElementById('cbcFilterStatus');
    if (status) status.value = 'all';
    const search = document.getElementById('cbcFilterSearch');
    if (search) search.value = '';
    applyCbcFilters();
}

function debounceCbcSearch() {
    clearTimeout(cbcDebounceTimer);
    cbcDebounceTimer = setTimeout(() => {
        applyCbcFilters();
    }, 350);
}

// Rows per page (remembered); "All" asks for up to 5,000 at once
function cbcPageSize() {
    const el = document.getElementById('cbcFilterPageSize');
    return parseInt(el ? el.value : '', 10) || 50;
}
function setCbcPageSize(v) {
    try { localStorage.setItem('cbcPageSize', v); } catch (e) {}
    loadCbcPlaylogTracks(1);
}
document.addEventListener('DOMContentLoaded', () => {
    let v = null;
    try { v = localStorage.getItem('cbcPageSize'); } catch (e) {}
    const el = document.getElementById('cbcFilterPageSize');
    if (el && v) el.value = v;
});

function changeCbcPage(delta) {
    const target = cbcCurrentPage + delta;
    if (target >= 1) loadCbcPlaylogTracks(target);
}

async function triggerCbcImport() {
    const btn = document.getElementById('btnCbcImport');
    if (btn) btn.disabled = true;
    try {
        const res = await fetch('/api/cbc_playlogs/import', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ csv_path: '/home/anthony/GoogleDrive/combined_playlogs.csv' })
        });
        const data = await res.json();
        showToast(`🚀 Started high-speed import of CBC Playlog Archive from Google Drive!`);
        if (!cbcBatchPollTimer) cbcBatchPollTimer = setInterval(pollCbcImportStatus, 2000);
    } catch (err) {
        console.error("Error triggering CBC import:", err);
        if (btn) btn.disabled = false;
    }
}

async function pollCbcImportStatus() {
    try {
        const res = await fetch('/api/cbc_playlogs/import_status');
        const st = await res.json();
        const banner = document.getElementById('cbcBatchProgressBanner');
        const pill = document.getElementById('cbcBatchPill');
        const text = document.getElementById('cbcBatchProgressText');
        const counts = document.getElementById('cbcBatchCountsText');
        const bar = document.getElementById('cbcBatchProgressBar');

        if (st.running) {
            if (banner) banner.style.display = 'block';
            if (pill) pill.textContent = '● IMPORTING PLAYLOG CSV';
            if (text) text.textContent = `Importing ${st.current_file || 'CSV'}... (${Number(st.inserted_count || 0).toLocaleString()} rows saved)`;
            if (counts) counts.textContent = `${Number(st.processed_rows || 0).toLocaleString()} processed`;
        } else {
            clearInterval(cbcBatchPollTimer);
            cbcBatchPollTimer = null;
            const btn = document.getElementById('btnCbcImport');
            if (btn) btn.disabled = false;
            if (banner) {
                setTimeout(() => { banner.style.display = 'none'; }, 4000);
            }
            loadCbcPlaylogsSummary();
            loadCbcPlaylogTracks(cbcCurrentPage);
            showToast(`✅ Finished CBC Playlog Archive Import! ${Number(st.inserted_count || 0).toLocaleString()} tracks in library.`);
        }
    } catch (err) {
        console.error("Error polling CBC import status:", err);
    }
}

async function triggerCbcRipLive() {
    const show = document.getElementById('cbcFilterShow') ? document.getElementById('cbcFilterShow').value : 'Mornings';
    const showName = (show && show !== 'all') ? show : 'Mornings';
    const btn = document.getElementById('btnCbcRipLive');
    if (btn) {
        btn.disabled = true;
        btn.innerHTML = '⏳ Ripping...';
    }
    try {
        const res = await fetch('/api/cbc_playlogs/rip_live', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ show_name: showName })
        });
        const data = await res.json();
        if (data.success) {
            showToast(`✅ Ripped ${data.tracks_ripped || 0} songs for ${showName} from live CBC Listen API!`);
            loadCbcPlaylogsSummary();
            loadCbcPlaylogTracks(1);
        } else {
            toast(`Rip failed: ${data.error || data.message || 'No data'}`, { type: 'error' });
        }
    } catch (err) {
        console.error("Error ripping CBC live:", err);
    } finally {
        if (btn) {
            btn.disabled = false;
            btn.innerHTML = "🔄 Rip Today's Live Playlog";
        }
    }
}

// "Add Filtered Songs to Cart": exactly the rows the current filters show (all pages) go into the cart
async function triggerCbcDownloadShow() {
    const v = id => (document.getElementById(id) || {}).value;
    const body = {
        show: v('cbcFilterShow') || 'all', station: activePlaylogsStation, download_status: v('cbcFilterStatus') || 'all',
        season: v('cbcFilterSeason') || 'all', year: v('cbcFilterYear') || 'all', month: v('cbcFilterMonth') || 'all',
        sort_by: v('cbcFilterSort') || 'date_desc', cancon: cbcFilterCanConOnly ? 'true' : 'false', search: (v('cbcFilterSearch') || '').trim()
    };
    try {
        const d = await (await fetch('/api/cbc_playlogs/add_filtered_to_cart', { method: 'POST', headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(body) })).json();
        if (!d.success) throw new Error(d.error || 'failed');
        showToast(`🛒 ${Number(d.visible).toLocaleString()} filtered plays → ${d.added.toLocaleString()} songs in the Download Cart (repeat plays of the same song are folded into one row)`);
        if (typeof loadDownloadCart === 'function') loadDownloadCart();
    } catch (err) {
        showToast('Could not add the filtered songs to the cart: ' + err.message);
    }
}

async function pollCbcDownloadStatus() {
    try {
        const res = await fetch('/api/cbc_playlogs/download_status');
        const st = await res.json();
        const banner = document.getElementById('cbcBatchProgressBanner');
        const text = document.getElementById('cbcBatchProgressText');
        const counts = document.getElementById('cbcBatchCountsText');
        const bar = document.getElementById('cbcBatchProgressBar');

        if (st.running) {
            if (banner) banner.style.display = 'block';
            if (text) text.innerHTML = `${escapeHtml(st.current_track || 'waiting in Download Cart…')} <a class="pill-link" style="color:#38bdf8; cursor:pointer; font-size:0.78rem; margin-left:0.4rem;" onclick="switchTab('download_cart')">Open cart →</a>`;
            if (counts) counts.textContent = `${st.downloaded_count || 0} / ${st.total_count || 0}`;
            if (bar && st.total_count) bar.style.width = `${Math.round(((st.downloaded_count + st.failed_count) / st.total_count) * 100)}%`;
        } else {
            clearInterval(cbcBatchPollTimer);
            cbcBatchPollTimer = null;
            if (banner) setTimeout(() => { banner.style.display = 'none'; }, 4000);
            loadCbcPlaylogsSummary();
            loadCbcPlaylogTracks(cbcCurrentPage);
            showToast(`✅ Batch show download finished: ${st.downloaded_count || 0} songs saved!`);
        }
    } catch (err) {
        console.error("Error polling CBC download status:", err);
    }
}
