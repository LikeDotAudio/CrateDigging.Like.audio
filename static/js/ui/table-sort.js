// Every table behaves the same:
//   • sort     — click a header (again to reverse). The library table (#tableHead) sorts on the server, so its own
//                handler stays; everything else sorts here. Numbers, sizes, durations, dates sort as values.
//   • filter   — a slim filter row under the header: one box per column, rows must match every box (contains).
//   • widths   — drag a column's right edge; widths are remembered per table.
//   • header + filter row stay visible while the rows scroll (sticky thead).
// Re-rendered bodies keep their sort and filters; re-rendered headers get the row / handles / widths back.
(function () {
    const SKIP = /^(art|cover|#|)$/i;               // no sort / filter on these columns
    const NO_FILTER = /^(art|cover|actions?|tools|flags|#|)$/i;
    const state = new WeakMap();                    // table -> {col, dir, filters: {i: text}}
    const st = t => { if (!state.has(t)) state.set(t, { col: null, dir: 1, filters: {} }); return state.get(t); };

    function tableKey(t) {
        const host = t.id || (t.querySelector('tbody[id]') || {}).id || (t.closest('[id]') || {}).id || 'table';
        return 'tbl:' + host;
    }
    const headerCells = t => (t.tHead && t.tHead.rows[0]) ? [...t.tHead.rows[0].cells] : [];
    const label = th => (th.firstChild && th.firstChild.nodeType === 3 ? th.firstChild.textContent : th.textContent).replace(/[⇅▲▼]/g, '').trim();

    function cellValue(td) {
        if (!td) return '';
        if (td.dataset && td.dataset.sort !== undefined) {
            const n = parseFloat(td.dataset.sort);
            return isNaN(n) ? td.dataset.sort.toLowerCase() : n;
        }
        const t = (td.textContent || '').replace(/\s+/g, ' ').trim();
        const n = t.replace(/[,\s]/g, '');
        if (/^-?\d+(\.\d+)?(mb|gb|kb|s|%|x)?$/i.test(n)) return parseFloat(n);
        const dur = t.match(/^(\d+):(\d{2})(?::(\d{2}))?$/);
        if (dur) return dur[3] ? (+dur[1]) * 3600 + (+dur[2]) * 60 + (+dur[3]) : (+dur[1]) * 60 + (+dur[2]);
        const date = t.match(/\d{4}-\d{2}-\d{2}/);
        if (date) return Date.parse(date[0] + (t.match(/\d{1,2}:\d{2}/) ? 'T' + t.match(/\d{1,2}:\d{2}/)[0].padStart(5, '0') : ''));
        return t.toLowerCase();
    }
    const dataRows = tb => [...tb.rows].filter(r => !(r.cells.length === 1 && r.cells[0].colSpan > 1));

    // ---------------------------------------------------------------- sort
    function sortTable(table) {
        const s = st(table), tbody = table.tBodies[0];
        if (s.col === null || !tbody || table.dataset.serverSort) return;
        const rows = dataRows(tbody);
        if (rows.length < 2) return;
        const keyed = rows.map((r, i) => ({ r, i, v: cellValue(r.cells[s.col]) }));
        keyed.sort((a, b) => {
            const x = a.v, y = b.v;
            const ba = x === '' || x === '-', bb = y === '' || y === '-';
            if (ba !== bb) return ba ? 1 : -1;
            const c = (typeof x === 'number' && typeof y === 'number') ? x - y : String(x).localeCompare(String(y), undefined, { numeric: true });
            return (c || a.i - b.i) * s.dir;
        });
        s.busy = true;
        const frag = document.createDocumentFragment();
        keyed.forEach(k => frag.appendChild(k.r));
        tbody.appendChild(frag);
        setTimeout(() => { s.busy = false; }, 0);
    }
    function markHeaders(table) {
        const s = st(table);
        headerCells(table).forEach((th, i) => {
            const a = th.querySelector('.cs-arrow');
            if (!a) return;
            th.classList.toggle('sorted', s.col === i);
            a.textContent = s.col === i ? (s.dir > 0 ? '▲' : '▼') : '⇅';
        });
    }

    // ---------------------------------------------------------------- filter
    function applyFilters(table) {
        const s = st(table), tbody = table.tBodies[0];
        if (!tbody) return;
        const fs = Object.entries(s.filters).filter(([, v]) => v);
        let shown = 0, total = 0;
        dataRows(tbody).forEach(r => {
            total++;
            const ok = fs.every(([i, v]) => ((r.cells[i] && r.cells[i].textContent) || '').replace(/\s+/g, ' ').toLowerCase().includes(v));
            r.style.display = ok ? '' : 'none';
            if (ok) shown++;
        });
        const cnt = table.querySelector('.cs-filter-count');
        if (cnt) cnt.textContent = fs.length ? `${shown}/${total}` : '';
    }
    function addFilterRow(table) {
        const ths = headerCells(table);
        if (!ths.length || table.tHead.querySelector('.cs-filter-row')) return;
        const s = st(table);
        const tr = document.createElement('tr');
        tr.className = 'cs-filter-row';
        ths.forEach((th, i) => {
            const td = document.createElement('th');
            if (!NO_FILTER.test(label(th))) {
                const inp = document.createElement('input');
                inp.type = 'search';
                inp.className = 'cs-filter';
                inp.placeholder = 'filter';
                inp.value = s.filters[i] || '';
                let t = null;
                inp.addEventListener('input', () => {
                    clearTimeout(t);
                    t = setTimeout(() => { s.filters[i] = inp.value.trim().toLowerCase(); applyFilters(table); }, 150);
                });
                inp.addEventListener('click', e => e.stopPropagation());
                td.appendChild(inp);
            } else if (i === 0) {
                td.innerHTML = '<span class="cs-filter-count"></span>';
            }
            tr.appendChild(td);
        });
        table.tHead.appendChild(tr);
    }

    // ---------------------------------------------------------------- widths
    const widthCache = new Map();                   // tableKey -> widths (localStorage read once per key)
    function storedWidths(key) {
        if (!widthCache.has(key)) {
            let w = null;
            try { w = JSON.parse(localStorage.getItem(key) || 'null'); } catch (e) {}
            widthCache.set(key, w);
        }
        return widthCache.get(key);
    }
    function loadWidths(table) {
        const w = storedWidths(tableKey(table));
        if (!w) return;
        table.style.tableLayout = 'fixed';
        headerCells(table).forEach((th, i) => { if (w[i]) th.style.width = w[i] + 'px'; });
    }
    function saveWidths(table) {
        const key = tableKey(table), w = headerCells(table).map(th => Math.round(th.getBoundingClientRect().width));
        widthCache.set(key, w);
        try { localStorage.setItem(key, JSON.stringify(w)); } catch (e) {}
    }
    function addResizers(table) {
        headerCells(table).forEach((th, i, all) => {
            if (th.querySelector('.cs-resize') || i === all.length - 1) return;
            const h = document.createElement('span');
            h.className = 'cs-resize';
            h.title = 'Drag to change the column width (double-click to reset)';
            h.addEventListener('click', e => e.stopPropagation());
            h.addEventListener('dblclick', e => {
                e.stopPropagation();
                widthCache.set(tableKey(table), null);
                try { localStorage.removeItem(tableKey(table)); } catch (er) {}
                table.style.tableLayout = '';
                headerCells(table).forEach(c => { c.style.width = ''; });
            });
            h.addEventListener('mousedown', e => {
                e.preventDefault(); e.stopPropagation();
                // freeze every column at its current width, then switch to fixed layout so narrowing works
                if (table.style.tableLayout !== 'fixed') {
                    const ws = headerCells(table).map(c => c.getBoundingClientRect().width);
                    headerCells(table).forEach((c, k) => { c.style.width = ws[k] + 'px'; });
                    table.style.tableLayout = 'fixed';
                }
                const x0 = e.clientX, w0 = th.getBoundingClientRect().width;
                document.body.classList.add('cs-resizing');
                const move = ev => { th.style.width = Math.max(40, w0 + ev.clientX - x0) + 'px'; };
                const up = () => {
                    document.removeEventListener('mousemove', move);
                    document.removeEventListener('mouseup', up);
                    document.body.classList.remove('cs-resizing');
                    saveWidths(table);
                };
                document.addEventListener('mousemove', move);
                document.addEventListener('mouseup', up);
            });
            th.appendChild(h);
        });
    }

    // ---------------------------------------------------------------- wiring
    function enhanceHead(table) {
        const ths = headerCells(table);
        if (!ths.length) return;
        const serverSorted = table.tHead.id === 'tableHead';
        if (serverSorted) table.dataset.serverSort = '1';
        ths.forEach((th, i) => {
            if (!serverSorted && !SKIP.test(label(th)) && !th.classList.contains('cs-sortable') && !th.classList.contains('sortable')) {
                th.classList.add('sortable', 'cs-sortable');
                th.insertAdjacentHTML('beforeend', '<span class="arrow cs-arrow">⇅</span>');
                th.addEventListener('click', () => {
                    const s = st(table);
                    s.dir = s.col === i ? -s.dir : 1;
                    s.col = i;
                    sortTable(table); markHeaders(table);
                });
            }
        });
        addResizers(table);
        addFilterRow(table);
        loadWidths(table);
        markHeaders(table);
    }

    function enhance(table) {
        if (!table.tHead || !table.tHead.rows[0]) return;
        if (!table.dataset.csReady) {
            table.dataset.csReady = '1';
            const tbody = table.tBodies[0];
            let t1 = null, t2 = null;
            if (tbody) new MutationObserver(() => {        // re-rendered rows keep sort + filters
                const s = st(table);
                if (s.busy) return;
                clearTimeout(t1);
                t1 = setTimeout(() => { sortTable(table); applyFilters(table); }, 100);
            }).observe(tbody, { childList: true });
            new MutationObserver(() => {                   // re-rendered header (library tabs) gets its extras back
                clearTimeout(t2);
                t2 = setTimeout(() => enhanceHead(table), 50);
            }).observe(table.tHead, { childList: true });
        }
        enhanceHead(table);
    }

    // F-10: no observer on the whole page. New tables are picked up by
    //   • window.enhanceTables(root) — switchTab calls it after a section shows; loaders may call it after rendering;
    //   • one small observer on the main viewport that only reacts when a <table> itself is added (row and cell
    //     changes inside tables are ignored here — each enhanced table already watches its own tbody / thead).
    // Already-enhanced tables are skipped, so a scan costs one querySelectorAll.
    function scan(root) {
        const r = root && root.querySelectorAll ? root : document;
        r.querySelectorAll('table:not([data-cs-ready])').forEach(enhance);
        if (r.tagName === 'TABLE' && !r.dataset.csReady) enhance(r);
    }
    window.enhanceTables = scan;

    const ROWISH = /^(TBODY|THEAD|TFOOT|TR|TD|TH)$/;
    function addsTable(muts) {
        for (const m of muts) {
            if (ROWISH.test(m.target.tagName)) continue;
            for (const n of m.addedNodes) {
                if (n.nodeType !== 1 || ROWISH.test(n.tagName)) continue;
                if (n.tagName === 'TABLE' || (n.firstElementChild && n.querySelector('table'))) return true;
            }
        }
        return false;
    }
    function watch(el, subtree) {
        if (!el) return;
        new MutationObserver(muts => {
            if (!addsTable(muts)) return;
            clearTimeout(scan._t); scan._t = setTimeout(() => scan(), 150);
        }).observe(el, { childList: true, subtree });
    }
    document.addEventListener('DOMContentLoaded', () => {
        scan();
        watch(document.querySelector('.main-content-viewport'), true);
        watch(document.body, false);                // modals appended straight to <body> (artist card, …)
    });
})();
