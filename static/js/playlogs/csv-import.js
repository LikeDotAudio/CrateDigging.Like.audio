function handleCsvFileSelected() {
    const fi = document.getElementById('csvFileUploadInput');
    if (fi && fi.files.length > 0) {
        previewManualCsv();
    }
}

async function previewManualCsv() {
    const filePath = document.getElementById('csvFilePathInput').value.trim();
    const fileInput = document.getElementById('csvFileUploadInput');
    const previewCard = document.getElementById('csvPreviewCard');
    const btn = document.getElementById('btnPreviewCsv');

    if (btn) btn.textContent = 'Scanning...';
    try {
        let res;
        if (fileInput && fileInput.files.length > 0) {
            const formData = new FormData();
            formData.append('file', fileInput.files[0]);
            res = await fetch('/api/playlogs/preview_csv', { method: 'POST', body: formData });
        } else {
            res = await fetch('/api/playlogs/preview_csv', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ file_path: filePath })
            });
        }
        const data = await res.json();
        if (!data.success) {
            toast('Preview error: ' + (data.error || 'Failed to inspect CSV'), { type: 'error' });
            return;
        }

        if (previewCard) previewCard.style.display = 'block';
        const cBadge = document.getElementById('csvPreviewCountBadge');
        if (cBadge) cBadge.textContent = `~${Number(data.total_estimated || 0).toLocaleString()} rows`;

        const m = data.mapping || {};
        const mapTxt = document.getElementById('csvPreviewMappingText');
        if (mapTxt) {
            mapTxt.textContent = `Mapped: Artist:[${m.artist || '?'}] | Song:[${m.title || '?'}] | Album:[${m.album || '?'}] | Date:[${m.date || '?'}] | Time:[${m.time || '?'}] | Show:[${m.show || '?'}]`;
        }

        const tbody = document.getElementById('csvPreviewTableBody');
        if (tbody) {
            tbody.innerHTML = (data.sample_rows || []).map(r => `
                <tr style="border-bottom: 1px solid rgba(255,255,255,0.04);">
                    <td style="padding: 0.25rem 0.4rem; color: #38bdf8;">${escapeHtml(r.date)} ${escapeHtml(r.time)}</td>
                    <td style="padding: 0.25rem 0.4rem; font-weight: 600; color: #f8fafc;">${escapeHtml(r.artist)}</td>
                    <td style="padding: 0.25rem 0.4rem; color: #cbd5e1;">${escapeHtml(r.title)}</td>
                    <td style="padding: 0.25rem 0.4rem; color: var(--text-muted);">${escapeHtml(r.album)}</td>
                </tr>
            `).join('');
        }

        if (data.suggested_show && !document.getElementById('csvShowNameInput').value) {
            document.getElementById('csvShowNameInput').value = data.suggested_show;
        }
    } catch (e) {
        toast('Failed to preview CSV: ' + e, { type: 'error' });
    } finally {
        if (btn) btn.textContent = '🔍 Preview & Inspect';
    }
}

async function executeManualCsvImport() {
    const filePath = document.getElementById('csvFilePathInput').value.trim();
    const fileInput = document.getElementById('csvFileUploadInput');
    const showName = document.getElementById('csvShowNameInput').value.trim() || 'CBC Radio 3';
    const station = document.getElementById('csvStationSelect').value;
    const isCanCon = document.getElementById('csvCanConCheckbox').checked;
    const btn = document.getElementById('btnExecuteCsvImport');
    const statusMsg = document.getElementById('csvImportStatusMsg');

    if (btn) {
        btn.disabled = true;
        btn.innerHTML = '⏳ Importing Playlogs...';
    }
    if (statusMsg) {
        statusMsg.style.display = 'block';
        statusMsg.style.background = 'rgba(6, 182, 212, 0.15)';
        statusMsg.style.color = '#06b6d4';
        statusMsg.style.border = '1px solid #06b6d4';
        statusMsg.textContent = `Importing ${showName} into cratedigging.cbc_playlogs...`;
    }

    try {
        let res;
        if (fileInput && fileInput.files.length > 0) {
            const formData = new FormData();
            formData.append('file', fileInput.files[0]);
            formData.append('show_name', showName);
            formData.append('station', station);
            formData.append('is_cancon', isCanCon ? 'true' : 'false');
            res = await fetch('/api/playlogs/import_csv', { method: 'POST', body: formData });
        } else {
            res = await fetch('/api/playlogs/import_csv', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    file_path: filePath,
                    show_name: showName,
                    station: station,
                    is_cancon: isCanCon
                })
            });
        }
        const data = await res.json();
        if (!data.success) {
            if (statusMsg) {
                statusMsg.style.background = 'rgba(239, 68, 68, 0.15)';
                statusMsg.style.color = '#ef4444';
                statusMsg.style.border = '1px solid #ef4444';
                statusMsg.textContent = 'Error: ' + (data.error || 'Import failed');
            }
            return;
        }

        if (statusMsg) {
            statusMsg.style.background = 'rgba(16, 185, 129, 0.15)';
            statusMsg.style.color = '#10b981';
            statusMsg.style.border = '1px solid #10b981';
            statusMsg.textContent = `✅ Successfully imported ${Number(data.inserted || 0).toLocaleString()} tracks for "${showName}" (${Number(data.processed || 0).toLocaleString()} rows processed)!`;
        }

        setTimeout(() => {
            closeManualCsvModal();
            loadCbcPlaylogsSummary();
            setPlaylogsStation(station === 'CBC_R3' ? 'CBC_R3' : 'ALL');
        }, 1500);
    } catch (e) {
        if (statusMsg) {
            statusMsg.style.background = 'rgba(239, 68, 68, 0.15)';
            statusMsg.style.color = '#ef4444';
            statusMsg.style.border = '1px solid #ef4444';
            statusMsg.textContent = 'Import exception: ' + e;
        }
    } finally {
        if (btn) {
            btn.disabled = false;
            btn.innerHTML = '🚀 Execute Playlog Import';
        }
    }
}
