// one-shot refresh after Start / Stop; the live state comes from App.status 'covers'.
// (B-08: this used to POST /api/covers/start whenever the status said "stopped", so Stop could never stop it.)
async function pollCoverWorker() {
    try { renderCoverWorker(await (await fetch('/api/covers/status')).json()); } catch (e) {}
    App.status.refresh();
}
App.status.on('covers', renderCoverWorker);

function renderCoverWorker(st) {
    try {
        const badge = document.getElementById('liveCoverBadge');
        if (badge) {
            badge.textContent = st.running ? 'Active' : 'Stopped';
            badge.className = `micro-status-badge ${st.running ? 'badge-active' : 'badge-idle'}`;
            badge.title = 'Artwork Daemon: Continuous Background Ingestion into PostgreSQL BYTEA';
        }
        const btnRun = document.getElementById('btnCoverRun');
        const btnStop = document.getElementById('btnCoverStop');
        if (btnRun) btnRun.style.display = st.running ? 'none' : 'inline-block';
        if (btnStop) btnStop.style.display = st.running ? 'inline-block' : 'none';

        const btnTabRun = document.getElementById('btnArtworkTabRun');
        if (btnTabRun) {
            btnTabRun.textContent = st.running ? '■ Stop Scanner' : '▶ Start Artwork Scanner';
            btnTabRun.className = st.running ? 'btn btn-secondary btn-sm' : 'btn btn-primary btn-sm';
        }

        const trackEl = document.getElementById('liveCoverTrack');
        if (trackEl) {
            trackEl.textContent = st.running ? (st.current || '').split('/').slice(-2).join(' / ') : (st.last_updated ? 'Last run ' + st.last_updated : 'Idle');
            trackEl.title = st.current || (st.last_updated ? 'Last run ' + st.last_updated : '');
        }
        const countsEl = document.getElementById('liveCoverCounts');
        if (countsEl) {
            const totalCovers = (st.album_covers_on_disk || 0) + (st.song_covers_on_disk || 0);
            countsEl.textContent = `${totalCovers.toLocaleString()} covers`;
            countsEl.title = `${st.done_folders || 0} / ${st.total_folders || 0} folders scanned, ${st.album_covers_on_disk || 0} album covers, ${st.song_covers_on_disk || 0} song covers, ${st.no_artwork || 0} without art`;
        }

        const totalCovers = (st.album_covers_on_disk || 0) + (st.song_covers_on_disk || 0);
        const artBadge = document.getElementById('countArtworkBadge');
        if (artBadge && totalCovers > 0) artBadge.textContent = totalCovers.toLocaleString();
    } catch (e) {}
}

async function startCoverWorker() {
    await fetch('/api/covers/start', { method: 'POST' });
    setTimeout(pollCoverWorker, 600);
}

async function stopCoverWorker() {
    await fetch('/api/covers/stop', { method: 'POST' });
    setTimeout(pollCoverWorker, 600);
}

function toggleCoverWorker() {
    const badge = document.getElementById('liveCoverBadge');
    if (badge && (badge.textContent === 'Active' || badge.textContent === 'Running')) stopCoverWorker();
    else startCoverWorker();
}
