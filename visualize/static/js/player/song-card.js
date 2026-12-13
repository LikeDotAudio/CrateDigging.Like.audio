/* 🎵 Song card — opens when a song is clicked (the player's title / cover, or anything that calls openSongCard).
   The whole song as a waveform with radio cue points you can drag (cue in · intro · fade out · segue · cue out),
   the lyrics laid on the wave as events, the album, the lyrics and everything MusicBrainz has on the song.
   Opening it puts the song at the front of the MusicBrainz crawler's queue (server side), so its data shows up fast.
   Data: /api/song_card, /api/song_cues (visualize/player/song_card.py); waveform: loadWaterfallPeaks (waterfall.js). */
(function () {
    const esc = s => (window.escapeHtml ? escapeHtml(s ?? '') : String(s ?? ''));
    const fmt = s => (s == null || isNaN(s)) ? '–' : `${Math.floor(s / 60)}:${(s % 60).toFixed(1).padStart(4, '0')}`;
    const parseT = v => { v = String(v || '').trim(); if (!v) return null; const m = v.match(/^(\d+):(\d+(?:\.\d+)?)$/); return m ? (+m[1]) * 60 + (+m[2]) : (isNaN(+v) ? null : +v); };
    const CUES = [
        ['cue_in', 'Cue in', '#4ade80', 'Where the song starts (leading silence skipped)'],
        ['intro', 'Intro', '#facc15', 'End of the instrumental intro — vocals start (the ramp a presenter talks over)'],
        ['fade_out', 'Fade out', '#fb923c', 'Where the ending fade begins'],
        ['segue', 'Segue', '#f472b6', 'Transition point: the next song starts here'],
        ['cue_out', 'Cue out', '#f87171', 'Where the song ends (trailing silence cut)'],
    ];
    let S = null;                       // the open card: {track, data, peaks, cues, lyrics, dur, drag}
    let poll = null, raf = null;

    // ------------------------------------------------------------ the modal
    function modal() {
        let m = document.getElementById('songCardModal');
        if (m) return m;
        m = document.createElement('div');
        m.id = 'songCardModal'; m.className = 'modal-overlay';
        m.innerHTML = '<div class="modal-card sc-card"></div><div id="scDriveBar" style="position:fixed;left:50%;bottom:14px;transform:translateX(-50%);width:min(720px,92vw);z-index:10001"></div>';
        m.addEventListener('click', e => { if (e.target === m) closeSongCard(); });
        document.body.appendChild(m);
        return m;
    }
    window.closeSongCard = function () {
        const m = document.getElementById('songCardModal');
        if (m) m.style.display = 'none';
        const bar = document.getElementById('scDriveBar'); if (bar) bar.innerHTML = '';   // stops the Drive player
        clearTimeout(poll); cancelAnimationFrame(raf); S = null;
    };

    window.openSongCard = async function (track) {
        track = track || window.currentPlayerTrack;
        if (!track || !track.title || track.title === 'No track loaded') return;
        const m = modal();
        m.style.display = 'flex';
        S = { track, data: null, peaks: null, cues: {}, lyrics: [], dur: 0, tries: 0 };
        const bar = document.getElementById('scDriveBar'); if (bar) bar.innerHTML = '';   // another song: its own Drive player
        render();
        if (window.CRATE_SNAPSHOT) scDrive();                 // the published site serves no audio: Drive plays it
        await load();
    };

    window.scDrive = async function () {                  // ☁ Google Drive's own player (your Google login; nothing is shared)
        const mine = S; if (!mine) return;
        const t = S.track, q = new URLSearchParams({ path: srcPath(t), artist: t.artist || '', title: t.title || '' });
        let d = { id: '' };
        try { d = await (await fetch('/api/drive/id?' + q)).json(); } catch (e) {}
        if (S !== mine) return;
        S.drive = d; render();
        const bar = document.getElementById('scDriveBar');          // outside the card: redraws don't restart it
        if (bar) bar.innerHTML = d.id ? `<iframe src="https://drive.google.com/file/d/${encodeURIComponent(d.id)}/preview" allow="autoplay" style="width:100%;height:64px;border:0;border-radius:8px;background:#111;box-shadow:0 6px 24px rgba(0,0,0,.6)" title="Google Drive player — plays for your Google login only"></iframe>` : '';
    };

    function srcPath(t) {
        try { return new URL(t.stream_url, location.href).searchParams.get('path') || ''; } catch (e) { return ''; }
    }

    async function load() {
        const t = S.track, mine = S;
        const aud = typeof getActiveDeckAudio === 'function' ? getActiveDeckAudio() : null;
        const dur = aud && aud.currentSrc && t.stream_url && sameAudioSrc(aud.currentSrc, t.stream_url) && isFinite(aud.duration) ? aud.duration : (t.duration || '');
        const q = new URLSearchParams({ artist: t.artist || '', title: t.title || '', album: t.album || '', path: srcPath(t), duration: dur ? Math.round(dur) : '' });
        try {
            const d = await (await fetch('/api/song_card?' + q)).json();
            if (S !== mine) return;
            S.data = d;
            S.lyrics = d.lyrics && d.lyrics.synced && typeof parseLrc === 'function' ? parseLrc(d.lyrics.synced) : [];
            if (d.cues) CUES.forEach(([k]) => { S.cues[k] = d.cues[k]; }), S.cues.fade_in = d.cues.fade_in, S.cues.ending = d.cues.ending, S.cues.auto = d.cues.auto;
            render();
            if (d.musicbrainz && d.musicbrainz.status === 'queued' && S.tries < 15) {   // crawler is on it: ask again soon
                S.tries++;
                poll = setTimeout(() => { if (S === mine) refreshMb(); }, 3000);
            }
        } catch (e) { if (S === mine) { S.error = e.message; render(); } }
        loadPeaks(mine);
    }
    async function refreshMb() {
        const mine = S, t = S.track;
        const q = new URLSearchParams({ artist: t.artist || '', title: t.title || '', album: t.album || '', path: srcPath(t) });
        const d = await (await fetch('/api/song_card?' + q)).json().catch(() => null);
        if (!d || S !== mine) return;
        S.data.musicbrainz = d.musicbrainz;
        document.getElementById('scMb').innerHTML = mbHtml(d.musicbrainz);
        if (d.musicbrainz.status === 'queued' && S.tries < 15) { S.tries++; poll = setTimeout(() => { if (S === mine) refreshMb(); }, 3000); }
    }

    async function loadPeaks(mine) {
        const src = S.track.stream_url;
        if (!src || typeof loadWaterfallPeaks !== 'function') return;
        const abs = new URL(src, location.href).href;
        for (let i = 0; i < 60 && S === mine; i++) {          // reuse the waterfall's decoder + cache (server for streams)
            const P = wfCache.get(abs) || wfCache.get(src);
            if (P && P.L) { S.peaks = P; S.dur = P.dur; break; }
            if (P && P.error && !P.retryAt) break;
            loadWaterfallPeaks(abs);
            await new Promise(r => setTimeout(r, 500));
        }
        if (S !== mine) return;
        if (S.peaks && (S.cues.cue_in == null || S.cues.cue_out == null)) {   // nothing saved yet: work them out
            Object.assign(S.cues, autoCues(S.peaks, S.lyrics, S.data && S.data.lyrics && S.data.lyrics.offset));
            S.cues.auto = 1;
            saveCues(true);
        }
        renderCues(); drawWave();
    }

    // ------------------------------------------------------------ automatic cue points (from the waveform)
    function autoCues(P, lyrics, lyrOff) {
        const n = P.L.length, rate = n / P.dur;
        const env = new Float32Array(n);
        for (let i = 0; i < n; i++) env[i] = Math.max(P.L[i], P.R[i], (P.Ln || P.L)[i], (P.Rn || P.R)[i]);
        const smooth = new Float32Array(n), w = Math.max(1, Math.round(rate * 1.0));     // 1 s moving average
        let acc = 0;
        for (let i = 0; i < n; i++) { acc += env[i]; if (i >= w) acc -= env[i - w]; smooth[i] = acc / Math.min(i + 1, w); }
        const body = [...smooth.slice(Math.floor(n * 0.2), Math.floor(n * 0.8))].sort((a, b) => a - b);
        const med = body[Math.floor(body.length / 2)] || 0.3;
        const SIL = Math.max(0.015, med * 0.04);
        let a = 0; while (a < n && env[a] < SIL) a++;
        let z = n - 1; while (z > a && env[z] < SIL) z--;
        const cue_in = a / rate, cue_out = Math.min(P.dur, (z + 1) / rate);
        // fade out: last moment the song is still near its normal level
        let f = z; while (f > a && smooth[f] < med * 0.55) f--;
        let fade_out = f / rate;
        const cold = cue_out - fade_out < 2.5;               // drops straight to silence: a cold ending
        let s = f; while (s < z && smooth[s] > med * 0.22) s++;
        let segue = cold ? Math.max(cue_in, cue_out - 0.4) : Math.min(cue_out - 0.5, s / rate);
        if (cold) fade_out = cue_out;
        // intro: the first sung line when there are timed lyrics, else when the level settles at the body
        let intro = null;
        const first = (lyrics || []).find(l => l.time - (lyrOff || 0) > cue_in + 1);
        if (first) intro = first.time - (lyrOff || 0);
        else { let k = a; while (k < n && smooth[k] < med * 0.8) k++; intro = Math.min(k / rate, cue_in + 60); }
        const r1 = x => Math.round(x * 10) / 10;
        return { cue_in: r1(cue_in), intro: r1(intro), fade_in: 0, fade_out: r1(fade_out), segue: r1(segue), cue_out: r1(cue_out), ending: cold ? 'cold' : 'fade' };
    }

    async function saveCues(auto) {
        if (!S || !S.data) return;
        const r = await fetch('/api/song_cues', { method: 'POST', headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ key: S.data.key, path: srcPath(S.track), cues: S.cues, auto: !!auto }) }).then(x => x.json()).catch(() => null);
        if (r && r.cues) {
            if (window.songCueCache) songCueCache.set(S.data.key, r.cues);
            if (!auto && window.showToast) showToast('🎚 Cue points saved — the player uses them for this song');
            if (r.cues.auto === 0 && auto) { CUES.forEach(([k]) => { S.cues[k] = r.cues[k]; }); renderCues(); drawWave(); }
        }
    }

    // ------------------------------------------------------------ render
    function render() {
        const card = modal().querySelector('.sc-card');
        const t = S.track, d = S.data || {};
        const lib = d.library || {}, mb = d.musicbrainz || { status: 'loading' };
        const cover = t.cover_url || `/api/cover?artist=${encodeURIComponent(t.artist || '')}&album=${encodeURIComponent(t.album || '')}&title=${encodeURIComponent(t.title || '')}`;
        const year = (mb.release_date || (mb.recording || {}).first_release_date || '').slice(0, 4);
        card.innerHTML = `
            <div class="modal-header">
                <div class="sc-head">
                    <img src="${esc(cover)}" alt="" onerror="this.src='/api/cover?path='">
                    <div>
                        <h3>${esc(mb.title || t.title)}</h3>
                        <div class="sc-sub">${esc(mb.artist || t.artist || '')}</div>
                        <div class="sc-sub2">💿 ${esc(mb.album || t.album || lib.Album || 'Unknown album')}${year ? ' · ' + esc(year) : ''}</div>
                        ${(d.awards || []).length ? `<div class="sc-awards">${(d.awards || []).map(a => `<span class="sc-award" title="${esc(a.award)}">${a.emoji} ${esc(a.year || '')} ${esc(a.award)} · ${esc(a.category)}</span>`).join('')}</div>` : ''}
                        ${(d.appears_on || []).length ? `<div class="sc-sub2">📀 Appears on ${(d.appears_on || []).map(c => `<a href="${esc(c.url)}" target="_blank" rel="noopener">${esc(c.compilation)}${c.year ? ' (' + esc(c.year) + ')' : ''}</a> <small>#${esc(c.position)}${c.editions > 1 ? ' · ' + c.editions + ' editions' : ''}</small>`).join(', ')}</div>` : ''}
                        <div class="sc-chips">${!(lib['HDD Path'] || lib['GDrive Path'] || t.hdd_path) ? `<button class="btn btn-sm sc-cart" style="background:#f4902c;border-color:#d97706;color:#000;font-weight:800;" onclick="scAddToCart()" title="Not in your library yet — find and download it">🛒 ADD TO CART</button>` : ''}${d.listens && (d.listens.plays || d.listens.skips) ? `<span class="status-tag pill-off" title="Your listening: times played and times skipped (replaced before halfway)">▶ ${d.listens.plays} play${d.listens.plays === 1 ? '' : 's'} · ⏭ ${d.listens.skips} skip${d.listens.skips === 1 ? '' : 's'}</span>` : ''}${t.colour ? `<span class="sc-colour" title="${esc(t.colour.family || '')} cover">${t.colour.emoji || ''}${(t.colour.palette || []).map(c => `<i style="background:${esc(c)}"></i>`).join('')}</span>` : ''}${lib.Status ? `<span class="status-tag status-both">${esc(lib.Status)}</span>` : ''}${lib.Format ? `<span class="status-tag">${esc(lib.Format)}</span>` : ''}
                            ${(mb.genres || []).slice(0, 5).map(g => `<span class="status-tag pill-off">${window.App && App.genreIcon ? App.genreIcon(g) : ''} ${esc(g)}</span>`).join('')}</div>
                        <div class="sc-drive">${S.drive && !S.drive.id ? '<small style="opacity:.6">Not found on Google Drive</small>' : S.drive ? '<small style="opacity:.7">☁ Playing from Google Drive (player below)</small>'
                            : `<button class="btn btn-sm btn-secondary" onclick="scDrive()" title="Play it with Google Drive's own player — only your Google login can open your files">☁ Play from Google Drive</button>`}</div>
                    </div>
                </div>
                <div class="sc-toplyr"><h4>🎤 Lyrics</h4><div class="sc-lyrics" id="scLyrics">${lyricsHtml(d.lyrics)}</div></div>
                <button class="close-btn" onclick="closeSongCard()">&times;</button>
            </div>
            <div class="sc-wave-wrap">
                <canvas id="scWave"></canvas>
                <div class="sc-wave-hint">drag a marker to move it · click the wave to play from there · mouse wheel zooms (shift+wheel pans, double-click = whole song) · ▲ lyric lines are events on the wave</div>
            </div>
            <div class="sc-cues" id="scCues"></div>
            <div class="sc-run" id="scRun"></div>
            <div class="sc-cols">
                <div class="sc-col"><h4>🧠 MusicBrainz</h4><div id="scMb">${mbHtml(mb)}</div></div>
                <div class="sc-col"><h4>📁 Library</h4><div class="sc-kv">${libHtml(lib)}</div></div>
            </div>`;
        renderCues(); drawWave(); wireWave();
        loadChartRun(t);
        const off = (d.lyrics && d.lyrics.offset) || 0;          // click a lyric line: the song jumps there
        card.querySelectorAll('#scLyrics .sc-ly').forEach(el => {
            el.title = 'Play from this line';
            el.onclick = () => playFrom(Math.max(0, +el.dataset.t - off));
        });
    }

    function lyricsHtml(l) {
        if (!S.data) return '<span class="sc-muted">Loading…</span>';
        if (!l || !l.found) return '<span class="sc-muted">No lyrics found.</span>';
        if (S.lyrics.length) return S.lyrics.map(x => `<div class="sc-ly" data-t="${x.time}"><b>${fmt(Math.max(0, x.time - (l.offset || 0)))}</b> ${esc(x.text)}</div>`).join('');
        return `<pre>${esc(l.plain)}</pre>`;
    }
    function libHtml(lib) {
        if (!S.data) return '<span class="sc-muted">Loading…</span>';
        if (!lib || !Object.keys(lib).length) return '<span class="sc-muted">Not in the library.</span>';
        return Object.entries(lib).filter(([, v]) => v !== null && v !== '' && v !== false).map(([k, v]) => `<div><span>${esc(k)}</span><b>${esc(v)}</b></div>`).join('');
    }
    function mbHtml(mb) {
        if (!mb || mb.status === 'loading') return '<span class="sc-muted">Loading…</span>';
        if (mb.status === 'queued') return '<span class="sc-muted">⏳ First in line for the MusicBrainz crawler — it shows up here in a few seconds…</span>';
        if (mb.status === 'not_found') return '<span class="sc-muted">MusicBrainz has no match for this song.</span>';
        if (mb.status !== 'found') return `<span class="sc-muted">${esc(mb.error || mb.status)}</span>`;
        const r = mb.recording || {}, link = (kind, id) => id ? `<a href="https://musicbrainz.org/${kind}/${esc(id)}" target="_blank" rel="noopener">${esc(id.slice(0, 8))}… ↗</a>` : '–';
        const rows = [
            ['Title', r.title || mb.title], ['Artist', (r.artists || []).map(a => `${esc(a.name)}${a.disambiguation ? ` <small>(${esc(a.disambiguation)})</small>` : ''}${esc(a.joinphrase || '')}`).join('') || esc(mb.artist), true],
            ['Album', mb.album], ['Released', mb.release_date], ['First release', r.first_release_date], ['Length', r.length_s ? fmt(r.length_s) : null],
            ['Disambiguation', r.disambiguation], ['ISRC', (r.isrcs || []).join(', ')], ['Match score', r.score],
            ['Recording', link('recording', mb.recording_mbid), true], ['Release', link('release', mb.release_mbid), true],
            ['Genres', (mb.genres || []).join(', ')], ['Tags', (r.tags || []).map(t => `${t.name}${t.count ? ' ×' + t.count : ''}`).join(', ')],
            ['Label', mb.release && (mb.release.labels || []).map(l => `${l.name || ''}${l.catalog ? ' · ' + l.catalog : ''}`).join(', ')],
            ['Barcode', mb.release && mb.release.barcode], ['Also known as', (r.artists || []).flatMap(a => a.aliases || []).slice(0, 8).join(', ')],
        ].filter(x => x[1]);
        const rel = (r.releases || []).map(x => `<div class="sc-rel"><b>${esc(x.title)}</b> <span>${esc([x.date, x.country, x.type, ...(x.secondary || []), x.status, (x.formats || []).join('+')].filter(Boolean).join(' · '))}</span></div>`).join('');
        const tl = (mb.tracklist || []).map(x => `<div class="sc-rel"><span>${esc(x.pos)}</span> ${esc(x.title)} <span>${x.length_s ? fmt(x.length_s) : ''}</span></div>`).join('');
        return `<div class="sc-kv">${rows.map(([k, v, raw]) => `<div><span>${esc(k)}</span><b>${raw ? v : esc(v)}</b></div>`).join('')}</div>
            ${rel ? `<details open><summary>Releases (${(r.releases || []).length})</summary>${rel}</details>` : ''}
            ${tl ? `<details><summary>Album tracklist</summary>${tl}</details>` : ''}
            ${(r.other_matches || []).length ? `<details><summary>Other matches</summary>${r.other_matches.map(o => `<div class="sc-rel">${esc(o.title)} <span>${esc(o.artist)} · score ${o.score}</span></div>`).join('')}</details>` : ''}`;
    }

    function renderCues() {
        const box = document.getElementById('scCues');
        if (!box || !S) return;
        const c = S.cues;
        box.innerHTML = CUES.map(([k, label, col, tip]) => `<label title="${esc(tip)}"><i style="background:${col}"></i>${label}
                <input data-k="${k}" value="${c[k] != null ? fmt(c[k]) : ''}" placeholder="m:ss.s"></label>`).join('') +
            `<label title="Seconds of fade-in at the cue in point">Fade in <input data-k="fade_in" value="${c.fade_in || 0}" style="width:3.2rem"> s</label>
             <label title="How the song ends">Ending <select data-k="ending"><option value="fade" ${c.ending !== 'cold' ? 'selected' : ''}>Fade</option><option value="cold" ${c.ending === 'cold' ? 'selected' : ''}>Cold</option></select></label>
             <span class="sc-cue-meta">${c.segue != null && c.cue_out != null ? `crossfade ${fmt(Math.max(0, c.cue_out - c.segue))}` : ''}${c.auto ? ' · auto-detected' : (S.data && S.data.cues ? ' · set by you' : '')}</span>
             <button class="btn btn-secondary btn-sm" id="scAuto" title="Work the points out again from the waveform">✨ Auto-detect</button>
             <button class="btn btn-secondary btn-sm" id="scPrevSegue" title="Play the last seconds before the segue">▶ Preview segue</button>
             <button class="btn btn-primary btn-sm" id="scSave">💾 Save</button>`;
        box.querySelectorAll('input, select').forEach(el => el.onchange = () => {
            const k = el.dataset.k;
            S.cues[k] = k === 'ending' ? el.value : (k === 'fade_in' ? (+el.value || 0) : parseT(el.value));
            S.cues.auto = 0; drawWave();
        });
        document.getElementById('scAuto').onclick = () => { if (S.peaks) { Object.assign(S.cues, autoCues(S.peaks, S.lyrics, S.data.lyrics && S.data.lyrics.offset)); S.cues.auto = 0; renderCues(); drawWave(); } };
        document.getElementById('scSave').onclick = () => { S.cues.auto = 0; saveCues(false); renderCues(); };
        document.getElementById('scPrevSegue').onclick = () => playFrom(Math.max(0, (S.cues.segue || S.dur - 8) - 6));
    }

    // ------------------------------------------------------------ waveform with cue markers + lyric events
    // zoom window (seconds shown): the mouse wheel zooms around the pointer, sideways scroll / shift+wheel pans
    const view = () => { const v0 = S.v0 || 0, v1 = S.v1 || S.dur; return [v0, Math.max(v0 + 0.5, v1)]; };
    const X = (t, w) => { if (!S.dur) return 0; const [v0, v1] = view(); return (t - v0) / (v1 - v0) * w; };
    function drawWave() {
        const cv = document.getElementById('scWave');
        if (!cv || !S) return;
        const dpr = window.devicePixelRatio || 1;
        const W = cv.clientWidth * dpr, H = cv.clientHeight * dpr;
        if (cv.width !== W || cv.height !== H) { cv.width = W; cv.height = H; }
        const ctx = cv.getContext('2d');
        ctx.fillStyle = '#05060a'; ctx.fillRect(0, 0, W, H);
        const P = S.peaks;
        const lyrBand = 22 * dpr, waveH = H - lyrBand, laneH = waveH / 2;
        if (!P) {
            ctx.fillStyle = 'rgba(161,161,170,.7)'; ctx.font = `${12 * dpr}px Inter, sans-serif`; ctx.textAlign = 'center';
            ctx.fillText('reading the waveform…', W / 2, H / 2); return;
        }
        const n = P.L.length;
        // shaded regions: intro (talk-up) and the ending
        const c = S.cues;
        const shade = (a, b, col) => { if (a == null || b == null) return; ctx.fillStyle = col; ctx.fillRect(X(a, W), 0, Math.max(0, X(b, W) - X(a, W)), waveH); };
        shade(0, c.cue_in, 'rgba(255,255,255,0.04)');
        shade(c.cue_in, c.intro, 'rgba(250,204,21,0.08)');
        shade(c.fade_out, c.cue_out, 'rgba(251,146,60,0.10)');
        shade(c.cue_out, S.dur, 'rgba(255,255,255,0.04)');
        // two waves: left channel on top, right channel below; positive up, negative down around each lane's centre
        [[0, P.L, P.Ln || P.L, '56,189,248'], [1, P.R, P.Rn || P.R, '74,222,128']].forEach(([lane, pos, neg, col]) => {
            const mid = laneH * lane + laneH / 2, half = laneH / 2 - 2 * dpr;
            ctx.fillStyle = `rgba(${col},0.85)`;
            for (let x = 0; x < W; x++) {
                const [v0, v1] = view(), rate = n / S.dur;
                const i0 = Math.floor((v0 + x / W * (v1 - v0)) * rate), i1 = Math.max(i0 + 1, Math.floor((v0 + (x + 1) / W * (v1 - v0)) * rate));
                let p = 0, q = 0;
                for (let i = i0; i < i1 && i < n; i++) { if (pos[i] > p) p = pos[i]; if (neg[i] > q) q = neg[i]; }
                ctx.fillRect(x, mid - p * half, 1, (p + q) * half || 1);
            }
            ctx.fillStyle = 'rgba(255,255,255,0.12)'; ctx.fillRect(0, mid, W, 1);
        });
        // lyric lines are events on the wave (ticks + text in the band below)
        const off = (S.data && S.data.lyrics && S.data.lyrics.offset) || 0;
        ctx.font = `${9 * dpr}px Inter, sans-serif`; ctx.textAlign = 'left';
        let lastX = -1e9;
        S.lyrics.forEach((l, li) => {
            const x = X(l.time - off, W);
            const nx = li + 1 < S.lyrics.length ? X(S.lyrics[li + 1].time - off, W) : W;
            ctx.fillStyle = 'rgba(244,144,44,0.55)'; ctx.fillRect(x, 0, 1 * dpr, waveH);
            ctx.fillStyle = 'rgb(244,144,44)'; ctx.beginPath(); ctx.moveTo(x, waveH + 1); ctx.lineTo(x - 3 * dpr, waveH + 6 * dpr); ctx.lineTo(x + 3 * dpr, waveH + 6 * dpr); ctx.fill();
            if (x >= lastX) {                             // text only where it fits before the next line's tick
                let txt = l.text, room = Math.max(nx, x + 60 * dpr) - x - 8 * dpr;
                while (txt.length > 3 && ctx.measureText(txt).width > room) txt = txt.slice(0, -2);
                if (txt.length < l.text.length) txt = txt.replace(/.$/, '…');
                ctx.fillStyle = 'rgba(248,250,252,0.75)'; ctx.fillText(txt, x + 4 * dpr, H - 5 * dpr);
                lastX = x + ctx.measureText(txt).width + 10 * dpr;
            }
        });
        // time ruler (seconds) when zoomed in
        const [z0, z1] = view();
        if (z1 - z0 < S.dur - 0.5) {
            const step = [1, 2, 5, 10, 15, 30, 60].find(st => (z1 - z0) / st <= 14) || 60;
            ctx.font = `${9 * dpr}px JetBrains Mono, monospace`; ctx.fillStyle = 'rgba(161,161,170,0.8)'; ctx.textAlign = 'left';
            for (let t = Math.ceil(z0 / step) * step; t <= z1; t += step) {
                const x = X(t, W); ctx.fillRect(x, waveH - 5 * dpr, 1, 5 * dpr); ctx.fillText(fmt(t).replace(/\.0$/, ''), x + 2 * dpr, waveH - 7 * dpr);
            }
            const zw = W * 0.12, zx = W - zw - 6 * dpr, zy = waveH - 4 * dpr;      // where we are in the song
            ctx.fillStyle = 'rgba(255,255,255,0.15)'; ctx.fillRect(zx, zy, zw, 3 * dpr);
            ctx.fillStyle = 'rgb(244,144,44)'; ctx.fillRect(zx + z0 / S.dur * zw, zy, Math.max(2, (z1 - z0) / S.dur * zw), 3 * dpr);
        }
        // cue markers
        ctx.textAlign = 'left'; ctx.font = `bold ${9 * dpr}px JetBrains Mono, monospace`;
        CUES.forEach(([k, label, col], i) => {
            if (c[k] == null) return;
            const x = X(c[k], W);
            if (x < -2 || x > W + 2) return;                 // outside the zoomed view
            ctx.fillStyle = col; ctx.fillRect(x - 1 * dpr, 0, 2 * dpr, waveH);
            ctx.fillRect(x - 5 * dpr, 0, 10 * dpr, 6 * dpr);
            const lbl = `${label} ${fmt(c[k])}`, tw = ctx.measureText(lbl).width + 6 * dpr;
            const lx = Math.min(W - tw, Math.max(0, x + 3 * dpr)), ly = 8 * dpr + (i % 3) * 13 * dpr;
            ctx.fillStyle = 'rgba(0,0,0,0.75)'; ctx.fillRect(lx, ly, tw, 12 * dpr);
            ctx.fillStyle = col; ctx.fillText(lbl, lx + 3 * dpr, ly + 9 * dpr);
        });
        // play head when this song is playing
        const aud = typeof getActiveDeckAudio === 'function' ? getActiveDeckAudio() : null;
        if (aud && S.track.stream_url && aud.currentSrc && sameAudioSrc(aud.currentSrc, S.track.stream_url)) {
            const x = X(aud.currentTime, W);
            ctx.fillStyle = '#fff'; ctx.fillRect(x, 0, 1 * dpr, waveH);
            const ly = document.querySelectorAll('#scLyrics .sc-ly');
            let cur = -1; S.lyrics.forEach((l, i) => { if (l.time - off <= aud.currentTime) cur = i; });
            ly.forEach((el, i) => el.classList.toggle('now', i === cur));
            if (cur !== S.lastLine && ly[cur]) {                  // keep the sung line in view
                S.lastLine = cur;
                const box = document.getElementById('scLyrics'), el = ly[cur];
                if (box && (el.offsetTop < box.scrollTop || el.offsetTop > box.scrollTop + box.clientHeight - 40))
                    box.scrollTo({ top: el.offsetTop - box.clientHeight / 3, behavior: 'smooth' });
            }
        }
        cancelAnimationFrame(raf);
        raf = requestAnimationFrame(drawWave);
    }

    function wireWave() {
        const cv = document.getElementById('scWave');
        if (!cv) return;
        const tAt = e => { const r = cv.getBoundingClientRect(), [v0, v1] = view(); return Math.max(0, Math.min(S.dur, v0 + (e.clientX - r.left) / r.width * (v1 - v0))); };
        const near = e => {
            const r = cv.getBoundingClientRect(), px = e.clientX - r.left;
            let best = null, bd = 7;
            CUES.forEach(([k]) => { if (S.cues[k] == null) return; const d = Math.abs(X(S.cues[k], r.width) - px); if (d < bd) { bd = d; best = k; } });
            return best;
        };
        cv.onmousemove = e => { if (!S || !S.dur) return; cv.style.cursor = S.drag || near(e) ? 'ew-resize' : 'pointer'; if (S.drag) { S.cues[S.drag] = Math.round(tAt(e) * 10) / 10; S.cues.auto = 0; } };
        cv.onmousedown = e => { if (!S || !S.dur) return; const k = near(e); if (k) { S.drag = k; e.preventDefault(); } };
        if (!window._scMouseUp) { window._scMouseUp = true; window.addEventListener('mouseup', () => { if (S && S.drag) { S.drag = null; renderCues(); } }); }
        cv.onclick = e => { if (!S || !S.dur || near(e)) return; playFrom(tAt(e)); };
        cv.ondblclick = e => { e.preventDefault(); S.v0 = 0; S.v1 = S.dur; };       // double-click: whole song again
        cv.onwheel = e => {
            if (!S || !S.dur) return;
            e.preventDefault();
            const [v0, v1] = view(), span = v1 - v0, r = cv.getBoundingClientRect();
            if (e.shiftKey || Math.abs(e.deltaX) > Math.abs(e.deltaY)) {          // pan
                const d = (e.deltaX || e.deltaY) / r.width * span;
                const a = Math.max(0, Math.min(S.dur - span, v0 + d));
                S.v0 = a; S.v1 = a + span; return;
            }
            const at = v0 + (e.clientX - r.left) / r.width * span;               // keep the time under the pointer still
            const ns = Math.max(2, Math.min(S.dur, span * (e.deltaY < 0 ? 0.8 : 1.25)));
            let a = at - (at - v0) * ns / span;
            a = Math.max(0, Math.min(S.dur - ns, a));
            S.v0 = a; S.v1 = a + ns;
        };
    }

    function playFrom(t) {
        const aud = typeof getActiveDeckAudio === 'function' ? getActiveDeckAudio() : null;
        const tr = S.track;
        if (aud && aud.currentSrc && tr.stream_url && sameAudioSrc(aud.currentSrc, tr.stream_url)) { aud.currentTime = t; aud.play(); return; }
        if (typeof startPlaybackQueue === 'function') {
            startPlaybackQueue([tr], 0);
            const a2 = getActiveDeckAudio();
            const go = () => { a2.currentTime = t; a2.removeEventListener('loadedmetadata', go); };
            a2.addEventListener('loadedmetadata', go);
        }
    }

    // ------------------------------------------------------------ the player uses the cue points (radio style)
    window.songCueCache = window.songCueCache || new Map();
    const jsKey = (a, t) => {
        const n = s => String(s || '').toLowerCase().replace(/[^\w\s]/g, '').trim();
        return `${n(a)}::${n(String(t || '').toLowerCase().replace(/^[0-9]+[-\s.]+/, ''))}`;
    };
    window.cuesForTrack = async function (tr) {
        if (!tr || !tr.title) return null;
        const k = jsKey(tr.artist, tr.title);
        if (songCueCache.has(k)) return songCueCache.get(k);
        const d = await fetch(`/api/song_cues?artist=${encodeURIComponent(tr.artist || '')}&title=${encodeURIComponent(tr.title || '')}`).then(r => r.json()).catch(() => null);
        const c = d && d.cues;
        songCueCache.set(k, c || null);
        if (c && d.key !== k) songCueCache.set(d.key, c);
        return c || null;
    };

    document.addEventListener('DOMContentLoaded', () => {
        ['fPlayerTitle', 'fPlayerCover'].forEach(id => {
            const el = document.getElementById(id);
            if (el) { el.style.cursor = 'pointer'; el.title = 'Open the song card'; el.addEventListener('click', () => openSongCard()); }
        });
        window.addEventListener('keydown', e => { if (e.key === 'Escape' && S) closeSongCard(); });
    });
    // ------------------------------------------------------------ 📈 chart run: rank over time on every chart
    async function loadChartRun(t) {
        const box = document.getElementById('scRun');
        if (!box || !t || !t.title) return;
        let d;
        try { d = await (await fetch(`/api/charts/song_history?title=${encodeURIComponent(t.title)}&artist=${encodeURIComponent(t.artist || '')}`)).json(); }
        catch (e) { return; }
        const allS = (d.series || []).filter(x => x.points.length);
        const series = allS.filter(x => x.weeks > 1);                 // runs (2+ weeks) are drawn; single weeks summed up below
        const once = allS.filter(x => x.weeks === 1);
        if (!allS.length) { box.innerHTML = ''; return; }
        if (!series.length) {
            box.innerHTML = `<h4>📈 Chart run <small>on ${once.length} chart${once.length > 1 ? 's' : ''} this week · best #${Math.min(...once.map(x => x.peak))}</small></h4>
                <div class="sc-run-once">${once.slice(0, 12).map(x => `${esc(x.label)} #${x.peak}`).join(' · ')}${once.length > 12 ? ` · +${once.length - 12} more` : ''}</div>`;
            return;
        }
        const COL = ['#f4902c', '#38bdf8', '#a78bfa', '#34d399', '#f472b6', '#facc15', '#f87171', '#94a3b8'];
        const fmt = s => new Date(s + 'T12:00').toLocaleDateString([], { year: 'numeric', month: 'short', day: 'numeric' });
        const W = 900, H = 220, L = 40, R = 12, T = 12, B = 26;
        const all = series.flatMap(x => x.points), t0 = Math.min(...all.map(p => Date.parse(p[0]))), t1 = Math.max(...all.map(p => Date.parse(p[0])));
        const maxRank = Math.max(10, ...all.map(p => p[1]));
        const X = ms => L + (t1 === t0 ? (W - L - R) / 2 : (ms - t0) / (t1 - t0) * (W - L - R));
        const Y = r => T + (r - 1) / (maxRank - 1) * (H - T - B);
        const multi = series.some(x => x.points.length > 1);
        let svg = '';
        [1, 10, 20, 40, 50, 75, 100, 150, 200].filter(r => r <= maxRank).forEach(r => {
            svg += `<line x1="${L}" x2="${W - R}" y1="${Y(r)}" y2="${Y(r)}" class="g"/><text x="${L - 6}" y="${Y(r) + 3}" text-anchor="end">#${r}</text>`; });
        const y0 = new Date(t0).getFullYear(), y1 = new Date(t1).getFullYear(), step = Math.max(1, Math.ceil((y1 - y0 + 1) / 10));
        for (let y = y0; y <= y1 + 1; y += step) { const ms = Date.parse(y + '-01-01'); if (ms >= t0 && ms <= t1) svg += `<text x="${X(ms)}" y="${H - 8}" text-anchor="middle">${y}</text>`; }
        if (y0 === y1) { svg += `<text x="${L}" y="${H - 8}">${fmt(new Date(t0).toISOString().slice(0, 10))}</text><text x="${W - R}" y="${H - 8}" text-anchor="end">${fmt(new Date(t1).toISOString().slice(0, 10))}</text>`; }
        series.slice(0, 8).forEach((x, i) => {
            const c = COL[i % COL.length];
            // a gap of more than 2 weeks breaks the line (it left the chart and came back)
            let path = '', prev = null;
            x.points.forEach(([d, r]) => { const ms = Date.parse(d); path += (prev && ms - prev < 15 * 864e5 ? 'L' : 'M') + X(ms).toFixed(1) + ',' + Y(r).toFixed(1); prev = ms; });
            svg += `<path d="${path}" stroke="${c}" class="ln"/>`;
            x.points.forEach(([d, r]) => { svg += `<circle cx="${X(Date.parse(d)).toFixed(1)}" cy="${Y(r).toFixed(1)}" r="${x.points.length > 60 ? 1.6 : 2.6}" fill="${c}"><title>${esc(x.label)} · #${r} · ${fmt(d)}</title></circle>`; });
        });
        box.innerHTML = `<h4>📈 Chart run <small>${series.reduce((a, x) => a + x.weeks, 0)} weeks on ${series.length} chart${series.length > 1 ? 's' : ''}</small></h4>
            ${multi ? `<svg viewBox="0 0 ${W} ${H}" class="sc-run-svg" preserveAspectRatio="none">${svg}</svg>` : ''}
            <div class="sc-run-list">${series.slice(0, 8).map((x, i) => `<div><i style="background:${COL[i % COL.length]}"></i><b>${esc(x.label)}</b>
                <span>entered ${fmt(x.first)} · left ${fmt(x.last)} · <b>${x.weeks} wks</b> on the chart · peak <b>#${x.peak}</b></span></div>`).join('')}</div>
            ${once.length ? `<div class="sc-run-once">Also this week on ${once.length} chart${once.length > 1 ? 's' : ''}: ${once.slice(0, 10).map(x => `${esc(x.label)} #${x.peak}`).join(' · ')}${once.length > 10 ? ` · +${once.length - 10} more` : ''}</div>` : ''}`;
    }
    // 🛒 a song that isn't in the library yet → the Download Cart
    window.scAddToCart = async function () {
        const t = S.track || {}, d = S.data || {}, mb = d.musicbrainz || {};
        const item = { artist: mb.artist || t.artist || '', title: mb.title || t.title || '', album: mb.album || t.album || '', reason: 'Song card' };
        try {
            const r = await (await fetch('/api/download_cart/add', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ items: [item] }) })).json();
            if (window.showToast) showToast(r.read_only ? (r.error || "🔒 Can't be done remotely") : `🛒 ${item.title} is in the Download Cart`);
            const b = document.querySelector('.sc-cart'); if (b && !r.read_only) { b.textContent = '✓ In the cart'; b.disabled = true; }
        } catch (e) {}
    };
})();
