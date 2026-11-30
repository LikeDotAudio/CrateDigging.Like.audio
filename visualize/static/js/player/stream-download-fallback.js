/* If a remote stream is broken (expired / blocked / junk), ask the server to download the song and play that. */
(function () {
    function hook(id) {
        const a = document.getElementById(id);
        if (!a) return;
        const retry = () => {
            const src = a.src || '';
            if (!src.includes('/api/audio/stream') || /[?&]download=1/.test(src)) return;
            const u = new URL(src, location.href);
            if (u.searchParams.get('path') && !u.searchParams.get('title')) return;
            u.searchParams.set('download', '1');
            const title = u.searchParams.get('title') || 'this song';
            if (typeof showToast === 'function') showToast(`⬇️ Online copy not playable — downloading "${title}"…`);
            a.src = u.pathname + u.search;
            a.play().catch(() => {});
        };
        a.addEventListener('error', retry);
        // Junk check: a "song" under 45 s from an online search is a preview/short, not the track
        a.addEventListener('loadedmetadata', () => {
            const src = a.src || '';
            if (!src.includes('/api/audio/stream') || /[?&](path|download)=/.test(src)) return;
            if (isFinite(a.duration) && a.duration > 0 && a.duration < 45) retry();
        });
    }
    document.addEventListener('DOMContentLoaded', () => ['deckAAudio', 'deckBAudio'].forEach(hook));
})();
