// ==============================================================================
// Waterfall of Sound: the playing song's real PCM waveform falls down the strip.
// Two separate waves: the left channel in the left lane, the right channel in the right lane, each around its own
// centre line with the positive swing to the right of it and the negative swing to the left. Each lane has its own
// magnifying glass on the play head (the wave swells as it passes through), plus the deck letter and a running clock;
// the panel can pop out into its own always-on-top window (⧉).
// time markers fall with the wave. Click above / below the play head to jump forward / back.
// ==============================================================================
let wfPeaks = null;            // last decoded { src, L, R, dur } (kept for older callers)
const wfCache = new Map();     // src -> peaks, for both decks (crossfades draw two songs)
let wfLoadingSrc = '';
let wfAudioCtx = null;
const WF_BINS_PER_SEC = 60;

let wfBoxEl = null, wfPop = null, wfHome = null;          // the panel, its pop-out window, where it lives normally
const wfBox = () => wfBoxEl || (wfBoxEl = document.getElementById('waterfallContainer'));
const wfCanvas = () => wfBox() && wfBox().querySelector('#waterfallCanvas');
const wfWin = () => (wfPop && !wfPop.closed ? wfPop : window);
// Docked in the page, the waterfall is a column of its own: the app and the footer player move over to make room.
function wfDock() {
    const docked = !!(waterfallActive && !(wfPop && !wfPop.closed));
    document.body.classList.toggle('wf-docked', docked);
    window.dispatchEvent(new Event('resize'));
}

function toggleWaterfallOfSound() {
    const container = wfBox();
    if (!container) return;
    waterfallActive = (container.style.display !== 'flex');
    container.style.display = waterfallActive ? 'flex' : 'none';
    wfDock();
    if (waterfallActive) {
        initWaterfallCanvas();
        startWaterfallAnimation();
    } else {
        if (waterfallAnimId) wfWin().cancelAnimationFrame(waterfallAnimId);
        if (wfPop && !wfPop.closed) wfPop.close();             // closing it also brings it home (pagehide)
    }
}

// ⧉ Pop out: move the live panel into its own always-on-top window (Document Picture-in-Picture, or a popup).
async function popOutWaterfall() {
    const box = wfBox();
    if (!box) return;
    if (wfPop && !wfPop.closed) { wfPop.close(); return; }      // second press: pop back in
    if (!waterfallActive) toggleWaterfallOfSound();
    let win = null;
    try {
        if (window.documentPictureInPicture) win = await documentPictureInPicture.requestWindow({ width: 300, height: 760 });
    } catch (e) { win = null; }
    if (!win) win = window.open('', 'crateWaterfall', 'popup,width=300,height=760');
    if (!win) { showToast('The browser blocked the pop-out window'); return; }
    win.document.title = '🌊 Waterfall';
    // the panel's inline onclick="…" handlers run in the pop-out's own window: hand it the functions they call
    ['zoomWaterfall', 'resetWaterfallZoom', 'toggleWaterfallOfSound', 'toggleWaterfallLyrics', 'popOutWaterfall', 'onWaterfallClick', 'showToast', 'formatAudioTime']
        .forEach(n => { if (typeof window[n] === 'function') win[n] = window[n]; });
    [...document.querySelectorAll('link[rel="stylesheet"], style')].forEach(n => win.document.head.appendChild(n.cloneNode(true)));
    win.document.body.style.cssText = 'margin:0;background:#050507;height:100vh;overflow:hidden;';
    wfHome = { parent: box.parentNode, next: box.nextSibling, style: box.getAttribute('style') };
    if (waterfallAnimId) cancelAnimationFrame(waterfallAnimId);
    win.document.body.appendChild(box);
    box.style.cssText = 'display:flex;flex-direction:column;position:static;width:100%;height:100vh;background:rgba(5,5,7,0.98);';
    wfPop = win;
    wfDock();
    const btn = box.querySelector('#wfPopBtn'); if (btn) { btn.textContent = '⇲'; btn.title = 'Put the waterfall back in the page'; }
    initWaterfallCanvas(); startWaterfallAnimation();
    win.addEventListener('pagehide', () => {                   // closed: bring the panel home, still open
        if (waterfallAnimId) win.cancelAnimationFrame(waterfallAnimId);
        wfPop = null;
        if (wfHome) {
            wfHome.parent.insertBefore(box, wfHome.next);
            box.setAttribute('style', wfHome.style);
            box.style.display = waterfallActive ? 'flex' : 'none';
        }
        if (btn) { btn.textContent = '⧉'; btn.title = 'Pop out into its own window'; }
        wfDock();
        if (waterfallActive) { initWaterfallCanvas(); startWaterfallAnimation(); }
    }, { once: true });
}

// Lyrics fall with the wave when the song has synced (timed) lyrics; the line being sung sits on the play head.
let wfLyrics = { key: '', lines: [], offset: 0, loading: false };
let wfLyricsOn = true;
try { wfLyricsOn = localStorage.getItem('wfLyrics') !== '0'; } catch (e) {}
function toggleWaterfallLyrics() {
    wfLyricsOn = !wfLyricsOn;
    try { localStorage.setItem('wfLyrics', wfLyricsOn ? '1' : '0'); } catch (e) {}
    const b = wfBox() && wfBox().querySelector('#wfLyricsBtn');
    if (b) b.style.opacity = wfLyricsOn ? '1' : '0.4';
}
function wfLoadLyrics(src, dur) {
    const tr = window.currentPlayerTrack || {};
    const title = (tr.title || ((document.getElementById('fPlayerTitle') || {}).textContent) || '').trim();
    const artist = (tr.artist || ((document.getElementById('fPlayerArtist') || {}).textContent) || '').trim();
    const key = src + '|' + title;
    // the teleprompter already has this song's timed lyrics (and its sync offset): use those
    const norm = x => String(x || '').toLowerCase().replace(/[^a-z0-9]+/g, '');
    if (typeof currentReaderItem !== 'undefined' && currentReaderItem && typeof parsedLrcLines !== 'undefined' && parsedLrcLines.length &&
        currentReaderItem.synced_lyrics && norm(currentReaderItem.title) && norm(title).includes(norm(currentReaderItem.title))) {
        const off = typeof prompterLyricOffset === 'number' ? prompterLyricOffset : 0;
        if (wfLyrics.key !== key + '|tp' || wfLyrics.offset !== off || wfLyrics.lines !== parsedLrcLines)
            wfLyrics = { key: key + '|tp', lines: parsedLrcLines, offset: off, loading: false };
        return;
    }
    if (!src || wfLyrics.key === key || wfLyrics.loading || !title || title === 'No track loaded') return;
    wfLyrics = { key, lines: [], offset: 0, loading: true };
    const ask = (a, t) => {
        const q = new URLSearchParams({ artist: a, title: t });
        if (dur) q.set('duration', Math.round(dur));
        return fetch('/api/lyrics?' + q).then(r => r.json()).catch(() => null);
    };
    (async () => {
        try {
            const a = artist === '-' ? '' : artist, t = title;
            let d = await ask(a, t);
            const m = t.match(/^(.+?)\s+-\s+(.+)$/);             // file named "Artist - Title" with poor tags
            if (!(d && d.synced_lyrics) && m) d = await ask(m[1], m[2]);
            if (!(d && d.synced_lyrics) && a) d = await ask('', t.replace(/\s*[\(\[].*?[\)\]]/g, ''));   // title alone
            if (wfLyrics.key !== key) return;
            const lines = d && d.synced_lyrics && typeof parseLrc === 'function' ? parseLrc(d.synced_lyrics) : [];
            wfLyrics = { key, lines, offset: parseFloat(d && d.sync_offset) || 0, loading: false };
        } catch (e) {
            if (wfLyrics.key === key) wfLyrics.loading = false;
        }
    })();
}

function zoomWaterfall(factor) {
    waterfallZoom = Math.max(0.25, Math.min(8.0, waterfallZoom * factor));
    showToast(`Waterfall zoom: ${waterfallZoom.toFixed(1)}x`);
}
function resetWaterfallZoom() { waterfallZoom = 1.0; showToast('Waterfall zoom reset (1.0x)'); }

function initWaterfallCanvas() {
    const canvas = wfCanvas();
    if (!canvas) return;
    if (!canvas.dataset.wheel) {                            // mouse wheel zooms the timeline (up = in, down = out)
        canvas.dataset.wheel = '1';
        canvas.parentElement.addEventListener('wheel', e => {
            e.preventDefault();
            waterfallZoom = Math.max(0.25, Math.min(8.0, waterfallZoom * (e.deltaY < 0 ? 1.15 : 1 / 1.15)));
        }, { passive: false });
    }
    const dpr = wfWin().devicePixelRatio || 1;
    canvas.width = Math.round((canvas.parentElement.clientWidth || 220) * dpr);
    canvas.height = Math.round((canvas.parentElement.clientHeight || 500) * dpr);
}

// Decode the song once and keep per-channel peak envelopes (WF_BINS_PER_SEC per second)
// The server's copy (visualize/player/waveform.py) for songs the page can't read: YouTube streams, huge files
async function wfServerPeaks(src) {
    const u = new URL(src, location.href);
    if (!u.pathname.endsWith('/api/audio/stream')) throw new Error('no waveform (online stream)');
    const r = await fetch('/api/audio/peaks' + u.search);
    const d = await r.json();
    if (!r.ok || d.error) throw new Error(d.error || ('HTTP ' + r.status));
    const dec = b64 => { const bin = atob(b64), out = new Float32Array(bin.length); for (let i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i) / 255; return out; };
    return { src, L: dec(d.L), Ln: dec(d.Ln), R: dec(d.R), Rn: dec(d.Rn), dur: d.dur };
}

async function loadWaterfallPeaks(src) {
    const prev = wfCache.get(src);
    if (!src || wfLoadingSrc === src || (prev && !(prev.error && prev.retryAt && Date.now() > prev.retryAt))) return;
    wfLoadingSrc = src;
    try {
        const u0 = new URL(src, location.href);
        if (u0.pathname.endsWith('/api/audio/stream') && !u0.searchParams.get('path'))
            throw new Error('online stream');                  // YouTube streams: the browser can't read them, the server can
        const res = await fetch(src);
        if (!res.ok) throw new Error('HTTP ' + res.status);
        if (+(res.headers.get('content-length') || 0) > 80e6) throw new Error('file too long for a waveform');
        const buf = await res.arrayBuffer();
        wfAudioCtx = wfAudioCtx || new (window.AudioContext || window.webkitAudioContext)();
        const audio = await wfAudioCtx.decodeAudioData(buf);
        const n = Math.ceil(audio.duration * WF_BINS_PER_SEC);
        const chL = audio.getChannelData(0), chR = audio.numberOfChannels > 1 ? audio.getChannelData(1) : chL;
        const step = audio.sampleRate / WF_BINS_PER_SEC;
        // per bin: the biggest positive and the biggest negative swing of each channel
        const L = new Float32Array(n), R = new Float32Array(n), Ln = new Float32Array(n), Rn = new Float32Array(n);
        for (let i = 0; i < n; i++) {
            const s0 = Math.floor(i * step), s1 = Math.min(chL.length, Math.floor((i + 1) * step));
            let pL = 0, nL = 0, pR = 0, nR = 0;
            for (let k = s0; k < s1; k += 4) {
                const a = chL[k], b = chR[k];
                if (a > pL) pL = a; else if (-a > nL) nL = -a;
                if (b > pR) pR = b; else if (-b > nR) nR = -b;
            }
            L[i] = pL; Ln[i] = nL; R[i] = pR; Rn[i] = nR;
        }
        wfPeaks = { src, L, R, Ln, Rn, dur: audio.duration };
        wfCache.set(src, wfPeaks);
    } catch (e) {
        // the page can't read it (YouTube stream / too big): ask the server, which decodes it once and keeps it
        try {
            wfPeaks = await wfServerPeaks(src);
            wfCache.set(src, wfPeaks);
        } catch (e2) {
            const tries = ((prev && prev.tries) || 0) + 1;       // the stream link may not be resolved yet: try again
            wfCache.set(src, { src, L: null, R: null, dur: 0, error: e2.message, tries, retryAt: tries < 6 ? Date.now() + 4000 * tries : 0 });
        }
    } finally {
        while (wfCache.size > 4) wfCache.delete(wfCache.keys().next().value);
        if (wfLoadingSrc === src) wfLoadingSrc = '';
    }
}

function startWaterfallAnimation() {
    const canvas = wfCanvas();
    if (!canvas) return;
    const ctx = canvas.getContext('2d');
    const fmt = fmtTime;

    function render() {
        if (!waterfallActive) return;
        const host = wfWin();
        if (canvas.width !== Math.round(canvas.parentElement.clientWidth * (host.devicePixelRatio || 1)) ||
            canvas.height !== Math.round(canvas.parentElement.clientHeight * (host.devicePixelRatio || 1))) initWaterfallCanvas();
        const dpr = host.devicePixelRatio || 1;
        const w = canvas.width, h = canvas.height, cx = w / 2, mid = h / 2;
        const gap = 6 * dpr, laneW = (w - gap * 3) / 2;          // two lanes: left channel | right channel
        const lanes = [gap + laneW / 2, gap * 2 + laneW * 1.5];
        const aud = (typeof getActiveDeckAudio === 'function') ? getActiveDeckAudio() : null;
        const src = aud && aud.currentSrc;
        if (src) loadWaterfallPeaks(src);
        const cur = aud ? aud.currentTime || 0 : 0;
        const dur = aud && isFinite(aud.duration) ? aud.duration : 0;
        if (src) wfLoadLyrics(src, dur);
        const pps = 40 * waterfallZoom * dpr;            // pixels per second of audio
        const lensR = 70 * dpr;                          // magnifier radius around the play head
        const lens = y => 1 + 1.6 * Math.exp(-Math.pow((y - mid) / lensR, 2));

        ctx.fillStyle = '#030305';
        ctx.fillRect(0, 0, w, h);

        // time markers fall with the wave (future at the top, past below the play head)
        ctx.font = `${10 * dpr}px JetBrains Mono, monospace`;
        ctx.textAlign = 'left';
        const tickEvery = waterfallZoom >= 2 ? 5 : (waterfallZoom >= 0.75 ? 10 : 30);
        const tTop = cur + mid / pps, tBot = cur - (h - mid) / pps;
        for (let t = Math.ceil(Math.max(0, tBot) / tickEvery) * tickEvery; t <= tTop; t += tickEvery) {
            if (dur && t > dur) break;
            const y = mid - (t - cur) * pps;
            ctx.strokeStyle = 'rgba(255,255,255,0.07)';
            ctx.lineWidth = 1;
            ctx.beginPath(); ctx.moveTo(0, y); ctx.lineTo(w, y); ctx.stroke();
            ctx.fillStyle = 'rgba(161,161,170,0.7)';
            ctx.fillText(fmt(t), 3 * dpr, y - 2 * dpr);
        }

        // the waveform of each deck: left channel to the left, right to the right, magnified near the play head.
        // Deck A = blue / green, Deck B = orange / pink; during a crossfade the incoming deck fades in.
        const PALETTE = { A: ['56,189,248', '74,222,128'], B: ['244,144,44', '236,72,153'] };
        const decks = [['A', typeof deckAAudio !== 'undefined' ? deckAAudio : null], ['B', typeof deckBAudio !== 'undefined' ? deckBAudio : null]];
        const xf = typeof crossfaderValue === 'number' ? crossfaderValue : 0;
        let drewAny = false;
        decks.forEach(([name, dk]) => {
            if (!dk || !dk.currentSrc) return;
            const mix = name === 'A' ? 1 - xf : xf;
            const isActive = dk === aud;
            if (!isActive && (dk.paused || mix < 0.02)) return;
            loadWaterfallPeaks(dk.currentSrc);                   // no-op when loaded / loading
            const PK = wfCache.get(dk.currentSrc);
            if (!PK || !PK.L) return;
            drewAny = true;
            const t0 = dk.currentTime || 0;
            const [cl, cr] = PALETTE[name];
            const half = laneW / 2 - 2 * dpr;
            const alpha = Math.max(0.15, mix);
            const Ln = PK.Ln || PK.L, Rn = PK.Rn || PK.R;       // older cached peaks have no negative half
            for (let y = 0; y < h; y += Math.max(1, dpr)) {
                const t = t0 + (mid - y) / pps;
                if (t < 0 || t > PK.dur) continue;
                const i = Math.floor(t * WF_BINS_PER_SEC);
                const m = lens(y);
                const k = (y > mid ? 0.35 : 0.55 + 0.4 * (m - 1) / 1.6) * alpha;
                const hh = Math.max(1, dpr);
                [[lanes[0], PK.L[i], Ln[i], cl], [lanes[1], PK.R[i], Rn[i], cr]].forEach(([lc, pos, neg, col]) => {
                    const ap = Math.min(half, pos * half * m), an = Math.min(half, neg * half * m);
                    ctx.fillStyle = `rgba(${col},${k})`;
                    ctx.fillRect(lc, y, ap, hh);                 // positive swing → right of the lane's centre
                    ctx.fillStyle = `rgba(${col},${k * 0.75})`;
                    ctx.fillRect(lc - an, y, an, hh);            // negative swing → left of it
                });
            }
            // this deck's own clock on the play head (incoming deck on the left side)
            if (!isActive) {
                ctx.font = `bold ${10 * dpr}px JetBrains Mono, monospace`;
                const lbl = `${name} ${fmt(t0)}`;
                const tw2 = ctx.measureText(lbl).width + 8 * dpr;
                ctx.fillStyle = `rgba(${cl},${0.5 + 0.5 * mix})`;
                ctx.fillRect(2 * dpr, mid + 2 * dpr, tw2, 13 * dpr);
                ctx.fillStyle = '#000';
                ctx.textAlign = 'left';
                ctx.fillText(lbl, 6 * dpr, mid + 12 * dpr);
            }
        });
        if (!drewAny) {
            const P = wfCache.get(src);
            ctx.fillStyle = 'rgba(161,161,170,0.6)';
            ctx.textAlign = 'center';
            ctx.fillText(src ? (P && P.error && !P.retryAt ? 'no waveform for this stream' : 'reading waveform…') : 'nothing playing', cx, mid - lensR - 12 * dpr);
        }

        // lyrics fall with the wave (timed lines only; a line is sung at time − offset, the teleprompter's convention); the line being sung is on the play head, in orange
        if (wfLyricsOn && wfLyrics.lines.length) {
            const L = wfLyrics.lines, off = wfLyrics.offset;
            let now = -1;
            for (let i = 0; i < L.length; i++) { if (L[i].time - off <= cur) now = i; else break; }
            ctx.textAlign = 'center';
            const maxW = w - 10 * dpr;
            const wrap = (txt, font) => {                          // up to 2 lines that fit the panel
                ctx.font = font;
                const words = txt.split(/\s+/), out = [''];
                words.forEach(wd => {
                    const t = out[out.length - 1] ? out[out.length - 1] + ' ' + wd : wd;
                    if (ctx.measureText(t).width <= maxW || !out[out.length - 1]) out[out.length - 1] = t;
                    else if (out.length < 2) out.push(wd);
                    else out[1] = out[1].replace(/…?$/, '…');
                });
                return out;
            };
            for (let i = 0; i < L.length; i++) {
                const isNow = i === now;
                const y = isNow ? mid + 24 * dpr : mid - (L[i].time - off - cur) * pps;
                if (y < -20 * dpr || y > h + 20 * dpr) continue;
                if (!isNow && y > mid - 18 * dpr && y < mid + 46 * dpr) continue;   // keep the play head clear for the sung line
                const size = isNow ? 12 : 10;
                const font = `${isNow ? 'bold ' : ''}${size * dpr}px Inter, sans-serif`;
                const rows = wrap(L[i].text, font);
                rows.forEach((row, r) => {
                    const yy = y + (r - (rows.length - 1) / 2) * (size + 2) * dpr;
                    const tw = ctx.measureText(row).width + 8 * dpr;
                    ctx.fillStyle = isNow ? 'rgba(0,0,0,0.78)' : 'rgba(0,0,0,0.55)';
                    ctx.fillRect(cx - tw / 2, yy - size * dpr, tw, (size + 4) * dpr);
                    ctx.fillStyle = isNow ? 'rgb(244,144,44)' : (y < mid ? 'rgba(248,250,252,0.85)' : 'rgba(161,161,170,0.55)');
                    ctx.fillText(row, cx, yy);
                });
            }
        }

        // each lane's zero line, and the divider between the two waves
        ctx.lineWidth = 1;
        ctx.strokeStyle = 'rgba(255,255,255,0.10)';
        lanes.forEach(lc => { ctx.beginPath(); ctx.moveTo(lc, 0); ctx.lineTo(lc, h); ctx.stroke(); });
        ctx.strokeStyle = 'rgba(244,144,44,0.18)';
        ctx.beginPath(); ctx.moveTo(cx, 0); ctx.lineTo(cx, h); ctx.stroke();

        // the play head: a magnifying glass in the middle, with the deck letter and a running clock
        lanes.forEach(lc => {                                    // one magnifying glass per wave
            const rx = Math.min(laneW / 2 - 1 * dpr, lensR);
            const g = ctx.createRadialGradient(lc, mid, lensR * 0.15, lc, mid, rx);
            g.addColorStop(0, 'rgba(244,144,44,0.12)');
            g.addColorStop(1, 'rgba(244,144,44,0)');
            ctx.fillStyle = g;
            ctx.fillRect(lc - rx, mid - lensR, rx * 2, lensR * 2);
            ctx.strokeStyle = 'rgba(244,144,44,0.55)';
            ctx.lineWidth = 2 * dpr;
            ctx.beginPath(); ctx.ellipse(lc, mid, rx, lensR * 0.62, 0, 0, Math.PI * 2); ctx.stroke();
        });
        ctx.strokeStyle = 'rgb(244,144,44)';
        ctx.lineWidth = 2 * dpr;
        ctx.shadowColor = 'rgb(244,144,44)'; ctx.shadowBlur = 8 * dpr;
        ctx.beginPath(); ctx.moveTo(0, mid); ctx.lineTo(w, mid); ctx.stroke();
        ctx.shadowBlur = 0;
        const deck = (typeof activeDeck !== 'undefined' ? activeDeck : 'A');
        const label = `${deck}  ${fmt(cur)}${dur ? ' / ' + fmt(dur) : ''}`;
        ctx.font = `bold ${10 * dpr}px JetBrains Mono, monospace`;
        const tw = ctx.measureText(label).width + 8 * dpr;
        ctx.fillStyle = deck === 'B' ? 'rgb(236,72,153)' : 'rgb(56,189,248)';
        ctx.fillRect(w - tw - 2 * dpr, mid - 14 * dpr, tw, 13 * dpr);
        ctx.fillStyle = '#000';
        ctx.textAlign = 'left';
        ctx.fillText(label, w - tw + 2 * dpr, mid - 4 * dpr);

        waterfallAnimId = wfWin().requestAnimationFrame(render);   // the pop-out keeps animating when this tab is hidden
    }
    if (waterfallAnimId) wfWin().cancelAnimationFrame(waterfallAnimId);
    waterfallAnimId = wfWin().requestAnimationFrame(render);
}

// (kept for callers) the play head is drawn on the canvas now, always in the middle
function updateWaterfallPlayhead(cur, dur) {}

// Click above the play head to jump forward, below to jump back (by the distance on the falling timeline)
function onWaterfallClick(e) {
    const aud = getActiveDeckAudio();
    if (!aud || !aud.duration) return;
    const rect = e.currentTarget.getBoundingClientRect();
    const dy = (rect.height / 2) - (e.clientY - rect.top);
    const t = Math.max(0, Math.min(aud.duration - 0.5, aud.currentTime + dy / (40 * waterfallZoom)));
    aud.currentTime = t;
    showToast(`Waterfall jump ⏱ ${formatAudioTime(t)}`);
}

// Auto-initialize audio player when page is loaded
window.addEventListener('DOMContentLoaded', () => {
    initFooterAudioPlayer();
});

// Keep page content clear of the fixed footer
(function () {
    const ft = document.getElementById('siteFooter');
    if (!ft) return;
    const pad = () => { document.body.style.paddingBottom = (ft.offsetHeight + 10) + 'px'; };
    pad();
    if (window.ResizeObserver) new ResizeObserver(pad).observe(ft); else window.addEventListener('resize', pad);
})();

// ---- Record Collection tab ----
let recordsSearchTimeout = null;
let recordsAll = [];        // every record on every shelf (unfiltered)
let recordsItems = [];      // records matching the current search/filters
let recordsData = null;     // last /api/records response (shelf health etc.)
let recordsView = 'shelves';
let recordsFocusFolder = null;
try { recordsView = localStorage.getItem('recordsView') || 'shelves'; } catch (e) {}
