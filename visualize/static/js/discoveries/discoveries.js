function toggleDiscoveriesSub(sub) {
    activeDiscoveriesSub = sub;
    document.getElementById('subViewFound').style.display = (sub === 'found') ? 'block' : 'none';
    document.getElementById('subViewSidecars').style.display = (sub === 'sidecars') ? 'block' : 'none';
    document.getElementById('subViewAlbums').style.display = (sub === 'albums') ? 'block' : 'none';
    
    document.getElementById('btnSubFound').className = (sub === 'found') ? 'btn btn-primary btn-sm' : 'btn btn-secondary btn-sm';
    document.getElementById('btnSubSidecars').className = (sub === 'sidecars') ? 'btn btn-primary btn-sm' : 'btn btn-secondary btn-sm';
    document.getElementById('btnSubAlbums').className = (sub === 'albums') ? 'btn btn-primary btn-sm' : 'btn btn-secondary btn-sm';

    if (sub === 'found') loadDiscoveriesData();
    else if (sub === 'sidecars') loadSidecarsData();
    else if (sub === 'albums') loadAlbumsData();
}

// Discoveries tab (F-04 / F-09): loaders do nothing while the tab is hidden (switchTab calls them when it opens),
// and skip the DOM rebuild when the payload didn't change. The sidebar badge comes from App.status 'discoveries'.
const discSection = () => document.getElementById('discoveriesSection');
const discHidden = () => { const s = discSection(); return !s || s.offsetParent === null; };
const discSig = {};
function discUnchanged(key, sig) { if (discSig[key] === sig) return true; discSig[key] = sig; return false; }

App.status.on('discoveries', d => {
    const badge = document.getElementById('countFoundBadge');
    if (badge && d) badge.textContent = (d.total || 0).toLocaleString();
});

async function loadAlbumsData() {
    if (discHidden()) return 'unchanged';
    const search = document.getElementById('albumSearchInput') ? document.getElementById('albumSearchInput').value : '';
    try {
        const res = await fetch(`/api/albums?search=${encodeURIComponent(search)}`);
        const text = await res.text();
        if (discUnchanged('albums', search + '\u0000' + text)) return 'unchanged';
        const data = JSON.parse(text);
        const items = data.items || [];
        const total = data.total_albums || 0;

        const tabCount = document.getElementById('tabCountAlbums');
        if (tabCount) tabCount.textContent = total.toLocaleString();

        const tbody = document.getElementById('albumTableBody');
        if (!tbody) return;

        if (items.length === 0) {
            tbody.innerHTML = '<tr><td colspan="7" style="text-align: center; color: var(--text-muted); padding: 1.5rem;">No album sidecars found matching query.</td></tr>';
            return;
        }

        tbody.innerHTML = items.map(alb => `
            <tr>
                <td>
                    <strong style="color: var(--accent-blue); font-size: 0.85rem;">${escapeHtml(alb.album_name)}</strong>
                    <div style="font-size: 0.75rem; color: var(--text-secondary);">${escapeHtml(alb.artist)}</div>
                </td>
                <td>
                    <div class="path-preview" title="${escapeHtml(alb.rel_path)}">${escapeHtml(alb.rel_path)}</div>
                </td>
                <td style="font-family: var(--font-mono); font-weight: 600;">${alb.total_tracks} tracks</td>
                <td style="font-family: var(--font-mono);">${alb.total_duration}</td>
                <td style="font-family: var(--font-mono);">${alb.total_size_mb} MB</td>
                <td style="font-family: var(--font-mono); color: var(--accent-purple);">${escapeHtml(alb.release_date || '-')}</td>
                <td>
                    <button class="btn btn-secondary btn-sm" onclick='openSidecarModal("${escapeHtml(alb.path)}")'>
                        View Album JSON
                    </button>
                </td>
            </tr>
        `).join('');
    } catch(e) {}
}

function debounceFoundSearch() {
    clearTimeout(foundSearchTimeout);
    foundSearchTimeout = setTimeout(loadDiscoveriesData, 300);
}

// Found list: the whole list once when the tab opens (or the search changes), then every 30 s only the newest
// 200 — rows newer than the last one shown are added on top; nothing is redrawn when nothing is new.
const discFound = { search: null, maxId: 0, total: -1, count: 0 };
const foundRow = item => `
            <tr>
                <td style="font-family: var(--font-mono); font-size: 0.75rem; color: var(--text-muted);">${escapeHtml(item.analyzed_at || '')}</td>
                <td style="color: var(--text-secondary); font-size: 0.8rem;">
                    ${escapeHtml(item.raw_artist)} - <em>${escapeHtml(item.raw_title)}</em>
                </td>
                <td>
                    <strong style="color: var(--accent-blue);">${escapeHtml(item.canonical_artist)}</strong>
                    <div style="font-weight: 500;">${escapeHtml(item.canonical_title)}</div>
                </td>
                <td><span style="color: #cbd5e1;">${escapeHtml(item.canonical_album || 'Unknown')}</span></td>
                <td style="font-family: var(--font-mono); color: var(--accent-purple);">${escapeHtml(item.release_date || '-')}</td>
                <td>
                    ${(item.genres || []).slice(0, 3).map(g => `<span class="tag-pill">${escapeHtml(g)}</span>`).join('') || '<span style="color: var(--text-muted); font-size: 0.75rem;">-</span>'}
                </td>
                <td>
                    <div style="display: flex; gap: 0.35rem; align-items: center;">
                        ${item.recording_mbid ? `
                            <a href="https://musicbrainz.org/recording/${item.recording_mbid}" target="_blank" class="btn btn-secondary btn-sm" style="font-size: 0.7rem; padding: 0.2rem 0.4rem;">
                                MBID
                            </a>
                        ` : ''}
                        ${item.sidecar_path
                            ? `<a class="status-tag status-both pill-link" title="Open sidecar JSON" data-path="${escapeHtml(item.sidecar_path)}" onclick="openSidecarModal(this.dataset.path)">✓ Sidecar</a>`
                            : `<span class="status-tag pill-off" title="No sidecar file yet">Sidecar</span>`}
                        ${item.lyrics_sidecar_path
                            ? `<a class="status-tag status-both pill-link" title="Show lyrics" data-a="${escapeHtml(item.canonical_artist)}" data-t="${escapeHtml(item.canonical_title)}" data-al="${escapeHtml(item.canonical_album || '')}" onclick="viewLyrics(this.dataset.a, this.dataset.t, this.dataset.al)">✓ Lyrics</a>`
                            : `<span class="status-tag pill-off" title="No lyrics saved yet">Lyrics</span>`}
                    </div>
                </td>
            </tr>
`;
const FOUND_EMPTY = '<tr><td colspan="7" style="text-align: center; color: var(--text-muted);">No discovered matches yet. As the crawler runs, matches appear here in real time.</td></tr>';

async function loadDiscoveriesData(opts) {
    if (discHidden()) return 'unchanged';
    const search = document.getElementById('foundSearchInput') ? document.getElementById('foundSearchInput').value : '';
    const tbody = document.getElementById('foundTableBody');
    if (!tbody) return;
    const full = (opts && opts.full) || search !== discFound.search || !discFound.count;
    try {
        const res = await fetch(`/api/discoveries?search=${encodeURIComponent(search)}&limit=${full ? -1 : 200}`);
        const data = await res.json();
        if (search !== ((document.getElementById('foundSearchInput') || {}).value || '')) return;   // a newer search is on its way
        const items = data.items || [];
        const total = data.total_found || 0;

        const badge = document.getElementById('countFoundBadge');
        if (badge) badge.textContent = total.toLocaleString();
        const tabCount = document.getElementById('tabCountFound');
        if (tabCount) tabCount.textContent = total.toLocaleString();

        if (full) {
            discFound.search = search;
            discFound.count = items.length;
            discFound.maxId = items.reduce((m, it) => Math.max(m, it.id || 0), 0);
            discFound.total = total;
            tbody.innerHTML = items.map(foundRow).join('') || FOUND_EMPTY;
            return 'changed';
        }
        const fresh = items.filter(it => (it.id || 0) > discFound.maxId);
        if (!fresh.length && total === discFound.total) return 'unchanged';
        if (fresh.length >= items.length && items.length >= 200) {     // more than one page arrived: reload it all
            discFound.count = 0;
            return loadDiscoveriesData();
        }
        discFound.total = total;
        if (fresh.length) {
            if (!discFound.count) tbody.innerHTML = '';
            discFound.count += fresh.length;
            discFound.maxId = fresh.reduce((m, it) => Math.max(m, it.id || 0), discFound.maxId);
            tbody.insertAdjacentHTML('afterbegin', fresh.map(foundRow).join(''));
        }
        return 'changed';
    } catch(e) {}
}

async function loadSidecarsData() {
    if (discHidden()) return 'unchanged';
    const search = document.getElementById('sidecarSearchInput') ? document.getElementById('sidecarSearchInput').value : '';
    try {
        const res = await fetch(`/api/sidecars?search=${encodeURIComponent(search)}`);
        const text = await res.text();
        if (discUnchanged('sidecars', search + '\u0000' + text)) return 'unchanged';
        const data = JSON.parse(text);
        const items = data.items || [];
        
        const tabCount = document.getElementById('tabCountSidecars');
        if (tabCount) tabCount.textContent = (data.total_sidecars || 0).toLocaleString();
        const lyricsCount = document.getElementById('tabCountLyricsSidecars');
        if (lyricsCount) lyricsCount.textContent = `[${(data.total_lyrics_sidecars || 0).toLocaleString()} .lyrics.json]`;

        const tbody = document.getElementById('sidecarTableBody');
        if (!tbody) return;

        tbody.innerHTML = items.map(sc => `
            <tr>
                <td>
                    <strong style="color: var(--accent-purple); font-family: var(--font-mono); font-size: 0.75rem;">${escapeHtml(sc.filename)}</strong>
                    <div class="path-preview" title="${escapeHtml(sc.rel_path)}">${escapeHtml(sc.rel_path)}</div>
                </td>
                <td>
                    ${sc.has_lyrics_sidecar ? `
                        <div>
                            <a class="status-tag pill-link status-both" style="font-size: 0.65rem;" title="Open sidecar JSON" data-path="${escapeHtml(sc.path)}" onclick="openSidecarModal(this.dataset.path)">✓ Sidecar</a>
                            ${sc.lyrics_found
                                ? `<a class="status-tag pill-link ${sc.lyrics_format === 'synced_lrc' ? 'status-both' : 'status-gdrive'}" style="font-size: 0.65rem;" title="Open lyrics" data-path="${escapeHtml(sc.lyrics_sidecar_path)}" onclick="openSidecarModal(this.dataset.path)">${sc.lyrics_format === 'synced_lrc' ? '✓ Synced LRC' : '✓ Lyrics'}</a>`
                                : `<span class="status-tag pill-off" style="font-size: 0.65rem;">No Lyrics</span>`}
                            <div style="font-size: 0.7rem; color: var(--text-muted); font-family: var(--font-mono); margin-top: 0.2rem;">
                                ${escapeHtml(sc.filename.replace(/\.json$/, '.lyrics.json'))}
                            </div>
                        </div>
                    ` : '<span style="color: var(--text-muted); font-size: 0.75rem;">Pending</span>'}
                </td>
                <td>
                    <strong>${escapeHtml(sc.title || sc.audio_file)}</strong>
                    <div style="font-size: 0.75rem; color: var(--text-secondary);">${escapeHtml(sc.artist || 'Unknown')}</div>
                </td>
                <td style="color: var(--text-secondary);">${escapeHtml(sc.album || 'Unknown')}</td>
                <td style="font-family: var(--font-mono); font-size: 0.75rem;">${sc.duration} • ${sc.bitrate ? sc.bitrate + ' kbps' : '-'}</td>
                <td style="font-family: var(--font-mono);">${sc.size_mb} MB</td>
                <td>
                    <div style="display: flex; gap: 0.35rem; flex-wrap: wrap;">
                        <button class="btn btn-secondary btn-sm" style="font-size: 0.7rem; padding: 0.2rem 0.4rem;" onclick='openSidecarModal("${escapeHtml(sc.path)}")'>
                            JSON
                        </button>
                        ${sc.has_lyrics_sidecar ? `
                            <button class="btn btn-secondary btn-sm" style="font-size: 0.7rem; padding: 0.2rem 0.4rem; color: var(--accent-green);" onclick='openSidecarModal("${escapeHtml(sc.lyrics_sidecar_path)}")' title="Inspect .lyrics.json">
                                Lyrics JSON
                            </button>
                        ` : ''}
                        <button class="btn btn-secondary btn-sm" style="font-size: 0.7rem; padding: 0.2rem 0.4rem;" onclick='viewLyrics("${escapeHtml(sc.artist || '')}", "${escapeHtml(sc.title || '')}", "${escapeHtml(sc.album || '')}")' title="View Lyrics">
                            &sung; Lyrics
                        </button>
                    </div>
                </td>
            </tr>
        `).join('') || '<tr><td colspan="7" style="text-align: center; color: var(--text-muted);">No sidecars found matching query.</td></tr>';
    } catch(e) {}
}

async function openSidecarModal(path) {
    try {
        const res = await fetch(`/api/sidecar/content?path=${encodeURIComponent(path)}`);
        const data = await res.json();
        document.getElementById('sidecarModalTitle').textContent = path.split('/').pop();
        document.getElementById('sidecarModalSub').textContent = path;
        document.getElementById('sidecarJsonContent').textContent = JSON.stringify(data, null, 2);
        document.getElementById('sidecarModal').style.display = 'flex';
    } catch(e) {
        alert('Could not load sidecar JSON');
    }
}

function closeSidecarModal() {
    document.getElementById('sidecarModal').style.display = 'none';
}

let workerRunning = false;
