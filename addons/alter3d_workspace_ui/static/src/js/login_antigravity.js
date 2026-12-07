/** @odoo-module */
/* License LGPL-3.0 or later; Antigravity 3D Tetrahedron Particle Field adapted from React Bits (MIT, static/src/licenses/01-React-Bits-MIT.md). */

export const DEFAULT_ANTIGRAVITY_CONFIG = {
    colors: ["#166FFF", "#23467D", "#FFFFFF"],
    preset: "magnet",
    colorMode: "radial",
    colorSpeed: 0.05,
    particleShape: "tetrahedron",
    count: 1500,
    particleSize: 0.9,
    particleVariance: 1,
    magnetRadius: 9,
    ringRadius: 7,
    fieldStrength: 10,
    waveAmplitude: 1,
    waveCount: 3,
    waveSpeed: 0.4,
    rotationSpeed: 0,
    pulseSpeed: 3,
    depthFactor: 1,
    ambient: 0.25,
    lerpSpeed: 0.05,
    interactive: true,
    clickBurst: true,
    autoAnimate: true,
    intro: true,
    lightMode: false,
};

function parseHexRgb(hex) {
    const clean = String(hex || "").replace("#", "").trim();
    if (clean.length === 3) {
        return [
            parseInt(clean[0] + clean[0], 16),
            parseInt(clean[1] + clean[1], 16),
            parseInt(clean[2] + clean[2], 16),
        ];
    }
    if (clean.length === 6) {
        return [
            parseInt(clean.slice(0, 2), 16),
            parseInt(clean.slice(2, 4), 16),
            parseInt(clean.slice(4, 6), 16),
        ];
    }
    return [22, 111, 255];
}

function mixRgb(a, b, t) {
    return [
        Math.round(a[0] + (b[0] - a[0]) * t),
        Math.round(a[1] + (b[1] - a[1]) * t),
        Math.round(a[2] + (b[2] - a[2]) * t),
    ];
}

function samplePalette(palette, u) {
    if (!palette.length) {
        return [22, 111, 255];
    }
    if (palette.length === 1) {
        return palette[0];
    }
    const wrapped = ((u % 1) + 1) % 1;
    const scaled = wrapped * palette.length;
    const i0 = Math.floor(scaled) % palette.length;
    const i1 = (i0 + 1) % palette.length;
    return mixRgb(palette[i0], palette[i1], scaled - Math.floor(scaled));
}

// Regular tetrahedron vertices (unit radius) and outward-wound triangle faces
const SQRT2 = Math.SQRT2;
const TETRA_VERTS = [
    [0, 1, 0],
    [0, -1 / 3, (2 * SQRT2) / 3],
    [-Math.sqrt(6) / 3, -1 / 3, -SQRT2 / 3],
    [Math.sqrt(6) / 3, -1 / 3, -SQRT2 / 3],
];
const TETRA_FACES = [
    [0, 1, 3],
    [0, 3, 2],
    [0, 2, 1],
    [1, 2, 3],
];

// Normalized directional light for 3D facet shading
const LIGHT_DIR = (() => {
    const lx = 0.42;
    const ly = -0.68;
    const lz = 0.6;
    const len = Math.hypot(lx, ly, lz);
    return [lx / len, ly / len, lz / len];
})();

export function mountLoginAntigravity(canvas, userConfig = {}) {
    if (!(canvas instanceof HTMLCanvasElement)) {
        return {destroy() {}};
    }
    const ctx = canvas.getContext("2d", {alpha: false});
    if (!ctx) {
        return {destroy() {}};
    }

    const cfg = {...DEFAULT_ANTIGRAVITY_CONFIG, ...userConfig};
    const palette = (cfg.colors || DEFAULT_ANTIGRAVITY_CONFIG.colors).map(parseHexRgb);
    const bgColor = cfg.lightMode ? "#f5f4f8" : "#0b0a10";

    const mediaQuery =
        typeof window !== "undefined" && window.matchMedia
            ? window.matchMedia("(prefers-reduced-motion: reduce)")
            : null;
    let reducedMotion = Boolean(mediaQuery && mediaQuery.matches);

    let width = 0;
    let height = 0;
    let dpr = 1;
    let worldW = 40;
    let worldH = 26;
    const fov = 34;

    const particles = new Array(cfg.count);
    for (let i = 0; i < cfg.count; i++) {
        const rand1 = Math.random();
        const rand2 = Math.random();
        const rand3 = Math.random();
        const rand4 = Math.random();
        const rand5 = Math.random();
        particles[i] = {
            nx: rand1 - 0.5,
            ny: rand2 - 0.5,
            mz: (rand3 - 0.5) * 9 * cfg.depthFactor,
            cx: 0,
            cy: 0,
            cz: 0,
            vx: 0,
            vy: 0,
            vz: 0,
            phase: rand4 * Math.PI * 2,
            speed: 0.008 + rand5 * 0.015,
            radiusJitter: (Math.random() - 0.5) * 2,
            sizeScale: Math.max(0.35, 1 + (Math.random() - 0.5) * 0.65 * cfg.particleVariance),
            spinAxis: (Math.random() - 0.5) * 0.6,
            initialized: false,
        };
    }

    const pointer = {
        x: 0,
        y: 0,
        tx: 0,
        ty: 0,
        lastMoveAt: -1e6,
        inside: false,
    };
    const bursts = [];

    const resize = () => {
        const rect = canvas.getBoundingClientRect();
        width = Math.max(1, Math.round(rect.width || window.innerWidth || 1280));
        height = Math.max(1, Math.round(rect.height || window.innerHeight || 720));
        dpr = Math.min(window.devicePixelRatio || 1, 2);
        canvas.width = Math.round(width * dpr);
        canvas.height = Math.round(height * dpr);
        worldH = 26;
        worldW = worldH * (width / height);

        for (let i = 0; i < particles.length; i++) {
            const p = particles[i];
            p.mx = p.nx * worldW * 1.12;
            p.my = p.ny * worldH * 1.12;
            if (!p.initialized) {
                p.cx = cfg.intro ? p.mx * 0.14 : p.mx;
                p.cy = cfg.intro ? p.my * 0.14 : p.my;
                p.cz = p.mz;
                p.initialized = true;
            }
        }
    };

    const screenToWorld = (clientX, clientY) => {
        const rect = canvas.getBoundingClientRect();
        const u = ((clientX - rect.left) / Math.max(1, rect.width) - 0.5) * worldW;
        const v = ((clientY - rect.top) / Math.max(1, rect.height) - 0.5) * worldH;
        return [u, v];
    };

    const onPointerMove = (ev) => {
        if (!cfg.interactive) {
            return;
        }
        const [wx, wy] = screenToWorld(ev.clientX, ev.clientY);
        pointer.tx = wx;
        pointer.ty = wy;
        pointer.inside = true;
        pointer.lastMoveAt = performance.now();
    };

    const onPointerLeave = () => {
        pointer.inside = false;
    };

    const onPointerDown = (ev) => {
        if (!cfg.clickBurst || reducedMotion) {
            return;
        }
        const [wx, wy] = screenToWorld(ev.clientX, ev.clientY);
        bursts.push({x: wx, y: wy, t0: performance.now()});
        if (bursts.length > 6) {
            bursts.shift();
        }
    };

    resize();

    const startTime = performance.now();
    let lastTime = startTime;
    let raf = 0;
    let destroyed = false;

    // Reusable projected buffers per particle
    const projX = new Float64Array(4);
    const projY = new Float64Array(4);
    const rotVerts = [
        [0, 0, 0],
        [0, 0, 0],
        [0, 0, 0],
        [0, 0, 0],
    ];

    const stepAndRender = (now, staticOnly = false) => {
        const dtMs = staticOnly ? 16.6 : Math.min(48, Math.max(1, now - lastTime));
        lastTime = now;
        const dtScale = dtMs / 16.6667;
        const elapsed = staticOnly ? 2.4 : (now - startTime) * 0.001;
        const introFactor = cfg.intro && !staticOnly ? Math.min(1, elapsed / 1.15) : 1;
        const introEase = 1 - Math.pow(1 - introFactor, 3);

        // Auto-animate gentle orbital focus when pointer is idle
        const idleMs = now - pointer.lastMoveAt;
        if (cfg.autoAnimate && (!pointer.inside || idleMs > 2200 || staticOnly)) {
            const orbitT = elapsed * 0.45;
            pointer.tx = Math.sin(orbitT * 0.9) * worldW * 0.16;
            pointer.ty = Math.cos(orbitT * 0.7) * worldH * 0.14;
        }

        const ptrLerp = staticOnly ? 1 : 1 - Math.pow(1 - cfg.lerpSpeed, dtScale);
        pointer.x += (pointer.tx - pointer.x) * ptrLerp;
        pointer.y += (pointer.ty - pointer.y) * ptrLerp;

        // Expire old click bursts
        while (bursts.length && now - bursts[0].t0 > 750) {
            bursts.shift();
        }

        ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
        ctx.fillStyle = bgColor;
        ctx.fillRect(0, 0, width, height);

        // Subtle radial ambient glow behind the magnetic ring
        const halfW = width * 0.5;
        const halfH = height * 0.5;
        const pxPerUnit = height / worldH;
        const ringScreenX = halfW + pointer.x * pxPerUnit;
        const ringScreenY = halfH + pointer.y * pxPerUnit;
        const haloRadius = cfg.magnetRadius * pxPerUnit * 1.45;
        const halo = ctx.createRadialGradient(
            ringScreenX,
            ringScreenY,
            haloRadius * 0.08,
            ringScreenX,
            ringScreenY,
            haloRadius
        );
        halo.addColorStop(0, "rgba(22, 111, 255, 0.12)");
        halo.addColorStop(0.45, "rgba(35, 70, 125, 0.06)");
        halo.addColorStop(1, "rgba(11, 10, 16, 0)");
        ctx.fillStyle = halo;
        ctx.fillRect(0, 0, width, height);

        const pLerp = staticOnly ? 1 : 1 - Math.pow(1 - cfg.lerpSpeed, dtScale);
        const fieldSpread = 10 / Math.max(1, cfg.fieldStrength);
        const worldScale = (width / worldW + height / worldH) * 0.5;

        for (let i = 0; i < particles.length; i++) {
            const p = particles[i];
            const homeX = p.mx * introEase;
            const homeY = p.my * introEase;
            const dx = homeX - pointer.x;
            const dy = homeY - pointer.y;
            const dist = Math.hypot(dx, dy);

            let tx = homeX + Math.sin(elapsed * 0.55 + p.phase) * cfg.ambient * 1.4;
            let ty = homeY + Math.cos(elapsed * 0.48 + p.phase * 1.3) * cfg.ambient * 1.4;
            let tz = p.mz;
            let inMagnet = false;

            if (dist < cfg.magnetRadius) {
                inMagnet = true;
                const theta = Math.atan2(dy, dx) + cfg.rotationSpeed * elapsed;
                const wave =
                    Math.sin(theta * cfg.waveCount + elapsed * cfg.waveSpeed) * cfg.waveAmplitude * 0.42 +
                    Math.cos(elapsed * cfg.pulseSpeed + p.phase) * 0.22;
                const r = cfg.ringRadius + p.radiusJitter * fieldSpread * 1.65 + wave;
                tx = pointer.x + Math.cos(theta) * r;
                ty = pointer.y + Math.sin(theta) * r;
                tz = p.mz * 0.5 + Math.sin(elapsed * cfg.pulseSpeed * 0.45 + p.phase) * 1.6 * cfg.depthFactor;
            }

            // Click burst impulse
            for (let b = 0; b < bursts.length; b++) {
                const burst = bursts[b];
                const age = (now - burst.t0) * 0.001;
                const bx = tx - burst.x;
                const by = ty - burst.y;
                const bDist = Math.hypot(bx, by);
                if (bDist > 0.01 && bDist < cfg.magnetRadius * 1.6) {
                    const waveFront = age * 22;
                    const band = Math.exp(-Math.pow(bDist - waveFront, 2) * 0.28);
                    const push = band * (1 - age / 0.75) * 4.5;
                    tx += (bx / bDist) * push;
                    ty += (by / bDist) * push;
                }
            }

            if (staticOnly) {
                p.cx = tx;
                p.cy = ty;
                p.cz = tz;
            } else {
                p.cx += (tx - p.cx) * pLerp;
                p.cy += (ty - p.cy) * pLerp;
                p.cz += (tz - p.cz) * pLerp;
            }

            const zCam = fov + p.cz;
            if (zCam <= 4) {
                continue;
            }
            const persp = fov / zCam;
            const sx = halfW + p.cx * worldScale * persp;
            const sy = halfH + p.cy * worldScale * persp;

            if (sx < -24 || sx > width + 24 || sy < -24 || sy > height + 24) {
                continue;
            }

            // Radial color cycling across #166FFF -> #23467D -> #FFFFFF
            const distFromPtr = Math.hypot(p.cx - pointer.x, p.cy - pointer.y);
            const radialU =
                cfg.colorMode === "radial"
                    ? distFromPtr / (cfg.magnetRadius * 1.45) - elapsed * cfg.colorSpeed
                    : elapsed * cfg.colorSpeed + p.phase * 0.15;
            const rgb = samplePalette(palette, radialU);

            // Pulse scale + particle size
            const distToRing = Math.abs(distFromPtr - cfg.ringRadius);
            const ringProximity = inMagnet ? Math.max(0.25, 1 - distToRing / (cfg.ringRadius * 0.9)) : 0.45;
            const pulse = 0.85 + Math.sin(elapsed * cfg.pulseSpeed + p.phase) * 0.16;
            const radiusPx = Math.max(1.5, cfg.particleSize * p.sizeScale * (3.1 + ringProximity * 2.4) * persp * pulse);

            // Orient 3D tetrahedron toward attractor / ring tangent
            const aimAngle = Math.atan2(pointer.y - p.cy, pointer.x - p.cx) + Math.PI * 0.5;
            const yaw = aimAngle + p.spinAxis * 0.5;
            const pitch = 0.42 + Math.sin(elapsed * 0.9 + p.phase) * 0.35;
            const cy = Math.cos(yaw);
            const syaw = Math.sin(yaw);
            const cp = Math.cos(pitch);
            const sp = Math.sin(pitch);

            for (let v = 0; v < 4; v++) {
                const vx0 = TETRA_VERTS[v][0];
                const vy0 = TETRA_VERTS[v][1];
                const vz0 = TETRA_VERTS[v][2];
                // Rotate X (pitch) then Z (yaw)
                const y1 = vy0 * cp - vz0 * sp;
                const z1 = vy0 * sp + vz0 * cp;
                const x2 = vx0 * cy - y1 * syaw;
                const y2 = vx0 * syaw + y1 * cy;
                rotVerts[v][0] = x2;
                rotVerts[v][1] = y2;
                rotVerts[v][2] = z1;
                projX[v] = sx + x2 * radiusPx;
                projY[v] = sy + y2 * radiusPx;
            }

            const baseAlpha = inMagnet ? 0.45 + ringProximity * 0.5 : 0.24;

            for (let f = 0; f < 4; f++) {
                const face = TETRA_FACES[f];
                const a = rotVerts[face[0]];
                const b = rotVerts[face[1]];
                const c = rotVerts[face[2]];

                // Face normal (right-handed cross product)
                const ux = b[0] - a[0];
                const uy = b[1] - a[1];
                const uz = b[2] - a[2];
                const vx = c[0] - a[0];
                const vy = c[1] - a[1];
                const vz = c[2] - a[2];
                const nx = uy * vz - uz * vy;
                const ny = uz * vx - ux * vz;
                const nz = ux * vy - uy * vx;

                // Backface cull in view space
                if (nz <= 0) {
                    continue;
                }
                const nLen = Math.hypot(nx, ny, nz) || 1;
                const ndotl = Math.max(0, (nx * LIGHT_DIR[0] + ny * LIGHT_DIR[1] + nz * LIGHT_DIR[2]) / nLen);
                const shade = 0.56 + ndotl * 0.52;
                const fr = Math.min(255, Math.round(rgb[0] * shade));
                const fg = Math.min(255, Math.round(rgb[1] * shade));
                const fb = Math.min(255, Math.round(rgb[2] * shade));

                ctx.fillStyle = `rgba(${fr},${fg},${fb},${baseAlpha.toFixed(2)})`;
                ctx.beginPath();
                ctx.moveTo(projX[face[0]], projY[face[0]]);
                ctx.lineTo(projX[face[1]], projY[face[1]]);
                ctx.lineTo(projX[face[2]], projY[face[2]]);
                ctx.closePath();
                ctx.fill();
            }
        }
    };

    const tick = (now) => {
        raf = 0;
        if (destroyed) {
            return;
        }
        stepAndRender(now, false);
        if (!reducedMotion) {
            raf = requestAnimationFrame(tick);
        }
    };

    const onMediaChange = (ev) => {
        reducedMotion = Boolean(ev.matches);
        if (reducedMotion) {
            cancelAnimationFrame(raf);
            raf = 0;
            stepAndRender(performance.now(), true);
        } else if (!raf && !destroyed) {
            lastTime = performance.now();
            raf = requestAnimationFrame(tick);
        }
    };

    const onResize = () => {
        resize();
        if (reducedMotion) {
            stepAndRender(performance.now(), true);
        }
    };

    window.addEventListener("resize", onResize, {passive: true});
    window.addEventListener("pointermove", onPointerMove, {passive: true});
    window.addEventListener("pointerdown", onPointerDown, {passive: true});
    document.addEventListener("pointerleave", onPointerLeave);
    if (mediaQuery?.addEventListener) {
        mediaQuery.addEventListener("change", onMediaChange);
    }

    if (reducedMotion) {
        stepAndRender(performance.now(), true);
    } else {
        raf = requestAnimationFrame(tick);
    }

    return {
        destroy() {
            if (destroyed) {
                return;
            }
            destroyed = true;
            cancelAnimationFrame(raf);
            raf = 0;
            window.removeEventListener("resize", onResize);
            window.removeEventListener("pointermove", onPointerMove);
            window.removeEventListener("pointerdown", onPointerDown);
            document.removeEventListener("pointerleave", onPointerLeave);
            if (mediaQuery?.removeEventListener) {
                mediaQuery.removeEventListener("change", onMediaChange);
            }
        },
    };
}

function autoMountLoginAntigravity() {
    if (typeof document === "undefined") {
        return;
    }
    const canvas = document.getElementById("alter3d-login-antigravity");
    if (!canvas || canvas.dataset.agMounted === "1") {
        return;
    }
    canvas.dataset.agMounted = "1";
    mountLoginAntigravity(canvas, DEFAULT_ANTIGRAVITY_CONFIG);
}

if (typeof document !== "undefined") {
    if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", autoMountLoginAntigravity, {once: true});
    } else {
        autoMountLoginAntigravity();
    }
}
