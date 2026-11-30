function debounceRecordsSearch() {
    clearTimeout(recordsSearchTimeout);
    recordsSearchTimeout = setTimeout(applyRecordsFilter, 200);
}
function recordsFilterShelf(folder) {
    document.getElementById('recordsShelfFilter').value = folder;
    applyRecordsFilter();
}
function setRecordsView(v) {
    recordsView = v;
    try { localStorage.setItem('recordsView', v); } catch (e) {}
    document.getElementById('recViewShelves').classList.toggle('active', v === 'shelves');
    document.getElementById('recViewTable').classList.toggle('active', v === 'table');
    document.getElementById('recordsWallWrap').style.display = v === 'shelves' ? 'block' : 'none';
    const roomWrap = document.getElementById('recordsRoomLayoutWrap');
    if (roomWrap) roomWrap.style.display = v === 'shelves' ? 'inline-flex' : 'none';
    const colWrap = document.getElementById('recColsWrap');
    if (colWrap) colWrap.style.display = (v === 'plan' || (v === 'shelves' && recordsRoomLayoutMode === 'flat')) ? '' : 'none';
    document.getElementById('recordsTableWrap').style.display = v === 'table' ? 'block' : 'none';
    document.getElementById('recViewPlan').classList.toggle('active', v === 'plan');
    document.getElementById('recordsPlanWrap').style.display = v === 'plan' ? 'block' : 'none';
    if (v === 'plan' && recordsData) renderSortPlan();
}

// ---- A-Z re-shelving plan ----
function artistSortKey(name, ignoreThe) {
    let k = (name || '').trim().toLowerCase();
    if (ignoreThe) k = k.replace(/^(the|a|an)\s+/, '');
    return k.normalize('NFD').replace(/[\u0300-\u036f]/g, '').replace(/^[^a-z0-9]+/, '');
}
function renderSortPlan() {
    if (!recordsData) return;
    const capMode = document.getElementById('planCapMode').value;
    document.getElementById('planCapFixedWrap').style.display = capMode === 'fixed' ? '' : 'none';
    const ignoreThe = document.getElementById('planIgnoreThe').checked;
    const unknownLast = document.getElementById('planUnknownLast').checked;
    const shelves = (recordsData.shelves || []).filter(s => !s.missing);
    const recs = recordsAll.slice();
    const known = r => !!(r.artist || r.title);
    recs.sort((a, b) => {
        if (unknownLast && known(a) !== known(b)) return known(a) ? -1 : 1;
        const ka = artistSortKey(a.artist || a.title, ignoreThe), kb = artistSortKey(b.artist || b.title, ignoreThe);
        if (ka !== kb) return ka < kb ? -1 : 1;
        const ta = artistSortKey(a.title, ignoreThe), tb = artistSortKey(b.title, ignoreThe);
        if (ta !== tb) return ta < tb ? -1 : 1;
        return a.folder === b.folder ? a.position - b.position : (a.folder < b.folder ? -1 : 1);
    });
    // capacities per cubby
    let caps;
    if (capMode === 'keep') caps = shelves.map(s => s.record_count);
    else if (capMode === 'even') { const per = Math.ceil(recs.length / Math.max(1, shelves.length)); caps = shelves.map(() => per); }
    else { const n = Math.max(1, parseInt(document.getElementById('planCapFixed').value) || 60); caps = shelves.map(() => n); }
    const plan = [];   // {r, shelf, pos}
    let si = 0, used = 0;
    const overflow = [];
    recs.forEach(r => {
        while (si < shelves.length && used >= caps[si]) { si++; used = 0; }
        if (si >= shelves.length) { overflow.push(r); return; }
        used++;
        plan.push({ r, shelf: shelves[si], pos: used });
    });
    const moving = plan.filter(p => p.shelf.folder !== p.r.folder).length;
    document.getElementById('planSummary').textContent =
        `${plan.length} records · ${plan.length - moving} stay in their cubby · ${moving} move` + (overflow.length ? ` · ${overflow.length} don't fit (raise capacity)` : '');

    const cols = document.getElementById('recCols').value;
    const wall = document.getElementById('planWall');
    wall.style.setProperty('--cols', cols);
    const by = {};
    plan.forEach(p => (by[p.shelf.folder] = by[p.shelf.folder] || []).push(p));
    wall.innerHTML = shelves.map(s => {
        const items = by[s.folder] || [];
        const first = items[0], last = items[items.length - 1];
        const nm = r => (r.artist || r.title || 'unknown').slice(0, 16);
        const range = items.length ? `${escapeHtml(nm(first.r))} – ${escapeHtml(nm(last.r))}` : 'empty';
        const spines = items.map(p => {
            const r = p.r, unid = !known(r), stays = p.shelf.folder === r.folder;
            const bg = unid ? '' : (stays ? 'background: linear-gradient(90deg, #15803d, #22c55e);' : 'background: linear-gradient(90deg, #b45309, #f59e0b);');
            const tip = `New: ${s.shelf} #${p.pos}\n${r.artist || 'Unknown artist'} — ${r.title || 'Unknown title'}\nNow: ${r.shelf} #${r.position}`;
            return `<div class="spine${unid ? ' zone-unid' : ''}" style="--w: ${spineWeight(r)}; --h: ${spineHeight(r)}%; ${bg}" title="${escapeHtml(tip)}" ${callAttrs('openRecordViewer', [r.folder || '', r.position])}></div>`;
        }).join('');
        return `<div class="cubby"><div class="cubby-name" style="cursor: default;"><span>${escapeHtml(s.shelf)} <span style="font-weight: 400; color: #b9a585;">${range}</span></span></div>
                ${items.length ? `<div class="spines">${spines}</div>` : '<div class="cubby-empty">empty</div>'}</div>`;
    }).join('');

    const rows = plan.map(p => {
        const r = p.r, stays = p.shelf.folder === r.folder;
        return `<tr style="cursor: pointer;" ${callAttrs('openRecordViewer', [r.folder || '', r.position])}>
            <td style="white-space: nowrap;"><strong style="color: var(--accent-orange);">${escapeHtml(p.shelf.shelf)}</strong> <span style="color: var(--text-secondary); font-size: 0.75rem;">#${p.pos}</span></td>
            <td>${r.artist ? escapeHtml(r.artist) : '<span style="color: var(--text-muted);">unknown</span>'}</td>
            <td>${r.title ? escapeHtml(r.title) : '<span style="color: var(--text-muted);">unknown</span>'}</td>
            <td style="white-space: nowrap; color: var(--text-secondary);">${escapeHtml(r.shelf)} #${r.position}</td>
            <td>${stays ? '<span class="status-tag" style="font-size: 0.65rem; color: var(--accent-green); border: 1px solid currentColor;">stays in cubby</span>'
                        : '<span class="status-tag" style="font-size: 0.65rem; color: var(--accent-orange); border: 1px solid currentColor;">move</span>'}</td>
        </tr>`;
    }).concat(overflow.map(r => `<tr><td style="color: var(--accent-red);">no room</td><td>${escapeHtml(r.artist || 'unknown')}</td><td>${escapeHtml(r.title || 'unknown')}</td><td>${escapeHtml(r.shelf)} #${r.position}</td><td>-</td></tr>`));
    document.getElementById('planTableBody').innerHTML = rows.join('');
}

function renderShelfHealth(data) {
    const shelves = data.shelves || [];
    const sel = document.getElementById('recordsShelfFilter');
    const current = sel.value;
    sel.innerHTML = '<option value="">All shelves</option>' + shelves.map(s =>
        `<option value="${escapeHtml(s.folder)}">${escapeHtml(s.shelf)} (${s.missing ? 'not done' : s.record_count})${s.needs_redo ? ' - needs redo' : ''}</option>`).join('');
    sel.value = current;

    document.getElementById('recordsShelfHealth').innerHTML = shelves.map(s => {
        const bad = s.needs_redo;
        const tip = bad ? s.redo_reasons.join('; ') :
            `${s.record_count} records: ${s.high} high / ${s.medium} medium / ${s.low} low` + (s.user_edited ? `, ${s.user_edited} edited by you` : '');
        return `<button class="status-tag" ${callAttrs('recordsFilterShelf', [s.folder || ''])} title="${escapeHtml(tip)}"
            style="cursor: pointer; font-size: 0.68rem; border: 1px solid ${bad ? 'rgba(248,113,113,0.6)' : 'rgba(74,222,128,0.45)'}; background: ${bad ? 'rgba(248,113,113,0.12)' : 'rgba(74,222,128,0.08)'}; color: ${bad ? 'var(--accent-red)' : 'var(--accent-green)'};">
            ${escapeHtml(s.shelf)} &middot; ${s.missing ? 'no data' : s.record_count + (s.weak_pct !== null ? ' &middot; ' + s.weak_pct + '% weak' : '')}${bad ? ' &#9888;' : ''}
        </button>`;
    }).join('');

    const redo = data.needs_redo || [];
    const banner = document.getElementById('recordsRedoBanner');
    if (redo.length) {
        banner.style.display = 'block';
        banner.innerHTML = `<strong style="color: var(--accent-red);">&#9888; ${redo.length} shel${redo.length > 1 ? 'ves need' : 'f needs'} to be redone</strong>
            <span style="color: var(--text-muted);">(${data.redo_threshold_pct}%+ low-confidence/unidentified, or no data yet) - retake clearer, closer photos for these:</span>
            <ul style="margin: 0.35rem 0 0 1.2rem; color: var(--text-secondary);">` +
            redo.map(s => `<li><a href="#" ${callAttrs('recordsFilterShelf', [s.folder || ''], {prevent: true})} style="color: var(--accent-orange);">${escapeHtml(s.shelf)}</a>: ${escapeHtml(s.redo_reasons.join('; '))}</li>`).join('') + '</ul>';
    } else {
        banner.style.display = 'none';
    }
}

async function loadRecords() {
    try {
        const res = await fetch('/api/records');
        const data = await res.json();
        recordsData = data;
        recordsAll = data.items || [];
        const badge = document.getElementById('countRecordsBadge');
        if (badge) badge.textContent = (data.total_records || 0).toLocaleString();
        const done = (data.shelves || []).filter(s => !s.missing).length;
        document.getElementById('recordsSummaryBadge').textContent = `${(data.total_records || 0).toLocaleString()} records on ${done} shelves`;
        renderShelfHealth(data);
        applyRecordsFilter();
        if (recordsView === 'plan') renderSortPlan();
    } catch (e) {
        console.error('Failed loading records:', e);
        document.getElementById('recordsTableBody').innerHTML = '<tr><td colspan="7" style="text-align: center; color: var(--accent-red); padding: 1.5rem;">Failed to load record collection.</td></tr>';
    }
}

function recordZone(r) {
    if (!r.artist && !r.title) return 'unid';
    const c = (r.confidence || '').toLowerCase();
    return (c === 'high' || c === 'medium' || c === 'low') ? c : 'low';
}
function recordMatches(r, search, shelf, conf) {
    if (shelf && r.folder !== shelf) return false;
    const c = (r.confidence || '').toLowerCase();
    if (conf === 'unidentified') { if (r.artist || r.title) return false; }
    else if (conf === 'edited') { if (!r.user_edited) return false; }
    else if (conf && c !== conf) return false;
    if (search) {
        const hay = [r.artist, r.title, r.spine_text, r.catalog_number, r.label, r.notes].map(x => x || '').join(' ').toLowerCase();
        if (!hay.includes(search)) return false;
    }
    return true;
}
function recordsFilterState() {
    return {
        search: document.getElementById('recordsSearchInput').value.trim().toLowerCase(),
        shelf: document.getElementById('recordsShelfFilter').value,
        conf: document.getElementById('recordsConfFilter').value,
    };
}
function applyRecordsFilter() {
    const f = recordsFilterState();
    recordsItems = recordsAll.filter(r => recordMatches(r, f.search, f.shelf, f.conf));
    document.getElementById('recordsCountDisplay').textContent = `${recordsItems.length.toLocaleString()} shown`;
    renderRecordsTable();
    renderShelfWall();
}

function renderRecordsTable() {
    const tbody = document.getElementById('recordsTableBody');
    if (recordsItems.length === 0) {
        tbody.innerHTML = '<tr><td colspan="7" style="text-align: center; color: var(--text-muted); padding: 1.5rem;">No records match.</td></tr>';
        return;
    }
    const confColor = { high: 'var(--accent-green)', medium: 'var(--accent-orange)', low: 'var(--accent-red)' };
    tbody.innerHTML = recordsItems.map((r, i) => {
        const c = (r.confidence || '').toLowerCase();
        const cat = [r.catalog_number, r.label].filter(Boolean).map(escapeHtml);
        const rowId = `record-row-${escapeHtml(r.folder.replace(/\s+/g, '_'))}-${r.position}`;
        return `
        <tr id="${rowId}" data-folder="${escapeHtml(r.folder)}" data-position="${r.position}" style="cursor: pointer;" ${callAttrs('openRecordViewer', [r.folder || '', r.position])}>
            <td style="white-space: nowrap;">
                <strong style="color: var(--accent-orange);">${escapeHtml(r.shelf)}</strong>
                <div style="font-size: 0.75rem; color: var(--text-secondary);">#${r.position} of ${r.shelf_count} from left</div>
            </td>
            <td>${r.artist ? escapeHtml(r.artist) : '<span style="color: var(--text-muted);">unknown</span>'}</td>
            <td>${r.title ? '<strong>' + escapeHtml(r.title) + '</strong>' : '<span style="color: var(--text-muted);">unknown</span>'}
                ${r.notes ? '<div style="font-size: 0.7rem; color: var(--text-muted);">' + escapeHtml(r.notes) + '</div>' : ''}</td>
            <td style="font-family: var(--font-mono); font-size: 0.72rem; color: var(--text-secondary); max-width: 360px;">${escapeHtml(r.spine_text || '')}</td>
            <td style="font-family: var(--font-mono); font-size: 0.75rem;">${cat.length ? cat.join('<br>') : '-'}</td>
            <td style="white-space: nowrap;"><span class="status-tag" style="font-size: 0.65rem; color: ${confColor[c] || 'var(--text-secondary)'}; border: 1px solid currentColor;">${escapeHtml(r.confidence || '-')}</span>
                ${r.user_edited ? '<span class="status-tag" style="font-size: 0.6rem; color: var(--accent-blue); border: 1px solid currentColor;" title="Corrected by you">edited</span>' : ''}</td>
            <td>${r.photo ? `<button class="btn btn-secondary btn-sm" style="font-size: 0.7rem; padding: 0.2rem 0.4rem;" ${callAttrs('openRecordViewer', [r.folder || '', r.position], {stop: true})}>&#128269; View</button>` : '-'}</td>
        </tr>`;
    }).join('');
}

// ---- Illustrated shelf wall ----
function spineWeight(r) {
    const n = (r.notes || '').toLowerCase();
    if (n.includes('box')) return 3;
    if (/\b3[ -]?lp\b|triple/.test(n)) return 2.4;
    if (/double|2[ -]?lp\b|2-lp/.test(n)) return 1.6;
    return 1;
}
function spineHeight(r) {
    // small, deterministic variation so the shelf looks natural
    let h = 0; const s = (r.folder + r.position);
    for (let i = 0; i < s.length; i++) h = (h * 31 + s.charCodeAt(i)) >>> 0;
    return 90 + (h % 9);
}
function cubbyHTML(shelf, recs, f, focus) {
    const health = (recordsData.shelves || []).find(s => s.folder === shelf.folder) || {};
    const filtering = !!(f.search || f.conf);
    const label = `${escapeHtml(shelf.shelf)} <span style="font-weight: 400; color: #b9a585;">${shelf.missing ? 'not transcribed yet' : recs.length + ' records'}</span>`;
    const flag = health.needs_redo ? `<span class="cubby-flag" title="${escapeHtml((health.redo_reasons || []).join('; '))}">&#9888; redo</span>` : '';
    const spines = recs.map(r => {
        const z = recordZone(r);
        const hit = filtering && recordMatches(r, f.search, '', f.conf);
        const isMb = !!r.mb_enriched;
        const cls = ['spine', 'zone-' + z, r.user_edited ? 'edited' : '', isMb ? 'spine-mb-glow' : '', filtering ? (hit ? 'hit' : 'dim') : ''].filter(Boolean).join(' ');
        const name = `${r.artist || 'Unknown artist'} — ${r.title || 'Unknown title'}`;
        const tip = `${shelf.shelf} #${r.position}: ${name}\nConfidence: ${r.confidence || '-'}${r.user_edited ? ' (edited by you)' : ''}${isMb ? '\n🧠 MusicBrainz Enriched' : ''}`;
        const txt = focus ? `<span class="spine-text">${escapeHtml(r.artist || '?')}${r.title ? ' · ' + escapeHtml(r.title) : ''}</span>` : '';
        const spineId = `record-spine-${escapeHtml(shelf.folder.replace(/\s+/g, '_'))}-${r.position}`;
        const rDataJson = escapeHtml(JSON.stringify({
            artist: r.artist || 'Unknown Artist',
            title: r.title || 'Unknown Title',
            shelf: shelf.shelf,
            position: r.position,
            cover_url: r.cover_url || '',
            confidence: r.confidence || '-',
            mb_enriched: isMb,
            spine_text: r.spine_text || '',
            catalog_number: r.catalog_number || '',
            label: r.label || ''
        }));
        return `<div class="${cls}" id="${spineId}" data-folder="${escapeHtml(shelf.folder)}" data-position="${r.position}" data-rec="${rDataJson}" style="--w: ${spineWeight(r)}; --h: ${spineHeight(r)}%;" title="${escapeHtml(tip)}"
                    onmouseenter="showSpineHoverCard(event, this)" onmouseleave="hideSpineHoverCard()"
                    ${callAttrs('openRecordViewer', [r.folder || '', r.position])}>${txt}</div>`;
    }).join('');
    return `<div class="cubby${focus ? ' focus' : ''}">
        <div class="cubby-name" ${callAttrs('focusCubby', [shelf.folder || ''])} title="${focus ? 'Back to the full wall' : 'Zoom into this shelf'}"><span>${label}</span>${flag}</div>
        ${shelf.missing || !recs.length ? '<div class="cubby-empty">no records listed yet</div>' : `<div class="spines">${spines}</div>`}
    </div>`;
}
function focusCubby(folder) {
    recordsFocusFolder = (recordsFocusFolder === folder) ? null : folder;
    renderShelfWall();
    if (recordsFocusFolder) document.getElementById('recordsFocus').scrollIntoView({ behavior: 'smooth', block: 'start' });
}
let recordsRoomLayoutMode = 'room';
function viewRoomPhoto(unit) {
    const modal = document.getElementById('roomPhotoModal');
    const img = document.getElementById('roomPhotoImage');
    const title = document.getElementById('roomPhotoTitle');
    const sub = document.getElementById('roomPhotoSub');
    if (unit === 'tower') {
        title.textContent = 'Unit 1: Vertical Tower (2×4) — Shelves 01 to 08';
        sub.textContent = '8 Cubbies · Left column: Shelves 01, 03, 05, 07 · Right column: Shelves 02, 04, 06, 08';
        img.src = '/api/records/room_photo?unit=tower';
    } else {
        title.textContent = 'Unit 2: Horizontal Credenza (4×2) — Shelves 09 to 16';
        sub.textContent = '8 Cubbies · Top row: Shelves 09, 11, 13, 15 · Bottom row: Shelves 10, 12, 14, 16';
        img.src = '/api/records/room_photo?unit=credenza';
    }
    modal.style.display = 'flex';
}

function renderShelfWall() {
    if (!recordsData) return;
    const f = recordsFilterState();
    const cols = document.getElementById('recCols').value;
    const wall = document.getElementById('recordsWall');
    wall.style.setProperty('--cols', cols);
    const byFolder = {};
    recordsAll.forEach(r => (byFolder[r.folder] = byFolder[r.folder] || []).push(r));
    Object.values(byFolder).forEach(a => a.sort((x, y) => x.position - y.position));

    if (!f.shelf && recordsRoomLayoutMode === 'room') {
        wall.className = 'room-shelf-view';
        const colWrap = document.getElementById('recColsWrap');
        if (colWrap) colWrap.style.display = 'none';
        const towerShelves = ['Shelf 01', 'Shelf 02', 'Shelf 03', 'Shelf 04', 'Shelf 05', 'Shelf 06', 'Shelf 07', 'Shelf 08'];
        const credenzaShelves = ['Shelf 09', 'Shelf 10', 'Shelf 11', 'Shelf 12', 'Shelf 13', 'Shelf 14', 'Shelf 15', 'Shelf 16'];

        const shelfMap = {};
        (recordsData.shelves || []).forEach(s => shelfMap[s.folder] = s);

        const towerHTML = towerShelves.map(fId => {
            const s = shelfMap[fId] || { folder: fId, shelf: fId };
            return cubbyHTML(s, byFolder[fId] || [], f, false);
        }).join('');

        const credenzaHTML = credenzaShelves.map(fId => {
            const s = shelfMap[fId] || { folder: fId, shelf: fId };
            return cubbyHTML(s, byFolder[fId] || [], f, false);
        }).join('');

        wall.innerHTML = `
            <div style="width: 100%; box-sizing: border-box; background: radial-gradient(circle at 50% 30%, #261f18 0%, #130f0c 100%); padding: 1.25rem 1.5rem; border-radius: 12px; border: 1px solid rgba(255,255,255,0.08); box-shadow: 0 10px 30px rgba(0,0,0,0.5);">
                <div style="display: flex; gap: 1.25rem; align-items: flex-end; width: 100%; box-sizing: border-box;">
                    
                    <!-- Unit 1: Vertical Tower (2x4) standing on floor -->
                    <div style="flex: 2; min-width: 0; display: flex; flex-direction: column;">
                        <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 0.5rem; padding: 0 0.25rem;">
                            <div>
                                <h3 style="font-size: 0.9rem; color: var(--accent-orange); margin: 0; font-weight: 600;">Tower Unit (2×4)</h3>
                                <span style="font-size: 0.7rem; color: var(--text-muted);">Shelves 01 – 08 · 4 Rows Tall</span>
                            </div>
                            <button class="btn btn-secondary btn-sm" style="font-size: 0.68rem; padding: 0.2rem 0.5rem;" onclick="viewRoomPhoto('tower')" title="View real photo of this shelving unit">📷 Photo</button>
                        </div>
                        <div style="padding: 10px; background: #d8c3a0; border-radius: 6px; box-shadow: inset 0 0 0 2px #c2a97f, 0 10px 25px rgba(0,0,0,0.5);">
                            <div style="display: grid; grid-template-columns: repeat(2, 1fr); gap: 8px;">
                                ${towerHTML}
                            </div>
                        </div>
                    </div>

                    <!-- Unit 2: Horizontal Credenza (4x2) standing on floor -->
                    <div style="flex: 4; min-width: 0; display: flex; flex-direction: column;">
                        <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 0.5rem; padding: 0 0.25rem;">
                            <div>
                                <h3 style="font-size: 0.9rem; color: #38bdf8; margin: 0; font-weight: 600;">Credenza Unit (4×2)</h3>
                                <span style="font-size: 0.7rem; color: var(--text-muted);">Shelves 09 – 16 · Top: 09–12 | Bottom: 13–16</span>
                            </div>
                            <button class="btn btn-secondary btn-sm" style="font-size: 0.68rem; padding: 0.2rem 0.5rem;" onclick="viewRoomPhoto('credenza')" title="View real photo of this shelving unit">📷 Photo</button>
                        </div>
                        <div style="padding: 10px; background: #d8c3a0; border-radius: 6px; box-shadow: inset 0 0 0 2px #c2a97f, 0 10px 25px rgba(0,0,0,0.5);">
                            <div style="display: grid; grid-template-columns: repeat(4, 1fr); gap: 8px;">
                                ${credenzaHTML}
                            </div>
                        </div>
                    </div>
                </div>

                <!-- Continuous Floor Line underneath both units -->
                <div style="width: 100%; margin-top: 5px;">
                    <div style="height: 14px; background: linear-gradient(180deg, #6d4021 0%, #3e2210 100%); border-radius: 2px 2px 0 0; box-shadow: 0 -2px 6px rgba(0,0,0,0.5), inset 0 1px 0 rgba(255,255,255,0.12);" title="Room Floor (Both Units Stand on the Floor)"></div>
                    <div style="height: 10px; background: #261408; opacity: 0.9; box-shadow: 0 4px 10px rgba(0,0,0,0.6);"></div>
                </div>
            </div>
        `;
    } else {
        wall.className = 'shelf-wall';
        const colWrap = document.getElementById('recColsWrap');
        if (colWrap) colWrap.style.display = (!f.shelf && recordsView === 'shelves') ? '' : 'none';
        let shelves = recordsData.shelves || [];
        if (f.shelf) shelves = shelves.filter(s => s.folder === f.shelf);
        wall.innerHTML = shelves.map(s => cubbyHTML(s, byFolder[s.folder] || [], f, false)).join('');
    }
    const focusEl = document.getElementById('recordsFocus');
    const fs = recordsFocusFolder && (recordsData.shelves || []).find(s => s.folder === recordsFocusFolder);
    if (fs) {
        focusEl.style.display = 'block';
        focusEl.innerHTML = `<div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 0.4rem;">
                <span style="font-size: 0.8rem; color: var(--text-secondary);">Zoomed in on <strong style="color: var(--accent-orange);">${escapeHtml(fs.shelf)}</strong> — left to right as the records stand</span>
                <button class="btn btn-secondary btn-sm" ${callAttrs('focusCubby', [fs.folder || ''])}>Close zoom</button>
            </div>` + cubbyHTML(fs, byFolder[fs.folder] || [], f, true);
    } else {
        focusEl.style.display = 'none';
        focusEl.innerHTML = '';
    }
}

// Keep the records tab live: re-read shelf files every 15s while it is open.
setInterval(() => {
    if (currentTab === 'records' && document.getElementById('recordViewerModal').style.display !== 'flex' && !document.hidden) loadRecords();
}, 15000);
setRecordsView(recordsView);

// Opened at /records -> start on the Record Collection tab
if (window.location.pathname.replace(/\/+$/, '') === '/records') {
    window.addEventListener('DOMContentLoaded', () => switchTab('records'));
    if (document.readyState !== 'loading') switchTab('records');
}
// Opened at /record_store -> start on the 3D Record Store Visualizer tab
if (window.location.pathname.replace(/\/+$/, '') === '/record_store') {
    window.addEventListener('DOMContentLoaded', () => switchTab('record_store'));
    if (document.readyState !== 'loading') switchTab('record_store');
}
fetch('/api/records?search=__no_match__').then(r => r.json()).then(d => {
    const b = document.getElementById('countRecordsBadge');
    if (b) b.textContent = (d.total_records || 0).toLocaleString();
}).catch(() => {});

// ---- Record viewer: photo + spine highlight + magnifier + corrections ----
const rv = { shelfItems: [], idx: 0, rec: null, photo: null, region: null, fixMode: false, lensX: null, lensY: null,
             regionCache: {}, src: null, rot: 0, renderedKey: null, blobUrl: null, formSnap: '' };
