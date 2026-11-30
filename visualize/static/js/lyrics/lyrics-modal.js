async function viewLyrics(artist, title, album) {
    document.getElementById('lyricsModalTitle').textContent = `${title} — ${artist}`;
    document.getElementById('lyricsModalSub').textContent = album ? `Album: ${album}` : '';
    const statusDiv = document.getElementById('lyricsStatusBadge');
    const contentBox = document.getElementById('lyricsContentBox');
    statusDiv.innerHTML = `<span class="spinner"></span> Searching lyrics...`;
    contentBox.textContent = 'Fetching lyrics from LRCLIB / persistent cache...';
    document.getElementById('lyricsModal').style.display = 'flex';

    try {
        const res = await fetch(`/api/lyrics?artist=${encodeURIComponent(artist || '')}&title=${encodeURIComponent(title || '')}&album=${encodeURIComponent(album || '')}`);
        const data = await res.json();
        const lyricsText = data.plain_lyrics || data.synced_lyrics;
        if (data.found && lyricsText) {
            statusDiv.innerHTML = `<span class="status-tag status-both">${data.cached ? 'Loaded from Cache' : 'Fetched via LRCLIB'}</span>`;
            contentBox.textContent = lyricsText;
        } else {
            statusDiv.innerHTML = `<span class="status-tag status-hdd">No Lyrics Found</span>`;
            contentBox.textContent = data.error || 'No synchronized or plain lyrics found for this track on LRCLIB.';
        }
    } catch(e) {
        statusDiv.innerHTML = `<span class="status-tag status-hdd">Error</span>`;
        contentBox.textContent = 'Error querying lyrics service.';
    }
}

function closeLyricsModal() {
    document.getElementById('lyricsModal').style.display = 'none';
}

let crawlerRunning = false;
