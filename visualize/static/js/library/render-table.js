function setRowsChunked(tbody, items, rowFn) {
    const token = ++rowsRenderToken;
    const first = 400, chunk = 1500;
    tbody.innerHTML = items.slice(0, first).map(rowFn).join('');
    let i = first;
    const step = () => {
        if (token !== rowsRenderToken || i >= items.length) return;
        tbody.insertAdjacentHTML('beforeend', items.slice(i, i + chunk).map(rowFn).join(''));
        i += chunk;
        setTimeout(step, 0);
    };
    setTimeout(step, 0);
}

function renderTable(data) {
    const items = data.items || [];
    currentPage = data.page || 1;
    totalPages = data.pages || 1;

    document.getElementById('pageIndicator').textContent = `Page ${currentPage} of ${totalPages}`;
    document.getElementById('pageInfo').textContent = `Showing ${items.length} of ${(data.total || 0).toLocaleString()} items`;
    document.getElementById('btnPrev').disabled = (currentPage <= 1);
    document.getElementById('btnNext').disabled = (currentPage >= totalPages);
    document.querySelector('.pagination-btns').style.display = (totalPages <= 1) ? 'none' : 'flex';

    const thead = document.getElementById('tableHead');
    const tbody = document.getElementById('tableBody');

    if (currentTab === 'master' || currentTab === 'audiobooks') {
        thead.innerHTML = `
            <tr>
                <th>Title</th>
                <th>Artist</th>
                <th>Album</th>
                <th>Status</th>
                <th>Cloud Size</th>
                <th>Local Size</th>
                <th>Action</th>
            </tr>
        `;
        setRowsChunked(tbody, items, t => `
            <tr>
                <td><strong>${escapeHtml(t['Song Title'])}</strong></td>
                <td>${escapeHtml(t['Artist'])}</td>
                <td style="color: var(--text-secondary);">${escapeHtml(t['Album'])}</td>
                <td><span class="status-tag ${getStatusClass(t['Status'])}">${t['Status']}</span></td>
                <td style="font-family: var(--font-mono);">${t['GDrive Size (MB)'] ? t['GDrive Size (MB)'] + ' MB' : '-'}</td>
                <td style="font-family: var(--font-mono);">${t['HDD Size (MB)'] ? t['HDD Size (MB)'] + ' MB' : '-'}</td>
                <td>
                    <div style="display: flex; gap: 0.35rem; align-items: center;">
                        ${(t['Status'] === 'In Both' || t['Status'] === 'Local Only' || t['HDD Path']) ? `
                            <button class="btn btn-sm btn-primary" style="font-size: 0.7rem; padding: 0.15rem 0.5rem; background: #10b981; border-color: #059669; font-weight: 600;"
                                    ${callAttrs('playAudioTrack', ['/api/audio/stream?path=' + encodeURIComponent(t['HDD Path'] || '') + '&title=' + encodeURIComponent(t['Song Title'] || '') + '&artist=' + encodeURIComponent(t['Artist'] || ''), t['Song Title'] || '', t['Artist'] || ''])}
                                    title="Play local audio file">▶ Play</button>
                        ` : ''}
                        <button class="btn btn-secondary btn-sm" onclick='openModal(${JSON.stringify(t).replace(/'/g, "&#39;")})'>Inspect</button>
                        <button class="btn btn-secondary btn-sm" ${callAttrs('viewLyrics', [t['Artist'] || '', t['Song Title'] || '', t['Album'] || ''])} title="View Lyrics">&sung; Lyrics</button>
                    </div>
                </td>
            </tr>
        `);
    } else if (currentTab === 'in_both') {
        thead.innerHTML = `
            <tr>
                <th>Artist</th>
                <th>Song Title</th>
                <th>Exact Match</th>
                <th>Cloud Path</th>
                <th>Local Path</th>
                <th>Action</th>
            </tr>
        `;
        setRowsChunked(tbody, items, t => `
            <tr>
                <td><strong>${escapeHtml(t['Artist'])}</strong></td>
                <td>${escapeHtml(t['Song Title'])}</td>
                <td>${t['Exact File Match'] ? '<span class="status-tag status-both">Bit-for-Bit</span>' : '<span class="status-tag" style="background: rgba(255,255,255,0.1)">Song Only</span>'}</td>
                <td><div class="path-preview" title="${escapeHtml(t['GDrive Path'])}">${escapeHtml(t['GDrive Path'])}</div></td>
                <td><div class="path-preview" title="${escapeHtml(t['HDD Path'])}">${escapeHtml(t['HDD Path'])}</div></td>
                <td>
                    <div style="display: flex; gap: 0.35rem; align-items: center;">
                        ${t['HDD Path'] ? `
                            <button class="btn btn-sm btn-primary" style="font-size: 0.7rem; padding: 0.15rem 0.5rem; background: #10b981; border-color: #059669; font-weight: 600;"
                                    ${callAttrs('playAudioTrack', ['/api/audio/stream?path=' + encodeURIComponent(t['HDD Path'] || '') + '&title=' + encodeURIComponent(t['Song Title'] || '') + '&artist=' + encodeURIComponent(t['Artist'] || ''), t['Song Title'] || '', t['Artist'] || ''])}
                                    title="Play local audio file">▶ Play</button>
                        ` : ''}
                        <button class="btn btn-secondary btn-sm" ${callAttrs('inlineMBLookup', [t['Artist'] || '', t['Song Title'] || ''])}>MB Lookup</button>
                        <button class="btn btn-secondary btn-sm" ${callAttrs('viewLyrics', [t['Artist'] || '', t['Song Title'] || ''])} title="View Lyrics">&sung; Lyrics</button>
                    </div>
                </td>
            </tr>
        `);
    } else if (currentTab === 'exact_matches') {
        thead.innerHTML = `
            <tr>
                <th>Filename</th>
                <th>Song Title</th>
                <th>Artist</th>
                <th>Size (MB)</th>
                <th>Cloud Path</th>
                <th>Local Path</th>
            </tr>
        `;
        setRowsChunked(tbody, items, t => `
            <tr>
                <td><strong style="color: var(--accent-purple);">${escapeHtml(t['Filename'])}</strong></td>
                <td>${escapeHtml(t['Song Title'])}</td>
                <td>${escapeHtml(t['Artist'])}</td>
                <td style="font-family: var(--font-mono);">${t['Size (MB)']} MB</td>
                <td><div class="path-preview" title="${escapeHtml(t['GDrive Path'])}">${escapeHtml(t['GDrive Path'])}</div></td>
                <td><div class="path-preview" title="${escapeHtml(t['HDD Path'])}">${escapeHtml(t['HDD Path'])}</div></td>
            </tr>
        `);
    } else if (currentTab === 'artists') {
        thead.innerHTML = `
            <tr>
                <th>Artist</th>
                <th>Status</th>
                <th>Total Songs</th>
                <th>In Both</th>
                <th>In Cloud</th>
                <th>In Local HDD</th>
                <th>Filter</th>
            </tr>
        `;
        setRowsChunked(tbody, items, a => `
            <tr>
                <td><strong style="color: var(--accent-blue);">${escapeHtml(a['Artist'])}</strong></td>
                <td><span class="status-tag ${getStatusClass(a['Status'])}">${a['Status']}</span></td>
                <td style="font-family: var(--font-mono); font-weight: 600;">${a['Total Unique Songs']}</td>
                <td style="font-family: var(--font-mono); color: #4ade80;">${a['Songs in Both']}</td>
                <td style="font-family: var(--font-mono); color: #38bdf8;">${a['Songs in GDrive']}</td>
                <td style="font-family: var(--font-mono); color: #fb923c;">${a['Songs in HDD']}</td>
                <td>
                    <button class="btn btn-secondary btn-sm" ${callAttrs('filterByArtist', [a['Artist'] || ''])}>View Songs</button>
                </td>
            </tr>
        `);
    } else {
        // Generic fallback for deltas
        const cols = Object.keys(items[0] || {});
        thead.innerHTML = `<tr>${cols.map(c => `<th>${escapeHtml(c)}</th>`).join('')}</tr>`;
        setRowsChunked(tbody, items, row => `
            <tr>${cols.map(c => `<td>${escapeHtml(String(row[c] || ''))}</td>`).join('')}</tr>
        `);
    }
}

function getStatusClass(status) {
    const s = (status || '').toLowerCase();
    if (s.includes('both')) return 'status-both';
    if (s.includes('google') || s.includes('gdrive')) return 'status-gdrive';
    return 'status-hdd';
}

function filterByArtist(artist) {
    if (!artist || artist === 'Unknown Artist') return;
    const cleanArtist = artist.trim();
    const searchInput = document.getElementById('searchInput');
    if (searchInput) {
        searchInput.value = cleanArtist;
    }
    switchTab('master');
    if (typeof loadTabData === 'function') {
        loadTabData();
    }
}
