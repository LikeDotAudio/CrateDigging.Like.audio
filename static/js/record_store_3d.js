/**
 * CrateDigging.Like.audio — 3D Record Store Visualizer & Tactile Milk Crate Flip-Bin
 * Procedural MilkCrateFactory, Butcher-Block Counter, Upright 12" LP Jackets with Forward Tilt,
 * Manila Index Divider Tabs, and Interactive Crate Digging Drill-down.
 */

(function () {
    'use strict';

    // Global Store State
    const StoreState = {
        cratesData: [],
        genresData: [],
        currentZone: 'ALL',
        currentSort: 'STORE_BAY_ORDER',
        viewMode: 'STORE_COUNTER', // 'STORE_COUNTER' or 'CRATE_DIGGING'
        activeCrateId: 'tower_vinyl',
        activeCrateObj: null,
        activeSleeveIndex: 0,
        sleeveItems: [],
        isLoadingSleeves: false,
        isInitialized: false
    };

    // Textures Cache
    const TextureCache = {
        lattice: null,
        wood: null,
        dividers: {},
        sleeves: {}
    };

    // Three.js References
    let scene, camera, renderer, controls;
    let containerEl;
    let crateMeshes = [];
    let raycaster, mouse;
    let hoveredCrateMesh = null;
    let digCrateGroup = null;
    let digSleeveMeshes = [];
    let counterTableMesh = null;
    let keyLight, fillLight, ambientLight, warmSpots = [];
    let animFrameId = null;

    // Camera preset positions
    const CAM_POS_COUNTER = { x: 0, y: 7.5, z: 9.5, targetX: 0, targetY: 0.5, targetZ: 0 };
    const CAM_POS_DIG = { x: 0, y: 2.1, z: 2.4, targetX: 0, targetY: 0.8, targetZ: -0.2 };

    /**
     * Procedural Lattice Ventilation Texture Generator for Milk Crate Sidewalls
     */
    function createMilkCrateLatticeTexture(baseColorHex) {
        const canvas = document.createElement('canvas');
        canvas.width = 512;
        canvas.height = 512;
        const ctx = canvas.getContext('2d');

        // Transparent background
        ctx.clearRect(0, 0, 512, 512);

        // Plastic base tone
        ctx.fillStyle = baseColorHex || '#b91c1c';

        // Draw diamond grid struts
        const step = 32;
        const strutWidth = 6;

        ctx.lineWidth = strutWidth;
        ctx.strokeStyle = baseColorHex || '#b91c1c';
        ctx.lineCap = 'round';

        // Draw diagonal ribs
        for (let x = -512; x <= 1024; x += step) {
            ctx.beginPath();
            ctx.moveTo(x, 0);
            ctx.lineTo(x + 512, 512);
            ctx.stroke();

            ctx.beginPath();
            ctx.moveTo(x, 512);
            ctx.lineTo(x + 512, 0);
            ctx.stroke();
        }

        // Add perimeter border frame
        ctx.lineWidth = 14;
        ctx.strokeStyle = baseColorHex || '#b91c1c';
        ctx.strokeRect(7, 7, 498, 498);

        // Add 3D highlights & shadows on the lattice plastic
        ctx.lineWidth = 2;
        ctx.strokeStyle = 'rgba(255, 255, 255, 0.35)';
        for (let x = -512; x <= 1024; x += step) {
            ctx.beginPath();
            ctx.moveTo(x - 2, 0);
            ctx.lineTo(x + 510, 512);
            ctx.stroke();
        }

        const texture = new THREE.CanvasTexture(canvas);
        texture.wrapS = THREE.RepeatWrapping;
        texture.wrapT = THREE.RepeatWrapping;
        return texture;
    }

    /**
     * Procedural Butcher-Block Wood Grain Texture for Record Store Counter
     */
    function createButcherBlockTexture() {
        if (TextureCache.wood) return TextureCache.wood;

        const canvas = document.createElement('canvas');
        canvas.width = 1024;
        canvas.height = 1024;
        const ctx = canvas.getContext('2d');

        // Warm honey maple base
        ctx.fillStyle = '#b45309';
        ctx.fillRect(0, 0, 1024, 1024);

        // Butcher block staggered planks
        const plankHeight = 64;
        const numPlanks = 1024 / plankHeight;
        const tones = ['#92400e', '#78350f', '#b45309', '#a16207', '#854d0e', '#6b21a8'];

        for (let row = 0; row < numPlanks; row++) {
            const y = row * plankHeight;
            // Plank seams
            const seamOffset = (row % 3) * 220;
            const plankWidth = 340;

            for (let x = -300 + seamOffset; x < 1200; x += plankWidth) {
                const tone = tones[(row * 3 + Math.floor(x / 100)) % tones.length];
                ctx.fillStyle = tone;
                ctx.fillRect(x + 2, y + 2, plankWidth - 4, plankHeight - 4);

                // Wood grain lines inside plank
                ctx.fillStyle = 'rgba(0, 0, 0, 0.08)';
                for (let g = 0; g < 4; g++) {
                    const gy = y + 8 + g * 12;
                    ctx.fillRect(x + 4, gy, plankWidth - 8, 1.5);
                }

                // Plank edge shadow
                ctx.fillStyle = 'rgba(0,0,0,0.22)';
                ctx.fillRect(x, y + plankHeight - 2, plankWidth, 2);
                ctx.fillRect(x + plankWidth - 2, y, 2, plankHeight);
            }
        }

        const texture = new THREE.CanvasTexture(canvas);
        texture.wrapS = THREE.RepeatWrapping;
        texture.wrapT = THREE.RepeatWrapping;
        texture.repeat.set(3, 2);
        TextureCache.wood = texture;
        return texture;
    }

    /**
     * Procedural Manila Index Divider Tab Canvas Texture
     */
    function createDividerTabTexture(label, recordCount, indexType, colorHex) {
        const key = `${label}_${recordCount}_${indexType}_${colorHex}`;
        if (TextureCache.dividers[key]) return TextureCache.dividers[key];

        const canvas = document.createElement('canvas');
        canvas.width = 512;
        canvas.height = 256;
        const ctx = canvas.getContext('2d');

        // Manila cream cardstock background
        ctx.fillStyle = '#fef3c7'; // Cream manila
        ctx.fillRect(0, 0, 512, 256);

        // Manila card edge bevel
        ctx.fillStyle = '#e2d9c8';
        ctx.fillRect(0, 0, 512, 10);
        ctx.fillStyle = 'rgba(0, 0, 0, 0.12)';
        ctx.fillRect(0, 250, 512, 6);

        // Color accent top banner
        ctx.fillStyle = colorHex || '#b91c1c';
        ctx.fillRect(0, 0, 512, 28);

        // Tab index type badge
        ctx.fillStyle = 'rgba(255, 255, 255, 0.9)';
        ctx.font = 'bold 15px "JetBrains Mono", monospace';
        ctx.fillText(indexType || 'CRATEDIGGING', 24, 20);

        // Main Tab Title (Large bold typography)
        ctx.fillStyle = '#0f172a';
        ctx.font = 'bold 36px "Inter", sans-serif';
        ctx.fillText(label || 'CRATE INDEX', 24, 85);

        // Record count and notes
        ctx.fillStyle = '#475569';
        ctx.font = '600 22px "Inter", sans-serif';
        const countText = recordCount ? `${Number(recordCount).toLocaleString()} RECORDS • 12" LPs` : '12" LP COLLECTION';
        ctx.fillText(countText, 24, 128);

        // Barcode / index stripes for tactile authenticity
        ctx.fillStyle = '#1e293b';
        let barX = 24;
        const barY = 160;
        const widths = [3, 1, 4, 2, 5, 2, 1, 3, 4, 2, 1, 5, 2, 3, 1, 4, 2, 5, 3, 1, 2, 4];
        for (let w of widths) {
            ctx.fillRect(barX, barY, w * 3, 42);
            barX += (w * 3) + 4;
        }

        // CrateDigging seal watermark
        ctx.fillStyle = 'rgba(15, 23, 42, 0.1)';
        ctx.beginPath();
        ctx.arc(430, 160, 48, 0, Math.PI * 2);
        ctx.fill();
        ctx.fillStyle = '#0f172a';
        ctx.font = 'bold 13px "Inter", sans-serif';
        ctx.fillText("LIKE.AUDIO", 395, 165);

        const texture = new THREE.CanvasTexture(canvas);
        TextureCache.dividers[key] = texture;
        return texture;
    }

    /**
     * Procedural Sleeve Face Texture Generator
     */
    function createProceduralSleeveTexture(title, artist, hexColor) {
        const canvas = document.createElement('canvas');
        canvas.width = 512;
        canvas.height = 512;
        const ctx = canvas.getContext('2d');

        // Background Gradient
        const grad = ctx.createLinearGradient(0, 0, 512, 512);
        grad.addColorStop(0, hexColor || '#1e293b');
        grad.addColorStop(1, '#090d16');
        ctx.fillStyle = grad;
        ctx.fillRect(0, 0, 512, 512);

        // Outer cardboard frame
        ctx.strokeStyle = 'rgba(255, 255, 255, 0.12)';
        ctx.lineWidth = 4;
        ctx.strokeRect(6, 6, 500, 500);

        // Concentric Vinyl Record Grooves Peak
        ctx.strokeStyle = 'rgba(255, 255, 255, 0.05)';
        for (let r = 80; r < 230; r += 20) {
            ctx.beginPath();
            ctx.arc(256, 256, r, 0, Math.PI * 2);
            ctx.stroke();
        }

        // Center Vinyl Disc Label
        ctx.fillStyle = hexColor || '#38bdf8';
        ctx.beginPath();
        ctx.arc(256, 256, 62, 0, Math.PI * 2);
        ctx.fill();
        ctx.fillStyle = '#0f172a';
        ctx.beginPath();
        ctx.arc(256, 256, 12, 0, Math.PI * 2);
        ctx.fill();

        // Typography
        ctx.fillStyle = '#f8fafc';
        ctx.font = 'bold 26px "Inter", sans-serif';
        ctx.textAlign = 'center';
        ctx.fillText((title || 'Album LP').substring(0, 26), 256, 75);

        ctx.fillStyle = '#94a3b8';
        ctx.font = '600 18px "Inter", sans-serif';
        ctx.fillText((artist || 'Studio Artist').substring(0, 28), 256, 110);

        ctx.fillStyle = '#cbd5e1';
        ctx.font = 'bold 12px "JetBrains Mono", monospace';
        ctx.fillText("33⅓ RPM • HIGH FIDELITY STEREO", 256, 460);

        // Spine highlight edge
        ctx.fillStyle = 'rgba(255,255,255,0.08)';
        ctx.fillRect(0, 0, 14, 512);

        const texture = new THREE.CanvasTexture(canvas);
        return texture;
    }

    /**
     * Procedural MilkCrateFactory
     * Builds realistic 13"x13" milk crate geometry with diamond lattice ventilation,
     * reinforced corner posts, bottom floor slab, top rim with molded handle cutouts.
     */
    const MilkCrateFactory = {
        /**
         * @param {Object} crateData - metadata from /api/record_store/crates
         * @returns {THREE.Group} - fully assembled 3D crate with sleeves and index tab
         */
        buildCrate: function (crateData) {
            const group = new THREE.Group();
            group.name = `Crate_${crateData.id}`;
            group.userData = { crateData: crateData, isCrate: true };

            const colorHex = crateData.crateColor || '#b91c1c';
            const baseColor = new THREE.Color(colorHex);

            // Real proportions: 13" wide x 13" deep x 11" high
            const W = 1.0;   // 13 inches
            const D = 1.0;   // 13 inches
            const H = 0.85;  // 11 inches
            const T = 0.035; // Wall thickness

            // Plastic Material
            const latticeTex = createMilkCrateLatticeTexture(colorHex);
            const plasticMat = new THREE.MeshStandardMaterial({
                color: baseColor,
                roughness: 0.42,
                metalness: 0.08
            });

            const latticeMat = new THREE.MeshStandardMaterial({
                color: baseColor,
                map: latticeTex,
                roughness: 0.45,
                metalness: 0.05,
                transparent: true,
                alphaTest: 0.35,
                side: THREE.DoubleSide
            });

            // 1. Bottom Floor Slab
            const floorGeo = new THREE.BoxGeometry(W - 0.02, 0.03, D - 0.02);
            const floorMesh = new THREE.Mesh(floorGeo, plasticMat);
            floorMesh.position.y = 0.015;
            floorMesh.receiveShadow = true;
            group.add(floorMesh);

            // 2. 4 Reinforced Corner Posts
            const postW = 0.07;
            const postGeo = new THREE.BoxGeometry(postW, H, postW);
            const postOffsetX = (W / 2) - (postW / 2);
            const postOffsetZ = (D / 2) - (postW / 2);
            const postY = H / 2;

            const corners = [
                { x: -postOffsetX, z: -postOffsetZ },
                { x: postOffsetX, z: -postOffsetZ },
                { x: -postOffsetX, z: postOffsetZ },
                { x: postOffsetX, z: postOffsetZ }
            ];

            corners.forEach(c => {
                const pMesh = new THREE.Mesh(postGeo, plasticMat);
                pMesh.position.set(c.x, postY, c.z);
                pMesh.castShadow = true;
                group.add(pMesh);
            });

            // 3. Top Rim with Molded Handle Cutouts
            const rimH = 0.08;
            const rimW = 0.045;
            const rimY = H - (rimH / 2);

            // Front & Back Solid Rim Beams
            const rimFBGeo = new THREE.BoxGeometry(W, rimH, rimW);
            const rimFront = new THREE.Mesh(rimFBGeo, plasticMat);
            rimFront.position.set(0, rimY, (D / 2) - (rimW / 2));
            group.add(rimFront);

            const rimBack = new THREE.Mesh(rimFBGeo, plasticMat);
            rimBack.position.set(0, rimY, -(D / 2) + (rimW / 2));
            group.add(rimBack);

            // Left & Right Rim Beams with molded handle cutout sections
            const rimLRGeo = new THREE.BoxGeometry(rimW, rimH, D - (rimW * 2));
            const rimLeft = new THREE.Mesh(rimLRGeo, plasticMat);
            rimLeft.position.set(-(W / 2) + (rimW / 2), rimY, 0);
            group.add(rimLeft);

            const rimRight = new THREE.Mesh(rimLRGeo, plasticMat);
            rimRight.position.set((W / 2) - (rimW / 2), rimY, 0);
            group.add(rimRight);

            // Bottom Perimeter Rib Base
            const baseRibH = 0.04;
            const baseRibGeoFB = new THREE.BoxGeometry(W, baseRibH, rimW);
            const baseRibFront = new THREE.Mesh(baseRibGeoFB, plasticMat);
            baseRibFront.position.set(0, baseRibH / 2, (D / 2) - (rimW / 2));
            group.add(baseRibFront);

            const baseRibBack = new THREE.Mesh(baseRibGeoFB, plasticMat);
            baseRibBack.position.set(0, baseRibH / 2, -(D / 2) + (rimW / 2));
            group.add(baseRibBack);

            // 4. Diamond Lattice Ventilation Sidewalls
            const wallH = H - rimH - baseRibH;
            const wallY = baseRibH + (wallH / 2);

            // Front Lattice Wall
            const wallFBGeo = new THREE.PlaneGeometry(W - (postW * 2), wallH);
            const wallFront = new THREE.Mesh(wallFBGeo, latticeMat);
            wallFront.position.set(0, wallY, (D / 2) - (T / 2));
            group.add(wallFront);

            // Back Lattice Wall
            const wallBack = new THREE.Mesh(wallFBGeo, latticeMat);
            wallBack.position.set(0, wallY, -(D / 2) + (T / 2));
            wallBack.rotation.y = Math.PI;
            group.add(wallBack);

            // Left Lattice Wall (with handle opening in lattice)
            const wallLRGeo = new THREE.PlaneGeometry(D - (postW * 2), wallH);
            const wallLeft = new THREE.Mesh(wallLRGeo, latticeMat);
            wallLeft.position.set(-(W / 2) + (T / 2), wallY, 0);
            wallLeft.rotation.y = -Math.PI / 2;
            group.add(wallLeft);

            // Right Lattice Wall
            const wallRight = new THREE.Mesh(wallLRGeo, latticeMat);
            wallRight.position.set((W / 2) - (T / 2), wallY, 0);
            wallRight.rotation.y = Math.PI / 2;
            group.add(wallRight);

            // 5. Manila / Cream Index Divider Tab
            const divTabW = 0.92;
            const divTabH = 0.95;
            const divGeo = new THREE.PlaneGeometry(divTabW, divTabH);
            const divTex = createDividerTabTexture(
                crateData.label,
                crateData.recordCount,
                crateData.indexType,
                colorHex
            );
            const divMat = new THREE.MeshStandardMaterial({
                map: divTex,
                roughness: 0.6,
                metalness: 0.0,
                side: THREE.DoubleSide
            });
            const divMesh = new THREE.Mesh(divGeo, divMat);
            divMesh.position.set(0, (divTabH / 2) + 0.05, -(D / 2) + 0.12);
            divMesh.rotation.x = 0.12; // Slight resting back tilt
            group.add(divMesh);

            // 6. Upright 12" LP Jackets (Sleeves) Inside Crate with Pivoted Bottom Edge
            const numSleeves = 10;
            const sleeveW = 0.88;
            const sleeveH = 0.88;
            const sleeveD = 0.012;
            const sleeveGeo = new THREE.BoxGeometry(sleeveW, sleeveH, sleeveD);

            // Translate geometry so pivot is at bottom edge (y = 0)
            sleeveGeo.translate(0, sleeveH / 2, 0);

            const sleevesGroup = new THREE.Group();
            sleevesGroup.name = 'SleevesGroup';

            const startZ = -(D / 2) + 0.22;
            const endZ = (D / 2) - 0.14;
            const zStep = (endZ - startZ) / (numSleeves - 1);

            const paletteHexes = crateData.paletteHex || [colorHex, '#1e293b', '#d97706'];

            for (let i = 0; i < numSleeves; i++) {
                const sleevePivot = new THREE.Group();
                sleevePivot.name = `SleevePivot_${i}`;
                const sleeveZ = startZ + (i * zStep);
                sleevePivot.position.set(0, 0.03, sleeveZ);

                const hex = paletteHexes[i % paletteHexes.length];
                const sleeveTex = createProceduralSleeveTexture(
                    `Track #${i + 1} • ${crateData.label}`,
                    crateData.name,
                    hex
                );

                const sleeveMat = new THREE.MeshStandardMaterial({
                    map: sleeveTex,
                    roughness: 0.38,
                    metalness: 0.04
                });

                const sleeveMesh = new THREE.Mesh(sleeveGeo, sleeveMat);
                sleeveMesh.castShadow = true;
                sleeveMesh.receiveShadow = true;
                sleeveMesh.userData = {
                    sleeveIndex: i,
                    crateId: crateData.id,
                    initialRotationX: 0.14 // Natural backward resting angle (~8 degrees)
                };

                sleevePivot.rotation.x = sleeveMesh.userData.initialRotationX;
                sleevePivot.add(sleeveMesh);
                sleevesGroup.add(sleevePivot);
            }

            group.add(sleevesGroup);
            group.userData.sleevesGroup = sleevesGroup;

            return group;
        }
    };

    /**
     * Butcher-Block Wooden Record Store Counter Builder
     */
    function buildCounterTable(numBays) {
        const tableGroup = new THREE.Group();
        tableGroup.name = 'ButcherBlockCounter';

        const tableW = Math.max(14.0, (numBays * 1.5) + 2.0);
        const tableD = 4.2;
        const tableH = 0.16;

        const woodTex = createButcherBlockTexture();
        const woodMat = new THREE.MeshStandardMaterial({
            map: woodTex,
            roughness: 0.32,
            metalness: 0.04
        });

        // Main Counter Top Slab
        const slabGeo = new THREE.BoxGeometry(tableW, tableH, tableD);
        const slabMesh = new THREE.Mesh(slabGeo, woodMat);
        slabMesh.position.y = - (tableH / 2);
        slabMesh.receiveShadow = true;
        tableGroup.add(slabMesh);

        // Brass Front Trim Guard
        const brassMat = new THREE.MeshStandardMaterial({
            color: 0xd4af37,
            roughness: 0.28,
            metalness: 0.85
        });
        const trimGeo = new THREE.BoxGeometry(tableW + 0.04, 0.035, 0.04);
        const trimMesh = new THREE.Mesh(trimGeo, brassMat);
        trimMesh.position.set(0, 0, (tableD / 2) + 0.02);
        tableGroup.add(trimMesh);

        // Store Floor Base Underneath
        const floorGeo = new THREE.PlaneGeometry(30, 20);
        const floorMat = new THREE.MeshStandardMaterial({
            color: 0x090d16,
            roughness: 0.85,
            metalness: 0.1
        });
        const floorMesh = new THREE.Mesh(floorGeo, floorMat);
        floorMesh.rotation.x = -Math.PI / 2;
        floorMesh.position.y = -3.2;
        floorMesh.receiveShadow = true;
        tableGroup.add(floorMesh);

        // Table Cast Iron Legs
        const legGeo = new THREE.CylinderGeometry(0.08, 0.08, 3.2, 16);
        const legMat = new THREE.MeshStandardMaterial({ color: 0x18181b, roughness: 0.7, metalness: 0.6 });

        const legOffsets = [
            { x: -(tableW / 2) + 0.6, z: -(tableD / 2) + 0.4 },
            { x: (tableW / 2) - 0.6, z: -(tableD / 2) + 0.4 },
            { x: -(tableW / 2) + 0.6, z: (tableD / 2) - 0.4 },
            { x: (tableW / 2) - 0.6, z: (tableD / 2) - 0.4 }
        ];

        legOffsets.forEach(pos => {
            const leg = new THREE.Mesh(legGeo, legMat);
            leg.position.set(pos.x, -1.6, pos.z);
            tableGroup.add(leg);
        });

        return tableGroup;
    }

    /**
     * Initialize Three.js Record Store Scene
     */
    function initScene() {
        containerEl = document.getElementById('recordStore3dCanvasContainer');
        if (!containerEl) return;

        const width = containerEl.clientWidth || 1000;
        const height = containerEl.clientHeight || 560;

        // Scene
        scene = new THREE.Scene();
        scene.background = new THREE.Color(0x0a0f1d);
        scene.fog = new THREE.FogExp2(0x0a0f1d, 0.035);

        // Camera
        camera = new THREE.PerspectiveCamera(45, width / height, 0.1, 100);
        camera.position.set(CAM_POS_COUNTER.x, CAM_POS_COUNTER.y, CAM_POS_COUNTER.z);

        // Renderer
        renderer = new THREE.WebGLRenderer({ antialias: true, alpha: false });
        renderer.setSize(width, height);
        renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
        renderer.shadowMap.enabled = true;
        renderer.shadowMap.type = THREE.PCFSoftShadowMap;
        renderer.toneMapping = THREE.ACESFilmicToneMapping;
        renderer.toneMappingExposure = 1.15;
        containerEl.innerHTML = '';
        containerEl.appendChild(renderer.domElement);

        // OrbitControls
        controls = new THREE.OrbitControls(camera, renderer.domElement);
        controls.enableDamping = true;
        controls.dampingFactor = 0.06;
        controls.target.set(CAM_POS_COUNTER.targetX, CAM_POS_COUNTER.targetY, CAM_POS_COUNTER.targetZ);
        controls.maxPolarAngle = Math.PI / 2 - 0.04; // Don't clip under table
        controls.minDistance = 1.2;
        controls.maxDistance = 22.0;

        // Warm Record Store Studio Lighting
        ambientLight = new THREE.AmbientLight(0xfff6ea, 0.55);
        scene.add(ambientLight);

        // Overhead Key Light
        keyLight = new THREE.DirectionalLight(0xfffaf0, 0.95);
        keyLight.position.set(4, 11, 7);
        keyLight.castShadow = true;
        keyLight.shadow.mapSize.width = 1024;
        keyLight.shadow.mapSize.height = 1024;
        keyLight.shadow.bias = -0.0005;
        scene.add(keyLight);

        // Cool Rim Fill Light
        fillLight = new THREE.DirectionalLight(0x38bdf8, 0.28);
        fillLight.position.set(-6, 7, -5);
        scene.add(fillLight);

        // Warm Record Store Pendant Spots
        [-4, 0, 4].forEach((spotX, idx) => {
            const spot = new THREE.PointLight(0xf59e0b, 0.65, 12);
            spot.position.set(spotX, 4.2, 1.2);
            scene.add(spot);
            warmSpots.push(spot);
        });

        // Raycasting for interactive hover and click
        raycaster = new THREE.Raycaster();
        mouse = new THREE.Vector2(-999, -999);

        renderer.domElement.addEventListener('mousemove', onPointerMove, false);
        renderer.domElement.addEventListener('click', onPointerClick, false);
        window.addEventListener('resize', onWindowResize, false);

        // Start render loop
        if (!animFrameId) {
            animate();
        }
    }

    /**
     * Layout Crates on Counter Table
     */
    function layoutCratesOnCounter() {
        // Clear existing crate meshes
        crateMeshes.forEach(m => scene.remove(m));
        crateMeshes = [];

        if (counterTableMesh) {
            scene.remove(counterTableMesh);
            counterTableMesh = null;
        }

        const filtered = getFilteredAndSortedCrates();
        if (filtered.length === 0) return;

        // Build Butcher-Block Table
        counterTableMesh = buildCounterTable(filtered.length);
        scene.add(counterTableMesh);

        // Arrange crates: 2 rows if > 6 crates, or single row
        const numCrates = filtered.length;
        const cratesPerRow = Math.ceil(numCrates / 2);
        const spacingX = 1.35;
        const spacingZ = 1.55;

        filtered.forEach((cData, idx) => {
            const crateGroup = MilkCrateFactory.buildCrate(cData);

            let posX, posZ;
            if (numCrates <= 5) {
                // Single Aisle Row
                posX = (idx - (numCrates - 1) / 2) * spacingX;
                posZ = 0;
            } else {
                // Double Row (Front Bay and Back Bay)
                const row = Math.floor(idx / cratesPerRow);
                const col = idx % cratesPerRow;
                posX = (col - (cratesPerRow - 1) / 2) * spacingX;
                posZ = (row === 0) ? 0.8 : -0.8;
            }

            crateGroup.position.set(posX, 0, posZ);
            scene.add(crateGroup);
            crateMeshes.push(crateGroup);
        });

        // Select the active crate if present
        const activeOne = crateMeshes.find(m => m.userData.crateData.id === StoreState.activeCrateId) || crateMeshes[0];
        if (activeOne) {
            selectCrate(activeOne.userData.crateData, false);
        }
    }

    /**
     * Filter & Sort Crate List
     */
    function getFilteredAndSortedCrates() {
        let list = [...StoreState.cratesData];

        // Filter by Zone
        if (StoreState.currentZone !== 'ALL') {
            list = list.filter(c => c.zone === StoreState.currentZone);
        }

        // Sort
        if (StoreState.currentSort === 'RECORD_COUNT_DESC') {
            list.sort((a, b) => (b.recordCount || 0) - (a.recordCount || 0));
        } else if (StoreState.currentSort === 'GENRE') {
            list.sort((a, b) => (a.label || '').localeCompare(b.label || ''));
        } else {
            // STORE_BAY_ORDER default
            list.sort((a, b) => (a.bayOrder || 0) - (b.bayOrder || 0));
        }

        return list;
    }

    /**
     * Pointer Move Handler (Raycasting Hover)
     */
    function onPointerMove(event) {
        if (!containerEl || StoreState.viewMode === 'CRATE_DIGGING') return;

        const rect = renderer.domElement.getBoundingClientRect();
        mouse.x = ((event.clientX - rect.left) / rect.width) * 2 - 1;
        mouse.y = -((event.clientY - rect.top) / rect.height) * 2 + 1;

        raycaster.setFromCamera(mouse, camera);
        const intersects = raycaster.intersectObjects(crateMeshes, true);

        if (intersects.length > 0) {
            // Find root crate group
            let obj = intersects[0].object;
            while (obj && !obj.userData.isCrate && obj.parent) {
                obj = obj.parent;
            }

            if (obj && obj.userData.isCrate) {
                renderer.domElement.style.cursor = 'pointer';
                if (hoveredCrateMesh !== obj) {
                    resetHoverEffects();
                    hoveredCrateMesh = obj;
                    applyHoverEffect(obj);
                }
                return;
            }
        }

        renderer.domElement.style.cursor = 'default';
        resetHoverEffects();
        hoveredCrateMesh = null;
    }

    /**
     * Apply Subtle Hover Elevate and Sleeve Fan Forward
     */
    function applyHoverEffect(crateGroup) {
        if (!crateGroup) return;
        crateGroup.position.y = 0.08; // Lift slightly off table

        // Fan sleeves forward slightly
        const sleeves = crateGroup.userData.sleevesGroup;
        if (sleeves) {
            sleeves.children.forEach((pivot, idx) => {
                const forwardTilt = -0.08 - (idx * 0.025);
                pivot.rotation.x = forwardTilt;
            });
        }
    }

    function resetHoverEffects() {
        if (hoveredCrateMesh && hoveredCrateMesh !== StoreState.activeCrateObj) {
            hoveredCrateMesh.position.y = 0;
            const sleeves = hoveredCrateMesh.userData.sleevesGroup;
            if (sleeves) {
                sleeves.children.forEach(pivot => {
                    pivot.rotation.x = 0.14; // Default resting tilt
                });
            }
        }
    }

    /**
     * Pointer Click Handler (Raycasting Selection)
     */
    function onPointerClick(event) {
        if (!containerEl) return;

        const rect = renderer.domElement.getBoundingClientRect();
        mouse.x = ((event.clientX - rect.left) / rect.width) * 2 - 1;
        mouse.y = -((event.clientY - rect.top) / rect.height) * 2 + 1;

        raycaster.setFromCamera(mouse, camera);

        if (StoreState.viewMode === 'CRATE_DIGGING') {
            // In Crate Digging Mode: clicking sleeves flips them!
            const intersects = raycaster.intersectObjects(digSleeveMeshes, true);
            if (intersects.length > 0) {
                let clickedSleeve = intersects[0].object;
                while (clickedSleeve && clickedSleeve.userData.sleeveIndex === undefined && clickedSleeve.parent) {
                    clickedSleeve = clickedSleeve.parent;
                }
                if (clickedSleeve && clickedSleeve.userData.sleeveIndex !== undefined) {
                    flipToSleeve(clickedSleeve.userData.sleeveIndex);
                }
            }
            return;
        }

        // In Counter View Mode: clicking selects crate
        const intersects = raycaster.intersectObjects(crateMeshes, true);
        if (intersects.length > 0) {
            let obj = intersects[0].object;
            while (obj && !obj.userData.isCrate && obj.parent) {
                obj = obj.parent;
            }

            if (obj && obj.userData.isCrate) {
                selectCrate(obj.userData.crateData, true);
            }
        }
    }

    /**
     * Select Crate and Update Inspector Card
     */
    function selectCrate(crateData, animateCam) {
        StoreState.activeCrateId = crateData.id;
        const foundMesh = crateMeshes.find(m => m.userData.crateData.id === crateData.id);
        StoreState.activeCrateObj = foundMesh;

        // Reset previous crates
        crateMeshes.forEach(m => {
            if (m !== foundMesh) {
                m.position.y = 0;
                if (m.userData.sleevesGroup) {
                    m.userData.sleevesGroup.children.forEach(p => p.rotation.x = 0.14);
                }
            }
        });

        if (foundMesh) {
            foundMesh.position.y = 0.09;
            // Fan sleeves forward gracefully
            if (foundMesh.userData.sleevesGroup) {
                foundMesh.userData.sleevesGroup.children.forEach((p, idx) => {
                    p.rotation.x = -0.06 - (idx * 0.02);
                });
            }

            if (animateCam) {
                smoothCameraTo(
                    foundMesh.position.x * 0.75,
                    CAM_POS_COUNTER.y - 1.5,
                    CAM_POS_COUNTER.z - 1.8,
                    foundMesh.position.x,
                    0.6,
                    foundMesh.position.z,
                    700
                );
            }
        }

        updateInspectorUI(crateData);
    }

    /**
     * Dig Inside Crate Mode (Close-Up Tactile Flip-Bin Drill-Down)
     */
    function enterDiggingMode(crateId) {
        const cId = crateId || StoreState.activeCrateId;
        const crateData = StoreState.cratesData.find(c => c.id === cId);
        if (!crateData) return;

        StoreState.viewMode = 'CRATE_DIGGING';
        StoreState.activeCrateId = cId;
        StoreState.activeSleeveIndex = 0;

        // Hide counter crates & table
        crateMeshes.forEach(m => m.visible = false);
        if (counterTableMesh) counterTableMesh.visible = false;

        // Build Dedicated Flip-Bin Drill-down Crate at origin
        buildDiggingCrateScene(crateData);

        // Fetch live sleeves from backend
        loadCrateSleeves(cId);

        // Smooth camera transition into flip-bin angle
        smoothCameraTo(
            CAM_POS_DIG.x, CAM_POS_DIG.y, CAM_POS_DIG.z,
            CAM_POS_DIG.targetX, CAM_POS_DIG.targetY, CAM_POS_DIG.targetZ,
            800
        );

        // Update UI controls
        const btnBack = document.getElementById('storeBackToCounterBtn');
        if (btnBack) btnBack.style.display = 'inline-flex';
        const flipControls = document.getElementById('storeFlipControls');
        if (flipControls) flipControls.style.display = 'flex';
        const guideOverlay = document.getElementById('storeGuideOverlay');
        if (guideOverlay) guideOverlay.style.display = 'none';
        const genreRowSelector = document.getElementById('storeGenreRowSelector');
        if (genreRowSelector) {
            genreRowSelector.style.display = 'flex';
            renderGenreRowChips(cId);
        }
    }

    /**
     * Render In-Crate Genre Row Chips
     */
    function renderGenreRowChips(activeCrateId) {
        const container = document.getElementById('storeGenreChipsContainer');
        if (!container) return;
        container.innerHTML = '';

        const genreCrates = StoreState.cratesData.filter(c => c.zone === 'GENRE_CRATES' || c.id === 'tower_vinyl' || c.id === 'credenza_vinyl');
        genreCrates.forEach(gc => {
            const chip = document.createElement('button');
            const isActive = (gc.id === activeCrateId);
            chip.style.padding = '0.2rem 0.55rem';
            chip.style.fontSize = '0.74rem';
            chip.style.borderRadius = '4px';
            chip.style.cursor = 'pointer';
            chip.style.border = isActive ? `1px solid ${gc.crateColor || '#fb923c'}` : '1px solid rgba(255,255,255,0.15)';
            chip.style.background = isActive ? (gc.crateColor || '#fb923c') + '33' : 'rgba(15,23,42,0.6)';
            chip.style.color = isActive ? '#fff' : '#94a3b8';
            chip.style.fontWeight = isActive ? '700' : '500';
            chip.innerText = gc.label;
            chip.title = gc.name;

            chip.onclick = () => {
                enterDiggingMode(gc.id);
            };

            container.appendChild(chip);
        });
    }

    /**
     * Return to Store Counter View Mode
     */
    function exitDiggingMode() {
        StoreState.viewMode = 'STORE_COUNTER';

        if (digCrateGroup) {
            scene.remove(digCrateGroup);
            digCrateGroup = null;
            digSleeveMeshes = [];
        }

        // Show counter crates & table
        crateMeshes.forEach(m => m.visible = true);
        if (counterTableMesh) counterTableMesh.visible = true;

        // Reset camera to counter view
        smoothCameraTo(
            CAM_POS_COUNTER.x, CAM_POS_COUNTER.y, CAM_POS_COUNTER.z,
            CAM_POS_COUNTER.targetX, CAM_POS_COUNTER.targetY, CAM_POS_COUNTER.targetZ,
            800
        );

        // Update UI controls
        const btnBack = document.getElementById('storeBackToCounterBtn');
        if (btnBack) btnBack.style.display = 'none';
        const flipControls = document.getElementById('storeFlipControls');
        if (flipControls) flipControls.style.display = 'none';
        const guideOverlay = document.getElementById('storeGuideOverlay');
        if (guideOverlay) guideOverlay.style.display = 'block';
        const genreRowSelector = document.getElementById('storeGenreRowSelector');
        if (genreRowSelector) genreRowSelector.style.display = 'none';

        // Reselect current crate
        const cData = StoreState.cratesData.find(c => c.id === StoreState.activeCrateId);
        if (cData) updateInspectorUI(cData);
    }

    /**
     * Build Dedicated Flip-Bin Crate Scene for Digging Drill-down
     */
    function buildDiggingCrateScene(crateData) {
        if (digCrateGroup) {
            scene.remove(digCrateGroup);
            digCrateGroup = null;
            digSleeveMeshes = [];
        }

        digCrateGroup = new THREE.Group();
        digCrateGroup.name = 'DiggingCrateScene';

        // Outer Milk Crate Frame (Proportions 1.3x for immersive viewing)
        const crateMesh = MilkCrateFactory.buildCrate(crateData);
        crateMesh.position.set(0, 0, 0);
        digCrateGroup.add(crateMesh);

        // Small wooden desk block under crate
        const baseGeo = new THREE.BoxGeometry(2.2, 0.1, 2.2);
        const baseMat = new THREE.MeshStandardMaterial({
            map: createButcherBlockTexture(),
            roughness: 0.35,
            metalness: 0.04
        });
        const baseMesh = new THREE.Mesh(baseGeo, baseMat);
        baseMesh.position.y = -0.05;
        baseMesh.receiveShadow = true;
        digCrateGroup.add(baseMesh);

        scene.add(digCrateGroup);
    }

    /**
     * Fetch Live Sleeves from Backend
     */
    function loadCrateSleeves(crateId) {
        StoreState.isLoadingSleeves = true;
        updateSleeveLoadingUI(true);

        fetch(`/api/record_store/crate_contents?crate_id=${encodeURIComponent(crateId)}&limit=60`)
            .then(res => res.json())
            .then(data => {
                StoreState.isLoadingSleeves = false;
                updateSleeveLoadingUI(false);
                if (data.success && data.items) {
                    StoreState.sleeveItems = data.items;
                    populateDiggingSleeves(data.items, crateId);
                    flipToSleeve(0);
                }
            })
            .catch(err => {
                console.error("Error loading crate sleeves:", err);
                StoreState.isLoadingSleeves = false;
                updateSleeveLoadingUI(false);
            });
    }

    /**
     * Populate 3D Sleeves Inside Digging Crate
     */
    function populateDiggingSleeves(items, crateId) {
        if (!digCrateGroup) return;

        // Remove previous sleeves if any
        const oldSleeves = digCrateGroup.getObjectByName('DynamicDigSleeves');
        if (oldSleeves) digCrateGroup.remove(oldSleeves);
        digSleeveMeshes = [];

        const sleevesContainer = new THREE.Group();
        sleevesContainer.name = 'DynamicDigSleeves';

        const numDisplay = Math.min(items.length, 24);
        const startZ = -0.38;
        const endZ = 0.38;
        const zStep = (endZ - startZ) / (numDisplay - 1 || 1);

        const sleeveW = 0.88;
        const sleeveH = 0.88;
        const sleeveD = 0.012;
        const sleeveGeo = new THREE.BoxGeometry(sleeveW, sleeveH, sleeveD);
        sleeveGeo.translate(0, sleeveH / 2, 0);

        items.slice(0, numDisplay).forEach((item, idx) => {
            const pivot = new THREE.Group();
            pivot.name = `DigPivot_${idx}`;
            pivot.position.set(0, 0.03, startZ + (idx * zStep));

            // Load artwork texture or fallback procedural
            let sleeveTex;
            if (item.artworkUrl) {
                const loader = new THREE.TextureLoader();
                sleeveTex = loader.load(item.artworkUrl);
            } else {
                sleeveTex = createProceduralSleeveTexture(item.title, item.artist, item.dominantHex);
            }

            const sleeveMat = new THREE.MeshStandardMaterial({
                map: sleeveTex,
                roughness: 0.35,
                metalness: 0.05
            });

            const mesh = new THREE.Mesh(sleeveGeo, sleeveMat);
            mesh.castShadow = true;
            mesh.receiveShadow = true;
            mesh.userData = {
                sleeveIndex: idx,
                sleeveData: item,
                pivotGroup: pivot
            };

            pivot.add(mesh);
            sleevesContainer.add(pivot);
            digSleeveMeshes.push(mesh);
        });

        digCrateGroup.add(sleevesContainer);
    }

    /**
     * Flip to Specific Sleeve Index with Tactile Forward Fanning
     */
    function flipToSleeve(index) {
        if (index < 0 || index >= digSleeveMeshes.length) return;
        StoreState.activeSleeveIndex = index;

        // Tactile Record Store Flip Physics:
        // Sleeves before active index are flipped forward (-0.42 rad ~ -24 degrees)
        // Active sleeve is upright or fanned forward (-0.22 rad)
        // Sleeves after active index are leaning backward (+0.18 rad)
        digSleeveMeshes.forEach((mesh, idx) => {
            const pivot = mesh.userData.pivotGroup;
            let targetRotX;

            if (idx < index) {
                // Flipped forward
                targetRotX = -0.42;
            } else if (idx === index) {
                // Active sleeve: perfectly positioned for front jacket viewing
                targetRotX = -0.12;
            } else {
                // Resting back in queue
                targetRotX = 0.18 + ((idx - index) * 0.015);
            }

            // Smooth tween interpolation
            animateProperty(pivot.rotation, 'x', targetRotX, 320);
        });

        // Update active sleeve details in inspector
        const activeItem = StoreState.sleeveItems[index];
        if (activeItem) {
            updateActiveSleeveUI(activeItem, index + 1, digSleeveMeshes.length);
        }
    }

    /**
     * Smooth Animation Helper
     */
    function animateProperty(obj, prop, targetVal, durationMs) {
        const startVal = obj[prop];
        const startTime = performance.now();

        function step(now) {
            const elapsed = now - startTime;
            const progress = Math.min(elapsed / durationMs, 1);
            // Ease out cubic
            const ease = 1 - Math.pow(1 - progress, 3);
            obj[prop] = startVal + (targetVal - startVal) * ease;

            if (progress < 1) {
                requestAnimationFrame(step);
            }
        }
        requestAnimationFrame(step);
    }

    /**
     * Smooth Camera Tween Helper
     */
    function smoothCameraTo(posX, posY, posZ, tarX, tarY, tarZ, duration) {
        const startCam = { x: camera.position.x, y: camera.position.y, z: camera.position.z };
        const startTar = { x: controls.target.x, y: controls.target.y, z: controls.target.z };
        const startTime = performance.now();

        function step(now) {
            const elapsed = now - startTime;
            const progress = Math.min(elapsed / duration, 1);
            const ease = 1 - Math.pow(1 - progress, 3);

            camera.position.x = startCam.x + (posX - startCam.x) * ease;
            camera.position.y = startCam.y + (posY - startCam.y) * ease;
            camera.position.z = startCam.z + (posZ - startCam.z) * ease;

            controls.target.x = startTar.x + (tarX - startTar.x) * ease;
            controls.target.y = startTar.y + (tarY - startTar.y) * ease;
            controls.target.z = startTar.z + (tarZ - startTar.z) * ease;
            controls.update();

            if (progress < 1) {
                requestAnimationFrame(step);
            }
        }
        requestAnimationFrame(step);
    }

    /**
     * Main Render Loop
     */
    function animate() {
        // F-11: stop drawing when the Record Store tab isn't showing (initRecordStoreView restarts it)
        if (window.currentTab && window.currentTab !== 'record_store') { animFrameId = null; return; }
        animFrameId = requestAnimationFrame(animate);

        // Update controls
        if (controls) controls.update();

        // Subtle warm light breathing effect
        const time = performance.now() * 0.001;
        warmSpots.forEach((s, i) => {
            s.intensity = 0.65 + Math.sin(time * 1.5 + i) * 0.08;
        });

        if (renderer && scene && camera) {
            renderer.render(scene, camera);
        }
    }

    /**
     * Window Resize Handler
     */
    function onWindowResize() {
        if (!containerEl || !renderer || !camera) return;
        const width = containerEl.clientWidth || 1000;
        const height = containerEl.clientHeight || 560;

        camera.aspect = width / height;
        camera.updateProjectionMatrix();
        renderer.setSize(width, height);
    }

    /**
     * Update Inspector UI Card
     */
    function updateInspectorUI(crateData) {
        const titleEl = document.getElementById('storeInspectorTitle');
        const countEl = document.getElementById('storeInspectorCount');
        const badgeEl = document.getElementById('storeInspectorBadge');
        const notesEl = document.getElementById('storeInspectorNotes');
        const rangeEl = document.getElementById('storeInspectorRange');
        const paletteContainer = document.getElementById('storeInspectorPalette');
        const digBtn = document.getElementById('storeDigInBtn');

        if (titleEl) titleEl.textContent = crateData.name;
        if (countEl) countEl.textContent = Number(crateData.recordCount).toLocaleString();
        if (badgeEl) {
            badgeEl.textContent = crateData.indexType;
            badgeEl.style.backgroundColor = (crateData.crateColor || '#b91c1c') + '2a';
            badgeEl.style.color = crateData.crateColor || '#f87171';
            badgeEl.style.borderColor = crateData.crateColor || '#b91c1c';
        }
        if (notesEl) notesEl.textContent = crateData.notes || 'Curated record store flip-bin crate.';
        if (rangeEl) rangeEl.textContent = crateData.shelfRange || 'Bay Location';

        if (paletteContainer) {
            paletteContainer.innerHTML = '';
            const hexes = crateData.paletteHex || ['#b91c1c', '#1e293b'];
            hexes.forEach(h => {
                const swatch = document.createElement('div');
                swatch.style.width = '24px';
                swatch.style.height = '24px';
                swatch.style.borderRadius = '4px';
                swatch.style.backgroundColor = h;
                swatch.style.border = '1px solid rgba(255,255,255,0.2)';
                swatch.title = h;
                paletteContainer.appendChild(swatch);
            });
        }

        if (digBtn) {
            digBtn.onclick = () => enterDiggingMode(crateData.id);
        }

        const pushYtBtn = document.getElementById('storePushYouTubeBtn');
        const pushTitleSpan = document.getElementById('storePushCrateTitle');
        if (pushTitleSpan) pushTitleSpan.textContent = crateData.name;
        if (pushYtBtn) {
            pushYtBtn.disabled = false;
            pushYtBtn.innerHTML = `🚀 Push Crate to YouTube (CRATE.<span id="storePushCrateTitle">${crateData.name}</span>)`;
            pushYtBtn.onclick = async () => {
                pushYtBtn.disabled = true;
                pushYtBtn.innerHTML = `<span>⏳ Pushing CRATE.${crateData.name}...</span>`;
                try {
                    const res = await fetch('/api/youtube/push_crate', {
                        method: 'POST',
                        headers: { 'Content-Type': 'application/json' },
                        body: JSON.stringify({ crate_id: crateData.id, custom_name: `CRATE.${crateData.name}`, max_tracks: 50 })
                    });
                    const d = await res.json();
                    if (d.success) {
                        if (window.showToast) window.showToast(`✅ Pushed ${d.playlist_title} to YouTube (${d.tracks_synced} tracks)!`);
                        pushYtBtn.innerHTML = `<span>✓ Synced to YouTube ↗</span>`;
                        pushYtBtn.style.borderColor = '#10b981';
                        pushYtBtn.style.color = '#6ee7b7';
                        setTimeout(() => {
                            window.open(d.music_url, '_blank');
                        }, 500);
                    } else {
                        alert(`Push failed: ${d.error || 'Unknown error'}`);
                        pushYtBtn.disabled = false;
                        pushYtBtn.innerHTML = `🚀 Push Crate to YouTube (CRATE.<span id="storePushCrateTitle">${crateData.name}</span>)`;
                    }
                } catch (err) {
                    alert(`Error: ${err.message}`);
                    pushYtBtn.disabled = false;
                    pushYtBtn.innerHTML = `🚀 Push Crate to YouTube (CRATE.<span id="storePushCrateTitle">${crateData.name}</span>)`;
                }
            };
        }
    }

    /**
     * Update Active Sleeve UI in Inspector
     */
    function updateActiveSleeveUI(item, currentIndex, totalCount) {
        const sleeveDetails = document.getElementById('storeSleeveDetails');
        if (!sleeveDetails) return;
        sleeveDetails.style.display = 'block';

        const artImg = document.getElementById('storeSleeveArtwork');
        const titleEl = document.getElementById('storeSleeveTitle');
        const artistEl = document.getElementById('storeSleeveArtist');
        const albumEl = document.getElementById('storeSleeveAlbum');
        const formatEl = document.getElementById('storeSleeveFormat');
        const catEl = document.getElementById('storeSleeveCatalog');
        const progressEl = document.getElementById('storeSleeveProgress');

        if (artImg) artImg.src = item.artworkUrl || '';
        if (titleEl) titleEl.textContent = item.title;
        if (artistEl) artistEl.textContent = item.artist;
        if (albumEl) albumEl.textContent = item.album || item.title;
        if (formatEl) formatEl.textContent = item.format || '12" Vinyl LP 33⅓ RPM';
        if (catEl) catEl.textContent = item.catalogNumber || item.shelf || 'CAT-001';
        if (progressEl) progressEl.textContent = `Sleeve ${currentIndex} of ${totalCount}`;
    }

    function updateSleeveLoadingUI(isLoading) {
        const spinner = document.getElementById('storeSleeveLoadingSpinner');
        if (spinner) spinner.style.display = isLoading ? 'inline-block' : 'none';
    }

    /**
     * Fetch Crates from API & Populate
     */
    function loadStoreCrates() {
        return fetch('/api/record_store/crates')
            .then(res => res.json())
            .then(data => {
                if (data.success) {
                    StoreState.cratesData = data.crates;
                    renderZoneFilterPills(data.zones);
                    updateStatsBadges(data.stats);
                    layoutCratesOnCounter();
                }
            })
            .catch(err => console.error("Error fetching record store crates:", err));
    }

    /**
     * Render Zone Filter Buttons
     */
    function renderZoneFilterPills(zones) {
        const container = document.getElementById('storeZoneFilters');
        if (!container) return;
        container.innerHTML = '';

        zones.forEach(z => {
            const pill = document.createElement('button');
            pill.className = `store-filter-pill ${StoreState.currentZone === z.id ? 'active' : ''}`;
            pill.innerHTML = `${z.label} <span class="badge-pill">${z.count}</span>`;
            pill.onclick = () => {
                StoreState.currentZone = z.id;
                document.querySelectorAll('.store-filter-pill').forEach(b => b.classList.remove('active'));
                pill.classList.add('active');
                layoutCratesOnCounter();
            };
            container.appendChild(pill);
        });
    }

    function updateStatsBadges(stats) {
        if (!stats) return;
        const elTotal = document.getElementById('storeTotalRecords');
        const elCrates = document.getElementById('storeTotalCrates');
        const elPhysical = document.getElementById('storePhysicalCount');
        const elDigital = document.getElementById('storeDigitalCount');

        if (elTotal) elTotal.textContent = Number(stats.totalRecords).toLocaleString();
        if (elCrates) elCrates.textContent = stats.totalCrates;
        if (elPhysical) elPhysical.textContent = Number(stats.totalPhysicalVinyl).toLocaleString();
        if (elDigital) elDigital.textContent = Number(stats.totalDigitalArchive).toLocaleString();

        const navBadge = document.getElementById('countStoreCratesBadge');
        if (navBadge) navBadge.textContent = `${stats.totalCrates} Crates`;
    }

    /**
     * Bind UI Event Listeners
     */
    function bindEventListeners() {
        // Sort Dropdown
        const sortSelect = document.getElementById('storeSortSelect');
        if (sortSelect) {
            sortSelect.addEventListener('change', (e) => {
                StoreState.currentSort = e.target.value;
                layoutCratesOnCounter();
            });
        }

        // Reset Camera Button
        const resetCamBtn = document.getElementById('storeResetCamBtn');
        if (resetCamBtn) {
            resetCamBtn.onclick = () => {
                smoothCameraTo(
                    CAM_POS_COUNTER.x, CAM_POS_COUNTER.y, CAM_POS_COUNTER.z,
                    CAM_POS_COUNTER.targetX, CAM_POS_COUNTER.targetY, CAM_POS_COUNTER.targetZ,
                    600
                );
            };
        }

        // Back to Counter Button
        const backBtn = document.getElementById('storeBackToCounterBtn');
        if (backBtn) {
            backBtn.onclick = () => exitDiggingMode();
        }

        // Flip Forward / Backward Buttons
        const prevBtn = document.getElementById('storeFlipPrevBtn');
        if (prevBtn) {
            prevBtn.onclick = () => {
                if (StoreState.activeSleeveIndex > 0) {
                    flipToSleeve(StoreState.activeSleeveIndex - 1);
                }
            };
        }

        const nextBtn = document.getElementById('storeFlipNextBtn');
        if (nextBtn) {
            nextBtn.onclick = () => {
                if (StoreState.activeSleeveIndex < digSleeveMeshes.length - 1) {
                    flipToSleeve(StoreState.activeSleeveIndex + 1);
                }
            };
        }

        // Mouse wheel tactile flip-through inside crate
        let wheelDebounce = false;
        if (renderer && renderer.domElement) {
            renderer.domElement.addEventListener('wheel', (e) => {
                if (StoreState.viewMode !== 'CRATE_DIGGING') return;
                e.preventDefault();
                if (wheelDebounce) return;
                if (Math.abs(e.deltaY) > 8) {
                    wheelDebounce = true;
                    if (e.deltaY > 0) {
                        // Scroll down / backward -> flip forward
                        if (StoreState.activeSleeveIndex < digSleeveMeshes.length - 1) {
                            flipToSleeve(StoreState.activeSleeveIndex + 1);
                        }
                    } else {
                        // Scroll up -> flip back
                        if (StoreState.activeSleeveIndex > 0) {
                            flipToSleeve(StoreState.activeSleeveIndex - 1);
                        }
                    }
                    setTimeout(() => { wheelDebounce = false; }, 90);
                }
            }, { passive: false });
        }

        // Keyboard navigation for tactile sleeve flipping
        window.addEventListener('keydown', (e) => {
            if (StoreState.viewMode !== 'CRATE_DIGGING') return;
            if (e.key === 'ArrowRight' || e.key === ' ' || e.key === 'ArrowDown') {
                if (StoreState.activeSleeveIndex < digSleeveMeshes.length - 1) {
                    flipToSleeve(StoreState.activeSleeveIndex + 1);
                }
            } else if (e.key === 'ArrowLeft' || e.key === 'ArrowUp') {
                if (StoreState.activeSleeveIndex > 0) {
                    flipToSleeve(StoreState.activeSleeveIndex - 1);
                }
            } else if (e.key === 'Escape') {
                exitDiggingMode();
            }
        });
    }

    /**
     * Main Init Function called when Record Store tab is activated
     */
    window.initRecordStoreView = function () {
        if (!StoreState.isInitialized) {
            initScene();
            bindEventListeners();
            loadStoreCrates();
            StoreState.isInitialized = true;
        } else {
            // Trigger resize to fix any layout adjustments
            setTimeout(onWindowResize, 50);
            if (animFrameId === null && renderer) animate();
        }
    };

    window.pauseRecordStoreView = function () {
        if (animFrameId !== null) cancelAnimationFrame(animFrameId);
        animFrameId = null;
    };

    window.StoreVisualizer = {
        enterDiggingMode,
        exitDiggingMode,
        flipToSleeve,
        selectCrate
    };

})();
