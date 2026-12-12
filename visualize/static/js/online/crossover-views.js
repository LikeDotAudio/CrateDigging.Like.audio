/* ✳️ Crossovers — Charts, Radio and Awards as one scatter each (core/crossover-plot.js):
     ✳️ Charts Crossover  songs: across = how many continents' charts, up = chart appearances; loops = home continent
     ✳️ Radio Crossover   songs: across = how many stations played it, up = plays; loops = home station (or country)
     ✳️ Awards Crossover  artists: across = how many different awards won, up = wins; loops = home region
   Data: /api/charts/overlap?all=1, /api/radio/overlap (every station), /api/awards/overlap?all=1 — the same answers
   on library.like.audio. Addresses: #/tab/chartscross, #/tab/radiocross, #/tab/awardscross */
(function () {
    const $ = id => document.getElementById(id);
    const esc = s => (window.escapeHtml ? escapeHtml(s ?? '') : String(s ?? ''));
    const KINDS = {
        chartscross: { title: '✳️ Charts Crossover', colour: '#38bdf8', what: 'songs',
            sub: 'Every song on the world\'s charts. Further right = charting on more continents; higher = more chart appearances. Each dashed loop rings the songs whose home continent it is.',
            opts: [['period', 'Period', [['month', 'This month'], ['week', 'This week'], ['year', 'This year'], ['all', 'All time']]]] },
        radiocross: { title: '✳️ Radio Crossover', colour: '#f4902c', what: 'songs',
            sub: 'Every song the stations played. Further right = played on more stations; higher = more plays. Each dashed loop rings the songs whose home station (most plays) it is.',
            opts: [['days', 'Days', [['7', 'Last 7 days'], ['1', 'Today'], ['3', 'Last 3 days'], ['30', 'Last 30 days']]],
                   ['by', 'Loops by', [['station', 'Home station'], ['country', 'Country']]]] },
        awardscross: { title: '✳️ Awards Crossover', colour: '#facc15', what: 'artists',
            sub: 'Every award-winning artist. Further right = won more different awards; higher = more wins. Each dashed loop rings the artists whose wins are mostly from that region.',
            opts: [['era', 'Years', [['', 'All years'], ['2000', 'Since 2000'], ['2015', 'Since 2015'], ['1990-1999', '1990s'], ['1980-1989', '1980s']]]] },
    };
    let kind = null, model = null, hidden = new Set(), loading = 0;

    function opt(name) { const el = $('xoOpt_' + name); return el ? el.value : ''; }

    window.xoLoad = async function (k) {
        if (k && k !== kind) { kind = k; hidden = new Set(); buildControls(); }
        const K = KINDS[kind], my = ++loading;
        $('xoSvg').innerHTML = `<text x="500" y="330" text-anchor="middle" fill="currentColor" opacity=".5" font-size="18">Finding the crossovers…</text>`;
        try {
            model = await (kind === 'chartscross' ? loadCharts : kind === 'radiocross' ? loadRadio : loadAwards)();
        } catch (e) {
            if (my === loading) $('xoSvg').innerHTML = `<text x="500" y="330" text-anchor="middle" fill="#f87171" font-size="16">Could not load: ${esc(e.message)}</text>`;
            return;
        }
        if (my !== loading) return;
        const cross = model.points.filter(p => p.x > 1).length;
        $('xoSub').textContent = `${K.sub}  ·  ${model.points.length.toLocaleString()} ${K.what}, ${cross.toLocaleString()} cross over${model.note ? ' · ' + model.note : ''}`;
        xoDraw();
    };

    function buildControls() {
        const K = KINDS[kind];
        $('xoTitle').textContent = K.title; $('xoTitle').style.color = K.colour;
        const saved = window.ViewUrl && ViewUrl.tab() === kind;
        $('xoOpts').innerHTML = K.opts.map(([n, label, list]) => `<label>${label} <select id="xoOpt_${n}">${list.map(([v, t]) =>
            `<option value="${v}" ${saved && ViewUrl.get(n) === v ? 'selected' : ''}>${t}</option>`).join('')}</select></label>`).join('')
            + `<label>Show <select id="xoShow"><option value="all">Everything</option><option value="cross">Crossovers only (2+)</option><option value="missing">Missing from my library</option></select></label>
               <input id="xoQ" type="search" class="search-input" placeholder="Find…">`;
        K.opts.forEach(([n]) => $('xoOpt_' + n).onchange = () => { if (window.ViewUrl) ViewUrl.set(kind, { [n]: opt(n) }); xoLoad(); });
        $('xoShow').onchange = xoDraw;
        $('xoQ').oninput = () => { const q = $('xoQ').value.toLowerCase().trim(); const m = q && model && model.points.find(p => p.label.toLowerCase().includes(q) || (p.sub || '').toLowerCase().includes(q)); CrossoverPlot.focus($('xoSvg'), m ? m.key : null); };
    }

    // ---------------------------------------------------------------- the three data sources → points
    async function getJSON(u) { const r = await fetch(u); if (!r.ok) throw new Error('HTTP ' + r.status); return r.json(); }

    async function loadCharts() {
        const d = await getJSON('/api/charts/overlap?' + new URLSearchParams({ group: 'continent', period: opt('period') || 'month', all: '1', limit: '2500' }));
        const region = c => (c.label || '').split(' · ')[0];
        const home = {};                                                   // country → continent, learnt from one-continent songs
        d.songs.forEach(s => { if (s.groups.length === 1) s.charts.forEach(c => { home[region(c)] = s.groups[0]; }); });
        const groups = d.groups.map((g, i) => ({ key: g.key, label: g.label, color: CrossoverPlot.COLOURS[i % CrossoverPlot.COLOURS.length] }));
        const points = d.songs.map(s => {
            const tally = {};
            s.charts.forEach(c => { const g = home[region(c)]; if (g && s.groups.includes(g)) tally[g] = (tally[g] || 0) + 1; });
            const g = Object.keys(tally).sort((a, b) => tally[b] - tally[a])[0] || s.groups[0];
            const countries = [...new Set(s.charts.map(region))];
            return { key: s.key, label: s.title, sub: s.artist, x: s.groups.length, y: s.n_charts, group: g, hot: s.groups.length >= 3, in_library: s.in_library,
                     dots: s.groups, meta: `${s.groups.length} continent${s.groups.length > 1 ? 's' : ''} · ${s.n_charts} charts · best #${s.best_rank}`,
                     tip: `${s.title} — ${s.artist}\n${s.groups.length} continents · ${s.n_charts} chart appearances · best #${s.best_rank}\n${s.groups.join(', ')}\n${countries.slice(0, 12).join(', ')}${countries.length > 12 ? '…' : ''}`,
                     open: () => window.openSongCard && openSongCard({ title: s.title, artist: s.artist, album: s.album, artwork: s.artwork,
                         stream_url: s.hdd_path ? `/api/audio/stream?path=${encodeURIComponent(s.hdd_path)}` : '' }) };
        });
        return { groups, points, xLabel: 'Continents it charts on', yLabel: 'Chart appearances', note: `${d.charts_used} charts` };
    }

    async function loadRadio() {
        const days = +(opt('days') || 7), t = new Date(), iso = x => new Date(x - x.getTimezoneOffset() * 6e4).toISOString().slice(0, 10);
        const q = { from: iso(new Date(t - (days - 1) * 864e5)), to: iso(t) };
        const first = await getJSON('/api/radio/overlap?' + new URLSearchParams(q));
        const all = first.groups.map(g => g.key);
        const d = all.length > first.sets.length ? await getJSON('/api/radio/overlap?' + new URLSearchParams({ ...q, sets: all.join(',') })) : first;
        const byCountry = opt('by') === 'country';
        const info = {}; d.groups.forEach(g => { info[g.key] = g; });
        const countryOf = k => (info[k] || {}).kind !== 'station' ? 'CBC Music shows' : (info[k].country === 'US' ? '🇺🇸 US stations' : '🇨🇦 Canadian stations');
        const top = d.groups.slice(0, 11).map(g => g.key);
        const groups = byCountry
            ? ['🇨🇦 Canadian stations', '🇺🇸 US stations', 'CBC Music shows'].map((k, i) => ({ key: k, label: k, color: ['#ef4444', '#2563eb', '#f4902c'][i] }))
            : top.map((k, i) => ({ key: k, label: k + ((info[k] || {}).call ? ` (${info[k].call})` : ''), color: CrossoverPlot.COLOURS[i % CrossoverPlot.COLOURS.length] }))
                 .concat(d.groups.length > 11 ? [{ key: '·other', label: 'Other stations', color: '#64748b' }] : []);
        const points = d.songs.map(s => {
            const h = Object.keys(s.on).sort((a, b) => s.on[b] - s.on[a])[0];
            const g = byCountry ? countryOf(h) : (top.includes(h) ? h : '·other');
            return { key: s.key, label: s.title, sub: s.artist, x: s.stations.length, y: s.plays, group: g, hot: s.stations.length >= 3, in_library: s.in_library,
                     dots: s.stations.map(st => byCountry ? countryOf(st) : (top.includes(st) ? st : '·other')),
                     meta: `${s.stations.length} station${s.stations.length > 1 ? 's' : ''} · ${s.plays} plays`,
                     tip: `${s.title} — ${s.artist}\n${s.stations.length} stations · ${s.plays} plays\n${s.stations.map(st => `${st}: ${s.on[st]}×`).join('\n')}`,
                     open: () => window.openSongCard && openSongCard({ title: s.title, artist: s.artist, stream_url: s.hdd_path ? `/api/audio/stream?path=${encodeURIComponent(s.hdd_path)}` : '' }) };
        });
        return { groups, points, xLabel: 'Stations that played it', yLabel: 'Plays', note: `${d.groups.length} stations · ${q.from} to ${q.to}` };
    }

    async function loadAwards() {
        const era = opt('era'), [yf, yt] = era.includes('-') ? era.split('-') : [era, ''];
        const d = await getJSON('/api/awards/overlap?' + new URLSearchParams({ by: 'family', all: '1', year_from: yf, year_to: yt }));
        const regionOf = {}; d.groups.forEach(g => { regionOf[g.label] = g.region || 'International'; regionOf[g.key] = regionOf[g.label]; });
        const regions = ['Americas', 'Europe', 'Asia & Oceania', 'Africa', 'International'];
        const groups = regions.map((k, i) => ({ key: k, label: k, color: ['#2563eb', '#14b8a6', '#a21caf', '#f59e0b', '#94a3b8'][i] }));
        const points = d.artists.map(a => {
            const tally = {};
            a.wins.forEach(w => { const r = regionOf[w.award] || 'International'; tally[r] = (tally[r] || 0) + 1; });
            const g = Object.keys(tally).sort((x, y) => tally[y] - tally[x])[0] || regionOf[a.groups[0]] || 'International';
            const names = [...new Set(a.wins.map(w => `${w.emoji || '🏆'} ${w.award}`))];
            return { key: a.key, label: a.artist, sub: '', x: a.groups.length, y: a.n_wins, group: g, hot: a.groups.length >= 3, in_library: a.in_library,
                     dots: [...new Set(a.groups.map(f => regionOf[f] || 'International'))],
                     meta: `${a.groups.length} award${a.groups.length > 1 ? 's' : ''} · ${a.n_wins} wins`,
                     tip: `${a.artist}\n${a.groups.length} different awards · ${a.n_wins} wins\n${names.slice(0, 10).join('\n')}`,
                     open: () => window.openArtistCard && openArtistCard(a.artist) };
        });
        return { groups, points, xLabel: 'Different awards won', yLabel: 'Wins', note: d.years ? `${d.years[0]}–${d.years[1]}` : '' };
    }

    // ---------------------------------------------------------------- drawing, legend and the side list
    window.xoDraw = function () {
        if (!model) return;
        const show = $('xoShow').value;
        const pts = model.points.filter(p => !hidden.has(p.group) && (show !== 'cross' || p.x > 1) && (show !== 'missing' || !p.in_library));
        const col = {}; model.groups.forEach(g => { col[g.key] = g.color; });
        CrossoverPlot.draw($('xoSvg'), { points: pts, groups: model.groups.filter(g => !hidden.has(g.key)), xLabel: model.xLabel, yLabel: model.yLabel,
            onItem: k => { const p = pts.find(x => x.key === k); if (p) p.open(); } });
        const n = {}; model.points.forEach(p => { n[p.group] = (n[p.group] || 0) + 1; });
        $('xoLegend').innerHTML = model.groups.filter(g => n[g.key]).map(g => `<button class="wcv-set ${hidden.has(g.key) ? '' : 'on'}" data-g="${esc(g.key)}"
            style="${hidden.has(g.key) ? '' : `border-color:${g.color};color:${g.color}`}"><i style="display:inline-block;width:9px;height:9px;border-radius:50%;border:1.5px dashed ${g.color};background:${g.color}33"></i> ${esc(g.label)} <small>${n[g.key].toLocaleString()}</small></button>`).join('');
        $('xoLegend').querySelectorAll('.wcv-set').forEach(b => b.onclick = () => { hidden.has(b.dataset.g) ? hidden.delete(b.dataset.g) : hidden.add(b.dataset.g); xoDraw(); });
        const top = pts.filter(p => p.x > 1).sort((a, b) => b.x - a.x || b.y - a.y).slice(0, 30);
        $('xoKey').innerHTML = `<div class="wcv-key-title">Biggest crossovers</div>` + (top.length ? top.map((p, i) => `<button class="wcv-key-row" data-k="${esc(p.key)}">
            <span class="wcv-key-n">${i + 1}</span><span class="wcv-key-txt"><b>${esc(p.label)}</b><span>${p.sub ? esc(p.sub) + ' · ' : ''}${esc(p.meta)}</span></span>
            <span style="flex:0 0 auto;max-width:60px;line-height:7px">${[...new Set(p.dots)].map(g => `<i style="display:inline-block;width:6px;height:6px;border-radius:50%;margin:0 1px;background:${col[g] || '#64748b'}"></i>`).join('')}</span>
            ${p.in_library ? '<span class="rv-have" title="In your library">✓</span>' : ''}</button>`).join('') : '<div style="opacity:.6;padding:.4rem">Nothing crosses over here.</div>');
        $('xoKey').querySelectorAll('.wcv-key-row').forEach(r => {
            r.onclick = () => { const p = pts.find(x => x.key === r.dataset.k); if (p) p.open(); };
            r.onmouseenter = () => CrossoverPlot.focus($('xoSvg'), r.dataset.k);
            r.onmouseleave = () => CrossoverPlot.focus($('xoSvg'), null);
        });
    };
})();
