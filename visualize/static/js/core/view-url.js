/* Every view has its own address, so it can be saved and shared: #/tab/<tab>?key=value…
   ViewUrl.set(tab, {k: v})      → writes the keys into the address (only while that tab is showing)
   ViewUrl.restore(tab, {k: id}) → address → the controls (a select only takes a value it has)
   ViewUrl.bind(tab, {k: id})    → saves each control into the address when it changes */
(function () {
    const tabNow = () => (location.hash.match(/^#\/tab\/(\w+)/) || [])[1];
    const params = () => new URLSearchParams(location.hash.split('?')[1] || '');
    const ViewUrl = window.ViewUrl = {
        tab: tabNow,
        get: k => params().get(k),
        set(tab, obj) {
            if (tabNow() !== tab) return;
            const p = params();
            Object.entries(obj).forEach(([k, v]) => { (v === '' || v == null || v === false) ? p.delete(k) : p.set(k, v === true ? '1' : v); });
            const qs = p.toString();
            history.replaceState(null, '', location.pathname + '#/tab/' + tab + (qs ? '?' + qs : ''));
        },
        restore(tab, map) {
            if (tabNow() !== tab) return false;
            const p = params(); let any = false;
            Object.entries(map).forEach(([k, id]) => {
                const el = document.getElementById(id);
                if (!el || !p.has(k)) return;
                if (el.type === 'checkbox') el.checked = p.get(k) === '1';
                else if (el.tagName === 'SELECT' && ![...el.options].some(o => o.value === p.get(k))) return;
                else el.value = p.get(k);
                any = true;
            });
            return any;
        },
        bind(tab, map) {
            Object.entries(map).forEach(([k, id]) => {
                const el = document.getElementById(id);
                if (!el || el.dataset.urlBound) return;
                el.dataset.urlBound = '1';
                el.addEventListener(el.type === 'search' || el.type === 'text' ? 'input' : 'change',
                    () => ViewUrl.set(tab, { [k]: el.type === 'checkbox' ? el.checked : el.value }));
            });
        },
    };
})();
