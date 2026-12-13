// ==============================================================================
// Dual DJ Audio Engine: Decks A & B, Crossfader, Queue, Waterfall & History
// ==============================================================================
let deckAAudio = null;
let deckBAudio = null;
let activeDeck = 'A'; // 'A' or 'B'
let crossfaderValue = 0.0; // 0.0 = 100% Deck A, 1.0 = 100% Deck B
let masterVolume = 0.85;
let playerIsSeeking = false;
let isAutoCrossfading = false;
let crossfadeAnimId = null;

// Active song & Queue State
let currentActiveTrack = { title: '', artist: '', album: '', cover_url: '', stream_url: '', rating: 0 };
let playbackQueue = [];
let queueIndex = 0;
let isShuffle = false;
let repeatMode = 'off'; // 'off' | 'all' | 'one'
const PLAYER_RATES = [1.0, 1.25, 1.5, 2.0, 0.75];
let playerRateIdx = 0;

// Waterfall of Sound state
let waterfallActive = false;
let waterfallZoom = 1.0;
let waterfallAnimId = null;
let waterfallParticles = [];

function initFooterAudioPlayer() {
    if (deckAAudio && deckBAudio) return;
    deckAAudio = document.getElementById('deckAAudio');
    deckBAudio = document.getElementById('deckBAudio');
    window.globalAudioElement = deckAAudio;

    if (!deckAAudio || !deckBAudio) return;

    setupDeckListeners(deckAAudio, 'A');
    setupDeckListeners(deckBAudio, 'B');
    applyDeckVolumes();
    loadThumbsUpBinCount();
}

function getActiveDeckAudio() {
    return (activeDeck === 'A') ? deckAAudio : deckBAudio;
}

function getStandbyDeckAudio() {
    return (activeDeck === 'A') ? deckBAudio : deckAAudio;
}

function setupDeckListeners(audioEl, deckName) {
    audioEl.addEventListener('timeupdate', () => {
        if (deckName === activeDeck && !playerIsSeeking && audioEl.duration) {
            const cur = audioEl.currentTime;
            const dur = audioEl.duration;
            const pct = (cur / dur) * 100;
            const seekEl = document.getElementById('fPlayerSeekBar');
            if (seekEl) { seekEl.value = pct; seekEl.style.setProperty('--pct', pct + '%'); }
            const curEl = document.getElementById('fPlayerCurrentTime');
            if (curEl) curEl.textContent = formatAudioTime(cur);
            const durEl = document.getElementById('fPlayerDuration');
            if (durEl && !isNaN(dur)) durEl.textContent = formatAudioTime(dur);

            // Update Rack Discs modal timecode
            const rackTc = document.getElementById('rackActiveTimecode');
            if (rackTc) rackTc.textContent = `${formatAudioTime(cur)} / ${formatAudioTime(dur)}`;

            // Update Waterfall Playhead
            updateWaterfallPlayhead(cur, dur);

            // Radio-style transition: the next song starts at this song's segue point (song card cues),
            // or 4.5 s before the end when no cue points are known
            const cs = window.currentTrackCues;
            const segueAt = cs && cs.segue > 5 && cs.segue < dur ? cs.segue : dur - 4.5;
            if (!isAutoCrossfading && dur > 12 && cur >= segueAt && hasNextQueueTrack()) {
                prepareAndCrossfadeNext();
            }
        }
    });

    audioEl.addEventListener('loadedmetadata', () => {
        if (deckName === activeDeck) {
            const durEl = document.getElementById('fPlayerDuration');
            if (durEl && !isNaN(audioEl.duration)) {
                durEl.textContent = formatAudioTime(audioEl.duration);
            }
        }
    });

    audioEl.addEventListener('play', () => {
        if (deckName === activeDeck) {
            const btn = document.getElementById('fPlayerBtnPlay');
            if (btn) { btn.innerHTML = '⏸'; btn.title = 'Pause'; }
            const platter = document.getElementById('rackVinylPlatter');
            if (platter) platter.style.animationPlayState = 'running';
        }
    });

    audioEl.addEventListener('pause', () => {
        if (deckName === activeDeck) {
            const btn = document.getElementById('fPlayerBtnPlay');
            if (btn) { btn.innerHTML = '▶'; btn.title = 'Play'; }
            const platter = document.getElementById('rackVinylPlatter');
            if (platter) platter.style.animationPlayState = 'paused';
        }
    });

    audioEl.addEventListener('ended', () => {
        if (deckName === activeDeck) {
            onDeckEnded();
        }
    });

    audioEl.addEventListener('error', (e) => {
        if (deckName === activeDeck) {
            console.error(`Deck ${deckName} audio error:`, e);
            const titleEl = document.getElementById('fPlayerTitle');
            if (titleEl) {
                titleEl.innerHTML = '<span style="color: var(--accent-red);">&#9888; Streaming error</span>';
            }
        }
    });
}

function applyDeckVolumes() {
    if (!deckAAudio || !deckBAudio) return;
    // Equal-power crossfade curve
    const gainA = Math.cos(crossfaderValue * (Math.PI / 2));
    const gainB = Math.sin(crossfaderValue * (Math.PI / 2));

    deckAAudio.volume = Math.max(0, Math.min(1, masterVolume * gainA));
    deckBAudio.volume = Math.max(0, Math.min(1, masterVolume * gainB));

    // Sync slider inputs
    const cf = document.getElementById('djCrossfader');
    if (cf) cf.value = crossfaderValue;
    const rcf = document.getElementById('rackCrossfader');
    if (rcf) rcf.value = crossfaderValue;

    // Update badge highlights
    const badgeA = document.getElementById('badgeDeckA');
    const badgeB = document.getElementById('badgeDeckB');
    if (badgeA) {
        badgeA.style.background = (crossfaderValue <= 0.5) ? 'rgba(244, 144, 44, 0.25)' : '#161720';
        badgeA.style.borderColor = (crossfaderValue <= 0.5) ? 'rgb(244, 144, 44)' : '#282938';
        badgeA.style.color = (crossfaderValue <= 0.5) ? 'rgb(244, 144, 44)' : '#71717a';
    }
    if (badgeB) {
        badgeB.style.background = (crossfaderValue > 0.5) ? 'rgba(244, 144, 44, 0.25)' : '#161720';
        badgeB.style.borderColor = (crossfaderValue > 0.5) ? 'rgb(244, 144, 44)' : '#282938';
        badgeB.style.color = (crossfaderValue > 0.5) ? 'rgb(244, 144, 44)' : '#71717a';
    }
}

function onCrossfadeInput(val) {
    crossfaderValue = parseFloat(val) || 0.0;
    applyDeckVolumes();
    activeDeck = (crossfaderValue < 0.5) ? 'A' : 'B';
    window.globalAudioElement = getActiveDeckAudio();
    updateDeckStatusUI();
}

function triggerAutoCrossfade(targetVal = null, onDone = null, durationMs = 3800) {
    if (isAutoCrossfading) return;
    isAutoCrossfading = true;
    const startVal = crossfaderValue;
    const endVal = (targetVal !== null) ? targetVal : (startVal < 0.5 ? 1.0 : 0.0);
    const startTime = performance.now();

    if (crossfadeAnimId) cancelAnimationFrame(crossfadeAnimId);

    function step(now) {
        const elapsed = now - startTime;
        const progress = Math.min(1.0, elapsed / durationMs);
        crossfaderValue = startVal + (endVal - startVal) * (0.5 - 0.5 * Math.cos(progress * Math.PI));
        applyDeckVolumes();

        if (progress < 1.0) {
            crossfadeAnimId = requestAnimationFrame(step);
        } else {
            crossfaderValue = endVal;
            applyDeckVolumes();
            isAutoCrossfading = false;
            activeDeck = (crossfaderValue < 0.5) ? 'A' : 'B';
            window.globalAudioElement = getActiveDeckAudio();
            const offDeck = (activeDeck === 'A') ? deckBAudio : deckAAudio;
            if (offDeck) { offDeck.pause(); offDeck.currentTime = 0; }
            updateDeckStatusUI();
            if (onDone) onDone();
        }
    }
    crossfadeAnimId = requestAnimationFrame(step);
}

function updateDeckStatusUI() {
    const rackBadge = document.getElementById('rackActiveDeckBadge');
    if (rackBadge) {
        rackBadge.textContent = `DECK ${activeDeck} [ON-AIR]`;
        rackBadge.style.color = (activeDeck === 'A') ? 'rgb(244, 144, 44)' : '#38bdf8';
        rackBadge.style.borderColor = (activeDeck === 'A') ? 'rgb(244, 144, 44)' : '#38bdf8';
    }
}

// Order a list of songs by how often they were played here (most first); never-played songs keep their order after them
async function sortByPlayCount(tracks) {
    try {
        const r = await fetch('/api/player/play_counts', { method: 'POST', headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ songs: tracks.map(t => ({ artist: t.artist, title: t.title })) }) }).then(x => x.json());
        const n = t => (r.counts || {})[`${(t.artist || '').trim().toLowerCase()}|${(t.title || '').trim().toLowerCase()}`] || 0;
        return tracks.map((t, i) => [t, n(t), i]).sort((a, b) => (b[1] - a[1]) || (a[2] - b[2])).map(x => x[0]);
    } catch (e) { return tracks; }
}

// Which song plays next (decided once per song, so a shuffled pick can be preloaded)
function pickNextIndex() {
    if (window._nextIdx != null && window._nextIdx < playbackQueue.length) return window._nextIdx;
    let nextIdx = queueIndex + 1;
    if (isShuffle && playbackQueue.length > 1) {
        do { nextIdx = Math.floor(Math.random() * playbackQueue.length); } while (nextIdx === queueIndex && playbackQueue.length > 1);
    } else if (nextIdx >= playbackQueue.length) {
        if (repeatMode === 'all') nextIdx = 0;
        else return null;
    }
    window._nextIdx = nextIdx;
    return nextIdx;
}

// Buffer the next song on the standby deck (paused, silent, already at its cue in) so the crossfade starts at once
function preloadNextTrack() {
    if (repeatMode === 'one' || isAutoCrossfading || !playbackQueue || !playbackQueue.length) return;
    const idx = pickNextIndex();
    const tr = idx != null ? playbackQueue[idx] : null;
    if (!tr || !tr.stream_url) return;
    const standby = getStandbyDeckAudio();
    if (!standby || !standby.paused) return;
    if (!sameAudioSrc(standby.src, tr.stream_url)) {
        standby.preload = 'auto';
        standby.src = tr.stream_url;
        standby.load();
    }
    applyCueIn(standby, tr);
    if (typeof loadWaterfallPeaks === 'function') loadWaterfallPeaks(new URL(tr.stream_url, location.href).href);   // its waveform too
}

function hasNextQueueTrack() {
    if (repeatMode === 'one' || repeatMode === 'all') return true;
    return (playbackQueue && queueIndex < playbackQueue.length - 1);
}

function prepareAndCrossfadeNext() {
    if (repeatMode === 'one') {
        getActiveDeckAudio().currentTime = 0;
        getActiveDeckAudio().play();
        return;
    }

    let nextIdx = pickNextIndex();
    window._nextIdx = null;
    if (nextIdx == null) return;

    const nextTrack = playbackQueue[nextIdx];
    if (!nextTrack) return;

    queueIndex = nextIdx;
    const standbyAudio = getStandbyDeckAudio();
    const standbyDeckName = (activeDeck === 'A') ? 'B' : 'A';
    const targetCrossfade = (standbyDeckName === 'B') ? 1.0 : 0.0;

    // the crossfade lasts from the outgoing song's segue to its cue out (radio style), 1.5–10 s
    const out = window.currentTrackCues;
    const xfadeMs = out && out.segue != null && out.cue_out != null ? Math.max(1500, Math.min(10000, (out.cue_out - out.segue) * 1000)) : 3800;
    if (!sameAudioSrc(standbyAudio.src, nextTrack.stream_url)) {     // not preloaded (queue changed): load it now
        standbyAudio.src = nextTrack.stream_url;
        standbyAudio.currentTime = 0;
    }
    applyCueIn(standbyAudio, nextTrack);
    standbyAudio.play().then(() => {
        showToast(`🔀 DJ Crossfading to Deck ${standbyDeckName}: ${nextTrack.title}`);
        updateTrackMetadataDisplay(nextTrack);
        triggerAutoCrossfade(targetCrossfade, () => {
            renderRackDiscsQueue();
            recordSongPlayTelemetry(nextTrack, standbyDeckName);
            setTimeout(preloadNextTrack, 1500);              // the deck that just went quiet now buffers the next song
        }, xfadeMs);
    }).catch(e => {
        console.warn('Crossfade autoplay failed:', e);
    });
}

function onDeckEnded() {
    if (repeatMode === 'one') {
        const aud = getActiveDeckAudio();
        aud.currentTime = 0;
        aud.play();
        return;
    }
    if (hasNextQueueTrack()) {
        prepareAndCrossfadeNext();
    } else {
        const btn = document.getElementById('fPlayerBtnPlay');
        if (btn) btn.innerHTML = '▶';
        const curEl = document.getElementById('fPlayerCurrentTime');
        if (curEl) curEl.textContent = '0:00';
    }
}

function formatAudioTime(sec) { return fmtTime(sec); } // core/ui.js

// ---- Queue Player Controller ----
function startPlaybackQueue(queueList, startIndex = 0) {
    if (window.CRATE_READONLY) {                      // no audio here: the song card has the Drive / home links
        const tr = queueList && queueList[Math.max(0, startIndex)];
        if (tr && typeof openSongCard === 'function') openSongCard(tr);
        return;
    }
    initFooterAudioPlayer();
    if (!queueList || queueList.length === 0) return;

    playbackQueue = queueList;
    queueIndex = Math.max(0, Math.min(startIndex, playbackQueue.length - 1));
    const tr = playbackQueue[queueIndex];

    // Load into active deck
    const audioEl = getActiveDeckAudio();
    crossfaderValue = (activeDeck === 'A') ? 0.0 : 1.0;
    applyDeckVolumes();

    // Update player UI metadata immediately so bar shows track details right away
    updateTrackMetadataDisplay(tr);
    renderRackDiscsQueue();

    if (tr.stream_url) {
        audioEl.src = tr.stream_url;
        audioEl.playbackRate = PLAYER_RATES[playerRateIdx] || 1.0;
        applyCueIn(audioEl, tr);

        window._nextIdx = null;
        audioEl.play().then(() => {
            recordSongPlayTelemetry(tr, activeDeck);
            setTimeout(preloadNextTrack, 3000);
        }).catch(err => {
            // Ignore harmless AbortError when a user rapidly changes tracks or interrupts play() with a new load()
            if (err && err.name === 'AbortError') return;
            console.warn('Playback error (playback initiated):', err);
        });
    }

    const playerBar = document.getElementById('footerAudioPlayer');
    if (playerBar) {
        playerBar.style.display = 'flex';
        const ft = document.getElementById('siteFooter');
        if (ft) document.body.style.paddingBottom = (ft.offsetHeight + 18) + 'px';
    }
}

function playAudioTrack(streamUrl, title, artist, coverUrl) {
    initFooterAudioPlayer();
    const singleTrack = {
        title: title || 'Local Audio Track',
        artist: artist || 'Local Library',
        album: '',
        cover_url: coverUrl || `/api/cover?artist=${encodeURIComponent(artist || '')}&album=`,
        stream_url: streamUrl
    };
    startPlaybackQueue([singleTrack], 0);
}

function playNextQueueTrack() {
    if (hasNextQueueTrack()) {
        prepareAndCrossfadeNext();
    } else {
        showToast('End of active queue reached');
    }
}

function playPreviousQueueTrack() {
    const aud = getActiveDeckAudio();
    if (aud.currentTime > 3.0) {
        aud.currentTime = 0;
        return;
    }
    if (queueIndex > 0) {
        queueIndex--;
        const tr = playbackQueue[queueIndex];
        aud.src = tr.stream_url;
        aud.play().then(() => {
            updateTrackMetadataDisplay(tr);
            renderRackDiscsQueue();
            recordSongPlayTelemetry(tr, activeDeck);
        });
    } else {
        aud.currentTime = 0;
    }
}

// Same song? (the browser rewrites a URL — e.g. ' becomes %27 — so compare the normalised forms)
function sameAudioSrc(a, b) {
    if (!a || !b) return false;
    try { return new URL(a, location.href).href === new URL(b, location.href).href; } catch (e) { return a === b; }
}

// Start a song at its cue in point (leading silence skipped) when the song card has one
function applyCueIn(audioEl, tr) {
    if (typeof cuesForTrack !== 'function') return;
    const src = tr.stream_url;
    cuesForTrack(tr).then(c => {
        if (!c || !(c.cue_in > 0.3) || !sameAudioSrc(audioEl.currentSrc || audioEl.src, src)) return;
        const go = () => { if (audioEl.currentTime < c.cue_in) audioEl.currentTime = c.cue_in; };
        if (audioEl.readyState >= 1) go(); else audioEl.addEventListener('loadedmetadata', go, { once: true });
    });
}

// The browser tab shows what is playing: "Artist — Song · Record (Year)". Year and record fill in from the song card's
// answer (MusicBrainz) when the track doesn't carry them.
// Synced lyrics, when the song has them, are sent out line by line: the tab title and the system media controls
// (Media Session: the OS, a phone's lock screen, Bluetooth / car displays) show the line being sung.
const NowPlaying = { tr: null, base: '', record: '', lines: [], offset: 0, line: -1, timer: null };
function setPageTitle(tr, extra) {
    const x = extra || {};
    const album = x.album || tr.album || '', year = String(x.year || tr.year || '').slice(0, 4);
    const rec = album ? `${album}${year ? ` (${year})` : ''}` : (year ? `(${year})` : '');
    NowPlaying.tr = tr; NowPlaying.record = rec;
    NowPlaying.base = `${tr.artist ? tr.artist + ' — ' : ''}${tr.title}${rec ? ' · ' + rec : ''}`;
    NowPlaying.line = -2;                                  // redraw now
    showNowPlaying();
}
function showNowPlaying() {
    const tr = NowPlaying.tr; if (!tr) return;
    let i = -1;
    if (NowPlaying.lines.length) {
        const aud = typeof getActiveDeckAudio === 'function' ? getActiveDeckAudio() : null;
        const t = aud ? aud.currentTime + (NowPlaying.offset || 0) : 0;
        for (let k = 0; k < NowPlaying.lines.length && NowPlaying.lines[k].time <= t; k++) i = k;
    }
    if (i === NowPlaying.line) return;
    NowPlaying.line = i;
    const lyric = i >= 0 ? NowPlaying.lines[i].text : '';
    document.title = lyric ? `♪ ${lyric} · ${tr.artist ? tr.artist + ' — ' : ''}${tr.title}` : NowPlaying.base;
    if ('mediaSession' in navigator && window.MediaMetadata) {
        try {
            const art = tr.cover_url || `/api/cover?artist=${encodeURIComponent(tr.artist || '')}&album=${encodeURIComponent(tr.album || '')}&title=${encodeURIComponent(tr.title || '')}`;
            navigator.mediaSession.metadata = new MediaMetadata(lyric
                ? { title: '♪ ' + lyric, artist: `${tr.artist || ''} — ${tr.title}`, album: NowPlaying.record, artwork: [{ src: new URL(art, location.href).href }] }
                : { title: tr.title, artist: tr.artist || '', album: NowPlaying.record, artwork: [{ src: new URL(art, location.href).href }] });
        } catch (e) {}
    }
}
function startLyricFeed(lyr) {
    NowPlaying.lines = lyr && lyr.synced && typeof parseLrc === 'function' ? parseLrc(lyr.synced) : [];
    NowPlaying.offset = +(lyr && lyr.offset) || 0;
    clearInterval(NowPlaying.timer);
    if (NowPlaying.lines.length) NowPlaying.timer = setInterval(showNowPlaying, 250);
}
function titleFromCard(tr) {
    startLyricFeed(null);
    setPageTitle(tr);
    let path = '';
    try { path = new URL(tr.stream_url, location.href).searchParams.get('path') || ''; } catch (e) {}
    const q = new URLSearchParams({ artist: tr.artist || '', title: tr.title || '', album: tr.album || '', path });
    fetch('/api/song_card?' + q).then(r => r.json()).then(d => {
        if (window.currentPlayerTrack !== tr) return;
        startLyricFeed(d.lyrics);
        const mb = d.musicbrainz || {}, lib = d.library || {};
        const real = v => (v && !/^(unknown( album)?|singles?|various)$/i.test(String(v).trim())) ? v : '';   // placeholders aren't records
        setPageTitle(tr, { album: real(tr.album) || real(lib.Album) || real(mb.album),                 // your record first, else MusicBrainz's
                          year: tr.year || ((mb.recording || {}).first_release_date || mb.release_date || '') });   // the song's original year
    }).catch(() => {});
}

function updateTrackMetadataDisplay(tr) {
    window.currentPlayerTrack = tr;                       // the song card opens this one
    if (tr && tr.title && tr.title !== 'No track loaded') titleFromCard(tr);
    window.currentTrackCues = null;
    if (typeof cuesForTrack === 'function') cuesForTrack(tr).then(c => { if (window.currentPlayerTrack === tr) window.currentTrackCues = c; });
    currentActiveTrack = tr;

    const titleEl = document.getElementById('fPlayerTitle');
    if (titleEl) {
        titleEl.textContent = tr.title;
        titleEl.title = tr.title;
    }

    const artistEl = document.getElementById('fPlayerArtist');
    if (artistEl) artistEl.textContent = tr.artist;

    const coverEl = document.getElementById('fPlayerCover');
    if (coverEl) {
        coverEl.src = tr.cover_url || `/api/cover?artist=${encodeURIComponent(tr.artist)}&album=${encodeURIComponent(tr.album || '')}`;
    }

    // Sync Rack Discs modal active track info
    const rackTitle = document.getElementById('rackActiveTitle');
    const rackArtist = document.getElementById('rackActiveArtist');
    if (rackTitle) rackTitle.textContent = tr.title;
    if (rackArtist) rackArtist.textContent = `${tr.artist}${tr.album ? ' • ' + tr.album : ''}`;

    updatePlayerRatingIcons();
    fetchSongPlayCount(tr.artist, tr.title);
}

function togglePlayPause() {
    initFooterAudioPlayer();
    const aud = getActiveDeckAudio();
    if (!aud) return;
    if (aud.paused) {
        aud.play();
    } else {
        aud.pause();
    }
}

function playerSeekDelta(deltaSec) {
    const aud = getActiveDeckAudio();
    if (!aud) return;
    aud.currentTime = Math.max(0, Math.min(aud.duration || 0, aud.currentTime + deltaSec));
}

function onPlayerSeekInput() {
    playerIsSeeking = true;
    const aud = getActiveDeckAudio();
    const seekEl = document.getElementById('fPlayerSeekBar');
    if (seekEl && aud && aud.duration) {
        const cur = (parseFloat(seekEl.value) / 100) * aud.duration;
        seekEl.style.setProperty('--pct', seekEl.value + '%');
        const curEl = document.getElementById('fPlayerCurrentTime');
        if (curEl) curEl.textContent = formatAudioTime(cur);
    }
}

function onPlayerSeekChange() {
    const aud = getActiveDeckAudio();
    const seekEl = document.getElementById('fPlayerSeekBar');
    if (seekEl && aud && aud.duration) {
        aud.currentTime = (parseFloat(seekEl.value) / 100) * aud.duration;
    }
    playerIsSeeking = false;
}

function onPlayerVolumeChange() {
    const volEl = document.getElementById('fPlayerVolume');
    if (volEl) {
        masterVolume = parseFloat(volEl.value);
        applyDeckVolumes();
        const muteIcon = document.getElementById('fPlayerMuteIcon');
        if (muteIcon) {
            muteIcon.textContent = (masterVolume === 0) ? '🔇' : (masterVolume < 0.5 ? '🔉' : '🔊');
        }
    }
}

function toggleMute() {
    const audA = deckAAudio;
    const audB = deckBAudio;
    if (!audA || !audB) return;
    const isMuted = audA.muted || audB.muted;
    audA.muted = !isMuted;
    audB.muted = !isMuted;
    const muteIcon = document.getElementById('fPlayerMuteIcon');
    if (muteIcon) {
        muteIcon.textContent = (!isMuted) ? '🔇' : '🔊';
    }
}

function cyclePlaybackRate() {
    playerRateIdx = (playerRateIdx + 1) % PLAYER_RATES.length;
    const rate = PLAYER_RATES[playerRateIdx];
    if (deckAAudio) deckAAudio.playbackRate = rate;
    if (deckBAudio) deckBAudio.playbackRate = rate;
    const rateBtn = document.getElementById('fPlayerRateBtn');
    if (rateBtn) rateBtn.textContent = `${rate}x`;
}

// F-01: the only shuffle/repeat implementation. Changes state (isShuffle / repeatMode) and
// keeps every shuffle/repeat button (footer player, menus) in sync via syncPlayerModeButtons().
const PLAYER_MODE_ON = 'rgb(244, 144, 44)';
const PLAYER_MODE_OFF = '#a1a1aa';
function syncPlayerModeButtons() {
    document.querySelectorAll('#fPlayerRepeatBtn, [data-player-mode="repeat"]').forEach(btn => {
        btn.textContent = repeatMode === 'one' ? '🔂' : '🔁';
        btn.style.color = repeatMode === 'off' ? PLAYER_MODE_OFF : PLAYER_MODE_ON;
        btn.setAttribute('aria-pressed', repeatMode === 'off' ? 'false' : 'true');
        btn.title = repeatMode === 'one' ? 'Repeat: current song' : (repeatMode === 'all' ? 'Repeat: whole queue' : 'Repeat: off');
    });
    document.querySelectorAll('#fPlayerShuffleBtn, [data-player-mode="shuffle"]').forEach(btn => {
        btn.style.color = isShuffle ? PLAYER_MODE_ON : PLAYER_MODE_OFF;
        btn.setAttribute('aria-pressed', isShuffle ? 'true' : 'false');
        btn.title = isShuffle ? 'Shuffle: on' : 'Shuffle: off';
    });
}

function toggleRepeat() {
    repeatMode = repeatMode === 'off' ? 'all' : (repeatMode === 'all' ? 'one' : 'off');
    syncPlayerModeButtons();
    showToast(repeatMode === 'all' ? '🔁 Looping Active Queue' : (repeatMode === 'one' ? '🔂 Repeating Current Song' : 'Repeat Off'));
}

function setShuffle(on) {
    isShuffle = !!on;
    window._nextIdx = null;                               // pick the next song again (and preload that one)
    setTimeout(preloadNextTrack, 300);
    syncPlayerModeButtons();
}

function toggleShuffle() {
    setShuffle(!isShuffle);
    showToast(isShuffle ? '🔀 Shuffle Active List ON' : 'Shuffle OFF');
}

function closeFooterPlayer() {
    try { localStorage.removeItem('playerResume'); } catch (e) {}
    if (deckAAudio) { deckAAudio.pause(); deckAAudio.src = ''; }
    if (deckBAudio) { deckBAudio.pause(); deckBAudio.src = ''; }
    // The player bar is always on (part of the layout): "close" just stops and clears it
    const t = document.getElementById('fPlayerTitle'); if (t) t.textContent = 'Nothing playing';
    const a = document.getElementById('fPlayerArtist'); if (a) a.textContent = 'Pick a song to play';
}
