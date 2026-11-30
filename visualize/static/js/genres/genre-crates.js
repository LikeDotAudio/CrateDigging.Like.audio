// =====================================================================
// Auto-Generated Genre Cloud & Local Playlists JavaScript Controller
// =====================================================================
let genrePlaylistsCache = [];
let genreTracksCache = {};
let activeGenreId = null;
let activeGenreName = '';
let genrePollTimer = null;

// one shared map: visualize/static/js/core/genre-icons.js
function getGenreIcon(name) {
    return App.genreIcon(name);
}

function formatDurationMMSS(sec) { return fmtTime(sec); } // core/ui.js

async function loadGenrePlaylistsData() {
    try {
        const res = await fetch('/api/genre_playlists');
        const data = await res.json();
        const playlists = data.playlists || [];
        genrePlaylistsCache = playlists;

        // Update summary metrics
        let totalTracks = 0;
        let totalLocal = 0;
        let totalCloud = 0;
        playlists.forEach(p => {
            totalTracks += (p.total_tracks || 0);
            totalLocal += (p.local_tracks_count || 0);
            totalCloud += (p.cloud_tracks_count || 0);
        });

        const badge = document.getElementById('countGenrePlaylistsBadge');
        if (badge) badge.textContent = playlists.length;
        const headerCount = document.getElementById('genrePlaylistsCountBadge');
        if (headerCount) headerCount.textContent = `${playlists.length} Crates`;

        const mCrates = document.getElementById('genreMetricCrates');
        if (mCrates) mCrates.textContent = playlists.length;
        const mTotal = document.getElementById('genreMetricTotalTracks');
        if (mTotal) mTotal.textContent = totalTracks.toLocaleString();
        const mLocal = document.getElementById('genreMetricLocalTracks');
        if (mLocal) mLocal.textContent = totalLocal.toLocaleString();
        const mCloud = document.getElementById('genreMetricCloudTracks');
        if (mCloud) mCloud.textContent = totalCloud.toLocaleString();

        renderGenreCrates(playlists);

        // Check status if background generation running
        if (data.status && data.status.running) {
            showGenreGenerationBanner(data.status);
            if (!genrePollTimer) genrePollTimer = setInterval(pollGenreGenerationStatus, 2000);
        }
    } catch (err) {
        console.error("Error loading genre playlists:", err);
        const grid = document.getElementById('genreCratesGrid');
        if (grid) grid.innerHTML = `<div style="grid-column: 1 / -1; color: var(--accent-red); padding: 2rem; text-align: center;">Error loading genre playlists: ${escapeHtml(err.message)}</div>`;
    }
}

function renderGenreCrates(playlists) {
    const grid = document.getElementById('genreCratesGrid');
    if (!grid) return;

    if (!playlists || playlists.length === 0) {
        grid.innerHTML = `<div style="grid-column: 1 / -1; text-align: center; color: var(--text-muted); padding: 3rem;">No genre crates generated yet. Click "⚡ Generate All Genre Playlists" above!</div>`;
        return;
    }

    const filterCount = document.getElementById('genreCratesFilterCount');
    if (filterCount) filterCount.textContent = `Showing ${playlists.length} crates`;

    grid.innerHTML = playlists.map(p => {
        const icon = getGenreIcon(p.genre_name);
        const covers = (p.sample_cover_urls || []).filter(c => !!c);
        const artists = (p.sample_artists || []).slice(0, 5);

        // Build collage HTML
        let collageHtml = '';
        if (covers.length > 0) {
            const imgElements = covers.slice(0, 4).map(c => `
                <div style="flex: 1 1 45%; min-width: 60px; height: 75px; overflow: hidden; border-radius: 4px; border: 1px solid rgba(255,255,255,0.1); background: #0b1120;">
                    <img src="${escapeHtml(c)}" loading="lazy" style="width: 100%; height: 100%; object-fit: cover;" onerror="this.style.display='none'">
                </div>
            `).join('');
            collageHtml = `
                <div style="display: flex; flex-wrap: wrap; gap: 6px; margin: 0.75rem 0; height: 80px; overflow: hidden;">
                    ${imgElements}
                </div>
            `;
        } else {
            collageHtml = `
                <div style="height: 75px; margin: 0.75rem 0; border-radius: 6px; background: linear-gradient(135deg, rgba(30,41,59,0.8), rgba(15,23,42,0.9)); display: flex; align-items: center; justify-content: center; border: 1px dashed rgba(255,255,255,0.15);">
                    <span style="font-size: 2.2rem; opacity: 0.6;">${icon}</span>
                </div>
            `;
        }

        // Sample artists pills
        const artistsHtml = artists.length > 0 
            ? artists.map(a => `<span class="status-tag" style="background: rgba(255,255,255,0.06); font-size: 0.7rem; color: #cbd5e1; margin: 2px; padding: 0.15rem 0.45rem; border-radius: 4px;" title="${escapeHtml(a)}">${escapeHtml(a)}</span>`).join('')
            : '<span style="font-size: 0.72rem; color: var(--text-muted);">Various Artists</span>';

        return `
            <div class="mb-panel" style="margin-bottom: 0; display: flex; flex-direction: column; justify-content: space-between; border-color: rgba(56,189,248,0.2); transition: transform 0.15s ease, border-color 0.15s ease;" onmouseenter="this.style.borderColor='#38bdf8'; this.style.transform='translateY(-2px)';" onmouseleave="this.style.borderColor='rgba(56,189,248,0.2)'; this.style.transform='none';">
                <div>
                    <div style="display: flex; justify-content: space-between; align-items: flex-start; gap: 0.5rem;">
                        <div style="display: flex; align-items: center; gap: 0.5rem;">
                            <span style="font-size: 1.4rem;">${icon}</span>
                            <div>
                                <h3 style="font-size: 1.05rem; font-weight: 700; color: #f8fafc; margin: 0;">${escapeHtml(p.genre_name)}</h3>
                                <div style="font-size: 0.72rem; color: var(--text-muted); font-family: var(--font-mono);">${escapeHtml(p.id)}</div>
                            </div>
                        </div>
                        <span class="badge-count" style="font-size: 0.75rem; padding: 0.2rem 0.5rem; background: rgba(56,189,248,0.15); color: #38bdf8; border: 1px solid rgba(56,189,248,0.3); border-radius: 12px; font-weight: 600; white-space: nowrap;">
                            ${(p.total_tracks || 0).toLocaleString()} tracks
                        </span>
                    </div>

                    ${collageHtml}

                    <div style="display: flex; justify-content: space-between; font-size: 0.72rem; margin-bottom: 0.6rem; padding: 0.35rem 0.5rem; background: rgba(15,23,42,0.5); border-radius: 4px; border: 1px solid var(--border-color);">
                        <span style="color: #60a5fa; font-weight: 500;">💻 ${(p.local_tracks_count || 0).toLocaleString()} Local</span>
                        <span style="color: #c084fc; font-weight: 500;">☁️ ${(p.cloud_tracks_count || 0).toLocaleString()} Cloud</span>
                    </div>

                    <div style="margin-bottom: 0.85rem;">
                        <div style="font-size: 0.7rem; color: var(--text-muted); text-transform: uppercase; margin-bottom: 0.25rem;">Key Artists:</div>
                        <div style="display: flex; flex-wrap: wrap; gap: 2px;">
                            ${artistsHtml}
                        </div>
                    </div>
                </div>

                <div style="display: flex; flex-direction: column; gap: 0.45rem; border-top: 1px solid var(--border-color); padding-top: 0.75rem; margin-top: auto;">
                    <div style="display: flex; gap: 0.5rem;">
                        <button class="btn btn-primary btn-sm" style="flex: 1; font-weight: 600; font-size: 0.78rem; display: inline-flex; align-items: center; justify-content: center; gap: 0.35rem;" ${callAttrs('openGenreTracksModal', [p.id || '', p.genre_name || ''])}>
                            ▶️ Play / View
                        </button>
                        <a class="btn btn-secondary btn-sm" href="/api/genre_playlists/${encodeURIComponent(p.id)}/download_m3u" download style="font-size: 0.78rem; display: inline-flex; align-items: center; gap: 0.25rem;" title="Download M3U Playlist file">
                            📥 M3U
                        </a>
                    </div>
                    ${p.youtube_playlist_id ? `
                        <a class="btn btn-sm" href="https://music.youtube.com/playlist?list=${escapeHtml(p.youtube_playlist_id)}" target="_blank" style="background: rgba(239, 68, 68, 0.15); border: 1px solid rgba(239, 68, 68, 0.4); color: #fca5a5; font-size: 0.74rem; font-weight: 600; display: inline-flex; align-items: center; justify-content: center; gap: 0.35rem; padding: 0.25rem 0.5rem; text-decoration: none;" title="Open synced CRATE.${escapeHtml(p.genre_name)} in YouTube Music">
                            <span>☁️ YouTube (CRATE.${escapeHtml(p.genre_name)}) ↗</span>
                        </a>
                    ` : `
                        <button class="btn btn-sm" ${callAttrs('pushSingleCrateToYouTube', [p.id || '', p.genre_name || '', '$this'])} style="background: rgba(239, 68, 68, 0.1); border: 1px solid rgba(239, 68, 68, 0.3); color: #f87171; font-size: 0.74rem; font-weight: 600; display: inline-flex; align-items: center; justify-content: center; gap: 0.35rem; padding: 0.25rem 0.5rem; cursor: pointer;" title="Push this crate to Google / YouTube Music with CRATE.<PLAYLISTNAME>">
                            <span>🚀 Push to YouTube (CRATE.${escapeHtml(p.genre_name)})</span>
                        </button>
                    `}
                </div>
            </div>
        `;
    }).join('');
}

let ytPushPollTimer = null;

async function pushSingleCrateToYouTube(crateId, genreName, btnEl) {
    if (btnEl) {
        btnEl.disabled = true;
        btnEl.innerHTML = `<span>⏳ Pushing CRATE.${escapeHtml(genreName)}...</span>`;
    }
    try {
        const res = await fetch('/api/youtube/push_crate', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ crate_id: crateId, custom_name: `CRATE.${genreName}`, max_tracks: 100 })
        });
        const data = await res.json();
        if (data.success) {
            showToast(`✅ Synced ${data.playlist_title} to YouTube with ${data.tracks_synced} tracks!`);
            if (btnEl) {
                btnEl.outerHTML = `
                    <a class="btn btn-sm" href="${escapeHtml(data.music_url)}" target="_blank" style="background: rgba(239, 68, 68, 0.15); border: 1px solid rgba(239, 68, 68, 0.4); color: #fca5a5; font-size: 0.74rem; font-weight: 600; display: inline-flex; align-items: center; justify-content: center; gap: 0.35rem; padding: 0.25rem 0.5rem; text-decoration: none;" title="Open in YouTube Music">
                        <span>☁️ YouTube (${escapeHtml(data.playlist_title)}) ↗</span>
                    </a>
                `;
            }
            loadGenrePlaylistsData();
        } else {
            toast(`Failed to push to YouTube: ${data.error || 'Unknown error'}`, { type: 'error' });
            if (btnEl) {
                btnEl.disabled = false;
                btnEl.innerHTML = `<span>🚀 Push to YouTube (CRATE.${escapeHtml(genreName)})</span>`;
            }
        }
    } catch (err) {
        console.error("Error pushing crate to YouTube:", err);
        toast(`Error pushing crate to YouTube: ${err.message}`, { type: 'error' });
        if (btnEl) {
            btnEl.disabled = false;
            btnEl.innerHTML = `<span>🚀 Push to YouTube (CRATE.${escapeHtml(genreName)})</span>`;
        }
    }
}

async function pushActiveModalCrateToYouTube() {
    if (!activeGenreId) return;
    const btn = document.getElementById('genreModalPushYouTubeBtn');
    if (btn) {
        btn.disabled = true;
        btn.textContent = '⏳ Pushing to YouTube...';
    }
    try {
        const res = await fetch('/api/youtube/push_crate', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ crate_id: activeGenreId, custom_name: `CRATE.${activeGenreName}`, max_tracks: 100 })
        });
        const data = await res.json();
        if (data.success) {
            showToast(`✅ Pushed ${data.playlist_title} to YouTube (${data.tracks_synced} tracks)!`);
            if (btn) {
                btn.disabled = false;
                btn.textContent = `✓ Synced: ${data.playlist_title}`;
                btn.style.background = '#059669';
            }
            loadGenrePlaylistsData();
        } else {
            toast(`Error: ${data.error || 'Failed to push'}`, { type: 'error' });
            if (btn) {
                btn.disabled = false;
                btn.textContent = '🚀 Push to YouTube (CRATE.*)';
            }
        }
    } catch (err) {
        console.error("Error pushing modal crate to YouTube:", err);
        toast(`Error: ${err.message}`, { type: 'error' });
        if (btn) {
            btn.disabled = false;
            btn.textContent = '🚀 Push to YouTube (CRATE.*)';
        }
    }
}

async function triggerPushAllGenrePlaylistsToYouTube() {
    const btn = document.getElementById('btnPushAllToYouTube');
    if (btn) btn.disabled = true;

    showYouTubePushBanner({
        running: true,
        current_playlist_title: "CRATE.ALL",
        completed_crates: 0,
        total_crates: 16,
        progress_percent: 0.0
    });

    try {
        const res = await fetch('/api/youtube/push_all_crates', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ max_tracks_per_crate: 50, privacy: 'PRIVATE' })
        });
        const data = await res.json();
        if (data.status === 'started' || data.status === 'already_running') {
            if (!ytPushPollTimer) ytPushPollTimer = setInterval(pollYouTubePushStatus, 2000);
        }
    } catch (err) {
        console.error("Error triggering batch YouTube push:", err);
        if (btn) btn.disabled = false;
    }
}

async function pollYouTubePushStatus() {
    try {
        const res = await fetch('/api/youtube/push_status');
        const status = await res.json();
        showYouTubePushBanner(status);

        if (!status.running) {
            clearInterval(ytPushPollTimer);
            ytPushPollTimer = null;
            const btn = document.getElementById('btnPushAllToYouTube');
            if (btn) btn.disabled = false;

            const successful = status.successful_crates ?? (status.synced_playlists ? status.synced_playlists.filter(p => p.success).length : (status.completed_crates || 0));
            const failed = status.failed_crates ?? (status.synced_playlists ? status.synced_playlists.filter(p => p.success === false).length : 0);

            if (successful > 0 && failed === 0) {
                showToast(`✅ Successfully pushed ${successful} crates to Google / YouTube Music with CRATE.* prefix!`);
            } else if (successful > 0 && failed > 0) {
                showToast(`⚠️ YouTube push finished: ${successful} succeeded, ${failed} failed.`);
            } else if (status.error) {
                showToast(`✕ YouTube push failed: ${status.error}`);
            } else {
                showToast(`⚠️ No crates were pushed to YouTube Music. Check session authentication.`);
            }
            loadGenrePlaylistsData();

            setTimeout(() => {
                const banner = document.getElementById('youtubePushStatusBanner');
                if (banner) banner.style.display = 'none';
            }, 7000);
        }
    } catch (err) {
        console.error("Error polling YouTube push status:", err);
    }
}

function showYouTubePushBanner(status) {
    const banner = document.getElementById('youtubePushStatusBanner');
    if (!banner) return;

    // If not running and never started or no crates pushed, keep banner hidden
    if (!status || (!status.running && !status.started_at && !status.last_updated)) {
        banner.style.display = 'none';
        return;
    }

    const pill = document.getElementById('ytPushStatusPill');
    const msg = document.getElementById('ytPushStatusMessage');
    const counts = document.getElementById('ytPushStatusCounts');
    const timeSpan = document.getElementById('ytPushStatusTime');
    const bar = document.getElementById('ytPushProgressBar');

    const successful = status.successful_crates ?? (status.synced_playlists ? status.synced_playlists.filter(p => p.success).length : 0);
    const failed = status.failed_crates ?? (status.synced_playlists ? status.synced_playlists.filter(p => p.success === false).length : 0);
    const total = status.total_crates || 16;
    const completed = status.completed_crates || 0;

    if (status.running) {
        banner.style.display = 'block';
        banner.style.borderColor = 'rgba(244, 144, 44, 0.4)';
        if (pill) {
            pill.style.background = 'rgba(244, 144, 44, 0.2)';
            pill.style.borderColor = '#f4902c';
            pill.style.color = '#f4902c';
            pill.textContent = '● SYNCING TO YOUTUBE';
        }
        if (msg) msg.textContent = `Syncing crate '${status.current_crate || '...'}' to YouTube as ${status.current_playlist_title || 'CRATE.*'}... (${completed}/${total})`;
    } else {
        if (status.error) {
            banner.style.display = 'block';
            banner.style.borderColor = 'rgba(239, 68, 68, 0.5)';
            if (pill) {
                pill.style.background = 'rgba(239, 68, 68, 0.2)';
                pill.style.borderColor = '#ef4444';
                pill.style.color = '#fca5a5';
                pill.textContent = '✕ ERROR';
            }
            if (msg) msg.textContent = `Push failed: ${status.error}`;
        } else if (successful === 0) {
            banner.style.display = 'block';
            banner.style.borderColor = 'rgba(239, 68, 68, 0.5)';
            if (pill) {
                pill.style.background = 'rgba(239, 68, 68, 0.2)';
                pill.style.borderColor = '#ef4444';
                pill.style.color = '#fca5a5';
                pill.textContent = '✕ NO CRATES PUSHED';
            }
            if (msg) msg.textContent = `Push finished but 0 crates were created or updated in YouTube Music. Check session authentication.`;
        } else if (failed > 0) {
            banner.style.display = 'block';
            banner.style.borderColor = 'rgba(245, 158, 11, 0.5)';
            if (pill) {
                pill.style.background = 'rgba(245, 158, 11, 0.2)';
                pill.style.borderColor = '#f59e0b';
                pill.style.color = '#fcd34d';
                pill.textContent = '⚠️ PARTIAL SYNC';
            }
            if (msg) msg.textContent = `Pushed ${successful} of ${total} crates to YouTube Music (${failed} failed).`;
        } else {
            banner.style.display = 'block';
            banner.style.borderColor = 'rgba(16, 185, 129, 0.5)';
            if (pill) {
                pill.style.background = 'rgba(16, 185, 129, 0.2)';
                pill.style.borderColor = '#10b981';
                pill.style.color = '#6ee7b7';
                pill.textContent = '✓ SYNC COMPLETE';
            }
            if (msg) msg.textContent = `Successfully pushed ${successful} crates to Google / YouTube Music with CRATE.* prefix!`;
        }
    }

    if (counts) counts.textContent = `${completed} / ${total} Crates`;
    if (bar) bar.style.width = `${status.progress_percent || 0}%`;
    if (timeSpan && status.last_updated) timeSpan.textContent = status.last_updated;
}

function filterGenreCrates() {
    const query = (document.getElementById('genreCratesSearchInput') ? document.getElementById('genreCratesSearchInput').value : '').toLowerCase().trim();
    if (!query) {
        renderGenreCrates(genrePlaylistsCache);
        return;
    }
    const filtered = genrePlaylistsCache.filter(p => {
        const matchName = (p.genre_name || '').toLowerCase().includes(query);
        const matchArtists = (p.sample_artists || []).some(a => (a || '').toLowerCase().includes(query));
        return matchName || matchArtists;
    });
    renderGenreCrates(filtered);
}

async function triggerGenerateGenrePlaylists() {
    const btn = document.getElementById('btnGenerateGenrePlaylists');
    if (btn) btn.disabled = true;

    showGenreGenerationBanner({ progress_message: "Starting genre scan and playlist auto-creator...", running: true });

    try {
        const res = await fetch('/api/genre_playlists/generate', { method: 'POST' });
        const data = await res.json();
        if (data.status === 'started' || data.status === 'already_running') {
            if (!genrePollTimer) genrePollTimer = setInterval(pollGenreGenerationStatus, 2000);
        }
    } catch (err) {
        console.error("Error triggering genre playlist generation:", err);
        if (btn) btn.disabled = false;
    }
}

async function pollGenreGenerationStatus() {
    try {
        const res = await fetch('/api/genre_playlists/status');
        const status = await res.json();
        showGenreGenerationBanner(status);

        if (!status.running) {
            clearInterval(genrePollTimer);
            genrePollTimer = null;
            const btn = document.getElementById('btnGenerateGenrePlaylists');
            if (btn) btn.disabled = false;

            setTimeout(() => {
                const banner = document.getElementById('genreGenerateStatusBanner');
                if (banner) banner.style.display = 'none';
            }, 4000);

            // Reload genre playlists with fresh data
            loadGenrePlaylistsData();
        }
    } catch (err) {
        console.error("Error polling genre generation status:", err);
    }
}

function showGenreGenerationBanner(status) {
    const banner = document.getElementById('genreGenerateStatusBanner');
    if (!banner) return;
    banner.style.display = 'block';

    const pill = document.getElementById('genreStatusPill');
    const msg = document.getElementById('genreStatusMessage');
    const timeSpan = document.getElementById('genreStatusTime');

    if (status.running) {
        if (pill) {
            pill.className = 'status-tag status-both';
            pill.textContent = '● GENERATING';
        }
        if (msg) msg.textContent = status.progress_message || 'Generating playlists...';
    } else {
        if (pill) {
            pill.className = status.error ? 'status-tag status-hdd' : 'status-tag status-both';
            pill.textContent = status.error ? '✕ ERROR' : '✓ COMPLETE';
        }
        if (msg) msg.textContent = status.progress_message || 'Completed generation.';
    }

    if (timeSpan && status.last_run) {
        timeSpan.textContent = new Date(status.last_run).toLocaleTimeString();
    }
}

let currentGenreModalTracks = [];

async function openGenreTracksModal(genreId, genreName) {
    activeGenreId = genreId;
    activeGenreName = genreName;

    const modal = document.getElementById('genreTracksModal');
    if (!modal) return;
    modal.style.display = 'flex';

    const iconSpan = document.getElementById('genreModalIcon');
    if (iconSpan) iconSpan.textContent = getGenreIcon(genreName);

    const title = document.getElementById('genreModalTitle');
    if (title) title.textContent = `${genreName} Crate Tracks`;

    const subtitle = document.getElementById('genreModalSubtitle');
    if (subtitle) subtitle.textContent = 'Loading tracks...';

    const m3uBtn = document.getElementById('genreModalM3uBtn');
    if (m3uBtn) {
        m3uBtn.href = `/api/genre_playlists/${encodeURIComponent(genreId)}/download_m3u`;
        m3uBtn.setAttribute('download', `${genreId}.m3u`);
    }

    const searchInput = document.getElementById('genreTracksSearchInput');
    if (searchInput) searchInput.value = '';

    const tbody = document.getElementById('genreTracksTableBody');
    if (tbody) tbody.innerHTML = `<tr><td colspan="7" style="text-align: center; color: #38bdf8; padding: 2rem;"><span style="animation: pulse 1.5s infinite; display: inline-block;">⏳</span> Loading tracklist for <b>${escapeHtml(genreName)}</b>...</td></tr>`;

    try {
        if (genreTracksCache[genreId]) {
            currentGenreModalTracks = genreTracksCache[genreId];
            renderGenreTracks(currentGenreModalTracks);
            return;
        }

        const res = await fetch(`/api/genre_playlists/${encodeURIComponent(genreId)}/tracks`);
        const data = await res.json();
        const tracks = data.tracks || [];
        genreTracksCache[genreId] = tracks;
        currentGenreModalTracks = tracks;
        renderGenreTracks(tracks);
    } catch (err) {
        console.error("Error loading genre tracks:", err);
        if (tbody) tbody.innerHTML = `<tr><td colspan="7" style="text-align: center; color: var(--accent-red); padding: 2rem;">Error: ${escapeHtml(err.message)}</td></tr>`;
    }
}

function closeGenreTracksModal() {
    const modal = document.getElementById('genreTracksModal');
    if (modal) modal.style.display = 'none';
}

function renderGenreTracks(tracks) {
    const tbody = document.getElementById('genreTracksTableBody');
    if (!tbody) return;

    const subtitle = document.getElementById('genreModalSubtitle');
    if (subtitle) {
        const localCnt = tracks.filter(t => t.source === 'local').length;
        const cloudCnt = tracks.length - localCnt;
        subtitle.textContent = `${tracks.length.toLocaleString()} tracks (${localCnt.toLocaleString()} local files, ${cloudCnt.toLocaleString()} cloud streams)`;
    }

    const countSpan = document.getElementById('genreTracksMatchCount');
    if (countSpan) countSpan.textContent = `${tracks.length.toLocaleString()} tracks`;

    if (!tracks || tracks.length === 0) {
        tbody.innerHTML = `<tr><td colspan="7" style="text-align: center; color: var(--text-muted); padding: 2rem;">No tracks found in this genre crate.</td></tr>`;
        return;
    }

    // Cap rendering to first 400 tracks for instant DOM speed
    const renderSlice = tracks.slice(0, 400);

    tbody.innerHTML = renderSlice.map(t => {
        const isLocal = (t.source === 'local');
        const streamUrl = t.stream_url || '';
        const title = t.title || 'Untitled Track';
        const artist = t.artist || 'Unknown Artist';
        const album = t.album || '';
        const durStr = formatDurationMMSS(t.duration);
        const coverUrl = t.cover_url || '';

        const artImg = coverUrl 
            ? `<img src="${escapeHtml(coverUrl)}" loading="lazy" style="width: 32px; height: 32px; object-fit: cover; border-radius: 4px; border: 1px solid rgba(255,255,255,0.1);" onerror="this.style.display='none'">`
            : `<span style="font-size: 1.2rem; opacity: 0.6;">🎵</span>`;

        const sourceBadge = isLocal 
            ? `<span class="status-tag status-both" style="font-size: 0.68rem; padding: 0.15rem 0.4rem; white-space: nowrap;">💻 Local</span>`
            : `<span class="status-tag" style="background: rgba(192,132,252,0.15); color: #c084fc; border: 1px solid rgba(192,132,252,0.3); font-size: 0.68rem; padding: 0.15rem 0.4rem; white-space: nowrap;">☁️ Cloud</span>`;

        return `
            <tr style="border-bottom: 1px solid var(--border-color);">
                <td style="text-align: center; padding: 0.45rem;">
                    <button class="btn btn-primary btn-sm" style="padding: 0.2rem 0.45rem; font-size: 0.72rem; border-radius: 50%; width: 28px; height: 28px; display: inline-flex; align-items: center; justify-content: center;" ${callAttrs('playAudioTrack', [streamUrl || '', title || '', artist || '', coverUrl || ''])}>
                        ▶
                    </button>
                </td>
                <td style="text-align: center; padding: 0.45rem;">
                    ${artImg}
                </td>
                <td style="padding: 0.45rem; font-weight: 600; color: #f8fafc; font-size: 0.85rem;" title="${escapeHtml(title)}">
                    ${escapeHtml(title)}
                </td>
                <td style="padding: 0.45rem; color: #38bdf8; font-size: 0.82rem;" title="${escapeHtml(artist)}">
                    ${escapeHtml(artist)}
                </td>
                <td style="padding: 0.45rem; color: var(--text-secondary); font-size: 0.8rem;" title="${escapeHtml(album)}">
                    ${escapeHtml(album)}
                </td>
                <td style="text-align: center; padding: 0.45rem; font-family: var(--font-mono); font-size: 0.78rem; color: var(--text-muted);">
                    ${durStr}
                </td>
                <td style="text-align: center; padding: 0.45rem;">
                    ${sourceBadge}
                </td>
            </tr>
        `;
    }).join('');

    if (tracks.length > 400) {
        tbody.innerHTML += `
            <tr>
                <td colspan="7" style="text-align: center; color: var(--text-muted); padding: 1rem; font-size: 0.82rem; background: rgba(15,23,42,0.6);">
                    Showing top 400 of ${tracks.length.toLocaleString()} tracks. Download the .m3u file above for the complete offline playlist!
                </td>
            </tr>
        `;
    }
}

function filterGenreTracks() {
    const query = (document.getElementById('genreTracksSearchInput') ? document.getElementById('genreTracksSearchInput').value : '').toLowerCase().trim();
    if (!query) {
        renderGenreTracks(currentGenreModalTracks);
        return;
    }
    const filtered = currentGenreModalTracks.filter(t => {
        const title = (t.title || '').toLowerCase();
        const artist = (t.artist || '').toLowerCase();
        const album = (t.album || '').toLowerCase();
        return title.includes(query) || artist.includes(query) || album.includes(query);
    });
    renderGenreTracks(filtered);
}

// Initialize Genre Crates badge on startup
document.addEventListener('DOMContentLoaded', () => {
    fetch('/api/genre_playlists')
        .then(r => r.json())
        .then(data => {
            const badge = document.getElementById('countGenrePlaylistsBadge');
            if (badge && data.total) badge.textContent = data.total;
        })
        .catch(e => console.error("Could not fetch genre playlists count:", e));
});
