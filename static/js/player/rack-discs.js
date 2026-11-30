// ==============================================================================
// Stack of Rack Discs Visual Modal
// ==============================================================================
function toggleRackDiscsModal() {
    const m = document.getElementById('rackDiscsModal');
    if (!m) return;
    if (m.style.display === 'flex') {
        m.style.display = 'none';
    } else {
        m.style.display = 'flex';
        renderRackDiscsQueue();
    }
}

function renderRackDiscsQueue() {
    const listEl = document.getElementById('rackDiscsList');
    const countBadge = document.getElementById('rackQueueCountBadge');
    const fBadge = document.getElementById('fPlayerQueueBadge');

    const upcoming = (playbackQueue || []).slice(queueIndex + 1);
    const totalRemaining = upcoming.length;

    if (countBadge) countBadge.textContent = `${totalRemaining} Discs Stacked`;
    if (fBadge) fBadge.textContent = `${totalRemaining} in Queue`;

    if (!listEl) return;
    if (upcoming.length === 0) {
        listEl.innerHTML = `<div style="text-align: center; color: var(--text-muted); padding: 2rem; font-size: 0.85rem;">Queue is empty. Select any playlist or table to stack upcoming discs here.</div>`;
        return;
    }

    listEl.innerHTML = upcoming.map((t, i) => {
        const absIdx = queueIndex + 1 + i;
        const discDepth = Math.min(i * 3, 15);
        return `
            <div style="background: #0d0e14; border: 1px solid #1c1d28; border-radius: 8px; padding: 0.6rem 0.85rem; display: flex; align-items: center; justify-content: space-between; gap: 0.75rem; box-shadow: 0 ${discDepth}px 12px rgba(0,0,0,0.5); transition: transform 0.15s;">
                <div style="display: flex; align-items: center; gap: 0.75rem; min-width: 0; flex: 1;">
                    <span style="font-family: var(--font-mono); font-size: 0.72rem; color: rgb(244, 144, 44); font-weight: 800; min-width: 22px;">#${i + 1}</span>
                    <div style="width: 34px; height: 34px; border-radius: 50%; background: #0c0d12; border: 2px solid #272838; display: flex; align-items: center; justify-content: center; flex-shrink: 0;">
                        <div style="width: 12px; height: 12px; border-radius: 50%; background: rgb(244, 144, 44);"></div>
                    </div>
                    <div style="min-width: 0;">
                        <div style="font-weight: 700; color: #f8fafc; font-size: 0.84rem; white-space: nowrap; overflow: hidden; text-overflow: ellipsis;">${escapeHtml(t.title)}</div>
                        <div style="font-size: 0.72rem; color: #a1a1aa; white-space: nowrap; overflow: hidden; text-overflow: ellipsis;">${escapeHtml(t.artist)}</div>
                    </div>
                </div>
                <button class="btn btn-primary btn-sm" onclick="spinQueuedDisc(${absIdx})" style="font-size: 0.72rem; padding: 0.2rem 0.6rem; background: linear-gradient(135deg, rgb(244, 144, 44), #d97706); color: #000; font-weight: 700; border: none;">
                    ▶ Spin Disc
                </button>
            </div>
        `;
    }).join('');
}

function spinQueuedDisc(targetIndex) {
    if (!playbackQueue || !playbackQueue[targetIndex]) return;
    queueIndex = targetIndex;
    const tr = playbackQueue[queueIndex];
    const aud = getActiveDeckAudio();
    aud.src = tr.stream_url;
    aud.play().then(() => {
        updateTrackMetadataDisplay(tr);
        renderRackDiscsQueue();
        recordSongPlayTelemetry(tr, activeDeck);
        showToast(`💿 Spinning disc: ${tr.title}`);
    });
}

function clearPlaybackQueue() {
    playbackQueue = [];
    queueIndex = 0;
    renderRackDiscsQueue();
    showToast('Playback queue cleared');
}
