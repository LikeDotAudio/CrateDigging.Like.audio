// ---- Interactive Clickable Shelf Slot Navigation ----
async function jumpToShelfSlot(shelfName, slotPos) {
    if (!shelfName) return;

    // 1. Close comparison modal if open
    if (typeof closePristineModal === 'function') {
        closePristineModal();
    }

    // 2. Switch tab to physical records
    switchTab('records');

    // 3. Ensure records data is loaded
    if (!recordsAll || !recordsAll.length) {
        await loadRecords();
    }

    // 4. Set filter dropdown to the target shelf
    const targetShelf = shelfName.trim();
    const shelfSelect = document.getElementById('recordsShelfFilter');
    if (shelfSelect) {
        let matchedVal = '';
        for (let i = 0; i < shelfSelect.options.length; i++) {
            if (shelfSelect.options[i].value.toLowerCase() === targetShelf.toLowerCase()) {
                matchedVal = shelfSelect.options[i].value;
                break;
            }
        }
        if (matchedVal) {
            shelfSelect.value = matchedVal;
        } else {
            shelfSelect.value = targetShelf;
        }
    }

    const searchInput = document.getElementById('recordsSearchInput');
    if (searchInput) searchInput.value = '';
    const confSelect = document.getElementById('recordsConfFilter');
    if (confSelect) confSelect.value = '';

    // Apply filter to show this shelf
    applyRecordsFilter();

    // Also focus cubby in illustrated wall
    recordsFocusFolder = targetShelf;
    renderShelfWall();

    // 5. Scroll and pulse-highlight the matching record row
    setTimeout(() => {
        const normFolder = targetShelf.replace(/\s+/g, '_');
        const rowId = `record-row-${normFolder}-${slotPos}`;
        const row = document.getElementById(rowId) || document.querySelector(`tr[data-folder="${targetShelf}"][data-position="${slotPos}"]`);

        if (row) {
            row.scrollIntoView({ behavior: 'smooth', block: 'center' });
            row.classList.add('shelf-slot-highlight');
            setTimeout(() => {
                row.classList.remove('shelf-slot-highlight');
            }, 4000);
        }

        const spineId = `record-spine-${normFolder}-${slotPos}`;
        const spine = document.getElementById(spineId) || document.querySelector(`.spine[data-folder="${targetShelf}"][data-position="${slotPos}"]`);
        if (spine) {
            spine.classList.add('shelf-spine-highlight');
            setTimeout(() => {
                spine.classList.remove('shelf-spine-highlight');
            }, 4000);
        }

        showShelfToast(`📀 Navigated to ${targetShelf}, Slot #${slotPos}`);
    }, 180);
}

// showShelfToast / showToast now come from core/ui.js (App.ui.toast)

// ---- Comprehensive Collection Analytics Dashboard ----
let comprehensiveAnalyticsCache = null;
