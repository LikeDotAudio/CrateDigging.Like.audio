function alphaKey(v) {
    const s = String(v ?? '').trim().replace(/^(the|a|an)\s+/i, '');
    const c = s.charAt(0).toUpperCase();
    return (c >= 'A' && c <= 'Z') ? c : '#';
}

function isTextColumn(key) {
    const v = lastItems.find(r => r[key] !== null && r[key] !== undefined && r[key] !== '');
    return v !== undefined && typeof v[key] === 'string' && isNaN(Number(v[key]));
}
// The letters always follow a text column: the sorted one if it is text, else the first text column.
function alphaColumn() {
    if (sortCol && isTextColumn(sortCol)) return sortCol;
    const th = [...document.querySelectorAll('#tableHead th.sortable')].find(t => isTextColumn(t.dataset.key));
    return th ? th.dataset.key : null;
}

function renderAlphaRail() {
    const rail = document.getElementById('alphaRail');
    const col = alphaColumn();
    const have = new Set(col ? lastItems.map(r => alphaKey(r[col])) : []);
    rail.innerHTML = ['#', ...'ABCDEFGHIJKLMNOPQRSTUVWXYZ'].map(l =>
        `<button class="${have.has(l) ? '' : 'empty'}" data-l="${l}" title="Jump to ${l}">${l}</button>`).join('');
    rail.querySelectorAll('button').forEach(b => b.onclick = () => jumpToLetter(b.dataset.l));
}

function jumpToLetter(letter) {
    const col = alphaColumn();
    if (!col) return;
    // The rail needs the rows in A-Z order of that column; sort first if they aren't.
    if (sortCol !== col || sortDir !== 'asc') {
        sortCol = col; sortDir = 'asc'; currentPage = 1;
        loadTabData().then(() => jumpToLetter(letter));
        return;
    }
    let idx = lastItems.findIndex(r => alphaKey(r[col]) === letter);
    if (idx < 0) idx = lastItems.findIndex(r => alphaKey(r[col]) > letter);
    // rows load as you scroll: keep loading pages until the letter is reached
    if (idx < 0 && typeof libPages !== 'undefined' && currentPage < libPages) {
        loadTabData(true).then(() => setTimeout(() => jumpToLetter(letter), 60));
        return;
    }
    if (idx < 0) return;
    const tbody = document.getElementById('tableBody');
    const go = () => {
        const row = tbody.rows[idx];
        if (!row) { setTimeout(go, 50); return; }  // still being drawn in chunks
        document.querySelectorAll('tr.alpha-hit').forEach(r => r.classList.remove('alpha-hit'));
        row.classList.add('alpha-hit');
        row.scrollIntoView({ block: 'center', behavior: 'smooth' });
    };
    go();
}

// Render big tables without freezing the page: first rows at once, the rest in chunks.
let rowsRenderToken = 0;
