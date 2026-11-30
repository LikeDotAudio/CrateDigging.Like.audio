// ☁️ Google Drive Backup (Storage & Deltas tab): ① sort local → ② sort Drive → ③ push what Drive is missing (cloud migration).
let lsTimer = null;
const LS_STATUS = { planned: ['Planned', 'pill-off'], local_done: ['✓ Local sorted', 'status-gdrive'], done: ['✓ Both sides', 'status-both'],
                    needs_metadata: ['Needs metadata', 'status-hdd'], error: ['⚠ Error', 'status-hdd'] };
const LS_OP = { move_local: '📁 move', archive_local: '🗄 archive', move_drive: '☁️ move', upload: '⬆ upload', archive_drive: '☁️🗄 archive', tie_check: '⚖ tie' };
const CM_STATE = {
    same: ['On Drive', '#4ade80'], drive_other: ['Drive has another format', '#a7f3d0'], drive_sorting: ['Drive copy waiting for step 2', '#38bdf8'],
    to_push: ['Not on Drive yet', '#f4902c'], differs: ['Differs (review)', '#fbbf24'], error: ['Push error', '#f87171'],
};
const CM_ORDER = ['same', 'drive_other', 'drive_sorting', 'to_push', 'differs', 'error'];
const cmGB = b => (b || 0) >= 1e12 ? `${(b / 1e12).toFixed(2)} TB` : `${((b || 0) / 1e9).toFixed(1)} GB`;
const cmNum = n => Number(n || 0).toLocaleString();
const cmPost = (url, body) => fetch(url, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body || {}) }).then(r => r.json());

async function loadLibrarySync() {
    let d, m;
    try { [d, m] = await Promise.all([fetch('/api/sync/status').then(r => r.json()), fetch('/api/cloud/status').then(r => r.json())]); } catch (e) { return; }
    const c = d.counts || {}, p = d.pending || {}, r = d.run || {}, st = m.states || {}, w = m.worker || {};
    document.getElementById('lsRoots').textContent = `local ${d.roots.local}  →  ${d.roots.drive}`;

    // storage
    const tile = (label, val, sub, color) => `<div class="cm-tile"><div class="l">${label}</div><div class="v" style="color:${color}">${val}</div><div class="s">${sub || ''}</div></div>`;
    const tp = st.to_push || {}, er = st.error || {};
    const pct = m.local.bytes ? Math.round(100 * (m.on_drive.bytes || 0) / m.local.bytes) : 0;
    document.getElementById('cmStorage').innerHTML =
        tile('💽 Local library', cmGB(m.local.bytes), `${cmNum(m.local.files)} files`, '#e5e7eb') +
        tile('☁️ Drive library', cmGB(m.drive_index.bytes), `${cmNum(m.drive_index.files)} files${m.index_age != null ? ` · read ${Math.round(m.index_age / 3600)} h ago` : ' · not read yet'}`, '#38bdf8') +
        tile('✓ Local already on Drive', `${pct}%`, `${cmNum(m.on_drive.files)} files · ${cmGB(m.on_drive.bytes)}`, '#4ade80') +
        tile('⬆ Still to push', cmGB((tp.bytes || 0) + (er.bytes || 0)), `${cmNum((tp.files || 0) + (er.files || 0))} files`, '#f4902c') +
        tile('⬆ Pushed this session', cmGB(w.pushed_bytes), `${cmNum(w.pushed)} files${w.errors ? ` · ${w.errors} errors` : ''}`, '#a7f3d0');

    // steps
    document.getElementById('lsStep1').textContent = `${cmNum(p.local)} to sort · ${cmNum((c.local_done || 0) + (c.done || 0))} sorted`;
    document.getElementById('lsStep2').textContent = `${cmNum(p.drive)} to sort · ${cmNum(c.done)} sorted`;
    document.getElementById('cmStep3').textContent = `${cmNum((tp.files || 0) + (er.files || 0))} to push`;

    // the delta bar
    const total = CM_ORDER.reduce((a, k) => a + ((st[k] || {}).bytes || 0), 0) || 1;
    document.getElementById('cmDelta').innerHTML = `<div class="cm-bar">${CM_ORDER.filter(k => st[k]).map(k =>
        `<span style="width:${100 * st[k].bytes / total}%;background:${CM_STATE[k][1]}" title="${CM_STATE[k][0]}: ${cmNum(st[k].files)} files · ${cmGB(st[k].bytes)}"></span>`).join('')}</div>
        <div class="cm-legend">${CM_ORDER.filter(k => st[k]).map(k => `<a onclick="lsShow('cloud:${k}')"><i style="background:${CM_STATE[k][1]}"></i>${CM_STATE[k][0]} ${cmNum(st[k].files)} · ${cmGB(st[k].bytes)}</a>`).join('')}
        ${!Object.keys(st).length ? '<span>No delta yet — press “Check delta”.</span>' : ''}</div>`;

    // badges + progress
    const badge = document.getElementById('lsRunBadge');
    if (r.running) { badge.textContent = `● ${r.phase === 'local' ? '① sorting local' : '② sorting Drive'} ${r.done}/${r.total}`; badge.className = 'status-tag status-gdrive'; }
    else if (d.plan && d.plan.running) { badge.textContent = '● planning…'; badge.className = 'status-tag status-gdrive'; }
    else { badge.textContent = d.worker && d.worker.running ? `sort: ${d.worker.phase}` : 'sort idle'; badge.className = 'status-tag pill-off'; }
    const cb = document.getElementById('cmRunBadge');
    const busy = w.indexing ? '● reading Drive…' : w.scanning ? '● checking delta…' : w.running ? `● step 3: uploading · round ${w.round}` : 'push idle';
    cb.textContent = busy; cb.className = 'status-tag ' + (busy.startsWith('●') ? 'status-gdrive' : 'pill-off');
    document.getElementById('lsProgress').textContent = [r.running ? `① ② ${r.current || ''}${r.errors ? ` · ${r.errors} errors` : ''}` : '',
        w.running && w.current ? `③ ⬆ ${w.current}` : ''].filter(Boolean).join('   ·   ');

    const log = document.getElementById('lsLog');
    const atBottom = log.scrollTop + log.clientHeight >= log.scrollHeight - 10;
    log.textContent = (d.log || []).join('\n') || 'No activity yet.';
    if (atBottom) log.scrollTop = log.scrollHeight;
    const active = r.running || w.running || w.scanning || w.indexing;
    const working = active || (d.worker && d.worker.running) || (d.plan && d.plan.running);   // something is sorting / uploading / planning:
    const allBtn = document.getElementById('lsAllBtn'); if (allBtn) allBtn.style.display = working ? 'none' : '';   // no "Back up everything" then
    if (!lsTimer || active !== loadLibrarySync.wasActive) lsLoadRows();
    loadLibrarySync.wasActive = active;
    clearTimeout(lsTimer);
    if (typeof currentTab !== 'undefined' && currentTab === 'gdrive_backup') lsTimer = setTimeout(loadLibrarySync, (active || (d.plan && d.plan.running)) ? 2500 : 8000);
}

function lsShow(view) { document.getElementById('lsView').value = view; lsLoadRows(); }

async function lsLoadRows() {
    const [kind, status] = (document.getElementById('lsView').value || 'cloud:to_push').split(':');
    const q = document.getElementById('lsSearch').value;
    const head = document.getElementById('lsRowsHead'), tb = document.getElementById('lsRowsBody');
    let d;
    if (kind === 'cloud') {
        head.innerHTML = '<tr><th>File (same path on both sides)</th><th>Size</th><th>State</th><th>Pushed</th></tr>';
        try { d = await (await fetch(`/api/cloud/rows?${new URLSearchParams({ state: status, q })}`)).json(); } catch (e) { return; }
        if (!(d.rows || []).length) { tb.innerHTML = '<tr><td colspan="4" style="color:var(--text-muted);padding:1rem;text-align:center;">Nothing here.</td></tr>'; return; }
        tb.innerHTML = d.rows.map(x => {
            const [lab, col] = CM_STATE[x.state] || [x.state, '#888'];
            return `<tr>
                <td style="font-family:var(--font-mono);font-size:0.68rem;word-break:break-all;">${escapeHtml(x.rel)}</td>
                <td style="font-family:var(--font-mono);font-size:0.68rem;white-space:nowrap;">${(x.size / 1e6).toFixed(1)} MB${x.drive_size != null && x.drive_size !== x.size ? `<br><span style="color:#fbbf24">Drive ${(x.drive_size / 1e6).toFixed(1)} MB</span>` : ''}</td>
                <td><span class="status-tag" style="border-color:${col};color:${col}" title="${escapeHtml(x.error || '')}">${lab}</span></td>
                <td style="font-size:0.66rem;color:var(--text-muted);white-space:nowrap;">${x.pushed_at ? new Date(x.pushed_at * 1000).toLocaleString() : ''}</td></tr>`;
        }).join('');
        return;
    }
    head.innerHTML = '<tr><th>Song Title</th><th>Artist</th><th>Target folder (both sides)</th><th>Status</th><th>Actions</th></tr>';
    try { d = await (await fetch(`/api/sync/rows?${new URLSearchParams({ status, q })}`)).json(); } catch (e) { return; }
    if (!(d.rows || []).length) { tb.innerHTML = '<tr><td colspan="5" style="color:var(--text-muted);padding:1rem;text-align:center;">Nothing here.</td></tr>'; return; }
    tb.innerHTML = d.rows.map(r => {
        const [lab, cls] = LS_STATUS[r.status] || [r.status, 'pill-off'];
        return `<tr>
            <td style="min-width:160px;"><strong>${escapeHtml(r.title)}</strong></td>
            <td><a class="pill-link" style="cursor:pointer;color:inherit;" data-a="${escapeHtml(r.artist)}" onclick="openArtistCard(this.dataset.a)">${escapeHtml(r.artist)}</a></td>
            <td style="font-family:var(--font-mono);font-size:0.66rem;color:var(--text-muted);">${escapeHtml(r.target_rel)}</td>
            <td><span class="status-tag ${cls}" title="${escapeHtml(r.error || '')}">${lab}</span>${r.tie ? ' <span class="status-tag pill-off">⚖ tie</span>' : ''}</td>
            <td style="font-size:0.66rem;color:var(--text-secondary);white-space:nowrap;">${r.ops.map(o => LS_OP[o] || o).join(' · ')}</td>
        </tr>`;
    }).join('');
}

async function lsRun(phase) {
    const d = await cmPost('/api/sync/run', { phase, batch: 100 });
    showToast(d.started ? `${phase === 'local' ? '① Sorting local' : '② Sorting Drive'}: next ${d.batch} songs…` : `Not started: ${d.reason}`);
    loadLibrarySync();
}
async function lsWorker(phase) {
    if (phase === 'drive' && !confirm('Sort Google Drive to the end? Files are moved and renamed on Drive (server-side, nothing transferred) into LIBRARY/Artist/Album; Drive duplicates are archived, nothing is deleted.')) return;
    const d = await cmPost('/api/sync/worker', { phase, batch: 100 });
    showToast(d.started ? `Running the ${phase} sort to the end` : `Not started: ${d.reason}`);
    loadLibrarySync();
}
async function lsAll() {
    if (!confirm('Sort & migrate everything?\n\n① sort local to the end\n② sort Drive to the end (server-side moves)\n③ push every sorted local file Drive is missing — runs alongside and keeps following the sort\n\nNothing is deleted or overwritten.')) return;
    const d = await cmPost('/api/sync/all');
    showToast(d.started ? '▶ Sorting and migrating: ① → ② with ③ pushing alongside' : `Not started: ${d.reason}`);
    loadLibrarySync();
}
async function lsStop() {
    await cmPost('/api/sync/worker', { action: 'stop' });
    showToast('Stopping after the current song…');
    loadLibrarySync();
}
async function lsPlan() {
    const d = await (await fetch('/api/sync/plan', { method: 'POST' })).json();
    showToast(d.started ? 'Re-planning (reads both sides)…' : 'Busy — try again when the batch is done');
    loadLibrarySync();
}
async function cmScan(reindex) {
    const d = await cmPost('/api/cloud/scan', { reindex });
    showToast(d.started ? (reindex ? 'Re-reading the Drive library, then checking the delta…' : 'Checking the delta…') : `Not started: ${d.reason}`);
    loadLibrarySync();
}
async function cmStart() {
    const d = await cmPost('/api/cloud/worker');
    showToast(d.started ? '③ Pushing to Drive (rounds: check delta → push → wait 5 min)' : 'The push is already running');
    loadLibrarySync();
}
async function cmStop() {
    await cmPost('/api/cloud/worker', { action: 'stop' });
    showToast('Push stopping after the files in flight…');
    loadLibrarySync();
}
