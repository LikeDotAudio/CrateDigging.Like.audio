/* library.like.audio — 📻 Radio Playlists: every show, every day, live from the hosted database (the host's cron adds new
   plays at midnight and noon). The address holds the show and the day: #radio?show=Drive&day=2026-11-27 */
(function () {
    const $ = id => document.getElementById(id);
    const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
    const norm = s => String(s || '').toLowerCase().normalize('NFKD').replace(/[̀-ͯ]/g, '');
    const api = (q) => fetch('_api/charts.php?' + new URLSearchParams(q)).then(r => { if (!r.ok) throw new Error('HTTP ' + r.status); return r.json(); });
    let shows = null, checked = null, days = {}, plays = [];
    const params = () => new URLSearchParams(location.hash.split('?')[1] || '');
    const setUrl = (show, day) => history.replaceState(null, '', '#radio?' + new URLSearchParams(Object.assign({ show }, day ? { day } : {})));

    async function radio() {
        if (!shows) {
            const d = await api({ action: 'radio_shows' });
            shows = d.shows || []; checked = d.checked;
            $('rShow').innerHTML = shows.map(s => `<option value="${esc(s.show_name)}">${esc(s.show_name)} · ${(+s.plays).toLocaleString()} plays · ${esc(s.first)} → ${esc(s.last)}</option>`).join('');
            $('rShow').onchange = () => { setUrl($('rShow').value); loadDays(); };
            $('rDay').onchange = () => { setUrl($('rShow').value, $('rDay').value); loadDay(); };
            $('rdq').oninput = render; $('rdmiss').onchange = render;
        }
        if (!shows.length) { $('rHead').textContent = 'No radio plays in the hosted database yet.'; return; }
        const p = params();
        if (p.get('show') && shows.some(s => s.show_name === p.get('show'))) $('rShow').value = p.get('show');
        await loadDays(p.get('day'));
    }
    async function loadDays(want) {
        const show = $('rShow').value;
        days[show] = days[show] || (await api({ action: 'radio_days', show })).days || [];
        $('rDay').innerHTML = days[show].map(d => `<option value="${esc(d.play_date)}">${esc(new Date(d.play_date + 'T12:00').toLocaleDateString([], { weekday: 'short', year: 'numeric', month: 'short', day: 'numeric' }))} · ${d.plays} plays · ${d.have || 0} in library</option>`).join('');
        if (want && days[show].some(d => d.play_date === want)) $('rDay').value = want;
        await loadDay();
    }
    async function loadDay() {
        const show = $('rShow').value, day = $('rDay').value;
        if (!day) { plays = []; render(); return; }
        $('rRows').innerHTML = '<tr><td colspan="6" class="miss">Loading…</td></tr>';
        plays = (await api({ action: 'radio_day', show, day })).plays || [];
        render();
    }
    function render() {
        const q = norm($('rdq').value), miss = $('rdmiss').checked;
        const rows = plays.filter(p => (!miss || !+p[5]) && (!q || norm(p[1] + ' ' + p[2] + ' ' + p[3]).includes(q)));
        const fresh = SITE.freshness ? SITE.freshness(checked) : '';
        $('rHead').innerHTML = `${fresh} <span class="fresh-all">radio last checked ${checked ? esc(new Date(checked * 1000).toLocaleString([], { dateStyle: 'medium', timeStyle: 'short' })) : '—'}</span><br>`
            + esc(`${$('rShow').value} · ${$('rDay').value} · ${plays.length} plays · ${plays.filter(p => +p[5]).length} in your library`);
        $('rRows').innerHTML = rows.map(p => `<tr><td class="yr">${esc(p[0])}</td>
            <td class="t"><a class="cl" data-card="song" data-t="${esc(p[1])}" data-a="${esc(p[2])}" data-al="${esc(p[3] || '')}"><b>${esc(p[1])}</b></a>${+p[4] ? ' <span title="Canadian content">🍁</span>' : ''}</td>
            <td class="a"><a class="cl" data-card="artist" data-a="${esc(p[2])}">${esc(p[2])}</a></td>
            <td class="hide-s" style="font-size:.78rem;color:var(--muted)">${esc(p[3] || '')}</td>
            <td class="hide-s">${+p[5] ? '<span class="have">✓ in library</span>' : '<span class="miss">—</span>'}</td>${SITE.links(p[1], p[2], p[6], p[7])}</tr>`).join('')
            || '<tr><td colspan="6" class="miss">Nothing matches.</td></tr>';
    }
    SITE.views.radio = radio;
})();
