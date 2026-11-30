function openRecordViewer(folder, position) {
    rv.shelfItems = recordsAll.filter(x => x.folder === folder).sort((a, b) => a.position - b.position);
    rv.idx = Math.max(0, rv.shelfItems.findIndex(x => x.position === position));
    if (!rv.shelfItems.length) return;
    document.getElementById('recordViewerModal').style.display = 'flex';
    showRecordInViewer();
}
async function closeRecordViewer() {
    if (rvFormDirty()) await saveRecordEdit(true);
    document.getElementById('recordViewerModal').style.display = 'none';
    rv.fixMode = false;
}
async function stepRecordViewer(d) {
    if (!rv.shelfItems.length) return;
    const n = Math.min(rv.shelfItems.length - 1, Math.max(0, rv.idx + d));
    if (rvFormDirty()) { const ok = await saveRecordEdit(true); if (!ok) return; }
    if (n === rv.idx) return;
    rv.idx = n;
    showRecordInViewer();
}
function rvJump(i) { stepRecordViewer(i - rv.idx); }
async function rvSaveAndStep(d) { await stepRecordViewer(d); }

document.addEventListener('keydown', e => {
    if (document.getElementById('recordViewerModal').style.display !== 'flex') return;
    const typing = ['INPUT', 'SELECT', 'TEXTAREA'].includes(document.activeElement.tagName);
    if (e.key === 'PageUp' || (e.altKey && e.key === 'ArrowLeft')) { e.preventDefault(); stepRecordViewer(-1); return; }
    if (e.key === 'PageDown' || (e.altKey && e.key === 'ArrowRight')) { e.preventDefault(); stepRecordViewer(1); return; }
    if (typing) return;
    if (e.key === 'ArrowLeft') stepRecordViewer(-1);
    else if (e.key === 'ArrowRight') stepRecordViewer(1);
    else if (e.key === 'Escape') closeRecordViewer();
});

const RV_FIELDS = ['rvArtist', 'rvTitleInput', 'rvCatalog', 'rvLabel', 'rvConfidence', 'rvNotesInput'];
function rvFormValues() { return RV_FIELDS.map(id => document.getElementById(id).value.trim()).join('\u0001'); }
function rvFormDirty() { return !!rv.rec && rvFormValues() !== rv.formSnap; }

function rvZoneColor(r) {
    if (!r.artist && !r.title) return '#dc2626';
    return { high: '#22c55e', medium: '#f59e0b', low: '#ef4444' }[(r.confidence || '').toLowerCase()] || '#64748b';
}
function rvRenderFlick() {
    const cards = [];
    for (let k = rv.idx - 2; k <= rv.idx + 2; k++) {
        const r = rv.shelfItems[k];
        if (!r) { cards.push('<div class="rv-card empty"></div>'); continue; }
        const cur = k === rv.idx;
        cards.push(`<div class="rv-card${cur ? ' cur' : ''}" style="--zc: ${rvZoneColor(r)};" ${cur ? '' : `${callAttrs('rvJump', [k])}`}
                title="${escapeHtml((r.artist || 'Unknown artist') + ' — ' + (r.title || 'Unknown title') + '\n' + (r.spine_text || ''))}">
            <div class="rv-pos">${k < rv.idx ? '&larr; ' : ''}#${r.position}${k > rv.idx ? ' &rarr;' : ''}${r.user_edited ? ' · edited' : ''}</div>
            <div class="rv-t">${escapeHtml(r.title || 'Unknown title')}</div>
            <div class="rv-a">${escapeHtml(r.artist || 'Unknown artist')}</div>
            <div class="rv-s">${escapeHtml(r.spine_text || '')}</div>
        </div>`);
    }
    document.getElementById('rvFlick').innerHTML = cards.join('');
}

function toggleEditFields() {
    const formBox = document.getElementById('rvFormContainer');
    if (!formBox) return;
    const isHidden = (formBox.style.display === 'none' || formBox.style.display === '');
    formBox.style.display = isHidden ? 'block' : 'none';
    const btn = document.getElementById('btnToggleEditFields');
    if (btn) btn.textContent = isHidden ? '✕ Close Form' : '✏️ Edit Fields';
}

function filterLibraryByAlbum(album) {
    if (!album) return;
    closeRecordViewer();
    const searchInput = document.getElementById('searchInput');
    if (searchInput) searchInput.value = album;
    switchTab('master');
    if (typeof loadTabData === 'function') loadTabData();
}

function searchByCatalog(cat) {
    if (!cat) return;
    closeRecordViewer();
    const searchInput = document.getElementById('searchInput');
    if (searchInput) searchInput.value = cat;
    switchTab('master');
    if (typeof loadTabData === 'function') loadTabData();
}

function searchByLabel(label) {
    if (!label) return;
    closeRecordViewer();
    const searchInput = document.getElementById('searchInput');
    if (searchInput) searchInput.value = label;
    switchTab('master');
    if (typeof loadTabData === 'function') loadTabData();
}

async function loadRvDigitalCopy(artist, title) {
    const pill = document.getElementById('rvDigitalStatusPill');
    const box = document.getElementById('rvDigitalContent');
    if (!box) return;

    if (pill) {
        pill.textContent = 'Scanning...';
        pill.className = 'status-tag ft-tag';
    }
    box.innerHTML = '<span class="ft-muted">Searching local library and streaming sources...</span>';

    try {
        const res = await fetch(`/api/records/find_digital_copy?artist=${encodeURIComponent(artist || '')}&title=${encodeURIComponent(title || '')}`);
        const data = await res.json();

        if (data.found_local && data.local_match) {
            const m = data.local_match;
            if (pill) {
                pill.textContent = `✓ Local Master (${(m.format || 'audio').toUpperCase()})`;
                pill.className = 'status-tag status-both ft-tag';
                pill.style.background = 'rgba(74, 222, 128, 0.15)';
                pill.style.color = '#4ade80';
            }
            box.innerHTML = `
                <div style="display: flex; justify-content: space-between; align-items: center; gap: 0.65rem; flex-wrap: wrap;">
                    <div>
                        <div style="font-weight: 700; color: #4ade80; font-size: 0.85rem; display: flex; align-items: center; gap: 0.35rem;">
                            <span>💎 Local Digital Master Found</span>
                            <span class="status-tag status-both" style="font-size: 0.65rem; text-transform: uppercase;">${escapeHtml(m.format || 'AUDIO')}</span>
                        </div>
                        <div style="font-size: 0.72rem; color: #a1a1aa; font-family: var(--font-mono); margin-top: 0.15rem; max-width: 320px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap;" title="${escapeHtml(m.path)}">
                            ${escapeHtml(m.path)}
                        </div>
                    </div>
                    <div style="display: flex; gap: 0.45rem; align-items: center; flex-wrap: wrap;">
                        <button class="btn btn-primary btn-sm" ${callAttrs('playAudioTrack', [m.stream_url || '', m.title || '', m.artist || '', ''])} style="background: rgb(244, 144, 44); border: none; color: #000; font-weight: 700; padding: 0.3rem 0.8rem; box-shadow: 0 0 10px rgba(244, 144, 44, 0.4);">
                            ▶ Play Digital Master
                        </button>
                        <button class="btn btn-secondary btn-sm" ${callAttrs('downloadFromYouTube', [artist || '', title || '', title || '', '$this'])} title="Download track from YouTube Music" style="font-size: 0.74rem; color: #38bdf8; border-color: rgba(56, 189, 248, 0.4); font-weight: 600; padding: 0.3rem 0.65rem; background: rgba(56, 189, 248, 0.1);">
                            ⬇ Get digital track downloaded from YouTube Music
                        </button>
                    </div>
                </div>
            `;
        } else {
            if (pill) {
                pill.textContent = '📀 Vinyl Exclusive';
                pill.className = 'status-tag ft-tag';
                pill.style.background = 'rgba(244, 144, 44, 0.15)';
                pill.style.color = 'rgb(244, 144, 44)';
            }
            const sUrl = (data.remote_stream && data.remote_stream.search_url) ? data.remote_stream.search_url : '#';
            box.innerHTML = `
                <div style="display: flex; flex-direction: column; gap: 0.45rem;">
                    <div style="display: flex; justify-content: space-between; align-items: center; gap: 0.5rem; flex-wrap: wrap;">
                        <div style="font-size: 0.78rem; color: #a1a1aa;">
                            Undigitized vinyl record. Not yet found on local disk.
                        </div>
                        <a href="${sUrl}" target="_blank" rel="noopener noreferrer" class="btn btn-secondary btn-sm" style="font-size: 0.68rem; color: #a1a1aa; border-color: #27272a; display: inline-flex; align-items: center; gap: 0.25rem;">
                            Search YT Music ↗
                        </a>
                    </div>
                    <div style="margin-top: 0.15rem;">
                        <button class="btn btn-primary btn-sm" id="btnRvGetYoutube" ${callAttrs('downloadFromYouTube', [artist || '', title || '', title || '', '$this'])} style="background: rgb(244, 144, 44); border: none; color: #000; font-weight: 700; padding: 0.35rem 0.85rem; box-shadow: 0 0 12px rgba(244, 144, 44, 0.4); display: inline-flex; align-items: center; gap: 0.4rem; font-size: 0.78rem;">
                            <span>⬇ Get digital track downloaded from YouTube Music</span>
                        </button>
                    </div>
                </div>
            `;
        }
    } catch (e) {
        console.warn('Error loading digital copy:', e);
        box.innerHTML = '<span style="color: #f87171; font-size: 0.75rem;">Error querying digital copy.</span>';
    }
}

async function downloadFromYouTube(artist, title, album, btnEl) {
    const origText = btnEl ? btnEl.innerHTML : (document.getElementById('btnRvGetYoutube') ? document.getElementById('btnRvGetYoutube').innerHTML : '');
    const targetBtn = btnEl || document.getElementById('btnRvGetYoutube');
    if (targetBtn) {
        targetBtn.disabled = true;
        targetBtn.innerHTML = '⏳ Downloading from YouTube Music...';
    }
    showShelfToast(`⏳ Downloading "${title}" from YouTube Music...`);

    try {
        const res = await fetch('/api/records/download_from_youtube', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ artist: artist || '', title: title || '', album: album || '' })
        });
        const data = await res.json();

        if (data.status === 'success') {
            showShelfToast(`✅ Downloaded "${title}"! Starting playback...`);
            if (targetBtn) {
                targetBtn.disabled = false;
                targetBtn.innerHTML = '✓ Downloaded!';
            }
            // Auto play newly downloaded master
            if (data.stream_url) {
                playAudioTrack(data.stream_url, data.title, data.artist, '');
            }
            // Refresh digital copy card & tracklist
            if (rv.rec) {
                loadRvDigitalCopy(rv.rec.artist, rv.rec.title);
                loadRvTracklist(rv.rec.artist, rv.rec.title, rv.rec.catalog_number);
            }
        } else {
            showShelfToast(`❌ Download failed: ${data.message || 'Error'}`);
            if (targetBtn) {
                targetBtn.disabled = false;
                targetBtn.innerHTML = origText || '⬇ Get digital track downloaded from YouTube Music';
            }
        }
    } catch (e) {
        console.error('Error downloading track:', e);
        showShelfToast('❌ Network error downloading track.');
        if (targetBtn) {
            targetBtn.disabled = false;
            targetBtn.innerHTML = origText || '⬇ Get digital track downloaded from YouTube Music';
        }
    }
}

async function loadRvTracklist(artist, title, catalog_number) {
    const container = document.getElementById('rvTracklistContainer');
    const badge = document.getElementById('rvTrackCountBadge');
    const srcEl = document.getElementById('rvTracklistSource');
    if (!container) return;

    container.innerHTML = '<div style="text-align: center; color: var(--text-muted); padding: 1.5rem; font-size: 0.8rem;">Querying release track index...</div>';
    if (badge) badge.textContent = '...';

    try {
        const res = await fetch(`/api/records/tracklist?artist=${encodeURIComponent(artist || '')}&title=${encodeURIComponent(title || '')}&catalog_number=${encodeURIComponent(catalog_number || '')}`);
        const data = await res.json();
        const tracks = data.tracks || [];

        if (badge) badge.textContent = `${tracks.length} tracks`;
        if (srcEl) srcEl.textContent = `Source: ${data.source ? data.source.toUpperCase() : 'DB'}`;

        if (tracks.length === 0) {
            container.innerHTML = `
                <div style="text-align: center; color: var(--text-muted); padding: 1.5rem; font-size: 0.8rem; display: flex; flex-direction: column; gap: 0.65rem; align-items: center;">
                    <span>No track index indexed yet for this release.</span>
                    <button class="btn btn-secondary btn-sm" ${callAttrs('downloadFromYouTube', [artist || '', title || '', title || '', '$this'])} style="color: rgb(244, 144, 44); border-color: rgba(244, 144, 44, 0.4); font-size: 0.72rem;">
                        ⬇ Get digital track downloaded from YouTube Music
                    </button>
                </div>
            `;
            return;
        }

        container.innerHTML = tracks.map((tr, idx) => {
            const dur = tr.duration_str ? `<span style="font-family: var(--font-mono); font-size: 0.72rem; color: #71717a;">${tr.duration_str}</span>` : '';
            const playOrDlBtn = tr.local_audio ? `
                <button class="btn btn-secondary btn-sm" style="font-size: 0.65rem; padding: 0.15rem 0.4rem; color: #4ade80; border-color: rgba(74, 222, 128, 0.4);" ${callAttrs('playAudioTrack', [tr.local_audio.stream_url || '', tr.title || '', (tr.artist || artist) || '', ''])} title="Play local digital track">
                    ▶ Play
                </button>
            ` : `
                <button class="btn btn-secondary btn-sm" style="font-size: 0.65rem; padding: 0.15rem 0.45rem; color: #a1a1aa; border-color: #27272a;" ${callAttrs('downloadFromYouTube', [(tr.artist || artist) || '', tr.title || '', title || '', '$this'])} title="Get digital track downloaded from YouTube Music">
                    ⬇ Get from YT
                </button>
            `;

            return `
                <div style="display: flex; justify-content: space-between; align-items: center; padding: 0.35rem 0.55rem; background: #08080a; border: 1px solid #1a1a20; border-radius: 6px; font-size: 0.78rem;">
                    <div style="display: flex; align-items: center; gap: 0.5rem; min-width: 0; flex: 1;">
                        <span style="font-family: var(--font-mono); font-size: 0.72rem; color: rgb(244, 144, 44); font-weight: 700; min-width: 18px;">${tr.position || (idx + 1)}.</span>
                        <span style="font-weight: 600; color: #f8fafc; overflow: hidden; text-overflow: ellipsis; white-space: nowrap;" title="${escapeHtml(tr.title)}">${escapeHtml(tr.title)}</span>
                        ${dur}
                    </div>
                    <div style="display: flex; align-items: center; gap: 0.35rem; flex-shrink: 0;">
                        ${playOrDlBtn}
                        <button class="btn btn-primary btn-sm" style="font-size: 0.65rem; padding: 0.15rem 0.5rem; background: rgba(244, 144, 44, 0.15); border: 1px solid rgb(244, 144, 44); color: rgb(244, 144, 44); font-weight: 700;" ${callAttrs('breakoutTrackToLyrics', [tr.title || '', (tr.artist || artist) || '', title || ''])} title="Break out into synchronized Teleprompter & Lyrics">
                            🎙️ Lyrics
                        </button>
                    </div>
                </div>
            `;
        }).join('');
    } catch (e) {
        console.warn('Error loading tracklist:', e);
        container.innerHTML = '<div style="text-align: center; color: #f87171; padding: 1.5rem; font-size: 0.8rem;">Error loading tracklist.</div>';
    }
}

async function breakoutTrackToLyrics(trackTitle, artistName, albumTitle) {
    closeRecordViewer();
    // Launch full-screen overlay directly over top of whatever page the user is on - no navigation away!
    openTheaterPrompter();
    const t = document.getElementById('thPrompterTitle');
    const a = document.getElementById('thPrompterArtist');
    if (t) t.textContent = trackTitle;
    if (a) a.textContent = `${artistName}${albumTitle ? ' • ' + albumTitle : ''}`;

    try {
        const res = await fetch(`/api/lyrics?artist=${encodeURIComponent(artistName || '')}&title=${encodeURIComponent(trackTitle || '')}&album=${encodeURIComponent(albumTitle || '')}`);
        if (res.ok) {
            const contentType = res.headers.get('content-type') || '';
            if (contentType.includes('application/json')) {
                const data = await res.json();
                if (data && data.found) {
                    readLyricsInPane(data);
                    renderPrompterLines();
                    startPrompterAnimLoop();
                    return;
                }
            }
        }
        readLyricsInPane({
            title: trackTitle,
            artist: artistName,
            album: albumTitle,
            plain_lyrics: `[Lyrics searching...]\nSong: ${trackTitle}\nArtist: ${artistName}\nAlbum: ${albumTitle}`
        });
        renderPrompterLines();
        startPrompterAnimLoop();
    } catch (e) {
        readLyricsInPane({
            title: trackTitle,
            artist: artistName,
            album: albumTitle,
            plain_lyrics: `[Lyrics unavailable]\nSong: ${trackTitle}\nArtist: ${artistName}\nAlbum: ${albumTitle}`
        });
        renderPrompterLines();
        startPrompterAnimLoop();
    }
}
