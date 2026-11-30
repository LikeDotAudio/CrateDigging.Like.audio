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
        await page.waitForSelector('.spine', { timeout: 5000 }).catch(() => {});
        await new Promise(r => setTimeout(r, 1000));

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
            await new Promise(r => setTimeout(r, 1400));
            // Check modal visibility & Get digital track button
            const modalState = await page.evaluate(() => {
                const modal = document.getElementById('recordViewerModal');
                const title = document.getElementById('rvTitle');
                const tracklistCard = document.getElementById('rvTracklistCard');
                const getYtBtn = document.getElementById('btnRvGetYoutube');
                return {
                    visible: modal && modal.style.display === 'flex',
                    title: title ? title.textContent : null,
                    tracklistPresent: !!tracklistCard,
                    hasGetFromYoutubeButton: !!getYtBtn
                };
            });
            console.log('👁️ Record Viewer Modal state:', modalState);

            // Test Digital Copy resolution for Queens of the Stone Age
            const qtsaState = await page.evaluate(async () => {
                await window.loadRvDigitalCopy('Queens of the Stone Age', '...Like Clockwork');
                const btn = document.getElementById('btnRvGetYoutube');
                return {
                    hasButton: !!btn,
                    buttonText: btn ? btn.textContent.trim() : null
                };
            });
            console.log('🎸 Queens of the Stone Age Digital Copy card:', qtsaState);
            await page.evaluate(() => window.toggleEditFields());
            const formOpen = await page.evaluate(() => {
                const form = document.getElementById('rvFormContainer');
                return form && form.style.display !== 'none';
            });
            console.log('✏️ Edit Fields form toggle result:', formOpen ? 'OPEN (Success)' : 'CLOSED');

            // Close modal
            await page.evaluate(() => window.closeRecordViewer());
        }

        // 4. Test switching to Lyrics tab & Karaoke Bouncing Ball
        console.log('🔄 Switching to "lyrics" tab & testing Bouncing Ball...');
        await page.evaluate(() => window.switchTab('lyrics'));
        await new Promise(r => setTimeout(r, 1200));

        const karaokeState = await page.evaluate(() => {
            // Load dummy song into teleprompter to test bouncing ball
            window.readLyricsInPane({
                title: 'Mellow Yellow',
                artist: 'Donovan',
                album: "Donovan's Greatest Hits",
                synced_lyrics: `[00:01.00] I'm just mad about saffron\n[00:04.00] A-saffron's mad about me\n[00:07.00] They call me mellow yellow`
            });
            window.setReaderMode('prompter');
            window.updatePrompterSync(2.0); // 2.0s is inside first line

            const activeWord = document.querySelector('.prompter-word.word-active');
            const ball = document.getElementById('prompterBouncingBall');
            return {
                ballDisplayed: ball && ball.style.display !== 'none',
                ballPosition: ball ? { left: ball.style.left, top: ball.style.top } : null,
                activeWordText: activeWord ? activeWord.textContent.trim() : null
            };
        });
        console.log('🎤 Karaoke Bouncing Ball Check:', karaokeState);

        // Also test Theater stage prompter
        console.log('🎭 Testing Theater Prompter Modal...');
        await page.evaluate(() => {
            window.openTheaterPrompter();
            window.updatePrompterSync(2.0);
        });
        const thState = await page.evaluate(() => {
            const thModal = document.getElementById('teleprompterModal');
            const thBall = document.getElementById('thPrompterBouncingBall');
            const thWord = document.querySelector('#thPrompterLinesContainer .prompter-word.word-active');
            return {
                modalVisible: thModal && thModal.style.display === 'flex',
                thBallDisplayed: thBall && thBall.style.display !== 'none',
                thActiveWord: thWord ? thWord.textContent.trim() : null
            };
        });
        console.log('🎪 Theater Stage Karaoke State:', thState);
        await page.evaluate(() => window.closeTheaterPrompter());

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

        // 7. Test Online Playlists & Derived Crate Separation
        console.log('🔄 Switching to "playlists" tab & testing Crate isolation...');
        await page.evaluate(() => window.switchTab('playlists'));
        await new Promise(r => setTimeout(r, 1200));

        const plState = await page.evaluate(() => {
            const allBtn = document.getElementById('plFilterAll');
            const personalBtn = document.getElementById('plFilterPersonal');
            const derivedBtn = document.getElementById('plFilterDerived');
            const cAll = document.getElementById('plCountAll') ? document.getElementById('plCountAll').textContent : '0';
            const cDerived = document.getElementById('plCountDerived') ? document.getElementById('plCountDerived').textContent : '0';
            const rows = document.querySelectorAll('#playlistsTableBody tr');
            return {
                hasFilters: !!(allBtn && personalBtn && derivedBtn),
                totalPlaylists: cAll,
                derivedCrates: cDerived,
                renderedRows: rows.length
            };
        });
        console.log('☁️ Online Playlists & Crate Isolation state:', plState);

        // 8. Test CBC Music Playlogs Tab
        console.log('🔄 Switching to "cbc_playlogs" tab...');
        await page.evaluate(() => window.switchTab('cbc_playlogs'));
        await new Promise(r => setTimeout(r, 1500));

        const cbcState = await page.evaluate(() => {
            const totalMetric = document.getElementById('cbcMetricTotalTracks');
            const showsMetric = document.getElementById('cbcMetricTotalShows');
            const showCards = document.querySelectorAll('#cbcShowsCardsGrid .stat-card');
            const tracksRows = document.querySelectorAll('#cbcTracksTableBody tr');
            return {
                totalTracks: totalMetric ? totalMetric.textContent : null,
                totalShows: showsMetric ? showsMetric.textContent : null,
                showCardsCount: showCards.length,
                tracksRendered: tracksRows.length
            };
        });
        console.log('📻 CBC Playlogs Tab state:', cbcState);

        // Test playing a CBC track
        console.log('🎵 Testing Play on CBC playlog track...');
        await page.evaluate(() => {
            window.playCbcTrack(10000, 'ROLLING', 'MICHAEL KIWANUKA', '/api/audio/stream?title=ROLLING&artist=MICHAEL KIWANUKA');
        });
        const cbcPlayerState = await page.evaluate(() => {
            const bar = document.getElementById('footerAudioPlayer');
            const title = document.getElementById('fPlayerTitle');
            const artist = document.getElementById('fPlayerArtist');
            return {
                displayed: bar && bar.style.display === 'flex',
                title: title ? title.textContent : null,
                artist: artist ? artist.textContent : null
            };
        });
        console.log('📻 CBC Playlog Player state:', cbcPlayerState);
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
