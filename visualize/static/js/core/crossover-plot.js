/* ✳️ CrossoverPlot — a scatter where every dot is a song (or an artist) and dashed loops ring each group's dots,
   like a consultancy "regional clusters" chart. Loops overlap where groups share songs; the right-hand side is
   the crossover zone (the most groups), and the biggest crossovers there get their names written beside them.

   CrossoverPlot.draw(svg, {
       points: [{ key, label, x, y, group, tip, hot }],   x = how many groups (whole number), y = volume (log scale)
       groups: [{ key, label, color }],                    one dashed loop + colour per group (points' home group)
       xLabel, yLabel, labels: 28,                         how many of the biggest crossovers get a name
       onItem(key)                                         click on a dot
   })
   The loop of a group rings the dots whose home it is, after dropping its farthest 10 % (one outlier
   would otherwise stretch the loop over the whole chart). */
(function () {
    const W = 1000, H = 660, M = { l: 78, r: 26, t: 26, b: 66 };
    const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
    const COLOURS = ['#38bdf8', '#2563eb', '#a21caf', '#14b8a6', '#f59e0b', '#ef4444', '#84cc16', '#e879f9', '#f97316', '#22d3ee', '#a3a3a3', '#facc15'];

    function hash(s) {                       // a steady 0..1 per key, so dots don't jump between redraws
        let h = 2166136261;
        for (let i = 0; i < s.length; i++) { h ^= s.charCodeAt(i); h = Math.imul(h, 16777619); }
        return ((h >>> 0) % 10007) / 10007;
    }

    function hull(pts) {                     // convex hull, monotone chain
        const p = pts.slice().sort((a, b) => a[0] - b[0] || a[1] - b[1]);
        if (p.length < 3) return p;
        const cross = (o, a, b) => (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0]);
        const lo = [], up = [];
        for (const q of p) { while (lo.length >= 2 && cross(lo[lo.length - 2], lo[lo.length - 1], q) <= 0) lo.pop(); lo.push(q); }
        for (let i = p.length - 1; i >= 0; i--) { const q = p[i]; while (up.length >= 2 && cross(up[up.length - 2], up[up.length - 1], q) <= 0) up.pop(); up.push(q); }
        return lo.slice(0, -1).concat(up.slice(0, -1));
    }

    function smooth(h) {                     // closed Catmull-Rom → Bézier: a soft loop through the hull's corners
        const n = h.length;
        if (n < 3) return '';
        let d = `M${h[0][0].toFixed(1)},${h[0][1].toFixed(1)}`;
        for (let i = 0; i < n; i++) {
            const p0 = h[(i - 1 + n) % n], p1 = h[i], p2 = h[(i + 1) % n], p3 = h[(i + 2) % n];
            const c1 = [p1[0] + (p2[0] - p0[0]) / 6, p1[1] + (p2[1] - p0[1]) / 6], c2 = [p2[0] - (p3[0] - p1[0]) / 6, p2[1] - (p3[1] - p1[1]) / 6];
            d += `C${c1[0].toFixed(1)},${c1[1].toFixed(1)} ${c2[0].toFixed(1)},${c2[1].toFixed(1)} ${p2[0].toFixed(1)},${p2[1].toFixed(1)}`;
        }
        return d + 'Z';
    }

    function loop(pxs, pad) {
        if (!pxs.length) return null;
        let use = pxs;
        if (pxs.length > 12) {               // drop the farthest 10 % from the group's middle
            const mx = pxs.map(p => p[0]).sort((a, b) => a - b)[pxs.length >> 1], my = pxs.map(p => p[1]).sort((a, b) => a - b)[pxs.length >> 1];
            use = pxs.map(p => [p, (p[0] - mx) ** 2 + (p[1] - my) ** 2]).sort((a, b) => a[1] - b[1]).slice(0, Math.ceil(pxs.length * 0.9)).map(a => a[0]);
        }
        const ring = [];
        use.forEach(([x, y]) => { for (let k = 0; k < 10; k++) { const a = k * Math.PI / 5; ring.push([x + pad * Math.cos(a), y + pad * Math.sin(a)]); } });
        const h = hull(ring);
        return { d: smooth(h), top: h.reduce((a, b) => (b[1] < a[1] ? b : a), h[0]) };
    }

    function draw(svg, o) {
        const pts = o.points || [], groups = o.groups || [];
        if (!pts.length) { svg.innerHTML = `<text x="${W / 2}" y="${H / 2}" text-anchor="middle" fill="currentColor" opacity=".5" font-size="18">Nothing to show for these settings</text>`; return; }
        svg.setAttribute('viewBox', `0 0 ${W} ${H}`);
        const colour = {}; groups.forEach((g, i) => { colour[g.key] = g.color || COLOURS[i % COLOURS.length]; });
        const maxX = Math.max(2, ...pts.map(p => p.x)), ys = pts.map(p => Math.max(1, p.y));
        const y0 = Math.log10(Math.min(...ys)) - 0.16, y1 = Math.log10(Math.max(...ys)) + 0.14;
        const sq = maxX > 10;                                       // a long tail (20 awards …): square-root steps across
        const X = v => M.l + (sq ? Math.sqrt(Math.max(0, v - 0.5)) / Math.sqrt(maxX) : (v - 0.5) / maxX) * (W - M.l - M.r);
        const Y = v => H - M.b - (Math.log10(Math.max(0.7, v)) - y0) / Math.max(0.3, y1 - y0) * (H - M.t - M.b);
        const at = pts.map(p => {                                  // spread inside the column, and between whole-number counts
            const h1 = hash(p.key), h2 = hash(p.key + '·');
            return { p, x: X(p.x + (h1 - 0.5) * 0.78), y: Y(Math.max(1, p.y) * (1 + (h2 - 0.5) * 0.5)) };
        });
        const crossFrom = Math.max(2, Math.ceil(maxX * 0.5));       // the crossover zone: half the groups or more
        let s = `<defs><linearGradient id="xoZone" x1="0" x2="1"><stop offset="0" stop-color="#facc15" stop-opacity="0"/><stop offset="1" stop-color="#facc15" stop-opacity=".09"/></linearGradient></defs>`;
        s += `<rect x="${X(crossFrom - 0.5)}" y="${M.t}" width="${W - M.r - X(crossFrom - 0.5)}" height="${H - M.t - M.b}" fill="url(#xoZone)"/>`;
        s += `<text x="${W - M.r - 8}" y="${M.t + 16}" text-anchor="end" fill="#facc15" font-size="12" font-weight="700" opacity=".85">Biggest crossovers →</text>`;
        // axes: whole numbers across, 1-2-5 steps up the log scale
        for (let v = 1; v <= maxX; v++) {
            if (maxX > 24 && v % 2 && v !== 1) continue;
            s += `<line x1="${X(v)}" x2="${X(v)}" y1="${M.t}" y2="${H - M.b}" stroke="currentColor" stroke-opacity=".05"/>`
               + `<text x="${X(v)}" y="${H - M.b + 18}" text-anchor="middle" fill="currentColor" opacity=".6" font-size="12">${v}</text>`;
        }
        for (let e = Math.floor(y0); e <= Math.ceil(y1); e++) [1, 2, 5].forEach(m => {
            const v = m * 10 ** e, lv = Math.log10(v);
            if (lv < y0 || lv > y1 || v < 1) return;
            s += `<line x1="${M.l}" x2="${W - M.r}" y1="${Y(v)}" y2="${Y(v)}" stroke="currentColor" stroke-opacity="${m === 1 ? .1 : .04}"/>`
               + `<text x="${M.l - 8}" y="${Y(v) + 4}" text-anchor="end" fill="currentColor" opacity=".6" font-size="12">${v.toLocaleString()}</text>`;
        });
        s += `<line x1="${M.l}" x2="${W - M.r}" y1="${H - M.b}" y2="${H - M.b}" stroke="currentColor" stroke-opacity=".35"/>`
           + `<line x1="${M.l}" x2="${M.l}" y1="${M.t}" y2="${H - M.b}" stroke="currentColor" stroke-opacity=".35"/>`
           + `<text x="${(M.l + W - M.r) / 2}" y="${H - 18}" text-anchor="middle" fill="currentColor" font-size="13" font-weight="700">${esc(o.xLabel)} →</text>`
           + `<text transform="translate(20 ${(M.t + H - M.b) / 2}) rotate(-90)" text-anchor="middle" fill="currentColor" font-size="13" font-weight="700">${esc(o.yLabel)} (log) →</text>`;
        // the dashed loops ring each group's crossovers (its one-group dots stay as faint background), biggest first
        const byGroup = {}, solo = {};
        at.forEach(a => { (byGroup[a.p.group] = byGroup[a.p.group] || []); if (a.p.x > 1) byGroup[a.p.group].push([a.x, a.y]); else (solo[a.p.group] = solo[a.p.group] || []).push([a.x, a.y]); });
        Object.keys(byGroup).forEach(g => { if (byGroup[g].length < 3) byGroup[g] = byGroup[g].concat(solo[g] || []); });
        const order = groups.filter(g => byGroup[g.key]).sort((a, b) => byGroup[b.key].length - byGroup[a.key].length);
        const tags = [];
        order.forEach(g => {
            const l = loop(byGroup[g.key], 11);
            if (!l) return;
            s += `<path class="xo-loop" data-g="${esc(g.key)}" d="${l.d}" fill="${colour[g.key]}" fill-opacity=".05" stroke="${colour[g.key]}" stroke-width="1.6" stroke-dasharray="5 4" stroke-opacity=".85"/>`;
            tags.push({ g, x: l.top[0], y: l.top[1] - 6 });
        });
        // dots: single-group ones small and faint, crossovers bigger and solid
        const rad = p => Math.min(9, 2.4 + 1.5 * (p.x - 1) * 4 / maxX + (p.hot ? 1 : 0));
        at.slice().sort((a, b) => a.p.x - b.p.x).forEach(({ p, x, y }) => {
            const c = colour[p.group] || '#94a3b8', solo = p.x <= 1;
            s += `<circle class="xo-dot" data-k="${esc(p.key)}" data-g="${esc(p.group)}" cx="${x.toFixed(1)}" cy="${y.toFixed(1)}" r="${rad(p).toFixed(1)}" fill="${c}" fill-opacity="${solo ? .35 : .9}" stroke="${p.hot ? '#fff' : 'rgba(0,0,0,.45)'}" stroke-width="${p.hot ? 1.4 : .6}"><title>${esc(p.tip || p.label)}</title></circle>`;
        });
        // names beside the biggest crossovers, where they fit
        const placed = [{ x: W - M.r - 150, y: M.t + 2, w: 150, h: 18 }];      // the "Biggest crossovers" title
        tags.forEach(t => {
            const w = t.g.label.length * 6.6 + 6;
            const r = { x: Math.min(W - M.r - w, Math.max(M.l + 2, t.x - w / 2)), y: Math.max(M.t + 2, t.y - 12), w, h: 14 };
            placed.push(r);
            s += `<text class="xo-gtag" x="${r.x + w / 2}" y="${r.y + 11}" text-anchor="middle" fill="${colour[t.g.key]}" font-size="11.5" font-weight="700" paint-order="stroke" stroke="rgba(10,10,14,.85)" stroke-width="3">${esc(t.g.label)}</text>`;
        });
        const hit = r => placed.some(q => r.x < q.x + q.w && r.x + r.w > q.x && r.y < q.y + q.h && r.y + r.h > q.y)
            || r.x < M.l || r.x + r.w > W - M.r || r.y < M.t || r.y + r.h > H - M.b;
        const big = at.filter(a => a.p.x > 1).sort((a, b) => b.p.x - a.p.x || b.p.y - a.p.y).slice(0, o.labels ?? 28);
        big.forEach(({ p, x, y }) => {
            const txt = p.label.length > 26 ? p.label.slice(0, 25) + '…' : p.label, w = txt.length * 6.1 + 4, h = 13, d = rad(p) + 3;
            const tries = [[d, -h / 2], [-d - w, -h / 2], [-w / 2, -d - h], [-w / 2, d], [d, -h], [d, 0], [-d - w, -h], [-d - w, 0]];
            for (const [dx, dy] of tries) {
                const r = { x: x + dx, y: y + dy, w, h };
                if (hit(r)) continue;
                placed.push(r);
                s += `<text class="xo-name" data-k="${esc(p.key)}" x="${(r.x + 2).toFixed(1)}" y="${(r.y + 10).toFixed(1)}" font-size="11" fill="currentColor" paint-order="stroke" stroke="rgba(10,10,14,.8)" stroke-width="3">${esc(txt)}</text>`;
                break;
            }
        });
        svg.innerHTML = s;
        svg.querySelectorAll('.xo-dot, .xo-name').forEach(el => el.addEventListener('click', () => o.onItem && o.onItem(el.dataset.k)));
    }

    function focus(svg, key) {                  // hover a row in the side list → only that dot stands out
        svg.querySelectorAll('.xo-dot').forEach(c => { c.style.opacity = !key || c.dataset.k === key ? '' : .12; if (c.dataset.k === key) c.parentNode.appendChild(c); });
        svg.querySelectorAll('.xo-name').forEach(t => { t.style.opacity = !key || t.dataset.k === key ? '' : .15; });
    }

    window.CrossoverPlot = { draw, focus, COLOURS };
})();
