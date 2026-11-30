// Download Cart: songs that need a playable file. Checkout runs in parallel on the server and adds files to the library.
let cartItems = [];
let cartMatching = 0;
let cartSearchTimer = null;
function cartFilterChanged() { clearTimeout(cartSearchTimer); cartSearchTimer = setTimeout(loadDownloadCart, 250); }

const CART_STATUS = {
    queued: ['🛒 In cart', 'pill-off'],
    waiting: ['⏳ Waiting', 'status-gdrive'],
    checking: ['🔎 Finding file…', 'status-gdrive'],
    linking: ['🔗 Checking link…', 'status-gdrive'],
    downloading: ['⬇️ Downloading…', 'status-gdrive'],
    done: ['✓ Downloaded', 'status-both'],
    have: ['✓ Already had it', 'status-both'],
    error: ['⚠ Failed', 'status-hdd'],
};

// Header bits shared by the tab's list answer and the App.status 'cart' section (counts only)
function renderCartHeader(d) {
    const cc = d.counts || {};
    const badge = document.getElementById('countCartBadge');
    if (badge) badge.textContent = ((cc.queued || 0) + (cc.checking || 0) + (cc.downloading || 0) + (cc.error || 0)).toLocaleString();
    const paceSel = document.getElementById('cartPace');
    if (paceSel && d.pace && document.activeElement !== paceSel) { paceSel.value = d.pace; paceSel.title = `${d.pace_label} · ${d.requests_last_hour || 0} YouTube requests in the last hour`; }
    const w = document.getElementById('cartWorkers');
    if (w) w.textContent = d.workers || 3;
    const pill = document.getElementById('cartWorkingPill');
    if (pill && d.paused_until) {
        pill.style.display = 'inline-flex';
        pill.innerHTML = `⏸ Paused — YouTube rate limit, resumes ${new Date(d.paused_until * 1000).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}
            <a class="pill-link" style="margin-left:0.4rem;cursor:pointer;color:#38bdf8;" onclick="cartResume()" title="${escapeHtml(d.pause_reason || '')}">Resume now</a>`;
    } else if (pill) {
        pill.style.display = d.pending ? 'inline-flex' : 'none';
        pill.textContent = `● 🔎 ${cc.checking || 0} finding · 🔗 ${cc.linking || 0} checking link · ⬇️ ${cc.downloading || 0} downloading · ${cc.queued || 0} waiting · ${d.requests_last_hour || 0} YouTube req/h (${d.pace || 'gentle'})`;
    }
    const fc = document.getElementById('cartFailedCount');
    if (fc) fc.textContent = cc.error ? `(${cc.error})` : '';
}

const cartSection = () => document.getElementById('downloadCartSection');
let cartSig = '';

// The 500-row list is fetched only while the Download Cart tab is open (F-07). Off the tab the badge comes
// from App.status 'cart'; callers that just changed the cart (🛒 buttons on other tabs) get a status refresh.
async function loadDownloadCart() {
    const sec = cartSection();
    if (!sec || sec.offsetParent === null) { if (window.App && App.status) App.status.refresh(); return 'unchanged'; }
    try {
        const q = new URLSearchParams({ status: (document.getElementById('cartStatusFilter') || {}).value || 'all',
                                        q: ((document.getElementById('cartSearch') || {}).value || '').trim(), limit: 500 });
        const text = await (await fetch(`/api/download_cart?${q}`)).text();
        const sig = q + '\u0000' + text;
        if (sig === cartSig) return 'unchanged';           // nothing moved: keep the rows on screen as they are
        cartSig = sig;
        const d = JSON.parse(text);
        cartItems = d.items || [];
        cartMatching = d.matching || 0;
        renderCartHeader(d);
        const c = d.counts || {};
        const cnt = document.getElementById('cartCounts');
        if (cnt) cnt.textContent = `${cartMatching > cartItems.length ? `showing ${cartItems.length} of ${cartMatching.toLocaleString()} matching · ` : ''}${d.total.toLocaleString()} songs · ${c.queued || 0} in cart · ${(c.checking || 0) + (c.downloading || 0)} working · ${(c.done || 0) + (c.have || 0)} in library · ${c.error || 0} failed`;
        renderDownloadCart();
        stackNewDownloads();
        updateDownloadErrorFlags(cartItems);
        return 'changed';
    } catch (e) {
        console.warn('Download cart load failed:', e);
    }
}

// On the tab: every 2 s while things change, backing off to 30 s while nothing does.
App.poll.every(2000, loadDownloadCart, { name: 'cart', tabs: ['download_cart'], maxMs: 30000 });

// Off the tab: follow the counts; fetch only the rows that matter when they move —
// finished downloads (stacked onto the player) and failures (the ⚠ DL error flags on library rows).
const CART_BOOT = Date.now() / 1000;
let cartSeen = { stack: null, errors: null };
App.status.on('cart', c => {
    if (!c) return;
    renderCartHeader(c);
    const onTab = (cartSection() || {}).offsetParent;
    const stackKey = c.unstacked !== undefined ? `${c.unstacked}:${c.updated_at}` : String((c.counts || {}).done || 0);
    if (cartSeen.stack !== null && stackKey !== cartSeen.stack && !onTab && (c.unstacked === undefined || c.unstacked > 0)) {
        fetch('/api/download_cart?status=done&limit=50').then(r => r.json())
            .then(d => stackNewDownloads((d.items || []).filter(i => (i.updated_at || 0) >= CART_BOOT - 60))).catch(() => {});
    }
    cartSeen.stack = stackKey;
    const errKey = (c.counts || {}).error || 0;
    if (errKey !== cartSeen.errors && !onTab) {
        if (errKey) fetch('/api/download_cart?status=error&limit=500').then(r => r.json()).then(d => updateDownloadErrorFlags(d.items || [])).catch(() => {});
        else if (cartSeen.errors) updateDownloadErrorFlags([]);
    }
    cartSeen.errors = errKey;
});

function renderDownloadCart() {
    const tbody = document.getElementById('cartTableBody');
    if (!tbody) return;
    const rows = cartItems.slice();            // filtered + limited on the server
    // downloading / checking first, then just finished, then waiting in the cart, failed (dead) last — newest first inside each group
    // Coming first (downloading, checking, waiting for a free slot), then finished, then "in cart" (not started), dead last
    const ORDER = { downloading: 0, linking: 1, checking: 2, waiting: 3, done: 4, have: 5, queued: 6, error: 7 };
    const stKey = i => (i.status === 'queued' && i.submitted) ? 'waiting' : i.status;
    rows.sort((a, b) => ((ORDER[stKey(a)] ?? 9) - (ORDER[stKey(b)] ?? 9)) || ((b.updated_at || 0) - (a.updated_at || 0)));
    if (!rows.length) {
        tbody.innerHTML = `<tr><td colspan="8" style="text-align: center; color: var(--text-muted); padding: 2rem;">${cartItems.length ? 'Nothing matches.' : 'The cart is empty. Use 🛒 on any song row to add it.'}</td></tr>`;
        return;
    }
    setRowsChunked(tbody, rows, i => {
        const [label, cls] = CART_STATUS[stKey(i)] || [i.status, 'pill-off'];
        const busy = i.status === 'checking' || i.status === 'linking' || i.status === 'downloading';
        const file = i.result_path || i.existing_path || '';
        const cover = `/api/cover?artist=${encodeURIComponent(i.artist || '')}&title=${encodeURIComponent(i.title || '')}&album=${encodeURIComponent(i.album || '')}`;
        const canPlay = file && !busy && (i.status === 'done' || i.status === 'have' || i.action === 'replace');
        return `<tr>
            <td style="position: relative;">
                <img class="cart-art" src="${cover}" loading="lazy" alt="" style="${canPlay ? 'cursor: pointer;' : ''}"
                     ${canPlay ? `data-i="${i.id}" onclick="cartPlay(this.dataset.i)" title="Play"` : ''} onerror="this.style.visibility='hidden'">
                ${canPlay ? `<button class="cart-art-play" data-i="${i.id}" onclick="cartPlay(this.dataset.i)" title="Play">▶</button>` : ''}
            </td>
            <td style="min-width: 190px;">${(() => { const n = JSON.parse(i.refs || '[]').length; return n ? `<span class="status-tag pill-off" style="float:right;" title="${n} more radio plays of this song share this row">×${n + 1}</span>` : ''; })()}${canPlay ? `<a class="pill-link" style="font-weight: 700; color: #f8fafc; cursor: pointer;" data-i="${i.id}" onclick="cartPlay(this.dataset.i)" title="Play">${escapeHtml(i.title)}</a>` : `<strong>${escapeHtml(i.title)}</strong>`}</td>
            <td class="cart-artist"><a class="pill-link" style="cursor:pointer;color:inherit;" title="${escapeHtml(i.artist)}" data-a="${escapeHtml(i.artist)}"
                onclick="openArtistCard(this.dataset.a, () => { const s = document.getElementById('cartSearch'); s.value = this.dataset.a; loadDownloadCart(); })">${escapeHtml(i.artist)}</a></td>
            <td style="color: var(--text-secondary); max-width: 160px;"><span class="line-clamp-2">${escapeHtml(i.album || '')}</span></td>
            <td style="font-size: 0.66rem; color: var(--text-muted); max-width: 120px;"><span class="line-clamp-2">${escapeHtml(i.reason || '')}${i.action === 'replace' ? ' · <span style="color:#f4902c">replace</span>' : ''}</span></td>
            <td data-sort="${ORDER[stKey(i)] ?? 9}"><span class="status-tag ${cls}" title="${escapeHtml(i.error || '')}">${label}</span>${i.error ? `<div style="font-size: 0.62rem; color: ${i.status === 'error' ? '#f87171' : 'var(--text-muted)'}; max-width: 220px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap;" title="${escapeHtml(i.error)}">${escapeHtml(i.error)}</div>` : ''}</td>
            <td style="font-size: 0.62rem; font-family: var(--font-mono); color: var(--text-muted); max-width: 140px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap;" title="${escapeHtml(file)}">${escapeHtml(file ? file.split('/').pop() : '')}</td>
            <td><div class="row-tools">
                ${canPlay ? `<button class="btn btn-sm btn-primary" style="background:#10b981;border-color:#059669;" data-i="${i.id}" onclick="cartPlay(this.dataset.i)">▶ Play</button>` : ''}
                ${!busy && i.status !== 'done' && i.status !== 'have' ? `<button class="btn btn-secondary btn-sm" data-i="${i.id}" onclick="cartCheckout([+this.dataset.i])">${i.status === 'error' ? '🔁 Retry' : '⬇ Download'}</button>` : ''}
                ${!busy && file ? `<button class="btn btn-secondary btn-sm" data-i="${i.id}" onclick="cartCheckout([+this.dataset.i], 'replace')" title="Download a new copy and swap it in (old file kept in _replaced)">♻ Replace</button>` : ''}
                ${!busy ? `<button class="btn btn-secondary btn-sm" data-i="${i.id}" onclick="cartRemove([+this.dataset.i])">✕</button>` : ''}
            </div></td>
        </tr>`;
    });
}

// ---- Download-error flag: songs whose download failed carry "⚠ DL error" wherever they show up
function dlKey(artist, title) {
    const n = s => String(s || '').toLowerCase().replace(/[^\p{L}\p{N}_\s]/gu, '').replace(/\s+/g, ' ').trim();
    return `${n(artist)}::${n(title)}`;
}
window.downloadErrors = window.downloadErrors || new Map();
function downloadErrorFlag(artist, title) {
    const e = window.downloadErrors.get(dlKey(artist, title));
    if (!e) return '';
    return `<a class="status-tag status-hdd pill-link dl-error-flag" title="Download failed: ${escapeHtml(e.error || 'unknown error')} — click to see it in the Download Cart"
               data-q="${escapeHtml(e.title || '')}" onclick="event.stopPropagation(); openCartErrors(this.dataset.q)">⚠ DL error</a>`;
}
function openCartErrors(q) {
    switchTab('download_cart');
    const f = document.getElementById('cartStatusFilter'); if (f) f.value = 'error';
    const s = document.getElementById('cartSearch'); if (s) s.value = q || '';
    loadDownloadCart();
}
// items given: rebuild the failed-download map from them; no argument: re-flag rows with the map we have
function updateDownloadErrorFlags(items) {
    if (items) {
        const m = new Map();
        items.filter(i => i.status === 'error').forEach(i => m.set(dlKey(i.artist, i.title), i));
        window.downloadErrors = m;
    }
    // flag library rows that are already on screen
    (typeof lastItems !== 'undefined' ? lastItems : []).forEach(r => {
        const tr = document.querySelector(`#tableBody tr[data-id="${r.id}"]`);
        const box = tr && tr.querySelector('.row-flags');
        if (!box) return;
        const has = box.querySelector('.dl-error-flag');
        const flag = downloadErrorFlag(r['Artist'], r['Song Title']);
        if (flag && !has) box.insertAdjacentHTML('afterbegin', flag);
        else if (!flag && has) has.remove();
    });
}

// Finished downloads go onto the player's Stack of Rack Discs (queued behind whatever is playing)
async function stackNewDownloads(items = cartItems) {
    const fresh = items.filter(i => i.status === 'done' && i.result_path && !i.stacked);
    if (!fresh.length || typeof playbackQueue === 'undefined') return;
    fresh.forEach(i => { i.stacked = 1; });
    const tracks = fresh.map(i => ({
        title: i.title, artist: i.artist, album: i.album || '',
        cover_url: `/api/cover?artist=${encodeURIComponent(i.artist || '')}&title=${encodeURIComponent(i.title || '')}&album=${encodeURIComponent(i.album || '')}`,
        stream_url: `/api/audio/stream?path=${encodeURIComponent(i.result_path)}&title=${encodeURIComponent(i.title || '')}&artist=${encodeURIComponent(i.artist || '')}`,
        newRecord: true
    }));
    initFooterAudioPlayer();
    const aud = getActiveDeckAudio();
    if (!playbackQueue || !playbackQueue.length || !aud || !aud.src) {
        // nothing playing: load the stack without auto-starting
        playbackQueue = tracks; queueIndex = 0;
    } else {
        playbackQueue.push(...tracks);
    }
    if (typeof renderRackDiscsQueue === 'function') renderRackDiscsQueue();
    showToast(`💿 ${tracks.length} new record${tracks.length > 1 ? 's' : ''} on the stack: ${tracks.slice(0, 2).map(t => t.title).join(', ')}${tracks.length > 2 ? '…' : ''}`);
    try {
        await fetch('/api/download_cart/stacked', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ ids: fresh.map(i => i.id) }) });
    } catch (e) {}
}

async function addToDownloadCart(item, checkoutNow = false) {
    try {
        const d = await (await fetch('/api/download_cart/add', {
            method: 'POST', headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(Object.assign({ reason: 'Added by you' }, item, { checkout: checkoutNow }))
        })).json();
        if (!d.success) throw new Error(d.error || 'failed');
        showToast(`🛒 ${checkoutNow ? 'Downloading' : 'Added to Download Cart'}: ${item.artist} - ${item.title}`);
        loadDownloadCart();
    } catch (e) {
        showToast('Could not add to the Download Cart');
    }
}

// From a library row (by id in lastItems): replace if it already has a local file, else download
function cartAddLibraryRow(id) {
    const r = (lastItems || []).find(x => x.id == id);
    if (!r) return;
    addToDownloadCart({ artist: r['Artist'], title: r['Song Title'], album: r['Album'], existing_path: r['HDD Path'] || '',
                        reason: r['HDD Path'] ? 'Replace local file' : (r['Status'] || 'No local file') });
}

function cartAddCbcRow(idx) {
    const t = (window.lastCbcTracks || [])[idx];
    if (!t) return;
    addToDownloadCart({ artist: t.artist, title: t.song_title, album: t.album, existing_path: t.local_path || '',
                        video_id: t.video_id || '', reason: `Radio: ${t.show_name || 'playlog'}` });
}

async function cartCheckout(ids, action) {
    await fetch('/api/download_cart/checkout', { method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ ids, action }) });
    loadDownloadCart();
}

async function cartCheckoutAll() {
    const d = await (await fetch('/api/download_cart/checkout', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' })).json();
    showToast(d.started ? `⬇️ Checking out ${d.started} songs (${(document.getElementById('cartWorkers') || {}).textContent || 3} at a time)` : 'Nothing waiting in the cart');
    loadDownloadCart();
}

async function cartRemove(ids) {
    await fetch('/api/download_cart/remove', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ ids }) });
    loadDownloadCart();
}

async function cartSetPace(p) {
    const d = await (await fetch('/api/download_cart/pace', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ pace: p }) })).json();
    if (d.success) showToast(`Pace: ${d.label}`);
    loadDownloadCart();
}

async function cartResume() {
    const d = await (await fetch('/api/download_cart/resume', { method: 'POST' })).json();
    showToast(`▶ Cart resumed (${d.restarted || 0} songs back in line). If YouTube is still blocking, it will pause again.`);
    loadDownloadCart();
}

async function cartRetryFailed() {
    const d = await (await fetch('/api/download_cart/checkout', { method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ only_failed: true }) })).json();
    showToast(d.started ? `🔁 Retrying ${d.started} failed downloads` : 'No failed downloads to retry');
    loadDownloadCart();
}

async function cartClearFinished() {
    await fetch('/api/download_cart/remove', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ finished: true }) });
    loadDownloadCart();
}

// Play a downloaded cart song; the other downloaded songs in the cart queue up behind it
function cartPlay(id) {
    const playable = cartItems.filter(x => (x.result_path || x.existing_path) && !['checking', 'downloading', 'queued', 'error'].includes(x.status)
                                           || (x.id == id && (x.result_path || x.existing_path)));
    const idx = playable.findIndex(x => x.id == id);
    if (idx < 0) return;
    startPlaybackQueue(playable.map(i => {
        const file = i.result_path || i.existing_path;
        return {
            title: i.title, artist: i.artist, album: i.album || '',
            cover_url: `/api/cover?artist=${encodeURIComponent(i.artist || '')}&title=${encodeURIComponent(i.title || '')}&album=${encodeURIComponent(i.album || '')}`,
            stream_url: `/api/audio/stream?path=${encodeURIComponent(file)}&title=${encodeURIComponent(i.title || '')}&artist=${encodeURIComponent(i.artist || '')}`
        };
    }), idx);
}

// first load waits for a resumed song (resume-playback.js) so new records stack behind it
// (the old boot load + 30 s / 2 s timers on every tab are replaced by the App.poll task and App.status listener above)
