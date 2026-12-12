function updateAppUrl(tab, params = {}) {
    if (isRoutingFromHash) return;
    const targetTab = tab || currentTab || 'all';
    let hash = `#/tab/${targetTab}`;
    const p = new URLSearchParams();
    if (params.station) p.set('station', params.station);
    if (params.track) p.set('track', params.track);
    if (params.search) p.set('search', params.search);
    const qs = p.toString();
    if (qs) hash += `?${qs}`;

    if (window.CRATE_SNAPSHOT) {                          // the published copy lives in its own folder (/app/)
        if (window.location.hash !== hash) history.replaceState(null, '', window.location.pathname + hash);
        return;
    }
    const wantPath = (targetTab === 'records') ? '/records' : (targetTab === 'record_store') ? '/record_store' : (targetTab === 'analytics') ? '/analytics' : (targetTab === 'timeline') ? '/timeline' : '/';
    if (window.location.hash !== hash || (window.location.pathname !== wantPath && wantPath !== '/')) {
        history.replaceState(null, '', wantPath + hash);
    }
}

// the published site's short links keep working (library.like.audio/#chartsvenn, #awardsvenn, …)
const LEGACY_HASH = { library: 'all', albums: 'albums', records: 'records', charts: 'world_charts', chartsvenn: 'chartsvenn',
                      awards: 'awards', awardsvenn: 'awardsvenn', radiovenn: 'radio_venn', radioweaver: 'radio_weaver', radioweavercanada: 'radio_weaver', radioweaverusa: 'radio_weaver_usa',
                      radio: 'cbc_playlogs', playlists: 'playlist_sync',
                      chartscross: 'chartscross', radiocross: 'radiocross', awardscross: 'awardscross' };   // the old viewer's addresses

async function handleUrlHashRouting() {
    const legacy = (window.location.hash || '').match(/^#([A-Za-z]+)(\?|$)/);           // #RadioVenn, #chartsvenn …
    if (legacy && LEGACY_HASH[legacy[1].toLowerCase()]) { switchTab(LEGACY_HASH[legacy[1].toLowerCase()], null, false); return; }
    const rawHash = window.location.hash || '';
    if (!rawHash.startsWith('#/')) {
        const path = window.location.pathname.replace(/\/+$/, '');
        if (path === '/records') switchTab('records', null, false);
        else if (path === '/record_store') switchTab('record_store', null, false);
        else if (path === '/analytics') switchTab('analytics', null, false);
        else if (path === '/timeline') switchTab('timeline', null, false);
        return;
    }

    isRoutingFromHash = true;
    try {
        const fullHash = rawHash.slice(2);
        const [pathPart, queryPart] = fullHash.split('?');
        const searchParams = new URLSearchParams(queryPart || '');

        let targetTab = 'all';
        let directTrackId = null;

        if (pathPart.startsWith('tab/')) {
            targetTab = pathPart.slice(4);
        } else if (pathPart.startsWith('track/')) {
            directTrackId = pathPart.slice(6);
            targetTab = 'cbc_playlogs';
        } else if (pathPart === 'play') {
            // links from library.like.audio: #/play?path=<local file>&title=&artist= → the song card, ready to play
            const lp = searchParams.get('path') || '', tt = searchParams.get('title') || '', ar = searchParams.get('artist') || '';
            if (typeof openSongCard === 'function' && (lp || tt)) {
                setTimeout(() => openSongCard({ title: tt, artist: ar, album: searchParams.get('album') || '',
                    stream_url: lp ? `/api/audio/stream?path=${encodeURIComponent(lp)}&title=${encodeURIComponent(tt)}&artist=${encodeURIComponent(ar)}`
                                   : `/api/audio/stream?artist=${encodeURIComponent(ar)}&title=${encodeURIComponent(tt)}` }), 600);
            }
            return;
        }

        const stationParam = searchParams.get('station');
        const trackParam = searchParams.get('track') || directTrackId;

        // Apply station filter FIRST if on playlogs so query uses the right station
        if (targetTab === 'cbc_playlogs' && stationParam && typeof setPlaylogsStation === 'function') {
            if (activePlaylogsStation !== stationParam) {
                setPlaylogsStation(stationParam, false);
            }
        }

        // Switch to target tab
        if (targetTab && targetTab !== currentTab) {
            switchTab(targetTab, null, false);
        }

        // ?search=… fills the library search (links from library.like.audio)
        const q = searchParams.get('search');
        if (q && document.getElementById('searchInput')) {
            document.getElementById('searchInput').value = q;
            if (typeof loadTabData === 'function') setTimeout(() => loadTabData(), 300);
        }

        // If track is in hash, open its Card immediately
        if (trackParam && typeof openTrackCard === 'function') {
            openTrackCard(trackParam, false);
        }
    } finally {
        setTimeout(() => { isRoutingFromHash = false; }, 250);
    }
}

window.addEventListener('hashchange', handleUrlHashRouting);
document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape') {
        const tc = document.getElementById('trackCardModal');
        if (tc && tc.style.display !== 'none') closeTrackCard();
        const mc = document.getElementById('manualCsvImportModal');
        if (mc && mc.style.display !== 'none') closeManualCsvModal();
    }
});

let previousTabBeforeLyrics = 'all';

function returnFromLyrics() {
    switchTab(previousTabBeforeLyrics || 'all');
}

function switchTab(tab, btnEl, updateUrl = true) {
    // ⭕ Charts Venn / ⭕ Awards Venn have their own menu items (and addresses): they open their tab in Venn view
    if (tab === 'chartsvenn' || tab === 'awardsvenn') {
        const host = tab === 'chartsvenn' ? 'world_charts' : 'awards';
        switchTab(host, btnEl, false);
        window._vennNext = tab;
        setTimeout(() => { try { tab === 'chartsvenn' ? wcSetView('venn') : awSetView('venn'); } catch (e) {} window._vennNext = null; }, 0);
        document.querySelectorAll('.sidebar-btn').forEach(b => b.classList.toggle('active', (b.getAttribute('onclick') || '').includes(`'${tab}'`)));
        if (updateUrl && typeof updateAppUrl === 'function') {
            currentTab = host;
            const keep = location.hash.startsWith('#/tab/' + tab + '?') ? '?' + location.hash.split('?')[1] : '';   // its saved filters
            history.replaceState(null, '', (window.CRATE_SNAPSHOT ? location.pathname : '/') + '#/tab/' + tab + keep);
        }
        return;
    }
    if (tab === 'lyrics' && currentTab && currentTab !== 'lyrics') {
        previousTabBeforeLyrics = currentTab;
        const tabRetEl = document.getElementById('returnFromLyricsTabName');
        if (tabRetEl) tabRetEl.textContent = previousTabBeforeLyrics.toUpperCase();
    } else if (tab !== 'lyrics' && currentTab !== 'lyrics') {
        previousTabBeforeLyrics = tab;
    }
    currentTab = tab;
    window.currentTab = tab;
    window.previousTabBeforeLyrics = previousTabBeforeLyrics;
    currentPage = 1;
    sortCol = ''; sortDir = 'asc'; categoryFilter = new Set(); drill = null;
    document.querySelectorAll('.tab-btn').forEach(btn => btn.classList.remove('active'));
    const activeBtn = btnEl || (window.event && window.event.target && window.event.target.closest && window.event.target.closest('.tab-btn'))
        || document.querySelector(`.tab-btn[onclick="switchTab('${tab}')"]`);
    if (activeBtn) activeBtn.classList.add('active');

    const tabMeta = {
        'record_store': { group: '📦 Crate Digging', title: '🛒 Record Store 3D' },
        'thumbs_up_bin': { group: '📦 Crate Digging', title: '👍 Thumbs Up Bin' },
        'artwork': { group: '✨ Enrichment', title: '🎨 Album Artwork' },
        'records': { group: '📦 Crate Digging', title: '📦 Record Shelves' },
        'pristine': { group: '📦 Crate Digging', title: '💎 Pristine Mothers' },
        'vinyl_exclusives': { group: '📦 Crate Digging', title: '📀 Vinyl Exclusives' },
        'timeline': { group: '📦 Crate Digging', title: '⏳ Timeline & Delta' },
        'analytics': { group: '📦 Crate Digging', title: '📊 Stats: Vinyl to Hi-Res' },
        'all': { group: '📚 Core Library', title: '🎵 All Songs' },
        'albums': { group: '📚 Core Library', title: '💿 All Albums' },
        'artists': { group: '📚 Core Library', title: '🎤 All Artists' },
        'playlists': { group: '🌐 Online & Streams', title: '☁️ YouTube Music' },
        'genre_playlists': { group: '🌐 Online & Streams', title: '🎧 Genre Crates' },
        'cbc_playlogs': { group: '🌐 Online & Streams', title: '📻 Radio Playlogs' },
        'lyrics': { group: '✨ Enrichment', title: '📝 Lyrics Library' },
        'discoveries': { group: '✨ Enrichment', title: '🔍 Sidecars & Found' },
        'musicbrainz': { group: '✨ Enrichment', title: '🧠 MusicBrainz' },
        'download_cart': { group: '✨ Enrichment', title: '🛒 Download Cart' },
        'world_charts': { group: '🌐 Online & Streams', title: '🌍 World Charts' },
        'online_stream': { group: '🌐 Online & Streams', title: '💿 Discogs' },
        'awards': { group: '🌐 Online & Streams', title: '🏆 Awards' },
        'radio_venn': { group: '🌐 Online & Streams', title: '⭕ Radio Venn' },
        'chartscross': { group: '🌐 Online & Streams', title: '✳️ Charts Crossover' },
        'radiocross': { group: '🌐 Online & Streams', title: '✳️ Radio Crossover' },
        'awardscross': { group: '🌐 Online & Streams', title: '✳️ Awards Crossover' },
        'radio_weaver': { group: '🌐 Online & Streams', title: '🧵 Radio Weaver Canada' },
        'radio_weaver_usa': { group: '🌐 Online & Streams', title: '🧵 Radio Weaver USA' },
        'gdrive_backup': { group: '☁️ Storage & Deltas', title: '☁️ Google Drive Backup' },
        'data_model': { group: '☁️ Storage & Deltas', title: '🧬 Data Model' },
        'playlist_sync': { group: '☁️ Storage & Deltas', title: '🔄 YouTube Playlist Sync' },
        'in_both': { group: '☁️ Storage & Deltas', title: '⇄ In Both Collections' },
        'only_gdrive': { group: '☁️ Storage & Deltas', title: '☁️ Only GDrive' },
        'only_hdd': { group: '☁️ Storage & Deltas', title: '💾 Only Local HDD' },
        'exact_matches': { group: '☁️ Storage & Deltas', title: '🎯 Exact Matches' },
        'duplicates': { group: '☁️ Storage & Deltas', title: '📑 Duplicates' },
        'recent': { group: '📦 Crate Digging', title: '🆕 New Captures' },
        'queue': { group: '⚙️ Pipeline', title: '⚙️ Work Queue' },
        'audible': { group: '🎧 Spoken', title: 'Audible' },
        'audiobooks': { group: '🎧 Spoken', title: 'Audiobook Files' }
    };
    const meta = tabMeta[tab] || { group: 'Library Explorer', title: tab };
    const mg = document.getElementById('microGroupTitle');
    const mt = document.getElementById('microTabTitle');
    if (mg) mg.textContent = meta.group;
    if (mt) mt.textContent = meta.title;

    const activePill = document.querySelector('.function-pill.active');
    const activeFilter = activePill ? activePill.getAttribute('data-fn') : 'all';
    if (activeFilter !== 'all' && TAB_TO_FN_MAP[tab] && TAB_TO_FN_MAP[tab] !== activeFilter) {
        filterFunctionGroup('all');
    }

    if (updateUrl && typeof updateAppUrl === 'function') {
        updateAppUrl(tab, { station: (tab === 'cbc_playlogs' ? activePlaylogsStation : undefined) });
    } else {
        const wantPath = (tab === 'records') ? '/records' : (tab === 'record_store') ? '/record_store' : (tab === 'analytics') ? '/analytics' : (tab === 'timeline') ? '/timeline' : '/';
        if (window.location.pathname !== wantPath && !window.CRATE_SNAPSHOT) history.replaceState(null, '', wantPath + (window.location.search || '') + (window.location.hash || ''));
    }

    document.getElementById('tableSection').style.display = (tab !== 'musicbrainz' && tab !== 'queue' && tab !== 'discoveries' && tab !== 'lyrics' && tab !== 'records' && tab !== 'playlists' && tab !== 'genre_playlists' && tab !== 'cbc_playlogs' && tab !== 'artwork' && tab !== 'record_store' && tab !== 'pristine' && tab !== 'vinyl_exclusives' && tab !== 'analytics' && tab !== 'timeline' && tab !== 'thumbs_up_bin' && tab !== 'download_cart' && tab !== 'world_charts' && tab !== 'online_stream' && tab !== 'awards' && tab !== 'radio_venn' && tab !== 'chartscross' && tab !== 'radiocross' && tab !== 'awardscross' && tab !== 'radio_weaver' && tab !== 'radio_weaver_usa' && tab !== 'data_model' && tab !== 'playlist_sync' && tab !== 'gdrive_backup') ? 'block' : 'none';
    document.getElementById('recordStoreSection').style.display = (tab === 'record_store') ? 'block' : 'none';
    document.getElementById('recordsSection').style.display = (tab === 'records') ? 'block' : 'none';
    document.getElementById('pristineSection').style.display = (tab === 'pristine') ? 'block' : 'none';
    const tuEl = document.getElementById('thumbsUpBinSection');
    if (tuEl) tuEl.style.display = (tab === 'thumbs_up_bin') ? 'block' : 'none';
    const veEl = document.getElementById('vinylExclusivesSection');
    if (veEl) veEl.style.display = (tab === 'vinyl_exclusives') ? 'block' : 'none';
    const analyticsEl = document.getElementById('analyticsSection');
    if (analyticsEl) analyticsEl.style.display = (tab === 'analytics') ? 'block' : 'none';
    const timelineEl = document.getElementById('timelineSection');
    if (timelineEl) timelineEl.style.display = (tab === 'timeline') ? 'block' : 'none';
    document.getElementById('mbSection').style.display = (tab === 'musicbrainz') ? 'block' : 'none';
    const psEl = document.getElementById('playlistSyncSection');
    if (psEl) psEl.style.display = (tab === 'playlist_sync') ? 'block' : 'none';
    const gbEl = document.getElementById('gdriveBackupSection');
    if (gbEl) gbEl.style.display = (tab === 'gdrive_backup') ? 'block' : 'none';
    const dmEl = document.getElementById('dataModelSection');
    if (dmEl) dmEl.style.display = (tab === 'data_model') ? 'block' : 'none';
    ['radio_venn', 'radio_weaver'].forEach(t => { const el = document.getElementById(t === 'radio_venn' ? 'radioVennSection' : 'radioWeaverSection'); if (el) el.style.display = (tab === t || (t === 'radio_weaver' && tab === 'radio_weaver_usa')) ? 'block' : 'none'; });
    const xoEl = document.getElementById('crossoverSection');
    if (xoEl) xoEl.style.display = ['chartscross', 'radiocross', 'awardscross'].includes(tab) ? 'block' : 'none';
    const awEl = document.getElementById('awardsSection');
    if (awEl) awEl.style.display = (tab === 'awards') ? 'block' : 'none';
    const osEl = document.getElementById('onlineStreamSection');
    if (osEl) osEl.style.display = (tab === 'online_stream') ? 'block' : 'none';
    const chartsEl = document.getElementById('worldChartsSection');
    if (chartsEl) chartsEl.style.display = (tab === 'world_charts') ? 'block' : 'none';
    const cartEl = document.getElementById('downloadCartSection');
    if (cartEl) cartEl.style.display = (tab === 'download_cart') ? 'block' : 'none';
    document.getElementById('queueSection').style.display = (tab === 'queue') ? 'block' : 'none';
    document.getElementById('discoveriesSection').style.display = (tab === 'discoveries') ? 'block' : 'none';
    document.getElementById('lyricsSection').style.display = (tab === 'lyrics') ? 'block' : 'none';
    document.getElementById('playlistsSection').style.display = (tab === 'playlists') ? 'block' : 'none';
    document.getElementById('genrePlaylistsSection').style.display = (tab === 'genre_playlists') ? 'block' : 'none';
    const cbcEl = document.getElementById('cbcPlaylogsSection');
    if (cbcEl) cbcEl.style.display = (tab === 'cbc_playlogs') ? 'block' : 'none';
    document.getElementById('artworkSection').style.display = (tab === 'artwork') ? 'block' : 'none';
    document.getElementById('alphaRail').style.display = (document.getElementById('tableSection').style.display === 'block') ? 'flex' : 'none';

    // F-11: the 3D store renders only while its tab is open; F-05: tab-scoped pollers follow the tab
    if (tab !== 'record_store' && window.pauseRecordStoreView) window.pauseRecordStoreView();
    if (window.App && App.poll) App.poll.tabChanged(tab);
    if (window.enhanceTables) requestAnimationFrame(() => window.enhanceTables());

    if (tab === 'playlist_sync') {
        loadShowChartCrates();
    } else if (tab === 'data_model') {
        loadDataModel();
    } else if (tab === 'world_charts') {
        if (!window._vennNext && window.wcSetView && document.getElementById('wcVennView') && document.getElementById('wcVennView').style.display !== 'none') wcSetView('list');
        loadWorldCharts();
    } else if (tab === 'online_stream') {
        loadOnlineStream();
    } else if (tab === 'awards') {
        if (!window._vennNext && window.awSetView && document.getElementById('awVenn') && document.getElementById('awVenn').style.display === 'block') awSetView('list');
        loadAwards();
    } else if (tab === 'radio_venn') {
        if (window.rvLoad) rvLoad();
    } else if (tab === 'chartscross' || tab === 'radiocross' || tab === 'awardscross') {
        if (window.xoLoad) xoLoad(tab);
    } else if (tab === 'radio_weaver' || tab === 'radio_weaver_usa') {
        if (window.rwLoad) rwLoad();
    } else if (tab === 'download_cart') {
        loadDownloadCart();
    } else if (tab === 'thumbs_up_bin') {
        loadThumbsUpBin();
    } else if (tab === 'timeline') {
        loadTimeline();
    } else if (tab === 'analytics') {
        loadComprehensiveAnalytics();
    } else if (tab === 'pristine') {
        loadPristineSummary();
        loadPristineCatalog(1);
    } else if (tab === 'vinyl_exclusives') {
        loadVinylExclusives();
    } else if (tab === 'record_store') {
        loadRecordStore3d().then(() => { if (currentTab === 'record_store' && window.initRecordStoreView) window.initRecordStoreView(); })
            .catch(e => console.error('Record Store 3D failed to load', e));
    } else if (tab === 'queue') {
        fetchQueueData();
        pollWorkerStatus();
    } else if (tab === 'gdrive_backup') {
        loadLibrarySync();
    } else if (tab === 'discoveries') {
        loadDiscoveriesData({ full: true });
        loadSidecarsData();
        loadAlbumsData();
    } else if (tab === 'lyrics') {
        loadLyricsLibrary();
    } else if (tab === 'records') {
        loadRecords();
    } else if (tab === 'playlists') {
        loadPlaylistsData();
    } else if (tab === 'genre_playlists') {
        loadGenrePlaylistsData();
    } else if (tab === 'cbc_playlogs') {
        if (window.loadRadioPrune) loadRadioPrune();
        loadCbcPlaylogsSummary();
        loadCbcPlaylogTracks(1);
    } else if (tab === 'artwork') {
        loadArtworkData();
    } else if (tab !== 'musicbrainz') {
        const statusSelect = document.getElementById('statusFilter');
        statusSelect.style.display = LIB_TABS.has(tab) ? 'inline-block' : 'none';
        loadTabData();
    }
}

let currentReaderItem = null;
let readerMode = 'prompter';
let lyricsSearchTimeout = null;

// F-11: Three.js + OrbitControls + the 3D store load the first time the Record Store tab opens (in this order)
const RECORD_STORE_3D_SCRIPTS = [
    'https://cdnjs.cloudflare.com/ajax/libs/three.js/r128/three.min.js',
    'https://cdn.jsdelivr.net/npm/three@0.128.0/examples/js/controls/OrbitControls.js',
    (window.RECORD_STORE_3D_SRC || '/static/js/record_store_3d.js'),
];
let recordStore3dLoading = null;
function loadRecordStore3d() {
    if (window.initRecordStoreView) return Promise.resolve();
    if (!recordStore3dLoading) {
        recordStore3dLoading = RECORD_STORE_3D_SCRIPTS.reduce((p, src) => p.then(() => new Promise((ok, fail) => {
            const el = document.createElement('script');
            el.src = src;
            el.onload = ok;
            el.onerror = () => fail(new Error('could not load ' + src));
            document.head.appendChild(el);
        })), Promise.resolve());
        recordStore3dLoading.catch(() => { recordStore3dLoading = null; });
    }
    return recordStore3dLoading;
}
