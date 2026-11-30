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
