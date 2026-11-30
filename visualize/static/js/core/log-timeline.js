/* ⏳ Log timeline — years on the left, today on the right, on a logarithmic scale: the further back, the more time is
   squeezed together, so the last days and weeks get room to pick a single day while decades still fit on the left.
   Two handles choose a window (drag them, or drag the band between them); the chosen window goes to onChange.

   LogTimeline.mount(el, { min: Date, max: Date (default today), from: Date, to: Date,
                           unit: 'day' | 'year', onChange(from: Date, to: Date) })  → { set(from, to), get() } */
(function () {
    const DAY = 864e5, K = 3;                       // K (days) sets how strongly recent time is stretched
    const iso = d => d.toISOString().slice(0, 10);
    const startOfDay = d => new Date(d.getFullYear(), d.getMonth(), d.getDate());

    window.LogTimeline = {
        mount(el, o) {
            const HOUR = o.unit === 'hour';                        // radio logs: a month back at most, today by the hour
            const startOfHour = d => new Date(d.getFullYear(), d.getMonth(), d.getDate(), d.getHours());
            const today = HOUR ? new Date(o.max || Date.now()) : startOfDay(o.max || new Date());
            const min = HOUR ? startOfHour(o.min || new Date(Date.now() - 30 * DAY)) : startOfDay(o.min || new Date(1950, 0, 1));
            const k = HOUR ? 0.12 : K;                             // today gets most of the room in hour mode
            const span = Math.max(1, (today - min) / DAY);
            const L = Math.log(1 + span / k);
            const xOf = d => 1 - Math.log(1 + Math.max(0, (today - d) / DAY) / k) / L;        // 0 … 1
            const dOf = x => new Date(today - (Math.exp((1 - Math.min(1, Math.max(0, x))) * L) - 1) * k * DAY);
            const snap = d => o.unit === 'year' ? new Date(d.getFullYear(), 0, 1) : HOUR ? (d >= today - 3e5 ? new Date(today) : startOfHour(d)) : startOfDay(d);
            let from = snap(o.from || min), to = snap(o.to || today);

            el.classList.add('ltl');
            el.innerHTML = `<div class="ltl-head"><span class="ltl-range"></span>
                <span class="ltl-presets">${(HOUR
                    ? [['month', 'This month'], ['week', 'This week'], ['yesterday', 'Yesterday'], ['day', 'Today'], ['morning', 'This morning']]
                    : o.unit === 'year'
                    ? [['all', 'All years'], ['decade', 'This decade'], ['year', 'This year']]
                    : [['all', 'All time'], ['year', 'This year'], ['month', 'This month'], ['week', 'This week'], ['day', 'Today']])
                    .map(([k, t]) => `<button type="button" data-p="${k}">${t}</button>`).join('')}</span></div>
                <div class="ltl-track"><svg class="ltl-ticks" preserveAspectRatio="none"></svg><div class="ltl-band"></div>
                <div class="ltl-h ltl-from" title="From — drag"></div><div class="ltl-h ltl-to" title="To — drag"></div></div>`;
            const track = el.querySelector('.ltl-track'), band = el.querySelector('.ltl-band'),
                  hf = el.querySelector('.ltl-from'), ht = el.querySelector('.ltl-to'), svg = el.querySelector('.ltl-ticks');

            function ticks() {
                const w = track.clientWidth || 800, out = [], used = [];
                const put = (d, label, major) => {                  // a label only where its text fits (no overlaps)
                    const x = xOf(d) * w, lw = (label ? String(label).length : 1) * (major ? 6.2 : 5.4) + 6;
                    const right = x > w - lw - 12;                  // at the right edge ("Now"): the text ends at the line
                    const a0 = right ? x - lw : x;
                    if (used.some(([a, b]) => a0 < b && a0 + lw > a)) return;
                    used.push([a0 - 2, a0 + lw]);
                    out.push(`<line x1="${x}" x2="${x}" y1="${major ? 0 : 8}" y2="22" class="${major ? 'mj' : 'mn'}"/>` +
                              (label ? `<text x="${right ? x - 12 : x + 2}" y="34" text-anchor="${right ? 'end' : 'start'}" class="${major ? 'mj' : 'mn'}">${label}</text>` : ''));
                };
                if (HOUR) {                                        // Now · Noon · This morning · Midnight · Last night · Yesterday · weekdays · weeks
                    const t0 = startOfDay(today), at = (d, h) => new Date(d.getFullYear(), d.getMonth(), d.getDate(), h);
                    put(today, 'Now', true);
                    if (today.getHours() >= 13) put(at(t0, 12), 'Noon', true);
                    if (today.getHours() >= 7) put(at(t0, 6), 'This morning', true);
                    put(t0, 'Midnight', false);
                    const y = new Date(t0 - DAY);
                    put(y, 'Yesterday', true); put(at(y, 20), 'Last night', false);
                    for (let i = 2; i <= 6; i++) { const d = new Date(t0 - i * DAY); put(d, d.toLocaleDateString([], { weekday: 'short' }), false); }
                    for (let w = 1; w <= 4; w++) { const d = new Date(t0 - w * 7 * DAY); if (d >= min) put(d, w + ' wk', w === 4); }
                    svg.setAttribute('viewBox', `0 0 ${w} 40`);
                    svg.innerHTML = out.join('');
                    return;
                }
                put(today, 'Today', true);
                if (o.unit !== 'year') {
                    for (let i = 1; i <= 6; i++) put(new Date(today - i * DAY), new Date(today - i * DAY).toLocaleDateString([], { weekday: 'short' }));
                    for (let i = 1; i <= 8; i++) put(new Date(today - i * 7 * DAY), i === 1 ? '1 wk' : i + ' wk');
                    for (let m = 1; m <= 18; m++) { const d = new Date(today.getFullYear(), today.getMonth() - m, 1); put(d, d.toLocaleDateString([], { month: 'short' })); }
                }
                for (let y = today.getFullYear(); y >= min.getFullYear(); y--) {
                    const step = [1, 2, 5, 10, 25, 50, 100].find(s => y % s === 0) || 1;
                    put(new Date(y, 0, 1), String(y), step >= 10 || y >= today.getFullYear() - 5);
                }
                svg.setAttribute('viewBox', `0 0 ${w} 40`);
                svg.innerHTML = out.join('');
            }
            function fmt(d) {
                if (HOUR) {
                    if (today - d < 3e5) return 'Now';
                    const sameDay = d.toDateString() === today.toDateString(), yest = d.toDateString() === new Date(today - DAY).toDateString();
                    const hm = d.toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' });
                    return sameDay ? `Today ${hm}` : yest ? `Yesterday ${hm}` : d.toLocaleDateString([], { weekday: 'short', month: 'short', day: 'numeric' }) + ' ' + hm;
                }
                return o.unit === 'year' ? String(d.getFullYear()) : d.toLocaleDateString([], { year: 'numeric', month: 'short', day: 'numeric' });
            }
            function paint() {
                const a = xOf(from) * 100, b = xOf(to) * 100;
                hf.style.left = a + '%'; ht.style.left = b + '%';
                band.style.left = a + '%'; band.style.width = Math.max(0.3, b - a) + '%';
                const days = Math.round((to - from) / DAY) + 1;
                if (HOUR) {
                    const hrs = Math.round((to - from) / 36e5);
                    el.querySelector('.ltl-range').textContent = `${fmt(from)} – ${fmt(to)} · ${hrs < 48 ? hrs + ' hours' : Math.round(hrs / 24) + ' days'}`;
                    return;
                }
                el.querySelector('.ltl-range').textContent = o.unit === 'year'
                    ? (from.getFullYear() === to.getFullYear() ? fmt(from) : `${fmt(from)} – ${fmt(to)}`)
                    : `${fmt(from)} – ${fmt(to)} · ${days} day${days > 1 ? 's' : ''}`;
            }
            let timer = null;
            const changed = (now) => { paint(); clearTimeout(timer); timer = setTimeout(() => o.onChange && o.onChange(from, to), now ? 0 : 350); };

            function drag(which, ev) {
                ev.preventDefault();
                const r = track.getBoundingClientRect(), x0 = ev.clientX, f0 = xOf(from), t0 = xOf(to);
                // handles on top of each other (a window of a few minutes): the first move decides — left pulls the start,
                // right pulls the end — so they can always be pulled apart
                let stuck = which !== 'band' && Math.abs(t0 - f0) * r.width < 14;
                const move = e => {
                    const x = (e.clientX - r.left) / r.width;
                    if (stuck) { if (Math.abs(e.clientX - x0) < 2) return; which = e.clientX < x0 ? 'from' : 'to'; stuck = false; }
                    if (which === 'from') from = snap(dOf(Math.min(x, xOf(to))));
                    else if (which === 'to') to = snap(dOf(Math.max(x, xOf(from))));
                    else {                                          // the band: keep its width on the screen
                        const dx = (e.clientX - x0) / r.width, w = t0 - f0;
                        const nf = Math.min(1 - w, Math.max(0, f0 + dx));
                        from = snap(dOf(nf)); to = snap(dOf(nf + w));
                    }
                    if (to > today) to = today;
                    changed();
                };
                const up = () => { window.removeEventListener('pointermove', move); window.removeEventListener('pointerup', up); changed(true); };
                window.addEventListener('pointermove', move); window.addEventListener('pointerup', up);
            }
            hf.addEventListener('pointerdown', e => drag('from', e));
            ht.addEventListener('pointerdown', e => drag('to', e));
            band.addEventListener('pointerdown', e => drag('band', e));
            track.addEventListener('pointerdown', e => {              // click on the track: move the nearer handle there
                if (e.target !== track && e.target !== svg && e.target.tagName !== 'line' && e.target.tagName !== 'text') return;
                const x = (e.clientX - track.getBoundingClientRect().left) / track.clientWidth;
                if (Math.abs(x - xOf(from)) < Math.abs(x - xOf(to))) from = snap(dOf(Math.min(x, xOf(to)))); else to = snap(dOf(Math.max(x, xOf(from))));
                changed(true);
            });
            el.querySelectorAll('.ltl-presets button').forEach(b => b.onclick = () => {
                const p = b.dataset.p;
                to = today;
                if (HOUR) {
                    const t0 = startOfDay(today);
                    if (p === 'yesterday') { from = new Date(t0 - DAY); to = new Date(t0 - 1); changed(true); return; }
                    from = p === 'morning' ? new Date(t0.getFullYear(), t0.getMonth(), t0.getDate(), 6) : p === 'day' ? t0
                         : p === 'week' ? new Date(t0 - 6 * DAY) : min;
                    changed(true); return;
                }
                from = p === 'all' ? min : p === 'day' ? today : p === 'week' ? new Date(today - 6 * DAY)
                     : p === 'month' ? new Date(today.getFullYear(), today.getMonth(), 1)
                     : p === 'decade' ? new Date(Math.floor(today.getFullYear() / 10) * 10, 0, 1) : new Date(today.getFullYear(), 0, 1);
                from = snap(from); changed(true);
            });
            new ResizeObserver(() => { ticks(); paint(); }).observe(track);
            ticks(); paint();
            return {
                set(f, t) { if (f) from = snap(f); if (t) to = snap(t); paint(); },
                get: () => {
                    const local = d => new Date(d - d.getTimezoneOffset() * 6e4).toISOString().slice(0, 16);   // YYYY-MM-DDTHH:MM, local time
                    return { from, to, fromISO: HOUR ? local(from) : iso(from), toISO: HOUR ? local(to) : iso(to) };
                },
            };
        },
    };
})();
