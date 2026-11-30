// Artist card: clicking an artist highlights their rows on screen and opens a card with their
// album covers and songs (play what you have, add the rest to the Download Cart).
// openArtistCard(name, filterFn) — filterFn (optional) is the "show only this artist" action for the current list.
(function () {
    let modal = null, cardSongs = [], cardFilter = null;

    const norm = s => String(s || '').toLowerCase().replace(/^(the|a|an)\s+/, '').replace(/[^\p{L}\p{N}]+/gu, '');

    let hitKey = '';
    function highlight(name) {
        hitKey = norm(String(name || '').split(',')[0]);
        applyHighlight();
        watchTables();
    }
    // tables re-render (polling, paging, sorting): keep the chosen artist highlighted
    function applyHighlight() {
        const k = hitKey;
        document.querySelectorAll('tr.artist-hit').forEach(r => r.classList.remove('artist-hit'));
        if (!k) return;
        document.querySelectorAll('table.data-table tbody tr').forEach(tr => {
            const hit = [...tr.querySelectorAll('a, span, strong, td')].some(el =>
                el.children.length === 0 && norm(el.textContent.split(',')[0]) === k);
            if (hit) tr.classList.add('artist-hit');
        });
    }

    // F-10: watch re-rendered tables only while an artist is highlighted
    let reT = null, obs = null;
    function watchTables() {
        if (hitKey && !obs) {
            obs = new MutationObserver(muts => {
                if (!hitKey || !muts.some(m => m.target.tagName === 'TBODY')) return;
                clearTimeout(reT); reT = setTimeout(applyHighlight, 120);
            });
            obs.observe(document.querySelector('.main-content-viewport') || document.body, { childList: true, subtree: true });
        } else if (!hitKey && obs) {
            obs.disconnect(); obs = null;
        }
    }

    function ensure() {
        if (modal) return modal;
        modal = document.createElement('div');
        modal.id = 'artistCardModal';
        modal.innerHTML = `
            <div class="ac-panel" role="dialog" aria-label="Artist card">
                <div class="ac-head">
                    <div><div class="ac-name"></div><div class="ac-sub"></div></div>
                    <div class="ac-actions">
                        <button class="btn btn-secondary btn-sm ac-filter">🔎 Show only this artist</button>
                        <button class="btn btn-primary btn-sm ac-playall" style="background:#10b981;border-color:#059669;">▶ Play all</button>
                        <button class="btn btn-secondary btn-sm ac-close" title="Close">✕</button>
                    </div>
                </div>
                <div class="ac-career"></div>
                <div class="ac-albums"></div>
                <div class="ac-vinyl"></div>
                <div class="ac-awards"></div>
                <div class="ac-liked"></div>
                <div class="ac-songs-wrap"><table class="data-table ac-songs"><thead><tr><th>Song Title</th><th>Album</th><th>Where</th><th>Actions</th></tr></thead><tbody></tbody></table></div>
            </div>`;
        document.body.appendChild(modal);
        modal.addEventListener('click', e => { if (e.target === modal) close(); });
        modal.querySelector('.ac-close').onclick = close;
        modal.querySelector('.ac-playall').onclick = () => playFrom(0);
        modal.querySelector('.ac-filter').onclick = () => { const f = cardFilter; close(); if (f) f(); };
        document.addEventListener('keydown', e => { if (e.key === 'Escape' && modal.style.display === 'flex') close(); });
        return modal;
    }

    function close() { if (modal) modal.style.display = 'none'; }

    // 🎞 career timeline: songs released (per year), chart runs (a bar from first to last week, coloured by peak), awards
    let career = null, careerAwards = null, careerFor = '';
    function renderCareer() {
        const box = modal.querySelector('.ac-career');
        const rel = (career && career.releases) || [], runs = (career && career.runs) || [];
        const aw = [...((careerAwards && careerAwards.won) || []).map(w => ({ ...w, won: true })),
                    ...((careerAwards && careerAwards.nominated) || []).map(w => ({ ...w, won: false }))].filter(w => +w.year);
        if (!career) { box.innerHTML = '<div class="ac-aw-h">🎞 Career</div><div class="ft-muted">Loading…</div>'; return; }
        if (!rel.length && !runs.length && !aw.length) { box.innerHTML = ''; return; }
        const yr = d => +String(d).slice(0, 4), frac = d => { const m = String(d).match(/^(\d{4})-(\d{2})-(\d{2})/); return m ? +m[1] + ((+m[2] - 1) * 30.4 + +m[3]) / 365 : +String(d).slice(0, 4) + 0.5; };
        const ys = [...rel.map(r => yr(r.date)), ...runs.map(r => yr(r.first)), ...runs.map(r => yr(r.last)), ...aw.map(w => +w.year)].filter(y => y > 1900);
        let y0 = Math.min(...ys), y1 = Math.max(...ys) + 1;
        if (y1 - y0 < 5) { y0 -= 2; y1 += 2; }
        const W = Math.max(480, box.clientWidth || 1000), L = 78, R = 10, X = t => L + (t - y0) / (y1 - y0) * (W - L - R);
        // chart runs packed into rows (a new row when bars would touch)
        const rows = [];
        runs.forEach(r => {
            const a = X(frac(r.first)), b = Math.max(X(frac(r.last) + 7 / 365), a + 3);
            let i = rows.findIndex(end => end + 2 < a);
            if (i < 0) { if (rows.length >= 10) i = rows.length - 1; else { rows.push(0); i = rows.length - 1; } }
            rows[i] = Math.max(rows[i], b); r._a = a; r._b = b; r._row = i;
        });
        const RH = 7, relTop = 22, relH = 34, chTop = relTop + relH + 12, chH = Math.max(rows.length, 1) * (RH + 2), awTop = chTop + chH + 12, H = awTop + 26;
        const per = {}; rel.forEach(r => (per[yr(r.date)] = per[yr(r.date)] || []).push(r.title));
        const most = Math.max(1, ...Object.values(per).map(v => v.length));
        const peakCol = p => p <= 1 ? '#fbbf24' : p <= 10 ? '#f4902c' : p <= 40 ? '#38bdf8' : '#64748b';
        const step = (y1 - y0) > 40 ? 10 : (y1 - y0) > 16 ? 5 : (y1 - y0) > 8 ? 2 : 1;
        let g = '';
        for (let y = Math.ceil(y0 / step) * step; y <= y1; y += step)
            g += `<line x1="${X(y)}" x2="${X(y)}" y1="14" y2="${H - 4}" class="ac-cg"/><text x="${X(y)}" y="11" class="ac-cy">${y}</text>`;
        g += `<text x="0" y="${relTop + relH / 2 + 4}" class="ac-cl">Released</text><text x="0" y="${chTop + Math.min(chH, 20) / 2 + 4}" class="ac-cl">Charts</text><text x="0" y="${awTop + 15}" class="ac-cl">Awards</text>`;
        const bw = Math.max(3, (W - L - R) / (y1 - y0) - 2);
        Object.entries(per).forEach(([y, list]) => {
            const h = Math.max(3, list.length / most * relH);
            g += `<rect x="${X(+y) + 1}" y="${relTop + relH - h}" width="${bw}" height="${h}" rx="1.5" class="ac-crel"><title>${y} · ${list.length} song${list.length === 1 ? '' : 's'} first released:\n${escapeHtml(list.slice(0, 25).join('\n'))}${list.length > 25 ? '\n…' : ''}</title></rect>`;
        });
        runs.forEach(r => {
            g += `<rect x="${r._a}" y="${chTop + r._row * (RH + 2)}" width="${r._b - r._a}" height="${RH}" rx="2" fill="${peakCol(r.peak)}"><title>${escapeHtml(r.title)} — ${escapeHtml(r.chart)}\npeak #${r.peak} · ${r.weeks} week${r.weeks === 1 ? '' : 's'} · ${r.first} → ${r.last}</title></rect>`;
        });
        const ay = {}; aw.forEach(w => (ay[w.year] = ay[w.year] || []).push(w));
        Object.entries(ay).forEach(([y, list]) => {
            const won = list.filter(w => w.won).length;
            g += `<text x="${X(+y) + bw / 2}" y="${awTop + 15}" class="ac-caw">${won ? '🏆' : '🎗'}${list.length > 1 ? `<tspan class="ac-cn">${list.length}</tspan>` : ''}<title>${y}: ${won} won · ${list.length - won} nominated\n${escapeHtml(list.slice(0, 20).map(w => `${w.won ? '🏆' : '🎗'} ${w.award} · ${w.category}${w.title ? ' — ' + w.title : ''}`).join('\n'))}</title></text>`;
        });
        const best = runs.length ? Math.min(...runs.map(r => r.peak)) : 0;
        box.innerHTML = `<div class="ac-aw-h">🎞 Career <small>${y0}–${y1 - 1} · ${rel.length} songs released · ${runs.length} chart runs${best ? ' · best #' + best : ''} · ${aw.length} awards &amp; nominations</small>
            <span class="ac-ckey"><i style="background:#fbbf24"></i>#1 <i style="background:#f4902c"></i>top 10 <i style="background:#38bdf8"></i>top 40 <i style="background:#64748b"></i>lower</span></div>
            <svg class="ac-csvg" viewBox="0 0 ${W} ${H}" width="${W}" height="${H}">${g}</svg>`;
    }

    const cover = (artist, album) => `/api/cover?artist=${encodeURIComponent(artist || '')}&album=${encodeURIComponent(album || '')}`;
    // a song plays if there is a local file or a known online copy (YouTube link from your playlists)
    const onlineUrl = s => /^https?:/.test(s.gdrive_path || '') ? s.gdrive_path : '';
    const playable = () => cardSongs.filter(s => s.hdd_path || onlineUrl(s));
    const streamOf = s => {
        if (s.hdd_path) return `/api/audio/stream?path=${encodeURIComponent(s.hdd_path)}&title=${encodeURIComponent(s.title || '')}&artist=${encodeURIComponent(s.artist || '')}`;
        const m = onlineUrl(s).match(/[?&]v=([\w-]{6,})/) || onlineUrl(s).match(/youtu\.be\/([\w-]{6,})/);
        return `/api/audio/stream?title=${encodeURIComponent(s.title || '')}&artist=${encodeURIComponent(s.artist || '')}${m ? '&video_id=' + m[1] : ''}`;
    };

    function playFrom(i) {
        const list = playable();
        if (!list.length) { showToast('None of these songs have a downloaded file yet — add them to the cart'); return; }
        startPlaybackQueue(list.map(s => ({
            title: s.title, artist: s.artist, album: s.album || '', cover_url: cover(s.artist, s.album),
            stream_url: streamOf(s)
        })), Math.max(0, i));
    }

    window.artistCardPlay = id => playFrom(playable().findIndex(s => s.id == id));
    // Jump: close the card and show the song in All Songs (search by its title, this artist highlighted)
    window.artistCardJump = id => {
        const s = cardSongs.find(x => x.id == id);
        if (!s) return;
        close();
        switchTab('all');
        const inp = document.getElementById('searchInput');
        if (inp) inp.value = s.title;
        currentPage = 1;
        loadTabData().then(() => highlight(s.artist));
    };
    window.artistCardCart = id => {
        const s = cardSongs.find(x => x.id == id);
        if (s) addToDownloadCart({ artist: s.artist, title: s.title, album: s.album, reason: 'Artist card' });
    };
    window.artistCardAlbum = album => {
        const tb = modal.querySelector('.ac-songs tbody');
        [...tb.rows].forEach(r => r.style.display = (!album || r.dataset.album === album) ? '' : 'none');
        modal.querySelectorAll('.ac-album').forEach(a => a.classList.toggle('active', a.dataset.album === album));
    };

    window.openArtistCard = async function (name, filterFn) {
        if (!name) return;
        highlight(name);
        cardFilter = filterFn || null;
        const m = ensure();
        m.querySelector('.ac-filter').style.display = filterFn ? '' : 'none';
        m.querySelector('.ac-name').textContent = name;
        m.querySelector('.ac-sub').textContent = 'Loading…';
        m.querySelector('.ac-albums').innerHTML = '';
        m.querySelector('.ac-vinyl').innerHTML = '';
        m.querySelector('.ac-awards').innerHTML = '';
        m.querySelector('.ac-liked').innerHTML = '';
        career = null; careerAwards = null; careerFor = name; renderCareer();
        fetch(`/api/charts/artist_career?artist=${encodeURIComponent(name)}`).then(r => r.json()).then(c => {
            if (careerFor !== name) return; career = c; renderCareer();
        }).catch(() => { if (careerFor === name) { career = { runs: [], releases: [] }; renderCareer(); } });
        fetch('/api/crates/thumbs_up').then(r => r.json()).then(d => {            // 👍 songs by this artist you liked
            const k = x => String(x || '').toLowerCase().split(/,| & | feat\.? | ft\.? | and | x /i)[0].replace(/^the\s+/, '').replace(/[^a-z0-9]+/g, '');
            const ak = k(name), list = (d.tracks || d.items || d || []).filter(t => { const tk = k(t.artist); return ak && tk && (tk.includes(ak) || ak.includes(tk)); });
            if (!list.length) return;
            m.querySelector('.ac-liked').innerHTML = `<div class="ac-aw-h">👍 Liked <small>${list.length}</small></div><div class="ac-aw-list">${list.map((t, i) =>
                `<a class="status-tag pill-off ac-aw" style="cursor:pointer;" data-i="${i}" title="Liked ${escapeHtml((t.rated_at || '').slice(0, 10))} — song card">❤ ${escapeHtml(t.title)}</a>`).join(' ')}</div>`;
            m.querySelectorAll('.ac-liked [data-i]').forEach(a => a.onclick = () => { const t = list[+a.dataset.i];
                openSongCard({ title: t.title, artist: t.artist, album: t.album || '', cover_url: t.cover_url, stream_url: t.stream_url || '' }); });
        }).catch(() => {});
        fetch(`/api/awards/artist?artist=${encodeURIComponent(name)}`).then(r => r.json()).then(a => {   // 🏆 awards · 🎗 nominations
            const chip = (w, e) => `<span class="status-tag pill-off ac-aw" title="${escapeHtml(w.award)}${w.region ? ' · ' + escapeHtml(w.region) : ''}">${e || w.emoji} ${w.year || ''} ${escapeHtml(w.award)} · ${escapeHtml(w.category)}${w.title ? ' — ' + escapeHtml(w.title) : ''}</span>`;
            const sec = (list, label, e) => list.length ? `<div class="ac-aw-h">${label} <small>${list.length}</small></div><div class="ac-aw-list">${list.slice(0, 60).map(w => chip(w, e)).join(' ')}${list.length > 60 ? ` <span class="ft-muted">+${list.length - 60} more</span>` : ''}</div>` : '';
            m.querySelector('.ac-awards').innerHTML = sec(a.won || [], '🏆 Awards') + sec(a.nominated || [], '🎗 Nominations', '🎗');
            if (careerFor === name) { careerAwards = a; if (career) renderCareer(); }
        }).catch(() => {});
        m.querySelector('.ac-songs tbody').innerHTML = '';
        m.style.display = 'flex';
        try {
            const d = await (await fetch(`/api/artist_card?artist=${encodeURIComponent(name)}`)).json();
            cardSongs = d.songs || [];
            const local = playable().length;
            m.querySelector('.ac-name').textContent = d.artist || name;
            m.querySelector('.ac-sub').textContent = `${(d.total_songs || 0).toLocaleString()} songs · ${(d.albums || []).length} albums · ${local} playable` +
                (d.vinyl && d.vinyl.length ? ` · ${d.vinyl.length} on vinyl` : '');
            m.querySelector('.ac-albums').innerHTML = (d.albums || []).map(a => `
                <button class="ac-album" data-album="${escapeHtml(a.album)}" onclick="artistCardAlbum(this.classList.contains('active') ? '' : this.dataset.album)" title="${escapeHtml(a.album)} — ${a.tracks} songs (${a.local} playable)">
                    <img src="${cover(a.artist, a.album)}" loading="lazy" alt="" onerror="this.style.visibility='hidden'">
                    <span class="ac-album-name">${escapeHtml(a.album || 'Unknown album')}</span>
                    <span class="ac-album-n">${a.tracks}</span>
                </button>`).join('') || '<div class="ft-muted">No albums in the library.</div>';
            m.querySelector('.ac-vinyl').innerHTML = (d.vinyl || []).length
                ? '📀 On vinyl: ' + d.vinyl.map(v => `<span class="status-tag pill-off" title="${escapeHtml(v.where || '')}">${escapeHtml(v.album)}</span>`).join(' ') : '';
            m.querySelector('.ac-songs tbody').innerHTML = cardSongs.map(s => `
                <tr data-album="${escapeHtml(s.album || '')}">
                    <td><a class="pill-link" style="font-weight:700;cursor:pointer;" onclick="artistCardJump(${s.id})" title="Jump to this song in All Songs">${escapeHtml(s.title)}</a></td>
                    <td style="color: var(--text-secondary);">${escapeHtml(s.album || '')}</td>
                    <td><span class="status-tag ${typeof getStatusClass === 'function' ? getStatusClass(s.status) : ''}">${escapeHtml(s.status || '')}</span>
                        ${typeof downloadErrorFlag === 'function' ? downloadErrorFlag(s.artist, s.title) : ''}</td>
                    <td><div class="row-tools">${(s.hdd_path || onlineUrl(s))
                        ? `<button class="btn btn-sm btn-primary" style="background:#10b981;border-color:#059669;" onclick="artistCardPlay(${s.id})" title="${s.hdd_path ? 'Play the local file' : 'Stream your online copy'}">▶ Play</button>
                           <button class="btn btn-secondary btn-sm" onclick="artistCardJump(${s.id})" title="Jump to it in All Songs">↗ Jump</button>`
                        : `<button class="btn btn-sm btn-primary" style="background:#f4902c;border-color:#d97706;color:#000;" onclick="artistCardCart(${s.id})">🛒 Add to cart</button>`}</div></td>
                </tr>`).join('') || '<tr><td colspan="4" style="text-align:center;color:var(--text-muted);padding:1.5rem;">No songs by this artist in the library yet.</td></tr>';
        } catch (e) {
            m.querySelector('.ac-sub').textContent = 'Could not load this artist.';
        }
    };
})();
