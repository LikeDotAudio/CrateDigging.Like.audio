// Resume after a page refresh: remember the playing song, its position and the upcoming queue,
// and pick up from the same spot when the page loads again.
(function () {
    const KEY = 'playerResume';
    const MAX_QUEUE = 200;   // the library can queue 90k rows; keep the next 200 around the song

    function save() {
        try {
            if (typeof getActiveDeckAudio !== 'function' || !deckAAudio) return;
            const aud = getActiveDeckAudio();
            if (!aud || !aud.src || !playbackQueue || !playbackQueue.length) return;
            const tr = playbackQueue[queueIndex];
            if (!tr || !tr.stream_url) return;
            const q = playbackQueue.slice(queueIndex, queueIndex + MAX_QUEUE);
            localStorage.setItem(KEY, JSON.stringify({
                queue: q, time: aud.currentTime || 0, playing: !aud.paused, savedAt: Date.now()
            }));
        } catch (e) {}
    }

    function restore() {
        let st = null;
        try { st = JSON.parse(localStorage.getItem(KEY) || 'null'); } catch (e) {}
        if (!st || !st.queue || !st.queue.length) return;
        if (Date.now() - (st.savedAt || 0) > 12 * 3600 * 1000) return;   // stale after 12 h
        if (typeof startPlaybackQueue !== 'function') return;

        startPlaybackQueue(st.queue, 0);
        const aud = getActiveDeckAudio();
        const seekTo = Math.max(0, (st.time || 0) - 1);
        const applySeek = () => { try { if (seekTo && isFinite(aud.duration) && seekTo < aud.duration) aud.currentTime = seekTo; } catch (e) {} };
        if (aud.readyState >= 1) applySeek(); else aud.addEventListener('loadedmetadata', applySeek, { once: true });

        if (!st.playing) {
            // it was paused: load it at the same spot but don't start
            aud.addEventListener('playing', () => aud.pause(), { once: true });
            return;
        }
        // Browsers may block autoplay after a reload: resume on the first click / key press
        setTimeout(() => {
            if (!aud.paused) return;
            if (typeof showToast === 'function') showToast(`▶ Click anywhere to resume "${st.queue[0].title}" at ${Math.floor(seekTo / 60)}:${String(Math.floor(seekTo % 60)).padStart(2, '0')}`);
            const go = () => { aud.play().catch(() => {}); document.removeEventListener('pointerdown', go, true); document.removeEventListener('keydown', go, true); };
            document.addEventListener('pointerdown', go, true);
            document.addEventListener('keydown', go, true);
        }, 1500);
    }

    document.addEventListener('DOMContentLoaded', () => {
        setTimeout(restore, 300);
        App.poll.every(2000, save, { name: 'resume-save', whenHidden: true });   // localStorage only, keeps running in background tabs
    });
    window.addEventListener('beforeunload', save);
    window.addEventListener('pagehide', save);
})();

// Keep --player-h equal to the docked player's real height so the page content ends right above it
(function () {
    function sync() {
        const ft = document.getElementById('siteFooter');
        if (ft) document.documentElement.style.setProperty('--player-h', ft.offsetHeight + 'px');
        document.body.style.paddingBottom = '0px';
    }
    document.addEventListener('DOMContentLoaded', () => {
        sync();
        const ft = document.getElementById('siteFooter');
        if (ft && window.ResizeObserver) new ResizeObserver(sync).observe(ft);
        const t = document.getElementById('fPlayerTitle');
        if (t && !t.textContent.trim()) t.textContent = 'Nothing playing';
    });
    window.addEventListener('resize', sync);
})();
