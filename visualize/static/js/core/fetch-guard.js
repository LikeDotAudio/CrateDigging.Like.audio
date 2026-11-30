/* Collapse identical in-flight GET /api/ requests into one. Pollers (counts, status, discoveries)
   otherwise stack up behind slow responses and use every one of the browser's 6 connections to
   this host, which leaves the audio stream and table loads queued forever. */
(function () {
    // read-only copy (library.like.audio): anything that would change something answers "read-only" right away
    if (window.CRATE_READONLY) {
        const real = window.fetch.bind(window);
        let told = 0;
        window.fetch = function (input, init) {
            const m = ((init && init.method) || (input && input.method) || 'GET').toUpperCase();
            if (m !== 'GET' && m !== 'HEAD') {
                const url = String((input && input.url) || input || '');
                const why = /\/api\/(crates|likes|youtube|online_playlists|ytmusic|playlist)/.test(url)
                    ? "🔒 Can't be done remotely — syncing with YouTube needs the owner's YouTube sign-in, so it only runs on the home computer"
                    : /\/api\/(download|cart|sync|library_sync|drive|audio)/.test(url)
                    ? "🔒 Can't be done remotely — downloads, Drive and file moves only run on the home computer"
                    : "🔒 Can't be done remotely — this is the read-only library; changes are made in CrateDigging at home";
                if (Date.now() - told > 4000 && window.toast) { told = Date.now(); toast(why, { type: 'info' }); }
                return Promise.resolve(new Response(JSON.stringify({ error: 'read-only', read_only: true }), { status: 403, headers: { 'Content-Type': 'application/json' } }));
            }
            return real(input, init);
        };
    }
    const inflight = new Map();
    const GET_TIMEOUT_MS = 20000;
    function timeoutSignal(ms) {
        if (window.AbortSignal && AbortSignal.timeout) return AbortSignal.timeout(ms);
        const c = new AbortController();
        setTimeout(() => c.abort(), ms);
        return c.signal;
    }
    const _fetch = window.fetch.bind(window);
    // Show a small "reconnecting" notice while the server is down (e.g. restarting) instead of failing silently
    let offline = false, note = null;
    function setOffline(v) {
        if (v === offline) return;
        offline = v;
        if (!note && document.body) {
            note = document.createElement('div');
            note.id = 'serverOfflineNote';
            note.style.cssText = 'position:fixed;top:8px;left:50%;transform:translateX(-50%);z-index:5000;background:#7f1d1d;color:#fff;' +
                'border:1px solid #ef4444;border-radius:999px;padding:0.3rem 0.9rem;font:600 0.78rem Inter,sans-serif;display:none;';
            note.textContent = '⚠ Reconnecting to the server…';
            document.body.appendChild(note);
        }
        if (note) note.style.display = v ? 'block' : 'none';
    }
    const watch = p => p.then(r => { setOffline(false); return r; }, e => { if (e && e.name === 'TypeError') setOffline(true); throw e; });

    window.fetch = function (input, init) {
        const method = ((init && init.method) || (input && input.method) || 'GET').toUpperCase();
        const url = typeof input === 'string' ? input : (input && input.url) || String(input);
        if (method !== 'GET' || url.indexOf('/api/') === -1 || (init && init.signal)) return watch(_fetch(input, init));
        let p = inflight.get(url);
        if (!p) {
            // F-08: a GET that hangs (slow endpoint, server restarting) gives up after 20 s instead of holding one of
            // the browser's 6 connections forever. Callers that pass their own signal manage their own lifetime.
            const timed = Object.assign({}, init, { signal: timeoutSignal(GET_TIMEOUT_MS) });
            p = watch(_fetch(input, timed));
            inflight.set(url, p);
            p.then(() => inflight.delete(url), () => inflight.delete(url));
        }
        return p.then(r => r.clone());
    };
})();
