/* library.like.audio — 📀 Record Shelves, ⭕ Charts Venn (songs that cross over between sources) and ⭕ Awards Venn
   (artists who won across awards). Data: data/records.json, data/charts.json, data/awards.json; drawing: VennKit. */
(function () {
    const SITE = window.SITE, esc = SITE.esc, norm = SITE.norm;
    const $ = id => document.getElementById(id);

    // ------------------------------------------------------------ record shelves
    let R = null;
    async function records() {
        if (!R) {
            R = await fetch('data/records.json').then(r => r.json());
            $('rshelf').innerHTML = '<option value="">All shelves</option>' + R.shelves.map(s => `<option>${esc(s.shelf)}</option>`).join('');
        }
        const q = norm($('rq').value), only = $('rshelf').value;
        const recs = R.records.filter(r => (!only || r[0] === only) && (!q || norm(r.slice(2, 7).join(' ')).includes(q)));
        $('rhead').textContent = `${recs.length.toLocaleString()} of ${R.records.length.toLocaleString()} records on ${R.shelves.length} shelves`;
        $('rshelves').innerHTML = R.shelves.filter(s => !only || s.shelf === only).map(s => {
            const mine = recs.filter(r => r[0] === s.shelf).sort((a, b) => (+a[1] || 0) - (+b[1] || 0));
            if (!mine.length && q) return '';
            return `<section class="shelf"><h3>📀 ${esc(s.shelf)} <small>${esc(s.where)}${s.unit ? ' · ' + esc(s.unit) : ''} · ${mine.length} records</small></h3>
                <div class="shelf-grid">${s.photo ? `<img src="${esc(s.photo)}" alt="${esc(s.shelf)}" loading="lazy">` : '<div></div>'}
                <div class="recs">${mine.map(r => `<div class="rec ${r[7] === 'low' ? 'low' : ''}"><span class="p">#${esc(r[1])}</span>
                    ${r[3] || r[2] ? `<b>${r[3] ? `<a class="cl" data-card="album" data-a="${esc(r[2])}" data-al="${esc(r[3])}">${esc(r[3])}</a>` : '—'}</b>${r[2] ? `<a class="cl" data-card="artist" data-a="${esc(r[2])}">${esc(r[2])}</a>` : ''}` : `<span class="s">${esc(r[6] || 'unidentified')}</span>`}
                    ${r[4] || r[5] ? `<div class="s">${esc([r[4], r[5]].filter(Boolean).join(' · '))}</div>` : ''}
                    ${r[3] ? `<div class="s"><a href="https://www.discogs.com/search/?type=release&q=${encodeURIComponent(r[2] + ' ' + r[3])}" target="_blank" rel="noopener">Discogs ↗</a></div>` : ''}</div>`).join('')}</div></div></section>`;
        }).join('');
    }
    SITE.views.records = records;
    let rt = null;
    $('rq').addEventListener('input', () => { clearTimeout(rt); rt = setTimeout(records, 200); });
    $('rshelf').addEventListener('change', records);

    // ------------------------------------------------------------ a Venn view (shared by charts + awards)
    function vennView(o) {
        let chosen = null;
        async function draw() {
            if (chosen === null) chosen = (SITE.params().get('sets') || '').split(',').filter(Boolean);   // circles from the address
            let d = await o.compute(chosen);
            if (!d.items.length && o.showSel && $(o.showSel).value !== 'all') {   // nothing crosses over: show everything
                $(o.showSel).value = 'all';
                if (SITE.toast) SITE.toast('Nothing crosses over here — showing everything');
                d = await o.compute(chosen);
            }
            chosen = d.sets.map(s => s.key);
            SITE.restore(o.view);
            SITE.saveUrl(o.view, { sets: chosen.join(',') });
            let lastReg = null, inReg = 0;
            const regN = {}; d.groups.forEach(g => { regN[g.region || ''] = (regN[g.region || ''] || 0) + 1; });
            $(o.sets).innerHTML = d.groups.map(g => {
                const i = chosen.indexOf(g.key), c = VennKit.COLOURS[i];
                let head = '';
                if (g.region && g.region !== lastReg) { head = (lastReg && inReg > 5 ? '</span>' : '') + `<span class="set-reg">${esc(lastReg = g.region)} <small>${regN[g.region]}</small></span>`; inReg = 0; }
                inReg++;
                if (g.region && inReg === 6) head += `<button class="set more" onclick="this.nextElementSibling.hidden=!this.nextElementSibling.hidden; this.textContent=this.nextElementSibling.hidden ? '+${regN[g.region] - 5} more' : 'fewer'">+${regN[g.region] - 5} more</button><span class="set-rest" hidden>`;
                return head + `<button class="set ${i >= 0 ? 'on' : ''}" data-k="${esc(g.key)}" style="${i >= 0 ? `border-color:${c};color:${c}` : ''}">${i >= 0 ? '●' : '○'} ${esc(g.label)} <small>${g.n.toLocaleString()}</small></button>`;
            }).join('') + (inReg > 5 ? '</span>' : '');
            $(o.sets).querySelectorAll('.set:not(.more)').forEach(b => b.onclick = () => {
                const k = b.dataset.k, i = chosen.indexOf(k);
                if (i >= 0) { if (chosen.length > 1) chosen.splice(i, 1); } else { if (chosen.length >= 4) chosen.shift(); chosen.push(k); }
                draw();
            });
            const top = d.items.slice(0, 20), num = {};
            top.forEach((x, i) => { num[x.key] = i + 1; });
            VennKit.draw($(o.svg), { sets: d.sets.map(s => s.label), items: d.items.map(x => Object.assign({ num: num[x.key] }, x)), onItem: k => o.open(d.items.find(x => x.key === k)) });
            $(o.key).innerHTML = `<div class="c-kind" style="margin:0 .2rem .3rem">${esc(o.keyTitle)}</div>` + top.map((x, i) => `<button class="key-row" data-k="${esc(x.key)}">
                <span class="n">${i + 1}</span>${x.emoji}<span class="tx"><b>${esc(x.label)}</b><br><small>${esc(x.sub || '')}</small></span>
                <span>${d.sets.map((s, j) => x.mask & (1 << j) ? `<i style="display:inline-block;width:7px;height:7px;border-radius:50%;background:${VennKit.COLOURS[j]}"></i>` : '').join('')}</span></button>`).join('');
            $(o.key).querySelectorAll('.key-row').forEach(r => {
                r.onclick = () => o.open(d.items.find(x => x.key === r.dataset.k));
                r.onmouseenter = () => VennKit.highlight($(o.svg), r.dataset.k);
                r.onmouseleave = () => VennKit.highlight($(o.svg), null);
            });
            $(o.legend).innerHTML = `${d.items.length.toLocaleString()} ${esc(o.noun)} · ${o.legendText} · click a dot or a name for its card`;
        }
        return draw;
    }

    // ⭕ charts: songs that cross over between sources
    const chartsVenn = vennView({
        view: 'chartsvenn', showSel: 'cvShow', sets: 'cvSets', svg: 'cvSvg', key: 'cvKey', legend: 'cvLegend', keyTitle: 'Biggest crossovers', noun: 'songs',
        legendText: '🟢 in your library · 🔴 missing',
        compute: async chosen => {
            const C = await SITE.loadCharts();
            if ($('cvRegion').options.length < 2) {
                const conts = [...new Set(C.charts.map(c => c.continent).filter(Boolean))].sort();
                $('cvRegion').innerHTML = '<option value="">the whole world</option>' + conts.map(c => `<option>${esc(c)}</option>`).join('');
                SITE.restore('chartsvenn');                // the region in the address, now that the list exists
            }
            const top = +$('cvTop').value, reg = $('cvRegion').value, show = $('cvShow').value;
            const songs = new Map(), counts = {};
            C.charts.filter(c => !reg || c.continent === reg).forEach(c => c.entries.forEach(e => {
                if (e[0] > top) return;
                const k = norm(e[2].split(/,| & | feat\.? | x /i)[0]) + '|' + norm(e[1].replace(/\s*[\(\[].*?[\)\]]/g, ''));
                let s = songs.get(k);
                if (!s) songs.set(k, s = { key: k, label: e[1], artist: e[2], groups: new Set(), have: e[7], n: 0 });
                s.groups.add(c.source); s.n++; counts[c.source] = (counts[c.source] || 0) + 1;
            }));
            const groups = Object.entries(counts).map(([k, n]) => ({ key: k, label: k, n })).sort((a, b) => b.n - a.n);
            const sets = (chosen.filter(k => counts[k]).length ? chosen.filter(k => counts[k]) : groups.slice(0, 4).map(g => g.key)).slice(0, 4).map(k => ({ key: k, label: k }));
            const items = [...songs.values()].map(s => ({ key: s.key, label: s.label, sub: `${s.artist} · ${s.n} charts`, artist: s.artist,
                    mask: sets.reduce((m, st, i) => m | (s.groups.has(st.key) ? 1 << i : 0), 0), emoji: s.have ? '🟢' : '🔴', n: s.n, tip: `${s.label} — ${s.artist} · ${s.n} charts`, have: s.have }))
                .filter(x => x.mask && (show !== 'cross' || (x.mask & (x.mask - 1))) && (show !== 'missing' || !x.have))
                .sort((a, b) => bits(b.mask) - bits(a.mask) || b.n - a.n);
            return { groups, sets, items };
        },
        open: x => x && SITE.openSong(x.label, x.artist),
    });
    const bits = m => m.toString(2).replace(/0/g, '').length;
    SITE.views.chartsvenn = chartsVenn;
    ['cvTop', 'cvRegion', 'cvShow'].forEach(id => $(id).addEventListener('change', chartsVenn));

    // ⭕ awards: artists who won across awards
    const awardsVenn = vennView({
        view: 'awardsvenn', showSel: 'avShow', sets: 'avSets', svg: 'avSvg', key: 'avKey', legend: 'avLegend', keyTitle: 'Most-awarded artists', noun: 'artists',
        legendText: '🟣 10+ wins · 🔴 5–9 · 🟠 2–4 · 🟡 1',
        compute: async chosen => {
            const A = await SITE.loadAwards(), y0 = +$('avFrom').value || 0, y1 = +$('avTo').value || 9999, q = norm($('avQ').value), show = $('avShow').value;
            const arts = new Map(), counts = {};
            A.wins.forEach(w => {
                if ((w[9] || 'won') !== 'won') return;           // the Venn counts wins
                if (!w[5] || (w[2] && (w[2] < y0 || w[2] > y1)) || (q && !norm(w[1]).includes(q))) return;
                const name = w[5].split(/,| & | feat\.? | and | with /i)[0].trim(), k = norm(name);
                let x = arts.get(k);
                if (!x) arts.set(k, x = { key: k, label: name, groups: new Set(), wins: [] });
                x.groups.add(w[0]); x.wins.push(w); counts[w[0]] = (counts[w[0]] || 0) + 1;
            });
            const RG = ['Americas', 'Europe', 'Asia & Oceania', 'Africa', 'International'];   // grouped by continent, biggest first
            const groups = Object.entries(counts).map(([k, n]) => ({ key: k, label: A.families[k][0], n, region: A.families[k][2] || 'International' }))
                .sort((a, b) => RG.indexOf(a.region) - RG.indexOf(b.region) || b.n - a.n);
            const sets = (chosen.filter(k => counts[k]).length ? chosen.filter(k => counts[k]) : groups.slice(0, 3).map(g => g.key)).slice(0, 4).map(k => ({ key: k, label: A.families[k][0] }));
            const items = [...arts.values()].map(x => { const n = x.wins.length; return { key: x.key, label: x.label, sub: `${n} win${n > 1 ? 's' : ''} · ${x.wins[0][1]}`,
                    mask: sets.reduce((m, st, i) => m | (x.groups.has(st.key) ? 1 << i : 0), 0), n,
                    emoji: n >= 10 ? '🟣' : n >= 5 ? '🔴' : n >= 2 ? '🟠' : '🟡',
                    tip: `${x.label} · ${n} wins\n` + x.wins.slice(0, 8).map(w => `${A.families[w[0]][1]} ${w[2] || ''} ${w[1]}${w[4] ? ' — ' + w[4] : ''}`).join('\n') }; })
                .filter(x => x.mask && (show !== 'cross' || (x.mask & (x.mask - 1))))
                .sort((a, b) => bits(b.mask) - bits(a.mask) || b.n - a.n);
            return { groups, sets, items };
        },
        open: x => x && SITE.openArtist(x.label),
    });
    SITE.views.awardsvenn = awardsVenn;
    ['avFrom', 'avTo', 'avShow'].forEach(id => $(id).addEventListener('change', awardsVenn));
    let at = null;
    $('avQ').addEventListener('input', () => { clearTimeout(at); at = setTimeout(awardsVenn, 300); });
})();
