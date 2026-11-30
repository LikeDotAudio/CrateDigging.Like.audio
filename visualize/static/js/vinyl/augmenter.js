// =========================================================================
// DUAL-PASS VINYL METADATA AUGMENTER TELEMETRY
// =========================================================================
// one-shot refresh after Start; the live state comes from App.status 'augmenter'
async function pollAugmenterStatus() {
    try {
        const data = await (await fetch('/api/records/augmentation_status')).json();
        if (data.status === 'success' && data.state) renderAugmenterStatus(data.state);
    } catch (e) {}
    App.status.refresh();
}
App.status.on('augmenter', renderAugmenterStatus);

function renderAugmenterStatus(st) {
    try {
        if (st) {
            const b = document.getElementById('liveAugmenterBadge');
            const txt = document.getElementById('liveAugmenterStatus');
            const counts = document.getElementById('liveAugmenterCounts');

            if (st.running) {
                if (b) {
                    b.textContent = 'Enriching...';
                    b.className = 'micro-status-badge badge-active';
                }
                if (txt) {
                    const p1 = st.pass1_mb_z_to_a.current_record ? `Z→A: ${st.pass1_mb_z_to_a.current_record}` : '';
                    const p2 = st.pass2_discogs_a_to_z.current_record ? `A→Z: ${st.pass2_discogs_a_to_z.current_record}` : '';
                    txt.textContent = [p1, p2].filter(Boolean).join(' | ') || 'Dual-pass traversing...';
                }
            } else {
                if (b) {
                    b.textContent = 'Dual-Pass';
                    b.className = 'micro-status-badge badge-idle';
                }
            }
            if (counts) {
                counts.textContent = `${st.total_enriched || 661} / ${st.total_records || 952} (${Math.round((st.total_enriched || 661)/(st.total_records || 952)*100)}%)`;
            }
        }
    } catch (e) {
        // silent
    }
}

async function triggerAugmenterRun() {
    try {
        const res = await fetch('/api/records/start_augmenter', { method: 'POST' });
        const data = await res.json();
        if (data.status === 'success') {
            showShelfToast('⚡ Dual-pass vinyl augmenter active (Pass 1: Z→A, Pass 2: A→Z)');
            pollAugmenterStatus();
        }
    } catch (e) {
        alert('Error starting vinyl metadata augmenter');
    }
}

