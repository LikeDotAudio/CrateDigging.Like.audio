/* library.like.audio — ▶ YouTube Playlists: your playlists, the crates pushed to YouTube and 👍 Liked Music, as stored at
   home (read-only here — syncing needs the owner's YouTube sign-in and only runs on the home computer).
   The address holds the playlist: #playlists?id=<playlist> */
(function () {
    const $ = id => document.getElementById(id);
    const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
    const norm = s => String(s || '').toLowerCase().normalize('NFKD').replace(/[̀-ͯ]/g, '');
    const api = q => fetch('_api/charts.php?' + new URLSearchParams(q)).then(r => { if (!r.ok) throw new Error('HTTP ' + r.status); return r.json(); });
    const KIND = { crate: '📦 Crates on YouTube Music', likes: '👍 Thumbs Up → Liked Music' };
    let pls = null, tracks = [], cur = null;

    async function view() {
        if (!pls) {
            pls = (await api({ action: 'playlists' })).playlists || [];
            $('plSel').onchange = () => { SITE.saveUrl('playlists', { id: $('plSel').value }); load(); };
            $('plKind').addEventListener('change', fill);
            $('plq').oninput = render; $('plmiss').onchange = render;
        }
        fill();
    }
    function fill() {
        const k = $('plKind').value, want = SITE.params().get('id') || (cur && cur.id);
        const list = pls.filter(p => !k || p.kind === k);
        $('plSel').innerHTML = Object.keys(KIND).map(g => {
            const ps = list.filter(p => p.kind === g);
            return ps.length ? `<optgroup label="${KIND[g]}">${ps.map(p => `<option value="${esc(p.id)}">${esc(p.title)} · ${(+p.tracks || 0).toLocaleString()}${p.privacy === 'PRIVATE' ? ' · 🔒 private' : p.privacy === 'PUBLIC' ? ' · 🌐 public' : ''}</option>`).join('')}</optgroup>` : '';
        }).join('');
        if (want && list.some(p => p.id === want)) $('plSel').value = want;
        load();
    }
    async function load() {
        cur = pls.find(p => p.id === $('plSel').value);
        if (!cur) { tracks = []; render(); return; }
        $('plRows').innerHTML = '<tr><td colspan="5" class="miss">Loading…</td></tr>';
        tracks = (await api({ action: 'playlist', id: cur.id })).tracks || [];
        render();
    }
    function render() {
        if (!cur) { $('plHead').textContent = pls && pls.length ? '' : 'No playlists in the hosted database yet.'; $('plRows').innerHTML = ''; return; }
        const q = norm($('plq').value), miss = $('plmiss').checked;
        const rows = tracks.filter(t => (!miss || !+t[4]) && (!q || norm((t[2] || '') + ' ' + (t[3] || '')).includes(q)));
        const priv = cur.privacy === 'PRIVATE' ? ' · 🔒 private on YouTube (the link opens for its owner only)' : '';
        $('plHead').innerHTML = `<a href="${esc(cur.url)}" target="_blank" rel="noopener">${esc(cur.title)} on YouTube ↗</a>${esc(priv)} · `
            + esc(`${tracks.length} tracks · ${tracks.filter(t => +t[4]).length} in your library${cur.updated ? ' · synced ' + cur.updated : ''}`);
        $('plRows').innerHTML = rows.slice(0, 3000).map((t, i) => {
            const yt = t[1] ? `<a href="https://music.youtube.com/watch?v=${encodeURIComponent(t[1])}" target="_blank" rel="noopener" title="YouTube Music">▶</a>` : '';
            const title = t[2] || (t[1] ? `video ${t[1]}` : '—');
            return `<tr><td class="rank">${i + 1}</td>
                <td class="t">${t[2] ? `<a class="cl" data-card="song" data-t="${esc(t[2])}" data-a="${esc(t[3] || '')}"><b>${esc(title)}</b></a>` : `<span class="miss">${esc(title)}</span>`}</td>
                <td class="a">${t[3] ? `<a class="cl" data-card="artist" data-a="${esc(t[3])}">${esc(t[3])}</a>` : ''}</td>
                <td class="hide-s">${+t[4] ? '<span class="have">✓ in library</span>' : '<span class="miss">—</span>'}</td>${SITE.links(t[2] || '', t[3] || '', t[5], t[6], yt)}</tr>`;
        }).join('') || '<tr><td colspan="5" class="miss">Nothing matches.</td></tr>';
    }
    SITE.views.playlists = view;
})();
