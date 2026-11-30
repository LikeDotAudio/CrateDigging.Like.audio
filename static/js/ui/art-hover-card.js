/* Hovering a small album-art thumbnail in any table shows the big artwork and the song's card; leaving hides it. */
(function () {
    const SKIP = /^(art|tools|actions?|flags|cover|#)$/i;
    let card = null, curImg = null, timer = null;
    function ensure() {
        if (card) return card;
        card = document.createElement('div');
        card.id = 'artHoverCard';
        card.innerHTML = '<img alt=""><div class="ahc-body"><div class="ahc-title"></div><div class="ahc-sub"></div><dl class="ahc-rows"></dl></div>';
        document.body.appendChild(card);
        return card;
    }
    const clean = t => (t || '').replace(/\s+/g, ' ').trim();
    function fill(img) {
        const c = ensure();
        const big = c.querySelector('img');
        big.src = img.currentSrc || img.src;
        const tr = img.closest('tr'), table = img.closest('table');
        if (!tr) {                                         // outside a table: the title from the row the cover sits in
            const box = img.closest('.rw-top-row, .wcv-key-row, .ac-album, .sc-head, [data-k], li, div');
            const b = box && (box.querySelector('b, strong, .ac-album-name') || box);
            c.querySelector('.ahc-title').textContent = clean(b ? b.innerText : img.alt || '').slice(0, 120);
            c.querySelector('.ahc-sub').textContent = clean((box && box.querySelector('small') || {}).innerText || img.title || '');
            c.querySelector('.ahc-rows').innerHTML = '';
            return;
        }
        const heads = table ? [...table.querySelectorAll('thead th')].map(th => clean(th.firstChild ? th.firstChild.textContent : th.textContent).replace(/[⇅▲▼]/g, '').trim()) : [];
        const pairs = [];
        [...(tr ? tr.cells : [])].forEach((td, i) => {
            const h = heads[i] || '';
            if (SKIP.test(h) || td.contains(img) && !clean(td.innerText)) return;
            const v = clean(td.innerText);
            if (v && v !== '-' && v.length < 200) pairs.push([h, v]);
        });
        // Title = the bold/linked text next to the art, else first column; subtitle = artist column
        const strong = tr && (tr.querySelector('strong') || tr.querySelector('td a'));
        const title = clean(strong ? strong.innerText : (pairs[0] || ['', ''])[1]);
        const artistPair = pairs.find(p => /artist|author/i.test(p[0]));
        c.querySelector('.ahc-title').textContent = title || img.alt || '';
        c.querySelector('.ahc-sub').textContent = artistPair ? artistPair[1] : (img.title || '');
        c.querySelector('.ahc-rows').innerHTML = pairs
            .filter(p => p[1] !== title && p !== artistPair && p[0])
            .slice(0, 7)
            .map(p => `<dt>${p[0].replace(/\(.*?\)/g, '').trim()}</dt><dd>${p[1].replace(/[<>&]/g, ch => ({ '<': '&lt;', '>': '&gt;', '&': '&amp;' }[ch]))}</dd>`).join('');
    }
    function place(e) {
        if (!card) return;
        const w = card.offsetWidth || 300, h = card.offsetHeight || 420, pad = 16;
        let x = e.clientX + 24, y = e.clientY - h / 2;
        if (x + w + pad > innerWidth) x = e.clientX - w - 24;
        y = Math.max(pad, Math.min(y, innerHeight - h - pad));
        card.style.left = x + 'px'; card.style.top = y + 'px';
    }
    function hide() { clearTimeout(timer); curImg = null; if (card) card.style.display = 'none'; }
    // any album cover anywhere (tables, the Weaver's Top list, cards, the artist card …), shown big after a pause
    const COVER = /\/api\/cover|sleeve_art|record_store\/artwork|mzstatic|coverartarchive|\/artwork|\.cover\.|album\.cover/i;
    const isThumb = el => el && el.tagName === 'IMG' && !el.closest('#artHoverCard') && el.getBoundingClientRect().width <= 140
        && (el.closest('table') || COVER.test(el.currentSrc || el.src || '') || /cover|art/i.test(el.className || ''));
    document.addEventListener('mouseover', e => {
        const img = e.target;
        if (!isThumb(img)) return;
        if (curImg === img) return;
        curImg = img;
        clearTimeout(timer);
        timer = setTimeout(() => { if (curImg !== img) return; fill(img); ensure().style.display = 'block'; place(e); }, 450);   // after a short pause
    });
    document.addEventListener('mousemove', e => { if (curImg && card && card.style.display === 'block') place(e); });
    document.addEventListener('mouseout', e => { if (curImg && e.target === curImg) hide(); });
    document.addEventListener('scroll', hide, true);
    document.addEventListener('click', hide, true);
})();
