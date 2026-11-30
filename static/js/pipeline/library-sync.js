// Library Sync control room (Work Queue tab): plan, run batches / the worker, watch progress and the log.
let lsTimer = null;
const LS_STATUS = { planned: ['Planned', 'pill-off'], local_done: ['✓ Local sorted', 'status-gdrive'], done: ['✓ Both sides', 'status-both'],
                    needs_metadata: ['Needs metadata', 'status-hdd'], error: ['⚠ Error', 'status-hdd'] };
const LS_OP = { move_local: '📁 move', archive_local: '🗄 archive', move_drive: '☁️ move', upload: '⬆ upload', archive_drive: '☁️🗄 archive', tie_check: '⚖ tie' };

async function loadLibrarySync() {
    let d;
    try { d = await (await fetch('/api/sync/status')).json(); } catch (e) { return; }
    const c = d.counts || {}, p = d.pending || {}, r = d.run || {};
    document.getElementById('lsRoots').textContent = `local ${d.roots.local}  ⇄  ${d.roots.drive}`;
    const tile = (label, val, color) => `<div class="stat-card" style="padding:0.5rem 0.7rem;border:1px solid var(--border-color);border-radius:6px;">
        <div style="font-size:0.65rem;color:var(--text-muted);text-transform:uppercase;">${label}</div>
        <div style="font-size:1.15rem;font-weight:700;color:${color};font-family:var(--font-mono);">${Number(val || 0).toLocaleString()}</div></div>`;
    document.getElementById('lsCounts').innerHTML =
        tile('① local to sort', p.local, '#10b981') + tile('② Drive to sort', p.drive, '#38bdf8') +
        tile('local sorted', c.local_done, '#a7f3d0') + tile('done both sides', c.done, '#4ade80') +
        tile('needs metadata', c.needs_metadata, '#fbbf24') + tile('errors', c.error, '#f87171');
    const badge = document.getElementById('lsRunBadge');
    if (r.running) {
        badge.textContent = `● ${r.phase === 'local' ? '① sorting local' : '② sorting Drive'} ${r.done}/${r.total}`;
        badge.className = 'status-tag status-gdrive';
    } else if (d.plan && d.plan.running) {
        badge.textContent = '● planning…'; badge.className = 'status-tag status-gdrive';
    } else {
        badge.textContent = d.worker && d.worker.running ? `worker: ${d.worker.phase}` : 'idle';
        badge.className = 'status-tag pill-off';
    }
    document.getElementById('lsProgress').textContent = r.running ? `${r.current || ''}${r.errors ? ` · ${r.errors} errors` : ''}${d.worker.running ? ' · running to the end' : ''}` : '';
    const log = document.getElementById('lsLog');
    const atBottom = log.scrollTop + log.clientHeight >= log.scrollHeight - 10;
    log.textContent = (d.log || []).join('\n') || 'No activity yet.';
    if (atBottom) log.scrollTop = log.scrollHeight;
    if (!lsTimer || r.running !== loadLibrarySync.wasRunning) lsLoadRows();
    loadLibrarySync.wasRunning = r.running;
    clearTimeout(lsTimer);
    if (typeof currentTab !== 'undefined' && currentTab === 'queue') lsTimer = setTimeout(loadLibrarySync, (r.running || (d.plan && d.plan.running)) ? 2000 : 8000);
}

async function lsLoadRows() {
    const q = new URLSearchParams({ status: document.getElementById('lsStatusFilter').value, q: document.getElementById('lsSearch').value });
    let d;
    try { d = await (await fetch(`/api/sync/rows?${q}`)).json(); } catch (e) { return; }
    const tb = document.getElementById('lsRowsBody');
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

const lsBatch = () => parseInt(document.getElementById('lsBatch').value, 10) || 100;
async function lsRun(phase) {
    const d = await (await fetch('/api/sync/run', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ phase, batch: lsBatch() }) })).json();
    showToast(d.started ? `${phase === 'local' ? '① Sorting local' : '② Sorting Drive'}: next ${d.batch} songs…` : `Not started: ${d.reason}`);
    loadLibrarySync();
}
async function lsWorker(phase) {
    if (phase === 'drive' && !confirm('Sort Google Drive to the end? Files are moved and renamed on Drive (server-side, nothing transferred) into LIBRARY/Artist/Album; Drive duplicates are archived, nothing is deleted or uploaded.')) return;
    const d = await (await fetch('/api/sync/worker', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ phase, batch: lsBatch() }) })).json();
    showToast(d.started ? `Running ${phase} phase to the end in batches of ${d.batch}` : `Not started: ${d.reason}`);
    loadLibrarySync();
}
async function lsStop() {
    await fetch('/api/sync/worker', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ action: 'stop' }) });
    showToast('Stopping after the current song…');
    loadLibrarySync();
}
async function lsPlan() {
    const d = await (await fetch('/api/sync/plan', { method: 'POST' })).json();
    showToast(d.started ? 'Re-planning (reads both sides)…' : 'Busy — try again when the batch is done');
    loadLibrarySync();
}
