/* App.status — one status feed for the whole page (F-04 / F-06).

   App.status.on(key, fn)   fn(value, all) whenever that section changes (and once at once if it is already known)
   App.status.get(key)      last value (undefined before the first answer)
   App.status.refresh()     poll now (after a Start / Stop button)
   App.status.wantLogs(on)  include the crawler / worker log tails (console panel open)

   Keys: live {crawler, worker, downloader, artwork}, covers, augmenter, cart, counts, summary, crates,
         discoveries {total, last_id}, queue (pipeline summary), logs {crawler_log, worker_log}.

   Source: GET /api/status every 5 s (ETag; backs off to 15 s while nothing changes, pauses when the page is
   hidden). If the server doesn't have /api/status yet (404), it falls back to the old endpoints at gentler rates
   and feeds the same keys, so listeners never care which one answered. */
(function () {
    const App = window.App = window.App || {};
    const data = {};
    const sigs = {};
    const listeners = {};
    let logs = false;
    let mode = 'status';                  // 'status' | 'legacy'
    const domReady = document.readyState === 'loading'
        ? new Promise(ok => document.addEventListener('DOMContentLoaded', ok, { once: true })) : Promise.resolve();

    function emit(key, val) {
        if (val === undefined || val === null) return false;
        const sig = JSON.stringify(val);
        if (sigs[key] === sig) return false;
        sigs[key] = sig;
        data[key] = val;
        (listeners[key] || []).forEach(fn => { try { fn(val, data); } catch (e) { console.error('status listener', key, e); } });
        return true;
    }

    function on(key, fn) {
        (listeners[key] = listeners[key] || []).push(fn);
        if (data[key] !== undefined) { try { fn(data[key], data); } catch (e) { console.error(e); } }
    }

    async function pollStatus() {
        let r;
        try { r = await fetch('/api/status' + (logs ? '?logs=1' : ''), { cache: 'no-cache' }); } catch (e) { return 'error'; }
        if (r.status === 404) { startLegacy(); return; }
        if (!r.ok) return 'error';
        const d = await r.json();
        await domReady;                   // listeners write into the sidebar, which must exist first
        let changed = false;
        Object.keys(d).forEach(k => { if (emit(k, d[k])) changed = true; });
        return changed ? 'changed' : 'unchanged';
    }

    // ---- fallback: the server predates /api/status
    const j = async url => { const r = await fetch(url); if (!r.ok) throw new Error(r.status); return r.json(); };
    function legacy(name, ms, url, map) {
        App.poll.every(ms, async () => {
            try { const v = map(await j(typeof url === 'function' ? url() : url)); await domReady; return emit(name, v) ? 'changed' : 'unchanged'; }
            catch (e) { return 'error'; }
        }, { name: 'status:' + name, immediate: true, maxMs: Math.max(ms * 3, 30000) });
    }
    function startLegacy() {
        if (mode === 'legacy') return;
        mode = 'legacy';
        App.poll.stop('status');
        legacy('live', 6000, () => '/api/live_activity', d => {
            const { crawler_log, worker_log, ...rest } = d;
            if (logs) emit('logs', { crawler_log, worker_log });
            return rest;
        });
        legacy('covers', 15000, '/api/covers/status', d => d);
        legacy('augmenter', 15000, '/api/records/augmentation_status', d => d && d.state);
        legacy('summary', 30000, '/api/summary', d => d);
        legacy('counts', 30000, '/api/library/counts', d => (d && Object.keys(d).length ? d : null));
        legacy('cart', 15000, '/api/download_cart?limit=1', d => { const { items, ...rest } = d; return rest; });
        legacy('queue', 30000, '/api/queue', d => d.summary);
        legacy('discoveries', 60000, '/api/discoveries?limit=1', d => ({ total: d.total_found || 0, last_id: ((d.items || [])[0] || {}).id || 0 }));
    }

    function refresh() {
        if (mode === 'status') App.poll.kick('status');
        else ['live', 'covers', 'augmenter', 'cart'].forEach(k => App.poll.kick('status:' + k));
    }

    // sidebar badges that have no panel file of their own
    on('queue', q => { const el = document.getElementById('countQueue'); if (el && q) el.textContent = (q.pending || 0).toLocaleString(); });
    on('crates', c => { const el = document.getElementById('countPlaylistSyncBadge'); if (el && c && c.total) el.textContent = `${c.on_youtube}/${c.total}`; });

    App.status = {
        on, get: k => data[k], refresh,
        wantLogs(v) { const was = logs; logs = !!v; if (logs && !was) refresh(); },
        get mode() { return mode; },
    };

    App.poll.every(5000, pollStatus, { name: 'status', immediate: true, maxMs: 15000 });
})();
