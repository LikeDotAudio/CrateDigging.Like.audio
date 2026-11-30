function renderLibraryCounts(c) {
    if (!c) return;
    for (const [k, id] of Object.entries(LIB_BADGES)) {
        const el = document.getElementById(id);
        if (el && c[k] !== undefined) el.textContent = c[k].toLocaleString();
    }
}
// one-shot refresh (after an action); the periodic numbers come from App.status 'counts'
function loadLibraryCounts() {
    return fetch('/api/library/counts').then(r => r.json()).then(renderLibraryCounts).catch(() => {});
}
App.status.on('counts', renderLibraryCounts);

function libDrill(artist, album) {
    if (!LIB_TABS.has(currentTab)) return;
    drill = { artist, album };
    sortCol = ''; sortDir = 'asc'; categoryFilter = new Set(); currentPage = 1;
    loadTabData();
    window.scrollTo({ top: 0, behavior: 'smooth' });
}
function libUndrill() { drill = null; sortCol = ''; currentPage = 1; loadTabData(); }

const mb = v => (v ? Number(v).toFixed(2) + ' MB' : '-');
const num = v => (v ? Number(v).toLocaleString() : '<span style="color: var(--text-muted);">0</span>');
const esc = escapeHtml;

// One row viewer for every file, on every tab: same columns, same examination tools.
function trackRow(t) {
    const where = t['Status'];
    const isOnline = t['GDrive Path'] && String(t['GDrive Path']).startsWith('http');
    const covUrl = t['Cover'] ? `/api/cover?path=${encodeURIComponent(t['Cover'])}`          // the song's own cover file
        : `/api/cover?artist=${encodeURIComponent(t['Artist'] || '')}&album=${encodeURIComponent(t['Album'] || '')}&title=${encodeURIComponent(t['Song Title'] || '')}`;
    const flags = [
        (typeof downloadErrorFlag === 'function') ? downloadErrorFlag(t['Artist'], t['Song Title']) : '',
        isOnline ? `<a class="status-tag status-both pill-link" href="${esc(t['GDrive Path'])}" target="_blank" title="Play online stream">▶ Stream</a>` : '',
        t['Exact Match'] ? '<span class="status-tag status-both" title="Bit-for-bit identical copy on the other drive">Exact</span>' : '',
        t['Duplicate Copies'] > 1 ? `<span class="status-tag status-hdd" title="Copies of this song on the same drive">Dup ×${t['Duplicate Copies']}</span>` : '',
        t['Sidecar'] ? `<a class="status-tag status-both pill-link" title="Open sidecar JSON" data-path="${esc(t['Sidecar'])}" onclick="openSidecarModal(this.dataset.path)">✓ Sidecar</a>`
                     : '<span class="status-tag pill-off" title="No sidecar yet">Sidecar</span>',
        t['Sidecar'] ? '<span class="status-tag status-both" style="font-size: 0.65rem;" title="Managed by Music Library Manager">✓ MLM</span>' : '',
        t['Has Lyrics'] ? `<a class="status-tag status-both pill-link" title="Show lyrics" data-a="${esc(t['Artist'])}" data-t="${esc(t['Song Title'])}" data-al="${esc(t['Album'])}" onclick="viewLyrics(this.dataset.a, this.dataset.t, this.dataset.al)">✓ Lyrics</a>`
                        : '<span class="status-tag pill-off" title="No lyrics saved yet">Lyrics</span>',
        t['MBID'] ? `<a class="status-tag status-both pill-link" href="https://musicbrainz.org/recording/${esc(t['MBID'])}" target="_blank" title="MusicBrainz recording">✓ MB</a>`
                  : '<span class="status-tag pill-off" title="Not matched on MusicBrainz yet">MB</span>',
        t['Cover'] ? `<a class="status-tag status-both pill-link" href="/api/cover?path=${encodeURIComponent(t['Cover'])}" target="_blank" title="${esc(t['Cover'].split('/').pop())}">🖼 Cover</a>`
                   : '<span class="status-tag pill-off" title="No artwork file yet">Cover</span>'
    ].filter(Boolean).join(' ');
    return `
        <tr data-id="${t.id}">
            <td style="min-width: 230px;">
                <div style="display: flex; align-items: center; gap: 0.55rem;">
                    <img src="${covUrl}" style="width: 28px; height: 28px; border-radius: 4px; object-fit: cover; flex-shrink: 0; background: #0c0d12; border: 1px solid rgba(255,255,255,0.08); cursor: pointer;" loading="lazy" alt="Cover" onerror="this.src='/api/cover?path='" onclick="startPlaybackFromTable(${t.id})" title="Click to play">
                    <div style="min-width: 0;">
                        <strong class="line-clamp-2" style="cursor: pointer; text-decoration: underline; text-decoration-color: rgba(244, 144, 44, 0.4);" onclick="startPlaybackFromTable(${t.id})" title="${esc(t['Song Title'])} • Click to play">${esc(t['Song Title'])}</strong>${window.App && App.awardBadge ? App.awardBadge(t['Artist'], t['Song Title']) : ''}
                        ${t['Show Name'] ? `<span style="display:inline-block; font-size: 10px; color: #f4902c; background: rgba(244,144,44,0.15); border: 1px solid rgba(244,144,44,0.3); border-radius: 3px; padding: 0 4px; margin-top: 2px;">📻 ${esc(t['Show Name'])}</span>` : ''}
                    </div>
                </div>
            </td>
            <td style="min-width: 150px;"><a class="pill-link line-clamp-2" style="color: inherit;" data-a="${esc(t['Artist'])}" onclick="openArtistCard(this.dataset.a, () => libDrill(this.dataset.a, null))" title="${esc(t['Artist'])}">${esc(t['Artist'])}</a></td>
            <td style="min-width: 130px; color: var(--text-secondary);"><a class="pill-link line-clamp-2" style="color: inherit;" data-a="${esc(t['Artist'])}" data-al="${esc(t['Album'])}" onclick="libDrill(this.dataset.a, this.dataset.al)" title="${esc(t['Album'])}">${esc(t['Album'])}</a></td>
            <td style="color: var(--text-secondary); font-size: 0.8rem;">${esc(t['Category'])}</td>
            <td><span class="status-tag ${getStatusClass(where)}">${esc(where)}</span></td>
            <td style="font-family: var(--font-mono); font-size: 0.75rem;">${esc(t['Format'])}</td>
            <td style="font-family: var(--font-mono);">${mb(t['GDrive Size (MB)'])}</td>
            <td style="font-family: var(--font-mono);">${mb(t['HDD Size (MB)'])}</td>
            <td style="font-family: var(--font-mono); font-size: 0.68rem; color: var(--text-muted); white-space: nowrap;">${esc((t['Date Added'] || '').slice(0, 10))}</td>
            <td><div class="row-flags">${flags}</div></td>
            <td>
                <div class="row-tools">
                    ${t['HDD Path'] ? `<button class="btn btn-sm btn-primary" style="font-size: 0.7rem; padding: 0.15rem 0.5rem; background: #10b981; border-color: #059669; font-weight: 600;"
                            onclick="startPlaybackFromTable(${t.id})"
                            title="Play song and queue library list">▶ Play</button>`
                    : `<button class="btn btn-sm btn-primary" style="font-size: 0.7rem; padding: 0.15rem 0.5rem; background: #f4902c; border-color: #d97706; color: #000; font-weight: 700;"
                            onclick="cartAddLibraryRow(${t.id})" title="No playable file yet: add to the Download Cart (Play appears once it is downloaded)">🛒 Add to cart</button>`}
                    <button class="btn btn-secondary btn-sm" data-id="${t.id}" onclick="openModal(lastItems.find(r => r.id == this.dataset.id))">Inspect</button>
                    <button class="btn btn-secondary btn-sm" data-a="${esc(t['Artist'])}" data-t="${esc(t['Song Title'])}" onclick="inlineMBLookup(this.dataset.a, this.dataset.t)">MB Lookup</button>
                    <button class="btn btn-secondary btn-sm" data-a="${esc(t['Artist'])}" data-t="${esc(t['Song Title'])}" data-al="${esc(t['Album'])}" onclick="viewLyrics(this.dataset.a, this.dataset.t, this.dataset.al)" title="Fetch / view lyrics">&sung; Lyrics</button>
                    <button class="btn btn-secondary btn-sm" onclick="cartAddLibraryRow(${t.id})" title="${t['HDD Path'] ? 'Add to Download Cart to replace this file' : 'Add to Download Cart to download a local copy'}">🛒</button>
                </div>
            </td>
        </tr>`;
}

// Local file if there is one; otherwise the remote copy (YouTube link we already know, else a search)
function libStreamUrl(r) {
    const q = `title=${encodeURIComponent(r['Song Title'] || '')}&artist=${encodeURIComponent(r['Artist'] || '')}`;
    if (r['HDD Path']) return `/api/audio/stream?path=${encodeURIComponent(r['HDD Path'])}&${q}`;
    const link = String(r['GDrive Path'] || '');
    const m = link.match(/[?&]v=([\w-]{6,})/) || link.match(/youtu\.be\/([\w-]{6,})/);
    return `/api/audio/stream?${q}${m ? '&video_id=' + m[1] : ''}`;
}

function startPlaybackFromTable(trackId) {
    const playable = (lastItems || []).filter(r => r['HDD Path'] || r.id == trackId);   // only songs with a file
    const idx = playable.findIndex(r => r.id == trackId);
    if (idx < 0) return;
    const q = playable.map(r => ({
        id: r.id,
        title: r['Song Title'],
        artist: r['Artist'],
        album: r['Album'] || '',
        cover_url: r['Cover'] ? `/api/cover?path=${encodeURIComponent(r['Cover'])}` : `/api/cover?artist=${encodeURIComponent(r['Artist'] || '')}&album=${encodeURIComponent(r['Album'] || '')}&title=${encodeURIComponent(r['Song Title'] || '')}`,
        stream_url: libStreamUrl(r)
    }));
    startPlaybackQueue(q, idx);
}

function groupRow(g, byAlbum) {
    const gCovUrl = `/api/cover?artist=${encodeURIComponent(g['Artist'] || '')}&album=${encodeURIComponent(g['Album'] || '')}`;
    return `
        <tr>
            <td style="max-width: 200px;"><strong><a class="pill-link line-clamp-2" style="color: inherit;" data-a="${esc(g['Artist'])}" onclick="libDrill(this.dataset.a, null)" title="${esc(g['Artist'])}">${esc(g['Artist'])}</a></strong></td>
            ${byAlbum ? `<td style="max-width: 200px;"><div style="display: flex; align-items: center; gap: 0.5rem;"><img src="${gCovUrl}" style="width: 26px; height: 26px; border-radius: 4px; object-fit: cover; flex-shrink: 0; background: #0c0d12; border: 1px solid rgba(255,255,255,0.08);" loading="lazy" alt="Cover" onerror="this.src='/api/cover?path='"><a class="pill-link line-clamp-2" style="color: inherit;" data-a="${esc(g['Artist'])}" data-al="${esc(g['Album'])}" onclick="libDrill(this.dataset.a, this.dataset.al)" title="${esc(g['Album'])}">${esc(g['Album'])}</a></div></td>` : ''}
            <td style="color: var(--text-secondary); font-size: 0.8rem;">${esc(g['Category'])}</td>
            <td style="font-family: var(--font-mono);">${num(g['Tracks'])}</td>
            ${byAlbum ? '' : `<td style="font-family: var(--font-mono);">${num(g['Albums'])}</td>`}
            <td style="font-family: var(--font-mono);">${num(g['Cloud'])}</td>
            <td style="font-family: var(--font-mono);">${num(g['Local'])}</td>
            <td style="font-family: var(--font-mono);">${num(g['Both'])}</td>
            <td style="font-family: var(--font-mono);">${num(g['Exact'])}</td>
            <td style="font-family: var(--font-mono);">${num(g['Sidecars'])}</td>
            <td style="font-family: var(--font-mono);">${num(g['Lyrics'])}</td>
            <td style="font-family: var(--font-mono);">${g['Vinyl'] ? `<span class="status-tag status-gdrive" title="${esc(g['Vinyl Where'])}">💿 ${g['Vinyl']}</span>` : num(0)}</td>
            <td style="font-family: var(--font-mono);">${g['Audible'] ? `<a class="status-tag status-gdrive pill-link" data-a="${esc(g['Artist'])}" onclick="openAudibleFor(this.dataset.a)" title="Titles in your Audible library">🎧 ${g['Audible']}</a>` : num(0)}</td>
            <td style="font-family: var(--font-mono);">${g['Size'] ? Number(g['Size']).toLocaleString() + ' MB' : '-'}</td>
            <td>${g['Tracks'] ? `<button class="btn btn-secondary btn-sm" data-a="${esc(g['Artist'])}" data-al="${byAlbum ? esc(g['Album']) : ''}" onclick="libDrill(this.dataset.a, this.dataset.al || null)">View files</button>` : ''}
                ${g['Vinyl'] ? `<button class="btn btn-secondary btn-sm" data-q="${esc(g['Artist'])}" onclick="openRecordsSearch(this.dataset.q)">Shelves</button>` : ''}</td>
        </tr>`;
}

function toggleAudibleImport() {
    const el = document.getElementById('audibleImport');
    el.style.display = (el.style.display === 'none') ? 'block' : 'none';
}
async function importAudiblePage() {
    const text = document.getElementById('audibleImportText').value;
    const msg = document.getElementById('audibleImportMsg');
    msg.textContent = 'Importing...';
    try {
        const r = await (await fetch('/api/audible/import', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ text }) })).json();
        if (r.error) { msg.textContent = r.error; return; }
        msg.textContent = `${r.parsed} titles read: ${r.new} new, ${r.updated} updated.`;
        loadLibraryCounts();
        setTimeout(loadTabData, 1200);
    } catch (e) { msg.textContent = 'Import failed: ' + e; }
}
function openAudiobookFiles(title, author) {
    switchTab('audiobooks');
    if (author) { libDrill(author, null); return; }
    document.getElementById('searchInput').value = title || '';
    loadTabData();
}
function openAudibleFor(author) {
    switchTab('audible');
    libDrill(author, null);
}

function openRecordsSearch(q) {
    switchTab('records');
    setTimeout(() => {
        const box = document.getElementById('recordsSearchInput');
        if (box) { box.value = q; box.dispatchEvent(new Event('input')); }
    }, 300);
}

function renderLibrary(data) {
    const items = data.items || [];
    currentPage = data.page || 1;
    totalPages = data.pages || 1;
    document.getElementById('pageIndicator').textContent = `Page ${currentPage} of ${totalPages}`;
    document.getElementById('pageInfo').textContent = `Showing ${items.length.toLocaleString()} of ${(data.total || 0).toLocaleString()} ${data.kind === 'audible' ? 'Audible titles' : data.grouped ? (currentTab === 'albums' ? 'albums' : 'artists') : 'files'}`;
    document.getElementById('btnPrev').disabled = (currentPage <= 1);
    document.getElementById('btnNext').disabled = (currentPage >= totalPages);
    document.querySelector('.pagination-btns').style.display = (totalPages <= 1) ? 'none' : 'flex';

    const bar = document.getElementById('drillBar');
    bar.innerHTML = drill ? `<button class="cat-chip on" onclick="libUndrill()" title="Back to the full list">${drill.album ? 'Album: ' + esc(drill.album) + ' · ' : ''}Artist: ${esc(drill.artist)} ✕</button>` : '';

    const thead = document.getElementById('tableHead');
    const tbody = document.getElementById('tableBody');
    const H = (label, key) => `<th data-key="${key || ''}">${label}</th>`;
    if (data.kind === 'audible') {
        bar.innerHTML += `<button class="cat-chip" onclick="toggleAudibleImport()" title="Paste a page copied from audible.com/library (Ctrl+A, Ctrl+C)">📥 Import Audible library page</button>
            <div id="audibleImport" style="display: none; width: 100%;">
                <textarea id="audibleImportText" class="search-input" style="width: 100%; height: 140px; font-family: var(--font-mono); font-size: 0.75rem;" placeholder="On audible.com/library: Ctrl+A, Ctrl+C, then paste here. Titles already here are updated, new ones added."></textarea>
                <div style="display: flex; gap: 0.5rem; margin-top: 0.4rem; align-items: center;">
                    <button class="btn btn-primary btn-sm" onclick="importAudiblePage()">Import</button>
                    <span id="audibleImportMsg" class="ft-muted"></span>
                </div>
            </div>`;
        thead.innerHTML = '<tr>' + H('Title', 'Title') + H('Author', 'Author') + H('Narrated by', 'Narrators') + H('Series', 'Series') +
            H('Status', 'Status') + H('Time', 'Minutes') + H('Availability', 'Availability') + H('Your Files', 'Files') + '<th>Tools</th></tr>';
        const stClass = st => st === 'Finished' ? 'status-both' : st === 'In progress' ? 'status-gdrive' : 'status-hdd';
        setRowsChunked(tbody, items, b => `
            <tr>
                <td><strong>${esc(b['Title'])}</strong>${b['Subtitle'] ? `<div style="font-size: 0.75rem; color: var(--text-secondary);">${esc(b['Subtitle'])}</div>` : ''}</td>
                <td><a class="pill-link" style="color: inherit;" data-a="${esc(b['Author'])}" onclick="libDrill(this.dataset.a, null)" title="${esc(b['Authors'])}">${esc(b['Author'])}</a></td>
                <td style="color: var(--text-secondary); font-size: 0.8rem; max-width: 220px;">${esc(b['Narrators'])}</td>
                <td style="color: var(--text-secondary); font-size: 0.8rem;">${esc(b['Series'])}</td>
                <td><span class="status-tag ${stClass(b['Status'])}">${esc(b['Status'])}</span></td>
                <td style="font-family: var(--font-mono); font-size: 0.8rem;">${b['Time Left'] ? esc(b['Time Left']) + ' left' : esc(b['Length'] || '')}</td>
                <td><span class="status-tag ${b['Availability'] === 'Unavailable' ? 'status-hdd' : b['Availability'] === 'Plus Catalog' ? 'status-gdrive' : 'pill-off'}">${esc(b['Availability'])}</span>
                    ${b['PDF'] ? '<span class="status-tag pill-off" title="Comes with a PDF">PDF</span>' : ''}</td>
                <td>${b['Files'] ? `<a class="status-tag status-both pill-link" data-q="${esc(b['Title'])}" onclick="openAudiobookFiles(this.dataset.q)" title="Audiobook files of this title in your library">✓ ${b['Files']} files</a>`
                      : b['Author Files'] ? `<a class="status-tag status-gdrive pill-link" data-a="${esc(b['Author'])}" onclick="openAudiobookFiles(null, this.dataset.a)" title="No files of this title, but you have other audiobook files by this author">${b['Author Files']} by author</a>`
                      : '<span class="status-tag pill-off">No files</span>'}</td>
                <td><a class="btn btn-secondary btn-sm" target="_blank" rel="noopener" href="https://www.audible.com/search?keywords=${encodeURIComponent(b['Title'] + ' ' + b['Author'])}">Audible ↗</a></td>
            </tr>`);
    } else if (data.grouped) {
        const byAlbum = (currentTab === 'albums');
        thead.innerHTML = '<tr>' + H('Artist', 'Artist') + (byAlbum ? H('Album', 'Album') : '') + H('Category', 'Category') +
            H('Files', 'Tracks') + (byAlbum ? '' : H('Albums', 'Albums')) + H('Cloud', 'Cloud') + H('Local', 'Local') +
            H('Both', 'Both') + H('Exact', 'Exact') + H('Sidecars', 'Sidecars') + H('Lyrics', 'Lyrics') +
            H('Vinyl', 'Vinyl') + H('Audible', 'Audible') + H('Size', 'Size') + '<th>Tools</th></tr>';
        setRowsChunked(tbody, items, g => groupRow(g, byAlbum));
    } else {
        thead.innerHTML = '<tr>' + H('Title', 'Song Title') + H('Artist', 'Artist') + H('Album', 'Album') + H('Category', 'Category') +
            H('Where', 'Status') + H('Format', 'Format') + H('Cloud Size', 'GDrive Size (MB)') + H('Local Size', 'HDD Size (MB)') +
            H('Added', 'Date Added') + '<th>Flags</th><th>Tools</th></tr>';
        setRowsChunked(tbody, items, trackRow);
    }
    if (!items.length) tbody.innerHTML = '<tr><td colspan="14" style="text-align: center; color: var(--text-muted); padding: 1.5rem;">Nothing matches.</td></tr>';
}
const HEADER_KEYS = {
    'Title': 'Song Title', 'Cloud Size': 'GDrive Size (MB)', 'Local Size': 'HDD Size (MB)',
    'Cloud Path': 'GDrive Path', 'Local Path': 'HDD Path', 'Exact Match': 'Exact File Match',
    'Total Songs': 'Total Unique Songs', 'In Both': 'Songs in Both', 'In Cloud': 'Songs in GDrive',
    'In Local HDD': 'Songs in HDD', 'Size': 'Size (MB)', 'Copies': 'Duplicate Copies'
};

function afterTableRender(data) {
    lastItems = data.items || [];
    // Sortable headers: any header whose text maps to a field in the rows.
    const sample = lastItems[0] || {};
    document.querySelectorAll('#tableHead th').forEach(th => {
        const label = th.textContent.trim();
        const key = th.dataset.key || ((label in sample) ? label : HEADER_KEYS[label]);
        if (!key || !(key in sample)) return;
        th.classList.add('sortable');
        th.dataset.key = key;
        const on = (sortCol === key);
        th.classList.toggle('sorted', on);
        th.insertAdjacentHTML('beforeend', `<span class="arrow">${on ? (sortDir === 'asc' ? '▲' : '▼') : '⇅'}</span>`);
        th.onclick = () => {
            if (sortCol === key) sortDir = (sortDir === 'asc') ? 'desc' : 'asc';
            else { sortCol = key; sortDir = 'asc'; }
            currentPage = 1;
            loadTabData();
        };
    });
    // Number columns get vertical (90°) headers and tight cells to save width
    const numCols = [];
    document.querySelectorAll('#tableHead th').forEach((th, i) => {
        const k = th.dataset.key;
        const isNum = k && (k in sample) && !isTextColumn(k) && lastItems.some(r => r[k] !== null && r[k] !== '' && !isNaN(Number(r[k])));
        th.classList.toggle('th-vert', !!isNum);
        if (isNum) numCols.push(i + 1);
    });
    let st = document.getElementById('numColStyle');
    if (!st) { st = document.createElement('style'); st.id = 'numColStyle'; document.head.appendChild(st); }
    st.textContent = numCols.map(n => `#tableBody td:nth-child(${n})`).join(',') + (numCols.length ? '{ padding-left: 0.35rem !important; padding-right: 0.35rem !important; text-align: center; }' : '');
    renderCategoryCloud(data.categories || {});
    renderAlphaRail();
}

function renderCategoryCloud(cats) {
    const el = document.getElementById('categoryCloud');
    const names = Object.keys(cats).sort((a, b) => cats[b] - cats[a]);
    if (names.length < 2 && !categoryFilter.size) { el.innerHTML = ''; return; }
    const total = names.reduce((n, k) => n + cats[k], 0);
    el.innerHTML = `<button class="cat-chip ${categoryFilter.size ? '' : 'on'}" data-cat="">All<span class="n">${total.toLocaleString()}</span></button>` +
        names.map(k => `<button class="cat-chip ${categoryFilter.has(k) ? 'on' : ''}" data-cat="${escapeHtml(k)}">${escapeHtml(k)}<span class="n">${cats[k].toLocaleString()}</span></button>`).join('');
    el.querySelectorAll('.cat-chip').forEach(b => b.onclick = () => {
        const k = b.dataset.cat;
        if (!k) categoryFilter = new Set();
        else if (categoryFilter.has(k)) categoryFilter.delete(k);
        else categoryFilter.add(k);
        currentPage = 1;
        loadTabData();
    });
}
