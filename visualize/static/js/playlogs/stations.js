function setPlaylogsStation(st, updateUrl = true) {
    activePlaylogsStation = st;
    if (updateUrl && typeof updateAppUrl === 'function') {
        updateAppUrl('cbc_playlogs', { station: st });
    }
    const btnAll = document.getElementById('btnStationAll');
    const btnCbc = document.getElementById('btnStationCbc');
    const btnR3 = document.getElementById('btnStationCbcR3');
    const btnIndie = document.getElementById('btnStationIndie88');
    const headerTitle = document.getElementById('playlogsHeaderTitle');
    const headerSub = document.getElementById('playlogsHeaderSubtitle');
    const targetDirLabel = document.getElementById('cbcTargetDirectoriesLabel');

    const resetBtns = () => {
        [btnAll, btnCbc, btnR3, btnIndie].forEach(b => {
            if (b) {
                b.style.background = 'rgba(255, 255, 255, 0.05)';
                b.style.borderColor = 'rgba(255, 255, 255, 0.15)';
                b.style.color = '#cbd5e1';
            }
        });
    };
    resetBtns();

    if (st === 'INDIE88') {
        if (btnIndie) {
            btnIndie.style.background = 'rgba(56, 189, 248, 0.25)';
            btnIndie.style.borderColor = '#38bdf8';
            btnIndie.style.color = '#38bdf8';
        }
        if (headerTitle) headerTitle.innerHTML = '<span>🎸 Indie88 (88.1 FM) Toronto Playlogs & Show Archive</span>';
        if (headerSub) headerSub.innerHTML = 'Recently played track logs captured live daily from <a href="https://www.indie88.com/recently-played/" target="_blank" style="color: #38bdf8;">Indie88.com</a> and <a href="https://onlineradiobox.com/ca/cind/?cs=ca.cind" target="_blank" style="color: #38bdf8;">OnlineRadioBox</a>. Play locally or download offline MP3s directly into your library.';
        if (targetDirLabel) targetDirLabel.textContent = '/home/anthony/Music/Indie88 Playlogs';
        const showSelect = document.getElementById('cbcFilterShow');
        if (showSelect) showSelect.value = 'Indie88';
    } else if (st === 'CBC_R3') {
        if (btnR3) {
            btnR3.style.background = 'rgba(6, 182, 212, 0.25)';
            btnR3.style.borderColor = '#06b6d4';
            btnR3.style.color = '#06b6d4';
        }
        if (headerTitle) headerTitle.innerHTML = '<span>🍁 CBC Radio 3 (SiriusXM R3-CLASSIC) Playlogs & Archive</span>';
        if (headerSub) headerSub.innerHTML = 'Curated Canadian indie music playlog archive from CBC Radio 3 (SiriusXM Channel 162). Pure Canadian independent recordings (CanCon / MAPL compliant).';
        if (targetDirLabel) targetDirLabel.textContent = '/home/anthony/Music/CBC Playlogs/CBC Radio 3';
        const showSelect = document.getElementById('cbcFilterShow');
        if (showSelect) showSelect.value = 'CBC Radio 3';
    } else if (st === 'CBC') {
        if (btnCbc) {
            btnCbc.style.background = 'rgba(244, 144, 44, 0.25)';
            btnCbc.style.borderColor = '#f4902c';
            btnCbc.style.color = '#f4902c';
        }
        if (headerTitle) headerTitle.innerHTML = '<span>🍁 CBC Music Radio Playlogs & Broadcast Projects</span>';
        if (headerSub) headerSub.innerHTML = 'Curated radio playlogs extracted from CBC Listen API across Mornings, Drive, Nightstream, and After Dark.';
        if (targetDirLabel) targetDirLabel.textContent = '/home/anthony/Music/CBC Playlogs';
        const showSelect = document.getElementById('cbcFilterShow');
        if (showSelect && (showSelect.value === 'Indie88' || showSelect.value === 'CBC Radio 3')) showSelect.value = 'all';
    } else {
        if (btnAll) {
            btnAll.style.background = 'rgba(244, 144, 44, 0.25)';
            btnAll.style.borderColor = '#f4902c';
            btnAll.style.color = '#f4902c';
        }
        if (headerTitle) headerTitle.innerHTML = '<span>📻 Radio Playlogs & Stream Archive</span>';
        if (headerSub) headerSub.innerHTML = 'Curated radio stream archives across broadcast projects (CBC Music, CBC Radio 3, Indie88 88.1 FM, and more). Listen on-demand, add tracks to the player queue, or download offline MP3s into your library.';
        if (targetDirLabel) targetDirLabel.textContent = '/Music/CBC Playlogs • /Music/Indie88 Playlogs';
        const showSelect = document.getElementById('cbcFilterShow');
        if (showSelect) showSelect.value = 'all';
    }
    loadCbcPlaylogTracks(1);
}

function openManualCsvModal() {
    const m = document.getElementById('manualCsvImportModal');
    if (m) m.style.display = 'flex';
}

function closeManualCsvModal() {
    const m = document.getElementById('manualCsvImportModal');
    if (m) m.style.display = 'none';
}
