function escapeHtml(str) {
    if (!str) return '';
    return String(str)
        .replace(/&/g, '&amp;')
        .replace(/</g, '&lt;')
        .replace(/>/g, '&gt;')
        .replace(/"/g, '&quot;')
        .replace(/'/g, '&#039;');
}

// ==========================================
// Radio Broadcast Playlogs (CBC & Indie88 Archive)
// ==========================================
let cbcCurrentPage = 1;
let cbcTotalTracksCount = 0;
let cbcDebounceTimer = null;
let cbcBatchPollTimer = null;
let activePlaylogsStation = 'CBC';
