let consoleLogsVisible = false;
function toggleConsoleLogs() {
    consoleLogsVisible = !consoleLogsVisible;
    const container = document.getElementById('liveConsoleContainer');
    if (container) container.style.display = consoleLogsVisible ? 'block' : 'none';
    const btn = document.getElementById('btnToggleConsole');
    if (btn) btn.textContent = consoleLogsVisible ? '📟 Hide Logs' : '📟 Logs';
    App.status.wantLogs(consoleLogsVisible);       // log tails ride along on /api/status only while visible
}

// ==============================================================================
// High-Density Micro Status Slideshow Controller (Active-Only Tasks, 1/2 Size)
// ==============================================================================
let currentStatsSlideIdx = 0;
let lastKnownLiveActivity = null;

// skip the DOM write when the slide didn't change (idle: every 4 s tick produced the same HTML)
function setSlideHtml(el, html) {
    if (el._slideHtml === html) return;
    el._slideHtml = html;
    el.innerHTML = html;
}

function renderStatsSlideshow() {
    const container = document.getElementById('statsSlideshowContainer');
    if (!container) return;

    const data = lastKnownLiveActivity || {};
    const c = data.crawler || {};
    const dl = data.downloader || {};
    const art = data.artwork || {};
    const w = data.worker || {};

    const activeSlides = [];

    // 1. Crawler: active only if running and not idle
    if (c.running && c.current_track && c.current_track !== 'Idle' && c.current_track !== 'Idle / Waiting') {
        activeSlides.push({
            id: 'crawler',
            title: 'Crawler',
            dot: 'green',
            badge: `PID ${c.pid || 'MB'}`,
            badgeClass: 'badge-active',
            percent: c.percent || 0,
            counts: `${(c.analyzed || 0).toLocaleString()} / ${(c.total_songs || 0).toLocaleString()} (${c.percent || 0}%)`,
            rate: c.rate || '~52 req/min',
            current: c.current_track,
            tab: 'musicbrainz'
        });
    }

    // 2. Download Manager: active only when downloading
    if (dl.running) {
        activeSlides.push({
            id: 'downloader',
            title: 'Downloader',
            dot: 'orange',
            badge: 'Downloading',
            badgeClass: 'badge-crawl',
            percent: dl.percent || 0,
            counts: `${dl.downloaded_count || 0} / ${dl.total_count || 0} tracks (${dl.percent || 0}%)`,
            rate: dl.source || 'Offline MP3',
            current: dl.current_track || 'Downloading stream...',
            tab: 'cbc_playlogs'
        });
    }

    // 3. Album Artwork Scanner: active only when scanning
    if (art.running) {
        const artPct = art.total_folders > 0 ? Math.round((art.done_folders / art.total_folders) * 100) : 0;
        activeSlides.push({
            id: 'artwork',
            title: 'Art Ingestion',
            dot: 'pink',
            badge: 'Scanning',
            badgeClass: 'badge-active',
            percent: artPct,
            counts: `${(art.total_covers || 0).toLocaleString()} covers (${artPct}%)`,
            rate: `${art.done_folders || 0}/${art.total_folders || 0} dirs`,
            current: (art.current || 'Scanning folder artwork...').split('/').slice(-2).join(' / '),
            tab: 'artwork'
        });
    }

    // 4. Mover Pipeline: only if running with an active job (IDLE IS NEVER DISPLAYED)
    if (w.running && w.current_job) {
        activeSlides.push({
            id: 'mover',
            title: 'Cloud Mover',
            dot: 'blue',
            badge: w.pipeline_step || 'Processing',
            badgeClass: 'badge-active',
            percent: 50,
            counts: 'Active Job',
            rate: w.pipeline_step || 'Moving',
            current: `[#${w.current_job.id}] ${w.current_job.raw_artist || ''} - ${w.current_job.raw_title || ''}`,
            tab: 'queue'
        });
    }

    // If ALL engines are idle: show sleek 1-line idle status (nothing idle takes up big cards!)
    if (activeSlides.length === 0) {
        setSlideHtml(container, `
            <div style="display: flex; align-items: center; justify-content: space-between; height: 100%; padding: 0 0.2rem;">
                <div style="display: flex; align-items: center; gap: 0.45rem;">
                    <span class="pulse-dot" style="background: #475569; box-shadow: none;"></span>
                    <span style="font-size: 0.72rem; color: #94a3b8; font-weight: 600;">All Systems Idle</span>
                </div>
                <span class="micro-status-badge badge-idle" style="font-size: 0.58rem;">Standby</span>
            </div>
        `);
        return;
    }

    const slideIdx = currentStatsSlideIdx % activeSlides.length;
    const s = activeSlides[slideIdx];

    let dotsHtml = '';
    if (activeSlides.length > 1) {
        dotsHtml = `
            <div style="display: flex; gap: 3px; align-items: center;" title="Slideshow (${slideIdx + 1} of ${activeSlides.length})">
                ${activeSlides.map((_, i) => `
                    <span onclick="setStatsSlide(${i}, event)" style="width: ${i === slideIdx ? '9px' : '4px'}; height: 4px; border-radius: 2px; background: ${i === slideIdx ? 'rgb(244, 144, 44)' : 'rgba(255,255,255,0.2)'}; cursor: pointer; transition: all 0.2s;"></span>
                `).join('')}
            </div>
        `;
    }

    setSlideHtml(container, `
        <div style="display: flex; flex-direction: column; justify-content: space-between; height: 100%; cursor: pointer;" onclick="switchTab('${s.tab}')" title="Click to open ${s.title} tab (${slideIdx + 1}/${activeSlides.length})">
            <div style="display: flex; justify-content: space-between; align-items: center; font-size: 0.68rem; font-weight: 600;">
                <div style="display: flex; align-items: center; gap: 0.35rem; color: #e2e8f0;">
                    <span class="pulse-dot ${s.dot}"></span>
                    <span>${s.title}</span>
                </div>
                <div style="display: flex; align-items: center; gap: 0.35rem;">
                    ${dotsHtml}
                    <span class="micro-status-badge ${s.badgeClass}">${s.badge}</span>
                </div>
            </div>
            <div style="width: 100%; height: 3px; background: rgba(255, 255, 255, 0.08); border-radius: 2px; overflow: hidden; margin: 0.15rem 0;">
                <div style="height: 100%; width: ${s.percent}%; background: linear-gradient(90deg, #f4902c, #fbbf24); transition: width 0.3s ease;"></div>
            </div>
            <div style="display: flex; justify-content: space-between; align-items: center; font-size: 0.62rem; color: #94a3b8; font-family: var(--font-mono);">
                <span>${s.counts}</span>
                <span style="color: #64748b;">${s.rate}</span>
            </div>
            <div style="font-size: 0.6rem; color: #cbd5e1; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; font-style: italic;" title="${escapeHtml(s.current)}">
                ${escapeHtml(s.current)}
            </div>
        </div>
    `);
}

function setStatsSlide(idx, event) {
    if (event) event.stopPropagation();
    currentStatsSlideIdx = idx;
    renderStatsSlideshow();
}

function advanceStatsSlideshow() {
    currentStatsSlideIdx++;
    renderStatsSlideshow();
}

// Live activity comes from App.status 'live' (every 5 s, one request for the whole sidebar).
function pollLiveActivity() { App.status.refresh(); }
App.status.on('live', renderLiveActivity);
App.status.on('logs', renderConsoleLogs);

function renderConsoleLogs(data) {
    if (!consoleLogsVisible || !data) return;
    const cLog = document.getElementById('crawlerLogStream');
    const wLog = document.getElementById('workerLogStream');
    if (cLog && data.crawler_log) { cLog.textContent = data.crawler_log; cLog.scrollTop = cLog.scrollHeight; }
    if (wLog && data.worker_log) { wLog.textContent = data.worker_log; wLog.scrollTop = wLog.scrollHeight; }
}

function renderLiveActivity(data) {
    try {
        lastKnownLiveActivity = data;
        renderStatsSlideshow();

        // Crawler card update
        const c = data.crawler || {};
        const cBadge = document.getElementById('liveCrawlerBadge');
        const cDot = document.getElementById('sidebarCrawlerDot');
        if (cBadge) {
            if (c.running) {
                cBadge.textContent = `Running (PID ${c.pid})`;
                cBadge.className = 'micro-status-badge badge-active';
                if (cDot) cDot.className = 'pulse-dot green';
            } else {
                cBadge.textContent = 'Stopped';
                cBadge.className = 'micro-status-badge badge-idle';
                if (cDot) cDot.className = 'pulse-dot';
            }
        }
        const cTrack = document.getElementById('liveCrawlerTrack');
        if (cTrack) cTrack.textContent = c.current_track || 'Idle / Waiting';
        const cBar = document.getElementById('liveCrawlerBar');
        if (cBar) cBar.style.width = `${c.percent || 0}%`;
        const cCounts = document.getElementById('liveCrawlerCounts');
        if (cCounts) cCounts.textContent = `${(c.analyzed || 0).toLocaleString()} / ${(c.total_songs || 0).toLocaleString()} (${c.percent || 0}%)`;

        // Worker card update
        const w = data.worker || {};
        const wBadge = document.getElementById('liveWorkerBadge');
        if (wBadge) {
            if (w.running) {
                wBadge.textContent = `PID ${w.pid}`;
                wBadge.className = 'micro-status-badge badge-active';
            } else {
                wBadge.textContent = 'Idle / Waiting';
                wBadge.className = 'micro-status-badge badge-idle';
            }
        }
        const cur = w.current_job;
        const wTrack = document.getElementById('liveWorkerTrack');
        if (wTrack) {
            if (cur && cur.artist) {
                wTrack.textContent = `[#${cur.id}] ${cur.artist} - ${cur.title}`;
            } else {
                wTrack.textContent = 'No job actively running';
            }
        }

        // Reset step tags
        ['stepTag', 'stepUpload', 'stepVerify', 'stepDelete'].forEach(id => {
            const el = document.getElementById(id);
            if (el) el.style.opacity = '0.35';
        });
        const step = w.pipeline_step;
        if (step === 'tagging') { const el = document.getElementById('stepTag'); if (el) { el.style.opacity = '1'; el.style.color = '#f4902c'; } }
        else if (step === 'uploading') { const el = document.getElementById('stepUpload'); if (el) { el.style.opacity = '1'; el.style.color = '#c084fc'; } }
        else if (step === 'verifying') { const el = document.getElementById('stepVerify'); if (el) { el.style.opacity = '1'; el.style.color = '#4ade80'; } }
        else if (step === 'deleting') { const el = document.getElementById('stepDelete'); if (el) { el.style.opacity = '1'; el.style.color = '#f87171'; } }

        if (data.crawler_log || data.worker_log) renderConsoleLogs(data);
    } catch(e) {}
}
