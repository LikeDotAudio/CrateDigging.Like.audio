/* ⭕ Radio Venn — songs played on more than one station, for any number of stations.
   Past four sets circles can't show every overlap, so the stations sit on a ring and each song is placed between the
   stations that played it (pulled toward the ones that played it most): one station → beside it, every station →
   the middle. The timeline picks the days (today on the right). Address: #/tab/radio_venn?from=&to=&sets=a,b,c */
(function () {
    const $ = id => document.getElementById(id);
    const esc = s => (window.escapeHtml ? escapeHtml(s ?? '') : String(s ?? ''));
    const COL = ['#f4902c', '#38bdf8', '#a78bfa', '#34d399', '#f472b6', '#facc15', '#f87171', '#22d3ee', '#c084fc', '#4ade80', '#fb923c', '#60a5fa', '#e879f9', '#a3e635'];
    let data = null, chosen = null, tl = null, loading = 0, shown = [];
    const iso = d => d.toISOString().slice(0, 10);

    window.rvLoad = async function () {
        if (!tl && window.LogTimeline) {
            const u = window.ViewUrl && ViewUrl.tab() === 'radio_venn', t = new Date();
            const asDate = v => new Date(v.length > 10 ? v : v + 'T00:00');
            tl = LogTimeline.mount($('rvTimeline'), {                // radio logs: a month back, today by the hour
                min: new Date(t - 30 * 864e5), unit: 'hour',
                from: u && ViewUrl.get('from') ? asDate(ViewUrl.get('from')) : new Date(t - 7 * 864e5),
                to: u && ViewUrl.get('to') ? asDate(ViewUrl.get('to')) : t,
                onChange: () => { if (window.ViewUrl) ViewUrl.set('radio_venn', { from: tl.get().fromISO, to: tl.get().toISO }); rvLoad(); } });
            if (u && ViewUrl.get('sets')) chosen = ViewUrl.get('sets').split(',').filter(Boolean);
        }
        const my = ++loading, w = tl.get();
        $('rvSvg').innerHTML = '<text x="500" y="340" text-anchor="middle" fill="currentColor" opacity=".5" font-size="18">Comparing the stations…</text>';
        const q = new URLSearchParams({ from: w.fromISO, to: w.toISO, sets: (chosen || []).join(',') });
        let d;
        try { d = await (await fetch('/api/radio/overlap?' + q)).json(); } catch (e) { return; }
        if (my !== loading) return;
        data = d; chosen = d.sets.map(s => s.key);
        if (window.ViewUrl) ViewUrl.set('radio_venn', { sets: chosen.join(',') });
        $('rvSub').textContent = `${d.total.toLocaleString()} songs on ${chosen.length} stations · ${d.crossovers.toLocaleString()} played on 2+ · ${String(d.from).replace('T', ' ')} to ${String(d.to).replace('T', ' ')}`;
        renderSets(); rvDraw();
    };

    function renderSets() {
        const groups = data.groups;
        const chip = g => { const i = chosen.indexOf(g.key);
            return `<button class="wcv-set ${i >= 0 ? 'on' : ''}" data-k="${esc(g.key)}" style="${i >= 0 ? `border-color:${COL[i % COL.length]};color:${COL[i % COL.length]}` : ''}">${i >= 0 ? '●' : '○'} ${esc(g.label)}${g.call ? ` <span class="rw-call">${esc(g.call)}</span>` : ''} <small>${g.plays.toLocaleString()}</small></button>`; };
        const top = groups.filter((g, i) => i < 8 || chosen.includes(g.key)), rest = groups.filter(g => !top.includes(g));
        const pick = c => groups.filter(g => g.kind === 'station' && (g.country || 'CA') === c).map(g => g.key).slice(0, 14);
        $('rvSets').innerHTML = `<span class="wcv-sets-title">Stations on the ring (pick 2–14)</span>
            <div class="rv-pickall"><button class="btn btn-secondary btn-sm" data-c="CA">🇨🇦 All Canadian</button><button class="btn btn-secondary btn-sm" data-c="US">🇺🇸 All USA</button></div>${top.map(chip).join('')}`
            + (rest.length ? `<details class="awv-more"><summary>+${rest.length} more</summary>${rest.map(chip).join('')}</details>` : '');
        $('rvSets').querySelectorAll('.rv-pickall button').forEach(b => b.onclick = () => {   // every live station of one country
            const ks = pick(b.dataset.c); if (ks.length >= 2) { chosen = ks; rvLoad(); }
        });
        $('rvSets').querySelectorAll('.wcv-set').forEach(b => b.onclick = () => {
            const k = b.dataset.k, i = chosen.indexOf(k);
            if (i >= 0) { if (chosen.length > 2) chosen.splice(i, 1); } else { if (chosen.length >= 14) chosen.shift(); chosen.push(k); }
            rvLoad();
        });
    }

    window.rvDraw = function () {
        if (!data) return;
        const show = $('rvShow').value, q = ($('rvQ').value || '').toLowerCase().trim();
        shown = data.songs.filter(s => (show !== 'cross' || s.stations.length > 1) && (show !== 'missing' || !s.in_library) &&
                                       (!q || `${s.title} ${s.artist}`.toLowerCase().includes(q)));
        if (!shown.length && show !== 'all' && data.songs.length) {            // nothing crosses over: show everything
            $('rvShow').value = 'all';
            if (window.showToast) showToast('Nothing crosses over here — showing every song');
            return rvDraw();
        }
        const n = chosen.length, cx = 500, cy = 340, R = 270;
        const anchor = chosen.map((k, i) => { const a = -Math.PI / 2 + i * 2 * Math.PI / n; return [cx + R * Math.cos(a), cy + R * Math.sin(a)]; });
        const top = shown.slice(0, 20), num = {};
        top.forEach((s, i) => { num[s.key] = i + 1; });
        const cells = {};                                                      // songs with the same stations share a spot
        const pos = shown.slice(0, 1500).map(s => {
            let x = 0, y = 0, w = 0;
            s.stations.forEach(st => { const i = chosen.indexOf(st), p = s.on[st] || 1; x += anchor[i][0] * p; y += anchor[i][1] * p; w += p; });
            x /= w; y /= w;
            if (s.stations.length === 1) { x = cx + (x - cx) * 0.78; y = cy + (y - cy) * 0.78; }   // inside the ring, beside its station
            const c = Math.round(x / 18) + ':' + Math.round(y / 18), k = (cells[c] = (cells[c] || 0) + 1) - 1;
            const ang = k * 2.399963, rad = 7.5 * Math.sqrt(k);                // golden-angle spiral: no dot hides another
            return { s, x: x + rad * Math.cos(ang), y: y + rad * Math.sin(ang) };
        });
        const reach = s => s.stations.length;
        const fill = s => $('rvColour').value === 'library' ? (s.in_library ? '#34d399' : '#f87171')
            : reach(s) >= 5 ? '#c084fc' : reach(s) === 4 ? '#f87171' : reach(s) === 3 ? '#fb923c' : reach(s) === 2 ? '#facc15' : '#64748b';
        let svg = `<circle cx="${cx}" cy="${cy}" r="${R}" fill="none" stroke="currentColor" stroke-opacity=".12" stroke-dasharray="4 6"/>`;
        anchor.forEach(([x, y], i) => {
            const col = COL[i % COL.length], lx = cx + (x - cx) * 1.13, ly = cy + (y - cy) * 1.13;
            svg += `<line x1="${cx}" y1="${cy}" x2="${x}" y2="${y}" stroke="${col}" stroke-opacity=".12"/><circle cx="${x}" cy="${y}" r="9" fill="${col}"/>
                <text x="${lx}" y="${ly + 4}" text-anchor="${lx < cx - 20 ? 'end' : lx > cx + 20 ? 'start' : 'middle'}" fill="${col}" font-size="15" font-weight="700">${esc(chosen[i])}</text>`;
        });
        pos.forEach(({ s, x, y }) => {
            svg += `<g class="rv-dot" data-k="${esc(s.key)}"><circle cx="${x.toFixed(1)}" cy="${y.toFixed(1)}" r="${num[s.key] ? 7 : 5}" fill="${fill(s)}" stroke="${s.in_library ? '#10b981' : 'rgba(0,0,0,.4)'}" stroke-width="${s.in_library ? 1.6 : 1}">
                <title>${esc(s.title)} — ${esc(s.artist)}\n${s.stations.map(st => `${st}: ${s.on[st]}×`).join('\n')}</title></circle>${num[s.key] ? `<text x="${x.toFixed(1)}" y="${(y + 3).toFixed(1)}" text-anchor="middle" font-size="8" font-weight="800" fill="#000">${num[s.key]}</text>` : ''}</g>`;
        });
        if (shown.length > 1500) svg += `<text x="${cx}" y="${cy + R + 50}" text-anchor="middle" fill="currentColor" opacity=".5" font-size="12">+${(shown.length - 1500).toLocaleString()} more songs (narrow the days or the stations)</text>`;
        $('rvSvg').innerHTML = svg;
        const open = s => s && window.openSongCard && openSongCard({ title: s.title, artist: s.artist, stream_url: s.hdd_path ? `/api/audio/stream?path=${encodeURIComponent(s.hdd_path)}` : '' });
        $('rvSvg').querySelectorAll('.rv-dot').forEach(g => g.onclick = () => open(shown.find(s => s.key === g.dataset.k)));
        const miss = top.filter(s => !s.in_library);
        $('rvKey').innerHTML = `<div class="wcv-key-title" style="display:flex;justify-content:space-between;align-items:center;gap:.4rem">Most-shared songs
            ${miss.length ? `<span class="rv-cart rv-cart-all" role="button" title="Put every song of this list that isn't in your library into the Download Cart">🛒 Add ${miss.length} missing</span>` : ''}</div>` + top.map((s, i) => `<button class="wcv-key-row" data-k="${esc(s.key)}">
            <span class="n">${i + 1}</span><span class="tx"><b>${esc(s.title)}</b><br><small>${esc(s.artist)} · ${s.stations.length} station${s.stations.length > 1 ? 's' : ''} · ${s.plays}×</small></span>
            <span>${s.stations.map(st => `<i style="display:inline-block;width:7px;height:7px;border-radius:50%;background:${COL[chosen.indexOf(st) % COL.length]}"></i>`).join('')}</span>
            ${s.in_library ? '<span class="rv-have" title="In your library">✓</span>' : `<span class="rv-cart" role="button" data-k="${esc(s.key)}" title="Add to the Download Cart">🛒</span>`}</button>`).join('');
        const toCart = async (list, el) => {                     // songs not in the library → the Download Cart
            const items = list.map(s => ({ artist: s.artist, title: s.title, album: '', reason: `Radio Venn: ${s.stations.length} stations, ${s.plays} plays` }));
            try {
                const d = await (await fetch('/api/download_cart/add', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ items }) })).json();
                if (window.showToast) showToast(d.read_only ? (d.error || "🔒 Can't be done remotely") : `🛒 ${items.length === 1 ? `“${items[0].title}”` : items.length + ' songs'} added to the Download Cart`);
                if (!d.read_only) (el ? [el] : [...$('rvKey').querySelectorAll('.rv-cart:not(.rv-cart-all)')]).forEach(x => { x.textContent = '✓ In cart'; x.classList.add('done'); });
                if (typeof loadDownloadCart === 'function') loadDownloadCart();
            } catch (e) { if (window.showToast) showToast('Could not add to the cart: ' + e.message); }
        };
        $('rvKey').querySelectorAll('.rv-cart').forEach(c => c.onclick = ev => {
            ev.stopPropagation();
            if (c.classList.contains('done')) return;
            if (c.classList.contains('rv-cart-all')) { toCart(miss); c.textContent = '✓ In cart'; c.classList.add('done'); }
            else toCart([top.find(s => s.key === c.dataset.k)].filter(Boolean), c);
        });
        $('rvKey').querySelectorAll('.wcv-key-row').forEach(r => {
            r.onclick = () => open(shown.find(s => s.key === r.dataset.k));
            r.onmouseenter = () => $('rvSvg').querySelectorAll('.rv-dot').forEach(g => g.style.opacity = g.dataset.k === r.dataset.k ? 1 : .15);
            r.onmouseleave = () => $('rvSvg').querySelectorAll('.rv-dot').forEach(g => g.style.opacity = '');
        });
        $('rvLegend').innerHTML = ($('rvColour').value === 'library' ? '🟢 in your library · 🔴 missing' : '🟣 5+ stations · 🔴 4 · 🟠 3 · 🟡 2 · ⚫ 1 · a green ring = in your library')
            + ` · ${shown.length.toLocaleString()} songs · click a dot or a name for its song card`;
    };
})();
