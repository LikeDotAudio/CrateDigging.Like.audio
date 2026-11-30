/* 🏆 Award decoration, shared by every list: App.awardBadge(artist, title) → a small 🏆 badge (title = the awards)
   or ''. The index (/api/awards/index) loads once per page; lists rendered before it arrives get their badges
   filled in afterwards (spans with data-aw). */
(function () {
    const App = window.App = window.App || {};
    const k = s => String(s || '').toLowerCase().replace(/[^a-z0-9À-￿]+/g, '');
    const main = a => String(a || '').split(/,| & | feat\.? | ft\.? | and /i)[0];
    let idx = null;
    const tkey = t => k(String(t || '').replace(/\s*[\(\[][^\)\]]*(official|video|audio|lyric|remaster)[^\)\]]*[\)\]]/ig, ''));
    const key = (a, t) => `${k(main(a))}|${tkey(t)}`;
    // same song title, and one artist name contains the other ("Miley" ↔ "Miley Cyrus")
    const hits = ky => { const [ak, tk] = ky.split('|'); return ((idx && idx[tk]) || []).filter(([x]) => ak && x && (ak.includes(x) || x.includes(ak))); };
    const lookup = ky => hits(ky).map(([, l]) => l);
    function html(list, h) {                       // 🏆 wins, 🎗 nominations only
        const tip = list.join('\n').replace(/"/g, '&quot;'), wins = (h || []).filter(x => x[2] !== 0).length;
        return wins ? `<span class="aw-badge" title="${tip}">🏆${wins > 1 ? wins : ''}</span>`
                    : `<span class="aw-badge aw-nom" title="${tip}">🎗${list.length > 1 ? list.length : ''}</span>`;
    }
    App.awardsFor = (a, t) => lookup(key(a, t));
    App.awardBadge = function (a, t) {
        if (!idx) return `<span data-aw="${key(a, t).replace(/"/g, '')}"></span>`;          // filled in when the index arrives
        const h = hits(key(a, t));
        return h.length ? html(h.map(x => x[1]), h) : '';
    };
    fetch('/api/awards/index').then(r => r.json()).then(d => {
        idx = d || {};
        document.querySelectorAll('span[data-aw]').forEach(el => { const h = hits(el.dataset.aw); el.outerHTML = h.length ? html(h.map(x => x[1]), h) : ''; });
    }).catch(() => { idx = {}; });

    // ---- artists: 🏆 wins / 🎗 nominations beside every artist name that opens an artist card (any list, any tab)
    let aidx = null;
    const artistBadge = name => {
        if (!aidx) return '';
        const parts = String(name || '').split(/,| & | feat\.? | ft\.? | and | with | x /i).map(k).filter(x => x.length > 1);
        let w = 0, n = 0;
        parts.forEach(p => { const x = aidx[p]; if (x) { w += x[0]; n += x[1]; } });
        if (!w && !n) return '';
        const tip = `${w ? w + ' award' + (w > 1 ? 's' : '') : ''}${w && n ? ' · ' : ''}${n ? n + ' nomination' + (n > 1 ? 's' : '') : ''} — open the artist card for the list`;
        return `<span class="aw-badge aw-artist${w ? '' : ' aw-nom'}" title="${tip}">${w ? '🏆' + (w > 1 ? w : '') : ''}${n ? '🎗' + (n > 1 ? n : '') : ''}</span>`;
    };
    App.artistAwardBadge = artistBadge;
    function decorate(root) {
        if (!aidx) return;
        (root.querySelectorAll ? root : document).querySelectorAll('[data-a]:not([data-aw-done])').forEach(el => {
            el.setAttribute('data-aw-done', '1');
            if (!/openArtistCard|artist/i.test((el.getAttribute('onclick') || '') + ' ' + (el.dataset.card || ''))) return;
            const b = artistBadge(el.dataset.a);
            if (b) el.insertAdjacentHTML('afterend', b);
        });
    }
    fetch('/api/awards/artists').then(r => r.json()).then(d => {
        aidx = d || {};
        decorate(document);
        let t = null;
        new MutationObserver(() => { clearTimeout(t); t = setTimeout(() => decorate(document), 150); })
            .observe(document.body, { childList: true, subtree: true });
    }).catch(() => { aidx = {}; });
})();
