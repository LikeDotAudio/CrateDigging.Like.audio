// Show & Chart crates (Genre Crates tab): build locally, submit to YouTube at the gentle pace.
let scTimer = null;
async function loadShowChartCrates() {
    scPlanPoll(false);                                       // what ⟳ Sync all would do right now
    let d;
    try { d = await (await fetch('/api/crates')).json(); } catch (e) { return; }
    const st = d.status || {};
    const queuePos = Object.fromEntries((st.queue || []).map((f, i) => [f, i + 1]));
    const tb = document.getElementById('scBody');
    if (!tb) return;
    const all = d.crates || [];
    const q = ((document.getElementById('scSearch') || {}).value || '').toLowerCase().trim();
    const k = (document.getElementById('scKind') || {}).value || '';
    const pu = (document.getElementById('scPushed') || {}).value || '';
    const rows = all.filter(c => (!k || c.kind === k) && (!q || c.crate.toLowerCase().includes(q)) && (!pu || (pu === 'yes') === !!c.youtube_url));
    const badge = document.getElementById('countPlaylistSyncBadge');
    if (badge) badge.textContent = `${all.filter(c => c.youtube_url).length}/${all.length}`;
    const ICON = { Genre: '🎧', Records: '📀', Show: '📻', Station: '📡', Chart: '📈', Discogs: '💿', Part: '🔤' };
    tb.innerHTML = rows.length ? rows.map(c => `<tr>
        <td>${ICON[c.kind] || ''} <strong>${escapeHtml(c.crate)}</strong></td>
        <td style="font-family:var(--font-mono);">${c.songs.toLocaleString()}</td>
        <td style="font-family:var(--font-mono);color:var(--text-muted);" title="Songs whose YouTube link is already known (no search needed)">${c.known_links.toLocaleString()}</td>
        <td style="font-family:var(--font-mono);color:var(--text-muted);">${c.local_files.toLocaleString()}</td>
        <td>${(() => {
            const target = Math.min(5000, c.songs);                 // every song (YouTube holds 5,000; bigger crates continue in (2) …)
            const yt = c.youtube_url ? `<a href="${escapeHtml(c.youtube_url)}" target="_blank" rel="noopener" class="pill-link" style="color:#38bdf8;">open ↗</a>` : '';
            if (c.songs > 5000) return `<span class="status-tag pill-off" title="YouTube holds 5,000 videos per playlist: this crate goes up as playlists by artist (${escapeHtml(c.crate)} #, A–…, …–Z), listed as 🔤 rows">🔤 split by artist</span>`;
            if (st.pushing && st.current_crate === c.crate) return `<span class="status-tag status-gdrive">⬆ adding ${st.found}/${st.target}</span> ${yt}`;
            const q = queuePos[c.file] ? ` · next in line #${queuePos[c.file]}` : '';
            if (c.youtube_url && c.online_count != null) {          // YouTube's own count: how many are online
                const tip = `YouTube says ${c.online_count} videos · checked ${new Date(c.online_checked_at * 1000).toLocaleTimeString([], {hour: '2-digit', minute: '2-digit'})}`;
                const uniq = c.online_unique != null ? c.online_unique : c.online_count;   // different songs (repeats left out)
                const rep = c.online_count - uniq;
                const cls = uniq >= target ? 'status-both' : 'pill-off';
                return `<span class="status-tag ${cls}" title="${tip}${c.privacy ? ' · ' + c.privacy.toLowerCase() : ''}">${c.privacy === 'PUBLIC' ? '🌐 ' : ''}${uniq >= target ? '✓ ' : ''}${uniq.toLocaleString()}${uniq < target ? ' of ' + target.toLocaleString() : ''} online${rep > 0 ? ` <span title="${rep} videos are repeats of songs already in the playlist">(+${rep} repeats)</span>` : ''}${q}</span> ${yt}`;
            }
            if (c.youtube_url) return `<span class="status-tag pill-off" title="Not checked on YouTube yet">${c.pushed_count || 0} sent · checking…${q}</span> ${yt}`;
            return `<span class="status-tag pill-off">${q ? 'queued' + q : 'not submitted'}</span>`;
        })()}</td>
        <td><button class="btn btn-secondary btn-sm" data-c="${escapeHtml(c.crate)}" onclick="scPush(null, [this.dataset.c])">⬆ Submit</button></td>
    </tr>`).join('') : '<tr><td colspan="6" style="color:var(--text-muted);padding:1rem;text-align:center;">No Show / Chart crates yet — press “Build / rebuild”.</td></tr>';
    const parts = [];
    if (st.building) parts.push(`🔨 building: ${st.build_step || '…'}`);
    if (st.pushing) {
        const left = st.queue.length;
        const etaH = Math.round(((st.target - st.found) + left * (st.max_tracks || 100)) * 0.6 / 3600 * 10) / 10;
        parts.push(`⬆ submitting ${st.current_crate || ''} — ${st.found}/${st.target} songs found (${st.searched} searched)`);
        parts.push(st.waiting ? `⏳ ${st.waiting}` : '● talking to YouTube');
        parts.push(`${left} playlist${left === 1 ? '' : 's'} waiting · ${st.requests_last_hour} YouTube requests in the last hour (${st.pace}) · roughly ${etaH} h to go`);
    }
    if (!parts.length) parts.push(`${rows.length} of ${all.length} crates · ${all.filter(c => c.youtube_url).length} on YouTube · press ⬆ Submit on a crate or a group`);
    document.getElementById('scStatus').innerHTML = parts.map(p => `<div>${escapeHtml(p)}</div>`).join('');
    const log = document.getElementById('scLog');
    log.textContent = (d.log || []).join('\n') || 'No activity yet.';
    log.scrollTop = log.scrollHeight;
    clearTimeout(scTimer);
    if ((st.building || st.pushing) && window.currentTab === 'playlist_sync') scTimer = setTimeout(loadShowChartCrates, 3000);   // F-05: off the tab the badge comes from App.status 'crates'
}
document.addEventListener('DOMContentLoaded', () => setTimeout(loadShowChartCrates, 3000));   // sidebar badge

async function scBuild() {
    await fetch('/api/crates/build', { method: 'POST' });
    showToast('Building Show and Chart crates from the library…');
    setTimeout(loadShowChartCrates, 1500);
}
// ⟳ Sync all: one manager for every crate (export_sync/crate_builder.py api_crates_sync_all)
async function scSyncAll() {
    const max = parseInt(document.getElementById('scMax').value, 10) || 100;
    const d = await (await fetch('/api/crates/sync_all', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ max_tracks: max }) })).json();
    showToast(d.started ? '⟳ Syncing every crate — only what is missing goes to YouTube' : (d.note || 'Already syncing'));
    scPlanPoll();
}
async function scPlanPoll(reload = true) {
    const el = document.getElementById('scPlan'); if (!el) return;
    try {
        const d = await (await fetch('/api/crates/sync_all')).json();
        el.textContent = (d.running ? '⟳ syncing · ' : '') + `${d.queue} to sync · ${d.up_to_date} up to date · ${d.locked} chart years locked until the new year`
            + (d.log && d.log.length ? ' · ' + d.log[d.log.length - 1].slice(6) : '');
        if (d.running) setTimeout(scPlanPoll, 4000); else if (reload) loadShowChartCrates();
    } catch (e) {}
}
// ✎ chart playlist names: "APK" → APK 1958 … pushed to the YouTube playlists in place (crate_builder.rename_chart_playlists)
async function scChartNamePoll() {
    const inp = document.getElementById('scChartName'); if (!inp) return;
    try {
        const d = await (await fetch('/api/crates/rename_charts')).json();
        if (document.activeElement !== inp && !inp.dataset.edited) inp.value = (d.prefix || '').trim();
        const st = d.status || {};
        if (st.running) {
            document.getElementById('scPlan').textContent = `✎ renaming chart + station playlists on YouTube · ${st.done} of ${st.total}`;
            setTimeout(scChartNamePoll, 3000);
        } else if (inp.dataset.waiting) {
            delete inp.dataset.waiting; delete inp.dataset.edited;
            showToast(`✎ ${st.done} of ${st.total} chart + station playlists renamed` + (st.errors.length ? ` · ${st.errors.length} failed (see log)` : ''));
            loadShowChartCrates();
        }
    } catch (e) {}
}
async function scRenameCharts() {
    const inp = document.getElementById('scChartName');
    const name = (inp.value || '').trim();
    if (!name) { showToast('Give the chart playlists a name first'); return; }
    if (!confirm(`Rename the chart-year and station playlists on YouTube to “${name} <year>” and “${name} <frequency> <city>” (e.g. ${name} 1985, ${name} 107.1 Toronto)?`)) return;
    const r = await fetch('/api/crates/rename_charts', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ prefix: name + ' ' }) });
    const d = await r.json();
    if (!r.ok) { showToast(d.error || 'Rename failed'); return; }
    showToast(d.started ? `✎ Renaming ${d.status.total} chart + station playlists on YouTube…` : 'A rename is already running');
    inp.dataset.waiting = '1';
    scChartNamePoll();
}
document.addEventListener('input', e => { if (e.target.id === 'scChartName') e.target.dataset.edited = '1'; });
document.addEventListener('DOMContentLoaded', () => setTimeout(scChartNamePoll, 3200));

async function scPush(group, crates) {
    const max = parseInt(document.getElementById('scMax').value, 10) || 100;
    const body = group ? { group, max_tracks: max } : { crates, max_tracks: max };
    const d = await (await fetch('/api/crates/push', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) })).json();
    showToast(d.queued ? `⬆ ${d.queued.length} playlist${d.queued.length > 1 ? 's' : ''} queued for YouTube (every song, 100 per round, gentle pace)` : (d.error || 'Nothing to submit'));
    setTimeout(loadShowChartCrates, 1500);
}
