// World Charts: pick a chart (country / source) in the drawer, see its entries with library status.
let wcCharts = [];
let wcEntries = [];
let wcCurrent = null;
let wcPoll = null;

async function loadWorldCharts() {
    try {
        const d = await (await fetch('/api/charts?auto=1')).json();
        wcCharts = d.charts || [];
        const badge = document.getElementById('countChartsBadge');
        if (badge) badge.textContent = wcCharts.length.toLocaleString();
        renderChartList();
        wcShowStatus(d.status);
        if (!wcCurrent) {
            // Canada is the default chart
            const want = window.ViewUrl && ViewUrl.tab() === 'world_charts' && ViewUrl.get('chart');   // the chart in the address
            const first = (want && wcCharts.find(c => c.chart_id === want)) || wcCharts.find(c => c.chart_id === 'apple:ca') || wcCharts[0];
            if (first) openChart(first.chart_id, { auto: true });   // the default chart: don't leave a Venn view
            else document.getElementById('wcTableBody').innerHTML = '<tr><td colspan="8" style="text-align:center;color:var(--text-muted);padding:2rem;">Fetching charts for every region… this takes about a minute the first time.</td></tr>';
        }
    } catch (e) {
        console.warn('charts load failed', e);
    }
}

function wcShowStatus(st) {
    const pill = document.getElementById('wcRefreshPill');
    clearTimeout(wcPoll);
    if (st && st.running) {
        if (pill) { pill.style.display = 'inline-flex'; pill.textContent = `● Updating charts ${st.done}/${st.total}`; }
        wcPoll = setTimeout(loadWorldCharts, 3000);
    } else if (pill) {
        pill.style.display = 'none';
    }
}

function renderChartList() {
    const box = document.getElementById('wcChartTree');
    if (!box) return;
    const q = (document.getElementById('wcChartSearch').value || '').toLowerCase().trim();
    const groups = {};
    // dated weekly charts (past Top 20 / Hot 100 weeks) live in their week pickers, not in the tree
    const dated = id => /:\d{4}-?\d{2}-?\d{2}$/.test(id);
    const wk = document.getElementById('wcTop20Week');
    if (wk) {
        const weeks = wcCharts.filter(c => c.chart_id.startsWith('cbc:top20:')).sort((a, b) => b.chart_id.localeCompare(a.chart_id));
        const keep = wk.value;
        wk.innerHTML = `<option value="">CBC Top 20 week… (${weeks.length})</option>` + weeks.map(c => `<option value="${escapeHtml(c.chart_id)}">${escapeHtml(c.chart_date)} · ${c.entry_count} songs</option>`).join('');
        if (keep) wk.value = keep;
    }
    wcCharts.filter(c => (!dated(c.chart_id) || c.chart_id === wcCurrent) && (!q || `${c.region} ${c.source} ${c.name} ${c.region_code}`.toLowerCase().includes(q)))
        .forEach(c => (groups[c.continent || 'Worldwide'] = groups[c.continent || 'Worldwide'] || []).push(c));
    const order = ['Worldwide', 'North America', 'Latin America & Caribbean', 'Europe', 'Middle East & North Africa', 'Sub-Saharan Africa',
                   'South Asia', 'East Asia', 'Southeast Asia', 'Oceania', 'Central Asia & Caucasus'];
    box.innerHTML = Object.keys(groups).sort((a, b) => (order.indexOf(a) + 99) % 99 - (order.indexOf(b) + 99) % 99).map(g => `
        <div class="wc-group-title">${escapeHtml(g)}</div>
        ${groups[g].map(c => `<div class="wc-chart-node ${wcCurrent === c.chart_id ? 'active' : ''}" data-id="${escapeHtml(c.chart_id)}" onclick="openChart(this.dataset.id)"
                title="${escapeHtml(c.source)} · ${escapeHtml(c.name)} · ${c.entry_count} entries · ${escapeHtml(c.chart_date || '')}">
                <span class="wc-node-name">${escapeHtml(c.region)}${c.source !== 'Apple Music' ? ` · ${escapeHtml(c.name)}` : ''}</span>
                <span class="wc-node-src">${escapeHtml(c.source)}</span></div>`).join('')}
    `).join('') || '<div class="ft-muted">No charts yet.</div>';
}

// the freshness stamp: when this chart was last checked against its site
function wcFreshness(ts) {
    if (!ts) return '';
    const d = new Date(ts * 1000), now = new Date();
    const days = Math.floor((new Date(now.toDateString()) - new Date(d.toDateString())) / 864e5);
    const hm = d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
    const [cls, txt] = days <= 0 ? ['ok', `✅ Fresh today · checked ${hm}`] : days === 1 ? ['mid', `🟡 Checked yesterday ${hm}`] : ['old', `⚠ Checked ${days} days ago`];
    return `<span class="wc-fresh ${cls}" title="Checked against the chart's site ${escapeHtml(d.toLocaleString())}">${txt}</span>`;
}

async function openChart(id, opts) {
    if (window.wcvLeave && !(opts && opts.auto)) wcvLeave();   // picking a chart goes back to the list view
    wcCurrent = id;
    try { localStorage.setItem('wcChart', id); } catch (e) {}
    if (window.ViewUrl) ViewUrl.set('world_charts', { chart: id });   // every chart has its own address
    renderChartList();
    const tb = document.getElementById('wcTableBody');
    tb.innerHTML = '<tr><td colspan="8" style="text-align:center;color:var(--text-muted);padding:2rem;">Loading chart…</td></tr>';
    const d = await (await fetch(`/api/charts/entries?id=${encodeURIComponent(id)}`)).json();
    wcEntries = d.entries || [];
    wcFillFacetFilters();
    const ch = d.chart || {};
    document.getElementById('wcTitle').textContent = `${ch.region || ''} — ${ch.source || ''} ${ch.name || ''}`;
    const have = wcEntries.filter(e => e.in_library).length;
    document.getElementById('wcSubtitle').innerHTML = wcFreshness(ch.fetched_at) + ' ' +
        escapeHtml(`${wcEntries.length} entries · ${have} in your library · chart of ${ch.chart_date || ''}`);
    renderChartEntries();
}

function renderChartEntries() {
    const tb = document.getElementById('wcTableBody');
    const q = (document.getElementById('wcSearch').value || '').toLowerCase().trim();
    const f = document.getElementById('wcHaveFilter').value;
    const maxRank = parseInt(document.getElementById('wcRankFilter').value, 10) || 0;
    const g = document.getElementById('wcGenreFilter').value;
    const y = document.getElementById('wcYearFilter').value;
    const rows = wcEntries.filter(e => (f === 'all' || (f === 'have') === !!e.in_library) &&
                                       (!maxRank || e.rank <= maxRank) &&
                                       (!g || wcGenres(e).includes(g)) &&
                                       (!y || String(wcYear(e)) === y) &&
                                       (!q || `${e.title} ${e.artist} ${e.album}`.toLowerCase().includes(q)));
    if (!rows.length) { tb.innerHTML = '<tr><td colspan="8" style="text-align:center;color:var(--text-muted);padding:2rem;">Nothing matches.</td></tr>'; return; }
    const isYear = wcCurrent === 'billboard:year-number-ones';
    setRowsChunked(tb, rows, e => {
        const x = e.extra || {};
        const info = x.score ? `Ψ ${x.score} · on ${x.charts} chart${x.charts > 1 ? 's' : ''}${(x.places || []).length ? ' · best #' + x.places[0].rank : ''}`
            : x.roundup ? `peak #${x.peak} · ${x.weeks} wk${x.weeks > 1 ? 's' : ''} · ${x.first}${x.last !== x.first ? ' → ' + x.last : ''}`
            : isYear ? `${x.weeks_at_1} wk${x.weeks_at_1 > 1 ? 's' : ''} at #1`
            : (x.peak ? `peak ${x.peak}${x.last_week ? ` · last wk ${x.last_week}` : ' · new'} · ${x.weeks} wks` : '');
        const g = wcGenres(e)[0] || (x.genres && x.genres[0]);   // "Music" is Apple's catch-all: prefer a real genre
        const run = e.run;                                     // 📈 entered · left (or still on) · weeks on · peak
        const fmtD = d => new Date(d + 'T12:00').toLocaleDateString([], { year: 'numeric', month: 'short', day: 'numeric' });
        const runHtml = run ? `<div class="wc-run" title="Its run on this chart — click for the chart-run graph" data-t="${escapeHtml(e.title)}" data-a="${escapeHtml(e.artist)}"
                onclick="event.stopPropagation(); openSongCard({ title: this.dataset.t, artist: this.dataset.a })">📈 <b>${run.weeks} wk${run.weeks > 1 ? 's' : ''}</b> · peak #${run.peak}
                <span>in ${fmtD(run.first)} · ${run.on_now ? '<i class="on">still on</i>' : 'out ' + fmtD(run.last)}</span></div>` : '';
        const infoHtml = (info ? escapeHtml(info) : (g ? App.genreLabel(g) : escapeHtml(x.release_date || ''))) + runHtml;
        const art = e.artwork || `/api/cover?artist=${encodeURIComponent(e.artist || '')}&title=${encodeURIComponent(e.title || '')}`;
        const playable = !!e.hdd_path;
        return `<tr>
            <td style="font-family: var(--font-mono); font-weight: 800; font-size: 1.05rem; color: ${e.in_library ? '#34d399' : '#f87171'};" title="${e.in_library ? 'In your library' : 'Not in your library'}">${e.rank}</td>
            <td><img src="${escapeHtml(art)}" loading="lazy" alt="" title="▶ Play" data-r="${e.rank}" onclick="wcPlay(+this.dataset.r)" style="width: 36px; height: 36px; border-radius: 4px; object-fit: cover; background:#0c0d12; cursor:pointer;" onerror="this.style.visibility='hidden'"></td>
            <td style="min-width: 200px;"><a class="pill-link" style="font-weight:700;cursor:pointer;" data-r="${e.rank}" onclick="wcPlay(+this.dataset.r)" title="${playable ? '▶ Play your copy' : '▶ Play (streams it — not in your library yet)'}">${escapeHtml(e.title)}</a>${App.awardBadge ? App.awardBadge(e.artist, e.title) : ''}
                ${e.url ? `<a href="${escapeHtml(e.url)}" target="_blank" rel="noopener" class="ft-muted" style="margin-left:0.3rem;" title="Open on ${escapeHtml(e.url.includes('deezer') ? 'Deezer' : e.url.includes('youtube') ? 'YouTube Music' : 'Apple Music')}">↗</a>` : ''}</td>
            <td style="min-width: 140px;"><a class="pill-link" style="cursor:pointer;color:inherit;" data-a="${escapeHtml(e.artist)}" onclick="openArtistCard(this.dataset.a)">${escapeHtml(e.artist)}</a></td>
            <td style="color: var(--text-secondary);">${escapeHtml(e.album || '')}</td>
            <td style="font-size: 0.72rem; color: var(--text-muted);">${infoHtml}</td>
            <td>${e.in_library ? `<span class="status-tag status-both">${playable ? '✓ Have file' : '✓ In library (cloud)'}</span>` : '<span class="status-tag pill-off">✗ Missing</span>'}
                ${typeof downloadErrorFlag === 'function' ? downloadErrorFlag(e.artist, e.title) : ''}</td>
            <td><div class="row-tools">${playable
                ? `<button class="btn btn-sm btn-primary" style="background:#10b981;border-color:#059669;" data-r="${e.rank}" onclick="wcPlay(+this.dataset.r)">▶ Play</button>`
                : `<button class="btn btn-sm btn-primary" style="background:#f4902c;border-color:#d97706;color:#000;" data-r="${e.rank}" onclick="wcCart(+this.dataset.r)">🛒 Add to cart</button>`}</div></td>
        </tr>`;
    });
}

// Genre / year of an entry (Apple Music gives genres + release date; "#1 of each year" gives the year)
function wcGenres(e) { return ((e.extra || {}).genres || []).filter(x => x && x !== 'Music'); }
function wcYear(e) {
    const x = e.extra || {};
    return x.year || (x.release_date ? String(x.release_date).slice(0, 4) : '');
}
function wcFillFacetFilters() {
    const gSel = document.getElementById('wcGenreFilter'), ySel = document.getElementById('wcYearFilter');
    const keepG = gSel.value, keepY = ySel.value;
    const gc = {}, yc = {};
    wcEntries.forEach(e => { wcGenres(e).forEach(x => gc[x] = (gc[x] || 0) + 1); const yr = wcYear(e); if (yr) yc[yr] = (yc[yr] || 0) + 1; });
    const gs = Object.keys(gc).sort((a, b) => gc[b] - gc[a]);
    const ys = Object.keys(yc).sort((a, b) => b - a);
    gSel.innerHTML = `<option value="">${gs.length ? 'All genres' : 'No genre data'}</option>` + gs.map(x => `<option value="${escapeHtml(x)}">${App.genreLabel(x)} (${gc[x]})</option>`).join('');
    ySel.innerHTML = `<option value="">${ys.length ? 'All years' : 'No year data'}</option>` + ys.map(x => `<option value="${x}">${x} (${yc[x]})</option>`).join('');
    gSel.disabled = !gs.length; ySel.disabled = !ys.length;
    if (gs.includes(keepG)) gSel.value = keepG;
    if (ys.includes(keepY)) ySel.value = keepY;
}

function wcTrack(e) {
    const vid = (e.extra || {}).video_id || '';
    return { title: e.title, artist: e.artist, album: e.album || '', cover_url: e.artwork || '',
             stream_url: e.hdd_path
                 ? `/api/audio/stream?path=${encodeURIComponent(e.hdd_path)}&title=${encodeURIComponent(e.title)}&artist=${encodeURIComponent(e.artist)}`
                 : `/api/audio/stream?artist=${encodeURIComponent(e.artist)}&title=${encodeURIComponent(e.title)}${vid ? '&video_id=' + encodeURIComponent(vid) : ''}` };
}
// Click a song: play it (your copy, or a stream when you don't have it) and carry on down the chart from there
function wcPlay(rank) {
    const i = wcEntries.findIndex(e => e.rank === rank);
    if (i >= 0) startPlaybackQueue(wcEntries.map(wcTrack), i);
}
function wcPlayAll() {
    if (window.wcvActive && wcvActive()) return wcvPlayAll();
    const list = wcEntries.filter(e => e.hdd_path);
    if (!list.length) { showToast('You have none of these songs yet — use 🛒 Add missing to cart'); return; }
    startPlaybackQueue(list.map(wcTrack), 0);
}
function wcCart(rank) {
    const e = wcEntries.find(x => x.rank === rank);
    const ch = wcCharts.find(c => c.chart_id === wcCurrent) || {};
    if (e) addToDownloadCart({ artist: e.artist, title: e.title, album: e.album || '', video_id: (e.extra || {}).video_id || '',
        reason: `Chart: ${ch.region || ''} ${ch.name || ''} #${e.rank}` });
}
async function wcAddMissingToCart() {
    if (window.wcvActive && wcvActive()) return wcvAddMissing();
    const ch = wcCharts.find(c => c.chart_id === wcCurrent) || {};
    const items = wcEntries.filter(e => !e.in_library).map(e => ({ artist: e.artist, title: e.title, album: e.album || '',
        video_id: (e.extra || {}).video_id || '',          // YouTube Music charts: the exact video, no search needed
        reason: `Chart: ${ch.region || ''} ${ch.name || ''} #${e.rank}` }));
    if (!items.length) { showToast('You already have every song on this chart'); return; }
    await fetch('/api/download_cart/add', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ items }) });
    showToast(`🛒 ${items.length} missing songs added to the Download Cart — press "Download all" there to start`);
    if (typeof loadDownloadCart === 'function') loadDownloadCart();
}
async function wcRefresh() {
    const d = await (await fetch('/api/charts/refresh', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' })).json();
    showToast(d.started ? '🌍 Updating every chart in the background…' : 'Charts are already updating');
    wcShowStatus(d.status);
}
async function wcHostRefresh() {
    // the site's cron checks every chart at midnight and noon; this queues a run now (picked up within 5 minutes)
    try {
        const d = await (await fetch('/api/hosted/refresh', { method: 'POST' })).json();
        showToast(d.queued ? '🛰 library.like.audio will check every chart within 5 minutes' : ('Could not ask the site: ' + (d.error || '?')));
    } catch (e) { showToast('Could not reach library.like.audio'); }
}
// ---- Roundups: top songs of a decade / year / month from the weekly series
let wcPeriods = null;
async function wcFillRoundupPeriods(changed) {
    if (!wcPeriods) {
        try { wcPeriods = await (await fetch('/api/charts/periods')).json(); } catch (e) { return; }
    }
    const series = document.getElementById('wcRuSeries').value;
    const months = Object.keys((wcPeriods[series] || {}).months || {});
    const dSel = document.getElementById('wcRuDecade'), ySel = document.getElementById('wcRuYear'), mSel = document.getElementById('wcRuMonth');
    if (!changed) {
        const decades = [...new Set(months.map(m => m.slice(0, 3) + '0'))].sort().reverse();
        dSel.innerHTML = '<option value="">All time</option>' + decades.map(d => `<option value="${d}">${d}s</option>`).join('');
        if (decades.length) dSel.value = decades[0];
    }
    if (!changed || changed === 'decade') {
        const d = dSel.value;
        const years = [...new Set(months.filter(m => !d || m.startsWith(d.slice(0, 3))).map(m => m.slice(0, 4)))].sort().reverse();
        ySel.innerHTML = `<option value="">${d ? 'Whole decade' : 'Every year'}</option>` + years.map(y => `<option value="${y}">${y}</option>`).join('');
    }
    const y = ySel.value;
    const MN = ['Jan','Feb','Mar','Apr','May','Jun','Jul','Aug','Sep','Oct','Nov','Dec'];
    const ms = months.filter(m => y && m.startsWith(y)).map(m => m.slice(5, 7)).sort();
    mSel.innerHTML = '<option value="">Whole year</option>' + ms.map(m => `<option value="${m}">${MN[+m - 1]}</option>`).join('');
    mSel.disabled = !y;
}
async function wcShowRoundup() {
    const q = new URLSearchParams({ series: document.getElementById('wcRuSeries').value, decade: document.getElementById('wcRuDecade').value,
        year: document.getElementById('wcRuYear').value, month: document.getElementById('wcRuMonth').value, top: document.getElementById('wcRuTop').value });
    const tb = document.getElementById('wcTableBody');
    tb.innerHTML = '<tr><td colspan="8" style="text-align:center;color:var(--text-muted);padding:2rem;">Building roundup…</td></tr>';
    const d = await (await fetch(`/api/charts/roundup?${q}`)).json();
    if (d.error) { showToast(d.error); return; }
    wcCurrent = d.chart.chart_id;
    wcEntries = d.entries || [];
    wcFillFacetFilters();
    document.getElementById('wcTitle').textContent = `${d.chart.source} — ${d.chart.name}`;
    document.getElementById('wcSubtitle').textContent = `${wcEntries.length} songs from ${d.chart.weeks_in_period} weekly charts · ${wcEntries.filter(e => e.in_library).length} in your library · ranked by best position, then weeks on the chart`;
    renderChartList();
    renderChartEntries();
}
document.addEventListener('DOMContentLoaded', () => setTimeout(() => wcFillRoundupPeriods(), 2500));

async function wcImportTop20History() {
    await fetch('/api/charts/cbc_top20_history', { method: 'POST' });
    showToast('🏆 Importing every CBC Music Top 20 countdown (charts + radio playlogs)…');
    const prog = document.getElementById('wcTop20Progress');
    const tick = async () => {
        let st;
        try { st = await (await fetch('/api/charts/cbc_top20_history')).json(); } catch (e) { return setTimeout(tick, 4000); }
        if (prog) prog.textContent = st.running ? `(${st.done}/${st.total})` : '';
        if (st.running) return setTimeout(tick, 3000);
        showToast(`🏆 Top 20 history imported: ${st.done} episodes${st.errors.length ? `, ${st.errors.length} failed` : ''}`);
        loadWorldCharts();
    };
    tick();
}

async function wcLoadHot100Week() {
    const date = document.getElementById('wcHot100Date').value.trim();
    const d = await (await fetch('/api/charts/hot100_week', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ date }) })).json();
    if (!d.success) { showToast(d.error || 'Could not load that week'); return; }
    await loadWorldCharts();
    openChart(d.chart_id);
}

document.addEventListener('DOMContentLoaded', () => {
    fetch('/api/charts').then(r => r.json()).then(d => {
        const b = document.getElementById('countChartsBadge');
        if (b) b.textContent = (d.charts || []).length.toLocaleString();
    }).catch(() => {});
});
