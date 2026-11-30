function openModal(track) {
    currentModalTrack = track;
    document.getElementById('modalSongTitle').textContent = track['Song Title'];
    document.getElementById('modalArtist').textContent = track['Artist'];
    document.getElementById('modalAlbum').textContent = track['Album'] || 'Unknown Album';
    document.getElementById('modalStatus').textContent = track['Status'];
    document.getElementById('modalStatus').className = `status-tag ${getStatusClass(track['Status'])}`;
    document.getElementById('modalCategory').textContent = track['Category'] || 'Music';
    document.getElementById('modalGDrivePath').textContent = track['GDrive Path'] || 'Not in Google Drive';
    document.getElementById('modalHDDPath').textContent = track['HDD Path'] || 'Not in Local HDD';
    document.getElementById('modalManagedBy').textContent = 'ADDED BY MUSIC LIBRARY MANAGER';
    
    document.getElementById('modalMBResult').style.display = 'none';
    const ci = document.getElementById('modalColorInfo');
    if (ci) ci.style.display = 'none';            // only the artwork browser fills it (showModalColorInfo)
    document.getElementById('trackModal').style.display = 'flex';
}

function closeModal() {
    document.getElementById('trackModal').style.display = 'none';
}

async function lookupCurrentModalMB() {
    if (!currentModalTrack) return;
    const btn = document.getElementById('btnModalMBLookup');
    const resDiv = document.getElementById('modalMBResult');
    btn.innerHTML = `<span class="spinner"></span> Querying MusicBrainz...`;
    btn.disabled = true;

    try {
        const res = await fetch('/api/musicbrainz/lookup', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                artist: currentModalTrack['Artist'],
                title: currentModalTrack['Song Title'],
                album: currentModalTrack['Album']
            })
        });
        const data = await res.json();
        const rec = data.recording || {};
        
        resDiv.style.display = 'block';
        if (rec.found) {
            resDiv.innerHTML = `
                <div style="background: rgba(56, 189, 248, 0.1); border: 1px solid rgba(56, 189, 248, 0.3); padding: 0.75rem; border-radius: 6px;">
                    <div style="color: var(--accent-blue); font-weight: 600;">&check; Matched: ${escapeHtml(rec.title)} by ${escapeHtml(rec.artist)}</div>
                    <div style="margin-top: 0.25rem;">Album: <strong>${escapeHtml(rec.album || 'Unknown')}</strong> | Release Year: <strong>${escapeHtml(rec.release_date || 'N/A')}</strong></div>
                    <div style="margin-top: 0.25rem; font-size: 0.75rem; color: var(--text-muted);">MBID: ${rec.recording_mbid} (${rec.cached ? 'from SQLite cache' : 'live API query'})</div>
                </div>
            `;
        } else {
            resDiv.innerHTML = `<div style="color: var(--accent-orange);">&cross; No exact recording match on MusicBrainz.</div>`;
        }
    } catch (e) {
        resDiv.innerHTML = `<div style="color: var(--accent-red);">Error connecting to API.</div>`;
    } finally {
        btn.innerHTML = `&Search; Query MusicBrainz for this track`;
        btn.disabled = false;
        fetchSummary();
    }
}

async function inlineMBLookup(artist, title) {
    document.getElementById('mbArtistInput').value = artist;
    document.getElementById('mbTitleInput').value = title;
    switchTab('musicbrainz');
    runManualMBSearch();
}

async function runManualMBSearch() {
    const artist = document.getElementById('mbArtistInput').value;
    const title = document.getElementById('mbTitleInput').value;
    const btn = document.getElementById('btnMBSearch');
    const box = document.getElementById('mbResultBox');

    if (!title) return toast('Please enter at least a song title.', { type: 'warn' });

    btn.innerHTML = `<span class="spinner"></span> Searching...`;
    btn.disabled = true;

    try {
        const res = await fetch('/api/musicbrainz/lookup', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ artist, title })
        });
        const data = await res.json();
        const rec = data.recording || {};

        box.style.display = 'block';
        document.getElementById('mbResTitle').textContent = rec.title || title;
        document.getElementById('mbResArtist').textContent = rec.artist || artist;
        document.getElementById('mbResAlbum').textContent = rec.album || 'Not specified';
        document.getElementById('mbResDate').textContent = rec.release_date || 'N/A';
        
        const mbidLink = document.getElementById('mbResMBID');
        if (rec.recording_mbid) {
            mbidLink.textContent = rec.recording_mbid;
            mbidLink.href = `https://musicbrainz.org/recording/${rec.recording_mbid}`;
        } else {
            mbidLink.textContent = 'None';
            mbidLink.href = '#';
        }

        document.getElementById('mbResBadge').textContent = rec.cached ? 'Loaded from Cache' : 'Fetched Live';
        document.getElementById('mbResBadge').className = rec.cached ? 'status-tag status-both' : 'status-tag status-gdrive';

        const tagsDiv = document.getElementById('mbResTags');
        tagsDiv.innerHTML = (rec.genres || []).map(g => `<span class="tag-pill">${escapeHtml(g)}</span>`).join('') || '<span style="color: var(--text-muted); font-size: 0.75rem;">No tags</span>';

        fetchSummary();
    } catch (err) {
        toast('Error querying MusicBrainz API', { type: 'error' });
    } finally {
        btn.innerHTML = `Lookup on MusicBrainz`;
        btn.disabled = false;
    }
}

async function startBatchEnrichment(limit) {
    try {
        const res = await fetch('/api/musicbrainz/batch_enrich', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ limit })
        });
        pollBatchStatus();
    } catch (e) {
        toast('Failed to start batch enrichment', { type: 'error' });
    }
}

async function pollBatchStatus() {
    try {
        const res = await fetch('/api/musicbrainz/batch_status');
        const data = await res.json();
        const job = data.batch_job || {};
        const text = document.getElementById('batchStatusText');
        const pContainer = document.getElementById('batchProgressContainer');
        const pBar = document.getElementById('batchProgressBar');

        if (job.running) {
            pContainer.style.display = 'block';
            const pct = job.total ? Math.round((job.completed / job.total) * 100) : 0;
            pBar.style.width = `${pct}%`;
            text.textContent = `Enriching (${job.completed}/${job.total}): ${job.current_item}`;
        } else {
            if (job.total > 0 && job.completed >= job.total) {
                text.textContent = `Completed batch of ${job.total} tracks!`;
                pBar.style.width = '100%';
                setTimeout(() => { pContainer.style.display = 'none'; }, 4000);
            }
        }
    } catch (e) {}
}
