/* library.like.audio — Charts and Awards views (data/charts.json, data/awards.json; built at home). */
(function () {
    const $ = id => document.getElementById(id);
    const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
    const norm = s => String(s || '').toLowerCase().normalize('NFKD').replace(/[̀-ͯ]/g, '');
    let C = null, A = null;
    const links = (...a) => SITE.links(...a);
    SITE.loadCharts = async () => (C = C || await fetch('data/charts.json').then(r => r.json()));
    SITE.loadAwards = async () => {
        if (A) return A;
        A = await fetch('data/awards.json').then(r => r.json());
        try {                                             // the hosted copy (the host refreshes it weekly) wins when it answers
            const d = await fetch('_api/charts.php?action=awards').then(r => r.ok ? r.json() : null);
            const key = {}; Object.entries(A.families).forEach(([k, v]) => { key[v[0]] = k; });
            if (d && d.wins && d.wins.length > 500)
                A.wins = d.wins.map(w => [key[w[0]] || w[0], w[1], +w[2] || null, w[3], w[4] || '', w[5] || '', w[6] || '', w[7] || '', +w[8] ? 1 : 0, w[9] || 'won']);
        } catch (e) {}
        return A;
    };

    // ------------------------------------------------------------ charts (live from the hosted database; the built file is the fallback)
    let LIVE = null;                                      // {chart id: hosted chart row}
    const LIVE_ENTRIES = {};
    async function loadLive() {
        if (LIVE) return LIVE;
        try {
            const d = await fetch('_api/charts.php?action=list').then(r => r.ok ? r.json() : null);
            LIVE = {}; ((d && d.charts) || []).forEach(c => { LIVE[c.chart_id] = c; });
        } catch (e) { LIVE = {}; }
        return LIVE;
    }
    async function liveEntries(ch) {
        const h = LIVE && LIVE[ch.id];
        if (!h || !(+h.fetched_at > +(ch.fetched_at || 0))) return null;    // the built copy is as new
        if (LIVE_ENTRIES[ch.id]) return LIVE_ENTRIES[ch.id];
        try {
            const d = await fetch('_api/charts.php?action=entries&id=' + encodeURIComponent(ch.id)).then(r => r.ok ? r.json() : null);
            if (!d || !d.entries || !d.entries.length) return null;
            let vid = x => { try { return JSON.parse(x || '{}').video_id || ''; } catch (e) { return ''; } };
            return (LIVE_ENTRIES[ch.id] = { date: (d.chart || {}).chart_date, fetched_at: +h.fetched_at,
                entries: d.entries.map(e => [+e.rank, e.title, e.artist, e.url || '', vid(e.extra), e.local_path || '', e.drive_id || '', +e.in_library ? 1 : 0, e.album || '', e.artwork || '', e.extra || '{}']) });
        } catch (e) { return null; }
    }
    // the freshness stamp: when this chart was last checked against its site
    SITE.freshness = function (ts) {
        if (!ts) return '';
        const d = new Date(ts * 1000), now = new Date(), day = 864e5;
        const days = Math.floor((new Date(now.toDateString()) - new Date(d.toDateString())) / day);
        const hm = d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
        if (days <= 0) return `<span class="fresh ok" title="Checked against the chart's site ${esc(d.toLocaleString())}">✅ Fresh today · checked ${hm}</span>`;
        if (days === 1) return `<span class="fresh mid" title="${esc(d.toLocaleString())}">🟡 Checked yesterday ${hm}</span>`;
        return `<span class="fresh old" title="${esc(d.toLocaleString())}">⚠ Checked ${days} days ago</span>`;
    };
    async function charts() {
        await SITE.loadCharts();
        await loadLive();
        if (!$('chartSel').options.length) {
            const groups = {};
            C.charts.forEach((c, i) => (groups[c.continent || 'Worldwide'] = groups[c.continent || 'Worldwide'] || []).push([c, i]));
            $('chartSel').innerHTML = Object.keys(groups).sort().map(g => `<optgroup label="${esc(g)}">${groups[g].map(([c, i]) =>
                `<option value="${i}">${esc(c.region)} · ${esc(c.source)} ${esc(c.name)}</option>`).join('')}</optgroup>`).join('');
            const ca = C.charts.findIndex(c => c.id === 'apple:ca');
            if (ca >= 0) $('chartSel').value = ca;
            $('chartSel').addEventListener('change', () => SITE.saveUrl('charts', { chart: C.charts[+$('chartSel').value].id }));
        }
        const want = SITE.params().get('chart'), wi = want ? C.charts.findIndex(c => c.id === want) : -1;
        if (wi >= 0) $('chartSel').value = wi;
        const base = C.charts[+$('chartSel').value], q = norm($('cq').value), miss = $('cmiss').checked;
        const live = await liveEntries(base);
        const ch = live ? Object.assign({}, base, live) : base;
        const rows = ch.entries.filter(e => (!miss || !e[7]) && (!q || norm(e[1] + ' ' + e[2]).includes(q)));
        const newest = Math.max(...Object.values(LIVE || {}).map(c => +c.fetched_at || 0), ...C.charts.map(c => +c.fetched_at || 0));
        $('chartHead').innerHTML = `${SITE.freshness(ch.fetched_at)} <span class="fresh-all">all charts last checked ${esc(new Date(newest * 1000).toLocaleString([], { dateStyle: 'medium', timeStyle: 'short' }))}</span><br>`
            + esc(`${ch.region} — ${ch.source} ${ch.name} · chart of ${ch.date || ''} · ${ch.entries.filter(e => e[7]).length} of ${ch.entries.length} in your library`);
        const isComp = ch.id === 'composite:world';
        $('chartRows').innerHTML = rows.map(e => {
            const ext = e[4] ? `<a href="https://music.youtube.com/watch?v=${encodeURIComponent(e[4])}" target="_blank" rel="noopener" title="YouTube Music">▶</a>`
                      : e[3] ? `<a href="${esc(e[3])}" target="_blank" rel="noopener" title="Open on ${e[3].includes('apple') ? 'Apple Music' : e[3].includes('deezer') ? 'Deezer' : 'the chart site'}">↗</a>` : '';
            let xs = {}; try { xs = JSON.parse(e[10] || '{}'); } catch (er) {}
            const comp = isComp && xs.score ? `<div class="sub" title="${esc((xs.places || []).map(p => '#' + p.rank + ' ' + p.label).join('\n'))}">Ψ ${xs.score} · on ${xs.charts} charts</div>` : '';
            return `<tr><td class="rank">${e[0]}</td><td class="t"><a class="cl" data-card="song" data-t="${esc(e[1])}" data-a="${esc(e[2])}"><b>${esc(e[1])}</b></a>${comp}</td><td class="a"><a class="cl" data-card="artist" data-a="${esc(e[2])}">${esc(e[2])}</a></td>
                <td class="hide-s">${e[7] ? '<span class="have">✓ in library</span>' : '<span class="miss">—</span>'}</td>${links(e[1], e[2], e[5], e[6], ext)}</tr>`;
        }).join('');
    }

    // ------------------------------------------------------------ awards
    async function awards() {
        if (!$('awFam').options.length) {
            await SITE.loadAwards();
            const n = {}; A.wins.forEach(w => { n[w[0]] = (n[w[0]] || 0) + 1; });
            const REG = ['Americas', 'Europe', 'Asia & Oceania', 'Africa', 'International'];
            $('awFam').innerHTML = REG.map(r => {
                const list = Object.entries(A.families).filter(([k, v]) => n[k] && (v[2] || 'International') === r).sort((a, b) => n[b[0]] - n[a[0]]);
                return list.length ? `<optgroup label="${r}">${list.map(([k, v]) => `<option value="${k}">${v[1]} ${esc(v[0])}${v[3] ? ' · ' + esc(v[3]) : ''} (${n[k].toLocaleString()})</option>`).join('')}</optgroup>` : '';
            }).join('');
            SITE.restore('awards'); fillAw(); SITE.restore('awards');
            $('awFam').addEventListener('change', () => { fillAw(); SITE.saveUrl('awards'); awards(); });
        }
        const f = $('awFam').value, c = $('awCat').value, y = $('awYear').value, q = norm($('aq').value), res = $('awRes').value;
        const rows = A.wins.filter(w => w[0] === f && (!res || (w[9] || 'won') === res) && (!c || w[1] === c) && (!y || (y[0] === 'd' ? (w[2] >= +y.slice(1) && w[2] < +y.slice(1) + 10) : String(w[2]) === y)) && (!q || norm(w[4] + ' ' + w[5] + ' ' + w[1]).includes(q)));
        const nW = rows.filter(w => (w[9] || 'won') === 'won').length;
        $('awHead').textContent = `${nW.toLocaleString()} wins · ${(rows.length - nW).toLocaleString()} nominations · ${rows.filter(w => w[8]).length} songs in your library`;
        $('awRows').innerHTML = rows.slice(0, 1500).map(w => `<tr><td class="yr">${w[2] || ''}</td><td style="font-size:.78rem;color:var(--muted)">${w[9] === 'nominated' ? '<span class="aw-res nom">🎗 nominated</span>' : '<span class="aw-res won">🏆 won</span>'} ${esc(w[1])}</td>
            <td class="t">${w[4] ? `<a class="cl" data-card="${w[3] === 'album' ? 'album' : 'song'}" data-t="${esc(w[4])}" data-a="${esc(w[5])}" data-al="${esc(w[4])}"><b>${esc(w[4])}</b></a> <span class="miss">${w[3] === 'album' ? '💿' : w[3] === 'song' ? '🎵' : ''}</span>` : '<span class="miss">—</span>'}</td>
            <td class="a">${w[5] ? `<a class="cl" data-card="artist" data-a="${esc(w[5])}">${esc(w[5])}</a>` : ''}</td><td class="hide-s">${w[8] ? '<span class="have">✓ in library</span>' : ''}</td>${w[4] ? links(w[4], w[5], w[6], w[7]) : '<td></td>'}</tr>`).join('');
    }
    function fillAw() {
        const f = $('awFam').value, cats = {}, yrs = new Set();
        A.wins.forEach(w => { if (w[0] === f) { cats[w[1]] = (cats[w[1]] || 0) + 1; if (w[2]) yrs.add(w[2]); } });
        $('awCat').innerHTML = '<option value="">All categories</option>' + Object.entries(cats).sort((a, b) => b[1] - a[1]).map(([k, n]) => `<option value="${esc(k)}">${esc(k)} (${n})</option>`).join('');
        const ys = [...yrs].sort((a, b) => b - a), decades = [...new Set(ys.map(y => Math.floor(y / 10) * 10))];
        $('awYear').innerHTML = '<option value="">All years</option>' +
            `<optgroup label="Decades">${decades.map(d => `<option value="d${d}">${d}s</option>`).join('')}</optgroup>` +
            `<optgroup label="Years">${ys.map(y => `<option>${y}</option>`).join('')}</optgroup>`;
    }

    SITE.views.charts = charts;
    SITE.views.awards = awards;
    ['chartSel', 'cmiss'].forEach(id => $(id).addEventListener('change', charts));
    $('cq').addEventListener('input', charts);
    $('awFam').addEventListener('change', () => { fillAw(); awards(); });
    ['awCat', 'awYear'].forEach(id => $(id).addEventListener('change', awards));
    $('aq').addEventListener('input', awards);
})();
