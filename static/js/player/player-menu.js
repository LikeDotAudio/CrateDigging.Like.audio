// player/player-menu.js: module (IIFE); exports openPlayerLyricsPrompter / openPlayerTrackMenu (footer onclick).
(function () {
function openPlayerLyricsPrompter() {
    const titleEl = document.getElementById('fPlayerTitle');
    const artistEl = document.getElementById('fPlayerArtist');
    const songTitle = (titleEl ? titleEl.textContent : '').trim();
    const artistName = (artistEl ? artistEl.textContent : '').trim();

    if (songTitle && songTitle !== 'No track loaded') {
        breakoutTrackToLyrics(songTitle, artistName, '');
    } else {
        openTheaterPrompter();
    }
}

function openPlayerTrackMenu() {
    const titleEl = document.getElementById('fPlayerTitle');
    const artistEl = document.getElementById('fPlayerArtist');
    const songTitle = titleEl ? titleEl.textContent : '';
    const artistName = artistEl ? artistEl.textContent : '';
    if (songTitle && songTitle !== 'No track loaded') {
        filterByArtist(artistName);
    }
}

// toggleShuffle / toggleRepeat live in player/decks-and-queue.js (F-01: the copies here only changed colours)

window.openPlayerLyricsPrompter = openPlayerLyricsPrompter;
window.openPlayerTrackMenu = openPlayerTrackMenu;
})();
