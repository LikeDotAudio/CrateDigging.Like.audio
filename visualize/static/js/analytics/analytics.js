async function loadComprehensiveAnalytics() {
    try {
        const res = await fetch('/api/analytics/comprehensive');
        const data = await res.json();
        if (data.status === 'ok' && data.analytics) {
            comprehensiveAnalyticsCache = data.analytics;
            renderComprehensiveAnalytics(data.analytics);
        } else {
            console.error("Failed loading analytics:", data);
        }
    } catch (e) {
        console.error("Error loading comprehensive analytics:", e);
    }
}

function renderComprehensiveAnalytics(a) {
    if (!a) return;
    const f = a.funnel || {};
    const s = a.spatial || {};
    const val = a.valuation || {};
    const son = a.sonic || {};
    const chrono = a.chronological || {};
    const art = a.artwork || {};
    const phys = a.physical_telemetry || {};
    const beh = a.behavioral || {};

    // 1. Top KPI Grid
    const topCards = document.getElementById('analyticsTopCards');
    if (topCards) {
        topCards.innerHTML = `
            <div style="background: rgba(14, 14, 18, 0.7); border: 1px solid rgba(245, 158, 11, 0.4); border-radius: 8px; padding: 1rem;">
                <div style="font-size: 0.75rem; color: #fbbf24; text-transform: uppercase; font-weight: 700; display: flex; align-items: center; gap: 0.3rem;">
                    <span>👑 Provenance Wins</span>
                </div>
                <div style="font-size: 1.6rem; font-weight: 800; color: #fbbf24; margin: 0.25rem 0;">${(f.vinyl_wins || 0).toLocaleString()} Works</div>
                <div style="font-size: 0.75rem; color: var(--text-secondary);">100% Provenance Champion across ${s.total_vinyl || 952} physical LPs</div>
            </div>
            <div style="background: rgba(14, 14, 18, 0.7); border: 1px solid rgba(56, 189, 248, 0.4); border-radius: 8px; padding: 1rem;">
                <div style="font-size: 0.75rem; color: #38bdf8; text-transform: uppercase; font-weight: 700; display: flex; align-items: center; gap: 0.3rem;">
                    <span>💎 Lossless Masters</span>
                </div>
                <div style="font-size: 1.6rem; font-weight: 800; color: #38bdf8; margin: 0.25rem 0;">${(f.lossless_mothers || 0).toLocaleString()} Works</div>
                <div style="font-size: 0.75rem; color: var(--text-secondary);">FLAC / WAV / AIFF (1,411 kbps+ studio master grade)</div>
            </div>
            <div style="background: rgba(14, 14, 18, 0.7); border: 1px solid rgba(74, 222, 128, 0.4); border-radius: 8px; padding: 1rem;">
                <div style="font-size: 0.75rem; color: #4ade80; text-transform: uppercase; font-weight: 700; display: flex; align-items: center; gap: 0.3rem;">
                    <span>🚀 320k CBR Masters</span>
                </div>
                <div style="font-size: 1.6rem; font-weight: 800; color: #4ade80; margin: 0.25rem 0;">${(f.high_320_mothers || 0).toLocaleString()} Works</div>
                <div style="font-size: 0.75rem; color: var(--text-secondary);">Constant 320 kbps high fidelity broadcast archive</div>
            </div>
            <div style="background: rgba(14, 14, 18, 0.7); border: 1px solid rgba(192, 132, 252, 0.4); border-radius: 8px; padding: 1rem;">
                <div style="font-size: 0.75rem; color: #c084fc; text-transform: uppercase; font-weight: 700; display: flex; align-items: center; gap: 0.3rem;">
                    <span>☁️ Cloud Masters</span>
                </div>
                <div style="font-size: 1.6rem; font-weight: 800; color: #c084fc; margin: 0.25rem 0;">${(f.gdrive_mothers || 0).toLocaleString()} Tracks</div>
                <div style="font-size: 0.75rem; color: var(--text-secondary);">Google Drive & YouTube streaming archives</div>
            </div>
            <div style="background: rgba(14, 14, 18, 0.7); border: 1px solid rgba(251, 146, 60, 0.4); border-radius: 8px; padding: 1rem;">
                <div style="font-size: 0.75rem; color: #fb923c; text-transform: uppercase; font-weight: 700; display: flex; align-items: center; gap: 0.3rem;">
                    <span>📻 Playback Duration</span>
                </div>
                <div style="font-size: 1.6rem; font-weight: 800; color: #fb923c; margin: 0.25rem 0;">${(son.total_hours || 0).toLocaleString()} Hours</div>
                <div style="font-size: 0.75rem; color: var(--text-secondary);">${son.total_days || 0} days continuous playback (avg ${son.avg_duration_str || '3m 35s'})</div>
            </div>
        `;
    }

    // 2. Fidelity Funnel Bars
    const totalWorks = f.total_works || 66129;
    const funnelContainer = document.getElementById('analyticsFunnelContainer');
    if (funnelContainer) {
        const stages = [
            { name: 'Physical Vinyl Records (Provenance Rule: Always Wins)', count: f.vinyl_wins || 1663, color: '#fbbf24', icon: '📀', note: '100% Provenance Priority' },
            { name: 'Lossless Digital Audio Masters (FLAC / WAV / AIFF)', count: f.lossless_mothers || 2943, color: '#38bdf8', icon: '💎', note: 'Bit-perfect studio dynamic range' },
            { name: '320k High-Bitrate MP3 Masters (Constant 320 kbps)', count: f.high_320_mothers || 1374, color: '#4ade80', icon: '🚀', note: 'Max bitrate MP3 masters' },
            { name: 'Standard Local Audio Files (256k / 192k / 128k MP3 & AAC)', count: f.standard_mp3_mothers || 8170, color: '#94a3b8', icon: '🎵', note: 'Everyday listening bitrates' },
            { name: 'Cloud Masters & Google Drive Remote Archive', count: f.gdrive_mothers || 49239, color: '#c084fc', icon: '☁️', note: 'Preserved in cloud backup' }
        ];

        funnelContainer.innerHTML = stages.map(st => {
            const pct = Math.max(2, Math.round((st.count / totalWorks) * 100));
            return `
                <div style="background: rgba(14, 14, 18, 0.4); border-radius: 8px; padding: 0.65rem 0.85rem; border: 1px solid rgba(255,255,255,0.06);">
                    <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 0.35rem; font-size: 0.82rem;">
                        <div style="display: flex; align-items: center; gap: 0.45rem;">
                            <span>${st.icon}</span>
                            <strong style="color: #f8fafc;">${st.name}</strong>
                        </div>
                        <div style="display: flex; align-items: center; gap: 0.75rem;">
                            <span style="font-size: 0.75rem; color: var(--text-muted);">${st.note}</span>
                            <span style="font-family: var(--font-mono); font-weight: 700; color: ${st.color};">${st.count.toLocaleString()} works (${((st.count / totalWorks) * 100).toFixed(1)}%)</span>
                        </div>
                    </div>
                    <div style="height: 10px; background: rgba(255,255,255,0.06); border-radius: 5px; overflow: hidden;">
                        <div style="width: ${pct}%; height: 100%; background: ${st.color}; border-radius: 5px; transition: width 0.8s ease;"></div>
                    </div>
                </div>
            `;
        }).join('');
    }

    // Bitrate group chips
    const bitrateChips = document.getElementById('analyticsBitrateChips');
    if (bitrateChips && a.bitrates) {
        bitrateChips.innerHTML = `
            <span style="font-size: 0.78rem; color: var(--text-muted); font-weight: 600;">Bitrate Resolution Tiers:</span>
            ${Object.entries(a.bitrates).map(([tier, count]) => `
                <span class="status-tag" style="background: rgba(255,255,255,0.05); border: 1px solid rgba(255,255,255,0.12); color: #e2e8f0; font-size: 0.73rem; padding: 0.2rem 0.5rem;">
                    <strong>${tier}</strong>: <span style="font-family: var(--font-mono); color: #38bdf8;">${count.toLocaleString()}</span>
                </span>
            `).join('')}
        `;
    }

    // 3. Spatial & Physical Physics
    const towerEl = document.getElementById('towerCountDisplay');
    if (towerEl) towerEl.textContent = `${s.tower_count || 421} LPs`;
    const credenzaEl = document.getElementById('credenzaCountDisplay');
    if (credenzaEl) credenzaEl.textContent = `${s.credenza_count || 531} LPs`;
    const totalVinylEl = document.getElementById('totalVinylDisplay');
    if (totalVinylEl) totalVinylEl.textContent = `${s.total_vinyl || 952} Physical Records`;

    // 16-Cubby Capacity Grid
    const shelvesGrid = document.getElementById('analyticsShelvesGrid');
    if (shelvesGrid && s.shelves_detail) {
        shelvesGrid.innerHTML = s.shelves_detail.map(sh => {
            const recCount = sh.record_count || 0;
            const capPct = Math.min(100, Math.round((recCount / 65) * 100));
            const unitColor = sh.unit === 'tower' ? '#fbbf24' : '#38bdf8';
            return `
                <div ${callAttrs('jumpToShelfSlot', [sh.shelf_id || '', 1])}
                     style="cursor: pointer; background: rgba(14, 14, 18, 0.6); border: 1px solid rgba(255,255,255,0.1); border-radius: 6px; padding: 0.55rem; transition: all 0.2s ease;"
                     onmouseover="this.style.borderColor='${unitColor}'; this.style.transform='translateY(-2px)';"
                     onmouseout="this.style.borderColor='rgba(255,255,255,0.1)'; this.style.transform='none';"
                     title="Click to jump to ${escapeHtml(sh.shelf_id)} in Records view">
                    <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 0.25rem;">
                        <strong style="color: ${unitColor}; font-size: 0.78rem;">${escapeHtml(sh.shelf_id)}</strong>
                        <span style="font-size: 0.65rem; color: var(--text-muted);">${sh.unit === 'tower' ? 'Tower' : 'Cred'}</span>
                    </div>
                    <div style="font-size: 1rem; font-weight: 700; color: #f8fafc; font-family: var(--font-mono);">${recCount} LPs</div>
                    <div style="height: 4px; background: rgba(255,255,255,0.1); border-radius: 2px; overflow: hidden; margin-top: 0.35rem;">
                        <div style="width: ${capPct}%; height: 100%; background: ${unitColor};"></div>
                    </div>
                    <div style="font-size: 0.65rem; color: var(--text-muted); margin-top: 0.2rem; text-align: right;">${capPct}% capacity</div>
                </div>
            `;
        }).join('');
    }

    // Formats and Speeds
    const formatSpeedsList = document.getElementById('analyticsFormatSpeedsList');
    if (formatSpeedsList && phys.format_speeds) {
        formatSpeedsList.innerHTML = Object.values(phys.format_speeds).map(fs => `
            <div style="display: flex; justify-content: space-between; align-items: center; font-size: 0.8rem; padding: 0.35rem 0.5rem; background: rgba(255,255,255,0.02); border-radius: 4px;">
                <span style="color: #f1f5f9;">${fs.format}</span>
                <span style="font-family: var(--font-mono); font-weight: 600; color: #f472b6;">${fs.count} (${fs.pct}%)</span>
            </div>
        `).join('');
    }

    // Pressing Plants
    const plantsList = document.getElementById('analyticsPressingPlantsList');
    if (plantsList && phys.pressing_plants) {
        plantsList.innerHTML = phys.pressing_plants.map(p => `
            <div style="display: flex; justify-content: space-between; align-items: center; font-size: 0.78rem; padding: 0.3rem 0.4rem; background: rgba(255,255,255,0.02); border-radius: 4px;">
                <span style="color: #cbd5e1; max-width: 70%; white-space: nowrap; overflow: hidden; text-overflow: ellipsis;" title="${escapeHtml(p.plant)}">${escapeHtml(p.plant)}</span>
                <span style="font-family: var(--font-mono); font-weight: 600; color: #38bdf8;">${p.count} (${p.pct}%)</span>
            </div>
        `).join('');
    }

    // Grading Spread
    const gradingList = document.getElementById('analyticsGradingList');
    if (gradingList && phys.grading) {
        gradingList.innerHTML = Object.values(phys.grading).map(g => `
            <div style="padding: 0.4rem 0.55rem; background: rgba(255,255,255,0.02); border-radius: 4px; font-size: 0.78rem;">
                <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 0.15rem;">
                    <strong style="color: #4ade80;">${escapeHtml(g.label)}</strong>
                    <span style="font-family: var(--font-mono); font-weight: 700;">${escapeHtml(String(g.count))} (${escapeHtml(String(g.pct))}%)</span>
                </div>
                <div style="font-size: 0.7rem; color: var(--text-muted);">${escapeHtml(g.action)}</div>
            </div>
        `).join('');
    }

    // Chronological: Decades Histogram
    const decadesHist = document.getElementById('analyticsDecadesHistogram');
    if (decadesHist && chrono.decades) {
        const maxVal = Math.max(...Object.values(chrono.decades), 1);
        decadesHist.innerHTML = Object.entries(chrono.decades).map(([dec, count]) => {
            const barPct = Math.round((count / maxVal) * 100);
            return `
                <div style="display: flex; align-items: center; gap: 0.5rem; font-size: 0.78rem;">
                    <span style="width: 75px; color: var(--text-secondary); font-family: var(--font-mono);">${escapeHtml(String(dec))}</span>
                    <div style="flex: 1; height: 8px; background: rgba(255,255,255,0.06); border-radius: 4px; overflow: hidden;">
                        <div style="width: ${barPct}%; height: 100%; background: #c084fc; border-radius: 4px;"></div>
                    </div>
                    <span style="width: 55px; text-align: right; font-family: var(--font-mono); color: #f8fafc;">${count.toLocaleString()}</span>
                </div>
            `;
        }).join('');
    }

    // Pressing Delta
    const deltaList = document.getElementById('analyticsPressingDeltaList');
    if (deltaList && chrono.pressing_delta) {
        deltaList.innerHTML = Object.values(chrono.pressing_delta).map(d => `
            <div style="padding: 0.45rem 0.6rem; background: rgba(255,255,255,0.02); border-radius: 4px; font-size: 0.78rem; display: flex; justify-content: space-between; align-items: center;">
                <span style="color: #e2e8f0;">${escapeHtml(d.label)}</span>
                <span style="font-family: var(--font-mono); font-weight: 700; color: #fbbf24;">${escapeHtml(String(d.count))} (${escapeHtml(String(d.pct))}%)</span>
            </div>
        `).join('');
    }

    // Mastering Engineers
    const engList = document.getElementById('analyticsEngineersList');
    if (engList && chrono.mastering_engineers) {
        engList.innerHTML = chrono.mastering_engineers.map(e => `
            <span class="status-tag" style="background: rgba(192, 132, 252, 0.15); border: 1px solid rgba(192, 132, 252, 0.3); color: #e9d5ff; font-size: 0.72rem;" title="${escapeHtml(e.facility)}">
                <strong>${escapeHtml(e.name)}</strong>: ${e.records} LPs
            </span>
        `).join('');
    }

    // Labels List
    const labelsList = document.getElementById('analyticsLabelsList');
    if (labelsList && chrono.labels) {
        labelsList.innerHTML = chrono.labels.map(l => `
            <div style="display: flex; justify-content: space-between; align-items: center; font-size: 0.78rem; padding: 0.35rem 0.5rem; background: rgba(255,255,255,0.02); border-radius: 4px;">
                <span style="color: #f1f5f9; max-width: 70%; white-space: nowrap; overflow: hidden; text-overflow: ellipsis;">${escapeHtml(l.label)}</span>
                <span style="font-family: var(--font-mono); color: #38bdf8; font-weight: 700;">${l.count} LPs</span>
            </div>
        `).join('');
    }

    // Valuation
    const valLow = document.getElementById('valLowDisplay');
    if (valLow) valLow.textContent = `$${(val.estimated_low || 8092).toLocaleString()}`;
    const valMed = document.getElementById('valMedianDisplay');
    if (valMed) valMed.textContent = `$${(val.estimated_median || 17612).toLocaleString()}`;
    const valHigh = document.getElementById('valHighDisplay');
    if (valHigh) valHigh.textContent = `$${(val.estimated_high || 36176).toLocaleString()}`;
    const valPareto = document.getElementById('valParetoDisplay');
    if (valPareto) valPareto.textContent = `Top ${val.pareto_records || 190} LPs (~$${(val.pareto_value || 14090).toLocaleString()})`;

    // Artwork Colors List
    const colorsList = document.getElementById('analyticsArtworkColorsList');
    if (colorsList && art.colors) {
        const totalCovers = art.total_covers || 1029;
        colorsList.innerHTML = art.colors.map(col => {
            const colName = col.color_family || 'Other';
            const cCount = col.count || 0;
            const cPct = Math.round((cCount / totalCovers) * 100);
            const swatchMap = {
                'black': '#0f172a', 'white': '#f8fafc', 'red': '#ef4444', 'blue': '#3b82f6',
                'brown': '#854d0e', 'gray': '#64748b', 'orange': '#f97316', 'yellow': '#eab308',
                'green': '#22c55e', 'cyan': '#06b6d4', 'pink': '#ec4899', 'purple': '#a855f7'
            };
            const swatchHex = swatchMap[colName.toLowerCase()] || '#94a3b8';
            return `
                <div style="display: flex; align-items: center; gap: 0.5rem; font-size: 0.78rem;">
                    <div style="width: 14px; height: 14px; border-radius: 3px; background: ${swatchHex}; border: 1px solid rgba(255,255,255,0.2);"></div>
                    <span style="width: 70px; color: #e2e8f0; text-transform: capitalize;">${colName}</span>
                    <div style="flex: 1; height: 6px; background: rgba(255,255,255,0.06); border-radius: 3px; overflow: hidden;">
                        <div style="width: ${cPct}%; height: 100%; background: ${swatchHex};"></div>
                    </div>
                    <span style="width: 65px; text-align: right; font-family: var(--font-mono); color: var(--text-secondary);">${cCount} (${cPct}%)</span>
                </div>
            `;
        }).join('');
    }

    // Dust-to-needle ratio
    const dustList = document.getElementById('analyticsDustNeedleList');
    if (dustList && beh.dust_to_needle) {
        dustList.innerHTML = Object.values(beh.dust_to_needle).map(u => `
            <div style="display: flex; justify-content: space-between; align-items: center; font-size: 0.78rem; padding: 0.3rem 0.45rem; background: rgba(255,255,255,0.02); border-radius: 4px;">
                <span style="color: #cbd5e1;">${u.label}</span>
                <span style="font-family: var(--font-mono); font-weight: 700; color: #38bdf8;">${u.count} (${u.pct}%)</span>
            </div>
        `).join('');
    }
}

// ---- Musical Chronology & Pressing Delta Timeline Logic ----
let timelineDataCache = null;
let timelineCurrentEra = 'all';
let timelineCurrentFilter = '';
let timelineSearchDebounceTimer = null;
