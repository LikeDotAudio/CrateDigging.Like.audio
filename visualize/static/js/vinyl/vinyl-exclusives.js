// =========================================================================
// VINYL EXCLUSIVES ENGINE (Undigitized Physical Vinyl Collection)
// =========================================================================
let vePage = 1;
let veLimit = 50;
let veSearchTimeout = null;

async function loadVinylExclusives() {
    const tbody = document.getElementById('veTableBody');
    if (tbody) {
        tbody.innerHTML = `<tr><td colspan="6" style="text-align: center; color: var(--text-muted); padding: 2.5rem;">Loading Undigitized Physical Vinyl Collection...</td></tr>`;
    }

    // 1. Fetch Stats & Narrative Telemetry
    try {
        const sRes = await fetch('/api/vinyl_exclusives/stats');
        const sData = await sRes.json();
        if (sData.status === 'success') {
            // D-15: no invented fallback numbers; '–' when the server sends nothing
            document.getElementById('veHeaderBadge').textContent = `${fmtNum(sData.vinyl_only_exclusives)} Exclusives (${sData.exclusives_percentage ?? '–'}%)`;
            document.getElementById('veMetricExclusives').textContent = fmtNum(sData.vinyl_only_exclusives);
            document.getElementById('veMetricTotal').textContent = fmtNum(sData.total_physical_vinyl);
            document.getElementById('veMetricDigitized').textContent = fmtNum(sData.digitized_physical_records);
            document.getElementById('veMetricHours').textContent = sData.needle_drop_runtime_est_hours != null ? `~${sData.needle_drop_runtime_est_hours} hrs` : '–';
            const sb = document.getElementById('countVinylExclusivesBadge');
            if (sb && sData.vinyl_only_exclusives != null) sb.textContent = fmtNum(sData.vinyl_only_exclusives);
        }
    } catch (e) {
        console.warn('Error fetching vinyl exclusives stats:', e);
    }

    // 2. Fetch Paginated Records
    const shelf = document.getElementById('veShelfFilter') ? document.getElementById('veShelfFilter').value : 'all';
    const search = document.getElementById('veSearchInput') ? document.getElementById('veSearchInput').value.trim() : '';

    try {
        const res = await fetch(`/api/vinyl_exclusives/items?shelf=${encodeURIComponent(shelf)}&search=${encodeURIComponent(search)}&page=${vePage}&limit=${veLimit}`);
        const data = await res.json();
        if (!tbody) return;

        const items = data.items || [];
        const total = data.total || 0;

        document.getElementById('veCountDisplay').textContent = `Showing ${items.length} of ${total.toLocaleString()} records`;
        document.getElementById('vePageInfo').textContent = `Showing ${(vePage - 1) * veLimit + 1} to ${Math.min(vePage * veLimit, total)} of ${total.toLocaleString()} records`;
        document.getElementById('vePageIndicator').textContent = `Page ${vePage} of ${data.total_pages || 1}`;
        document.getElementById('btnVePrev').disabled = (vePage <= 1);
        document.getElementById('btnVeNext').disabled = (vePage >= (data.total_pages || 1));

        if (items.length === 0) {
            tbody.innerHTML = `<tr><td colspan="6" style="text-align: center; color: var(--text-muted); padding: 3rem;">No undigitized records match the selected shelf or search query.</td></tr>`;
            return;
        }

        tbody.innerHTML = items.map(it => {
            const prioColor = it.priority === 'High' ? '#22c55e' : (it.priority === 'Needs Inspection' ? '#ef4444' : '#f59e0b');
            return `
                <tr>
                    <td>
                        <img src="${it.cover_url}" style="width: 44px; height: 44px; border-radius: 4px; object-fit: cover; border: 1px solid rgba(255,255,255,0.15);" alt="Album Sleeve" onerror="this.onerror=null; this.src='/api/record_store/sleeve_art?title=Vinyl&artist=Album';">
                    </td>
                    <td>
                        <a href="javascript:void(0)" ${callAttrs('jumpToShelfSlot', [it.shelf_id || '', it.position])}
                           class="provenance-tag vinyl-win clickable-shelf-link"
                           title="Click to jump directly to physical shelf cubby and slot">
                            <span>📀</span>
                            <span style="text-decoration: underline; text-underline-offset: 2px;">${escapeHtml(it.shelf_id)}, Slot ${it.position} ↗</span>
                        </a>
                    </td>
                    <td>
                        <div style="font-weight: 700; color: #f8fafc; font-size: 0.9rem;">${escapeHtml(it.album || it.song_title)}</div>
                        <div style="font-size: 0.75rem; color: var(--text-muted); font-family: var(--font-mono); margin-top: 0.15rem;">Track: ${escapeHtml(it.song_title)}</div>
                    </td>
                    <td>
                        <span style="font-weight: 600; color: #38bdf8; cursor: pointer; text-decoration: underline; text-decoration-color: rgba(56, 189, 248, 0.4);" ${callAttrs('filterByArtist', [it.artist || ''])} title="Click to view artist in library">
                            ${escapeHtml(it.artist)}
                        </span>
                    </td>
                    <td>
                        <span class="status-tag" style="border: 1px solid ${prioColor}; color: ${prioColor}; background: rgba(0,0,0,0.3); font-size: 0.72rem; padding: 0.12rem 0.45rem;">
                            ${it.priority}
                        </span>
                    </td>
                    <td style="text-align: right;">
                        <div style="display: inline-flex; gap: 0.4rem; justify-content: flex-end;">
                            <button class="btn btn-secondary btn-sm" ${callAttrs('jumpToShelfSlot', [it.shelf_id || '', it.position])} title="Navigate to physical cubby">
                                📍 Locate
                            </button>
                        </div>
                    </td>
                </tr>
            `;
        }).join('');
    } catch (e) {
        console.error('Error loading vinyl exclusives:', e);
        if (tbody) tbody.innerHTML = `<tr><td colspan="6" style="text-align: center; color: #f87171; padding: 2rem;">Error loading vinyl exclusives.</td></tr>`;
    }
}

function debounceVeSearch() {
    if (veSearchTimeout) clearTimeout(veSearchTimeout);
    veSearchTimeout = setTimeout(() => {
        vePage = 1;
        loadVinylExclusives();
    }, 300);
}

function applyVeFilters() {
    vePage = 1;
    loadVinylExclusives();
}

function stepVePage(delta) {
    vePage = Math.max(1, vePage + delta);
    loadVinylExclusives();
}
