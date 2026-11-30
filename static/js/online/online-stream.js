/* 📡 Online Stream — a Discogs link becomes a playlist. Data: /api/discogs/* (functions/online/discogs_stream.py). */
(function () {
    let cur = null;                                       // {release, tracks}
    const esc = s => (window.escapeHtml ? escapeHtml(s ?? '') : String(s ?? ''));
    const $ = id => document.getElementById(id);

    function track(t) {
        const rel = cur.release;
        return { title: t.title, artist: t.artist, album: rel.compilation ? '' : (rel.title || ''), cover_url: rel.cover || rel.thumb || '',
                 stream_url: t.hdd_path ? `/api/audio/stream?path=${encodeURIComponent(t.hdd_path)}&title=${encodeURIComponent(t.title)}&artist=${encodeURIComponent(t.artist)}`
                                        : `/api/audio/stream?artist=${encodeURIComponent(t.artist)}&title=${encodeURIComponent(t.title)}${t.duration_s ? '&duration=' + t.duration_s : ''}` };
    }

    window.osLoad = async function (url) {
        url = url || $('osUrl').value.trim();
        if (!url) return;
        $('osUrl').value = url;
        $('osRelease').innerHTML = '<div class="os-muted">Reading the release from Discogs…</div>';
        $('osTableWrap').style.display = 'none';
        try {
            const r = await fetch('/api/discogs/load', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ url }) });
            const d = await r.json();
            if (!r.ok || d.error) throw new Error(d.error || ('HTTP ' + r.status));
            if (d.kind === 'label' || d.kind === 'artist') { cur = null; renderLabel(d); loadSaved(); return; }
            cur = d; render(); loadSaved();
        } catch (e) { $('osRelease').innerHTML = `<div class="os-err">✗ ${esc(e.message)}</div>`; }
    };

    function renderLabel(d) {
        const L = d.label;
        $('osTableWrap').style.display = 'none';
        $('osRelease').innerHTML = `
            <div class="os-head">
                ${L.image ? `<img src="${esc(L.image)}" alt="" referrerpolicy="no-referrer">` : ''}
                <div>
                    <h3>${d.kind === 'artist' ? '🎤' : '🏷'} ${esc(L.name)} <span class="status-tag pill-off" style="vertical-align:middle;">${d.kind}</span></h3>
                    <div class="os-sub2" style="max-width:70ch;">${esc(L.profile)}</div>
                    <div class="os-stat">${d.releases.length} ${d.kind === 'artist' ? 'albums & releases' : 'releases'} — open one, or tick some (none ticked = all)
                        <label style="margin-left:.6rem;cursor:pointer;"><input type="checkbox" id="osPickAll"> tick all</label> · <span id="osPicked">0 ticked</span></div>
                    <div class="os-actions">
                        <button class="btn btn-primary btn-sm" id="osLabelAll">▶ Play as one playlist</button>
                        <button class="btn btn-sm" id="osDownloadAll" style="background:linear-gradient(135deg,#f4902c,#d97706);border:none;color:#000;font-weight:700;"
                                title="Every song of the ticked (or all) releases you don't have → the Download Cart">⬇ Download the collection</button>
                        <a class="btn btn-secondary btn-sm" href="${esc(L.url)}" target="_blank" rel="noopener">Discogs ↗</a>
                    </div>
                </div>
            </div>
            <div class="os-releases">${d.releases.map(r => `<button class="os-rel" data-u="${esc(r.url)}" title="${esc(r.format)}${r.catno && r.catno !== 'none' ? ' · ' + esc(r.catno) : ''}">
                <input type="checkbox" class="os-pick" data-u="${esc(r.url)}" onclick="event.stopPropagation()">
                ${r.thumb ? `<img src="${esc(r.thumb)}" alt="" referrerpolicy="no-referrer">` : '<span class="os-noimg">💿</span>'}
                <b>${esc(r.title)}</b><small>${esc(r.year)}${r.format ? ' · ' + esc(r.format) : ''}</small></button>`).join('')}</div>`;
        $('osRelease').querySelectorAll('.os-rel').forEach(b => b.onclick = () => osLoad(b.dataset.u));
        const picks = () => { const t = [...$('osRelease').querySelectorAll('.os-pick:checked')].map(x => x.dataset.u); return t.length ? t : d.releases.map(r => r.url); };
        const upd = () => { $('osPicked').textContent = `${$('osRelease').querySelectorAll('.os-pick:checked').length} ticked`; };
        $('osRelease').querySelectorAll('.os-pick').forEach(x => x.onchange = upd);
        $('osPickAll').onchange = e => { $('osRelease').querySelectorAll('.os-pick').forEach(x => { x.checked = e.target.checked; }); upd(); };
        const post = (u, b) => fetch(u, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(b) }).then(r => r.json());
        $('osLabelAll').onclick = async () => {
            const urls = picks(), btn = $('osLabelAll');
            btn.disabled = true; btn.textContent = `Reading ${urls.length} tracklists (about ${Math.ceil(urls.length * 1.2)} s the first time)…`;
            const x = await post('/api/discogs/combine', { urls, title: `${L.name}${urls.length < d.releases.length ? ` — ${urls.length} releases` : ' — everything'}` });
            btn.disabled = false; btn.textContent = '▶ Play as one playlist';
            if (x.error) { showToast('✗ ' + x.error); return; }
            x.release.cover = L.image; cur = x; render(); loadSaved();
        };
        $('osDownloadAll').onclick = async () => {
            const urls = picks(), btn = $('osDownloadAll'), title = L.name;
            btn.disabled = true; btn.textContent = `Reading ${urls.length} tracklists…`;
            const dry = await post('/api/discogs/collection', { urls, title, dry_run: true });
            btn.disabled = false; btn.textContent = '⬇ Download the collection';
            if (!dry.to_cart) { showToast(`You already have all ${dry.songs || 0} songs`); return; }
            if (!confirm(`${dry.songs} songs on ${urls.length} releases — you have ${dry.have}.\nAdd the other ${dry.to_cart} to the Download Cart?`)) return;
            const r = await post('/api/discogs/collection', { urls, title });
            showToast(`⬇ ${r.added} songs added to the Download Cart — they download at the cart's gentle pace`);
        };
    }

    function render() {
        const rel = cur.release, n = cur.tracks.length;
        $('osRelease').innerHTML = `
            <div class="os-head">
                ${rel.cover ? `<img src="${esc(rel.cover)}" alt="" referrerpolicy="no-referrer">` : ''}
                <div>
                    <h3>${esc(rel.title)} ${rel.compilation ? '<span class="status-tag" style="background:rgba(168,85,247,.18);border:1px solid #a855f7;color:#c084fc;vertical-align:middle;">📀 Compilation</span>' : ''}</h3>
                    <div class="os-sub">${esc(rel.artist)}${rel.year ? ' · ' + esc(rel.year) : ''}${rel.country ? ' · ' + esc(rel.country) : ''}</div>
                    <div class="os-sub2">${esc((rel.labels || []).join(', '))}${rel.formats && rel.formats.length ? ' · ' + esc(rel.formats.join(', ')) : ''}</div>
                    <div class="os-chips">${(rel.genres || []).map(g => `<span class="status-tag pill-off">${window.App && App.genreIcon ? App.genreIcon(g) : ''} ${esc(g)}</span>`).join('')}</div>
                    <div class="os-stat">${n} songs · <b>${cur.have}</b> in your library · ${n - cur.have} stream</div>
                    <div class="os-actions">
                        <button class="btn btn-primary btn-sm" onclick="osPlay(0, false, true)" title="Most-played first">▶ Play all</button>
                        <button class="btn btn-secondary btn-sm" onclick="osPlay(0, true, true)" title="Most-played first">▶ Play what I have</button>
                        <button class="btn btn-sm" style="background:linear-gradient(135deg,#f4902c,#d97706);border:none;color:#000;font-weight:700;" onclick="osAddMissing()">🛒 Add missing to cart</button>
                        <button class="btn btn-secondary btn-sm" onclick="osCrate()" ${String(rel.id).startsWith('label-') ? 'style="display:none"' : ''} title="Saves it as CRATE.Discogs.<title> — Playlist Sync can then put it on YouTube">💾 Save as crate</button>
                        <a class="btn btn-secondary btn-sm" href="${esc(rel.url)}" target="_blank" rel="noopener">Discogs ↗</a>
                    </div>
                </div>
            </div>`;
        let lastSection = null;
        $('osBody').innerHTML = cur.tracks.map((t, i) => {
            const head = t.section && t.section !== lastSection ? `<tr class="os-section"><td colspan="6">${esc(t.section)}</td></tr>` : '';
            lastSection = t.section;
            return head + `<tr>
                <td style="font-family:var(--font-mono);color:var(--text-muted);">${esc(t.position)}</td>
                <td><a class="pill-link" style="font-weight:700;cursor:pointer;" data-i="${i}" onclick="osPlay(+this.dataset.i)">${esc(t.title)}</a>${window.App && App.awardBadge ? App.awardBadge(t.artist, t.title) : ''}</td>
                <td>${esc(t.artist)}${cur.release.compilation ? `<div class="os-on">📀 on ${esc(t.on || (cur.release.title + ' · ' + t.position))}</div>` : ''}</td>
                <td style="font-family:var(--font-mono);">${esc(t.duration)}</td>
                <td>${t.in_library ? `<span class="status-tag status-both">${t.hdd_path ? '✓ Have file' : '✓ In library (cloud)'}</span>` : '<span class="status-tag pill-off">streams</span>'}</td>
                <td><div class="row-tools"><button class="btn btn-sm btn-primary" data-i="${i}" onclick="osPlay(+this.dataset.i)">▶</button>
                    <button class="btn btn-sm btn-secondary" data-i="${i}" onclick="osCard(+this.dataset.i)" title="Song card">🎵</button>
                    ${t.in_library ? '' : `<button class="btn btn-sm" style="background:#f4902c;border-color:#d97706;color:#000;" data-i="${i}" onclick="osCart(+this.dataset.i)">🛒</button>`}</div></td>
            </tr>`;
        }).join('');
        $('osTableWrap').style.display = '';
        if (window.enhanceTables) enhanceTables($('osTableWrap'));
    }

    // ▶ Play all / Play what I have: the whole set, most-played first. Clicking one song: from that song, in list order.
    window.osPlay = async function (i, onlyHave, whole) {
        if (!cur) return;
        let list = cur.tracks.map((t, k) => [t, k]).filter(([t]) => t.title && (!onlyHave || t.hdd_path));
        if (!list.length) { window.showToast && showToast('None of these songs are on this computer yet'); return; }
        if (whole && typeof sortByPlayCount === 'function') {
            const q = await sortByPlayCount(list.map(([t]) => track(t)));
            startPlaybackQueue(q, 0);
            return;
        }
        const start = Math.max(0, list.findIndex(([, k]) => k === i));
        startPlaybackQueue(list.map(([t]) => track(t)), start);
    };
    window.osCard = i => { if (cur && window.openSongCard) openSongCard(track(cur.tracks[i])); };
    window.osCart = i => {
        const t = cur.tracks[i];
        addToDownloadCart({ artist: t.artist, title: t.title, album: cur.release.compilation ? '' : (cur.release.title || ''),
                            reason: cur.release.compilation ? `On the compilation ${cur.release.title} (${t.position})` : `Discogs: ${cur.release.title}` });
    };
    window.osAddMissing = async function () {
        const comp = cur.release.compilation;               // a compilation is not the song's album: the library files it on its own album
        const items = cur.tracks.filter(t => !t.in_library && t.title).map(t => ({ artist: t.artist, title: t.title, album: comp ? '' : (cur.release.title || ''),
            reason: comp ? `On the compilation ${cur.release.title} (${t.position})` : `Discogs: ${cur.release.title}` }));
        if (!items.length) { showToast('You already have every song on this release'); return; }
        await fetch('/api/download_cart/add', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ items }) });
        showToast(`🛒 ${items.length} songs added to the Download Cart`);
    };
    window.osCrate = async function () {
        const r = await fetch('/api/discogs/crate', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ release_id: cur.release.id }) }).then(x => x.json());
        showToast(r.crate ? `💾 Saved as ${r.crate} (${r.tracks} songs) — submit it from Playlist Sync` : ('✗ ' + (r.error || 'could not save')));
        loadSaved();
    };

    async function loadSaved() {
        const d = await fetch('/api/discogs/saved').then(r => r.json()).catch(() => ({ saved: [] }));
        $('osSaved').innerHTML = (d.saved || []).map(s => `<button class="os-saved-item" data-u="${esc(s.url)}" onclick="osLoad(this.dataset.u)">
                ${s.thumb ? `<img src="${esc(s.thumb)}" alt="" referrerpolicy="no-referrer">` : ''}<span><b>${esc(s.title)}</b><small>${esc(s.artist)}${s.year ? ' · ' + esc(s.year) : ''} · ${s.tracks} songs${s.crate ? ' · 💾 crate' : ''}</small></span></button>`).join('')
            || '<span class="os-muted">None yet.</span>';
    }
    window.loadOnlineStream = function () { loadSaved(); };
})();
