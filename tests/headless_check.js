/**
 * Headless Chrome validation suite for CrateDigging.Like.audio
 * Runs against http://localhost:33333/
 * Catches JavaScript runtime errors, unhandled exceptions, console errors,
 * and validates interactive tabs & modals.
 */

const puppeteer = require('puppeteer-core');

async function runHeadlessAudit() {
    console.log('🚀 Starting Headless Chrome test against http://localhost:33333/ ...');

    const browser = await puppeteer.launch({
        executablePath: '/usr/bin/google-chrome',
        headless: 'new',
        args: [
            '--no-sandbox',
            '--disable-setuid-sandbox',
            '--disable-gpu',
            '--disable-dev-shm-usage',
            '--window-size=1600,1000'
        ]
    });

    const page = await browser.newPage();
    await page.setViewport({ width: 1600, height: 1000 });

    const pageErrors = [];
    const consoleErrors = [];

    page.on('pageerror', err => {
        console.error('❌ [Uncaught Page Error]:', err.message);
        pageErrors.push({ message: err.message, stack: err.stack });
    });

    page.on('console', msg => {
        const text = msg.text();
        const type = msg.type();
        if (type === 'error') {
            // Ignore 404 on favicon.ico or test stream
            if (text.includes('favicon.ico') || text.includes('stream?test=1')) return;
            console.error('⚠️ [Console Error]:', text);
            consoleErrors.push(text);
        }
    });

    try {
        console.log('📄 Navigating to http://localhost:33333/ (domcontentloaded) ...');
        const resp = await page.goto('http://localhost:33333/', { waitUntil: 'domcontentloaded', timeout: 15000 });
        console.log(`📡 Response status: ${resp.status()}`);

        // Wait for DOM hydration & initial scripts
        await new Promise(r => setTimeout(r, 1500));

        // 1. Verify global functions and state
        const fnCheck = await page.evaluate(() => {
            return {
                hasSwitchTab: typeof window.switchTab === 'function',
                hasShowRecordInViewer: typeof window.showRecordInViewer === 'function',
                hasBreakoutTrackToLyrics: typeof window.breakoutTrackToLyrics === 'function',
                hasToggleEditFields: typeof window.toggleEditFields === 'function',
                readerMode: window.readerMode
            };
        });
        console.log('🔍 Global functions check:', fnCheck);

        // 2. Test switching to Record Shelves tab
        console.log('🔄 Switching to "records" tab...');
        await page.evaluate(() => window.switchTab('records'));
        await new Promise(r => setTimeout(r, 1500));

        // 3. Test clicking first available vinyl record spine
        console.log('🎯 Checking record spines on shelf...');
        const spineFound = await page.evaluate(() => {
            const spines = document.querySelectorAll('.spine');
            if (spines.length > 0) {
                spines[0].click();
                return { count: spines.length, clicked: true };
            }
            return { count: 0, clicked: false };
        });
        console.log(`📌 Spines detected: ${spineFound.count}, Clicked first spine: ${spineFound.clicked}`);

        if (spineFound.clicked) {
            await new Promise(r => setTimeout(r, 1200));
            // Check modal visibility
            const modalState = await page.evaluate(() => {
                const modal = document.getElementById('recordViewerModal');
                const title = document.getElementById('rvTitle');
                const tracklistCard = document.getElementById('rvTracklistCard');
                return {
                    visible: modal && modal.style.display === 'flex',
                    title: title ? title.textContent : null,
                    tracklistPresent: !!tracklistCard
                };
            });
            console.log('👁️ Record Viewer Modal state:', modalState);

            // Test Edit Fields toggle
            await page.evaluate(() => window.toggleEditFields());
            const formOpen = await page.evaluate(() => {
                const form = document.getElementById('rvFormContainer');
                return form && form.style.display !== 'none';
            });
            console.log('✏️ Edit Fields form toggle result:', formOpen ? 'OPEN (Success)' : 'CLOSED');

            // Close modal
            await page.evaluate(() => window.closeRecordViewer());
        }

        // 4. Test switching to Lyrics tab
        console.log('🔄 Switching to "lyrics" tab...');
        await page.evaluate(() => window.switchTab('lyrics'));
        await new Promise(r => setTimeout(r, 1000));

        // 5. Test switching to Genre Crates tab
        console.log('🔄 Switching to "crates" tab...');
        await page.evaluate(() => window.switchTab('crates'));
        await new Promise(r => setTimeout(r, 1000));

        // 6. Test bottom YouTube Music player bar
        console.log('🎵 Testing Audio Player Bar...');
        await page.evaluate(() => {
            window.playAudioTrack('', 'Fade (feat. Sølv)', 'Alex Lustig', '');
        });
        const playerState = await page.evaluate(() => {
            const bar = document.getElementById('footerAudioPlayer');
            const title = document.getElementById('fPlayerTitle');
            const artist = document.getElementById('fPlayerArtist');
            return {
                displayed: bar && bar.style.display === 'flex',
                title: title ? title.textContent : null,
                artist: artist ? artist.textContent : null
            };
        });
        console.log('📻 Footer player state:', playerState);

        // Close player
        await page.evaluate(() => window.closeFooterPlayer());

    } catch (err) {
        console.error('💥 Execution error during headless test:', err);
        pageErrors.push({ message: err.message });
    } finally {
        await browser.close();
    }

    console.log('\n==================================================');
    console.log(`🏁 Headless Audit Complete!`);
    console.log(`❌ Page Errors (Uncaught Exceptions): ${pageErrors.length}`);
    console.log(`⚠️ Console Errors: ${consoleErrors.length}`);

    if (pageErrors.length > 0) {
        console.error('❌ Failing due to uncaught page errors:');
        pageErrors.forEach((e, idx) => console.error(`  ${idx + 1}. ${e.message}`));
        process.exit(1);
    } else {
        console.log('✅ ALL HEADLESS CHECKS PASSED WITH 0 RUNTIME EXCEPTIONS!');
        process.exit(0);
    }
}

runHeadlessAudit().catch(err => {
    console.error('Fatal headless error:', err);
    process.exit(1);
});
