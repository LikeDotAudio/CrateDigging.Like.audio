/* 🏆 Awards tab — pick an award, a category, a year; every winning song can be played, carded or carted. */
(function () {
    let fams = [], fam = 'juno', rows = [], poll = null;
    const esc = s => (window.escapeHtml ? escapeHtml(s ?? '') : String(s ?? ''));
    const $ = id => document.getElementById(id);
    const KIND = { song: '🎵 song', album: '💿 album', video: '📺 video', artist: '🎤 artist', other: '•' };

    const AURL = { result: 'awResult', kind: 'awKind', q: 'awSearch' };
    let urlDone = false;
    window.loadAwards = async function () {
        if (!urlDone && window.ViewUrl && ViewUrl.tab() === 'awards') {        // #/tab/awards?award=juno&category=…&year=…
            if (ViewUrl.get('award')) fam = ViewUrl.get('award');
            ViewUrl.restore('awards', AURL);
        }
        if (window.ViewUrl) ViewUrl.bind('awards', AURL);
        const d = await fetch('/api/awards/families').then(r => r.json()).catch(() => ({ families: [] }));
        fams = d.families || [];
        const st = d.status || {};
        $('awSub').textContent = st.running ? `Fetching ${st.running} from Wikidata…` : `Winners from Wikidata (the data behind Wikipedia), stored here · ${fams.reduce((a, f) => a + f.wins, 0).toLocaleString()} wins`;
        // grouped by region; awards with nothing in them yet fold away under "no data yet"
        const chip = f => `<button class="aw-fam ${f.key === fam ? 'on' : ''}" data-k="${f.key}" title="${esc(f.name)}${f.country ? ' · ' + esc(f.country) : ''} · ${(f.wins || 0).toLocaleString()} wins · ${(f.nominations || 0).toLocaleString()} nominations">${f.emoji} ${esc(f.name)} <small>${(f.rows ?? f.wins).toLocaleString()}</small></button>`;
        const REG = ['Americas', 'Europe', 'Asia & Oceania', 'Africa', 'International'];
        $('awFamilies').innerHTML = REG.map(r => {
            const list = fams.filter(f => (f.region || 'International') === r).sort((a, b) => (b.major - a.major) || (b.rows || 0) - (a.rows || 0));
            const full = list.filter(f => (f.rows ?? f.wins) > 0).sort((a, b) => (b.rows ?? b.wins) - (a.rows ?? a.wins)),   // most awarded first
                  empty = list.filter(f => !((f.rows ?? f.wins) > 0));
            if (!list.length) return '';
            const top = full.filter((f, i) => i < 5 || f.key === fam), rest = full.filter(f => !top.includes(f));
            return `<div class="aw-region"><div class="aw-region-h">${r} <small>${list.length} awards</small></div>${top.map(chip).join('')}
                ${rest.length ? `<details class="aw-empty"><summary>+${rest.length} more</summary>${rest.map(chip).join('')}</details>` : ''}
                ${empty.length ? `<details class="aw-empty"><summary>${empty.length} with no data yet</summary>${empty.map(chip).join('')}</details>` : ''}</div>`;
        }).join('');
        $('awFamilies').querySelectorAll('.aw-fam').forEach(b => b.onclick = () => { fam = b.dataset.k; $('awCategory').value = ''; $('awYear').value = '';
            if (window.ViewUrl) ViewUrl.set('awards', { award: fam, category: '', year: '' }); loadAwards();
            if ($('awVenn') && $('awVenn').style.display !== 'none' && $('awvBy').value === 'category' && window.awvLoad) setTimeout(() => awvLoad(true), 300); });
        const f = fams.find(x => x.key === fam) || { categories: [] };
        const keepC = $('awCategory').value;
        $('awCategory').innerHTML = '<option value="">All categories</option>' + f.categories.map(c => `<option value="${esc(c.name)}">${esc(c.name)} (${c.count}${c.from ? ' · ' + c.from + '–' + c.to : ''})</option>`).join('');
        $('awCategory').value = keepC;
        if (!urlDone && window.ViewUrl && ViewUrl.tab() === 'awards') {        // category + year from the address
            const c = ViewUrl.get('category'), y = ViewUrl.get('year');
            if (c && [...$('awCategory').options].some(o => o.value === c)) $('awCategory').value = c;
            if (y) { $('awYear').innerHTML = `<option value="">All years</option><option>${esc(y)}</option>`; $('awYear').value = y; }
        }
        urlDone = true;
        clearTimeout(poll);
        if (st.running) poll = setTimeout(loadAwards, 5000);
        awLoad();
    };

    window.awLoad = async function () {
        if (window.ViewUrl) ViewUrl.set('awards', { award: fam, category: $('awCategory').value, year: $('awYear').value });
        const q = new URLSearchParams({ family: fam, category: $('awCategory').value, year: $('awYear').value, q: $('awSearch').value.trim() });
        const d = await fetch('/api/awards?' + q).then(r => r.json()).catch(() => ({ wins: [] }));
        rows = d.wins || [];
        if (!$('awYear').value) {                                  // years present for this award / category
            const ys = [...new Set(rows.map(r => r.year).filter(Boolean))].sort((a, b) => b - a);
            $('awYear').innerHTML = '<option value="">All years</option>' + ys.map(y => `<option>${y}</option>`).join('');
        }
        awRender();
    };

    const playable = r => r.title && r.artist && r.kind !== 'album';
    function track(r) {
        return { title: r.title, artist: r.artist, album: '',
                 stream_url: r.hdd_path ? `/api/audio/stream?path=${encodeURIComponent(r.hdd_path)}&title=${encodeURIComponent(r.title)}&artist=${encodeURIComponent(r.artist)}`
                                        : `/api/audio/stream?artist=${encodeURIComponent(r.artist)}&title=${encodeURIComponent(r.title)}` };
    }
    const shown = () => { const k = $('awKind').value, res = ($('awResult') || {}).value || '';
        return rows.filter(r => (!k || r.kind === k || (k === 'song' && r.kind === 'video')) && (!res || r.result === res)); };

    window.awRender = function () {
        const list = shown();
        $('awBody').innerHTML = list.length ? list.map((r, i) => `<tr>
            <td style="font-family:var(--font-mono);font-weight:700;color:#facc15;">${r.year || ''}</td>
            <td style="font-size:.78rem;color:var(--text-secondary);">${r.result === 'nominated' ? '<span class="aw-res nom" title="Nominated / shortlisted">🎗 nominated</span>' : '<span class="aw-res won" title="Won">🏆 won</span>'} ${esc(r.category)}</td>
            <td>${r.title ? (playable(r)
                    ? `<a class="pill-link" style="font-weight:700;cursor:pointer;" data-i="${i}" onclick="awPlay(+this.dataset.i)" title="▶ Play">${esc(r.title)}</a>${window.App && App.awardBadge ? App.awardBadge(r.artist, r.title) : ''}`
                    : `<a class="pill-link" style="font-weight:700;cursor:pointer;" data-q="${esc(r.artist + ' ' + r.title)}" onclick="window.open('https://www.discogs.com/search/?type=master&q=' + encodeURIComponent(this.dataset.q), '_blank')" title="Find this album on Discogs">${esc(r.title)}</a>`)
                : '<span style="color:var(--text-muted)">—</span>'}</td>
            <td>${r.artist ? `<a class="pill-link" style="cursor:pointer;color:inherit;" data-a="${esc(r.artist)}" onclick="openArtistCard(this.dataset.a)" title="Artist card">${esc(r.artist)}</a>` : ''}</td>
            <td style="font-size:.72rem;color:var(--text-muted);">${KIND[r.kind] || r.kind}</td>
            <td>${playable(r) ? (r.in_library ? `<span class="status-tag status-both">${r.hdd_path ? '✓ Have file' : '✓ In library (cloud)'}</span>` : '<span class="status-tag pill-off">streams</span>') : ''}</td>
            <td><div class="row-tools">${playable(r) ? `<button class="btn btn-sm btn-primary" data-i="${i}" onclick="awPlay(+this.dataset.i)">▶</button>
                <button class="btn btn-sm btn-secondary" data-i="${i}" onclick="awCard(+this.dataset.i)" title="Song card">🎵</button>
                ${r.in_library ? '' : `<button class="btn btn-sm" style="background:#f4902c;border-color:#d97706;color:#000;" data-i="${i}" onclick="awCart(+this.dataset.i)">🛒</button>`}` : ''}
                ${r.kind === 'album' && r.title ? `<button class="btn btn-sm btn-secondary" data-q="${esc(r.artist + ' ' + r.title)}" onclick="switchTab('online_stream'); window.open('https://www.discogs.com/search/?type=master&q=' + encodeURIComponent(this.dataset.q), '_blank')" title="Find this album on Discogs, paste its link in 💿 Discogs">💿 Discogs</button>` : ''}</div></td>
        </tr>`).join('') : '<tr><td colspan="7" style="text-align:center;color:var(--text-muted);padding:2rem;">No winners here yet.</td></tr>';
        if (window.enhanceTables) enhanceTables($('awBody').closest('table'));
    };
    window.awPlay = i => { const list = shown().filter(playable), r = shown()[i]; startPlaybackQueue(list.map(track), Math.max(0, list.indexOf(r))); };
    window.awPlayAll = async () => {
        const list = shown().filter(playable).map(track);
        if (!list.length) return showToast('No winning songs here');
        startPlaybackQueue(typeof sortByPlayCount === 'function' ? await sortByPlayCount(list) : list, 0);
    };
    window.awCard = i => openSongCard(track(shown()[i]));
    window.awCart = i => { const r = shown()[i]; addToDownloadCart({ artist: r.artist, title: r.title, reason: `🏆 ${r.year} ${r.category}` }); };
    window.awAddMissing = async () => {
        const items = shown().filter(r => playable(r) && !r.in_library).map(r => ({ artist: r.artist, title: r.title, reason: `🏆 ${r.year} ${r.category}` }));
        if (!items.length) return showToast('You have every winning song shown');
        if (items.length > 100 && !confirm(`Add ${items.length} winning songs to the Download Cart?`)) return;
        await fetch('/api/download_cart/add', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ items }) });
        showToast(`🛒 ${items.length} winning songs added to the Download Cart`);
    };
    window.awRefresh = async () => {
        await fetch('/api/awards/refresh', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ family: fam }) });
        showToast('⟳ Fetching the winners again from Wikidata…'); setTimeout(loadAwards, 1500);
    };
})();
