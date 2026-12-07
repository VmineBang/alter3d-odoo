/*!
 * Scratch card (Coupon configuration) - local Canvas 2D implementation for the
 * Alter 3D Print launch ticket. Written from the public behaviour description of the
 * React Bits Pro Scratch Card docs (Silver foil, Crumble finish); no Pro source used.
 * License: LGPL-3.0-or-later, as the alter3d_ecommerce module.
 *
 * The canvas only ever holds the foil. The ticket under the foil is a DOM block that
 * the page fills from the server reply after the ticket is issued, so no code or
 * outcome is drawn into this canvas or shipped in this file.
 */
(function (global) {
    "use strict";

    var BASE_W = 360;
    var BASE_H = 224;

    function roundRect(ctx, x, y, w, h, r) {
        var rr = Math.min(r, w / 2, h / 2);
        ctx.beginPath();
        ctx.moveTo(x + rr, y);
        ctx.lineTo(x + w - rr, y);
        ctx.arcTo(x + w, y, x + w, y + rr, rr);
        ctx.lineTo(x + w, y + h - rr);
        ctx.arcTo(x + w, y + h, x + w - rr, y + h, rr);
        ctx.lineTo(x + rr, y + h);
        ctx.arcTo(x, y + h, x, y + h - rr, rr);
        ctx.lineTo(x, y + rr);
        ctx.arcTo(x, y, x + rr, y, rr);
        ctx.closePath();
    }

    function rand(a, b) {
        return a + Math.random() * (b - a);
    }

    function mount(config) {
        var canvas = config.canvas;
        var fxCanvas = config.fxCanvas || null;
        var wrap = config.wrap || canvas.parentNode;
        var radius = config.radius || 18;
        var brushBase = config.brush || 22;
        var threshold = config.threshold || 0.6;
        var label = config.label || "";
        var onReveal = config.onReveal || function () {};
        var onProgress = config.onProgress || function () {};
        var ctx = canvas.getContext("2d");
        var fx = fxCanvas ? fxCanvas.getContext("2d") : null;
        var mq = global.matchMedia ? global.matchMedia("(prefers-reduced-motion: reduce)") : null;
        var reduced = Boolean(mq && mq.matches);

        var W = BASE_W;
        var H = BASE_H;
        var dpr = 1;
        var scale = 1;
        var foil = document.createElement("canvas");
        var mask = document.createElement("canvas");
        var probe = document.createElement("canvas");
        var snapshot = document.createElement("canvas");
        var foilCtx = foil.getContext("2d");
        var maskCtx = mask.getContext("2d");
        var probeCtx = probe.getContext("2d", {willReadFrequently: true});
        var snapCtx = snapshot.getContext("2d");

        var maskReady = false;
        var fxW = 0;
        var fxH = 0;
        var fxOffX = 0;
        var fxOffY = 0;
        var fxScaleX = 1;
        var fxScaleY = 1;
        var fragments = [];
        var tiles = [];
        var crumbleStart = 0;
        var state = "idle"; // idle | crumbling | revealed
        var scratching = false;
        var lastPt = null;
        var origin = {x: BASE_W / 2, y: BASE_H / 2};
        var sheen = {x: 0.5, y: 0.5, inside: false, intro: 0};
        var lastProbe = 0;
        var raf = 0;
        var last = 0;
        var t0 = global.performance.now();
        var destroyed = false;

        function drawFoil() {
            foil.width = Math.round(W * dpr);
            foil.height = Math.round(H * dpr);
            var c = foilCtx;
            c.setTransform(dpr, 0, 0, dpr, 0, 0);
            c.clearRect(0, 0, W, H);
            c.save();
            roundRect(c, 0, 0, W, H, radius * scale);
            c.clip();
            var g = c.createLinearGradient(0, 0, W, H);
            g.addColorStop(0, "#b9bfc8");
            g.addColorStop(0.22, "#eef1f5");
            g.addColorStop(0.45, "#a9b0ba");
            g.addColorStop(0.68, "#e3e6eb");
            g.addColorStop(1, "#b3b9c3");
            c.fillStyle = g;
            c.fillRect(0, 0, W, H);
            var i;
            for (i = 0; i < H; i += 2) {
                c.fillStyle = "rgba(255,255,255," + (0.03 + Math.random() * 0.05).toFixed(3) + ")";
                c.fillRect(0, i, W, 1);
            }
            var dots = Math.round(W * H * 0.035);
            for (i = 0; i < dots; i++) {
                var shade = Math.random() < 0.5 ? "255,255,255" : "70,78,92";
                c.fillStyle = "rgba(" + shade + "," + (0.05 + Math.random() * 0.12).toFixed(3) + ")";
                c.fillRect(Math.random() * W, Math.random() * H, 1, 1);
            }
            c.strokeStyle = "rgba(255,255,255,0.45)";
            c.lineWidth = 1;
            c.setLineDash([4 * scale, 4 * scale]);
            roundRect(c, 9 * scale, 9 * scale, W - 18 * scale, H - 18 * scale, Math.max(4, (radius - 8) * scale));
            c.stroke();
            c.setLineDash([]);
            if (label) {
                var size = Math.max(11, Math.round(17 * scale));
                c.font = "650 " + size + "px Geist, system-ui, sans-serif";
                c.textAlign = "center";
                c.textBaseline = "middle";
                if ("letterSpacing" in c) {
                    c.letterSpacing = Math.round(3 * scale) + "px";
                }
                c.fillStyle = "rgba(255,255,255,0.7)";
                c.fillText(label, W / 2, H / 2 + 1);
                c.fillStyle = "rgba(72,80,94,0.55)";
                c.fillText(label, W / 2, H / 2);
            }
            c.restore();
        }

        function initMask(previous) {
            mask.width = Math.round(W * dpr);
            mask.height = Math.round(H * dpr);
            maskCtx.setTransform(1, 0, 0, 1, 0, 0);
            maskCtx.clearRect(0, 0, mask.width, mask.height);
            if (previous) {
                maskCtx.drawImage(previous, 0, 0, mask.width, mask.height);
            } else {
                maskCtx.setTransform(dpr, 0, 0, dpr, 0, 0);
                maskCtx.fillStyle = "#000";
                roundRect(maskCtx, 0, 0, W, H, radius * scale);
                maskCtx.fill();
            }
            maskCtx.setTransform(dpr, 0, 0, dpr, 0, 0);
        }

        function sizeFx() {
            if (!fxCanvas) {
                return;
            }
            var r = fxCanvas.getBoundingClientRect();
            var cr = canvas.getBoundingClientRect();
            fxW = Math.max(1, Math.round(r.width));
            fxH = Math.max(1, Math.round(r.height));
            fxOffX = cr.left - r.left;
            fxOffY = cr.top - r.top;
            fxScaleX = (cr.width || W) / W;
            fxScaleY = (cr.height || H) / H;
            fxCanvas.width = Math.round(fxW * dpr);
            fxCanvas.height = Math.round(fxH * dpr);
        }

        function resize() {
            var nextDpr = Math.min(global.devicePixelRatio || 1, 2);
            var needsInit = !maskReady || nextDpr !== dpr;
            scale = 1;
            W = BASE_W;
            H = BASE_H;
            if (needsInit) {
                var prevMask = null;
                if (maskReady && state === "idle") {
                    prevMask = document.createElement("canvas");
                    prevMask.width = mask.width;
                    prevMask.height = mask.height;
                    prevMask.getContext("2d").drawImage(mask, 0, 0);
                }
                dpr = nextDpr;
                canvas.width = Math.round(W * dpr);
                canvas.height = Math.round(H * dpr);
                drawFoil();
                initMask(prevMask);
                maskReady = true;
            }
            sizeFx();
            compose(global.performance.now());
        }

        function compose(now) {
            ctx.setTransform(1, 0, 0, 1, 0, 0);
            ctx.clearRect(0, 0, canvas.width, canvas.height);
            if (state === "revealed") {
                return;
            }
            if (state === "crumbling") {
                drawCrumble(now);
                return;
            }
            ctx.drawImage(foil, 0, 0);
            ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
            var elapsed = (now - t0) / 1000;
            var sx;
            var tilt;
            if (sheen.intro < 1 && !reduced) {
                sx = -0.4 + sheen.intro * 1.8;
                tilt = 0.25;
            } else if (sheen.inside) {
                sx = sheen.x;
                tilt = (sheen.y - 0.5) * 0.8;
            } else {
                sx = reduced ? 0.35 : 0.5 + Math.sin(elapsed * 0.7) * 0.32;
                tilt = reduced ? 0.2 : Math.cos(elapsed * 0.5) * 0.25;
            }
            var cxp = sx * W;
            var band = W * 0.34;
            var g = ctx.createLinearGradient(cxp - band, -tilt * H, cxp + band, H + tilt * H);
            g.addColorStop(0, "rgba(255,255,255,0)");
            g.addColorStop(0.42, "rgba(255,255,255,0.10)");
            g.addColorStop(0.5, "rgba(255,255,255,0.42)");
            g.addColorStop(0.58, "rgba(210,228,255,0.12)");
            g.addColorStop(1, "rgba(255,255,255,0)");
            ctx.globalCompositeOperation = "lighter";
            ctx.fillStyle = g;
            roundRect(ctx, 0, 0, W, H, radius * scale);
            ctx.fill();
            ctx.globalCompositeOperation = "destination-in";
            ctx.setTransform(1, 0, 0, 1, 0, 0);
            ctx.drawImage(mask, 0, 0);
            ctx.globalCompositeOperation = "source-over";
        }

        function spawnFragments(x, y, n, spread) {
            if (!fx || reduced) {
                return;
            }
            for (var i = 0; i < n; i++) {
                var verts = [];
                var sides = 3 + Math.floor(Math.random() * 3);
                var size = rand(1.6, 4.6) * Math.max(0.8, scale);
                for (var v = 0; v < sides; v++) {
                    var a = (v / sides) * Math.PI * 2 + rand(-0.4, 0.4);
                    verts.push([Math.cos(a) * size * rand(0.6, 1.2), Math.sin(a) * size * rand(0.6, 1.2)]);
                }
                var tone = Math.round(rand(150, 235));
                fragments.push({
                    x: x + rand(-spread, spread),
                    y: y + rand(-spread, spread),
                    vx: rand(-70, 70),
                    vy: rand(-90, 10),
                    rot: rand(0, Math.PI * 2),
                    vr: rand(-9, 9),
                    life: 1,
                    decay: rand(0.55, 0.9),
                    verts: verts,
                    color: "rgb(" + tone + "," + (tone + 4) + "," + Math.min(255, tone + 12) + ")"
                });
            }
            if (fragments.length > 260) {
                fragments.splice(0, fragments.length - 260);
            }
        }

        function stepFragments(dt) {
            if (!fx) {
                return false;
            }
            fx.setTransform(dpr, 0, 0, dpr, 0, 0);
            fx.clearRect(0, 0, fxW, fxH);
            var alive = false;
            for (var i = fragments.length - 1; i >= 0; i--) {
                var f = fragments[i];
                f.vy += 900 * dt;
                f.vx *= 0.985;
                f.x += f.vx * dt;
                f.y += f.vy * dt;
                f.rot += f.vr * dt;
                f.life -= f.decay * dt;
                if (f.life <= 0 || f.y * fxScaleY + fxOffY > fxH + 10) {
                    fragments.splice(i, 1);
                    continue;
                }
                alive = true;
                fx.save();
                fx.globalAlpha = Math.max(0, Math.min(1, f.life * 1.4));
                fx.translate(f.x * fxScaleX + fxOffX, f.y * fxScaleY + fxOffY);
                fx.rotate(f.rot);
                fx.fillStyle = f.color;
                fx.beginPath();
                fx.moveTo(f.verts[0][0], f.verts[0][1]);
                for (var v = 1; v < f.verts.length; v++) {
                    fx.lineTo(f.verts[v][0], f.verts[v][1]);
                }
                fx.closePath();
                fx.fill();
                fx.restore();
            }
            return alive;
        }

        function erase(from, to) {
            var brush = brushBase * scale;
            maskCtx.globalCompositeOperation = "destination-out";
            maskCtx.lineCap = "round";
            maskCtx.lineJoin = "round";
            maskCtx.lineWidth = brush * 2;
            maskCtx.beginPath();
            maskCtx.moveTo(from.x, from.y);
            maskCtx.lineTo(to.x + 0.01, to.y + 0.01);
            maskCtx.stroke();
            maskCtx.globalCompositeOperation = "source-over";
            var len = Math.hypot(to.x - from.x, to.y - from.y);
            spawnFragments(to.x, to.y, Math.min(5, 1 + Math.ceil(len / 9)), brush * 0.5);
        }

        function coverageGrid(cols, rows) {
            probe.width = cols;
            probe.height = rows;
            probeCtx.clearRect(0, 0, cols, rows);
            probeCtx.drawImage(mask, 0, 0, cols, rows);
            return probeCtx.getImageData(0, 0, cols, rows).data;
        }

        function progress() {
            var cols = 72;
            var rows = 45;
            var px = coverageGrid(cols, rows);
            var total = 0;
            var cleared = 0;
            for (var i = 0; i < cols * rows; i++) {
                var x = i % cols;
                var y = Math.floor(i / cols);
                var corner = (x < 3 || x > cols - 4) && (y < 3 || y > rows - 4);
                if (corner) {
                    continue;
                }
                total += 1;
                if (px[i * 4 + 3] < 128) {
                    cleared += 1;
                }
            }
            return total ? cleared / total : 0;
        }

        function checkProgress(force) {
            var now = global.performance.now();
            if (!force && now - lastProbe < 120) {
                return;
            }
            lastProbe = now;
            var p = progress();
            onProgress(p);
            if (p >= threshold && state === "idle") {
                crumble();
            }
        }

        function crumble() {
            if (state !== "idle") {
                return;
            }
            scratching = false;
            if (reduced) {
                finish();
                return;
            }
            snapshot.width = canvas.width;
            snapshot.height = canvas.height;
            snapCtx.clearRect(0, 0, snapshot.width, snapshot.height);
            snapCtx.drawImage(canvas, 0, 0);
            var cell = Math.max(14, Math.round(18 * scale));
            var cols = Math.ceil(W / cell);
            var rows = Math.ceil(H / cell);
            var cov = coverageGrid(cols, rows);
            tiles = [];
            for (var y = 0; y < rows; y++) {
                for (var x = 0; x < cols; x++) {
                    var alpha = cov[(y * cols + x) * 4 + 3];
                    if (alpha < 14) {
                        continue;
                    }
                    var tx = x * cell + cell / 2;
                    var ty = y * cell + cell / 2;
                    var d = Math.hypot(tx - origin.x, ty - origin.y);
                    tiles.push({
                        x: x * cell,
                        y: y * cell,
                        s: cell,
                        delay: Math.min(420, d * 1.25) + rand(0, 90),
                        rot: rand(-0.5, 0.5),
                        jx: rand(-3, 3),
                        drop: rand(4, 10),
                        spawned: false
                    });
                }
            }
            crumbleStart = global.performance.now();
            state = "crumbling";
            canvas.classList.add("is-crumbling");
            wake();
        }

        function drawCrumble(now) {
            var elapsed = now - crumbleStart;
            var DURATION = 560;
            var done = true;
            ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
            for (var i = 0; i < tiles.length; i++) {
                var t = tiles[i];
                var p = (elapsed - t.delay) / DURATION;
                if (p >= 1) {
                    continue;
                }
                done = false;
                p = Math.max(0, p);
                var e = p * p * (3 - 2 * p);
                if (!t.spawned && p > 0.25) {
                    t.spawned = true;
                    if (Math.random() < 0.55) {
                        spawnFragments(t.x + t.s / 2, t.y + t.s / 2, 1 + Math.floor(Math.random() * 2), t.s * 0.3);
                    }
                }
                var sc = 1 - 0.8 * e;
                ctx.save();
                ctx.globalAlpha = 1 - e;
                ctx.translate(t.x + t.s / 2 + t.jx * e, t.y + t.s / 2 + t.drop * e * e);
                ctx.rotate(t.rot * e);
                ctx.scale(sc, sc);
                ctx.drawImage(snapshot, t.x * dpr, t.y * dpr, t.s * dpr, t.s * dpr, -t.s / 2, -t.s / 2, t.s, t.s);
                ctx.restore();
            }
            if (done) {
                finish();
            }
        }

        function finish() {
            state = "revealed";
            scratching = false;
            tiles = [];
            ctx.setTransform(1, 0, 0, 1, 0, 0);
            ctx.clearRect(0, 0, canvas.width, canvas.height);
            canvas.classList.remove("is-crumbling");
            canvas.classList.add("is-revealed");
            wrap.classList.add("is-revealed");
            onReveal();
        }

        function local(ev) {
            var r = canvas.getBoundingClientRect();
            var sx = canvas.width / Math.max(1, r.width);
            var sy = canvas.height / Math.max(1, r.height);
            return {
                x: ((ev.clientX - r.left) * sx) / dpr,
                y: ((ev.clientY - r.top) * sy) / dpr
            };
        }

        function onDown(ev) {
            if (state !== "idle" || (ev.pointerType === "mouse" && ev.button !== 0)) {
                return;
            }
            ev.preventDefault();
            try {
                canvas.setPointerCapture(ev.pointerId);
            } catch (e) {
                /* pointer capture is optional */
            }
            scratching = true;
            var p = local(ev);
            lastPt = p;
            origin = p;
            erase(p, p);
            wake();
        }

        function onMove(ev) {
            if (scratching) {
                ev.preventDefault();
            }
            var p = local(ev);
            sheen.x = p.x / W;
            sheen.y = p.y / H;
            sheen.inside = true;
            if (scratching && state === "idle") {
                erase(lastPt || p, p);
                lastPt = p;
                origin = p;
                checkProgress(false);
            }
            wake();
        }

        function onUp() {
            if (!scratching) {
                return;
            }
            scratching = false;
            lastPt = null;
            checkProgress(true);
        }

        function onLeave() {
            sheen.inside = false;
            wake();
        }

        function animating() {
            return state === "crumbling" || fragments.length > 0 || (state === "idle" && !reduced);
        }

        function frame(now) {
            raf = 0;
            if (destroyed) {
                return;
            }
            var dt = Math.min(0.05, Math.max(0.001, (now - last) / 1000));
            last = now;
            if (sheen.intro < 1) {
                sheen.intro = Math.min(1, sheen.intro + dt / 1.1);
            }
            compose(now);
            stepFragments(dt);
            if (animating() && !document.hidden) {
                raf = global.requestAnimationFrame(frame);
            }
        }

        function wake() {
            if (raf || destroyed) {
                return;
            }
            last = global.performance.now();
            raf = global.requestAnimationFrame(frame);
        }

        function onResize() {
            resize();
            wake();
        }

        function onMotionChange(ev) {
            reduced = Boolean(ev.matches);
            if (reduced) {
                sheen.intro = 1;
                fragments = [];
                global.cancelAnimationFrame(raf);
                raf = 0;
                if (fx) {
                    fx.setTransform(1, 0, 0, 1, 0, 0);
                    fx.clearRect(0, 0, fxCanvas.width, fxCanvas.height);
                }
                if (state === "crumbling") {
                    finish();
                } else {
                    compose(global.performance.now());
                }
            } else {
                wake();
            }
        }

        canvas.addEventListener("pointerdown", onDown);
        canvas.addEventListener("pointermove", onMove);
        canvas.addEventListener("pointerup", onUp);
        canvas.addEventListener("pointercancel", onUp);
        canvas.addEventListener("pointerleave", onLeave);
        global.addEventListener("resize", onResize, {passive: true});
        document.addEventListener("visibilitychange", wake);
        if (mq && mq.addEventListener) {
            mq.addEventListener("change", onMotionChange);
        }

        resize();
        if (reduced) {
            sheen.intro = 1;
        } else {
            wrap.classList.remove("is-settling");
            void wrap.offsetWidth;
            wrap.classList.add("is-settling");
        }
        wake();

        return {
            reveal: function () {
                if (state === "idle") {
                    origin = {x: W / 2, y: H / 2};
                    crumble();
                }
            },
            revealNow: function () {
                if (state !== "revealed") {
                    finish();
                }
            },
            setLabel: function (text) {
                label = text || "";
                drawFoil();
                compose(global.performance.now());
            },
            isRevealed: function () {
                return state === "revealed";
            },
            destroy: function () {
                destroyed = true;
                global.cancelAnimationFrame(raf);
                canvas.removeEventListener("pointerdown", onDown);
                canvas.removeEventListener("pointermove", onMove);
                canvas.removeEventListener("pointerup", onUp);
                canvas.removeEventListener("pointercancel", onUp);
                canvas.removeEventListener("pointerleave", onLeave);
                global.removeEventListener("resize", onResize);
                document.removeEventListener("visibilitychange", wake);
                if (mq && mq.removeEventListener) {
                    mq.removeEventListener("change", onMotionChange);
                }
                if (fx) {
                    fx.setTransform(1, 0, 0, 1, 0, 0);
                    fx.clearRect(0, 0, fxCanvas.width, fxCanvas.height);
                }
            }
        };
    }

    global.AlterLaunchScratch = {mount: mount};
})(window);
