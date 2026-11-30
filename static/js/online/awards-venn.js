/* ⭕ Awards Venn — by artist: circles are awards (or one award's categories), dots are the artists who won them.
   Data: /api/awards/overlap; drawing: VennKit (core/venn-kit.js). */
(function () {
    let data = null, chosen = [];
    const $ = id => document.getElementById(id);
    const esc = s => (window.escapeHtml ? escapeHtml(s ?? '') : String(s ?? ''));
    const C = () => VennKit.COLOURS;
    const famNow = () => (document.querySelector('.aw-fam.on') || {}).dataset?.k || 'juno';

    window.awSetView = function (v) {
        const venn = v === 'venn';
        $('awVenn').style.display = venn ? 'block' : 'none';
        $('awTableWrap').style.display = venn ? 'none' : '';
        $('awViewList').className = 'btn btn-sm ' + (venn ? 'btn-secondary' : 'btn-primary');
        $('awViewVenn').className = 'btn btn-sm ' + (venn ? 'btn-primary' : 'btn-secondary');
        const g = $('awvSets') && $('awvSets').closest('.fd-group');      // "Selected award" in the right drawer: Venn only
        if (g) { g.style.display = venn ? '' : 'none'; if (venn) { g.open = true; g.parentElement.prepend(g); } }   // …and first
        ['awFamilies', 'awCategory'].forEach(id => {                   // the list view's own groups make no sense in the Venn
            const lg = $(id) && $(id).closest('.fd-group'); if (lg) lg.style.display = venn ? 'none' : '';
        });
        if (venn) awvLoad();
    };
    setTimeout(() => { const g = $('awvSets') && $('awvSets').closest('.fd-group'); if (g && $('awVenn') && $('awVenn').style.display !== 'block') g.style.display = 'none'; }, 800);
    let tl = null;
    window.awvLoad = async function (reset) {
        if (reset) chosen = [];
        if (!tl && window.LogTimeline && $('awvTimeline')) {         // ⏳ years on the timeline, this year on the right
            const y = new Date().getFullYear(), u = window.ViewUrl && ViewUrl.tab() === 'awardsvenn';
            if (u && ViewUrl.get('from')) $('awvFrom').value = ViewUrl.get('from');
            if (u && ViewUrl.get('to')) $('awvTo').value = ViewUrl.get('to');
            tl = LogTimeline.mount($('awvTimeline'), { min: new Date(1900, 0, 1), unit: 'year',
                from: new Date(+$('awvFrom').value || 1900, 0, 1), to: new Date(+$('awvTo').value || y, 0, 1),
                onChange: (f, t) => {
                    $('awvFrom').value = f.getFullYear() <= 1900 ? '' : f.getFullYear();
                    $('awvTo').value = t.getFullYear() >= y ? '' : t.getFullYear();
                    if (window.ViewUrl) ViewUrl.set('awardsvenn', { from: $('awvFrom').value, to: $('awvTo').value });
                    awvLoad();
                } });
            ['awvFrom', 'awvTo'].forEach(id => $(id).addEventListener('change', () => tl.set(new Date(+$('awvFrom').value || 1900, 0, 1), new Date(+$('awvTo').value || y, 0, 1))));
        }
        const q = new URLSearchParams({ by: $('awvBy').value, sets: chosen.join(','), year_from: $('awvFrom').value, year_to: $('awvTo').value,
                                        kind: $('awvKind').value, q: $('awvQ').value.trim(), family: famNow() });
        data = await fetch('/api/awards/overlap?' + q).then(r => r.json()).catch(() => null);
        if (!data) return;
        chosen = data.sets.map(s => s.key);
        const chip = g => { const i = chosen.indexOf(g.key);
            return `<button class="wcv-set ${i >= 0 ? 'on' : ''}" data-k="${esc(g.key)}" title="${esc(g.label)}${g.country ? ' · ' + esc(g.country) : ''}" style="${i >= 0 ? `border-color:${C()[i]};color:${C()[i]}` : ''}">${i >= 0 ? '●' : '○'} ${esc(g.label)} <small>${g.wins}</small></button>`; };
        const REG = ['Americas', 'Europe', 'Asia & Oceania', 'Africa', 'International'];
        $('awvSets').innerHTML = `<span class="wcv-sets-title">Pick 1–4 awards for the circles</span>` + (data.groups.some(g => g.region)
            ? `<div class="awv-region awv-chosen"><span class="awv-region-h">In the circles</span>${chosen.map(k => data.groups.find(g => g.key === k)).filter(Boolean).map(chip).join('')}</div>`
              + REG.map(r => { const gs = data.groups.filter(g => (g.region || 'International') === r && !chosen.includes(g.key))   // grouped by continent,
                    .sort((a, b) => b.wins - a.wins);                                                  // most awarded first
                if (!gs.length) return '';
                const top = gs.slice(0, 5), rest = gs.slice(5);
                return `<div class="awv-region"><span class="awv-region-h">${r} <small>${gs.length}</small></span>${top.map(chip).join('')}
                    ${rest.length ? `<details class="awv-more"><summary>+${rest.length} more</summary>${rest.map(chip).join('')}</details>` : ''}</div>`; }).join('')
            : data.groups.slice(0, 60).map(chip).join(''));
        $('awvSets').querySelectorAll('.wcv-set').forEach(b => b.onclick = () => {
            const k = b.dataset.k, i = chosen.indexOf(k);
            if (i >= 0) { if (chosen.length > 1) chosen.splice(i, 1); } else { if (chosen.length >= 4) chosen.shift(); chosen.push(k); }
            awvLoad();
        });
        if (data.years && !$('awvFrom').placeholder.match(/\d/)) { $('awvFrom').placeholder = data.years[0]; $('awvTo').placeholder = data.years[1]; }
        awvDraw();
    };
    const dot = a => $('awvColour').value === 'library' ? (a.in_library ? '🟢' : '🔴')
        : a.n_wins >= 10 ? '🟣' : a.n_wins >= 5 ? '🔴' : a.n_wins >= 2 ? '🟠' : '🟡';
    window.awvDraw = function () {
        if (!data) return;
        const show = $('awvShow').value;
        const list = data.artists.filter(a => (show !== 'cross' || (a.mask & (a.mask - 1))) && (show !== 'have' || a.in_library));
        if (!list.length && show !== 'all' && data.artists.length) {  // nothing crosses over: show everything instead
            $('awvShow').value = 'all';
            if (window.showToast) showToast('Nothing crosses over here — showing every artist');
            return awvDraw();
        }
        const top = list.slice(0, 20), num = {};
        top.forEach((a, i) => { num[a.key] = i + 1; });
        VennKit.draw($('awvSvg'), {
            sets: data.sets.map(s => s.label),
            items: list.map(a => ({ key: a.key, mask: a.mask, emoji: dot(a), num: num[a.key],
                                    tip: `${a.artist} · ${a.n_wins} win${a.n_wins > 1 ? 's' : ''}\n` + a.wins.slice(0, 8).map(w => `${w.emoji} ${w.year || ''} ${w.category}${w.title ? ' — ' + w.title : ''}`).join('\n') })),
            onItem: k => { const a = data.artists.find(x => x.key === k); if (a && window.openArtistCard) openArtistCard(a.artist); },
            onArea: m => { $('awvShow').value = 'all'; awvDraw(); },
        });
        $('awvKey').innerHTML = `<div class="wcv-key-title">Most-awarded artists</div>` + top.map((a, i) => `<button class="wcv-key-row" data-k="${esc(a.key)}">
                <span class="wcv-key-n">${i + 1}</span>${dot(a)}<span class="wcv-key-txt"><b>${esc(a.artist)}</b><span>${esc(a.wins[0] ? a.wins[0].category : '')}</span></span>
                <span class="wcv-key-meta"><span class="wcv-key-areas">${data.sets.map((s, j) => a.mask & (1 << j) ? `<i style="background:${C()[j]}"></i>` : '').join('')}</span><small>${a.n_wins} wins</small></span></button>`).join('');
        $('awvKey').querySelectorAll('.wcv-key-row').forEach(r => {
            r.onclick = () => { const a = data.artists.find(x => x.key === r.dataset.k); if (a && window.openArtistCard) openArtistCard(a.artist); };
            r.onmouseenter = () => VennKit.highlight($('awvSvg'), r.dataset.k);
            r.onmouseleave = () => VennKit.highlight($('awvSvg'), null);
        });
        $('awvLegend').innerHTML = ($('awvColour').value === 'library' ? '<span>🟢 songs by them in your library</span><span>🔴 none yet</span>'
            : '<span>🟣 10+ wins</span><span>🔴 5–9</span><span>🟠 2–4</span><span>🟡 1</span>') + `<span class="wcv-hint">${list.length.toLocaleString()} artists · click a dot for the artist card</span>`;
    };
})();
