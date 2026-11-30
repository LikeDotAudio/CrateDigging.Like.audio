// ==============================================================================
// Play Count & History Telemetry
// ==============================================================================
// ⏭ skips: every <audio> reports where it is; when a new song starts, the one before it counts as skipped if it was
// replaced before halfway (or within 30 s when its length is unknown). A song that played to its end never is.
const _np = { tr: null, pos: 0, dur: 0, ended: false, src: '' };
(function watchDecks() {
    const hook = a => {
        if (a.dataset.skipWatch) return; a.dataset.skipWatch = '1';
        a.addEventListener('timeupdate', () => { if (_np.tr && a.src && a.src === _np.src && !a.paused) { _np.pos = a.currentTime; _np.dur = a.duration || 0; } });
        a.addEventListener('ended', () => { if (a.src === _np.src) _np.ended = true; });
    };
    const scan = () => document.querySelectorAll('audio').forEach(hook);
    scan(); setInterval(scan, 5000);
})();
function _skipCheck(next) {
    const p = _np.tr;
    if (!p || _np.ended || (next && p.title === next.title && (p.artist || '') === (next.artist || ''))) return;
    const half = _np.dur && isFinite(_np.dur) ? _np.pos < _np.dur * 0.5 : _np.pos < 30;
    if (!half) return;
    fetch('/api/player/skip', { method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ artist: p.artist || '', title: p.title, position: Math.round(_np.pos), duration: Math.round(_np.dur || 0) }) }).catch(() => {});
}

async function recordSongPlayTelemetry(tr, deck) {
    if (!tr || !tr.title || tr.title === 'No track loaded') return;
    _skipCheck(tr);
    _np.tr = tr; _np.pos = 0; _np.dur = 0; _np.ended = false;
    setTimeout(() => {                                        // this song's own deck (during a crossfade both decks play)
        const auds = [...document.querySelectorAll('audio')].filter(x => x.src);
        const a = auds.find(x => tr.stream_url && (window.sameAudioSrc ? sameAudioSrc(x.src, tr.stream_url) : x.src.endsWith(tr.stream_url))) || auds.find(x => !x.paused);
        if (a) _np.src = a.src;
    }, 800);
    try {
        // Increment persistent counter
        fetch('/api/player/play_count', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ artist: tr.artist || 'Unknown Artist', title: tr.title })
        }).then(r => r.json()).then(data => {
            const badge = document.getElementById('fPlayerSongCountBadge');
            if (badge && data.play_count) badge.textContent = `Plays: ${data.play_count}${data.skip_count ? ` · ⏭ ${data.skip_count}` : ''}`;
        }).catch(() => {});

        // Record history
        fetch('/api/player/history', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                title: tr.title,
                artist: tr.artist || '',
                album: tr.album || '',
                cover_url: tr.cover_url || '',
                stream_url: tr.stream_url || '',
                duration_seconds: 0,
                deck: deck
            })
        }).catch(() => {});
    } catch (e) {}
}

async function fetchSongPlayCount(artist, title) {
    if (!title || title === 'No track loaded') return;
    const badge = document.getElementById('fPlayerSongCountBadge');
    if (!badge) return;
    badge.textContent = 'Plays: ...';
    try {
        const res = await fetch('/api/player/play_count', {          // peek: read the counts, don't add a play
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ artist: artist || '', title: title, peek: true })
        });
        const d = await res.json();
        badge.textContent = `Plays: ${d.play_count || 0}${d.skip_count ? ` · ⏭ ${d.skip_count}` : ''}`;
    } catch (e) {
        badge.textContent = 'Plays: 1';
    }
}

function toggleHistoryModal() {
    const m = document.getElementById('playbackHistoryModal');
    if (!m) return;
    if (m.style.display === 'flex') {
        m.style.display = 'none';
    } else {
        m.style.display = 'flex';
        loadPlaybackHistory();
    }
}

async function loadPlaybackHistory() {
    const tbody = document.getElementById('historyTableBody');
    if (tbody) tbody.innerHTML = `<tr><td colspan="6" style="text-align: center; color: var(--text-muted); padding: 2rem;">Loading history...</td></tr>`;

    try {
        const res = await fetch('/api/player/history');
        const data = await res.json();
        window.historyTracks = data.history || [];

        if (!tbody) return;
        if (!window.historyTracks || window.historyTracks.length === 0) {
            tbody.innerHTML = `<tr><td colspan="6" style="text-align: center; color: var(--text-muted); padding: 2rem;">No history yet. Played songs will appear here.</td></tr>`;
            return;
        }

        tbody.innerHTML = window.historyTracks.map((h, idx) => `
            <tr>
                <td>
                    <img src="${h.cover_url || `/api/cover?artist=${encodeURIComponent(h.artist)}&album=`}" style="width: 36px; height: 36px; border-radius: 4px; object-fit: cover; background: #0c0d12; border: 1px solid rgba(255,255,255,0.08);" loading="lazy" alt="Cover" onerror="this.src='/api/cover?path='">
                </td>
                <td><strong style="color: #f8fafc;">${escapeHtml(h.title)}</strong></td>
                <td style="color: #38bdf8;">${escapeHtml(h.artist)}</td>
                <td>
                    <span class="status-tag" style="font-family: var(--font-mono); font-size: 0.68rem; background: ${(h.deck === 'A') ? 'rgba(244,144,44,0.2)' : 'rgba(56,189,248,0.2)'}; color: ${(h.deck === 'A') ? 'rgb(244,144,44)' : '#38bdf8'};">
                        DECK ${escapeHtml(h.deck || 'A')}
                    </span>
                </td>
                <td style="font-family: var(--font-mono); font-size: 0.75rem; color: var(--text-muted);">
                    ${escapeHtml((h.played_at || '').substring(0, 19).replace('T', ' '))}
                </td>
                <td style="text-align: right;">
                    <button class="btn btn-primary btn-sm" onclick="replayHistoryItem(${idx})" style="background: rgb(244, 144, 44); color: #000; font-weight: 700; border: none;">▶ Replay</button>
                </td>
            </tr>
        `).join('');
    } catch (err) {
        if (tbody) tbody.innerHTML = `<tr><td colspan="6" style="text-align: center; color: var(--accent-red); padding: 2rem;">Error loading history.</td></tr>`;
    }
}

function replayHistoryItem(idx) {
    if (!window.historyTracks || !window.historyTracks[idx]) return;
    const h = window.historyTracks[idx];
    playAudioTrack(h.stream_url, h.title, h.artist, h.cover_url);
    toggleHistoryModal();
}
