function debounceLyricsSearch() {
    clearTimeout(lyricsSearchTimeout);
    lyricsSearchTimeout = setTimeout(loadLyricsLibrary, 300);
}

async function loadLyricsLibrary() {
    const search = document.getElementById('lyricsSearchInput') ? document.getElementById('lyricsSearchInput').value : '';
    try {
        const res = await fetch(`/api/lyrics/library?search=${encodeURIComponent(search)}&limit=-1`);
        const data = await res.json();
        const items = data.items || [];
        const total = data.total || 0;

        const countEl = document.getElementById('lyricsCountDisplay');
        if (countEl) countEl.textContent = `${total.toLocaleString()} songs in lyrics library`;
        const badge = document.getElementById('countLyricsBadge');
        if (badge) badge.textContent = total.toLocaleString();

        const tbody = document.getElementById('lyricsTableBody');
        if (!tbody) return;

        if (items.length === 0) {
            tbody.innerHTML = '<tr><td colspan="5" style="text-align: center; color: var(--text-muted); padding: 1.5rem;">No lyrics found. Use the quick fetch bar above or "♪ Lyrics" buttons in the library to fetch lyrics.</td></tr>';
            return;
        }

        setRowsChunked(tbody, items, (item, idx) => `
            <tr style="cursor: pointer;" onclick='readLyricsInPane(${JSON.stringify(item).replace(/'/g, "&#39;")})'>
                <td style="min-width: 170px;">
                    <a class="pill-link" style="color: var(--accent-green); font-weight: 700; cursor: pointer;" title="Open in the teleprompter and play"
                       onclick='event.stopPropagation(); readLyricsInPane(${JSON.stringify(item).replace(/'/g, "&#39;")}).then(() => playPrompterSong())'>${escapeHtml(item.title)}</a>
                    <div style="font-size: 0.75rem;"><a class="pill-link" style="color: var(--text-secondary); cursor: pointer;" title="Show every song by this artist"
                       data-a="${escapeHtml(item.artist)}" onclick="event.stopPropagation(); openArtistCard(this.dataset.a, () => filterLyricsByArtist(this.dataset.a))">${escapeHtml(item.artist)}</a></div>
                </td>
                <td style="color: var(--text-secondary); font-size: 0.8rem;">${escapeHtml(item.album || 'Unknown')}</td>
                <td>
                    ${item.has_synced ? '<span class="status-tag status-both" style="font-size: 0.65rem;">Synced [LRC]</span>' : '<span class="status-tag status-gdrive" style="font-size: 0.65rem;">Plain</span>'}
                </td>
                <td style="max-width: 180px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; font-size: 0.75rem; color: var(--text-muted);">
                    ${escapeHtml(item.snippet || '')}
                </td>
                <td>
                    <div style="display: flex; gap: 0.25rem;">
                        <button class="btn btn-sm btn-primary" style="background: #10b981; border-color: #059669;" title="Play with synced lyrics" onclick='event.stopPropagation(); readLyricsInPane(${JSON.stringify(item).replace(/'/g, "&#39;")}).then(() => playPrompterSong())'>▶ Play</button>
                        <button class="btn btn-secondary btn-sm" style="font-size: 0.7rem; padding: 0.2rem 0.4rem;" onclick='event.stopPropagation(); readLyricsInPane(${JSON.stringify(item).replace(/'/g, "&#39;")})'>Read</button>
                        <button class="btn btn-secondary btn-sm" style="font-size: 0.7rem; padding: 0.2rem 0.4rem;" data-a="${escapeHtml(item.artist)}" data-t="${escapeHtml(item.title)}" data-al="${escapeHtml(item.album || '')}" onclick="event.stopPropagation(); viewLyrics(this.dataset.a, this.dataset.t, this.dataset.al)">Popup</button>
                    </div>
                </td>
            </tr>
        `);

        if (!currentReaderItem && items.length > 0) {
            readLyricsInPane(items[0]);
        }
    } catch(e) {
        console.error('Error loading lyrics library:', e);
    }
}

function filterLyricsByArtist(artist) {
    const inp = document.getElementById('lyricsSearchInput');
    if (!inp) return;
    inp.value = artist || '';
    loadLyricsLibrary();
}

let parsedLrcLines = [];
let prompterPlaybackSpeed = 1.0;
let prompterVirtualTimer = null;
let prompterVirtualTime = 0;
let isPrompterVirtualPlaying = false;
