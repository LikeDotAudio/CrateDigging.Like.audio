// one-shot refresh after Start / Stop; the live numbers come from App.status 'live'.crawler
async function pollCrawlerStatus() {
    try { renderCrawlerStatus(await (await fetch('/api/musicbrainz/crawler_status')).json()); } catch (e) {}
    App.status.refresh();
}
App.status.on('live', d => renderCrawlerStatus(d.crawler || {}));

function renderCrawlerStatus(data) {
    try {
        crawlerRunning = data.running;
        const badge = document.getElementById('crawlerStatusBadge');
        const btn = document.getElementById('btnToggleCrawler');
        if (badge && btn) {
            if (crawlerRunning) {
                badge.textContent = `Running (PID ${data.pid})`;
                badge.className = 'status-tag status-both';
                btn.textContent = 'Stop Crawler';
                btn.className = 'btn btn-secondary btn-sm';
            } else {
                badge.textContent = 'Stopped';
                badge.className = 'status-tag status-hdd';
                btn.textContent = 'Start Crawler';
                btn.className = 'btn btn-primary btn-sm';
            }
        }
        // Sidebar menu value: how much of the library MusicBrainz has analyzed
        const mbBadge = document.getElementById('countMbBadge');
        if (mbBadge) {
            const pct = data.total_songs ? (100 * (data.analyzed || 0) / data.total_songs) : (data.percent || 0);
            mbBadge.textContent = `${pct.toFixed(pct < 10 ? 1 : 0)}%`;
            mbBadge.title = `MusicBrainz analyzed ${(data.analyzed || 0).toLocaleString()} of ${(data.total_songs || 0).toLocaleString()} songs`;
        }
        const elAnalyzed = document.getElementById('crawlerAnalyzed');
        if (elAnalyzed) {
            elAnalyzed.textContent = `${(data.analyzed || 0).toLocaleString()} / ${(data.total_songs || 0).toLocaleString()}`;
            document.getElementById('crawlerFound').textContent = (data.found || 0).toLocaleString();
            document.getElementById('crawlerNotFound').textContent = (data.not_found || 0).toLocaleString();
            document.getElementById('crawlerPercent').textContent = `${data.percent || 0}%`;
            document.getElementById('crawlerProgressBar').style.width = `${data.percent || 0}%`;
            document.getElementById('crawlerTrackText').textContent = `Current: ${data.current_track || 'Idle'}`;
        }
    } catch(e) {}
}

async function toggleCrawler() {
    const endpoint = crawlerRunning ? '/api/musicbrainz/stop_crawler' : '/api/musicbrainz/start_crawler';
    await fetch(endpoint, { method: 'POST' });
    setTimeout(pollCrawlerStatus, 1000);
}

// one-shot refresh after an action; the periodic numbers come from App.status 'summary'
async function fetchSummary() {
    try { renderSummary(await (await fetch('/api/summary')).json()); } catch (e) { console.error(e); }
}
App.status.on('summary', renderSummary);

function renderSummary(data) {
    try {
        const m = data.metrics || {};
        
        const elGDrive = document.getElementById('kpiGDrive');
        if (elGDrive) elGDrive.textContent = (m['Total Google Drive Audio Files'] || 0).toLocaleString();
        const elHDD = document.getElementById('kpiHDD');
        if (elHDD) elHDD.textContent = (m['Total Local HDD Audio Files'] || 0).toLocaleString();
        const elBoth = document.getElementById('kpiBoth');
        if (elBoth) elBoth.textContent = (m['Songs Present in Both Collections'] || 0).toLocaleString();
        const elExact = document.getElementById('kpiExact');
        if (elExact) elExact.textContent = (m['Exact Identical Files (Same Name & Size)'] || 0).toLocaleString();
        const elArtists = document.getElementById('kpiArtists');
        if (elArtists) elArtists.textContent = (m['Total Unique Artists'] || 0).toLocaleString();


        const mb = data.musicbrainz_stats || {};
        document.getElementById('mbCacheBadge').textContent = `MB Cache: ${mb.cached_recordings || 0} tracks`;

        const lyrics = data.lyrics_stats || {};
        const lyricsBadge = document.getElementById('countLyricsBadge');
        if (lyricsBadge) lyricsBadge.textContent = (lyrics.total_lyrics || 0).toLocaleString();
    } catch (e) {
        console.error(e);
    }
}

const TAB_TO_FN_MAP = {
    'all': 'library',
    'albums': 'library',
    'artists': 'library',
    'record_store': 'cratedigging',
    'thumbs_up_bin': 'cratedigging',
    'artwork': 'cratedigging',
    'records': 'cratedigging',
    'pristine': 'cratedigging',
    'analytics': 'cratedigging',
    'timeline': 'cratedigging',
    'playlists': 'online',
    'genre_playlists': 'online',
    'cbc_playlogs': 'online',
    'lyrics': 'enrichment',
    'discoveries': 'enrichment',
    'musicbrainz': 'enrichment',
    'in_both': 'storage',
    'only_gdrive': 'storage',
    'only_hdd': 'storage',
    'exact_matches': 'storage',
    'duplicates': 'storage',
    'queue': 'pipeline',
    'audible': 'spoken',
    'audiobooks': 'spoken'
};

function filterFunctionGroup(fnGroup) {
    document.querySelectorAll('.function-pill').forEach(pill => {
        pill.classList.toggle('active', pill.getAttribute('data-fn') === fnGroup);
    });
    document.querySelectorAll('.function-cluster').forEach(cluster => {
        if (fnGroup === 'all' || cluster.getAttribute('data-fn') === fnGroup) {
            cluster.style.display = 'flex';
        } else {
            cluster.style.display = 'none';
        }
    });
    if (fnGroup !== 'all' && TAB_TO_FN_MAP[currentTab] !== fnGroup) {
        const targetCluster = document.querySelector(`.function-cluster[data-fn="${fnGroup}"]`);
        if (targetCluster) {
            const firstBtn = targetCluster.querySelector('.tab-btn');
            if (firstBtn) firstBtn.click();
        }
    }
}

// ==============================================================================
// Deep-Link & URL Hash Routing Engine (Tab, Station Filter, Selected Track Card)
// ==============================================================================
let isRoutingFromHash = false;
