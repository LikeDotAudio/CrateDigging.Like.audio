/* ⭕ VennKit — a Venn diagram of 1–4 circles filled with emoji dots, shared by any page.
   VennKit.draw(svg, { sets: [label…], items: [{key, mask, emoji, tip, num}], onItem(key), onArea(mask) })
   Circles 1–3 are circles; 4 are ellipses laid out so all 15 areas exist. Each item is a dot in the area of its
   mask (bit i = in set i), packed from the middle of the area out; a full area shows "+N" (click → onArea).
   The view box zooms to what is drawn. */
(function () {
    const W = 1000, H = 620, STEP = 17;
    const COLOURS = ['#f472b6', '#38bdf8', '#facc15', '#4ade80'];
    const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
    function shapes(n) {
        if (n <= 1) return [{ cx: 500, cy: 310, rx: 250, ry: 250, rot: 0 }];
        if (n === 2) return [{ cx: 385, cy: 310, rx: 235, ry: 235, rot: 0 }, { cx: 615, cy: 310, rx: 235, ry: 235, rot: 0 }];
        if (n === 3) return [{ cx: 405, cy: 235, rx: 205, ry: 205, rot: 0 }, { cx: 595, cy: 235, rx: 205, ry: 205, rot: 0 }, { cx: 500, cy: 400, rx: 205, ry: 205, rot: 0 }];
        const k = 0.8, oy = 300;
        return [[-70, 79, 60], [-6, 0, 60], [6, 0, -60], [70, 79, -60]].map(([dx, dy, rot]) => ({ cx: 500 + dx * k, cy: oy + dy * k, rx: 315 * k, ry: 165 * k, rot }));
    }
    function inside(s, x, y) {
        const a = s.rot * Math.PI / 180, dx = x - s.cx, dy = y - s.cy;
        const u = dx * Math.cos(a) + dy * Math.sin(a), v = -dx * Math.sin(a) + dy * Math.cos(a);
        return (u / s.rx) ** 2 + (v / s.ry) ** 2 <= 1;
    }
    function slots(sh) {
        const bins = {};
        for (let x = STEP / 2; x < W; x += STEP) for (let y = STEP / 2; y < H; y += STEP) {
            let m = 0;
            sh.forEach((s, i) => { if (inside(s, x, y)) m |= 1 << i; });
            if (m && sh.every(s => !inside(s, x, y) || inside({ ...s, rx: s.rx - 7, ry: s.ry - 7 }, x, y))) (bins[m] = bins[m] || []).push([x, y]);
        }
        Object.values(bins).forEach(p => {
            const cx = p.reduce((a, q) => a + q[0], 0) / p.length, cy = p.reduce((a, q) => a + q[1], 0) / p.length;
            p.forEach(q => q.push((q[0] - cx) ** 2 + (q[1] - cy) ** 2)); p.sort((a, b) => a[2] - b[2]); p.centre = [cx, cy];
        });
        return bins;
    }
    function draw(svgEl, o) {
        const sh = shapes(o.sets.length), bins = slots(sh), byMask = {};
        (o.items || []).forEach(it => (byMask[it.mask] = byMask[it.mask] || []).push(it));
        let svg = sh.map((s, i) => `<ellipse cx="${s.cx}" cy="${s.cy}" rx="${s.rx}" ry="${s.ry}" transform="rotate(${s.rot} ${s.cx} ${s.cy})" fill="${COLOURS[i]}" fill-opacity="0.07" stroke="${COLOURS[i]}" stroke-width="2" stroke-opacity="0.8"/>`).join('');
        sh.forEach((s, i) => {
            const p = bins[1 << i], c = p ? p.centre : [s.cx, s.cy], lbl = o.sets[i] || '';
            svg += `<text x="${c[0]}" y="${Math.max(18, (p ? Math.min(...p.map(q => q[1])) : s.cy - s.ry) - 6)}" text-anchor="middle" font-size="15" font-weight="700" fill="${COLOURS[i]}">${esc(lbl.length > 34 ? lbl.slice(0, 33) + '…' : lbl)}</text>`;
        });
        Object.entries(byMask).forEach(([m, list]) => {
            const p = bins[m] || [], room = p.length, fits = list.length > room ? room - 1 : list.length;
            for (let i = 0; i < fits; i++) {
                const it = list[i], [x, y] = p[i];
                svg += `<g class="vk-dot" data-k="${esc(it.key)}"><text x="${x}" y="${y + 5}" text-anchor="middle" font-size="13">${it.emoji || '⚪'}</text>` +
                       (it.num ? `<text x="${x + 7}" y="${y - 3}" class="vk-num" font-size="9" text-anchor="middle">${it.num}</text>` : '') + `<title>${esc(it.tip || '')}</title></g>`;
            }
            if (list.length > fits && room) { const [x, y] = p[room - 1]; svg += `<text x="${x}" y="${y + 5}" text-anchor="middle" font-size="12" font-weight="700" class="vk-more" data-m="${m}" fill="currentColor">+${list.length - fits}</text>`; }
        });
        svgEl.setAttribute('viewBox', `0 0 ${W} ${H}`);
        svgEl.innerHTML = svg;
        try { const bb = svgEl.getBBox(); if (bb.width > 50) svgEl.setAttribute('viewBox', `${bb.x - 14} ${bb.y - 14} ${bb.width + 28} ${bb.height + 28}`); } catch (e) {}
        svgEl.querySelectorAll('.vk-dot').forEach(el => el.onclick = () => o.onItem && o.onItem(el.dataset.k));
        svgEl.querySelectorAll('.vk-more').forEach(el => el.onclick = () => o.onArea && o.onArea(+el.dataset.m));
    }
    function highlight(svgEl, key) { svgEl.querySelectorAll('.vk-dot').forEach(d => d.classList.toggle('vk-hot', d.dataset.k === key)); }
    window.VennKit = { draw, highlight, COLOURS };
})();
