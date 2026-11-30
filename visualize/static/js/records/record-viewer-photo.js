function showRecordInViewer() {
    const r = rv.rec = rv.shelfItems[rv.idx];
    if (!r) return;
    document.getElementById('rvTitle').textContent = `${r.artist || 'Unknown artist'} — ${r.title || 'Unknown title'}`;
    document.getElementById('rvSub').textContent = `${r.shelf} · position ${r.position} of ${r.shelf_count} from the left · confidence: ${r.confidence || '-'}${r.user_edited ? ' · edited by you' : ''}`;
    document.getElementById('rvSpine').textContent = r.spine_text || '(no spine text)';

    // Populate clickable badges
    const bArtist = document.getElementById('rvBadgeArtist');
    if (bArtist) {
        bArtist.textContent = r.artist ? `Artist: ${r.artist} ↗` : 'Artist: Unknown ↗';
        bArtist.dataset.val = r.artist || '';
    }
    const bTitle = document.getElementById('rvBadgeTitle');
    if (bTitle) {
        bTitle.textContent = r.title ? `Album: ${r.title} ↗` : 'Album: Unknown ↗';
        bTitle.dataset.val = r.title || '';
    }
    const bCatalog = document.getElementById('rvBadgeCatalog');
    if (bCatalog) {
        bCatalog.textContent = r.catalog_number ? `Cat: ${r.catalog_number} ↗` : 'Cat: -';
        bCatalog.dataset.val = r.catalog_number || '';
    }
    const bLabel = document.getElementById('rvBadgeLabel');
    if (bLabel) {
        bLabel.textContent = r.label ? `Label: ${r.label} ↗` : 'Label: -';
        bLabel.dataset.val = r.label || '';
    }
    const bLoc = document.getElementById('rvBadgeLocation');
    if (bLoc) {
        bLoc.textContent = `${r.shelf}, Slot #${r.position}`;
    }
    const bConf = document.getElementById('rvBadgeConfidence');
    if (bConf) {
        bConf.textContent = `Confidence: ${(r.confidence || 'low').toUpperCase()}`;
        bConf.className = `status-tag ${(r.confidence === 'high') ? 'status-both' : 'status-hdd'}`;
    }

    // Populate Edit form inputs
    document.getElementById('rvArtist').value = r.artist || '';
    document.getElementById('rvTitleInput').value = r.title || '';
    document.getElementById('rvCatalog').value = r.catalog_number || '';
    document.getElementById('rvLabel').value = r.label || '';
    document.getElementById('rvConfidence').value = (r.confidence || 'low').toLowerCase();
    document.getElementById('rvNotesInput').value = r.notes || '';
    rv.formSnap = rvFormValues();

    // Load Digital Copy status & Full Track Index asynchronously
    loadRvDigitalCopy(r.artist, r.title);
    loadRvTracklist(r.artist, r.title, r.catalog_number);

    rvRenderFlick();
    const photos = r.shelf_photos && r.shelf_photos.length ? r.shelf_photos : (r.photo ? [r.photo] : []);
    const sel = document.getElementById('rvPhotoSelect');
    sel.innerHTML = photos.map((p, k) => `<option value="${escapeHtml(p)}">${k + 1}. ${escapeHtml(p)}${p === r.photo ? ' (best read)' : ''}</option>`).join('');
    const keep = rv.photo && photos.includes(rv.photo) && rv.lastFolder === r.folder && rv.userPickedPhoto;
    rv.lastFolder = r.folder;
    rvLoadPhoto(keep ? rv.photo : (r.photo || photos[0]), false);
}

function rvChangePhoto(p) { rv.userPickedPhoto = true; rvLoadPhoto(p, true); }

async function rvLoadPhoto(photo, resetLens) {
    const r = rv.rec;
    const changed = rv.photo !== photo || !rv.src || rv.srcFolder !== r.folder;
    rv.photo = photo;
    if (changed || resetLens) rv.lensX = rv.lensY = null;
    document.getElementById('rvPhotoSelect').value = photo;
    const loading = document.getElementById('rvLoading');
    const key = r.folder + '/' + photo;
    const regionP = rv.regionCache[key] ? Promise.resolve(rv.regionCache[key]) :
        fetch(`/api/records/photo_region?shelf=${encodeURIComponent(r.folder)}&file=${encodeURIComponent(photo)}`)
            .then(x => x.json()).then(j => { if (!j.error) rv.regionCache[key] = j; return j; }).catch(() => null);
    if (changed) {
        loading.style.display = 'flex';
        loading.textContent = 'Loading photo...';
        const url = `/api/records/photo?shelf=${encodeURIComponent(r.folder)}&file=${encodeURIComponent(photo)}`;
        const im = new Image();
        await new Promise(res => { im.onload = res; im.onerror = res; im.src = url; });
        if (rv.photo !== photo) return;          // user moved on while loading
        rv.src = im.naturalWidth ? im : null;
        rv.srcFolder = r.folder;
        rv.renderedKey = null;
    }
    rv.region = await regionP;
    if (rv.photo !== photo) return;
    loading.style.display = rv.src ? 'none' : 'flex';
    if (!rv.src) { loading.textContent = 'Could not load photo'; return; }
    rvRender();
}

// ---- geometry in ORIGINAL photo pixels ----
function rvRegion() {
    return rv.region && !rv.region.error ? rv.region : { x0: 0.05, x1: 0.95, y0: 0.03, y1: 0.94, lean_deg: [0] };
}
function rvLeanAt(fx) {
    const g = rvRegion(), segs = g.lean_deg && g.lean_deg.length ? g.lean_deg : [0];
    const si = Math.min(segs.length - 1, Math.max(0, Math.floor((fx - g.x0) / Math.max(1e-6, g.x1 - g.x0) * segs.length)));
    return segs[si];
}
function rvSpineGeometry() {
    const W = rv.src.naturalWidth, H = rv.src.naturalHeight, r = rv.rec, g = rvRegion();
    const n = Math.max(1, r.shelf_count);
    let fx, pinned = false;
    if (r.photo_x != null && r.photo === rv.photo) { fx = r.photo_x; pinned = true; }
    else fx = g.x0 + (g.x1 - g.x0) * (r.position - 0.5) / n;
    const lean = rvLeanAt(fx), t = Math.tan(lean * Math.PI / 180);
    const spineW = (g.x1 - g.x0) * W / n;
    const half = Math.max(spineW * (pinned ? 0.6 : 1.1), W * 0.006);
    const cx = fx * W, cy = H * 0.5, yTop = g.y0 * H, yBot = g.y1 * H;
    const xAt = y => cx + (cy - y) * t;   // positive lean = tops further right
    return { W, H, cx, cy, yTop, yBot, half, xAt, t, lean, pinned };
}
// rotation about the photo centre: original <-> displayed (straightened) coordinates
function rvToView(x, y) {
    const W = rv.src.naturalWidth, H = rv.src.naturalHeight, a = rv.rot * Math.PI / 180;
    const dx = x - W / 2, dy = y - H / 2;
    return [W / 2 + dx * Math.cos(a) - dy * Math.sin(a), H / 2 + dx * Math.sin(a) + dy * Math.cos(a)];
}
function rvFromView(x, y) {
    const W = rv.src.naturalWidth, H = rv.src.naturalHeight, a = -rv.rot * Math.PI / 180;
    const dx = x - W / 2, dy = y - H / 2;
    return [W / 2 + dx * Math.cos(a) - dy * Math.sin(a), H / 2 + dx * Math.sin(a) + dy * Math.cos(a)];
}

// Draw the (straightened) photo, then the highlight and magnifier.
function rvRender() {
    if (!rv.src || !rv.rec) return;
    const G = rvSpineGeometry();
    const adj = parseFloat(document.getElementById('rvRotAdj').value) || 0;
    const auto = document.getElementById('rvStraighten').checked ? -G.lean : 0;
    rv.rot = Math.round((auto + adj) * 4) / 4;
    document.getElementById('rvRotLabel').textContent = (rv.rot > 0 ? '+' : '') + rv.rot.toFixed(1) + '°';
    const img = document.getElementById('rvImg');
    const key = rv.srcFolder + '/' + rv.photo + '@' + rv.rot;
    if (rv.renderedKey !== key) {
        const W = rv.src.naturalWidth, H = rv.src.naturalHeight;
        let url;
        if (rv.rot === 0) {
            url = rv.src.src;
        } else {
            const c = document.createElement('canvas');
            c.width = W; c.height = H;
            const ctx = c.getContext('2d');
            ctx.fillStyle = '#000'; ctx.fillRect(0, 0, W, H);
            ctx.translate(W / 2, H / 2); ctx.rotate(rv.rot * Math.PI / 180); ctx.translate(-W / 2, -H / 2);
            ctx.drawImage(rv.src, 0, 0);
            url = c.toDataURL('image/jpeg', 0.9);
        }
        rv.renderedKey = key;
        img.onload = () => rvDrawHighlight();
        img.src = url;
        return;
    }
    rvDrawHighlight();
}

function rvDrawHighlight() {
    const img = document.getElementById('rvImg');
    if (!img.naturalWidth || !rv.rec || !rv.src) return;
    const G = rvSpineGeometry();
    const corners = [[G.xAt(G.yTop) - G.half, G.yTop], [G.xAt(G.yTop) + G.half, G.yTop],
                     [G.xAt(G.yBot) + G.half, G.yBot], [G.xAt(G.yBot) - G.half, G.yBot]].map(p => rvToView(p[0], p[1]));
    const pts = corners.map(p => p.map(v => v.toFixed(1)).join(',')).join(' ');
    const svg = document.getElementById('rvSvg');
    svg.setAttribute('viewBox', `0 0 ${G.W} ${G.H}`);
    const sw = Math.max(3, G.W / 500);
    svg.innerHTML = `
        <defs><mask id="rvMask"><rect width="${G.W}" height="${G.H}" fill="white"/><polygon points="${pts}" fill="black"/></mask></defs>
        <rect width="${G.W}" height="${G.H}" fill="black" fill-opacity="0.55" mask="url(#rvMask)"/>
        <polygon points="${pts}" fill="none" stroke="#fb923c" stroke-width="${sw}" ${G.pinned ? '' : `stroke-dasharray="${sw * 4} ${sw * 2}"`}/>`;
    const lsvg = document.getElementById('rvLensSvg');
    lsvg.setAttribute('viewBox', `0 0 ${G.W} ${G.H}`);
    lsvg.innerHTML = svg.innerHTML.replace(/rvMask/g, 'rvLensMask').replace(/stroke-width="([\d.]+)"/, (m, v) => `stroke-width="${(parseFloat(v) * 0.6).toFixed(1)}"`);
    document.getElementById('rvLocNote').textContent = G.pinned ? 'Location pinned by you' :
        (rv.region && !rv.region.error ? 'Estimated location (dashed)' : 'Rough estimate (photo analysis unavailable)');
    if (rv.lensX === null) { const c = rvToView(G.cx, G.cy); rv.lensX = c[0] / G.W; rv.lensY = c[1] / G.H; }
    rvUpdateLens();
}

function rvUpdateLens() {
    const img = document.getElementById('rvImg'), lens = document.getElementById('rvLens');
    if (!img.naturalWidth || rv.lensX === null || !document.getElementById('rvShowLens').checked) { lens.style.display = 'none'; return; }
    const z = parseFloat(document.getElementById('rvZoom').value);
    const w = img.clientWidth, h = img.clientHeight;
    const size = Math.max(140, Math.min(280, w * 0.22));
    lens.style.width = lens.style.height = size + 'px';
    const px = rv.lensX * w, py = rv.lensY * h;
    lens.style.left = (px - size / 2) + 'px';
    lens.style.top = (py - size / 2) + 'px';
    const li = document.getElementById('rvLensImg');
    if (li.src !== img.src) li.src = img.src;
    const inner = document.getElementById('rvLensInner');
    inner.style.width = (w * z) + 'px';
    inner.style.height = (h * z) + 'px';
    inner.style.left = (-(px * z - size / 2)) + 'px';
    inner.style.top = (-(py * z - size / 2)) + 'px';
    lens.style.display = 'block';
}

function rvPointer(e) {
    const img = document.getElementById('rvImg');
    const rect = img.getBoundingClientRect();
    const p = e.touches ? e.touches[0] : e;
    return { fx: Math.min(1, Math.max(0, (p.clientX - rect.left) / rect.width)),
             fy: Math.min(1, Math.max(0, (p.clientY - rect.top) / rect.height)) };
}
(function () {
    const stage = document.getElementById('rvStage');
    const move = e => { const p = rvPointer(e); rv.lensX = p.fx; rv.lensY = p.fy; rvUpdateLens(); if (e.touches) e.preventDefault(); };
    stage.addEventListener('mousemove', move);
    stage.addEventListener('touchmove', move, { passive: false });
    stage.addEventListener('click', e => { if (rv.fixMode) rvPinLocation(rvPointer(e)); });
    window.addEventListener('resize', () => { if (document.getElementById('recordViewerModal').style.display === 'flex') rvUpdateLens(); });
})();

function rvToggleFix() {
    rv.fixMode = !rv.fixMode;
    const b = document.getElementById('rvFixBtn');
    b.textContent = rv.fixMode ? 'Click the spine on the photo...' : '\u{1F4CD} Fix location';
    b.classList.toggle('btn-primary', rv.fixMode);
    b.classList.toggle('btn-secondary', !rv.fixMode);
}

async function rvPinLocation(p) {
    rvToggleFix();
    const G = rvSpineGeometry();
    // clicked point (straightened view) -> original photo pixels -> spine x at mid-height following the lean
    const o = rvFromView(p.fx * G.W, p.fy * G.H);
    const xMid = o[0] - (G.cy - o[1]) * G.t;
    const photo_x = Math.min(1, Math.max(0, xMid / G.W));
    const r = rv.rec;
    const res = await fetch('/api/records/update', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ folder: r.folder, position: r.position, photo_x, photo: rv.photo })
    });
    const j = await res.json();
    if (!res.ok) { toast('Could not save location: ' + (j.error || res.status), { type: 'error' }); return; }
    r.photo_x = j.album.photo_x; r.photo = j.album.photo;
    rv.lensX = null;
    rvRender();
}

async function saveRecordEdit(quiet) {
    const r = rv.rec, st = document.getElementById('rvSaveStatus');
    if (!r) return false;
    const body = {
        folder: r.folder, position: r.position,
        artist: document.getElementById('rvArtist').value,
        title: document.getElementById('rvTitleInput').value,
        catalog_number: document.getElementById('rvCatalog').value,
        label: document.getElementById('rvLabel').value,
        confidence: document.getElementById('rvConfidence').value,
        notes: document.getElementById('rvNotesInput').value,
    };
    st.style.color = 'var(--text-muted)';
    st.textContent = 'Saving...';
    try {
        const res = await fetch('/api/records/update', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
        const j = await res.json();
        if (!res.ok) { st.style.color = 'var(--accent-red)'; st.textContent = j.error || 'Save failed'; return false; }
        Object.assign(r, { artist: j.album.artist, title: j.album.title, catalog_number: j.album.catalog_number,
                           label: j.album.label, confidence: j.album.confidence, notes: j.album.notes, user_edited: true });
        // keep the main list in sync without a reload (a reload would swap the objects the viewer is flicking through)
        const m = recordsAll.find(x => x.folder === r.folder && x.position === r.position);
        if (m && m !== r) Object.assign(m, r);
        rv.formSnap = rvFormValues();
        st.style.color = 'var(--accent-green)';
        st.textContent = `Saved #${r.position}`;
        if (!quiet) {
            document.getElementById('rvTitle').textContent = `${r.artist || 'Unknown artist'} — ${r.title || 'Unknown title'}`;
            rvRenderFlick();
        }
        applyRecordsFilter();
        return true;
    } catch (e) {
        st.style.color = 'var(--accent-red)'; st.textContent = 'Save failed';
        return false;
    }
}

// ---- Online Playlists (Google / YouTube Music) ----
let playlistsCache = [];
let playlistFilterMode = 'all';
