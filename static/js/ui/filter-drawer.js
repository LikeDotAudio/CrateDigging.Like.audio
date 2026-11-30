/* Right-side collapsible filter drawer.
   Mark a container with data-filter-host (or it defaults to the group's parent),
   each filter bar with data-filter-group="Title", extra pieces with data-filter-into="Title",
   and an A-Z rail with data-filter-alpha. Elements are moved, so IDs and handlers keep working. */
(function () {
    const store = {
        get(k) { try { return localStorage.getItem(k); } catch (e) { return null; } },
        set(k, v) { try { localStorage.setItem(k, v); } catch (e) {} }
    };

    function countActive(aside) {
        let n = 0;
        aside.querySelectorAll('.fd-groups select').forEach(s => {
            if (s.options.length && s.selectedIndex > 0 && s.value !== s.options[0].value) n++;
        });
        aside.querySelectorAll('.fd-groups input[type="text"], .fd-groups input[type="search"]').forEach(i => { if (i.value.trim()) n++; });
        const badge = aside.querySelector('.fd-badge');
        if (badge) badge.textContent = n ? String(n) : '';
    }

    function build(host, idx) {
        if (host.dataset.fdReady) return;
        host.dataset.fdReady = '1';
        const key = 'fd:' + (host.id || host.closest('[id]')?.id || 'h') + ':' + idx;
        const groups = [...host.querySelectorAll('[data-filter-group]')].filter(g => hostOf(g) === host);
        const extras = [...host.querySelectorAll('[data-filter-into]')].filter(g => hostOf(g) === host);
        const alpha = [...host.querySelectorAll('[data-filter-alpha]')].filter(g => hostOf(g) === host);
        if (!groups.length && !alpha.length) return;

        const main = document.createElement('div');
        main.className = 'fd-main';
        while (host.firstChild) main.appendChild(host.firstChild);

        const aside = document.createElement('aside');
        aside.className = 'fd-aside';
        aside.innerHTML = '<div class="fd-head" title="Show / hide filters"><span class="fd-chevron">⟩</span><span class="fd-title">Filters</span><span class="fd-badge"></span></div><div class="fd-cols"><div class="fd-groups"></div><div class="fd-alpha"></div></div>';
        const groupsBox = aside.querySelector('.fd-groups');
        const bodies = {};
        groups.forEach((g, gi) => {
            const title = g.dataset.filterGroup || 'Filters';
            if (!bodies[title]) {
                const d = document.createElement('details');
                d.className = 'fd-group';
                const gkey = key + ':g:' + title;
                d.open = store.get(gkey) !== '0';
                d.addEventListener('toggle', () => store.set(gkey, d.open ? '1' : '0'));
                d.innerHTML = '<summary></summary><div class="fd-body"></div>';
                d.querySelector('summary').textContent = title;
                groupsBox.appendChild(d);
                bodies[title] = d.querySelector('.fd-body');
            }
            bodies[title].appendChild(g);
        });
        extras.forEach(e => (bodies[e.dataset.filterInto] || Object.values(bodies)[0] || groupsBox).appendChild(e));
        alpha.forEach(a => aside.querySelector('.fd-alpha').appendChild(a));
        if (!groups.length) aside.querySelector('.fd-groups').remove();

        const setCollapsed = c => { aside.classList.toggle('fd-collapsed', c); store.set(key + ':c', c ? '1' : '0'); };
        if (store.get(key + ':c') === '1') aside.classList.add('fd-collapsed');
        aside.querySelector('.fd-head').addEventListener('click', () => setCollapsed(!aside.classList.contains('fd-collapsed')));

        aside.addEventListener('change', () => countActive(aside));
        aside.addEventListener('input', () => countActive(aside));
        aside.addEventListener('click', e => { if (e.target.closest('.btn')) setTimeout(() => countActive(aside), 50); });
        countActive(aside);

        const layout = document.createElement('div');
        layout.className = 'fd-layout';
        layout.append(main, aside);
        host.appendChild(layout);
    }

    function hostOf(el) {
        return el.parentElement.closest('[data-filter-host]') || el.parentElement;
    }

    // Informational blocks (descriptions, stat cards, progress banners) go below the data, in page order
    function moveInfoBelow() {
        document.querySelectorAll('[data-info-below]').forEach(el => {
            if (el.closest('.info-below')) return;
            const box = el.closest('.fd-main') || el.closest('.mb-panel') || el.parentElement;
            let tray = [...box.children].find(c => c.classList.contains('info-below'));
            if (!tray) {
                tray = document.createElement('div');
                tray.className = 'info-below';
                box.appendChild(tray);
            }
            tray.appendChild(el);
        });
    }
    window.moveInfoBelow = moveInfoBelow;

    window.initFilterDrawers = function () {
        const hosts = new Set();
        document.querySelectorAll('[data-filter-group], [data-filter-alpha]').forEach(g => {
            if (!g.closest('.fd-aside')) hosts.add(hostOf(g));
        });
        [...hosts].forEach((h, i) => build(h, i));
        moveInfoBelow();
    };

    // Re-count badges after programmatic resets (e.g. "Clear" buttons that set values in JS)
    App.poll.every(1500, () => document.querySelectorAll('.fd-aside').forEach(a => { if (a.offsetParent) countActive(a); }), { name: 'filter-drawer-counts' });

    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', window.initFilterDrawers);
    else window.initFilterDrawers();
})();
