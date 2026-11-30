async function pollWorkerStatus() {
    try {
        const res = await fetch('/api/queue/worker_status');
        const data = await res.json();
        workerRunning = data.running;
        const badge = document.getElementById('workerStatusBadge');
        const btn = document.getElementById('btnToggleWorker');
        if (badge && btn) {
            if (workerRunning) {
                badge.textContent = `Worker Running (PID ${data.pid})`;
                badge.className = 'status-tag status-both';
                btn.textContent = 'Stop Worker';
                btn.className = 'btn btn-secondary btn-sm';
            } else {
                badge.textContent = 'Worker Stopped';
                badge.className = 'status-tag status-hdd';
                btn.textContent = 'Start Worker';
                btn.className = 'btn btn-primary btn-sm';
            }
        }
    } catch(e) {}
}

async function toggleWorker() {
    const endpoint = workerRunning ? '/api/queue/stop_worker' : '/api/queue/start_worker';
    await fetch(endpoint, { method: 'POST' });
    setTimeout(() => {
        pollWorkerStatus();
        fetchQueueData();
    }, 1000);
}

async function enqueueMissingItunes() {
    const res = await fetch('/api/queue/enqueue_itunes', { method: 'POST' });
    const data = await res.json();
    toast(`Enqueued ${data.added} tracks into the work list!`, { type: 'ok' });
    fetchQueueData();
}

async function fetchQueueData() {
    try {
        const res = await fetch('/api/queue');
        const data = await res.json();
        const s = data.summary || {};
        
        document.getElementById('qTotal').textContent = (s.total || 0).toLocaleString();
        document.getElementById('qPending').textContent = (s.pending || 0).toLocaleString();
        document.getElementById('qProcessing').textContent = (s.processing || 0).toLocaleString();
        document.getElementById('qCompleted').textContent = (s.completed || 0).toLocaleString();
        document.getElementById('countQueue').textContent = (s.pending || 0).toLocaleString();

        const tbody = document.getElementById('queueTableBody');
        if (!tbody) return;
        const items = data.recent_items || [];
        tbody.innerHTML = items.map(item => `
            <tr>
                <td style="font-family: var(--font-mono); color: var(--text-muted);">#${item.id}</td>
                <td>
                    <strong>${escapeHtml(item.raw_title)}</strong>
                    <div style="font-size: 0.75rem; color: var(--text-secondary);">${escapeHtml(item.raw_artist)}</div>
                </td>
                <td>
                    ${item.canonical_artist ? `
                        <div style="color: var(--accent-blue); font-weight: 500;">${escapeHtml(item.canonical_artist)} &bull; ${escapeHtml(item.canonical_title)}</div>
                        <div style="font-size: 0.75rem; color: var(--text-muted);">${escapeHtml(item.canonical_album || '')} ${item.release_year ? '(' + item.release_year + ')' : ''}</div>
                    ` : '<span style="color: var(--text-muted);">Awaiting MusicBrainz Pass</span>'}
                </td>
                <td style="font-family: var(--font-mono);">${(item.size_bytes / (1024*1024)).toFixed(2)} MB</td>
                <td>
                    <span class="status-tag ${item.status === 'VERIFIED_DELETED' ? 'status-both' : (item.status === 'PROCESSING' ? 'status-gdrive' : (item.status === 'FAILED' ? 'status-hdd' : ''))}">
                        ${item.status === 'VERIFIED_DELETED' ? 'Confirmed & Deleted' : item.status}
                    </span>
                </td>
                <td style="font-size: 0.75rem; color: var(--text-muted); font-family: var(--font-mono);">
                    ${item.gdrive_verified_at ? '&check; ' + item.gdrive_verified_at : (item.error_message ? '&cross; ' + item.error_message : 'Pending')}
                </td>
            </tr>
        `).join('') || '<tr><td colspan="6" style="text-align: center; color: var(--text-muted);">Queue is currently empty. Click "+ Enqueue 83 Missing Tracks" to add jobs.</td></tr>';
    } catch(e) {}
}
