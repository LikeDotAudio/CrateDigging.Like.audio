async function fetchCustomLyrics() {
    const artist = document.getElementById('lyricsQuickArtist').value.trim();
    const title = document.getElementById('lyricsQuickTitle').value.trim();
    const btn = document.getElementById('btnFetchCustomLyrics');

    if (!title) return toast('Please enter at least a song title.', { type: 'warn' });

    btn.innerHTML = `<span class="spinner"></span> Fetching...`;
    btn.disabled = true;

    try {
        const res = await fetch(`/api/lyrics?artist=${encodeURIComponent(artist)}&title=${encodeURIComponent(title)}`);
        const data = await res.json();
        if (data.found) {
            document.getElementById('lyricsQuickArtist').value = '';
            document.getElementById('lyricsQuickTitle').value = '';
            loadLyricsLibrary();
            readLyricsInPane(data);
        } else {
            toast('No lyrics found for: ' + artist + ' - ' + title, { type: 'error' });
        }
    } catch (e) {
        toast('Error fetching lyrics', { type: 'error' });
    } finally {
        btn.innerHTML = `+ Fetch & Cache`;
        btn.disabled = false;
        fetchSummary();
    }
}

let activeDiscoveriesSub = 'found';
let foundSearchTimeout = null;
