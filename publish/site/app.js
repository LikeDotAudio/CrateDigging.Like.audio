/* library.like.audio — router + the Library (songs / albums). Data: data/songs.json (built at home). */
(function () {
    const $ = id => document.getElementById(id);
    const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
    const norm = s => String(s || '').toLowerCase().normalize('NFKD').replace(/[̀-ͯ]/g, '');
    const PAGE = 150, APP = 'http://localhost:33333';
    const SITE = window.SITE = window.SITE || { views: {}, esc, norm, APP };
    let songs = [], shown = [], limit = PAGE, albums = null, alShown = [], alLimit = PAGE;

    SITE.toast = m => { const t = $('toast'); t.textContent = m; t.hidden = false; clearTimeout(t._h); t._h = setTimeout(() => { t.hidden = true; }, 1800); };
    SITE.links = function (title, artist, local, drive, extra) {
        const d = drive ? `https://drive.google.com/file/d/${encodeURIComponent(drive)}/view` : '';
        const home = local ? `${APP}/#/play?path=${encodeURIComponent(local)}&title=${encodeURIComponent(title)}&artist=${encodeURIComponent(artist)}`
                           : `${APP}/#/tab/all?search=${encodeURIComponent(title)}`;
        return `<td class="links">${extra || ''}<a href="${esc(d)}" target="_blank" rel="noopener" class="${d ? '' : 'off'}" title="${d ? 'Open on Google Drive' : 'Not on Google Drive'}">☁</a>` +
               `<a href="${esc(home)}" target="_blank" rel="noopener" title="Open in CrateDigging on your computer (when the app is running)">🏠</a>` +
               `<button data-copy="${esc(local || '')}" class="${local ? '' : 'off'}" title="${local ? 'Copy the local path' : 'No local file'}">📋</button></td>`;
    };
    document.addEventListener('click', e => {
        const b = e.target.closest('button[data-copy]');
        if (b && b.dataset.copy) navigator.clipboard.writeText(b.dataset.copy).then(() => SITE.toast('📋 Path copied'), () => SITE.toast(b.dataset.copy));
    });

    SITE.ready = (async () => {
        const [d, meta] = await Promise.all([fetch('data/songs.json').then(r => r.json()), fetch('data/meta.json').then(r => r.json()).catch(() => ({}))]);
        songs = d.rows.map(r => ({ title: r[0], artist: d.artists[r[1]], album: d.albums[r[2]], cat: d.categories[r[3]], fmt: d.formats[r[4]],
                                   where: r[5], local: r[6], drive: r[7], id: r[8], mb: r[9], added: r[10], lyrics: r[11], awards: r[12] || [], vinyl: r[13] || '' }));
        songs.forEach(s => { s.hay = norm(`${s.title} ${s.artist} ${s.album}`); });
        SITE.songs = songs; SITE.meta = meta;
        $('stats').innerHTML = `${(meta.songs || songs.length).toLocaleString()} songs<br>${(meta.artists || 0).toLocaleString()} artists<br>${(meta.drive_links || 0).toLocaleString()} Drive links<br>${(meta.records || 0).toLocaleString()} records<br>${meta.database ? `database ${meta.database.mb} MB<br>` : ''}<small>built ${esc(meta.built || '')}</small>`;
        $('cat').innerHTML += d.categories.filter(Boolean).sort().map(c => `<option>${esc(c)}</option>`).join('');
    })();

    // ------------------------------------------------------------ songs
    function apply() {
        const words = norm($('q').value).split(/\s+/).filter(Boolean), w = $('where').value, c = $('cat').value, onlyAw = $('aw').checked;
        shown = songs.filter(s => (!w || (w === 'v' ? !!s.vinyl : String(s.where) === w)) && (!c || s.cat === c) && (!onlyAw || s.awards.length) && words.every(x => s.hay.includes(x)));
        const by = { added: (a, b) => (b.added || '').localeCompare(a.added || ''), artist: (a, b) => a.artist.localeCompare(b.artist) || a.album.localeCompare(b.album),
                     title: (a, b) => a.title.localeCompare(b.title), album: (a, b) => a.album.localeCompare(b.album),
                     awards: (a, b) => b.awards.length - a.awards.length || a.artist.localeCompare(b.artist) }[$('sort').value];
        shown.sort(by);
        limit = PAGE;
        render();
    }
    const whereTag = s => s.where === 3 ? '<span class="tag b">both</span>' : s.where === 2 ? '<span class="tag d">Drive</span>' : s.where === 1 ? '<span class="tag l">this computer</span>' : '';
    function render() {
        $('rows').innerHTML = shown.slice(0, limit).map(s => `<tr>
            <td class="t"><a class="cl" data-card="song" data-t="${esc(s.title)}" data-a="${esc(s.artist)}" data-al="${esc(s.album)}"><b>${esc(s.title)}</b></a>${s.awards.length ? `<span class="aw" title="${esc(s.awards.join('\n'))}">🏆${s.awards.length > 1 ? s.awards.length : ''}</span>` : ''}${s.vinyl ? `<span class="vinyl" title="On the record shelf">📀 ${esc(s.vinyl)}</span>` : ''}
                ${s.local ? `<div class="sub">${esc(s.local)}</div>` : (s.drive ? `<div class="sub">☁ ${esc(s.drive)}</div>` : '')}</td>
            <td class="a"><a class="cl" data-card="artist" data-a="${esc(s.artist)}">${esc(s.artist)}</a></td><td class="al">${s.album ? `<a class="cl" data-card="album" data-a="${esc(s.artist)}" data-al="${esc(s.album)}">${esc(s.album)}</a>` : ''}</td>
            <td class="hide-s">${esc(s.fmt)}${s.mb ? ` · ${s.mb} MB` : ''}</td><td class="hide-s">${whereTag(s)}</td>
            <td class="hide-s" style="font-family:ui-monospace,monospace;font-size:.75rem;color:var(--muted)">${esc((s.added || '').slice(0, 10))}</td>
            ${SITE.links(s.title, s.artist, s.local, s.id)}</tr>`).join('');
        $('count').textContent = `${shown.length.toLocaleString()} songs${shown.length > limit ? ` · showing ${limit.toLocaleString()}` : ''}`;
        $('more').hidden = shown.length <= limit;
    }
    SITE.views.library = async () => { await SITE.ready; const p = new URLSearchParams(location.hash.split('?')[1] || ''); if (p.get('q') != null) $('q').value = p.get('q'); apply(); };

    // ------------------------------------------------------------ albums
    function buildAlbums() {
        const m = new Map();
        songs.forEach(s => {
            if (!s.album) return;
            const k = norm(s.artist) + '|' + norm(s.album);
            let a = m.get(k);
            if (!a) m.set(k, a = { album: s.album, artist: s.artist, n: 0, local: 0, drive: 0, vinyl: '', added: '', awards: 0 });
            a.n++; if (s.where & 1) a.local++; if (s.where & 2) a.drive++; if (s.vinyl) a.vinyl = s.vinyl;
            if ((s.added || '') > a.added) a.added = s.added || ''; a.awards += s.awards.length;
        });
        albums = [...m.values()];
        albums.forEach(a => { a.hay = norm(a.album + ' ' + a.artist); });
    }
    function alApply() {
        if (!albums) buildAlbums();
        const words = norm($('alq').value).split(/\s+/).filter(Boolean), w = $('alwhere').value;
        alShown = albums.filter(a => (!w || (w === 'v' ? !!a.vinyl : w === '1' ? a.local : a.drive)) && words.every(x => a.hay.includes(x)));
        const by = { artist: (a, b) => a.artist.localeCompare(b.artist) || a.album.localeCompare(b.album), album: (a, b) => a.album.localeCompare(b.album),
                     songs: (a, b) => b.n - a.n, added: (a, b) => b.added.localeCompare(a.added) }[$('alsort').value];
        alShown.sort(by); alLimit = PAGE; alRender();
    }
    function alRender() {
        $('alrows').innerHTML = alShown.slice(0, alLimit).map((a, i) => `<tr>
            <td><span class="al-link" data-i="${i}">${esc(a.album)}</span>${a.awards ? ' <span class="aw" title="award-winning songs on it">🏆</span>' : ''}${a.vinyl ? `<span class="vinyl">📀 ${esc(a.vinyl)}</span>` : ''}</td>
            <td class="a"><a class="cl" data-card="artist" data-a="${esc(a.artist)}">${esc(a.artist)}</a></td><td>${a.n}</td>
            <td class="hide-s">${a.local ? '<span class="tag l">this computer</span> ' : ''}${a.drive ? '<span class="tag d">Drive</span>' : ''}</td>
            <td class="hide-s" style="font-family:ui-monospace,monospace;font-size:.75rem;color:var(--muted)">${esc(a.added.slice(0, 10))}</td></tr>`).join('');
        $('alcount').textContent = `${alShown.length.toLocaleString()} albums${alShown.length > alLimit ? ` · showing ${alLimit.toLocaleString()}` : ''} · click an album for its card`;
        $('almore').hidden = alShown.length <= alLimit;
        $('alrows').querySelectorAll('.al-link').forEach(el => el.onclick = () => { const a = alShown[+el.dataset.i]; SITE.openAlbum(a.artist, a.album); });
    }
    SITE.views.albums = async () => { await SITE.ready; alApply(); };

    // ------------------------------------------------------------ every view has its own address (save it, share it)
    // #view?field=value… — the filters of each view; Venns also keep their circles (sets=a,b,c)
    const URL_FIELDS = {
        library: { q: 'q', where: 'where', cat: 'cat', sort: 'sort', aw: 'aw' },
        albums: { q: 'alq', where: 'alwhere', sort: 'alsort' },
        records: { q: 'rq', shelf: 'rshelf' },
        charts: { q: 'cq', missing: 'cmiss' },
        chartsvenn: { top: 'cvTop', region: 'cvRegion', show: 'cvShow' },
        awards: { award: 'awFam', category: 'awCat', year: 'awYear', result: 'awRes', q: 'aq' },
        awardsvenn: { from: 'avFrom', to: 'avTo', show: 'avShow', q: 'avQ' },
        radio: {},
        playlists: { kind: 'plKind', q: 'plq', missing: 'plmiss' },
    };
    SITE.params = () => new URLSearchParams(location.hash.split('?')[1] || '');
    SITE.view = () => (location.hash.match(/^#(\w+)/) || [, 'library'])[1];
    SITE.restore = function (view) {                  // address → the view's controls (call again after a select is filled)
        const p = SITE.params(), f = URL_FIELDS[view] || {};
        Object.entries(f).forEach(([k, id]) => {
            const el = $(id); if (!el || !p.has(k)) return;
            if (el.type === 'checkbox') el.checked = p.get(k) === '1';
            else if (el.tagName !== 'SELECT' || [...el.options].some(o => o.value === p.get(k))) el.value = p.get(k);
        });
    };
    SITE.saveUrl = function (view, extra) {           // the view's controls (+ extra, e.g. chart / sets) → address
        view = view || SITE.view();
        const p = SITE.params(), f = URL_FIELDS[view] || {};
        Object.entries(f).forEach(([k, id]) => {
            const el = $(id); if (!el) return;
            const v = el.type === 'checkbox' ? (el.checked ? '1' : '') : el.value;
            v ? p.set(k, v) : p.delete(k);
        });
        Object.entries(extra || {}).forEach(([k, v]) => { v ? p.set(k, v) : p.delete(k); });
        const qs = p.toString();
        history.replaceState(null, '', '#' + view + (qs ? '?' + qs : ''));
    };
    Object.entries(URL_FIELDS).forEach(([view, f]) => Object.values(f).forEach(id => {
        const el = $(id); if (!el) return;
        el.addEventListener(el.type === 'search' || el.type === 'text' ? 'input' : 'change', () => SITE.saveUrl(view));
    }));

    // ------------------------------------------------------------ router (the side menu)
    SITE.show = function () {
        const v = (location.hash.match(/^#(\w+)/) || [, 'library'])[1];
        const view = SITE.views[v] ? v : 'library';
        document.querySelectorAll('main[id^="v-"]').forEach(m => { m.hidden = m.id !== 'v-' + view; });
        document.querySelectorAll('.menu a').forEach(a => a.classList.toggle('on', a.dataset.v === view));
        window.scrollTo(0, 0);
        SITE.restore(view);
        Promise.resolve(SITE.views[view]()).catch(e => SITE.toast('Could not load: ' + e.message));
    };
    let t = null;
    $('q').addEventListener('input', () => { clearTimeout(t); t = setTimeout(apply, 180); });
    ['where', 'cat', 'sort', 'aw'].forEach(id => $(id).addEventListener('change', apply));
    $('more').onclick = () => { limit += PAGE * 2; render(); };
    $('alq').addEventListener('input', () => { clearTimeout(t); t = setTimeout(alApply, 180); });
    ['alwhere', 'alsort'].forEach(id => $(id).addEventListener('change', alApply));
    $('almore').onclick = () => { alLimit += PAGE * 2; alRender(); };
    window.addEventListener('hashchange', SITE.show);
    document.addEventListener('DOMContentLoaded', SITE.show);
})();
