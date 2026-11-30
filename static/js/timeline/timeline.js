async function loadTimeline() {
    const searchVal = (document.getElementById('timelineSearchInput') ? document.getElementById('timelineSearchInput').value : '').trim();
    const badge = document.getElementById('timelineCountBadge');
    if (badge) badge.textContent = "Loading...";

    try {
        const params = new URLSearchParams({
            era: timelineCurrentEra,
            filter: timelineCurrentFilter,
            search: searchVal,
            limit: '400'
        });
        const res = await fetch(`/api/timeline?${params.toString()}`);
        const data = await res.json();

        if (data.status === 'ok' && data.timeline) {
            timelineDataCache = data.timeline;
            renderTimeline(data.timeline);
        } else {
            console.error("Timeline load failed:", data);
        }
    } catch (e) {
        console.error("Error loading timeline:", e);
        const container = document.getElementById('timelineContainer');
        if (container) container.innerHTML = `<div style="text-align: center; color: var(--accent-red); padding: 2rem;">Failed to load timeline: ${escapeHtml(e.message)}</div>`;
    }
}

function setTimelineEra(eraId) {
    timelineCurrentEra = eraId;
    document.querySelectorAll('#timelineEraRibbon button').forEach(b => {
        b.classList.toggle('active', b.getAttribute('data-era') === eraId);
    });
    loadTimeline();
}

function setTimelineFilter(filterType) {
    timelineCurrentFilter = filterType;
    document.querySelectorAll('#timelineFilterChips button').forEach(b => {
        b.classList.toggle('active', b.getAttribute('data-filter') === filterType);
    });
    loadTimeline();
}

function debounceTimelineSearch() {
    if (timelineSearchDebounceTimer) clearTimeout(timelineSearchDebounceTimer);
    timelineSearchDebounceTimer = setTimeout(() => {
        loadTimeline();
    }, 300);
}

function renderTimeline(timeline) {
    if (!timeline) return;
    const container = document.getElementById('timelineContainer');
    const ribbon = document.getElementById('timelineEraRibbon');
    const countBadge = document.getElementById('timelineCountBadge');

    if (countBadge) {
        countBadge.textContent = `${(timeline.total_items || 0).toLocaleString()} Works Across Eras`;
    }

    // Render Era Ribbon
    if (ribbon && timeline.eras) {
        const eraCounts = timeline.era_counts || {};
        const allTotal = Object.values(eraCounts).reduce((a, b) => a + b, 0);

        let ribbonHTML = `
            <button class="pristine-chip ${timelineCurrentEra === 'all' ? 'active' : ''}" 
                    data-era="all" onclick="setTimelineEra('all')">
                🌍 All Eras (${allTotal})
            </button>
        `;

        ribbonHTML += timeline.eras.map(e => {
            const c = eraCounts[e.id] || 0;
            return `
                <button class="pristine-chip ${timelineCurrentEra === e.id ? 'active' : ''}" 
                        data-era="${escapeHtml(e.id)}" ${callAttrs('setTimelineEra', [e.id])}>
                    ${escapeHtml(e.name)} <span style="font-family: var(--font-mono); font-size: 0.72rem; opacity: 0.85;">(${c})</span>
                </button>
            `;
        }).join('');

        ribbon.innerHTML = ribbonHTML;
    }

    // Render Chronological Feed
    if (!container) return;
    const items = timeline.items || [];

    if (items.length === 0) {
        container.innerHTML = `
            <div style="text-align: center; color: var(--text-muted); padding: 3rem; background: rgba(10, 10, 14, 0.4); border-radius: 8px;">
                No albums or physical records match the selected era/filter criteria.
            </div>
        `;
        return;
    }

    // Group items by era
    const groups = {};
    for (const it of items) {
        if (!groups[it.era_id]) groups[it.era_id] = [];
        groups[it.era_id].push(it);
    }

    let feedHTML = '';
    for (const era of timeline.eras) {
        const eraItems = groups[era.id];
        if (!eraItems || eraItems.length === 0) continue;

        feedHTML += `
            <div class="timeline-era-block" style="display: flex; flex-direction: column; gap: 0.85rem;">
                <!-- Era Divider Header -->
                <div style="background: linear-gradient(90deg, rgba(30, 41, 59, 0.85), rgba(15, 23, 42, 0.6)); border-left: 4px solid #38bdf8; border-radius: 6px; padding: 0.75rem 1rem; display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 0.5rem;">
                    <div>
                        <h3 style="font-size: 1.05rem; color: #f8fafc; margin: 0; display: flex; align-items: center; gap: 0.5rem;">
                            <span>${era.title}</span>
                            <span class="status-tag status-both" style="font-size: 0.68rem;">${era.years[0]}–${era.years[1]}</span>
                        </h3>
                        <div style="font-size: 0.75rem; color: var(--text-secondary); margin-top: 0.2rem;">${era.desc}</div>
                    </div>
                    <span style="font-family: var(--font-mono); font-size: 0.82rem; color: #38bdf8; font-weight: 700;">
                        ${eraItems.length} records in collection
                    </span>
                </div>

                <!-- Grid of Timeline Cards for this Era -->
                <div style="display: grid; grid-template-columns: repeat(auto-fill, minmax(320px, 1fr)); gap: 0.85rem;">
                    ${eraItems.map(it => {
                        const delta = it.delta_years || 0;
                        let deltaColor = '#fbbf24'; // Vintage
                        let deltaBadgeBg = 'rgba(245, 158, 11, 0.15)';
                        let deltaBorder = 'rgba(245, 158, 11, 0.4)';

                        if (it.delta_class === 'MID_PERIOD_REISSUE') {
                            deltaColor = '#38bdf8';
                            deltaBadgeBg = 'rgba(56, 189, 248, 0.15)';
                            deltaBorder = 'rgba(56, 189, 248, 0.4)';
                        } else if (it.delta_class === 'AUDIOPHILE_REMASTER') {
                            deltaColor = '#c084fc';
                            deltaBadgeBg = 'rgba(192, 132, 252, 0.15)';
                            deltaBorder = 'rgba(192, 132, 252, 0.4)';
                        }

                        const coverSrc = it.cover_id ? `/api/cover/${it.cover_id}` : '';
                        const coverEl = coverSrc 
                            ? `<img src="${coverSrc}" style="width: 54px; height: 54px; border-radius: 4px; object-fit: cover; background: #0a0a0d; border: 1px solid rgba(255,255,255,0.15);" alt="Album Jacket">`
                            : `<div style="width: 54px; height: 54px; border-radius: 4px; background: #121217; border: 1px solid rgba(255,255,255,0.1); display: flex; align-items: center; justify-content: center; font-size: 1.5rem;">💿</div>`;

                        const motherFmt = it.mother_copy && it.mother_copy.format ? it.mother_copy.format.toUpperCase() : '';
                        const motherBit = it.mother_copy && it.mother_copy.bitrate ? `${it.mother_copy.bitrate}k` : '';
                        const isLossless = it.mother_copy && it.mother_copy.source === 'LOCAL_LOSSLESS';

                        return `
                            <div style="background: rgba(14, 14, 18, 0.65); border: 1px solid rgba(255,255,255,0.08); border-radius: 8px; padding: 0.85rem; display: flex; gap: 0.75rem; transition: transform 0.2s ease, border-color 0.2s ease;"
                                 onmouseover="this.style.borderColor='${deltaColor}'; this.style.transform='translateY(-2px)';"
                                 onmouseout="this.style.borderColor='rgba(255,255,255,0.08)'; this.style.transform='none';">
                                
                                <!-- Artwork Thumbnail -->
                                <div>
                                    ${coverEl}
                                </div>

                                <!-- Card Info -->
                                <div style="flex: 1; min-width: 0; display: flex; flex-direction: column; justify-content: space-between;">
                                    <div>
                                        <!-- Chronological Delta Header -->
                                        <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 0.25rem; flex-wrap: wrap; gap: 0.3rem;">
                                            <div style="display: flex; align-items: center; gap: 0.35rem; font-family: var(--font-mono); font-size: 0.75rem; font-weight: 700;">
                                                <span style="color: #f8fafc;" title="Original Album Release Year">📅 ${it.release_year}</span>
                                                <span style="color: var(--text-muted);">➔</span>
                                                <span style="color: ${deltaColor};" title="Physical Vinyl Pressing Year">📀 ${it.pressing_year}</span>
                                            </div>
                                            <span style="background: ${deltaBadgeBg}; border: 1px solid ${deltaBorder}; color: ${deltaColor}; font-size: 0.65rem; padding: 0.1rem 0.35rem; border-radius: 4px; font-weight: 600;">
                                                +${delta}y ${it.delta_class === 'VINTAGE_ORIGINAL' ? 'Original' : it.delta_class === 'MID_PERIOD_REISSUE' ? 'Reissue' : 'Remaster'}
                                            </span>
                                        </div>

                                        <!-- Artist & Title -->
                                        <div style="font-weight: 700; color: #f8fafc; font-size: 0.88rem; white-space: nowrap; overflow: hidden; text-overflow: ellipsis;" title="${escapeHtml(it.title)}">
                                            ${escapeHtml(it.title)}
                                        </div>
                                        <div style="font-size: 0.78rem; color: var(--text-secondary); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; margin-bottom: 0.35rem;">
                                            ${escapeHtml(it.artist)}
                                        </div>

                                        <!-- Label & Catalog -->
                                        <div style="font-size: 0.7rem; color: var(--text-muted); font-family: var(--font-mono); margin-bottom: 0.4rem; white-space: nowrap; overflow: hidden; text-overflow: ellipsis;">
                                            ${escapeHtml(it.label)} ${it.catalog_number ? '• ' + escapeHtml(it.catalog_number) : ''}
                                        </div>
                                    </div>

                                    <!-- Card Footer: Clickable Shelf Location + Audio Preview -->
                                    <div style="display: flex; justify-content: space-between; align-items: center; border-top: 1px solid rgba(255,255,255,0.06); padding-top: 0.4rem; margin-top: 0.2rem;">
                                        <a href="javascript:void(0)" ${callAttrs('jumpToShelfSlot', [it.shelf_id || '', it.position])}
                                           class="clickable-shelf-link" style="color: #fbbf24; font-size: 0.74rem; font-weight: 700; font-family: var(--font-mono);"
                                           title="Click to jump directly to this physical slot on ${escapeHtml(it.shelf_id)}">
                                            <span>📀 ${escapeHtml(it.shelf_id)}, #${it.position} ↗</span>
                                        </a>

                                        <div style="display: flex; align-items: center; gap: 0.35rem;">
                                            ${isLossless ? `<span class="fidelity-tag lossless" style="font-size: 0.65rem; padding: 0.1rem 0.35rem;" title="Lossless Audio Master">💎 ${motherFmt}</span>` : ''}
                                            ${it.mother_copy && it.mother_copy.work_id ? `
                                                <button class="btn btn-sm btn-secondary" style="font-size: 0.68rem; padding: 0.15rem 0.45rem;"
                                                        ${callAttrs('playPristineTrack', [it.mother_copy.work_id])} title="Play preview in persistent audio player">
                                                    ▶ Play
                                                </button>
                                            ` : ''}
                                        </div>
                                    </div>

                                </div>
                            </div>
                        `;
                    }).join('')}
                </div>
            </div>
        `;
    }

    container.innerHTML = feedHTML;
}

// ---- Tactile Spine Hover Card for Record Shelves ----
let spineHoverTimer = null;
function showSpineHoverCard(event, el) {
    if (spineHoverTimer) clearTimeout(spineHoverTimer);
    const card = document.getElementById('spineHoverCard');
    if (!card) return;

    let rec = null;
    try {
        const raw = el.getAttribute('data-rec');
        if (raw) rec = JSON.parse(raw);
    } catch (e) {
        console.error('Failed to parse spine data-rec', e);
    }
    if (!rec) return;

    const coverEl = document.getElementById('shcCover');
    const titleEl = document.getElementById('shcTitle');
    const artistEl = document.getElementById('shcArtist');
    const locEl = document.getElementById('shcLocation');
    const mbEl = document.getElementById('shcMbBadge');
    const metaLabel = document.getElementById('shcLabel');
    const metaConf = document.getElementById('shcConf');
    const spineTextEl = document.getElementById('shcSpineText');

    titleEl.textContent = rec.title || 'Unknown Title';
    titleEl.title = rec.title || 'Unknown Title';

    artistEl.textContent = rec.artist || 'Unknown Artist';
    artistEl.title = `Click to filter library by ${rec.artist || 'this artist'}`;
    artistEl.onclick = () => filterByArtist(rec.artist || '');

    locEl.textContent = `${rec.shelf} · Slot #${rec.position}`;

    if (rec.mb_enriched) {
        mbEl.style.display = 'inline-flex';
    } else {
        mbEl.style.display = 'none';
    }

    const labelCat = [rec.label, rec.catalog_number].filter(Boolean).join(' · ');
    metaLabel.textContent = labelCat || '12" LP Vinyl Record';
    metaConf.textContent = `Confidence: ${rec.confidence || '-'}`;

    spineTextEl.textContent = rec.spine_text ? `Spine: ${rec.spine_text}` : '';
    spineTextEl.style.display = rec.spine_text ? 'block' : 'none';

    if (rec.cover_url) {
        coverEl.src = rec.cover_url;
    } else {
        coverEl.src = `/api/record_store/sleeve_art?title=${encodeURIComponent(rec.title || 'Vinyl')}&artist=${encodeURIComponent(rec.artist || 'Record')}`;
    }

    const rect = el.getBoundingClientRect();
    card.style.display = 'block';
    card.style.opacity = '1';

    const cardWidth = 310;
    const cardHeight = card.offsetHeight || 135;

    let left = rect.left + (rect.width / 2) - (cardWidth / 2);
    let top = rect.top - cardHeight - 12;

    if (top < 10) {
        top = rect.bottom + 12;
    }
    if (left < 10) left = 10;
    if (left + cardWidth > window.innerWidth - 10) {
        left = window.innerWidth - cardWidth - 10;
    }

    card.style.left = `${Math.round(left)}px`;
    card.style.top = `${Math.round(top)}px`;
}

function hideSpineHoverCard() {
    if (spineHoverTimer) clearTimeout(spineHoverTimer);
    spineHoverTimer = setTimeout(() => {
        const card = document.getElementById('spineHoverCard');
        if (card) {
            card.style.display = 'none';
        }
    }, 180);
}
