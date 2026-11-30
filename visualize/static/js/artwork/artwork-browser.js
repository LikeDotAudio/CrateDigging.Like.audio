// Colour families: one list for the pills, the grid badge and the table (emoji only — no colour text on cards).
const ART_COLOR_FAMILIES = [
    { name: 'Red', emoji: '🔴' }, { name: 'Orange', emoji: '🟠' }, { name: 'Yellow', emoji: '🟡' },
    { name: 'Green', emoji: '🟢' }, { name: 'Cyan', emoji: '🩵' }, { name: 'Blue', emoji: '🔵' },
    { name: 'Purple', emoji: '🟣' }, { name: 'Pink', emoji: '🌸' }, { name: 'Brown', emoji: '🟤' },
    { name: 'Black', emoji: '⚫' }, { name: 'Gray', emoji: '⚪' }, { name: 'White', emoji: '🤍' }
];
function artColorEmoji(family) {
    const f = ART_COLOR_FAMILIES.find(x => x.name.toLowerCase() === String(family || '').toLowerCase());
    return f ? f.emoji : '🎨';
}

// Grid size fader (remembered per browser)
function setArtworkSize(px, save) {
    const grid = document.getElementById('artworkGridView');
    if (grid) grid.style.setProperty('--art-size', px + 'px');
    grid && grid.classList.toggle('art-compact', px < 160);
    if (save) { try { localStorage.setItem('artGridSize', px); } catch (e) {} }
}
document.addEventListener('DOMContentLoaded', () => {
    let px = 210;
    try { px = parseInt(localStorage.getItem('artGridSize'), 10) || 210; } catch (e) {}
    const f = document.getElementById('artSizeFader');
    if (f) f.value = px;
    setArtworkSize(px, false);
});

function setArtworkView(mode) {
    artworkViewMode = mode;
    document.getElementById('btnArtViewGrid').className = (mode === 'grid') ? 'btn btn-sm btn-primary' : 'btn btn-sm btn-secondary';
    document.getElementById('btnArtViewTable').className = (mode === 'table') ? 'btn btn-sm btn-primary' : 'btn btn-sm btn-secondary';
    document.getElementById('artworkGridView').style.display = (mode === 'grid') ? 'grid' : 'none';
    document.getElementById('artworkTableView').style.display = (mode === 'table') ? 'block' : 'none';
    const sz = document.getElementById('artSizeWrap'); if (sz) sz.style.display = (mode === 'grid') ? 'flex' : 'none';
}

function debounceArtworkSearch() {
    clearTimeout(artworkSearchTimeout);
    artworkSearchTimeout = setTimeout(() => {
        loadArtworkData(1);
    }, 300);
}

function filterArtworkColor(family) {
    activeColorFamily = family;
    document.querySelectorAll('#colorPillsContainer button').forEach(b => {
        b.classList.toggle('active', b.dataset.color === family);
    });
    loadArtworkData(1);
}

let artworkShowAll = false;

function toggleArtworkShowAll() {
    artworkShowAll = !artworkShowAll;
    if (artworkShowAll) {
        artworkLimit = 'all';
        const sel = document.getElementById('artworkPerPageSelect');
        if (sel) sel.value = 'all';
    } else {
        artworkLimit = 48;
        const sel = document.getElementById('artworkPerPageSelect');
        if (sel) sel.value = '48';
    }
    loadArtworkData(1);
}

function changeArtworkLimit(val) {
    if (val === 'all') {
        artworkShowAll = true;
        artworkLimit = 'all';
    } else {
        artworkShowAll = false;
        artworkLimit = parseInt(val, 10) || 48;
    }
    loadArtworkData(1);
}

function artworkPrevPage() {
    if (artworkLimit !== 'all' && artworkPage > 1) loadArtworkData(artworkPage - 1);
}

function artworkNextPage() {
    if (artworkLimit !== 'all' && artworkPage < artworkPages) loadArtworkData(artworkPage + 1);
}

async function scanArtworkColors() {
    const btn = (window.event && window.event.target) ? window.event.target : null;
    if (btn) btn.textContent = 'Scanning...';
    try {
        await fetch('/api/artwork/scan', { method: 'POST' });
        loadArtworkData(1);
    } catch (e) {
        console.error('Scan error:', e);
    } finally {
        if (btn) btn.textContent = '⟳ Re-Index Colors';
    }
}

async function loadArtworkData(page = 1) {
    artworkPage = page;
    const search = document.getElementById('artworkSearchInput') ? document.getElementById('artworkSearchInput').value : '';
    const sortVal = document.getElementById('artworkSortSelect') ? document.getElementById('artworkSortSelect').value : 'colour-asc';
    const [sortBy, sortDir] = sortVal.split('-');
    const coverType = document.getElementById('artworkTypeSelect') ? document.getElementById('artworkTypeSelect').value : 'all';
    const groupCheckbox = document.getElementById('artworkGroupAlbumCheckbox');
    const groupByAlbum = groupCheckbox ? groupCheckbox.checked : true;

    const url = `/api/artwork/list?page=${artworkPage}&limit=${artworkLimit}&search=${encodeURIComponent(search)}&sort_by=${encodeURIComponent(sortBy)}&sort_dir=${encodeURIComponent(sortDir)}&color_family=${encodeURIComponent(activeColorFamily)}&cover_type=${encodeURIComponent(coverType)}&group_by_album=${groupByAlbum}`;

    try {
        const res = await fetch(url);
        const data = await res.json();
        const items = data.items || [];
        artworkTotal = data.total || 0;
        artworkPages = data.pages || 1;
        const isAll = (data.limit === 'all' || artworkLimit === 'all' || data.is_all);
        artworkShowAll = isAll;

        // Update Show All button & pagination display
        const btnShowAll = document.getElementById('btnArtworkShowAll');
        if (btnShowAll) {
            btnShowAll.innerHTML = isAll ? '📄 Paginate' : '👁️ Show All';
            btnShowAll.className = isAll ? 'btn btn-secondary btn-sm' : 'btn btn-primary btn-sm';
            btnShowAll.style.fontWeight = '600';
        }
        const pagControls = document.getElementById('artworkPaginationControls');
        if (pagControls) {
            pagControls.style.display = isAll ? 'none' : 'flex';
        }
        const perPageSelect = document.getElementById('artworkPerPageSelect');
        if (perPageSelect) {
            perPageSelect.value = isAll ? 'all' : String(artworkLimit);
        }

        const itemTypeLabel = groupByAlbum ? 'albums' : 'covers';
        const artBadge = document.getElementById('countArtworkBadge');
        if (artBadge) artBadge.textContent = artworkTotal.toLocaleString();
        const headerCount = document.getElementById('artworkHeaderCount');
        if (headerCount) headerCount.textContent = `${artworkTotal.toLocaleString()} ${itemTypeLabel}`;
        
        if (isAll) {
            document.getElementById('artworkPageInfo').innerHTML = `Showing <strong>all ${items.length.toLocaleString()}</strong> ${itemTypeLabel} on one page`;
            document.getElementById('artworkPageIndicator').textContent = `All (${items.length})`;
        } else {
            document.getElementById('artworkPageInfo').innerHTML = `Showing <strong>${items.length.toLocaleString()}</strong> of <strong>${artworkTotal.toLocaleString()}</strong> ${itemTypeLabel}`;
            document.getElementById('artworkPageIndicator').textContent = `Page ${artworkPage} of ${artworkPages}`;
        }
        document.getElementById('btnArtworkPrev').disabled = (artworkPage <= 1);
        document.getElementById('btnArtworkNext').disabled = (artworkPage >= artworkPages);

        renderColorPills(data.color_counts || {});

        const grid = document.getElementById('artworkGridView');
        if (items.length === 0) {
            grid.innerHTML = '<div style="grid-column: 1 / -1; text-align: center; color: var(--text-muted); padding: 3rem;">No artwork covers match your search or filter.</div>';
        } else {
            grid.innerHTML = items.map(item => `
                <div class="artwork-card" onclick='openArtworkSongCard(${JSON.stringify(item).replace(/'/g, "&#39;")})'>
                    <div class="artwork-img-box">
                        <img src="${escapeHtml(item.cover_url)}" loading="lazy" alt="${escapeHtml(item.album)}">
                        <div class="color-badge-float color-badge-emoji" title="${escapeHtml(item.color_family)}">${artColorEmoji(item.color_family)}</div>
                        ${item.track_count > 1 ? `<span class="status-tag status-both" style="position: absolute; bottom: 6px; right: 6px; font-size: 0.65rem; background: rgba(15,23,42,0.88); backdrop-filter: blur(4px); border: 1px solid rgba(255,255,255,0.25); box-shadow: 0 2px 6px rgba(0,0,0,0.5);" title="${item.track_count} tracks in this release">💿 ${item.track_count} tracks</span>` : ''}
                    </div>
                    <div class="swatch-strip">
                        ${(item.palette || []).map(c => `<span style="background: ${c};" title="${c}"></span>`).join('')}
                    </div>
                    <div class="artwork-info">
                        <div class="artwork-artist" title="${escapeHtml(item.artist)}">${escapeHtml(item.artist)}</div>
                        <div class="artwork-album" title="${escapeHtml(item.album)}">${escapeHtml(item.album)}</div>
                        ${item.song_title && !groupByAlbum ? `<div style="font-size: 0.72rem; color: var(--text-secondary); white-space: nowrap; overflow: hidden; text-overflow: ellipsis;" title="${escapeHtml(item.song_title)}">🎵 ${escapeHtml(item.song_title)}</div>` : ''}
                    </div>
                </div>
            `).join('');
        }

        const tbody = document.getElementById('artworkTableBody');
        if (items.length === 0) {
            tbody.innerHTML = '<tr><td colspan="10" style="text-align: center; color: var(--text-muted); padding: 2rem;">No artwork covers found.</td></tr>';
        } else {
            tbody.innerHTML = items.map(item => `
                <tr style="cursor: pointer;" onclick='openArtworkSongCard(${JSON.stringify(item).replace(/'/g, "&#39;")})'>
                    <td>
                        <img src="${escapeHtml(item.cover_url)}" loading="lazy" style="width: 50px; height: 50px; object-fit: cover; border-radius: 4px; border: 1px solid var(--border-color);">
                    </td>
                    <td>
                        <div style="display: flex; align-items: center; gap: 0.4rem;">
                            <span style="font-size: 1rem;" title="${escapeHtml(item.color_family)}">${artColorEmoji(item.color_family)}</span>
                        </div>
                    </td>
                    <td>
                        <div style="display: flex; gap: 2px;">
                            ${(item.palette || []).map(c => `<span style="width: 12px; height: 12px; border-radius: 2px; background: ${c};" title="${c}"></span>`).join('')}
                        </div>
                    </td>
                    <td><strong style="color: var(--accent-blue);">${escapeHtml(item.artist)}</strong></td>
                    <td style="color: var(--text-primary); font-style: italic;">
                        ${escapeHtml(item.album)}
                        ${item.track_count > 1 ? `<span class="status-tag status-both" style="font-size: 0.62rem; margin-left: 0.4rem; padding: 0.05rem 0.35rem;">${item.track_count} tracks</span>` : ''}
                    </td>
                    <td style="color: var(--text-secondary); font-size: 0.8rem;">
                        ${item.track_count > 1 ? `<span style="color: var(--accent-green); font-weight: 500;">💿 ${item.track_count} tracks in release</span>` : escapeHtml(item.song_title || '-')}
                    </td>
                    <td><span class="status-tag ${item.cover_type === 'album' ? 'status-both' : 'status-gdrive'}" style="font-size: 0.65rem;">${escapeHtml(item.cover_type)}</span></td>
                    <td style="font-family: var(--font-mono); font-size: 0.75rem;">${item.width ? `${item.width}×${item.height}` : '-'}</td>
                    <td style="font-family: var(--font-mono); font-size: 0.75rem; color: var(--text-muted);">${item.file_size ? (item.file_size / 1024).toFixed(0) + ' KB' : '-'}</td>
                    <td>
                        <button class="btn btn-secondary btn-sm" style="font-size: 0.7rem; padding: 0.15rem 0.4rem;" onclick='event.stopPropagation(); openArtworkModal(${JSON.stringify(item).replace(/'/g, "&#39;")})'>Inspect</button>
                    </td>
                </tr>
            `).join('');
        }
    } catch (e) {
        console.error('Error loading artwork data:', e);
    }
}

function renderColorPills(colorCounts) {
    const container = document.getElementById('colorPillsContainer');
    if (!container) return;
    const families = ART_COLOR_FAMILIES;
    
    const total = Object.values(colorCounts).reduce((a, b) => a + b, 0);
    let html = `<button class="color-pill-btn ${!activeColorFamily ? 'active' : ''}" data-color="" onclick="filterArtworkColor('')"><span>🌈 All Colors (${total})</span></button>`;

    families.forEach(f => {
        const count = colorCounts[f.name] || 0;
        if (count > 0 || !activeColorFamily) {
            html += `
                <button class="color-pill-btn ${activeColorFamily.toLowerCase() === f.name.toLowerCase() ? 'active' : ''}" data-color="${f.name}" ${callAttrs('filterArtworkColor', [f.name])}>
                    <span>${f.emoji} ${f.name}</span>
                    <span style="font-size: 0.68rem; opacity: 0.75; font-family: var(--font-mono);">(${count})</span>
                </button>
            `;
        }
    });
    container.innerHTML = html;
}

function openArtworkModal(item) {
    currentArtModalItem = item;
    document.getElementById('artModalTitle').textContent = `${item.artist} — ${item.album}`;
    const sub = item.track_count > 1 
        ? `Album Release · ${item.track_count} tracks (${item.cover_type})` 
        : (item.song_title ? `Song Track: ${item.song_title}` : `Album Cover (${item.cover_type})`);
    document.getElementById('artModalSubtitle').textContent = sub;
    
    const img = document.getElementById('artModalImg');
    img.src = item.cover_url;

    document.getElementById('artModalHex').textContent = item.dominant_hex;
    document.getElementById('artModalColorSwatch').style.background = item.dominant_hex;
    document.getElementById('artModalFamily').textContent = item.color_family;

    const palBox = document.getElementById('artModalPalette');
    palBox.innerHTML = (item.palette || []).map(hex => `
        <div style="cursor: pointer; text-align: center;" ${callAttrs('copyHex', [hex])} title="Click to copy hex ${hex}">
            <div style="width: 38px; height: 38px; border-radius: 4px; background: ${hex}; border: 1px solid rgba(255,255,255,0.25);"></div>
            <div style="font-family: var(--font-mono); font-size: 0.65rem; color: var(--text-muted); margin-top: 2px;">${hex}</div>
        </div>
    `).join('');

    document.getElementById('artModalHSV').textContent = `Hue: ${item.hue}° · Sat: ${(item.saturation * 100).toFixed(0)}% · Val: ${(item.brightness * 100).toFixed(0)}%`;
    document.getElementById('artModalRGB').textContent = `rgb(${item.rgb_r}, ${item.rgb_g}, ${item.rgb_b})`;
    document.getElementById('artModalDimensions').textContent = `${item.width} × ${item.height} pixels`;
    document.getElementById('artModalFileSize').textContent = item.file_size ? `${(item.file_size / 1024).toFixed(1)} KB` : '-';
    document.getElementById('artModalPath').textContent = item.cover_path;

    // Tracklist in this release
    const tracksContainer = document.getElementById('artModalTracksContainer');
    const tracksList = document.getElementById('artModalTracksList');
    const tracksBadge = document.getElementById('artModalTrackCountBadge');
    if (tracksContainer && tracksList) {
        if (item.songs_list && item.songs_list.length > 0) {
            tracksContainer.style.display = 'block';
            if (tracksBadge) tracksBadge.textContent = `${item.songs_list.length} tracks`;
            tracksList.innerHTML = item.songs_list.map((s, idx) => `
                <div style="display: flex; gap: 0.5rem; padding: 0.2rem 0; border-bottom: 1px solid rgba(255,255,255,0.05);">
                    <span style="color: var(--text-muted); font-family: var(--font-mono); width: 24px; text-align: right;">${idx + 1}.</span>
                    <span style="color: #f1f5f9; word-break: break-word;">${escapeHtml(s)}</span>
                </div>
            `).join('');
        } else {
            tracksContainer.style.display = 'none';
        }
    }
    
    document.getElementById('artModalOpenBtn').href = item.cover_url;
    document.getElementById('artworkDetailModal').style.display = 'flex';
}

function closeArtworkModal() {
    document.getElementById('artworkDetailModal').style.display = 'none';
}

function copyHex(hex) {
    navigator.clipboard.writeText(hex);
    toast(`Copied ${hex} to clipboard!`, { type: 'ok' });
}

function drillArtworkAlbum() {
    if (!currentArtModalItem) return;
    closeArtworkModal();
    libDrill(currentArtModalItem.artist, currentArtModalItem.album);
}

function playCurrentArtworkTrack() {
    if (!currentArtModalItem) return;
    const item = currentArtModalItem;
    const audioPath = item.audio_file ? (item.folder_path ? item.folder_path + '/' + item.audio_file : '') : '';
    const streamUrl = `/api/audio/stream?path=${encodeURIComponent(audioPath)}&title=${encodeURIComponent(item.song_title || item.album || '')}&artist=${encodeURIComponent(item.artist || '')}`;
    playAudioTrack(streamUrl, item.song_title || item.album, item.artist, item.cover_url);
}


// Clicking a cover opens the song card (the library track card) with the cover's colour info on it.
async function openArtworkSongCard(item) {
    const norm = x => String(x || '').toLowerCase().replace(/[^a-z0-9]+/g, ' ').trim();
    const want = norm(item.song_title || (item.songs_list || [])[0] || '');
    let pick = null;
    const tries = [
        `/api/library?artist=${encodeURIComponent(item.artist || '')}&album=${encodeURIComponent(item.album || '')}&limit=100`,
        `/api/library?search=${encodeURIComponent(item.album || '')}&limit=100`,
    ];
    for (const url of tries) {
        try {
            const items = ((await (await fetch(url)).json()).items) || [];
            const sameAlbum = items.filter(t => norm(t['Album']) === norm(item.album));
            const pool = sameAlbum.length ? sameAlbum : [];
            pick = (want && pool.find(t => norm(t['Song Title']) === want)) || pool[0] || null;
            if (pick) break;
        } catch (e) { /* try the next way */ }
    }
    const t = pick || {};
    const title = t['Song Title'] || item.song_title || (item.songs_list || [])[0] || item.album || 'Unknown';
    const artist = t['Artist'] || item.artist || '';
    const hdd = t['HDD Path'] || '';
    openSongCard({                                        // the song card (song + album + MusicBrainz + lyrics), with the cover's colours
        title, artist, album: t['Album'] || item.album || '', cover_url: item.cover_url,
        stream_url: hdd ? `/api/audio/stream?path=${encodeURIComponent(hdd)}&title=${encodeURIComponent(title)}&artist=${encodeURIComponent(artist)}`
                        : `/api/audio/stream?artist=${encodeURIComponent(artist)}&title=${encodeURIComponent(title)}`,
        colour: { family: item.color_family, emoji: artColorEmoji(item.color_family), palette: item.palette || [], hex: item.dominant_hex }
    });
}

function showModalColorInfo(item) {
    const box = document.getElementById('modalColorInfo');
    if (!box) return;
    const fam = item.color_family || '';
    document.getElementById('modalColorCover').src = item.cover_url || '';
    document.getElementById('modalColorEmoji').textContent = artColorEmoji(fam);
    document.getElementById('modalColorFamily').textContent = `${artColorEmoji(fam)} ${fam || 'Colour'}`;
    document.getElementById('modalColorPalette').innerHTML = (item.palette || []).map(c =>
        `<span title="${escapeHtml(c)}" style="width: 22px; height: 22px; border-radius: 4px; background: ${escapeHtml(c)}; border: 1px solid rgba(255,255,255,0.2);"></span>`).join('');
    const b = item.brightness, sat = item.saturation;
    const mood = [b != null ? (b < 0.3 ? 'dark' : b > 0.7 ? 'bright' : 'mid-tone') : '',
                  sat != null ? (sat < 0.2 ? 'muted' : sat > 0.6 ? 'vivid' : 'soft') : ''].filter(Boolean).join(' · ');
    document.getElementById('modalColorMood').textContent = mood ? `${mood} cover` : '';
    box.style.background = `linear-gradient(90deg, ${item.dominant_hex || 'transparent'}55, transparent)`;
    box.style.display = 'flex';
}
