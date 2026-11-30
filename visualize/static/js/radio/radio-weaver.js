/* 🧵 Radio Weaver — every station on one timeline, like tracks in Pro Tools: one lane per station, one clip per play at
   the moment it aired. Mouse wheel zooms around the pointer, drag pans, double-click fits the window; hover a clip and
   every play of that song on every station lights up, joined by a thread. The timeline under it picks the days.
   Address: #/tab/radio_weaver?from=&to=&sets=a,b,c */
(function () {
    const $ = id => document.getElementById(id);
    const esc = s => (window.escapeHtml ? escapeHtml(s ?? '') : String(s ?? ''));
    const COL = ['#f4902c', '#38bdf8', '#a78bfa', '#34d399', '#f472b6', '#facc15', '#f87171', '#22d3ee', '#c084fc', '#4ade80', '#fb923c', '#60a5fa', '#e879f9', '#a3e635', '#94a3b8', '#fda4af'];
    const LANE = 21, RULER = 30, LABEL = 120, CLIP_MS = 3.5 * 60e3, GAP = 15;   // GAP: the labelled space above each style group
    const STYLES = ['Alternative', 'Rock', 'Classic Rock', 'Classic Hits', 'Pop / CHR', 'Hot AC', 'AC', 'Indie / Public', ''];
    let styleOf = {};
    const HID = 12;                                          // a switched-off lane folds to a thin row (its name stays: click to show it again)
    const LH = l => (on || []).includes(l) ? LANE : HID;
    const newStyle = (shown, j) => j === 0 || styleOf[shown[j]] !== styleOf[shown[j - 1]];
    // the top of lane i: the heights above it, and a labelled gap where each style starts
    function LY(i, shown) {
        let y = RULER;
        for (let j = 0; j <= Math.min(i, shown.length - 1); j++) { if (newStyle(shown, j)) y += GAP; if (j < i) y += LH(shown[j]); }
        return y;
    }
    // the lane names are the show / hide switches (one lane, or a whole style by its label)
    function toggleLanes(names) {
        const all = names.every(n => on.includes(n));
        on = all ? on.filter(x => !names.includes(x)) : [...new Set([...on, ...names])];
        on = lanes.filter(l => on.includes(l));
        if (window.ViewUrl) ViewUrl.set(TAB(), { sets: on.length === lanes.length ? '' : on.join(',') });
        renderSets(); if (topOn) buildTop(); rwDraw();
    }
    function labelAt(mx, my) {                                // a lane name or a style label under the pointer (left column)
        if (mx > LABEL) return null;
        for (let j = 0; j < lanes.length; j++) {
            const y = LY(j, lanes);
            if (newStyle(lanes, j) && my >= y - GAP && my < y) return { style: styleOf[lanes[j]] || '' };
            if (my >= y && my < y + LH(lanes[j])) return { lane: lanes[j] };
        }
        return null;
    }
    let tl = null, data = null, lanes = [], on = null, view = null, hover = null, loading = 0;
    // Filters ▸ Genres: every genre on, except Holiday (remembered per browser)
    let gOff = new Set(['Holiday']);
    try { const g = JSON.parse(localStorage.getItem('rwGenresOff') || 'null'); if (Array.isArray(g)) gOff = new Set(g); } catch (e) {}
    const gOf = p => p[6] || 'Other';
    const shown = p => on.includes(p[0]) && !gOff.has(gOf(p));
    const GENRES = ['Rock', 'Alternative', 'Pop', 'Hip-Hop', 'Soul/R&B', 'Electronic', 'Folk/Country', 'Metal', 'Punk', 'Jazz', 'Blues', 'Reggae/Ska',
                    'Classical', 'Soundtrack', 'Ambient', 'World/International', 'Spoken/Podcast', 'Other', 'Holiday'];
    function renderGenres() {
        const el = $('rwGenres'); if (!el || !data) return;
        const n = {}; data.plays.forEach(p => { if (on.includes(p[0])) n[gOf(p)] = (n[gOf(p)] || 0) + 1; });
        const list = GENRES.filter(g => n[g]).concat(Object.keys(n).filter(g => !GENRES.includes(g)));
        el.innerHTML = list.map(g => `<label class="rw-type"><input type="checkbox" data-g="${esc(g)}" ${gOff.has(g) ? '' : 'checked'}>
            <span>${g === 'Holiday' ? '🎄 ' : ''}${esc(g)}</span><small>${n[g].toLocaleString()}</small></label>`).join('')
            || '<span class="ft-muted" style="font-size:.75rem">No plays in this window.</span>';
        el.querySelectorAll('input').forEach(c => c.onchange = () => {
            if (c.checked) gOff.delete(c.dataset.g); else gOff.add(c.dataset.g);
            try { localStorage.setItem('rwGenresOff', JSON.stringify([...gOff])); } catch (e) {}
            if (topOn) buildTop(); rwDraw();
        });
    }
    let topOn = true, top = [], topHover = null;              // the Top list is on by default (the button turns it off)
    const colourOf = {};                                     // song key → its cover's dominant colour

    // 🔝 the 20 most-played songs in the window, each joined across the stations in its cover's colour
    window.rwToggleTop = function () {
        topOn = !topOn;
        $('rwTopBtn').classList.toggle('btn-primary', topOn); $('rwTopBtn').classList.toggle('btn-secondary', !topOn);
        $('rwTopN').disabled = !topOn;
        $('rwTop').hidden = !topOn;
        if (topOn) buildTop(); else renderYears();
        rwDraw();
    };
    // ⬇ GET top: the Top songs into the Download Cart (the cart skips what is already in the library)
    window.rwGetTop = async function () {
        if (!topOn) rwToggleTop();
        if (!top.length) buildTop();
        const items = top.map(t => ({ artist: t.artist, title: t.title, album: '',
            reason: `Radio Weaver top ${top.length}: ${Object.keys(t.st).length} station${Object.keys(t.st).length > 1 ? 's' : ''}, ${t.n} plays` }));
        if (!items.length) return;
        try {
            const d = await (await fetch('/api/download_cart/add', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ items }) })).json();
            if (window.showToast) showToast(d.read_only ? (d.error || "🔒 Can't be done remotely") : `🛒 Top ${items.length} sent to the Download Cart${d.added != null ? ` — ${d.added} new` : ''}`);
            if (typeof loadDownloadCart === 'function') loadDownloadCart();
        } catch (e) {}
    };
    window.rwTopSize = function () { if (topOn) { buildTop(); rwDraw(); } };
    function coverColour(t, done) {
        const img = new Image();
        img.onload = () => {
            try {
                const c = document.createElement('canvas'); c.width = c.height = 16;
                const x = c.getContext('2d'); x.drawImage(img, 0, 0, 16, 16);
                const d = x.getImageData(0, 0, 16, 16).data; let r = 0, g = 0, b = 0, n = 0;
                for (let i = 0; i < d.length; i += 4) {                 // skip near-black / near-white: the colour, not the border
                    const mx = Math.max(d[i], d[i + 1], d[i + 2]), mn = Math.min(d[i], d[i + 1], d[i + 2]);
                    if (mx < 30 || mn > 235) continue;
                    const w = 1 + (mx - mn) / 40; r += d[i] * w; g += d[i + 1] * w; b += d[i + 2] * w; n += w;
                }
                done(n ? `rgb(${Math.round(r / n)},${Math.round(g / n)},${Math.round(b / n)})` : null);
            } catch (e) { done(null); }
        };
        img.onerror = () => done(null);
        img.src = `/api/cover?artist=${encodeURIComponent(t.artist)}&title=${encodeURIComponent(t.title)}`;
    }
    function buildTop() {
        if (!data) return;
        const by = {};
        data.plays.forEach(p => { if (!shown(p)) return; const x = by[p.k] = by[p.k] || { k: p.k, title: p[2], artist: p[3], n: 0, st: {}, have: 0 }; x.n++; x.st[p[0]] = (x.st[p[0]] || 0) + 1; if (p[5]) x.have = 1; });
        // across the station logs: songs on the most stations first, then the most plays (one station's repeats don't win)
        const N = parseInt(($('rwTopN') || {}).value, 10) || 20;
        top = Object.values(by).sort((a, b) => Object.keys(b.st).length - Object.keys(a.st).length || b.n - a.n).slice(0, N);
        const FALL = ['#f4902c', '#38bdf8', '#a78bfa', '#34d399', '#f472b6', '#facc15', '#f87171', '#22d3ee', '#c084fc', '#4ade80'];
        top.forEach((t, i) => { t.colour = colourOf[t.k] || FALL[i % FALL.length];
            if (!colourOf[t.k]) coverColour(t, c => { if (c) { colourOf[t.k] = t.colour = c; renderTop(); rwDraw(); } }); });
        renderTop();
        const ask = top.filter(t => t.year === undefined);           // release years, from the MusicBrainz data kept at home
        if (ask.length) fetch('/api/radio/years', { method: 'POST', headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ items: ask.map(t => ({ artist: t.artist, title: t.title })) }) })
            .then(r => r.json()).then(d => { ask.forEach(t => { t.year = (d.years || {})[`${t.artist}|${t.title}`] || null; }); renderTop(); }).catch(() => {});
    }
    function renderYears() {                                  // beside the date and time: the Top's average release year
        const el = $('rwYears'); if (!el) return;
        const ys = top.filter(t => t.year && /^\d{4}/.test(String(t.year))).map(t => ({ y: parseInt(String(t.year).slice(0, 4), 10), n: t.n }));
        if (!topOn || !ys.length) { el.textContent = ''; return; }
        const avg = Math.round(ys.reduce((a, x) => a + x.y, 0) / ys.length);
        const wavg = Math.round(ys.reduce((a, x) => a + x.y * x.n, 0) / ys.reduce((a, x) => a + x.n, 0));
        const age = new Date().getFullYear() - avg;
        el.innerHTML = `📅 Top ${top.length}: average release year <b>${avg}</b> · <b>${wavg}</b> by plays · about ${age} years old <small>(${ys.length} of ${top.length} with a year)</small>`;
    }
    function renderTop() {
        renderYears();
        $('rwTop').style.setProperty('--rows', Math.ceil(top.length / 4));        // 4 columns, read down each one
        $('rwTop').innerHTML = `<div class="wcv-key-title">🔝 Top ${top.length} across the stations in this window <small style="text-transform:none;font-weight:400">(most stations first, then most plays · (99)7p·4s = released 1999, 7 plays on 4 stations · number <b style="color:#34d399">green</b> = in your library, <b style="color:#f87171">red</b> = not)</small></div><div class="rw-top-cols">` + top.map((t, i) => `
            <div class="rw-top-row" data-k="${esc(t.k)}"><span class="n ${t.have ? 'have' : 'miss'}" title="${t.have ? 'In your library' : 'Not in your library'}">${i + 1}</span>
                <img src="/api/cover?artist=${encodeURIComponent(t.artist)}&title=${encodeURIComponent(t.title)}" alt="" loading="lazy" onerror="this.style.visibility='hidden'">
                <span class="tx"><b>${esc(t.title)}</b> <small>${esc(t.artist)}</small></span>
                <span class="pl" title="${t.year ? 'Released ' + esc(t.year) + ' · ' : ''}${t.n} plays on ${Object.keys(t.st).length} station${Object.keys(t.st).length > 1 ? 's' : ''}: ${esc(Object.entries(t.st).map(([k, n]) => k + ' ' + n).join(', '))}">${t.year ? `<b class="yr">(${esc(String(t.year).slice(2))})</b>` : ''}${t.n}p·${Object.keys(t.st).length}s</span></div>`).join('') + '</div>';
        $('rwTop').querySelectorAll('.rw-top-row').forEach(r => {
            r.onmouseenter = () => { topHover = r.dataset.k; rwDraw(); };
            r.onmouseleave = () => { topHover = null; rwDraw(); };
            r.onclick = () => { const t = top.find(x => x.k === r.dataset.k); if (t && window.openSongCard) openSongCard({ title: t.title, artist: t.artist }); };
        });
    }
    const key = p => (String(p[3] || '').split(/,| & | feat\.? | ft\.? /i)[0] + '|' + String(p[2] || '').replace(/\s*[\(\[].*?[\)\]]/g, '')).toLowerCase().replace(/[^a-z0-9|]+/g, '');

    let country = 'CA';
    const TAB = () => country === 'US' ? 'radio_weaver_usa' : 'radio_weaver';
    window.rwLoad = async function () {
        const want = (typeof currentTab !== 'undefined' && currentTab === 'radio_weaver_usa') ? 'US' : 'CA';
        if (want !== country) { country = want; on = null; view = null; }       // 🇨🇦 Canada ⇄ 🇺🇸 USA: its own lanes
        if (!tl && window.LogTimeline) {
            const u = window.ViewUrl && ViewUrl.tab() === TAB(), t = new Date();
            const asDate = v => new Date(v.length > 10 ? v : v + 'T00:00');
            let t0 = new Date(t.getFullYear(), t.getMonth(), t.getDate());
            if (t - t0 < 3 * 3600e3) t0 = new Date(t - 12 * 3600e3);    // just after midnight "today" is minutes long: show the last 12 hours
            tl = LogTimeline.mount($('rwTimeline'), {                // a month back at most; today by the hour (Now · Noon · This morning)
                min: new Date(t - 30 * 864e5), unit: 'hour',
                from: u && ViewUrl.get('from') ? asDate(ViewUrl.get('from')) : t0,
                to: u && ViewUrl.get('to') ? asDate(ViewUrl.get('to')) : t,
                onChange: () => { if (window.ViewUrl) ViewUrl.set(TAB(), { from: tl.get().fromISO, to: tl.get().toISO }); view = null; rwLoad(); } });
            if (u && ViewUrl.get('sets')) on = ViewUrl.get('sets').split(',').filter(Boolean);
            wire();
        }
        const my = ++loading, w = tl.get();
        $('rwInfo').textContent = 'Weaving the stations…';
        let d;
        try { d = await (await fetch('/api/radio/weave?' + new URLSearchParams({ from: w.fromISO, to: w.toISO }))).json(); } catch (e) { return; }
        if (my !== loading) return;
        data = d;
        data.plays.forEach(p => { p.k = key(p); });
        lanes = d.lanes.map(l => l.name);
        const kind = {}; d.lanes.forEach(l => { kind[l.name] = l.kind || 'station'; });
        data.kind = kind;
        const ctry = {}; d.lanes.forEach(l => { ctry[l.name] = l.country || 'CA'; styleOf[l.name] = l.style || ''; });
        const so = n => { const i = STYLES.indexOf(styleOf[n] || ''); return i < 0 ? STYLES.length : i; };
        d.lanes.sort((a, b) => so(a.name) - so(b.name) || b.plays - a.plays);      // stations of one style side by side
        lanes = d.lanes.map(l => l.name);
        lanes = lanes.filter(l => kind[l] === 'station' && ctry[l] === country);   // live stations of this country only
        data.lanes = d.lanes.filter(l => kind[l.name] === 'station' && ctry[l.name] === country);
        data.plays = data.plays.filter(p => kind[p[0]] === 'station' && ctry[p[0]] === country);
        if (!on) on = lanes.slice();
        on = on.filter(l => lanes.includes(l)); if (!on.length) on = lanes.slice();
        renderSets();
        if (topOn) buildTop();
        if (!view) rwFit(); else rwDraw();
    };

    function renderSets() {                                   // Filters ▸ Station types: one checkbox per style (the lane names switch single lanes)
        renderGenres();
        const el = $('rwSets'); if (!el || !data) return;
        const styles = [...new Set(lanes.map(l => styleOf[l] || ''))];
        el.innerHTML = styles.map(st => {
            const grp = lanes.filter(l => (styleOf[l] || '') === st), n = grp.filter(l => on.includes(l)).length;
            return `<label class="rw-type"><input type="checkbox" data-st="${esc(st)}" ${n ? 'checked' : ''}${n && n < grp.length ? ' data-part="1"' : ''}>
                <span>${esc(st || 'Other')}</span><small>${n}/${grp.length}</small></label>`;
        }).join('');
        el.querySelectorAll('input[data-part]').forEach(c => { c.indeterminate = true; });
        el.querySelectorAll('input').forEach(c => c.onchange = () => {
            const grp = lanes.filter(l => (styleOf[l] || '') === c.dataset.st);
            on = c.checked ? [...new Set([...on, ...grp])] : on.filter(x => !grp.includes(x));
            on = lanes.filter(l => on.includes(l));
            if (window.ViewUrl) ViewUrl.set(TAB(), { sets: on.length === lanes.length ? '' : on.join(',') });
            renderSets(); if (topOn) buildTop(); rwDraw();
        });
        return;
        $('rwSets').innerHTML = `<span class="wcv-sets-title">Lanes (live stations)</span>` + data.lanes.map((l) => { const i = lanes.indexOf(l.name);
            const sel = on.includes(l.name), c = COL[i % COL.length];
            return `<button class="wcv-set ${sel ? 'on' : ''}" data-k="${esc(l.name)}" style="${sel ? `border-color:${c};color:${c}` : ''}">${sel ? '●' : '○'} ${data.kind[l.name] === 'show' ? '🎙 ' : ''}${esc(l.name)}${l.call ? ` <span class="rw-call">${esc(l.call)}</span>` : ''} <small>${l.plays.toLocaleString()}</small></button>`;
        }).join('');
        $('rwSets').querySelectorAll('.wcv-set').forEach(b => b.onclick = () => {
            const k = b.dataset.k;
            on = on.includes(k) ? on.filter(x => x !== k) : [...on, k];
            if (!on.length) on = [k];
            if (window.ViewUrl) ViewUrl.set(TAB(), { sets: on.length === lanes.length ? '' : on.join(',') });
            renderSets(); if (topOn) buildTop(); rwDraw();
        });
    }

    window.rwFit = function () {
        if (!data) return;
        const w = tl.get();
        view = [w.from.getTime(), Math.max(w.to.getTime(), w.from.getTime() + 36e5)];
        rwDraw();
    };

    function layout() {
        const cv = $('rwCanvas'), shownLanes = lanes.slice();
        const W = cv.parentElement.clientWidth || 1000, H = (shownLanes.length ? LY(shownLanes.length - 1, shownLanes) + LH(shownLanes[shownLanes.length - 1]) : RULER) + 8;
        const dpr = window.devicePixelRatio || 1;
        if (cv.width !== Math.round(W * dpr) || cv.height !== Math.round(H * dpr)) {     // only when the size really changes
            cv.width = Math.round(W * dpr); cv.height = Math.round(H * dpr); cv.style.width = W + 'px'; cv.style.height = H + 'px';
        }
        const ctx = cv.getContext('2d'); ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
        return { cv, ctx, W, H, shownLanes, X: t => LABEL + (t - view[0]) / (view[1] - view[0]) * (W - LABEL - 8) };
    }

    function ticks(span) {                                     // ruler step for the zoom level
        const m = 60e3, h = 60 * m, d = 24 * h;
        return [[5 * m, 'm'], [15 * m, 'm'], [30 * m, 'm'], [h, 'h'], [3 * h, 'h'], [6 * h, 'h'], [12 * h, 'h'], [d, 'd'], [7 * d, 'd'], [30 * d, 'mo'], [365 * d, 'y']]
            .find(([st]) => span / st <= 14) || [365 * d, 'y'];
    }

    window.rwDraw = function () {
        if (!data || !view) return;
        const { ctx, W, H, shownLanes, X } = layout();
        const q = ($('rwQ').value || '').toLowerCase().trim();
        ctx.clearRect(0, 0, W, H);
        ctx.font = '11px system-ui, sans-serif';
        // ruler
        const [step, unit] = ticks(view[1] - view[0]);
        ctx.fillStyle = 'rgba(255,255,255,.03)'; ctx.fillRect(0, 0, W, RULER);
        let t = Math.ceil(view[0] / step) * step;
        if (unit === 'd' || unit === 'mo' || unit === 'y') { const d0 = new Date(view[0]); d0.setHours(0, 0, 0, 0); t = d0.getTime(); while (t < view[0]) t += step; }
        for (; t <= view[1]; t += step) {
            const x = X(t), d = new Date(t);
            ctx.strokeStyle = 'rgba(255,255,255,.08)'; ctx.beginPath(); ctx.moveTo(x, RULER - 8); ctx.lineTo(x, H); ctx.stroke();
            ctx.fillStyle = 'rgba(255,255,255,.55)';
            ctx.fillText(unit === 'y' ? d.getFullYear() : unit === 'mo' ? d.toLocaleDateString([], { month: 'short', year: '2-digit' })
                : unit === 'd' ? d.toLocaleDateString([], { weekday: 'short', month: 'short', day: 'numeric' })
                : d.toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' }), x + 3, 13);
        }
        const now = Date.now();
        if (now > view[0] && now < view[1]) { ctx.strokeStyle = '#ef4444'; ctx.beginPath(); ctx.moveTo(X(now), 0); ctx.lineTo(X(now), H); ctx.stroke(); }
        // lanes
        const pxMs = (W - LABEL - 8) / (view[1] - view[0]);
        const vis = data.plays.filter(p => p[1] + CLIP_MS >= view[0] && p[1] <= view[1] && shown(p));
        shownLanes.forEach((l, i) => {
            const y = LY(i, shownLanes), c = COL[lanes.indexOf(l) % COL.length];
            if (newStyle(shownLanes, i)) {                                       // the style's label, over its group (a switch for all of it)
                const grp = shownLanes.filter(x => styleOf[x] === styleOf[l]), gOn = grp.some(x => on.includes(x));
                ctx.fillStyle = gOn ? 'rgba(255,255,255,.5)' : 'rgba(255,255,255,.25)'; ctx.font = '700 9.5px system-ui, sans-serif';
                ctx.fillText((gOn ? '▾ ' : '▸ ') + (styleOf[l] || 'Other').toUpperCase(), 6, y - 4);
                ctx.strokeStyle = 'rgba(244,144,44,.35)'; ctx.beginPath(); ctx.moveTo(6 + ctx.measureText('▾ ' + (styleOf[l] || 'Other').toUpperCase()).width + 6, y - 7); ctx.lineTo(W, y - 7); ctx.stroke();
            }
            const lit = on.includes(l), nm = l.length > 16 ? l.slice(0, 15) + '…' : l;
            if (lit) {
                ctx.fillStyle = i % 2 ? 'rgba(255,255,255,.015)' : 'rgba(255,255,255,.035)'; ctx.fillRect(0, y, W, LANE);
                ctx.fillStyle = c; ctx.font = '700 11px system-ui, sans-serif'; ctx.fillText('● ' + nm, 6, y + LANE / 2 + 4);
            } else {                                                             // switched off: a thin, dim row
                ctx.fillStyle = 'rgba(255,255,255,.3)'; ctx.font = '9.5px system-ui, sans-serif'; ctx.fillText('○ ' + nm, 6, y + HID / 2 + 3);
            }
        });
        ctx.font = '10px system-ui, sans-serif';
        const hk = hover && hover.k;
        vis.forEach(p => {
            const i = shownLanes.indexOf(p[0]); if (i < 0) return;
            const x = X(p[1]), w = Math.max(2, CLIP_MS * pxMs - 1), y = LY(i, shownLanes) + 3, c = COL[lanes.indexOf(p[0]) % COL.length];
            const match = q && `${p[2]} ${p[3]}`.toLowerCase().includes(q), lit = hk && p.k === hk;
            ctx.globalAlpha = q && !match ? 0.25 : 1;            // hovering never dims the rest: the song itself lights up
            if (p[5] && !lit) {                                // in the library: an outlined box · missing: a filled clip (they stand out)
                ctx.strokeStyle = c; ctx.lineWidth = 1.2; ctx.strokeRect(x + 0.6, y + 0.6, Math.max(1, w - 1.2), LANE - 7.2); ctx.lineWidth = 1;
            } else { ctx.fillStyle = lit ? '#ffffff' : c; ctx.fillRect(x, y, w, LANE - 6); }
            if (w > 46) { ctx.fillStyle = p[5] && !lit ? c : '#000'; ctx.save(); ctx.beginPath(); ctx.rect(x, y, w - 2, LANE - 6); ctx.clip(); ctx.fillText(`${p[2]} — ${p[3]}`, x + 3, y + LANE / 2 + 1); ctx.restore(); }
        });
        ctx.globalAlpha = 1;
        if (topOn && top.length) {                             // each top song: its plays joined across the lanes, in its cover's colour
            top.forEach(t => {
                const same = vis.filter(p => p.k === t.k && shownLanes.includes(p[0]));
                if (!same.length) return;
                ctx.globalAlpha = 0.95; ctx.strokeStyle = t.colour; ctx.fillStyle = t.colour; ctx.lineWidth = topHover === t.k ? 3 : 1.8;
                ctx.beginPath();
                same.forEach((p, j) => { const x = X(p[1]) + 2, y = LY(shownLanes.indexOf(p[0]), shownLanes) + LANE / 2; j ? ctx.lineTo(x, y) : ctx.moveTo(x, y); });
                ctx.stroke();
                same.forEach(p => { ctx.beginPath(); ctx.arc(X(p[1]) + 2, LY(shownLanes.indexOf(p[0]), shownLanes) + LANE / 2, topHover === t.k ? 4 : 3, 0, 7); ctx.fill(); });
            });
            ctx.globalAlpha = 1; ctx.lineWidth = 1;
        }
        if (hk) {                                              // the thread: the same song on every station, in airing order
            const same = vis.filter(p => p.k === hk && shownLanes.includes(p[0]));
            ctx.strokeStyle = 'rgba(255,255,255,.7)'; ctx.lineWidth = 1.5; ctx.beginPath();
            same.forEach((p, j) => { const x = X(p[1]) + 2, y = LY(shownLanes.indexOf(p[0]), shownLanes) + LANE / 2; j ? ctx.lineTo(x, y) : ctx.moveTo(x, y); });
            ctx.stroke(); ctx.lineWidth = 1;
        }
        const f = d => new Date(d).toLocaleString([], { month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' });
        $('rwInfo').textContent = `${vis.length.toLocaleString()} plays in view · ${f(view[0])} → ${f(view[1])}${data.truncated ? ' · (first 40,000 plays — narrow the days for the rest)' : ''}`;
    };

    function at(ev) {                                          // the clip under the pointer (measures only: resizing a canvas wipes it)
        const cv = $('rwCanvas'), r = cv.getBoundingClientRect(), mx = ev.clientX - r.left, my = ev.clientY - r.top;
        const shownLanes = lanes.slice();
        const X = t => LABEL + (t - view[0]) / (view[1] - view[0]) * (r.width - LABEL - 8);
        if (mx < LABEL) return null;
        let i = -1; shownLanes.forEach((l, j) => { const y = LY(j, shownLanes); if (on.includes(l) && my >= y && my < y + LANE) i = j; });
        if (i < 0) return null;
        const pxMs = (r.width - LABEL - 8) / (view[1] - view[0]);
        let best = null;
        data.plays.forEach(p => { if (p[0] !== shownLanes[i] || gOff.has(gOf(p))) return; const x = X(p[1]); if (mx >= x - 2 && mx <= x + Math.max(3, CLIP_MS * pxMs)) best = p; });
        return best;
    }

    function wire() {
        const cv = $('rwCanvas');
        cv.addEventListener('wheel', ev => {                   // Ctrl / ⌘ / Shift + wheel zooms around the pointer; the plain wheel scrolls the page
            if (!view) return;
            if (!(ev.ctrlKey || ev.metaKey || ev.shiftKey)) {
                if (Math.abs(ev.deltaX) > Math.abs(ev.deltaY)) {  // a sideways trackpad swipe pans the time
                    ev.preventDefault(); const ms = ev.deltaX / (cv.getBoundingClientRect().width - LABEL - 8) * (view[1] - view[0]);
                    view = [view[0] + ms, view[1] + ms]; rwDraw();
                }
                return;
            }
            ev.preventDefault();
            const r = cv.getBoundingClientRect(), f = Math.min(1, Math.max(0, (ev.clientX - r.left - LABEL) / (r.width - LABEL - 8)));
            const t = view[0] + f * (view[1] - view[0]), z = ev.deltaY > 0 ? 1.25 : 0.8;
            const span = Math.max(20 * 60e3, Math.min((view[1] - view[0]) * z, 400 * 864e5));
            view = [t - f * span, t + (1 - f) * span]; rwDraw();
        }, { passive: false });
        let drag = null;
        cv.addEventListener('pointerdown', ev => { drag = { x: ev.clientX, v: view.slice(), moved: false }; cv.setPointerCapture(ev.pointerId); });
        cv.addEventListener('pointermove', ev => {
            if (drag) {
                const dx = ev.clientX - drag.x; if (Math.abs(dx) > 3) drag.moved = true;
                const ms = dx / (cv.getBoundingClientRect().width - LABEL - 8) * (drag.v[1] - drag.v[0]);
                view = [drag.v[0] - ms, drag.v[1] - ms]; rwDraw(); return;
            }
            { const r = cv.getBoundingClientRect(); cv.style.cursor = labelAt(ev.clientX - r.left, ev.clientY - r.top) ? 'pointer' : ''; }
            const p = at(ev), tip = $('rwTip');
            if ((p && p.k) !== (hover && hover.k)) { hover = p; rwDraw(); }
            tip.hidden = true;                                 // no floating tooltip: the song lights up on every lane, details on the info line
            if (p) {
                const n = data.plays.filter(x => x.k === p.k).length;
                $('rwInfo').textContent = `${p[2]} — ${p[3]} · ${p[0]} · ${new Date(p[1]).toLocaleString([], { weekday: 'short', hour: 'numeric', minute: '2-digit' })} · played ${n}× in this window${p[5] ? ' · ✓ in your library' : ''}`;
            }
        });
        cv.addEventListener('pointerup', ev => {
            const was = drag; drag = null;
            if (was && !was.moved) {
                const r = cv.getBoundingClientRect(), lb = labelAt(ev.clientX - r.left, ev.clientY - r.top);
                if (lb) { toggleLanes(lb.lane ? [lb.lane] : lanes.filter(l => (styleOf[l] || '') === lb.style)); return; }
                const p = at(ev); if (p && window.openSongCard) openSongCard({ title: p[2], artist: p[3], album: p[4] });
            }
        });
        cv.addEventListener('pointerleave', () => { $('rwTip').hidden = true; if (hover) { hover = null; rwDraw(); } });
        cv.addEventListener('dblclick', () => rwFit());
        new ResizeObserver(() => rwDraw()).observe(cv.parentElement);
    }
})();
