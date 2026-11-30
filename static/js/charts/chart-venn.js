/* ⭕ Chart crossover Venn — World Charts tab.
   Which songs are on more than one of the world's charts this month (or week / year), drawn as a Venn of 1–4 circles.
   Circles = sources, continents, countries or single charts (filters choose); every song is a coloured emoji dot in the
   area of the circles it is in; click a dot for its song card (play it, or 🛒 add it to the library via the cart).
   Data: GET /api/charts/overlap (functions/online/chart_overlap.py). */
(function () {
    const W = 1000, H = 620, STEP = 17;
    const SET_COLOURS = ['#f472b6', '#38bdf8', '#facc15', '#4ade80'];
    let data = null, chosen = [], shown = [], activeMask = null, loading = 0, tl = null, useTl = false;
    const esc = s => (window.escapeHtml ? escapeHtml(s) : String(s ?? ''));
    const $ = id => document.getElementById(id);

    // ------------------------------------------------------------ shapes (same maths for drawing and for "is inside")
    function shapes(n) {
        if (n <= 1) return [{ cx: 500, cy: 310, rx: 250, ry: 250, rot: 0 }];
        if (n === 2) return [{ cx: 385, cy: 310, rx: 235, ry: 235, rot: 0 }, { cx: 615, cy: 310, rx: 235, ry: 235, rot: 0 }];
        if (n === 3) return [{ cx: 405, cy: 235, rx: 205, ry: 205, rot: 0 }, { cx: 595, cy: 235, rx: 205, ry: 205, rot: 0 },
                             { cx: 500, cy: 400, rx: 205, ry: 205, rot: 0 }];
        const k = 0.8, oy = 300;                          // four ellipses: every one of the 15 areas exists
        const raw = [[-70, 79, 60], [-6, 0, 60], [6, 0, -60], [70, 79, -60]];
        return raw.map(([dx, dy, rot]) => ({ cx: 500 + dx * k, cy: oy + dy * k, rx: 315 * k, ry: 165 * k, rot }));
    }
    function inside(s, x, y) {
        const a = s.rot * Math.PI / 180, dx = x - s.cx, dy = y - s.cy;
        const u = dx * Math.cos(a) + dy * Math.sin(a), v = -dx * Math.sin(a) + dy * Math.cos(a);
        return (u / s.rx) ** 2 + (v / s.ry) ** 2 <= 1;
    }
    function slots(sh) {                               // grid points binned by the set of shapes they are in
        const bins = {};
        for (let x = STEP / 2; x < W; x += STEP) for (let y = STEP / 2; y < H; y += STEP) {
            let m = 0;
            sh.forEach((s, i) => { if (inside(s, x, y)) m |= 1 << i; });
            // keep a small margin from the edges so dots don't sit on the outlines
            if (m && sh.every(s => { const e = inside(s, x, y), e2 = inside({ ...s, rx: s.rx - 7, ry: s.ry - 7 }, x, y); return e === e2 || !e; }))
                (bins[m] = bins[m] || []).push([x, y]);
        }
        Object.values(bins).forEach(pts => {                // fill from the middle of each area outward
            const cx = pts.reduce((a, p) => a + p[0], 0) / pts.length, cy = pts.reduce((a, p) => a + p[1], 0) / pts.length;
            pts.forEach(p => p.push((p[0] - cx) ** 2 + (p[1] - cy) ** 2));
            pts.sort((a, b) => a[2] - b[2]);
            pts.centre = [cx, cy];
        });
        return bins;
    }

    // ------------------------------------------------------------ colours
    function dot(s) {
        const mode = $('wcvColour').value;
        if (mode === 'rank') return s.best_rank <= 10 ? '🟣' : s.best_rank <= 20 ? '🔵' : s.best_rank <= 40 ? '🟢' : '🟡';
        if (mode === 'reach') return s.n_charts >= 15 ? '🔴' : s.n_charts >= 5 ? '🟠' : s.n_charts >= 2 ? '🟡' : '⚪';
        return s.hdd_path ? '🟢' : s.in_library ? '🔵' : '🔴';
    }
    function legend() {
        const mode = $('wcvColour').value;
        const L = mode === 'rank' ? [['🟣', '#1–10'], ['🔵', '#11–20'], ['🟢', '#21–40'], ['🟡', '#41+']]
            : mode === 'reach' ? [['🔴', '15+ charts'], ['🟠', '5–14'], ['🟡', '2–4'], ['⚪', '1 chart']]
            : [['🟢', 'on this computer'], ['🔵', 'in the library (cloud)'], ['🔴', 'missing — click to add']];
        return L.map(([e, t]) => `<span>${e} ${esc(t)}</span>`).join('');
    }

    // ------------------------------------------------------------ load + draw
    window.wcvLoad = async function (resetSets) {
        if (resetSets) chosen = [];
        const my = ++loading;
        if (!tl && window.LogTimeline && $('wcvTimeline')) {         // ⏳ the timeline: today on the right, years squeezed to the left
            const t = new Date(), p = $('wcvPeriod').value, u = window.ViewUrl && ViewUrl.tab() === 'chartsvenn';
            const f0 = u && ViewUrl.get('from') ? new Date(ViewUrl.get('from') + 'T00:00') : p === 'week' ? new Date(t - 6 * 864e5)
                     : p === 'year' ? new Date(t.getFullYear(), 0, 1) : p === 'all' ? new Date(1958, 7, 4) : new Date(t.getFullYear(), t.getMonth(), 1);
            const t0 = u && ViewUrl.get('to') ? new Date(ViewUrl.get('to') + 'T00:00') : t;
            tl = LogTimeline.mount($('wcvTimeline'), { min: new Date(1958, 7, 4), from: f0, to: t0, unit: 'day',
                onChange: () => { useTl = true; if (window.ViewUrl) ViewUrl.set('chartsvenn', { from: tl.get().fromISO, to: tl.get().toISO }); wcvLoad(); } });
            useTl = !!(u && ViewUrl.get('from'));
        }
        const q = new URLSearchParams({ period: useTl ? 'all' : $('wcvPeriod').value, group: $('wcvGroup').value, region: $('wcvRegion').value,
                                        top: $('wcvTop').value, sets: chosen.join(',') });
        if (useTl && tl) { q.set('from', tl.get().fromISO); q.set('to', tl.get().toISO); }
        $('wcvSvg').innerHTML = `<text x="500" y="310" text-anchor="middle" fill="currentColor" opacity="0.5" font-size="18">Comparing the world's charts…</text>`;
        try {
            const d = await (await fetch('/api/charts/overlap?' + q)).json();
            if (my !== loading) return;
            data = d; chosen = d.sets.map(s => s.key); activeMask = null;
            if (window.ViewUrl) ViewUrl.set('chartsvenn', { sets: chosen.join(',') });
            const sub = $('wcSubtitle');
            if (sub) sub.textContent = `${d.charts_used} charts · ${d.entries_used.toLocaleString()} chart places · ${d.songs.length.toLocaleString()} songs${d.since ? ' · from ' + d.since : ''}${d.until ? ' to ' + d.until : ''}`;
            renderSets(); wcvDraw();
        } catch (e) {
            $('wcvSvg').innerHTML = `<text x="500" y="310" text-anchor="middle" fill="#f87171" font-size="16">Could not load: ${esc(e.message)}</text>`;
        }
    };

    function renderSets() {
        const box = $('wcvSets');
        box.innerHTML = `<span class="wcv-sets-title">Circles (pick 1–4):</span>` + data.groups.slice(0, 40).map(g => {
            const i = chosen.indexOf(g.key);
            const on = i >= 0;
            return `<button class="wcv-set ${on ? 'on' : ''}" data-k="${esc(g.key)}" style="${on ? `border-color:${SET_COLOURS[i]};color:${SET_COLOURS[i]}` : ''}"
                    title="${g.songs.toLocaleString()} songs">${on ? '●' : '○'} ${esc(g.label)} <small>${g.songs.toLocaleString()}</small></button>`;
        }).join('');
        box.querySelectorAll('.wcv-set').forEach(b => b.onclick = () => {
            const k = b.dataset.k, i = chosen.indexOf(k);
            if (i >= 0) { if (chosen.length > 1) chosen.splice(i, 1); }
            else { if (chosen.length >= 4) chosen.shift(); chosen.push(k); }
            wcvLoad();
        });
    }

    window.wcvDraw = function () {
        if (!data) return;
        const show = $('wcvShow').value, q = ($('wcvSearch').value || '').toLowerCase().trim();
        shown = data.songs.filter(s => (show !== 'cross' || (s.mask & (s.mask - 1))) && (show !== 'missing' || !s.in_library) &&
                                       (!q || `${s.title} ${s.artist}`.toLowerCase().includes(q)));
        if (!shown.length && show !== 'all' && data.songs.length) {   // nothing crosses over: show everything instead
            $('wcvShow').value = 'all';
            if (window.showToast) showToast('Nothing crosses over here — showing every song');
            return wcvDraw();
        }
        const top = shown.slice(0, 20), num = {};          // the key beside the diagram: the 20 biggest crossovers
        top.forEach((s, i) => { num[s.key] = i + 1; });
        const sh = shapes(chosen.length), bins = slots(sh);
        const byMask = {};
        shown.forEach(s => (byMask[s.mask] = byMask[s.mask] || []).push(s));
        let svg = sh.map((s, i) => `<ellipse cx="${s.cx}" cy="${s.cy}" rx="${s.rx}" ry="${s.ry}" transform="rotate(${s.rot} ${s.cx} ${s.cy})"
                    fill="${SET_COLOURS[i]}" fill-opacity="0.07" stroke="${SET_COLOURS[i]}" stroke-width="2" stroke-opacity="0.8"/>`).join('');
        // set names, at the middle of the area only that set covers
        sh.forEach((s, i) => {
            const pts = bins[1 << i];
            const c = pts ? pts.centre : [s.cx, s.cy];
            const lbl = (data.sets[i] || {}).label || '';
            svg += `<text x="${c[0]}" y="${Math.max(18, (pts ? Math.min(...pts.map(p => p[1])) : s.cy - s.ry) - 6)}" text-anchor="middle"
                    font-size="15" font-weight="700" fill="${SET_COLOURS[i]}" class="wcv-setlabel">${esc(lbl.length > 34 ? lbl.slice(0, 33) + '…' : lbl)}</text>`;
        });
        Object.entries(byMask).forEach(([m, songs]) => {
            const pts = bins[m] || [];
            const room = pts.length;
            const fits = songs.length > room ? room - 1 : songs.length;
            for (let i = 0; i < fits; i++) {
                const s = songs[i], [x, y] = pts[i];
                const n = num[s.key];
                svg += `<g class="wcv-dot${n ? ' wcv-keyed' : ''}" data-k="${esc(s.key)}"><text x="${x}" y="${y + 5}" text-anchor="middle" font-size="13">${dot(s)}</text>` +
                       (n ? `<text x="${x + 7}" y="${y - 3}" class="wcv-num" font-size="9" text-anchor="middle">${n}</text>` : '') +
                       `<title>${n ? n + '. ' : ''}${esc(s.title)} — ${esc(s.artist)} · best #${s.best_rank} · ${s.n_charts} chart${s.n_charts > 1 ? 's' : ''}</title></g>`;
            }
            if (songs.length > fits && room) {
                const [x, y] = pts[room - 1];
                svg += `<text x="${x}" y="${y + 5}" text-anchor="middle" font-size="12" font-weight="700" class="wcv-more" data-m="${m}" fill="currentColor">+${songs.length - fits}<title>${songs.length - fits} more — click to list them</title></text>`;
            }
            if (pts.centre) svg += `<text x="${pts.centre[0]}" y="${pts.centre[1]}" class="wcv-count" data-m="${m}" text-anchor="middle" font-size="11">${songs.length}</text>`;
        });
        const svgEl = $('wcvSvg');
        svgEl.setAttribute('viewBox', `0 0 ${W} ${H}`);
        svgEl.innerHTML = svg;
        try {                                              // zoom to what is drawn, so the diagram fills its space
            const bb = svgEl.getBBox(), pad = 14;
            if (bb.width > 50) svgEl.setAttribute('viewBox', `${bb.x - pad} ${bb.y - pad} ${bb.width + 2 * pad} ${bb.height + 2 * pad}`);
        } catch (e) { /* hidden: keep the full canvas */ }
        renderKey(top);
        $('wcvSvg').querySelectorAll('.wcv-dot').forEach(el => el.onclick = () => openCard(el.dataset.k));
        $('wcvSvg').querySelectorAll('.wcv-more, .wcv-count').forEach(el => el.onclick = () => { activeMask = +el.dataset.m; renderList(); });
        $('wcvLegend').innerHTML = legend() + `<span class="wcv-hint">Click a dot for the song · click a number to list that area</span>`;
        renderList();
    };

    function renderKey(top) {
        const box = $('wcvKey');
        if (!box) return;
        box.innerHTML = `<div class="wcv-key-title">Top ${top.length} crossovers</div>` + (top.map((s, i) => {
            const areas = data.sets.map((st, j) => s.mask & (1 << j) ? `<i style="background:${SET_COLOURS[j]}" title="${esc(st.label)}"></i>` : '').join('');
            return `<button class="wcv-key-row" data-k="${esc(s.key)}"><span class="wcv-key-n">${i + 1}</span>${dot(s)}
                <span class="wcv-key-txt"><b>${esc(s.title)}</b><span>${esc(s.artist)}</span></span>
                <span class="wcv-key-meta"><span class="wcv-key-areas">${areas}</span><small>${s.n_charts} charts · #${s.best_rank}</small></span></button>`;
        }).join('') || '<div class="wcv-empty">No songs match.</div>');
        const svgEl = $('wcvSvg');
        box.querySelectorAll('.wcv-key-row').forEach(r => {
            const k = r.dataset.k;
            r.onclick = () => openCard(k);
            r.onmouseenter = () => svgEl.querySelectorAll('.wcv-dot').forEach(d => d.classList.toggle('wcv-hot', d.dataset.k === k));
            r.onmouseleave = () => svgEl.querySelectorAll('.wcv-hot').forEach(d => d.classList.remove('wcv-hot'));
        });
    }

    function maskLabel(m) {
        return data.sets.filter((s, i) => m & (1 << i)).map(s => s.label).join(' ∩ ') || '—';
    }
    function renderList() {
        const box = $('wcvList');
        const list = activeMask == null ? shown.filter(s => s.mask & (s.mask - 1)).slice(0, 60) : shown.filter(s => s.mask === activeMask);
        const title = activeMask == null ? `Biggest crossovers (${shown.filter(s => s.mask & (s.mask - 1)).length.toLocaleString()} songs in 2+ circles)`
            : `${maskLabel(activeMask)} only — ${list.length.toLocaleString()} songs`;
        box.innerHTML = `<div class="wcv-list-title">${esc(title)} ${activeMask != null ? '<button class="btn btn-secondary btn-sm" id="wcvListReset">show biggest crossovers</button>' : ''}</div>
            <div class="wcv-list">${list.slice(0, 400).map(s => `<button class="wcv-item" data-k="${esc(s.key)}">${dot(s)} <b>${esc(s.title)}</b> <span>${esc(s.artist)}</span> <small>#${s.best_rank} · ${s.n_charts} charts</small></button>`).join('') || '<span class="wcv-empty">No songs here.</span>'}</div>`;
        box.querySelectorAll('.wcv-item').forEach(b => b.onclick = () => openCard(b.dataset.k));
        const r = $('wcvListReset'); if (r) r.onclick = () => { activeMask = null; renderList(); };
    }

    // ------------------------------------------------------------ song card
    function cardEl() {
        let m = $('wcvCard');
        if (m) return m;
        m = document.createElement('div');
        m.id = 'wcvCard'; m.className = 'modal-overlay';
        m.innerHTML = '<div class="modal-card wcv-card"></div>';
        m.addEventListener('click', e => { if (e.target === m) m.style.display = 'none'; });
        document.body.appendChild(m);
        return m;
    }
    function track(s) {
        return { title: s.title, artist: s.artist, album: s.album || '', cover_url: s.artwork || '',
                 stream_url: `/api/audio/stream?path=${encodeURIComponent(s.hdd_path)}&title=${encodeURIComponent(s.title)}&artist=${encodeURIComponent(s.artist)}` };
    }
    function openCard(key) {
        const s = data && data.songs.find(x => x.key === key);
        if (!s) return;
        const m = cardEl(), card = m.querySelector('.wcv-card');
        const art = s.artwork || `/api/cover?artist=${encodeURIComponent(s.artist)}&title=${encodeURIComponent(s.title)}`;
        const where = data.sets.map((st, i) => `<span class="wcv-chip" style="border-color:${SET_COLOURS[i]};${s.mask & (1 << i) ? `color:${SET_COLOURS[i]}` : 'opacity:.35'}">${s.mask & (1 << i) ? '●' : '○'} ${esc(st.label)}</span>`).join('');
        const status = s.hdd_path ? '🟢 On this computer' : s.in_library ? '🔵 In your library (cloud)' : '🔴 Not in your library yet';
        card.innerHTML = `
            <div class="modal-header"><div><h3 style="color:var(--accent-blue);">${dot(s)} ${esc(s.title)}</h3>
                <div style="color:var(--text-secondary);font-size:.9rem;">${esc(s.artist)}${s.album ? ' · ' + esc(s.album) : ''}</div></div>
                <button class="close-btn" id="wcvCardClose">&times;</button></div>
            <div class="wcv-card-body">
                <img src="${esc(art)}" alt="" onerror="this.src='/api/cover?artist=${encodeURIComponent(s.artist)}&title=${encodeURIComponent(s.title)}'">
                <div>
                    <div class="wcv-status">${status}</div>
                    <div class="wcv-stats">Best position <b>#${s.best_rank}</b> · on <b>${s.n_charts}</b> chart${s.n_charts > 1 ? 's' : ''}</div>
                    <div class="wcv-chips">${where}</div>
                </div>
            </div>
            <div class="wcv-charts">${s.charts.slice(0, 24).map(c => `<span><b>#${c.rank}</b> ${esc(c.label)}</span>`).join('')}${s.n_charts > 24 ? `<span>… ${s.n_charts - 24} more</span>` : ''}</div>
            <div class="wcv-actions">
                ${s.hdd_path ? '<button class="btn btn-primary btn-sm" id="wcvPlay">▶ Play</button>' : ''}
                ${s.in_library ? '' : '<button class="btn btn-primary btn-sm" id="wcvAdd" style="background:linear-gradient(135deg,#f4902c,#d97706);border:none;">🛒 Add to library</button>'}
                ${s.video_id ? `<a class="btn btn-secondary btn-sm" target="_blank" rel="noopener" href="https://music.youtube.com/watch?v=${esc(s.video_id)}">▶ YouTube Music ↗</a>` : ''}
            </div>`;
        m.style.display = 'flex';
        $('wcvCardClose').onclick = () => { m.style.display = 'none'; };
        const p = $('wcvPlay'); if (p) p.onclick = () => startPlaybackQueue([track(s)], 0);
        const a = $('wcvAdd');
        if (a) a.onclick = async () => {
            a.disabled = true; a.textContent = 'Adding…';
            try {
                await addToDownloadCart({ artist: s.artist, title: s.title, album: s.album || '', video_id: s.video_id || '',
                                          reason: `Chart crossover: ${s.n_charts} charts, best #${s.best_rank}` });
                a.textContent = '✓ In the Download Cart';
            } catch (e) { a.disabled = false; a.textContent = '🛒 Add to library'; }
        };
    }

    // ------------------------------------------------------------ list / venn switch
    const charts = () => (typeof wcCharts !== 'undefined' ? wcCharts : []);
    function toggle(venn) {
        $('wcVennView').style.display = venn ? 'block' : 'none';
        $('wcTableWrap').style.display = venn ? 'none' : '';
        $('wcViewList').className = 'btn btn-sm ' + (venn ? 'btn-secondary' : 'btn-primary');
        $('wcViewVenn').className = 'btn btn-sm ' + (venn ? 'btn-primary' : 'btn-secondary');
    }
    // the header's "Add missing to cart" / "Play what I have" act on the songs the Venn shows while it is open
    window.wcvActive = () => !!($('wcVennView') && $('wcVennView').style.display !== 'none' && data);
    window.wcvAddMissing = async function () {
        const items = shown.filter(s => !s.in_library).map(s => ({ artist: s.artist, title: s.title, album: s.album || '', video_id: s.video_id || '',
                                                                 reason: `Chart crossover: ${s.n_charts} charts, best #${s.best_rank}` }));
        if (!items.length) { toggleMsg('You already have every song shown'); return; }
        if (!confirmBig(items.length)) return;
        await fetch('/api/download_cart/add', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ items }) });
        toggleMsg(`🛒 ${items.length} songs added to the Download Cart`);
    };
    window.wcvPlayAll = function () {
        const list = shown.filter(s => s.hdd_path);
        if (!list.length) { toggleMsg('None of the songs shown are on this computer yet'); return; }
        startPlaybackQueue(list.map(track), 0);
    };
    const toggleMsg = m => (window.showToast ? showToast(m) : alert(m));
    const confirmBig = n => n < 200 || window.confirm(`Add ${n} songs to the Download Cart?`);
    window.wcvPeriodPicked = function () {                 // the period menu moves the timeline too
        const t = new Date(), p = $('wcvPeriod').value;
        useTl = false;
        if (tl) tl.set(p === 'week' ? new Date(t - 6 * 864e5) : p === 'year' ? new Date(t.getFullYear(), 0, 1) : p === 'all' ? new Date(1958, 7, 4)
                       : new Date(t.getFullYear(), t.getMonth(), 1), t);
        if (window.ViewUrl) ViewUrl.set('chartsvenn', { from: '', to: '' });
        wcvLoad();
    };
    window.wcvLeave = () => { if ($('wcVennView') && $('wcVennView').style.display !== 'none') toggle(false); };   // a chart was picked
    const VURL = { period: 'wcvPeriod', group: 'wcvGroup', region: 'wcvRegion', top: 'wcvTop', show: 'wcvShow', colour: 'wcvColour', q: 'wcvSearch' };
    window.wcSetView = function (mode) {
        const venn = mode === 'venn';
        toggle(venn);
        if (venn) {
            $('wcTitle').textContent = "Where the world's charts cross over";
            fillRegions();
            if (window.ViewUrl) {                       // the Venn's own address: #/tab/chartsvenn?top=…&region=…&sets=a,b
                ViewUrl.restore('chartsvenn', VURL); ViewUrl.bind('chartsvenn', VURL);
                const s = ViewUrl.get('sets');
                if (s && !chosen.length && ViewUrl.tab() === 'chartsvenn') chosen = s.split(',').filter(Boolean);
            }
            if (!data) wcvLoad();
            else wcvDraw();
        } else if (typeof openChart === 'function' && typeof wcCurrent !== 'undefined' && wcCurrent) openChart(wcCurrent);
        try { localStorage.setItem('wcView', mode); } catch (e) {}
    };
    function fillRegions() {
        const sel = $('wcvRegion');
        if (sel.options.length > 1 || !charts().length) return;
        const conts = [...new Set(charts().map(c => c.continent).filter(Boolean))].sort();
        const countries = [...new Map(charts().filter(c => c.region_code && c.region_code !== 'world').map(c => [c.region_code, c.region])).entries()]
            .sort((a, b) => a[1].localeCompare(b[1]));
        sel.innerHTML = '<option value="">The whole world</option>' +
            `<optgroup label="Continents">${conts.map(c => `<option value="${esc(c)}">${esc(c)}</option>`).join('')}</optgroup>` +
            `<optgroup label="Countries">${countries.map(([cc, n]) => `<option value="${esc(cc)}">${esc(n)}</option>`).join('')}</optgroup>`;
    }
})();
