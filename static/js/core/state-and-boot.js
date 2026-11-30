let currentTab = 'all';
window.currentTab = currentTab;
let currentPage = 1;
let totalPages = 1;
let searchTimeout = null;
let currentModalTrack = null;

document.addEventListener('DOMContentLoaded', () => {
    if (window.location.hash && (window.location.hash.startsWith('#/') || /^#[A-Za-z]+(\?|$)/.test(window.location.hash))) {   // app links + the site's short links
        handleUrlHashRouting();
    } else if (window.location.pathname.replace(/\/+$/, '') !== '/records') {
        loadTabData();
    }
    // Sidebar status (crawler, worker, covers, augmenter, summary, counts, cart, discoveries badges) comes from the
    // one App.status feed (core/status-store.js); each panel registers its listener in its own file.
    // Everything else polls only on its own tab, through App.poll (core/poller.js), and pauses when hidden.
    App.poll.every(4000, advanceStatsSlideshow, { name: 'slideshow' });
    App.poll.every(3000, () => { fetchQueueData(); pollWorkerStatus(); }, { name: 'queue', tabs: ['queue'] });
    App.poll.every(3000, () => pollBatchStatus(), { name: 'mb-batch', tabs: ['musicbrainz'] });
    App.poll.every(3000, () => (typeof pollPlaylistBatchStatus === 'function' ? pollPlaylistBatchStatus() : null),
                   { name: 'playlist-batch', tabs: ['playlists'] });
    App.poll.every(30000, () => (activeDiscoveriesSub === 'found' ? loadDiscoveriesData()
                                : activeDiscoveriesSub === 'sidecars' ? loadSidecarsData() : loadAlbumsData()),
                   { name: 'discoveries', tabs: ['discoveries'] });
    App.poll.every(15000, loadLyricsLibrary, { name: 'lyrics', tabs: ['lyrics'] });
});
