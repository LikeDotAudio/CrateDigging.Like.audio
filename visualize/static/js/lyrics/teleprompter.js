function parseLrc(lrcText) {
    if (!lrcText) return [];
    const lines = lrcText.split('\n');
    const result = [];
    const timeRegex = /\[(\d{1,2}):(\d{1,2}(?:\.\d+)?)\](.*)/;

    for (const line of lines) {
        const match = line.match(timeRegex);
        if (match) {
            const minutes = parseInt(match[1], 10);
            const seconds = parseFloat(match[2]);
            const text = (match[3] || '').trim();
            if (text) {
                result.push({
                    time: (minutes * 60) + seconds,
                    text: text
                });
            }
        }
    }
    return result.sort((a, b) => a.time - b.time);
}

async function readLyricsInPane(item) {
    currentReaderItem = item;
    loadPrompterLyricOffset();
    prompterTimingChecked = '';
    setTimingCheck('');
    document.getElementById('readerTitle').textContent = item.title;
    document.getElementById('readerArtist').textContent = `${item.artist}${item.album ? ' • ' + item.album : ''}`;

    // Check if synced lyrics exist
    if (item.synced_lyrics) {
        parsedLrcLines = parseLrc(item.synced_lyrics);
    } else if (item.plain_lyrics) {
        // Generate evenly spaced pseudo-timed lines for plain lyrics so prompter still works!
        const rawLines = item.plain_lyrics.split('\n').map(l => l.trim()).filter(Boolean);
        parsedLrcLines = rawLines.map((txt, idx) => ({ time: idx * 4.5, text: txt }));
    } else {
        parsedLrcLines = [];
    }

    // Look up local audio match asynchronously
    const audioBadge = document.getElementById('prompterAudioBadge');
    if (audioBadge) {
        audioBadge.textContent = 'Scanning audio library...';
        audioBadge.className = 'status-tag ft-tag';
    }

    try {
        const res = await fetch(`/api/lyrics/audio_match?title=${encodeURIComponent(item.title)}&artist=${encodeURIComponent(item.artist || '')}&album=${encodeURIComponent(item.album || '')}`);
        const data = await res.json();
        if (data.found && data.match) {
            currentReaderItem.audioMatch = data.match;
            if (audioBadge) {
                audioBadge.textContent = `✓ Local Master: ${data.match.format ? data.match.format.toUpperCase() : 'Audio'}`;
                audioBadge.className = 'status-tag status-both ft-tag';
                audioBadge.title = `Mapped to file: ${data.match.path}`;
            }
        } else {
            currentReaderItem.audioMatch = null;
            if (audioBadge) {
                audioBadge.textContent = '☁️ Online stream';
                audioBadge.className = 'status-tag ft-tag';
                audioBadge.title = 'No local file matched; Play streams it online (falls back to the auto-prompter clock if nothing is found)';
            }
        }
    } catch (e) {
        console.warn('Audio match check note:', e);
    }

    // Default to 'prompter' mode if any lyrics exist
    if (parsedLrcLines.length > 0) {
        setReaderMode('prompter');
    } else {
        setReaderMode('plain');
    }
}

function setReaderMode(mode) {
    readerMode = mode;
    const btnPlain = document.getElementById('btnReaderPlain');
    const btnSynced = document.getElementById('btnReaderSynced');
    const btnPrompter = document.getElementById('btnReaderPrompter');
    const ctrlBar = document.getElementById('prompterControlsBar');
    const rawPane = document.getElementById('readerContent');
    const prompterStage = document.getElementById('prompterStage');

    if (btnPlain) btnPlain.className = (mode === 'plain') ? 'btn btn-primary btn-sm' : 'btn btn-secondary btn-sm';
    if (btnSynced) btnSynced.className = (mode === 'synced') ? 'btn btn-primary btn-sm' : 'btn btn-secondary btn-sm';
    if (btnPrompter) btnPrompter.className = (mode === 'prompter') ? 'btn btn-primary btn-sm' : 'btn btn-secondary btn-sm';

    if (mode === 'prompter') {
        if (ctrlBar) ctrlBar.style.display = 'flex';
        if (prompterStage) prompterStage.style.display = 'block';
        if (rawPane) rawPane.style.display = 'none';
        renderPrompterLines();
    } else {
        if (ctrlBar) ctrlBar.style.display = 'none';
        if (prompterStage) prompterStage.style.display = 'none';
        if (rawPane) rawPane.style.display = 'block';
        updateReaderContent();
    }
}

function updateReaderContent() {
    const pane = document.getElementById('readerContent');
    if (!pane) return;
    if (!currentReaderItem) {
        pane.textContent = 'Select a song from the library list on the left to read and inspect its full lyrics here.';
        return;
    }
    if (readerMode === 'synced') {
        pane.textContent = currentReaderItem.synced_lyrics || currentReaderItem.plain_lyrics || 'No synchronized timestamps available for this track.';
    } else {
        pane.textContent = currentReaderItem.plain_lyrics || currentReaderItem.synced_lyrics || 'No lyrics available.';
    }
    pane.scrollTop = 0;
}

let karaokeBallEnabled = true;
let prompterRafId = null;
let lastVirtualTimeMs = 0;

function toggleKaraokeBall() {
    karaokeBallEnabled = !karaokeBallEnabled;
    const b1 = document.getElementById('btnPrompterKaraokeBall');
    const b2 = document.getElementById('thBtnKaraokeBall');
    const label = karaokeBallEnabled ? '⚽ Ball: ON' : '⚽ Ball: OFF';
    if (b1) {
        b1.textContent = label;
        b1.style.background = karaokeBallEnabled ? 'rgba(244, 144, 44, 0.15)' : 'transparent';
    }
    if (b2) {
        b2.textContent = label;
        b2.style.background = karaokeBallEnabled ? 'rgba(244, 144, 44, 0.15)' : 'transparent';
    }
    if (!karaokeBallEnabled) {
        const ball1 = document.getElementById('prompterBouncingBall');
        const ball2 = document.getElementById('thPrompterBouncingBall');
        if (ball1) ball1.style.display = 'none';
        if (ball2) ball2.style.display = 'none';
    } else {
        const cur = (prompterIsCurrentTrack() && !isPrompterVirtualPlaying) ? prompterAudioEl().currentTime : prompterVirtualTime;
        updatePrompterSync(cur);
    }
}

// Rough English syllable split ("shopping" -> shop|ping, "little" -> lit|tle, "time" stays whole)
function syllabify(word) {
    const V = 'aeiouyAEIOUYàáâäèéêëìíîïòóôöùúûü';
    const re = new RegExp(`[^${V}]*[${V}]+(?:[^${V}]*$|[^${V}](?=[^${V}]))?`, 'g');
    const parts = word.match(re);
    if (!parts || parts.length < 2) return [word];
    const joined = parts.join('');
    if (joined.length < word.length) parts[parts.length - 1] += word.slice(joined.length);
    // silent trailing "e" (time, shine, gone) belongs to the syllable before, but keep "-le" (lit-tle)
    const last = parts[parts.length - 1];
    if (/^[^aeiouy]+e[^a-z]*$/i.test(last) && !/^[^aeiouy]*le[^a-z]*$/i.test(last)) {
        parts.splice(-2, 2, parts[parts.length - 2] + last);
    }
    // "-es"/"-ed" endings after a consonant are usually not their own beat (times, burned)
    const l2 = parts[parts.length - 1];
    if (parts.length > 1 && /^[^aeiouy]*e[sd][^a-z]*$/i.test(l2) && !/^[td]e[sd]/i.test(l2)) {
        parts.splice(-2, 2, parts[parts.length - 2] + l2);
    }
    return parts.length ? parts : [word];
}

// Per-line syllable map, cached on the line: [{w: wordIndex, text}]
function lineSyllables(line) {
    if (line._syl) return line._syl;
    const out = [];
    (line.text || '').trim().split(/\s+/).filter(Boolean).forEach((w, wIdx) => syllabify(w).forEach(t => out.push({ w: wIdx, text: t })));
    return (line._syl = out);
}

function renderWordsSpans(text, prefix, lineIdx) {
    if (!text) return '';
    const words = text.trim().split(/\s+/);
    let k = 0;
    return words.map((w, wIdx) => `<span class="prompter-word" id="${prefix}Word-${lineIdx}-${wIdx}" data-widx="${wIdx}">${
        syllabify(w).map(sy => `<span class="prompter-syl" id="${prefix}Syl-${lineIdx}-${k++}">${escapeHtml(sy)}</span>`).join('')
    }</span>`).join(' ');
}

function renderPrompterLines() {
    const container = document.getElementById('prompterLinesContainer');
    const thContainer = document.getElementById('thPrompterLinesContainer');
    if (!container) return;

    if (!parsedLrcLines || parsedLrcLines.length === 0) {
        const emptyMsg = '<div style="text-align: center; color: var(--text-muted); font-size: 0.95rem; padding: 4rem 1rem;">No lyrics available to prompt for this song.</div>';
        container.innerHTML = emptyMsg;
        if (thContainer) thContainer.innerHTML = emptyMsg;
        return;
    }

    container.innerHTML = parsedLrcLines.map((line, idx) => {
        const min = Math.floor(line.time / 60);
        const sec = Math.floor(line.time % 60).toString().padStart(2, '0');
        return `
            <div class="prompter-line" id="pLine-${idx}" data-idx="${idx}" data-time="${line.time}" onclick="seekToPrompterLine(${line.time}, ${idx})" title="Click to seek audio to ${min}:${sec}">
                ${renderWordsSpans(line.text, 'p', idx)}
            </div>
        `;
    }).join('');

    if (thContainer) {
        thContainer.innerHTML = parsedLrcLines.map((line, idx) => {
            const min = Math.floor(line.time / 60);
            const sec = Math.floor(line.time % 60).toString().padStart(2, '0');
            return `
                <div class="prompter-line" id="thLine-${idx}" data-idx="${idx}" data-time="${line.time}" onclick="seekToPrompterLine(${line.time}, ${idx})" title="Click to seek audio to ${min}:${sec}">
                    ${renderWordsSpans(line.text, 'th', idx)}
                </div>
            `;
        }).join('');
    }

    // Highlight first line
    updatePrompterSync(0);
}

function formatTimecode(seconds) { return fmtTime(seconds); } // core/ui.js

// Ball hops from syllable to syllable (sIdx = syllable index within the active line)
function updateStageBouncingBall(ballId, stageId, prefix, activeIdx, sIdx, tau, sylCount) {
    const ball = document.getElementById(ballId);
    const stage = document.getElementById(stageId);
    if (!ball || !stage || !karaokeBallEnabled || stage.offsetParent === null) {
        if (ball) ball.style.display = 'none';
        return;
    }
    const curWEl = document.getElementById(`${prefix}Syl-${activeIdx}-${sIdx}`);
    if (!curWEl) {
        ball.style.display = 'none';
        return;
    }
    const nextWEl = (sIdx + 1 < sylCount) ? document.getElementById(`${prefix}Syl-${activeIdx}-${sIdx + 1}`) : curWEl;
    const sRect = stage.getBoundingClientRect();
    const curRect = curWEl.getBoundingClientRect();
    const nextRect = nextWEl ? nextWEl.getBoundingClientRect() : curRect;

    const curX = ((curRect.left + curRect.right) / 2) - sRect.left + stage.scrollLeft;
    const nextX = ((nextRect.left + nextRect.right) / 2) - sRect.left + stage.scrollLeft;
    const x = curX + (nextX - curX) * tau;

    const curY = curRect.top - sRect.top + stage.scrollTop;
    const bounceHeight = 16; // px peak arc (one hop per syllable)
    const arc = 4 * bounceHeight * tau * (1 - tau);
    const y = curY - 14 - arc;

    ball.style.left = `${Math.round(x)}px`;
    ball.style.top = `${Math.round(y)}px`;
    ball.style.display = 'block';
}

let prompterLastSylLine = -1;

// Lyric timing nudge (seconds), remembered per song
let prompterLyricOffset = 0;
let prompterOffsetSaveTimer = null;
function loadPrompterLyricOffset() {
    prompterLyricOffset = (currentReaderItem && parseFloat(currentReaderItem.sync_offset)) || 0;
    renderPrompterOffset();
}
// Saved with the song's lyrics on the server, so it sticks everywhere those lyrics show
function savePrompterLyricOffset() {
    const item = currentReaderItem;
    if (!item) return;
    item.sync_offset = prompterLyricOffset;
    clearTimeout(prompterOffsetSaveTimer);
    prompterOffsetSaveTimer = setTimeout(() => {
        fetch('/api/lyrics/offset', {
            method: 'POST', headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ artist: item.artist || '', title: item.title || '', offset: item.sync_offset })
        }).then(r => r.json()).then(d => { if (!d.success) showToast('Could not save the lyric nudge (song not in the lyrics cache)'); })
          .catch(() => showToast('Could not save the lyric nudge'));
    }, 400);
}
function renderPrompterOffset() {
    const txt = (prompterLyricOffset > 0 ? '+' : '') + prompterLyricOffset.toFixed(0) + 's';
    ['prompterOffsetLabel', 'thPrompterOffsetLabel'].forEach(id => { const el = document.getElementById(id); if (el) el.textContent = txt; });
}
// ---- Timing check: compare the audio's length to the recording the LRC was timed to.
// If they differ, back-time (line the ends up) so the lyrics land on this version of the song.
let prompterTimingChecked = '';
function setTimingCheck(html, color) {
    const el = document.getElementById('prompterTimingCheck');
    if (el) { el.innerHTML = html; el.style.color = color || 'var(--text-muted)'; }
}
async function checkPrompterTiming() {
    const item = currentReaderItem;
    const aud = prompterAudioEl();
    if (!item || !prompterIsCurrentTrack() || !isFinite(aud.duration) || aud.duration <= 0) return;
    const key = prompterKey(item) + '|' + Math.round(aud.duration);
    if (prompterTimingChecked === key) return;
    prompterTimingChecked = key;
    if (!item.synced_lyrics) { setTimingCheck('plain lyrics · no timing to check'); return; }
    if (item.lrc_duration == null) {
        setTimingCheck('⏱ checking timing…');
        try {
            const d = await (await fetch(`/api/lyrics/timing?artist=${encodeURIComponent(item.artist || '')}&title=${encodeURIComponent(item.title || '')}&album=${encodeURIComponent(item.album || '')}`)).json();
            item.lrc_duration = d.lrc_duration || 0;
        } catch (e) { item.lrc_duration = 0; }
        if (currentReaderItem !== item) return;
    }
    const audioDur = aud.duration;
    const lastLine = parsedLrcLines.length ? parsedLrcLines[parsedLrcLines.length - 1].time : 0;
    const lrcDur = item.lrc_duration || 0;
    const fmt = formatTimecode;
    if (lastLine && audioDur < lastLine - 1) {
        setTimingCheck(`⚠ audio ${fmt(audioDur)} ends before the last lyric (${fmt(lastLine)}) — different version/edit`, '#f87171');
        return;
    }
    if (!lrcDur) { setTimingCheck(`⏱ audio ${fmt(audioDur)} · lyrics length unknown`); return; }
    const diff = audioDur - lrcDur;          // + means this audio is longer (e.g. video intro)
    const suggested = -Math.round(diff);     // offset that lines the ends up
    if (Math.abs(diff) < 2) {
        setTimingCheck(`✓ timing matches (${fmt(audioDur)} vs ${fmt(lrcDur)})`, '#10b981');
        return;
    }
    const info = `audio ${fmt(audioDur)} vs lyrics ${fmt(lrcDur)}`;
    if (!prompterLyricOffset) {
        prompterLyricOffset = suggested;
        renderPrompterOffset();
        savePrompterLyricOffset();
        setTimingCheck(`⏱ back-timed ${suggested > 0 ? '+' : ''}${suggested}s (${info}) · <a class="pill-link" style="cursor:pointer;color:#38bdf8" onclick="nudgePrompterLyrics(0)">undo</a>`, '#f4902c');
    } else if (prompterLyricOffset !== suggested) {
        setTimingCheck(`⏱ ${info} · back-time suggests ${suggested > 0 ? '+' : ''}${suggested}s <a class="pill-link" style="cursor:pointer;color:#38bdf8" onclick="nudgePrompterLyrics(${suggested} - prompterLyricOffset)">apply</a>`, '#f4902c');
    } else {
        setTimingCheck(`✓ back-timed (${info})`, '#10b981');
    }
}

function nudgePrompterLyrics(delta) {
    prompterLyricOffset = delta === 0 ? 0 : Math.round((prompterLyricOffset + delta) * 10) / 10;
    savePrompterLyricOffset();
    renderPrompterOffset();
    const aud = prompterAudioEl();
    updatePrompterSync((prompterIsCurrentTrack() && !isPrompterVirtualPlaying) ? aud.currentTime : prompterVirtualTime);
}

function updatePrompterSync(currentTime) {
    if (!parsedLrcLines || parsedLrcLines.length === 0) return;

    // Format timecode
    const duration = (prompterIsCurrentTrack() && !isNaN(prompterAudioEl().duration) && prompterAudioEl().duration > 0)
        ? prompterAudioEl().duration
        : (parsedLrcLines[parsedLrcLines.length - 1].time + 15);

    const tcStr = `${formatTimecode(currentTime)} / ${formatTimecode(duration)}`;
    const tcEl = document.getElementById('prompterTimecode');
    const thTcEl = document.getElementById('thPrompterTime');
    if (tcEl) tcEl.textContent = tcStr;
    if (thTcEl) thTcEl.textContent = tcStr;

    // Apply the user's nudge: + shows lyrics earlier, - shows them later
    currentTime = currentTime + prompterLyricOffset;

    // Find active line index
    let activeIdx = 0;
    for (let i = 0; i < parsedLrcLines.length; i++) {
        if (parsedLrcLines[i].time <= currentTime + 0.15) {
            activeIdx = i;
        } else {
            break;
        }
    }

    // Timing metrics for active line
    const tStart = parsedLrcLines[activeIdx].time;
    const tNext = (activeIdx + 1 < parsedLrcLines.length) ? parsedLrcLines[activeIdx + 1].time : (tStart + 4.5);
    const lineDuration = Math.max(0.6, Math.min(tNext - tStart, 6.5));
    const elapsed = Math.max(0, currentTime - tStart);
    const lineProgress = Math.min(1.0, elapsed / lineDuration);

    // Update lines & word states
    for (let i = 0; i < parsedLrcLines.length; i++) {
        const pEl = document.getElementById(`pLine-${i}`);
        const thEl = document.getElementById(`thLine-${i}`);
        const rawWords = (parsedLrcLines[i].text || '').trim().split(/\s+/).filter(Boolean);
        const numWords = rawWords.length;

        if (i < activeIdx) {
            if (pEl) pEl.className = 'prompter-line past';
            if (thEl) thEl.className = 'prompter-line past';
            for (let w = 0; w < numWords; w++) {
                const pw = document.getElementById(`pWord-${i}-${w}`);
                const thw = document.getElementById(`thWord-${i}-${w}`);
                if (pw) pw.className = 'prompter-word word-sung';
                if (thw) thw.className = 'prompter-word word-sung';
            }
        } else if (i > activeIdx) {
            if (pEl) pEl.className = 'prompter-line';
            if (thEl) thEl.className = 'prompter-line';
            for (let w = 0; w < numWords; w++) {
                const pw = document.getElementById(`pWord-${i}-${w}`);
                const thw = document.getElementById(`thWord-${i}-${w}`);
                if (pw) pw.className = 'prompter-word';
                if (thw) thw.className = 'prompter-word';
            }
        } else {
            // Active Line
            if (pEl) pEl.className = 'prompter-line active';
            if (thEl) thEl.className = 'prompter-line active';

            if (numWords > 0) {
                // Each syllable gets an equal beat of the line; the ball hops syllable to syllable
                const syl = lineSyllables(parsedLrcLines[i]);
                const nS = syl.length;
                const activeSIdx = Math.min(nS - 1, Math.floor(lineProgress * nS));
                const tau = (lineProgress * nS) - activeSIdx;
                const activeWIdx = syl[activeSIdx] ? syl[activeSIdx].w : 0;
                for (let k = 0; k < nS; k++) {
                    const cls = k < activeSIdx ? 'prompter-syl syl-sung' : (k === activeSIdx ? 'prompter-syl syl-active' : 'prompter-syl');
                    const ps = document.getElementById(`pSyl-${i}-${k}`);
                    const ts = document.getElementById(`thSyl-${i}-${k}`);
                    if (ps && ps.className !== cls) ps.className = cls;
                    if (ts && ts.className !== cls) ts.className = cls;
                }
                if (prompterLastSylLine !== i) {
                    // clear syllable marks on the line we just left
                    document.querySelectorAll(`[id^="pSyl-${prompterLastSylLine}-"], [id^="thSyl-${prompterLastSylLine}-"]`).forEach(el => el.className = 'prompter-syl');
                    prompterLastSylLine = i;
                }

                for (let w = 0; w < numWords; w++) {
                    const pw = document.getElementById(`pWord-${i}-${w}`);
                    const thw = document.getElementById(`thWord-${i}-${w}`);
                    let cls = 'prompter-word';
                    if (w < activeWIdx) cls = 'prompter-word word-sung';
                    else if (w === activeWIdx) cls = 'prompter-word word-active';

                    if (pw) pw.className = cls;
                    if (thw) thw.className = cls;
                }

                // Position Bouncing Balls
                updateStageBouncingBall('prompterBouncingBall', 'prompterStage', 'p', activeIdx, activeSIdx, tau, nS);
                updateStageBouncingBall('thPrompterBouncingBall', 'thPrompterViewport', 'th', activeIdx, activeSIdx, tau, nS);
            }
        }
    }

    // Smooth Auto-Center scroll
    const autoCenter = document.getElementById('prompterAutoCenter');
    if (!autoCenter || autoCenter.checked) {
        const activeEl = document.getElementById(`pLine-${activeIdx}`);
        const stage = document.getElementById('prompterStage');
        if (activeEl && stage && stage.offsetParent !== null) {
            const stageHeight = stage.clientHeight;
            const lineTop = activeEl.offsetTop;
            const lineHeight = activeEl.clientHeight;
            const targetScroll = lineTop - (stageHeight / 2) + (lineHeight / 2);
            stage.scrollTo({ top: Math.max(0, targetScroll), behavior: 'smooth' });
        }

        // Also scroll theater stage if open
        const thActiveEl = document.getElementById(`thLine-${activeIdx}`);
        const thStage = document.getElementById('thPrompterViewport');
        if (thActiveEl && thStage && thStage.offsetParent !== null) {
            const thTarget = thActiveEl.offsetTop - (thStage.clientHeight / 2) + (thActiveEl.clientHeight / 2);
            thStage.scrollTo({ top: Math.max(0, thTarget), behavior: 'smooth' });
        }
    }
}

function prompterAnimFrame(now) {
    if (isPrompterVirtualPlaying) {
        if (!lastVirtualTimeMs) lastVirtualTimeMs = now;
        const dt = (now - lastVirtualTimeMs) / 1000;
        lastVirtualTimeMs = now;
        prompterVirtualTime += dt * prompterPlaybackSpeed;
        updatePrompterSync(prompterVirtualTime);
        if (parsedLrcLines.length && prompterVirtualTime > parsedLrcLines[parsedLrcLines.length - 1].time + 20) {
            prompterVirtualTime = 0;
        }
        prompterRafId = requestAnimationFrame(prompterAnimFrame);
    } else if (prompterIsCurrentTrack() && !prompterAudioEl().paused && readerMode === 'prompter') {
        updatePrompterSync(prompterAudioEl().currentTime);
        prompterRafId = requestAnimationFrame(prompterAnimFrame);
    } else {
        prompterRafId = null;
        lastVirtualTimeMs = 0;
    }
}

function startPrompterAnimLoop() {
    if (prompterRafId) cancelAnimationFrame(prompterRafId);
    lastVirtualTimeMs = performance.now();
    prompterRafId = requestAnimationFrame(prompterAnimFrame);
}

// The teleprompter plays through the main footer player (deck A/B), never a hidden element.
function prompterAudioEl() {
    if (typeof initFooterAudioPlayer === 'function') initFooterAudioPlayer();
    return (typeof getActiveDeckAudio === 'function' && getActiveDeckAudio()) || document.getElementById('globalAudioElement');
}
function prompterKey(t) { return t ? `${(t.artist || '').toLowerCase().trim()}|${(t.title || '').toLowerCase().trim()}` : ''; }
function prompterIsCurrentTrack() {
    return !!(currentReaderItem && typeof currentActiveTrack !== 'undefined' && currentActiveTrack &&
              (currentActiveTrack.lyricsKey || prompterKey(currentActiveTrack)) === prompterKey(currentReaderItem));
}
function setPrompterBtns(label) {
    ['btnPrompterPlay', 'thPrompterPlayBtn'].forEach(id => { const b = document.getElementById(id); if (b) b.innerHTML = label; });
}
// Local master if we matched one, otherwise let the stream endpoint resolve it (CBC MP3s / YouTube).
function prompterStreamUrl(item) {
    if (item.audioMatch && item.audioMatch.stream_url) return item.audioMatch.stream_url;
    // Ask for the online version whose length matches what the synced lyrics were timed to
    const dur = item.synced_lyrics && item.lrc_duration ? `&duration=${Math.round(item.lrc_duration)}` : '';
    return `/api/audio/stream?title=${encodeURIComponent(item.title || '')}&artist=${encodeURIComponent(item.artist || '')}${dur}`;
}
async function playPrompterSong(item, startAt) {
    item = item || currentReaderItem;
    if (!item) return;
    isPrompterVirtualPlaying = false;
    if (item.synced_lyrics && !(item.audioMatch && item.audioMatch.stream_url) && item.lrc_duration == null) {
        setPrompterBtns('⏳ Finding version…');
        try {
            const d = await (await fetch(`/api/lyrics/timing?artist=${encodeURIComponent(item.artist || '')}&title=${encodeURIComponent(item.title || '')}&album=${encodeURIComponent(item.album || '')}`)).json();
            item.lrc_duration = d.lrc_duration || 0;
        } catch (e) { item.lrc_duration = 0; }
    }
    const tr = {
        title: item.title, artist: item.artist, album: item.album || '',
        cover_url: `/api/cover?artist=${encodeURIComponent(item.artist || '')}&title=${encodeURIComponent(item.title || '')}&album=${encodeURIComponent(item.album || '')}`,
        stream_url: prompterStreamUrl(item),
        lyricsKey: prompterKey(item)
    };
    startPlaybackQueue([tr], 0);
    const aud = prompterAudioEl();
    setPrompterBtns('⏳ Loading…');
    const onErr = () => {
        aud.removeEventListener('error', onErr);
        if (!prompterIsCurrentTrack()) return;
        showToast && showToast('No playable audio found for this song; running the prompter on its own clock');
        isPrompterVirtualPlaying = true;
        setPrompterBtns('⏸ Pause');
        startPrompterAnimLoop();
    };
    aud.addEventListener('error', onErr);
    aud.addEventListener('playing', () => aud.removeEventListener('error', onErr), { once: true });
    if (startAt) aud.addEventListener('loadedmetadata', () => { aud.currentTime = startAt; }, { once: true });
    if (readerMode !== 'prompter' && parsedLrcLines.length) setReaderMode('prompter');
    startPrompterAnimLoop();
}

function seekToPrompterLine(seconds, idx) {
    seconds = Math.max(0, seconds - prompterLyricOffset);
    const aud = prompterAudioEl();
    if (prompterIsCurrentTrack() && !isPrompterVirtualPlaying) {
        aud.currentTime = seconds;
        if (aud.paused) aud.play().catch(() => {});
    } else if (isPrompterVirtualPlaying) {
        prompterVirtualTime = seconds;
        updatePrompterSync(prompterVirtualTime);
    } else {
        playPrompterSong(currentReaderItem, seconds);
    }
}

function togglePrompterPlay() {
    if (!currentReaderItem) return;
    if (isPrompterVirtualPlaying) {
        isPrompterVirtualPlaying = false;
        setPrompterBtns('▶ Play & Sync');
        return;
    }
    const aud = prompterAudioEl();
    if (!prompterIsCurrentTrack() || !aud.src) {
        playPrompterSong(currentReaderItem);
    } else if (aud.paused) {
        aud.play().catch(() => {});
        startPrompterAnimLoop();
    } else {
        aud.pause();
    }
}

function cyclePrompterSpeed() {
    const speeds = [0.8, 1.0, 1.2, 1.5];
    let idx = speeds.indexOf(prompterPlaybackSpeed);
    prompterPlaybackSpeed = speeds[(idx + 1) % speeds.length];
    const btn = document.getElementById('btnPrompterSpeed');
    const thBtn = document.getElementById('thPrompterSpeedBtn');
    if (btn) btn.textContent = `${prompterPlaybackSpeed}x`;
    if (thBtn) thBtn.textContent = `${prompterPlaybackSpeed}x`;
    if (prompterAudioEl()) prompterAudioEl().playbackRate = prompterPlaybackSpeed;
}

function openTheaterPrompter() {
    const modal = document.getElementById('teleprompterModal');
    if (!modal) return;
    const t = document.getElementById('thPrompterTitle');
    const a = document.getElementById('thPrompterArtist');
    if (t && currentReaderItem) t.textContent = currentReaderItem.title || 'Teleprompter Stage';
    if (a && currentReaderItem) a.textContent = `${currentReaderItem.artist || ''}${currentReaderItem.album ? ' • ' + currentReaderItem.album : ''}`;

    const mc = document.getElementById('thMiniCover');
    const mt = document.getElementById('thMiniTitle');
    const ma = document.getElementById('thMiniArtist');
    const mp = document.getElementById('thMiniPlayBtn');
    const activeTr = (typeof currentActiveTrack !== 'undefined' && currentActiveTrack) ? currentActiveTrack : currentReaderItem;
    if (activeTr) {
        if (mt) mt.textContent = activeTr.title || '-';
        if (ma) ma.textContent = `${activeTr.artist || ''}${activeTr.album ? ' • ' + activeTr.album : ''}`;
        if (mc) mc.src = activeTr.cover_url || `/api/cover?artist=${encodeURIComponent(activeTr.artist || '')}&title=${encodeURIComponent(activeTr.title || '')}`;
    }
    const aud = (typeof getActiveDeckAudio === 'function') ? getActiveDeckAudio() : null;
    if (mp && aud) mp.innerHTML = aud.paused ? '▶' : '⏸';

    modal.style.display = 'flex';
    readerMode = 'prompter';
    renderPrompterLines();
    startPrompterAnimLoop();
}

function closeTheaterPrompter() {
    const modal = document.getElementById('teleprompterModal');
    if (modal) modal.style.display = 'none';
}

// Global Audio Sync Hook for Teleprompter: follow whichever player deck is playing
window.addEventListener('DOMContentLoaded', () => {
    ['deckAAudio', 'deckBAudio', 'globalAudioElement'].forEach(id => {
        const audioEl = document.getElementById(id);
        if (!audioEl) return;
        audioEl.addEventListener('timeupdate', () => {
            if (readerMode === 'prompter' && audioEl === prompterAudioEl() && prompterIsCurrentTrack()) updatePrompterSync(audioEl.currentTime);
        });
        audioEl.addEventListener('play', () => {
            if (audioEl !== prompterAudioEl() || !prompterIsCurrentTrack()) return;
            isPrompterVirtualPlaying = false;
            setPrompterBtns('⏸ Pause');
            if (readerMode === 'prompter') startPrompterAnimLoop();
        });
        ['loadedmetadata', 'durationchange', 'playing'].forEach(ev => audioEl.addEventListener(ev, () => {
            if (audioEl === prompterAudioEl() && prompterIsCurrentTrack()) checkPrompterTiming();
        }));
        audioEl.addEventListener('pause', () => {
            if (audioEl !== prompterAudioEl() || !prompterIsCurrentTrack()) return;
            setPrompterBtns('▶ Play & Sync');
        });
    });
});
