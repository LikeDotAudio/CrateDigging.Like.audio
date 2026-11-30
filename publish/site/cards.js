/* library.like.audio — song / artist / album cards. Filled live from public APIs in the visitor's browser
   (nothing is stored on the site): covers from the iTunes Search API, lyrics from LRCLIB, facts from MusicBrainz,
   artist photo + summary from Wikipedia. Answers are kept for the session (sessionStorage).
   Anything with data-card="song|artist|album" (+ data-t, data-a, data-al) opens a card when clicked. */
(function () {
    const SITE = window.SITE;
    const esc = SITE.esc, norm = SITE.norm;
    const $ = id => document.getElementById(id);

    // ------------------------------------------------------------ cached fetches
    const cache = (k, fn) => {
        try { const v = sessionStorage.getItem(k); if (v) return Promise.resolve(JSON.parse(v)); } catch (e) {}
        return fn().then(v => { try { sessionStorage.setItem(k, JSON.stringify(v)); } catch (e) {} return v; });
    };
    let jp = 0;
    const jsonp = url => new Promise((ok, bad) => {          // iTunes Search answers JSONP (no CORS headers)
        const cb = `__itc${++jp}`, s = document.createElement('script');
        const done = () => { delete window[cb]; s.remove(); };
        window[cb] = d => { done(); ok(d); };
        s.onerror = () => { done(); bad(new Error('iTunes')); };
        s.src = url + (url.includes('?') ? '&' : '?') + 'callback=' + cb;
        document.head.appendChild(s);
        setTimeout(() => { if (window[cb]) { done(); bad(new Error('timeout')); } }, 9000);
    });
    let mbNext = 0;                                          // MusicBrainz asks for ≤ 1 request a second
    const mb = async path => { const w = mbNext - Date.now(); mbNext = Math.max(Date.now(), mbNext) + 1100; if (w > 0) await new Promise(r => setTimeout(r, w));
        const r = await fetch('https://musicbrainz.org/ws/2/' + path + (path.includes('?') ? '&' : '?') + 'fmt=json'); if (!r.ok) throw new Error('MusicBrainz ' + r.status); return r.json(); };
    const big = u => (u || '').replace(/\/\d+x\d+bb\./, '/600x600bb.');

    const itunesSong = (a, t) => cache(`it:s:${a}|${t}`, () => jsonp(`https://itunes.apple.com/search?entity=song&limit=1&term=${encodeURIComponent(a + ' ' + t)}`)
        .then(d => (d.results || [])[0] || null).catch(() => null));
    const itunesAlbum = (a, al) => cache(`it:a:${a}|${al}`, () => jsonp(`https://itunes.apple.com/search?entity=album&limit=1&term=${encodeURIComponent(a + ' ' + al)}`)
        .then(d => (d.results || [])[0] || null).catch(() => null));
    const lyrics = (a, t, al, dur) => cache(`ly:${a}|${t}`, async () => {
        const q = new URLSearchParams({ artist_name: a, track_name: t }); if (al) q.set('album_name', al); if (dur) q.set('duration', Math.round(dur));
        let r = await fetch('https://lrclib.net/api/get?' + q).catch(() => null);
        if (r && r.ok) return r.json();
        r = await fetch('https://lrclib.net/api/search?' + new URLSearchParams({ artist_name: a, track_name: t })).catch(() => null);
        const list = r && r.ok ? await r.json() : [];
        return list[0] || null;
    });
    const mbRecording = (a, t) => cache(`mb:r:${a}|${t}`, () => mb(`recording?limit=1&query=${encodeURIComponent(`recording:"${t}" AND artist:"${a}"`)}`)
        .then(d => (d.recordings || [])[0] || null).catch(() => null));
    const mbArtist = a => cache(`mb:a:${a}`, () => mb(`artist?limit=1&query=${encodeURIComponent(`artist:"${a}"`)}`).then(d => (d.artists || [])[0] || null).catch(() => null));
    const mbAlbum = (a, al) => cache(`mb:al:${a}|${al}`, async () => {
        const d = await mb(`release?limit=1&query=${encodeURIComponent(`release:"${al}" AND artist:"${a}"`)}`).catch(() => null);
        const rel = d && (d.releases || [])[0];
        if (!rel) return null;
        const full = await mb(`release/${rel.id}?inc=recordings`).catch(() => null);
        return { id: rel.id, date: rel.date, country: rel.country, label: ((rel['label-info'] || [])[0] || {}).label?.name,
                 tracks: full ? (full.media || []).flatMap(m => (m.tracks || []).map(t => ({ n: t.number, t: t.title, len: t.length }))) : [] };
    });
    const wiki = name => cache(`wp:${name}`, async () => {
        for (const t of [name, name + ' (band)', name + ' (musician)', name + ' (singer)']) {   // the plain name first: most artists need one request
            const r = await fetch('https://en.wikipedia.org/api/rest_v1/page/summary/' + encodeURIComponent(t.replace(/ /g, '_'))).catch(() => null);
            if (!r || !r.ok) continue;
            const d = await r.json();
            if (d.type === 'disambiguation') continue;
            if (/(musician|singer|band|rapper|songwriter|group|duo|composer|DJ|record producer|artist)/i.test(d.description || '') || t !== name)
                return { title: d.title, desc: d.description, extract: d.extract, img: (d.thumbnail || {}).source, url: (d.content_urls || {}).desktop?.page };
        }
        return null;
    });

    // ------------------------------------------------------------ the card
    function modal() {
        let m = $('card');
        if (!m) {
            m = document.createElement('div'); m.id = 'card'; m.className = 'card-overlay';
            m.innerHTML = '<div class="card"><button class="card-x" title="Close">×</button><div class="card-body"></div></div>';
            m.addEventListener('click', e => { if (e.target === m || e.target.classList.contains('card-x')) m.hidden = true; });
            document.addEventListener('keydown', e => { if (e.key === 'Escape') m.hidden = true; });
            document.body.appendChild(m);
        }
        m.hidden = false;
        return m.querySelector('.card-body');
    }
    const mine = (a, t) => (SITE.songs || []).filter(s => norm(s.artist) === norm(a) && (!t || norm(s.title) === norm(t)));
    const linkA = a => `<a class="cl" data-card="artist" data-a="${esc(a)}">${esc(a)}</a>`;
    const linkAl = (a, al) => al ? `<a class="cl" data-card="album" data-a="${esc(a)}" data-al="${esc(al)}">${esc(al)}</a>` : '';
    const fmtLen = ms => ms ? `${Math.floor(ms / 60000)}:${String(Math.round(ms / 1000) % 60).padStart(2, '0')}` : '';

    async function openSong(t, a, al) {
        const body = modal(), have = mine(a, t)[0] || null;
        al = al || (have && have.album) || '';
        body.innerHTML = `<div class="c-head"><img id="cImg" alt=""><div><div class="c-kind">🎵 Song</div><h2>${esc(t)}</h2>
            <div class="c-sub">${linkA(a)}${al ? ' · ' + linkAl(a, al) : ''}</div><div id="cFacts" class="c-facts"></div>
            <div class="c-tags">${have ? `<span class="tag ${have.where === 3 ? 'b' : have.where === 2 ? 'd' : 'l'}">in your library</span>` : '<span class="tag">not in your library</span>'}
            ${have && have.vinyl ? `<span class="vinyl">📀 ${esc(have.vinyl)}</span>` : ''}${(have ? have.awards : []).map(x => `<span class="tag aw-t">${esc(x)}</span>`).join('')}</div>
            <table class="c-links"><tr>${SITE.links(t, a, have && have.local, have && have.id)}</tr></table></div></div>
            <div id="cCharts" class="c-sec"></div>
            <div class="c-sec"><h4>🎤 Lyrics</h4><div id="cLyr" class="c-lyr">Asking LRCLIB…</div></div>`;
        itunesSong(a, t).then(r => {
            if (!r) return;
            $('cImg').src = big(r.artworkUrl100);
            $('cFacts').innerHTML = [r.collectionName && !al ? `💿 ${linkAl(a, r.collectionName)}` : '', r.releaseDate ? `📅 ${esc(r.releaseDate.slice(0, 10))}` : '',
                r.primaryGenreName ? `🏷 ${esc(r.primaryGenreName)}` : '', r.trackTimeMillis ? `⏱ ${fmtLen(r.trackTimeMillis)}` : '',
`<a href="https://music.youtube.com/search?q=${encodeURIComponent(a + ' ' + t)}" target="_blank" rel="noopener">YouTube Music ↗</a>`,
                r.trackViewUrl ? `<a href="${esc(r.trackViewUrl)}" target="_blank" rel="noopener">Apple Music ↗</a>` : ''].filter(Boolean).join(' · ');
        });
        mbRecording(a, t).then(r => {
            if (!r) return;
            const g = (r.tags || []).sort((x, y) => y.count - x.count).slice(0, 4).map(x => x.name).join(', ');
            $('cFacts').innerHTML += `${$('cFacts').innerHTML ? ' · ' : ''}${r['first-release-date'] ? `first released ${esc(r['first-release-date'])}` : ''}${g ? ' · ' + esc(g) : ''} · <a href="https://musicbrainz.org/recording/${r.id}" target="_blank" rel="noopener">MusicBrainz ↗</a>`;
        });
        lyrics(a, t, al).then(l => {
            const el = $('cLyr'); if (!el) return;
            if (!l || !(l.syncedLyrics || l.plainLyrics)) { el.textContent = 'No lyrics found.'; return; }
            el.innerHTML = l.syncedLyrics
                ? l.syncedLyrics.split('\n').map(x => { const m = x.match(/^\[(\d+):(\d+(?:\.\d+)?)\]\s*(.*)$/); return m && m[3] ? `<div><b>${m[1]}:${m[2].split('.')[0].padStart(2, '0')}</b> ${esc(m[3])}</div>` : ''; }).join('')
                : `<pre>${esc(l.plainLyrics)}</pre>`;
            el.innerHTML += '<div class="c-src">lyrics: lrclib.net</div>';
        }).catch(() => { const el = $('cLyr'); if (el) el.textContent = 'Lyrics could not be loaded.'; });
        if (SITE.loadCharts) SITE.loadCharts().then(C => {                   // the charts this song is on
            const k = norm(t), ak = norm(a.split(/,| & | feat/i)[0]);
            const on = C.charts.flatMap(c => c.entries.filter(e => norm(e[1]) === k && norm(e[2]).includes(ak)).map(e => `#${e[0]} ${c.region} · ${c.source} ${c.name}`));
            if (on.length && $('cCharts')) $('cCharts').innerHTML = `<h4>🌍 On ${on.length} chart${on.length > 1 ? 's' : ''}</h4><div class="c-chips">${on.slice(0, 30).map(x => `<span class="tag">${esc(x)}</span>`).join('')}</div>`;
        }).catch(() => {});
    }

    async function openArtist(a) {
        const body = modal(), songs = mine(a);
        const albums = [...new Set(songs.map(s => s.album).filter(Boolean))].sort();
        body.innerHTML = `<div class="c-head"><img id="cImg" alt=""><div><div class="c-kind">🎤 Artist</div><h2>${esc(a)}</h2><div id="cFacts" class="c-facts"></div>
            <div class="c-tags"><span class="tag">${songs.length} songs in your library</span><span class="tag">${albums.length} albums</span></div></div></div>
            <div id="cWiki" class="c-sec"></div><div id="cAw" class="c-sec"></div>
            <div class="c-sec"><h4>💿 Albums in your library</h4><div class="c-chips">${albums.slice(0, 80).map(al => `<span class="tag">${linkAl(a, al)}</span>`).join('') || '—'}</div></div>
            <div class="c-sec"><h4>🎵 Songs</h4><div class="c-list">${songs.slice(0, 200).map(s => `<a class="cl" data-card="song" data-t="${esc(s.title)}" data-a="${esc(s.artist)}" data-al="${esc(s.album)}">${esc(s.title)}</a>`).join('') || '—'}</div></div>`;
        wiki(a).then(w => {
            if (!w) return;
            if (w.img) $('cImg').src = w.img;
            $('cWiki').innerHTML = `<p>${esc(w.extract || '')}</p>${w.url ? `<a href="${esc(w.url)}" target="_blank" rel="noopener">Wikipedia ↗</a>` : ''}`;
        });
        mbArtist(a).then(x => {
            if (!x) return;
            $('cFacts').innerHTML = [x.type, x.country || (x.area || {}).name, (x['life-span'] || {}).begin ? `since ${x['life-span'].begin.slice(0, 4)}${x['life-span'].ended ? '–' + (x['life-span'].end || '').slice(0, 4) : ''}` : '',
                x.disambiguation].filter(Boolean).map(esc).join(' · ') + ` · <a href="https://musicbrainz.org/artist/${x.id}" target="_blank" rel="noopener">MusicBrainz ↗</a>`;
        });
        if (SITE.loadAwards) SITE.loadAwards().then(A => {
            const ak = norm(a), all = A.wins.filter(w => norm(w[5]).includes(ak) && ak);
            const won = all.filter(w => (w[9] || 'won') === 'won'), nom = all.filter(w => w[9] === 'nominated');
            const chip = (w, e) => `<span class="tag aw-t">${e || esc((A.families[w[0]] || [, '🏆'])[1])} ${w[2] || ''} ${esc((A.families[w[0]] || [w[0]])[0])} · ${esc(w[1])}${w[4] ? ' — ' + esc(w[4]) : ''}</span>`;
            if (all.length) $('cAw').innerHTML = (won.length ? `<h4>🏆 ${won.length} award${won.length > 1 ? 's' : ''}</h4><div class="c-chips">${won.slice(0, 40).map(w => chip(w)).join('')}</div>` : '')
                + (nom.length ? `<h4>🎗 ${nom.length} nomination${nom.length > 1 ? 's' : ''}</h4><div class="c-chips">${nom.slice(0, 40).map(w => chip(w, '🎗')).join('')}</div>` : '');
        }).catch(() => {});
    }

    async function openAlbum(a, al) {
        const body = modal(), songs = (SITE.songs || []).filter(s => norm(s.album) === norm(al) && norm(s.artist) === norm(a));
        body.innerHTML = `<div class="c-head"><img id="cImg" alt=""><div><div class="c-kind">💿 Album</div><h2>${esc(al)}</h2><div class="c-sub">${linkA(a)}</div><div id="cFacts" class="c-facts"></div>
            <div class="c-tags"><span class="tag">${songs.length} songs in your library</span>${songs.some(s => s.vinyl) ? `<span class="vinyl">📀 ${esc(songs.find(s => s.vinyl).vinyl)}</span>` : ''}</div></div></div>
            <div class="c-sec"><h4>🎵 Your copies</h4><div class="table-wrap"><table>${songs.map(s => `<tr><td class="t"><a class="cl" data-card="song" data-t="${esc(s.title)}" data-a="${esc(s.artist)}" data-al="${esc(s.album)}">${esc(s.title)}</a></td>${SITE.links(s.title, s.artist, s.local, s.id)}</tr>`).join('') || '<tr><td>—</td></tr>'}</table></div></div>
            <div id="cTracks" class="c-sec"></div>`;
        itunesAlbum(a, al).then(r => {
            if (!r) return;
            $('cImg').src = big(r.artworkUrl100);
            $('cFacts').innerHTML = [r.releaseDate ? `📅 ${esc(r.releaseDate.slice(0, 10))}` : '', r.primaryGenreName ? `🏷 ${esc(r.primaryGenreName)}` : '', r.trackCount ? `${r.trackCount} tracks` : '',
`<a href="https://music.youtube.com/search?q=${encodeURIComponent(a + ' ' + al)}" target="_blank" rel="noopener">YouTube Music ↗</a>`,
                r.collectionViewUrl ? `<a href="${esc(r.collectionViewUrl)}" target="_blank" rel="noopener">Apple Music ↗</a>` : ''].filter(Boolean).join(' · ');
        });
        mbAlbum(a, al).then(x => {
            if (!x || !x.tracks.length) return;
            const haveT = new Set(songs.map(s => norm(s.title)));
            $('cTracks').innerHTML = `<h4>📋 Tracklist${x.date ? ' · ' + esc(x.date) : ''}${x.label ? ' · ' + esc(x.label) : ''} <a href="https://musicbrainz.org/release/${x.id}" target="_blank" rel="noopener">MusicBrainz ↗</a></h4>
                <div class="c-list">${x.tracks.map(t => `<a class="cl ${haveT.has(norm(t.t)) ? '' : 'dim'}" data-card="song" data-t="${esc(t.t)}" data-a="${esc(a)}" data-al="${esc(al)}">${esc(t.n)}. ${esc(t.t)} <small>${fmtLen(t.len)}</small>${haveT.has(norm(t.t)) ? ' ✓' : ''}</a>`).join('')}</div>`;
        });
    }

    SITE.openSong = openSong; SITE.openArtist = openArtist; SITE.openAlbum = openAlbum;
    document.addEventListener('click', e => {
        const el = e.target.closest('[data-card]');
        if (!el) return;
        e.preventDefault();
        const k = el.dataset.card;
        if (k === 'song') openSong(el.dataset.t, el.dataset.a, el.dataset.al || '');
        else if (k === 'artist') openArtist(el.dataset.a);
        else if (k === 'album') openAlbum(el.dataset.a, el.dataset.al);
    });
})();

/* 🏆 / 🎗 beside every artist name on the site (awards + nominations from the awards data) */
(function () {
    const k = s => String(s || '').toLowerCase().normalize('NFKD').replace(/[̀-ͯ]/g, '').replace(/[^a-z0-9]+/g, '');
    const split = s => String(s || '').split(/,| & | feat\.? | ft\.? | and | with | x /i).map(k).filter(x => x.length > 1);
    let idx = null;
    function decorate() {
        if (!idx) return;
        document.querySelectorAll('a.cl[data-card="artist"]:not([data-aw-done])').forEach(el => {
            el.setAttribute('data-aw-done', '1');
            let w = 0, n = 0;
            split(el.dataset.a).forEach(p => { const x = idx[p]; if (x) { w += x[0]; n += x[1]; } });
            if (w || n) el.insertAdjacentHTML('afterend', ` <span class="aw-badge" title="${w} award${w === 1 ? '' : 's'} · ${n} nomination${n === 1 ? '' : 's'}">${w ? '🏆' + (w > 1 ? w : '') : ''}${n ? '🎗' + (n > 1 ? n : '') : ''}</span>`);
        });
    }
    const start = () => {
        if (!window.SITE || !SITE.loadAwards) return setTimeout(start, 300);
        SITE.loadAwards().then(A => {
            idx = {};
            A.wins.forEach(w => split(w[5]).forEach(p => { const x = idx[p] = idx[p] || [0, 0]; x[(w[9] || 'won') === 'won' ? 0 : 1]++; }));
            decorate();
            let t = null;
            new MutationObserver(() => { clearTimeout(t); t = setTimeout(decorate, 150); }).observe(document.body, { childList: true, subtree: true });
        }).catch(() => {});
    };
    start();
})();
