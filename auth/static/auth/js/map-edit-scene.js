/**
 * Decorative 3D map for the sign-in and error pages.
 *
 * It tells the story of the edit module: a road line cuts through a park, the
 * cursor drags its point onto the real street, and the edit is saved.
 * On error pages (data-scene="broken") the line simply has a gap in it.
 *
 * The map is a 100 x 100 plan. Flat things are drawn in plan units inside a
 * group that carries the camera matrix; buildings and markers are projected.
 */
(function () {
    const scene = document.querySelector('.map-scene');
    if (!scene) {
        return;
    }

    const STREETS = 'M14 0V100M86 0V100M0 14H100M0 86H100';
    const START = 50; // the line as first drawn, straight through the park
    const TARGET = 68; // where the real street runs
    const SLAB_DEPTH = 5;
    const LOOP_MS = 11000;
    const SAVED_MS = 5200; // the frame shown when motion is reduced

    // x, y, width, depth, height. Buildings in front of the road stay low.
    const BUILDINGS = [
        [2, 2, 8, 8, 11], [18, 2, 13, 8, 17], [34, 2, 10, 8, 27], [47, 2, 12, 8, 19], [62, 2, 9, 8, 32], [74, 2, 8, 8, 21], [90, 2, 8, 8, 15],
        [18, 18, 11, 7, 12], [32, 18, 9, 7, 17], [44, 18, 13, 7, 9], [60, 18, 8, 7, 20], [71, 18, 11, 7, 13],
        [2, 19, 8, 11, 9], [2, 33, 8, 10, 6], [18, 30, 9, 12, 7], [73, 30, 9, 12, 9], [90, 19, 8, 11, 13], [90, 33, 8, 10, 8],
        [2, 59, 8, 10, 5], [2, 72, 8, 9, 6], [18, 59, 11, 8, 5], [18, 71, 13, 10, 6], [35, 77, 12, 5, 4], [51, 77, 14, 5, 4], [69, 71, 13, 10, 6], [72, 59, 10, 8, 5], [90, 59, 8, 10, 5], [90, 72, 8, 9, 4],
        [2, 90, 8, 8, 4], [18, 90, 15, 8, 5], [37, 90, 11, 8, 3], [52, 90, 14, 8, 5], [70, 90, 12, 8, 4], [90, 90, 8, 8, 3]
    ];
    const LANDMARKS = new Set([4, 10]);
    const TREES = [[36, 36], [41, 32], [58, 32], [64, 37], [66, 45], [34, 45], [39, 54], [61, 54], [50, 57.5]];

    const roadPath = y => `M0 50H24C34 50 36 ${y} 50 ${y}S66 50 76 50H100`;
    const clamp = value => Math.min(1, Math.max(0, value));
    const ease = value => (value < 0.5 ? 4 * value ** 3 : 1 - (-2 * value + 2) ** 3 / 2);
    /** 0 before `from`, 1 after `to`, eased in between (milliseconds). */
    const phase = (time, from, to) => ease(clamp((time - from) / (to - from)));

    function add(parent, tag, className, attributes) {
        const node = document.createElementNS('http://www.w3.org/2000/svg', tag);
        if (className) {
            node.setAttribute('class', `map-scene__${className}`);
        }
        Object.entries(attributes || {}).forEach(([name, value]) => node.setAttribute(name, value));
        return parent.appendChild(node);
    }

    /* --- Camera --- */

    const camera = {};

    function aim(turn, tilt) {
        const angle = ((45 + turn) * Math.PI) / 180;
        Object.assign(camera, { cos: Math.cos(angle), sin: Math.sin(angle), flat: tilt, rise: Math.sqrt(1 - tilt * tilt) });
    }

    function project(x, y, z = 0) {
        const px = x - 50;
        const py = y - 50;
        return [
            px * camera.cos - py * camera.sin,
            (px * camera.sin + py * camera.cos) * camera.flat - z * camera.rise
        ];
    }

    function groundMatrix(z = 0) {
        const [x, y] = project(0, 0, z);
        return `matrix(${camera.cos} ${camera.sin * camera.flat} ${-camera.sin} ${camera.cos * camera.flat} ${x} ${y})`;
    }

    /* --- Drawing --- */

    const svg = add(scene, 'svg', 'canvas', { viewBox: '-76 -62 152 124' });

    const slab = Array.from({ length: SLAB_DEPTH * 2 }, () =>
        add(svg, 'rect', 'edge', { width: 100, height: 100, rx: 5 }));
    const ground = add(svg, 'g');
    add(ground, 'rect', 'ground', { width: 100, height: 100, rx: 5 });
    add(ground, 'ellipse', 'park', { cx: 50, cy: 44, rx: 19, ry: 16 });
    add(ground, 'path', 'pond', { d: 'M41 46C40 38 48 36 54 39S62 45 58 50 42 54 41 46Z' });
    add(ground, 'path', 'street', { d: STREETS });
    add(ground, 'path', 'street map-scene__street--main', { d: roadPath(TARGET) });

    const trees = TREES.map(([x, y]) => ({ x, y, node: add(svg, 'circle', 'tree', { r: 1.9 }) }));
    const buildings = BUILDINGS
        .map(([x, y, w, d, h], index) => ({ x, y, w, d, h, landmark: LANDMARKS.has(index) }))
        .sort((a, b) => a.x + a.w / 2 + a.y + a.d / 2 - (b.x + b.w / 2 + b.y + b.d / 2))
        .map(building => {
            const group = add(svg, 'g', building.landmark ? 'building map-scene__building--landmark' : 'building');
            return { ...building, faces: ['left', 'right', 'roof'].map(side => add(group, 'polygon', side)) };
        });

    const editing = add(svg, 'g', 'editing');
    const lines = add(editing, 'g');
    const ghost = add(lines, 'path', 'ghost', { d: roadPath(START) });
    const casing = add(lines, 'path', 'casing');
    const road = add(lines, 'path', 'road');
    const car = add(editing, 'circle', 'car', { r: 1.35 });
    const ends = [24, 76].map(x => ({ x, node: add(editing, 'circle', 'point', { r: 1 }) }));
    const halo = add(editing, 'circle', 'halo', { r: 1 });
    const point = add(editing, 'circle', 'point', { r: 1 });
    const badge = add(editing, 'g', 'badge');
    add(badge, 'circle', '', { r: 5 });
    add(badge, 'path', '', { d: 'M-2.2 .1-.6 1.8 2.4-1.6' });
    const cursor = add(editing, 'path', 'cursor', { d: 'M0 0V9.6L2.6 7.3 4.3 11.2 6.1 10.4 4.4 6.6H7.8Z' });

    function place(node, [x, y], scale = 1) {
        node.setAttribute('transform', `translate(${x} ${y}) scale(${scale})`);
    }

    function drawCity(grown) {
        slab.forEach((edge, index) => edge.setAttribute('transform', groundMatrix(index / 2 - SLAB_DEPTH)));
        ground.setAttribute('transform', groundMatrix());
        lines.setAttribute('transform', groundMatrix());
        trees.forEach(tree => place(tree.node, project(tree.x, tree.y, 1.6), grown));
        buildings.forEach(({ x, y, w, d, h, faces }) => {
            // Buildings rise in a wave from the back of the map to the front.
            const height = h * ease(clamp(grown * 1.8 - (x + y) / 250));
            const corners = [[x, y + d], [x + w, y + d], [x + w, y], [x, y]];
            const [floorA, floorB, floorC] = corners.map(([cx, cy]) => project(cx, cy));
            const [roofA, roofB, roofC, roofD] = corners.map(([cx, cy]) => project(cx, cy, height));
            [[floorA, floorB, roofB, roofA], [floorB, floorC, roofC, roofB], [roofA, roofB, roofC, roofD]]
                .forEach((shape, index) => faces[index].setAttribute('points', shape.join(' ')));
        });
    }

    /** One pass of the edit: reach, grab, drag, save, drive, fade, start over. */
    function drawEdit(time) {
        const dragged = phase(time, 1700, 3500);
        const y = START + (TARGET - START) * dragged;
        const held = phase(time, 1350, 1600) - phase(time, 3600, 3850);
        const [x0, y0] = project(50, y, 0.6);

        road.setAttribute('d', roadPath(y));
        casing.setAttribute('d', roadPath(y));
        ghost.style.opacity = clamp(dragged * 3) * (1 - phase(time, 3900, 4500));
        ends.forEach(end => place(end.node, project(end.x, 50, 0.6), 1.7));
        place(point, [x0, y0], 2.2 + held * 0.6);
        place(halo, [x0, y0], 2.2 + held * 3.6);
        halo.style.opacity = held * 0.18;

        const away = 1 - phase(time, 300, 1250) + phase(time, 3950, 4900);
        place(cursor, [x0 + away * 20, y0 + away * 13], 1 - held * 0.1);
        cursor.style.opacity = phase(time, 300, 700) * (1 - phase(time, 4300, 4800));

        // The check mark takes the place of the point that was moved.
        place(badge, [x0, y0], 0.8 * phase(time, 4000, 4400));
        badge.style.opacity = phase(time, 4000, 4250);

        const trip = phase(time, 5300, 9600);
        const at = road.getPointAtLength(road.getTotalLength() * trip);
        place(car, project(at.x, at.y, 0.6));
        car.style.opacity = clamp(trip * 25) * clamp((1 - trip) * 25);

        editing.style.opacity = phase(time, 0, 350) * (1 - phase(time, LOOP_MS - 500, LOOP_MS));
    }

    /** Error pages: the road stops short of the park and picks up after it. */
    function drawBroken() {
        [road, casing].forEach(line => line.setAttribute('d', 'M0 50H24M76 50H100'));
        ends.forEach(end => place(end.node, project(end.x, 50, 0.6), 1.7));
        [point, halo, badge, cursor, car].forEach(node => node.remove());
    }

    /* --- Running --- */

    const broken = scene.dataset.scene === 'broken';
    const still = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    const pointer = { x: 0, y: 0 };
    const eased = { x: 0, y: 0 };
    const GROW_MS = 1700;
    let started = 0;
    let settled = false;

    function drawAll(grown, time) {
        aim(eased.x * 9, 0.56 - eased.y * 0.07);
        drawCity(grown);
        if (broken) {
            drawBroken();
        } else {
            drawEdit(time);
        }
    }

    if (still) {
        drawAll(1, SAVED_MS);
        return;
    }

    window.addEventListener('pointermove', event => {
        pointer.x = event.clientX / window.innerWidth - 0.5;
        pointer.y = event.clientY / window.innerHeight - 0.5;
    }, { passive: true });

    function frame(now) {
        requestAnimationFrame(frame);
        if (!scene.clientWidth) {
            return; // hidden on small screens
        }
        started ||= now;
        const age = now - started;
        const grown = clamp(age / GROW_MS);
        const moving = Math.abs(pointer.x - eased.x) + Math.abs(pointer.y - eased.y) > 0.002;
        const time = Math.max(0, age - GROW_MS) % LOOP_MS;

        if (moving || !settled) {
            eased.x += (pointer.x - eased.x) * 0.07;
            eased.y += (pointer.y - eased.y) * 0.07;
            settled = grown === 1;
            drawAll(grown, time);
        } else if (!broken) {
            drawEdit(time);
        }
    }
    requestAnimationFrame(frame);
})();
