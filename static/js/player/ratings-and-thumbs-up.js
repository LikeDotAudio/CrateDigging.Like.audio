// ==============================================================================
// Thumbs Up / Down Ratings & Thumbs Up Bin
// ==============================================================================
// Thumbs-down: cut the song immediately (no crossfade) and start the next one in the queue
function skipDislikedTrack() {
    if (typeof getActiveDeckAudio !== 'function') return;
    const aud = getActiveDeckAudio();
    if (aud) aud.pause();
    if (!playbackQueue || !playbackQueue.length) return;
    let next = queueIndex + 1;
    if (typeof isShuffle !== 'undefined' && isShuffle && playbackQueue.length > 1) {
        do { next = Math.floor(Math.random() * playbackQueue.length); } while (next === queueIndex);
    } else if (next >= playbackQueue.length) {
        if (typeof repeatMode !== 'undefined' && repeatMode === 'all') next = 0;
        else { showToast('👎 Disliked — that was the last song in the queue'); return; }
    }
    startPlaybackQueue(playbackQueue, next);
}

async function rateCurrentTrack(val) {
    if (!currentActiveTrack || !currentActiveTrack.title) return;
    const isSame = (currentActiveTrack.rating === val);
    const targetRating = isSame ? 0 : val;
    currentActiveTrack.rating = targetRating;
    const rated = { ...currentActiveTrack };        // the song being rated (the skip below changes the current track)

    updatePlayerRatingIcons();
    if (targetRating === -1) skipDislikedTrack();   // disliked: stop it now and go to the next song

    try {
        const res = await fetch('/api/player/rate', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                artist: rated.artist,
                title: rated.title,
                rating: targetRating,
                cover_url: rated.cover_url,
                stream_url: rated.stream_url
            })
        });
        const data = await res.json();
        if (data.success) {
            showToast(targetRating === 1 ? '👍 Added to Thumbs Up Bin' : (targetRating === -1 ? '👎 Disliked Track' : 'Rating Cleared'));
            loadThumbsUpBinCount();
            if (currentTab === 'thumbs_up_bin') loadThumbsUpBin();
        }
    } catch (err) {
        console.error('Error rating track:', err);
    }
}

function updatePlayerRatingIcons() {
    const upBtn = document.getElementById('fPlayerThumbUp');
    const downBtn = document.getElementById('fPlayerThumbDown');
    const r = currentActiveTrack.rating || 0;
    // thumbs are emoji (colour doesn't apply): grey them out unless that rating is set
    const paint = (btn, on, lit) => {
        if (!btn) return;
        btn.style.filter = on ? lit : 'grayscale(1) brightness(0.75)';
        btn.style.opacity = on ? '1' : '0.45';
        btn.style.transform = on ? 'scale(1.2)' : 'scale(1.0)';
    };
    paint(upBtn, r === 1, 'drop-shadow(0 0 5px #facc15) saturate(1.4)');                            // liked: yellow
    paint(downBtn, r === -1, 'sepia(1) saturate(6) hue-rotate(-45deg) drop-shadow(0 0 5px #ef4444)'); // disliked: red
}

async function loadThumbsUpBinCount() {
    try {
        const res = await fetch('/api/crates/thumbs_up');
        const data = await res.json();
        const countBadge = document.getElementById('countThumbsUpBadge');
        if (countBadge) countBadge.textContent = (data.total || 0).toLocaleString();
        const hBadge = document.getElementById('thumbsUpHeaderBadge');
        if (hBadge) hBadge.textContent = `${(data.total || 0).toLocaleString()} Upvoted`;
    } catch (e) {}
}

async function loadThumbsUpBin() {
    const tbody = document.getElementById('thumbsUpTableBody');
    if (tbody) tbody.innerHTML = `<tr><td colspan="5" style="text-align: center; color: var(--text-muted); padding: 2rem;">Loading Thumbs Up Bin...</td></tr>`;

    try {
        const res = await fetch('/api/crates/thumbs_up');
        const data = await res.json();
        window.thumbsUpTracks = data.tracks || [];

        if (!tbody) return;
        if (!window.thumbsUpTracks || window.thumbsUpTracks.length === 0) {
            tbody.innerHTML = `<tr><td colspan="5" style="text-align: center; color: var(--text-muted); padding: 2rem;">No thumbs-up tracks yet. Click 👍 on any playing track to add it to this crate!</td></tr>`;
            return;
        }

        tbody.innerHTML = window.thumbsUpTracks.map((t, idx) => `
            <tr>
                <td>
                    <img src="${t.cover_url}" style="width: 38px; height: 38px; border-radius: 4px; object-fit: cover; background: #0c0d12; border: 1px solid rgba(244,144,44,0.3);" loading="lazy" alt="Cover" onerror="this.src='/api/cover?path='">
                </td>
                <td>
                    <a class="pill-link" style="color: #f8fafc; font-weight: 700; cursor: pointer;" title="Song card (▶ Play plays it)" data-i="${idx}"
                       onclick="const t = window.thumbsUpTracks[+this.dataset.i]; openSongCard({ title: t.title, artist: t.artist, album: t.album || '', cover_url: t.cover_url, stream_url: t.stream_url || '' })">${escapeHtml(t.title)}</a>
                </td>
                <td style="color: #38bdf8; font-weight: 500;">
                    <a class="pill-link" style="color: inherit; cursor: pointer;" data-a="${escapeHtml(t.artist || '')}" onclick="openArtistCard(this.dataset.a)" title="Artist card">${escapeHtml(t.artist)}</a> <span class="like-state" data-k="${escapeHtml((t.artist || '').trim().toLowerCase() + '|' + (t.title || '').trim().toLowerCase())}"></span>
                </td>
                <td style="font-family: var(--font-mono); font-size: 0.75rem; color: var(--text-muted);">
                    ${escapeHtml((t.rated_at || '').substring(0, 10))}
                </td>
                <td style="text-align: right;">
                    <div style="display: flex; gap: 0.35rem; justify-content: flex-end; align-items: center;">
                        <button class="btn btn-primary btn-sm" ${callAttrs('playThumbsUpTrack', [idx])} style="background: rgb(244, 144, 44); color: #000; font-weight: 700; border: none;">▶ Play</button>
                        <button class="btn btn-secondary btn-sm" ${callAttrs('breakoutTrackToLyrics', [t.title || '', t.artist || '', ''])}>🎙️</button>
                        <button class="btn btn-secondary btn-sm" ${callAttrs('removeThumbsUpTrack', [t.artist || '', t.title || ''])} title="Remove rating" style="color: #f87171;">✕</button>
                    </div>
                </td>
            </tr>
        `).join('');
        refreshLikeStates();
    } catch (err) {
        if (tbody) tbody.innerHTML = `<tr><td colspan="5" style="text-align: center; color: var(--accent-red); padding: 2rem;">Failed to load Thumbs Up Bin.</td></tr>`;
    }
}

// ❤ Liked Music: which bin songs are liked on YouTube Music (functions/online/likes_sync.py)
async function refreshLikeStates() {
    const d = await fetch('/api/likes/status').then(r => r.json()).catch(() => null);
    if (!d) return;
    const m = {};
    (d.liked || []).forEach(x => { m[(x.artist || '').trim().toLowerCase() + '|' + (x.title || '').trim().toLowerCase()] = x; });
    document.querySelectorAll('.like-state').forEach(el => {
        const x = m[el.dataset.k];
        el.innerHTML = x ? (x.status === 'liked' ? '<span title="Liked on YouTube Music" style="color:#f87171;">❤</span>'
                                                 : `<span title="${escapeHtml(x.error || 'not liked yet')}" style="color:#fbbf24;">⚠</span>`)
                         : '<span title="Not liked on YouTube Music yet" style="opacity:.4;">⏳</span>';
    });
    const st = d.status || {}, el = document.getElementById('likesSyncStatus');
    if (el) el.textContent = st.current || st.waiting ? `liking ${st.current || ''} · ${st.waiting} waiting` : '';
    clearTimeout(window._likesPoll);
    if (st.current || st.waiting) window._likesPoll = setTimeout(refreshLikeStates, 3000);
}

async function syncLikedMusic() {
    const d = await fetch('/api/likes/sync', { method: 'POST' }).then(r => r.json()).catch(() => null);
    toast(d ? (d.queued ? `❤ Liking ${d.queued} songs on YouTube Music, one at a time` : 'Every song in the bin is already liked') : 'Could not start the sync', { type: d ? 'success' : 'error' });
    refreshLikeStates();
}

function playThumbsUpTrack(index) {
    if (!window.thumbsUpTracks || !window.thumbsUpTracks[index]) return;
    startPlaybackQueue(window.thumbsUpTracks, index);
}

function playEntireThumbsUpBin() {
    if (!window.thumbsUpTracks || window.thumbsUpTracks.length === 0) return toast('Thumbs Up Bin is empty.', { type: 'warn' });
    startPlaybackQueue(window.thumbsUpTracks, 0);
}

function shuffleThumbsUpBin() {
    if (!window.thumbsUpTracks || window.thumbsUpTracks.length === 0) return toast('Thumbs Up Bin is empty.', { type: 'warn' });
    setShuffle(true);
    const randIdx = Math.floor(Math.random() * window.thumbsUpTracks.length);
    startPlaybackQueue(window.thumbsUpTracks, randIdx);
}

async function removeThumbsUpTrack(artist, title) {
    try {
        await fetch('/api/player/rate', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ artist, title, rating: 0 })
        });
        loadThumbsUpBin();
        loadThumbsUpBinCount();
        showToast('Removed from Thumbs Up Bin');
    } catch (e) {}
}
