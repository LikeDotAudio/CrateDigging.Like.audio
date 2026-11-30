function debounceSearch() {
    clearTimeout(searchTimeout);
    searchTimeout = setTimeout(() => {
        currentPage = 1;
        loadTabData();
    }, 300);
}

function applyFilters() {
    currentPage = 1;
    loadTabData();
}

function resetFilters() {
    document.getElementById('searchInput').value = '';
    document.getElementById('statusFilter').value = 'all';
    if (document.getElementById('filterRadioMode')) document.getElementById('filterRadioMode').value = 'all';
    if (document.getElementById('addedFilter')) document.getElementById('addedFilter').value = '';
    sortCol = ''; sortDir = 'asc'; categoryFilter = new Set(); drill = null;
    currentPage = 1;
    loadTabData();
}

function changePage(delta) {
    const newPage = currentPage + delta;
    if (newPage >= 1 && newPage <= totalPages) {
        currentPage = newPage;
        loadTabData();
    }
}

// Library pages load 200 rows at a time and the next page is appended as you scroll ("Load as you scroll")
const LAZY_PAGE = 200;
let libLoading = false, libPages = 1;
async function loadTabData(append = false) {
    const search = document.getElementById('searchInput').value;
    const status = document.getElementById('statusFilter').value;
    const limitSel = document.getElementById('limitFilter').value;
    const lazy = limitSel === 'lazy';
    const limit = lazy ? LAZY_PAGE : limitSel;
    if (append) {
        if (libLoading || currentPage >= libPages) return;
        currentPage++;
    }

    let url = '';
    if (LIB_TABS.has(currentTab)) {
        const view = (drill && (currentTab === 'artists' || currentTab === 'albums')) ? 'all' : currentTab;
        url = `/api/library?view=${view}&page=${currentPage}&limit=${limit}&search=${encodeURIComponent(search)}&status=${encodeURIComponent(status)}`;
        const rMode = document.getElementById('filterRadioMode')?.value || 'all';
        if (rMode === 'exclude_radio') url += '&exclude_cbc=1';
        else if (rMode === 'only_radio') url += '&only_cbc=1';
        if (drill && drill.artist) url += `&artist=${encodeURIComponent(drill.artist)}`;
        if (drill && drill.album) url += `&album=${encodeURIComponent(drill.album)}`;
        const added = document.getElementById('addedFilter')?.value;
        if (added) url += `&added=${encodeURIComponent(added)}`;
    } else if (currentTab === 'master') {
        url = `/api/songs?page=${currentPage}&limit=${limit}&search=${encodeURIComponent(search)}&status=${encodeURIComponent(status)}&exclude_category=Audiobook`;
    } else if (currentTab === 'audiobooks') {
        url = `/api/songs?page=${currentPage}&limit=${limit}&search=${encodeURIComponent(search)}&status=${encodeURIComponent(status)}&exclude_category=Music,Podcast,${encodeURIComponent('Sound Effect / Sample')}`;
    } else if (currentTab === 'artists') {
        url = `/api/artists?page=${currentPage}&limit=${limit}&search=${encodeURIComponent(search)}`;
    } else if (['in_both', 'exact_matches', 'only_gdrive', 'only_hdd', 'duplicates'].includes(currentTab)) {
        url = `/api/deltas/${currentTab}?page=${currentPage}&limit=${limit}&search=${encodeURIComponent(search)}`;
    } else {
        return;          // tab has its own loader (not a library / delta table)
    }

    if (sortCol) url += `&sort=${encodeURIComponent(sortCol)}&dir=${sortDir}`;
    if (categoryFilter.size) url += `&category=${encodeURIComponent([...categoryFilter].join(','))}`;
    const myTab = currentTab;
    libLoading = true;
    try {
        const res = await fetch(url);
        const data = await res.json();
        if (myTab !== currentTab) return;
        libPages = data.pages || 1;
        if (append && LIB_TABS.has(currentTab) && appendLibraryRows(data)) return;
        if (LIB_TABS.has(currentTab)) renderLibrary(data); else renderTable(data);
        afterTableRender(data);
    } catch (err) {
        console.error('Failed loading tab data:', err);
        if (append) currentPage--;
    } finally {
        libLoading = false;
    }
}

let sortCol = '', sortDir = 'asc', categoryFilter = new Set(), lastItems = [], drill = null;
// Every one of these tabs is a filter or grouping of the same library rows (/api/library)
const LIB_TABS = new Set(['recent', 'all', 'master', 'audiobooks', 'audible', 'in_both', 'exact_matches', 'only_gdrive', 'only_hdd', 'artists', 'albums', 'duplicates']);
const LIB_BADGES = { recent: 'countRecent', all: 'countAll', master: 'countMaster', audiobooks: 'countAudiobooks', audible: 'countAudible', in_both: 'countBoth', exact_matches: 'countExact',
                     only_gdrive: 'countGDrive', only_hdd: 'countHDD', artists: 'countArtists', albums: 'countAlbums', duplicates: 'countDups' };

let artworkPage = 1, artworkLimit = 48, artworkTotal = 0, artworkPages = 1;
let artworkViewMode = 'grid';
let activeColorFamily = '';
let artworkSearchTimeout = null;
let currentArtModalItem = null;


// Append the next page of library rows (lazy loading). Returns false if the view needs a full render instead.
function appendLibraryRows(data) {
    const tbody = document.getElementById('tableBody');
    const items = data.items || [];
    if (!tbody || data.kind === 'audible') return false;
    const byAlbum = (currentTab === 'albums');
    lastItems = lastItems.concat(items);
    tbody.insertAdjacentHTML('beforeend', items.map(r => data.grouped ? groupRow(r, byAlbum) : trackRow(r)).join(''));
    const info = document.getElementById('pageInfo');
    if (info) info.textContent = `Showing ${lastItems.length.toLocaleString()} of ${(data.total || 0).toLocaleString()}${currentPage < libPages ? ' — scroll for more' : ''}`;
    if (typeof updateDownloadErrorFlags === 'function') updateDownloadErrorFlags();
    return true;
}

// Scrolling near the bottom of the library table loads the next page
document.addEventListener('DOMContentLoaded', () => {
    // the page itself scrolls (one scroll bar): load more when the page nears the bottom of the library table
    const box = document.querySelector('.content-scroll-stage') || document.querySelector('.main-content-viewport');
    if (!box) return;
    box.addEventListener('scroll', () => {
        const sec = document.getElementById('tableSection');
        if (!sec || sec.style.display === 'none' || document.getElementById('limitFilter').value !== 'lazy') return;
        if (box.scrollTop + box.clientHeight > box.scrollHeight - 800) loadTabData(true);
    }, { passive: true });
});
