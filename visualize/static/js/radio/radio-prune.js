// 🧹 Radio prune: every 4 weeks the app proposes removing the live stations' plays older than 4 weeks — each song's play
// counter already holds them. Nothing is removed until a person presses Approve.
(function () {
    const box = () => document.getElementById('radioPrune');
    async function load() {
        const el = box(); if (!el || window.CRATE_SNAPSHOT) return;
        let d; try { d = await (await fetch('/api/radio/prune')).json(); } catch (e) { return; }
        const p = d.pending, c = d.counters || {};
        if (!p) { el.hidden = true; return; }
        el.hidden = false;
        el.innerHTML = `<div class="rp-t">🧹 Prune ready — waiting for your OK</div>
            <div class="rp-d">Remove <b>${Number(p.plays).toLocaleString()}</b> plays older than ${d.keep_days} days (before <b>${p.cutoff}</b>) from ${p.stations} stations' play logs.
            Every song keeps its play counter (${Number(c.songs).toLocaleString()} songs · ${Number(c.plays).toLocaleString()} plays counted) — only the dated rows go. CBC Music shows are kept.
            ${p.note ? `<br><span style="color:#f87171">${p.note}</span>` : ''}</div>
            <div class="rp-b"><button class="btn btn-sm rp-ok">✓ Approve & prune</button><button class="btn btn-secondary btn-sm rp-no">Not now</button></div>`;
        const ans = async approve => {
            if (approve && !confirm(`Remove ${Number(p.plays).toLocaleString()} plays from before ${p.cutoff}? This can't be undone (the counters stay).`)) return;
            const r = await (await fetch('/api/radio/prune', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ id: p.id, approve }) })).json();
            if (window.showToast) showToast(r.error ? '⚠ ' + r.error : r.done ? `🧹 ${Number(r.removed).toLocaleString()} plays pruned (before ${r.cutoff})` : 'Prune skipped — it comes back in 4 weeks');
            load();
        };
        el.querySelector('.rp-ok').onclick = () => ans(true);
        el.querySelector('.rp-no').onclick = () => ans(false);
    }
    window.loadRadioPrune = load;
    const hook = () => {                                      // whenever Radio Playlogs opens, check again
        const o = window.switchTab; if (typeof o !== 'function' || o._prune) return;
        const w = function (tab) { const r = o.apply(this, arguments); if (tab === 'cbc_playlogs') setTimeout(load, 200); return r; };
        w._prune = true; window.switchTab = w;
    };
    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', () => { hook(); setTimeout(load, 3000); });
    else { hook(); setTimeout(load, 3000); }
})();
