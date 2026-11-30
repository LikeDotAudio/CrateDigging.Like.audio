/* ⟳ Sync all — runs every update job (export_sync/sync_all.py). Progress comes from App.status ('sync_all'). */
(function () {
    function render(st) {
        const btn = document.getElementById('syncAllBtn'), out = document.getElementById('syncAllStatus');
        if (!btn || !out || !st) return;
        btn.disabled = !!st.running;
        btn.textContent = st.running ? `⟳ Syncing ${st.done}/${st.total}…` : '⟳ Sync all';
        const bad = (st.results || []).filter(r => !r.ok);
        if (st.running) out.textContent = st.step || '';
        else if (st.finished_at) out.innerHTML = `last run ${new Date(st.finished_at * 1000).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}` +
            (bad.length ? ` · <span style="color:#f87171" title="${bad.map(r => (r.step + ': ' + (r.message || r.code)).replace(/"/g, '&quot;')).join('\n')}">${bad.length} failed</span>` : ' · all ok');
    }
    window.syncAll = async function () {
        try {
            const r = await fetch('/api/sync_all', { method: 'POST' });
            const j = await r.json();
            render(j.status);
            if (window.toast) toast(j.started ? 'Sync all started' : 'Sync all is already running', { type: j.started ? 'success' : 'info' });
            if (window.App && App.status) App.status.refresh();
        } catch (e) { if (window.toast) toast('Sync all failed to start: ' + e, { type: 'error' }); }
    };
    document.addEventListener('DOMContentLoaded', () => { if (window.App && App.status) App.status.on('sync_all', render); });
})();
