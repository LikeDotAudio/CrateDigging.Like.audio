// ==============================================================================
// Pristine Clean & Mother Copy Resolver Client Logic
// ==============================================================================
let pristinePage = 1;
let pristineLimit = 50;
let pristineFilter = 'all';
let pristineSearch = '';
let pristineSearchTimeout = null;
let pristineAnalysisPollTimer = null;
let pristineItemsCache = [];

async function loadPristineSummary() {
    try {
        const res = await fetch('/api/pristine/summary');
        const data = await res.json();
        const m = data.metrics || {};

        const elVinyl = document.getElementById('kpiPristineVinyl');
        if (elVinyl) elVinyl.textContent = (m.vinyl_wins || 0).toLocaleString();

        const elLossless = document.getElementById('kpiPristineLossless');
        if (elLossless) elLossless.textContent = (m.lossless_mothers || 0).toLocaleString();

        const el320k = document.getElementById('kpiPristine320k');
        if (el320k) el320k.textContent = (m.bitrate_320_count || m.high_mp3_mothers || 0).toLocaleString();

        const elTotal = document.getElementById('kpiPristineTotal');
        if (elTotal) elTotal.textContent = (m.total_works || 0).toLocaleString();

        const elBadge = document.getElementById('countPristineBadge');
        if (elBadge) {
            const total = m.total_works || 0;
            elBadge.textContent = total >= 1000 ? `${(total / 1000).toFixed(1)}k` : total.toLocaleString();
        }

        const elMulti = document.getElementById('kpiPristineMultiDups');
        if (elMulti) {
            elMulti.textContent = `${(m.multi_copy_count || 0).toLocaleString()} multi-copy works resolved`;
        }

        const elHeaderBadge = document.getElementById('pristineHeaderBadge');
        if (elHeaderBadge) {
            elHeaderBadge.textContent = `${(m.total_works || 0).toLocaleString()} Works Cataloged`;
        }
    } catch (e) {
        console.error("Error loading pristine summary:", e);
    }
}

async function loadPristineCatalog(page = 1) {
    pristinePage = page;
    const tbody = document.getElementById('pristineTableBody');
    if (tbody) {
        tbody.innerHTML = `<tr><td colspan="6" style="text-align: center; color: var(--text-muted); padding: 2.5rem;">Loading Pristine Mother Copies...</td></tr>`;
    }

    try {
        const url = `/api/pristine/catalog?page=${pristinePage}&limit=${pristineLimit}&filter_mode=${pristineFilter}&search=${encodeURIComponent(pristineSearch)}`;
        const res = await fetch(url);
        const data = await res.json();
        pristineItemsCache = data.items || [];

        if (!tbody) return;

        if (pristineItemsCache.length === 0) {
            tbody.innerHTML = `<tr><td colspan="6" style="text-align: center; color: var(--text-muted); padding: 3rem;">No works match the selected filters.</td></tr>`;
            document.getElementById('pristinePageInfo').textContent = "Showing 0 to 0 of 0 works";
            document.getElementById('pristinePageIndicator').textContent = "Page 1 of 1";
            document.getElementById('btnPristinePrev').disabled = true;
            document.getElementById('btnPristineNext').disabled = true;
            return;
        }

        tbody.innerHTML = pristineItemsCache.map((item, idx) => {
            // Provenance Champion badge (Clickable to jump directly to physical shelf slot)
            let vinylBadge = `<span style="color: var(--text-muted); font-size: 0.8rem;">—</span>`;
            if (item.has_physical_vinyl) {
                vinylBadge = `
                    <a href="javascript:void(0)" ${callAttrs('jumpToShelfSlot', [item.vinyl_shelf_id || '', item.vinyl_position || 1])}
                       class="provenance-tag vinyl-win clickable-shelf-link"
                       title="Click to jump to physical location: ${escapeHtml(item.vinyl_shelf_id)}, Slot ${item.vinyl_position}">
                        <span>📀</span>
                        <span style="text-decoration: underline; text-underline-offset: 2px;">${escapeHtml(item.vinyl_shelf_id || 'Shelf')}, Slot ${item.vinyl_position || 1} ↗</span>
                    </a>
                `;
            }

            // Designated Mother Copy fidelity badge
            let motherBadge = '';
            const src = item.mother_copy_source || '';
            const fmt = (item.mother_copy_format || '').toUpperCase();
            const br = item.mother_copy_bitrate ? `${item.mother_copy_bitrate}k` : '';

            if (src === 'LOCAL_LOSSLESS') {
                motherBadge = `<span class="fidelity-tag lossless" title="Lossless Audio Master (${fmt} ${br})">💎 ${fmt} ${br || 'Lossless'}</span>`;
            } else if (src === 'LOCAL_HIGH_MP3') {
                if (item.mother_copy_bitrate >= 320) {
                    motherBadge = `<span class="fidelity-tag high-mp3" title="320 kbps High-Bitrate Master">🚀 320k High MP3</span>`;
                } else {
                    motherBadge = `<span class="fidelity-tag high-mp3" title="Local Audio File (${fmt} ${br})">🎵 ${fmt} ${br || '256k'}</span>`;
                }
            } else if (src === 'GDRIVE_CLOUD') {
                motherBadge = `<span class="fidelity-tag cloud" title="Google Drive Cloud Copy">☁️ GDrive ${fmt}</span>`;
            } else if (src === 'ONLINE_STREAM') {
                motherBadge = `<span class="fidelity-tag stream" title="Online YouTube Stream">🌐 Stream</span>`;
            } else if (src === 'PHYSICAL_VINYL_ONLY') {
                motherBadge = `<span class="fidelity-tag vinyl-only" title="Physical vinyl only (not yet digitized)">📀 Vinyl Only</span>`;
            } else {
                motherBadge = `<span class="fidelity-tag" style="background: rgba(255,255,255,0.06); color: var(--text-secondary);">${fmt || 'Unknown'}</span>`;
            }

            // Total copies badge
            const copiesCount = item.total_copies_found || 1;
            const copiesBadge = copiesCount > 1
                ? `<span class="status-tag status-both" style="font-size: 0.72rem; padding: 0.15rem 0.5rem; font-weight: 600;">${copiesCount} Copies</span>`
                : `<span style="font-size: 0.72rem; color: var(--text-muted); font-family: var(--font-mono);">1 Copy</span>`;

            // Play button if playable local file
            const isPlayable = (src === 'LOCAL_LOSSLESS' || src === 'LOCAL_HIGH_MP3') && item.mother_copy_path;
            const isCloud = (src === 'GDRIVE_CLOUD');
            const isStream = (src === 'ONLINE_STREAM') && item.mother_copy_path;

            let playBtn = '';
            if (isPlayable) {
                playBtn = `
                    <button class="btn btn-sm btn-primary" style="font-size: 0.7rem; padding: 0.2rem 0.6rem; background: #059669; border-color: #047857; font-weight: 600;"
                            ${callAttrs('playPristineTrack', [item.id])} title="Play Designated Pristine Mother Copy">
                        ▶ Play
                    </button>
                `;
            } else if (isStream) {
                playBtn = `
                    <button class="btn btn-sm btn-secondary" style="font-size: 0.7rem; padding: 0.2rem 0.5rem; color: #fb923c;"
                            data-href="${escapeHtml(item.mother_copy_path)}" onclick="window.open(this.dataset.href, '_blank', 'noopener')" title="Listen on YouTube Music">
                        🌐 Open
                    </button>
                `;
            } else if (isCloud) {
                playBtn = `
                    <span style="font-size: 0.7rem; color: var(--text-muted); font-family: var(--font-mono);" title="Cloud File on Google Drive">☁️ Cloud</span>
                `;
            } else {
                playBtn = `
                    <span style="font-size: 0.7rem; color: var(--text-muted); font-family: var(--font-mono);">📀 Vinyl</span>
                `;
            }

            return `
                <tr style="border-bottom: 1px solid rgba(255,255,255,0.05);">
                    <td>${vinylBadge}</td>
                    <td>
                        <div style="font-weight: 600; color: #f8fafc; font-size: 0.88rem;">${escapeHtml(item.canonical_title)}</div>
                        <div style="font-size: 0.78rem; color: var(--text-secondary); margin-top: 0.1rem;">${escapeHtml(item.canonical_artist)}</div>
                    </td>
                    <td>
                        <div style="font-size: 0.82rem; color: var(--text-secondary); max-width: 240px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap;" title="${escapeHtml(item.canonical_album)}">
                            ${escapeHtml(item.canonical_album || 'Unknown Album')}
                        </div>
                    </td>
                    <td>${motherBadge}</td>
                    <td style="text-align: center;">${copiesBadge}</td>
                    <td>
                        <div style="display: flex; gap: 0.4rem; justify-content: flex-end; align-items: center;">
                            ${playBtn}
                            <button class="btn btn-secondary btn-sm" style="font-size: 0.7rem; padding: 0.2rem 0.55rem;"
                                    ${callAttrs('openPristineModal', [item.id])} title="Inspect all found versions and compare provenance">
                                📋 Compare (${copiesCount})
                            </button>
                        </div>
                    </td>
                </tr>
            `;
        }).join('');

        // Update pagination controls
        const start = (data.page - 1) * data.limit + 1;
        const end = Math.min(data.page * data.limit, data.total);
        document.getElementById('pristinePageInfo').textContent = `Showing ${start.toLocaleString()} to ${end.toLocaleString()} of ${data.total.toLocaleString()} works`;
        document.getElementById('pristinePageIndicator').textContent = `Page ${data.page} of ${data.pages}`;
        document.getElementById('btnPristinePrev').disabled = (data.page <= 1);
        document.getElementById('btnPristineNext').disabled = (data.page >= data.pages);

    } catch (e) {
        console.error("Error loading pristine catalog:", e);
        if (tbody) {
            tbody.innerHTML = `<tr><td colspan="6" style="text-align: center; color: var(--accent-red); padding: 2rem;">Error loading catalog data: ${escapeHtml(e.message)}</td></tr>`;
        }
    }
}

function setPristineFilter(filter) {
    pristineFilter = filter;
    document.querySelectorAll('.pristine-chip').forEach(chip => {
        chip.classList.toggle('active', chip.getAttribute('data-filter') === filter);
    });
    loadPristineCatalog(1);
}

function debouncePristineSearch() {
    clearTimeout(pristineSearchTimeout);
    pristineSearchTimeout = setTimeout(() => {
        pristineSearch = document.getElementById('pristineSearchInput').value.trim();
        loadPristineCatalog(1);
    }, 300);
}

function changePristineLimit(lim) {
    pristineLimit = parseInt(lim) || 50;
    loadPristineCatalog(1);
}

function changePristinePage(delta) {
    const newPage = pristinePage + delta;
    if (newPage >= 1) {
        loadPristineCatalog(newPage);
    }
}

function playPristineTrack(itemId) {
    const item = pristineItemsCache.find(x => x.id === itemId);
    if (!item) return;
    // No local mother copy: the stream endpoint resolves it remotely (CBC MP3s / YouTube) by artist + title
    const pathPart = item.mother_copy_path ? `path=${encodeURIComponent(item.mother_copy_path)}&` : '';
    const streamUrl = `/api/audio/stream?${pathPart}title=${encodeURIComponent(item.canonical_title || '')}&artist=${encodeURIComponent(item.canonical_artist || '')}`;
    if (!item.mother_copy_path) showToast(`☁️ No local copy — streaming "${item.canonical_title}" online`);
    playAudioTrack(streamUrl, item.canonical_title, item.canonical_artist);
}

function openPristineModal(itemId) {
    const item = pristineItemsCache.find(x => x.id === itemId);
    if (!item) return;

    document.getElementById('pristineModalTitle').textContent = item.canonical_title;
    document.getElementById('pristineModalArtistAlbum').textContent = `${item.canonical_artist} — ${item.canonical_album || 'Unknown Album'}`;

    // 1. Provenance Champion Card
    const provCard = document.getElementById('pristineModalProvenanceCard');
    if (item.has_physical_vinyl) {
        provCard.style.display = 'block';
        provCard.innerHTML = `
            <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 0.4rem;">
                <strong style="color: #fbbf24; font-size: 0.95rem; display: flex; align-items: center; gap: 0.4rem;">
                    <span>👑 Provenance Champion</span>
                    <span class="status-tag status-both" style="font-size: 0.68rem;">Physical Vinyl Record</span>
                </strong>
                <a href="javascript:void(0)" ${callAttrs('jumpToShelfSlot', [item.vinyl_shelf_id || '', item.vinyl_position || 1])}
                   class="clickable-shelf-link" style="font-family: var(--font-mono); font-size: 0.82rem; color: #fbbf24; font-weight: 700; text-decoration: underline; text-underline-offset: 2px;"
                   title="Click to jump directly to this physical slot on the shelf">
                    <span>📀 ${escapeHtml(item.vinyl_shelf_id)}, Slot ${item.vinyl_position} ↗</span>
                </a>
            </div>
            <div style="font-size: 0.82rem; color: var(--text-secondary); line-height: 1.4;">
                Physical record verified on shelf location. In accordance with the audio provenance rule, <strong>physical records always win</strong> permanent collector status.
            </div>
        `;
    } else {
        provCard.style.display = 'block';
        provCard.style.borderColor = 'rgba(255,255,255,0.1)';
        provCard.style.background = 'rgba(255,255,255,0.02)';
        provCard.innerHTML = `
            <div style="font-size: 0.82rem; color: var(--text-muted); display: flex; align-items: center; gap: 0.5rem;">
                <span>📦</span>
                <span>No physical vinyl record detected for this work on Shelves 01–16.</span>
            </div>
        `;
    }

    // 2. Designated Mother Copy Card
    const motherCard = document.getElementById('pristineModalMotherCard');
    const src = item.mother_copy_source;
    const fmt = (item.mother_copy_format || '').toUpperCase();
    const br = item.mother_copy_bitrate ? `${item.mother_copy_bitrate} kbps` : 'Bitrate N/A';
    const size = item.mother_copy_size_mb ? `${item.mother_copy_size_mb} MB` : '';

    motherCard.innerHTML = `
        <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 0.4rem; flex-wrap: wrap; gap: 0.5rem;">
            <strong style="color: #38bdf8; font-size: 0.95rem; display: flex; align-items: center; gap: 0.4rem;">
                <span>💎 Pristine Mother Copy ("The Master")</span>
                <span class="status-tag status-both" style="font-size: 0.68rem;">Highest Audio Fidelity</span>
            </strong>
            <span style="font-family: var(--font-mono); font-size: 0.8rem; color: #38bdf8; font-weight: 700;">
                ${fmt} • ${br} ${size ? '• ' + size : ''}
            </span>
        </div>
        <div style="font-size: 0.8rem; color: var(--text-secondary); word-break: break-all; margin-bottom: 0.5rem; font-family: var(--font-mono); background: rgba(0,0,0,0.3); padding: 0.35rem 0.6rem; border-radius: 4px;">
            ${escapeHtml(item.mother_copy_path || 'Location N/A')}
        </div>
        ${(src === 'LOCAL_LOSSLESS' || src === 'LOCAL_HIGH_MP3') && item.mother_copy_path ? `
            <button class="btn btn-sm btn-primary" style="font-size: 0.72rem; padding: 0.25rem 0.75rem; background: #059669; border-color: #047857; font-weight: 600;"
                    ${callAttrs('playPristineTrack', [item.id])}>
                ▶ Play This Mother Copy
            </button>
        ` : ''}
    `;

    // 3. Breakdown of all discovered copies
    const copies = item.copies_breakdown || [];
    document.getElementById('pristineModalCopiesCount').textContent = copies.length;
    const copiesList = document.getElementById('pristineModalCopiesList');

    if (copies.length === 0) {
        copiesList.innerHTML = `<div style="color: var(--text-muted); font-size: 0.8rem;">No version breakdown recorded.</div>`;
    } else {
        copiesList.innerHTML = copies.map((c, i) => {
            const isMother = c.is_mother;
            const isWinner = c.provenance_winner;
            const cType = c.source_type || 'DIGITAL';
            const cFmt = (c.format || '').toUpperCase();
            const cBr = c.bitrate ? `${c.bitrate} kbps` : '';
            const cSize = c.size_mb ? `${c.size_mb} MB` : '';
            const pathDisplay = c.full_path || c.path || c.spine_text || c.url || c.description || '';

            let borderStyle = '1px solid rgba(255,255,255,0.08)';
            let bgStyle = 'rgba(255,255,255,0.02)';
            if (isMother) {
                borderStyle = '1px solid rgba(56, 189, 248, 0.4)';
                bgStyle = 'rgba(56, 189, 248, 0.06)';
            } else if (isWinner) {
                borderStyle = '1px solid rgba(245, 158, 11, 0.4)';
                bgStyle = 'rgba(245, 158, 11, 0.06)';
            }

            return `
                <div style="padding: 0.65rem 0.85rem; border-radius: 6px; border: ${borderStyle}; background: ${bgStyle};">
                    <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 0.3rem;">
                        <div style="display: flex; align-items: center; gap: 0.5rem;">
                            <strong style="font-size: 0.82rem; color: #f8fafc;">${escapeHtml(c.description || cType)}</strong>
                            ${isMother ? '<span class="status-tag status-both" style="font-size: 0.65rem; background: rgba(56, 189, 248, 0.2); color: #38bdf8;">💎 WINNING MOTHER</span>' : ''}
                            ${isWinner ? '<span class="status-tag status-both" style="font-size: 0.65rem; background: rgba(245, 158, 11, 0.2); color: #fbbf24;">👑 PROVENANCE CHAMPION</span>' : ''}
                        </div>
                        <span style="font-family: var(--font-mono); font-size: 0.75rem; color: var(--text-secondary);">
                            ${cFmt} ${cBr ? '• ' + cBr : ''} ${cSize ? '• ' + cSize : ''}
                        </span>
                    </div>
                    <div style="font-size: 0.72rem; color: var(--text-muted); font-family: var(--font-mono); word-break: break-all;">
                        ${escapeHtml(pathDisplay)}
                    </div>
                </div>
            `;
        }).join('');
    }

    document.getElementById('pristineModal').style.display = 'flex';
}

function closePristineModal() {
    document.getElementById('pristineModal').style.display = 'none';
}

async function triggerPristineAnalysis() {
    const btn = document.getElementById('btnRunPristineAnalysis');
    const icon = document.getElementById('pristineAnalyzeIcon');
    const text = document.getElementById('pristineAnalyzeText');
    const progressWrap = document.getElementById('pristineProgressBarWrap');

    btn.disabled = true;
    icon.textContent = '⏳';
    text.textContent = 'Analyzing Catalog...';
    progressWrap.style.display = 'block';

    try {
        const res = await fetch('/api/pristine/analyze', { method: 'POST' });
        const data = await res.json();
        console.log("Pristine analyze trigger:", data);

        if (pristineAnalysisPollTimer) clearInterval(pristineAnalysisPollTimer);
        pristineAnalysisPollTimer = setInterval(pollPristineAnalysis, 1000);
    } catch (e) {
        toast("Error triggering analysis: " + e.message, { type: 'error' });
        btn.disabled = false;
        icon.textContent = '⚡';
        text.textContent = 'Run Full Resolver';
        progressWrap.style.display = 'none';
    }
}

async function pollPristineAnalysis() {
    try {
        const res = await fetch('/api/pristine/analyze/status');
        const data = await res.json();

        const bar = document.getElementById('pristineProgressBar');
        const pct = document.getElementById('pristineProgressPct');
        const stage = document.getElementById('pristineProgressStage');

        if (bar) bar.style.width = `${data.progress || 0}%`;
        if (pct) pct.textContent = `${data.progress || 0}%`;
        if (stage) stage.textContent = data.current_stage || 'Processing...';

        if (!data.running) {
            clearInterval(pristineAnalysisPollTimer);
            pristineAnalysisPollTimer = null;

            const btn = document.getElementById('btnRunPristineAnalysis');
            const icon = document.getElementById('pristineAnalyzeIcon');
            const text = document.getElementById('pristineAnalyzeText');
            const progressWrap = document.getElementById('pristineProgressBarWrap');

            btn.disabled = false;
            icon.textContent = '⚡';
            text.textContent = 'Run Full Resolver';
            setTimeout(() => { progressWrap.style.display = 'none'; }, 2000);

            // Reload UI with newly resolved catalog
            loadPristineSummary();
            loadPristineCatalog(1);
        }
    } catch (e) {
        console.error("Error polling pristine status:", e);
    }
}

// Load Pristine badge count at startup
document.addEventListener('DOMContentLoaded', () => {
    loadPristineSummary();
});
