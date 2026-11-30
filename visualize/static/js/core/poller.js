/* App.poll — the one place the page runs periodic work (F-05).

   const h = App.poll.every(ms, fn, { name, tabs: ['queue'] | null, whenHidden: false, maxMs: 60000, immediate: false });
     • fn runs, then the next run is scheduled `ms` after its promise settles (no overlap, no pile-ups).
     • Paused while the page is hidden (unless whenHidden) and while currentTab isn't in `tabs` (if given);
       it resumes on visibilitychange / App.poll.tabChanged(tab) (called by switchTab).
     • If fn returns (or resolves to) 'unchanged' the delay doubles, up to maxMs; any other result resets it.
   h.stop() / App.poll.stop(nameOrHandle) / App.poll.kick(nameOrHandle) (run now) / App.poll.list() (debug). */
(function () {
    const App = window.App = window.App || {};
    const tasks = new Map();
    let seq = 0;

    const tabNow = () => window.currentTab || (typeof currentTab !== 'undefined' ? currentTab : null);
    const allowed = t => (t.whenHidden || !document.hidden) && (!t.tabs || t.tabs.includes(tabNow()));

    function schedule(t, delay) {
        clearTimeout(t.timer);
        t.timer = null;
        if (t.stopped) return;
        if (!allowed(t)) { t.paused = true; return; }
        t.paused = false;
        t.timer = setTimeout(() => run(t), delay);
    }

    async function run(t) {
        t.timer = null;
        if (t.stopped) return;
        if (!allowed(t)) { t.paused = true; return; }
        if (t.running) return;
        t.running = true;
        let res;
        try { res = await t.fn(); } catch (e) { res = 'error'; }
        t.running = false;
        t.runs++;
        t.delay = res === 'unchanged' ? Math.min(t.delay * 2, t.maxMs) : t.ms;
        schedule(t, t.delay);
    }

    function resolve(x) { return typeof x === 'string' ? tasks.get(x) : (x && x.id ? tasks.get(x.id) : null); }

    function every(ms, fn, opts = {}) {
        const id = opts.name || ('poll' + (++seq));
        const old = tasks.get(id);
        if (old) { old.stopped = true; clearTimeout(old.timer); }
        const t = { id, ms, fn, delay: ms, tabs: opts.tabs || null, whenHidden: !!opts.whenHidden,
                    maxMs: Math.max(ms, opts.maxMs || 60000), runs: 0, timer: null, stopped: false };
        tasks.set(id, t);
        schedule(t, opts.immediate ? 0 : ms);
        return { id, stop: () => stop(id), kick: () => kick(id) };
    }

    function stop(x) {
        const t = resolve(x);
        if (!t) return;
        t.stopped = true;
        clearTimeout(t.timer);
        tasks.delete(t.id);
    }

    function kick(x) {
        const t = resolve(x);
        if (!t || t.stopped) return;
        t.delay = t.ms;
        clearTimeout(t.timer);
        if (allowed(t)) run(t); else t.paused = true;
    }

    // resume what was paused; `fresh` runs it now (e.g. coming back to a hidden tab), else after its interval
    function wake(fresh) {
        tasks.forEach(t => {
            if (t.stopped || !allowed(t)) return;
            if (t.paused || fresh) { t.delay = t.ms; schedule(t, fresh ? 0 : t.ms); }
        });
    }

    document.addEventListener('visibilitychange', () => { if (!document.hidden) wake(true); });

    App.poll = {
        every, stop, kick,
        tabChanged: () => wake(false),
        list: () => [...tasks.values()].map(t => ({ id: t.id, ms: t.ms, delay: t.delay, tabs: t.tabs, paused: !!t.paused, runs: t.runs })),
    };
})();
