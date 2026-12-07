/*!
 * Antigravity background, Magnet preset - local bundle for the Alter 3D Print launch page.
 *
 * Adapted from the React Bits "Antigravity" background by David Haz
 * https://www.reactbits.dev/backgrounds/antigravity
 * Copyright (c) 2026 David Haz
 * Licensed under the MIT + Commons Clause License Condition v1.0
 * (full text: /alter3d_ecommerce/static/src/launch/licenses/01-React-Bits-MIT.md).
 * The above copyright notice and this permission notice shall be included in all
 * copies or substantial portions of the Software.
 *
 * Port notes: the React Three Fiber instanced mesh is replaced by a dependency-free
 * WebGL2 instanced renderer (capsule signed-distance quads) with a Canvas 2D fallback.
 * Same camera (fov 35, z 50), ring/magnet maths, lerp, pulse and idle auto-animation,
 * plus conic colour mode, intro, press-to-charge, release-to-burst and a light option.
 * Plain browser script (no module system) so it runs under a strict same-origin CSP.
 */
(function (global) {
    "use strict";

    var FOV = 35;
    var CAM_Z = 50;
    var TAN_HALF = Math.tan((FOV * Math.PI) / 360);
    var TAU = Math.PI * 2;
    var FLOATS = 9; // x, y, z, dirX, dirY, scale, r, g, b

    var DEFAULTS = {
        colors: ["#166FFF", "#75A8FF", "#BCDAFF"],
        colorMode: "conic",
        colorSpeed: 0.035,
        particleShape: "capsule",
        count: 1500,
        countSmall: 800,
        smallBreakpoint: 768,
        magnetRadius: 10,
        ringRadius: 7.5,
        waveSpeed: 0.4,
        waveAmplitude: 1,
        particleSize: 1.5,
        lerpSpeed: 0.06,
        autoAnimate: true,
        particleVariance: 1,
        rotationSpeed: 0,
        depthFactor: 1,
        pulseSpeed: 3,
        fieldStrength: 10,
        intro: true,
        pressCharge: true,
        light: false,
        ignoreSelector: "a,button,input,select,textarea,label,summary,dialog,[data-ag-ignore]"
    };

    function parseHex(hex) {
        var clean = String(hex || "").replace("#", "").trim();
        if (clean.length === 3) {
            clean = clean.charAt(0) + clean.charAt(0) + clean.charAt(1) + clean.charAt(1) + clean.charAt(2) + clean.charAt(2);
        }
        if (!/^[0-9a-f]{6}$/i.test(clean)) {
            return [22 / 255, 111 / 255, 255 / 255];
        }
        return [
            parseInt(clean.slice(0, 2), 16) / 255,
            parseInt(clean.slice(2, 4), 16) / 255,
            parseInt(clean.slice(4, 6), 16) / 255
        ];
    }

    function clamp(v, lo, hi) {
        return v < lo ? lo : v > hi ? hi : v;
    }

    function easeOutCubic(t) {
        var k = 1 - t;
        return 1 - k * k * k;
    }

    function perspective(fovDeg, aspect, near, far) {
        var f = 1 / Math.tan((fovDeg * Math.PI) / 360);
        var nf = 1 / (near - far);
        return new Float32Array([
            f / aspect, 0, 0, 0,
            0, f, 0, 0,
            0, 0, (far + near) * nf, -1,
            0, 0, 2 * far * near * nf, 0
        ]);
    }

    var VERT = [
        "#version 300 es",
        "layout(location=0) in vec2 a_corner;",
        "layout(location=1) in vec3 a_pos;",
        "layout(location=2) in vec2 a_dir;",
        "layout(location=3) in float a_scale;",
        "layout(location=4) in vec3 a_color;",
        "uniform mat4 u_proj;",
        "out vec2 v_local;",
        "out vec3 v_color;",
        "const vec2 HALF = vec2(0.34, 0.14);",
        "void main() {",
        "  vec2 local = a_corner * HALF;",
        "  vec2 perp = vec2(-a_dir.y, a_dir.x);",
        "  vec2 offs = (a_dir * local.x + perp * local.y) * a_scale;",
        "  gl_Position = u_proj * vec4(a_pos.xy + offs, a_pos.z - " + CAM_Z.toFixed(1) + ", 1.0);",
        "  v_local = local;",
        "  v_color = a_color;",
        "}"
    ].join("\n");

    var FRAG = [
        "#version 300 es",
        "precision mediump float;",
        "in vec2 v_local;",
        "in vec3 v_color;",
        "uniform float u_alpha;",
        "out vec4 outColor;",
        "void main() {",
        "  vec2 q = vec2(max(abs(v_local.x) - 0.2, 0.0), v_local.y);",
        "  float d = length(q) - 0.1;",
        "  float aa = max(fwidth(d), 1e-4);",
        "  float a = (1.0 - smoothstep(-aa, aa, d)) * u_alpha;",
        "  if (a <= 0.003) { discard; }",
        "  outColor = vec4(v_color * a, a);",
        "}"
    ].join("\n");

    function compile(gl, type, src) {
        var sh = gl.createShader(type);
        gl.shaderSource(sh, src);
        gl.compileShader(sh);
        if (!gl.getShaderParameter(sh, gl.COMPILE_STATUS)) {
            gl.deleteShader(sh);
            return null;
        }
        return sh;
    }

    function createGLRenderer(canvas, count) {
        var gl = null;
        try {
            gl = canvas.getContext("webgl2", {
                alpha: true,
                antialias: false,
                premultipliedAlpha: true,
                depth: false,
                stencil: false,
                powerPreference: "low-power"
            });
        } catch (e) {
            gl = null;
        }
        if (!gl) {
            return null;
        }
        var vs = compile(gl, gl.VERTEX_SHADER, VERT);
        var fs = compile(gl, gl.FRAGMENT_SHADER, FRAG);
        if (!vs || !fs) {
            return null;
        }
        var prog = gl.createProgram();
        gl.attachShader(prog, vs);
        gl.attachShader(prog, fs);
        gl.linkProgram(prog);
        if (!gl.getProgramParameter(prog, gl.LINK_STATUS)) {
            return null;
        }
        var uProj = gl.getUniformLocation(prog, "u_proj");
        var uAlpha = gl.getUniformLocation(prog, "u_alpha");
        var vao = gl.createVertexArray();
        gl.bindVertexArray(vao);

        var quad = gl.createBuffer();
        gl.bindBuffer(gl.ARRAY_BUFFER, quad);
        gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 1, -1, -1, 1, 1, 1]), gl.STATIC_DRAW);
        gl.enableVertexAttribArray(0);
        gl.vertexAttribPointer(0, 2, gl.FLOAT, false, 0, 0);

        var inst = gl.createBuffer();
        gl.bindBuffer(gl.ARRAY_BUFFER, inst);
        gl.bufferData(gl.ARRAY_BUFFER, count * FLOATS * 4, gl.DYNAMIC_DRAW);
        var stride = FLOATS * 4;
        var layout = [[1, 3, 0], [2, 2, 3], [3, 1, 5], [4, 3, 6]];
        for (var i = 0; i < layout.length; i++) {
            gl.enableVertexAttribArray(layout[i][0]);
            gl.vertexAttribPointer(layout[i][0], layout[i][1], gl.FLOAT, false, stride, layout[i][2] * 4);
            gl.vertexAttribDivisor(layout[i][0], 1);
        }
        gl.bindVertexArray(null);

        var lost = false;
        canvas.addEventListener("webglcontextlost", function (ev) {
            ev.preventDefault();
            lost = true;
        });

        return {
            kind: "webgl2",
            resize: function (w, h, dpr) {
                canvas.width = Math.max(1, Math.round(w * dpr));
                canvas.height = Math.max(1, Math.round(h * dpr));
                gl.viewport(0, 0, canvas.width, canvas.height);
                gl.useProgram(prog);
                gl.uniformMatrix4fv(uProj, false, perspective(FOV, w / Math.max(1, h), 0.1, 200));
            },
            draw: function (data, n, light) {
                if (lost) {
                    return;
                }
                gl.clearColor(0, 0, 0, 0);
                gl.clear(gl.COLOR_BUFFER_BIT);
                gl.useProgram(prog);
                gl.uniform1f(uAlpha, light ? 0.96 : 0.92);
                gl.enable(gl.BLEND);
                gl.blendFunc(gl.ONE, gl.ONE_MINUS_SRC_ALPHA);
                gl.bindBuffer(gl.ARRAY_BUFFER, inst);
                gl.bufferSubData(gl.ARRAY_BUFFER, 0, data, 0, n * FLOATS);
                gl.bindVertexArray(vao);
                gl.drawArraysInstanced(gl.TRIANGLE_STRIP, 0, 4, n);
                gl.bindVertexArray(null);
            }
        };
    }

    function create2DRenderer(canvas) {
        var ctx = canvas.getContext("2d");
        if (!ctx) {
            return null;
        }
        var W = 1;
        var H = 1;
        var DPR = 1;
        var BUCKETS = 18;
        var SIZES = 4;
        var paths = [];
        return {
            kind: "canvas2d",
            resize: function (w, h, dpr) {
                W = w;
                H = h;
                DPR = dpr;
                canvas.width = Math.max(1, Math.round(w * dpr));
                canvas.height = Math.max(1, Math.round(h * dpr));
            },
            draw: function (data, n, light) {
                ctx.setTransform(DPR, 0, 0, DPR, 0, 0);
                ctx.clearRect(0, 0, W, H);
                ctx.lineCap = "round";
                ctx.globalAlpha = light ? 0.96 : 0.92;
                var halfH = H * 0.5;
                var halfW = W * 0.5;
                var b;
                for (b = 0; b < BUCKETS * SIZES; b++) {
                    paths[b] = null;
                }
                var colors = [];
                for (var i = 0; i < n; i++) {
                    var o = i * FLOATS;
                    var scale = data[o + 5];
                    if (scale <= 0.02) {
                        continue;
                    }
                    var s = halfH / ((CAM_Z - data[o + 2]) * TAN_HALF);
                    var cx = halfW + data[o] * s;
                    var cy = halfH - data[o + 1] * s;
                    var hx = data[o + 3] * 0.2 * scale * s;
                    var hy = -data[o + 4] * 0.2 * scale * s;
                    var widthPx = 0.2 * scale * s;
                    var sizeIdx = clamp(Math.floor(widthPx / 2.2), 0, SIZES - 1);
                    var lum = data[o + 6] * 0.3 + data[o + 7] * 0.5 + data[o + 8] * 0.2;
                    var colIdx = clamp(Math.floor(lum * BUCKETS), 0, BUCKETS - 1);
                    var key = colIdx * SIZES + sizeIdx;
                    if (!paths[key]) {
                        paths[key] = new Path2D();
                        colors[key] = [data[o + 6], data[o + 7], data[o + 8]];
                    }
                    paths[key].moveTo(cx - hx, cy - hy);
                    paths[key].lineTo(cx + hx, cy + hy);
                }
                for (b = 0; b < BUCKETS * SIZES; b++) {
                    if (!paths[b]) {
                        continue;
                    }
                    var c = colors[b];
                    ctx.strokeStyle = "rgb(" + Math.round(c[0] * 255) + "," + Math.round(c[1] * 255) + "," + Math.round(c[2] * 255) + ")";
                    ctx.lineWidth = (b % SIZES) * 2.2 + 1.1;
                    ctx.stroke(paths[b]);
                }
                ctx.globalAlpha = 1;
            }
        };
    }

    function mount(canvas, userOptions) {
        var noop = {setLight: function () {}, destroy: function () {}, kind: "none"};
        if (!canvas || !canvas.getContext) {
            return noop;
        }
        var opts = {};
        var key;
        for (key in DEFAULTS) {
            if (Object.prototype.hasOwnProperty.call(DEFAULTS, key)) {
                opts[key] = DEFAULTS[key];
            }
        }
        if (userOptions) {
            for (key in userOptions) {
                if (Object.prototype.hasOwnProperty.call(userOptions, key)) {
                    opts[key] = userOptions[key];
                }
            }
        }

        var small = Math.min(global.innerWidth || 1280, global.screen ? global.screen.width || 1280 : 1280) < opts.smallBreakpoint;
        var count = small ? opts.countSmall : opts.count;
        var renderer = createGLRenderer(canvas, count) || create2DRenderer(canvas);
        if (!renderer) {
            return noop;
        }
        canvas.setAttribute("data-renderer", renderer.kind);

        var palette = opts.colors.map(parseHex);
        var light = Boolean(opts.light);
        var motionQuery = global.matchMedia ? global.matchMedia("(prefers-reduced-motion: reduce)") : null;
        var reduced = Boolean(motionQuery && motionQuery.matches);

        var mx = new Float32Array(count);
        var my = new Float32Array(count);
        var mz = new Float32Array(count);
        var nx = new Float32Array(count);
        var ny = new Float32Array(count);
        var cx = new Float32Array(count);
        var cy = new Float32Array(count);
        var cz = new Float32Array(count);
        var vx = new Float32Array(count);
        var vy = new Float32Array(count);
        var pt = new Float32Array(count);
        var speed = new Float32Array(count);
        var radOff = new Float32Array(count);
        var phase = new Float32Array(count);
        var data = new Float32Array(count * FLOATS);

        var i;
        for (i = 0; i < count; i++) {
            nx[i] = Math.random() - 0.5;
            ny[i] = Math.random() - 0.5;
            mz[i] = (Math.random() - 0.5) * 20;
            pt[i] = Math.random() * 100;
            speed[i] = 0.01 + Math.random() / 200;
            radOff[i] = (Math.random() - 0.5) * 2;
            phase[i] = Math.random() * TAU;
            cx[i] = 0;
            cy[i] = 0;
            cz[i] = mz[i];
        }

        var W = 1;
        var H = 1;
        var vw = 50;
        var vh = 31.5;
        var pointer = {ndcX: 0, ndcY: 0, known: false, lastMove: -1e9};
        var vm = {x: 0, y: 0};
        var press = {down: false, charge: 0, burst: 0};
        var elapsed = 0;
        var rot = 0;
        var raf = 0;
        var last = 0;
        var destroyed = false;

        function resize() {
            var rect = canvas.getBoundingClientRect();
            W = Math.max(1, Math.round(rect.width || global.innerWidth || 1280));
            H = Math.max(1, Math.round(rect.height || global.innerHeight || 800));
            var dpr = Math.min(global.devicePixelRatio || 1, 2);
            renderer.resize(W, H, dpr);
            vh = 2 * CAM_Z * TAN_HALF;
            vw = vh * (W / H);
            for (var j = 0; j < count; j++) {
                mx[j] = nx[j] * vw * 1.08;
                my[j] = ny[j] * vh * 1.08;
            }
        }

        function colorAt(u, out, o) {
            var n = palette.length;
            var w = ((u % 1) + 1) % 1;
            var scaled = w * n;
            var i0 = Math.floor(scaled) % n;
            var i1 = (i0 + 1) % n;
            var f = scaled - Math.floor(scaled);
            var a = palette[i0];
            var b = palette[i1];
            var dim = light ? 0.84 : 1;
            out[o] = (a[0] + (b[0] - a[0]) * f) * dim;
            out[o + 1] = (a[1] + (b[1] - a[1]) * f) * dim;
            out[o + 2] = (a[2] + (b[2] - a[2]) * f) * dim;
        }

        function step(dt, nowMs) {
            var frames = dt * 60;
            elapsed += dt;
            var introK = opts.intro && !reduced ? easeOutCubic(clamp(elapsed / 1.6, 0, 1)) : 1;

            var destX;
            var destY;
            var idle = !pointer.known || (opts.autoAnimate && nowMs - pointer.lastMove > 2000);
            if (idle || reduced) {
                destX = Math.sin(elapsed * 0.5) * (vw / 4);
                destY = Math.cos(elapsed * 0.5 * 2) * (vh / 4);
            } else {
                destX = (pointer.ndcX * vw) / 2;
                destY = (pointer.ndcY * vh) / 2;
            }
            destX *= introK;
            destY *= introK;
            var follow = 1 - Math.pow(1 - 0.05, frames);
            vm.x += (destX - vm.x) * follow;
            vm.y += (destY - vm.y) * follow;

            if (press.down) {
                press.charge = Math.min(1, press.charge + dt / 1.1);
            }
            press.burst = Math.max(0, press.burst - dt / 0.9);
            var charge = press.charge;
            rot += (opts.rotationSpeed + charge * 1.8) * dt;

            var ringR = opts.ringRadius * (1 - 0.42 * charge) * (0.3 + 0.7 * introK);
            var magnetR = opts.magnetRadius * (1 + 0.35 * charge);
            var lerp = (1 - Math.pow(1 - opts.lerpSpeed, frames)) * (1 - 0.85 * press.burst);
            var damp = Math.exp(-dt * 2.6);
            var amp = opts.waveAmplitude * (1 + charge * 1.6);
            var deviationK = 5 / (opts.fieldStrength + 0.1);
            var colorShift = elapsed * opts.colorSpeed;

            for (var k = 0; k < count; k++) {
                pt[k] += (speed[k] / 2) * frames;
                var t = pt[k];
                var proj = 1 - cz[k] / 50;
                var ptx = vm.x * proj;
                var pty = vm.y * proj;
                var hx = mx[k] * introK + Math.sin(t * 0.9 + phase[k]) * 0.22;
                var hy = my[k] * introK + Math.cos(t * 0.8 + phase[k]) * 0.22;
                var dx = hx - ptx;
                var dy = hy - pty;
                var dist = Math.sqrt(dx * dx + dy * dy);
                var tx = hx;
                var ty = hy;
                var tz = mz[k] * opts.depthFactor;
                if (dist < magnetR) {
                    var angle = Math.atan2(dy, dx) + rot;
                    var wave = Math.sin(t * opts.waveSpeed + angle) * (0.5 * amp);
                    var r = ringR + wave + radOff[k] * deviationK;
                    tx = ptx + r * Math.cos(angle);
                    ty = pty + r * Math.sin(angle);
                    tz = mz[k] * opts.depthFactor + Math.sin(t) * amp * opts.depthFactor;
                }
                cx[k] += vx[k] * dt;
                cy[k] += vy[k] * dt;
                vx[k] *= damp;
                vy[k] *= damp;
                cx[k] += (tx - cx[k]) * lerp;
                cy[k] += (ty - cy[k]) * lerp;
                cz[k] += (tz - cz[k]) * lerp;

                var ddx = ptx - cx[k];
                var ddy = pty - cy[k];
                var dl = Math.sqrt(ddx * ddx + ddy * ddy) || 1;
                var sf = clamp(1 - Math.abs(dl - ringR) / 10, 0, 1);
                var scale = sf * (0.8 + Math.sin(t * opts.pulseSpeed) * 0.2 * opts.particleVariance) * opts.particleSize * (1 + 0.25 * charge) * introK;

                var o = k * FLOATS;
                data[o] = cx[k];
                data[o + 1] = cy[k];
                data[o + 2] = cz[k];
                data[o + 3] = ddx / dl;
                data[o + 4] = ddy / dl;
                data[o + 5] = scale;
                var u = opts.colorMode === "conic"
                    ? Math.atan2(-ddy, -ddx) / TAU + 0.5 + colorShift
                    : dl / (opts.magnetRadius * 1.45) - colorShift;
                colorAt(u, data, o + 6);
            }
        }

        function burst() {
            var power = 8 + 26 * press.charge;
            var reach = opts.magnetRadius * 2.2;
            for (var k = 0; k < count; k++) {
                var proj = 1 - cz[k] / 50;
                var dx = cx[k] - vm.x * proj;
                var dy = cy[k] - vm.y * proj;
                var d = Math.sqrt(dx * dx + dy * dy) || 0.001;
                if (d < reach) {
                    var f = power * Math.sqrt(1 - d / reach) * (0.75 + Math.random() * 0.5);
                    vx[k] += (dx / d) * f;
                    vy[k] += (dy / d) * f;
                }
            }
            press.burst = 0.4 + 0.6 * press.charge;
            press.charge = 0;
        }

        function render() {
            renderer.draw(data, count, light);
        }

        function frame(now) {
            raf = 0;
            if (destroyed) {
                return;
            }
            var dt = Math.min(0.05, Math.max(0.001, (now - last) / 1000));
            last = now;
            step(dt, now);
            render();
            if (!reduced && !document.hidden) {
                raf = global.requestAnimationFrame(frame);
            }
        }

        function renderStatic() {
            elapsed = 1.9;
            for (var s = 0; s < 260; s++) {
                elapsed = 1.9;
                step(1 / 60, 0);
            }
            render();
        }

        function start() {
            if (raf || destroyed) {
                return;
            }
            if (reduced) {
                renderStatic();
                return;
            }
            last = global.performance.now();
            raf = global.requestAnimationFrame(frame);
        }

        function ignoredTarget(target) {
            if (!target || !target.closest) {
                return false;
            }
            return Boolean(target.closest(opts.ignoreSelector)) || Boolean(document.querySelector("dialog[open]"));
        }

        function onMove(ev) {
            if (reduced) {
                return;
            }
            pointer.ndcX = (ev.clientX / Math.max(1, W)) * 2 - 1;
            pointer.ndcY = -((ev.clientY / Math.max(1, H)) * 2 - 1);
            pointer.known = true;
            pointer.lastMove = global.performance.now();
        }

        function onDown(ev) {
            if (reduced || !opts.pressCharge || ev.button > 0 || ignoredTarget(ev.target)) {
                return;
            }
            onMove(ev);
            press.down = true;
        }

        function onUp() {
            if (!press.down) {
                return;
            }
            press.down = false;
            burst();
        }

        function onResize() {
            resize();
            if (reduced) {
                renderStatic();
            }
        }

        function onVisibility() {
            if (!document.hidden) {
                start();
            }
        }

        function onMotionChange(ev) {
            reduced = Boolean(ev.matches);
            if (reduced) {
                global.cancelAnimationFrame(raf);
                raf = 0;
                press.down = false;
                press.charge = 0;
                renderStatic();
            } else {
                start();
            }
        }

        resize();
        global.addEventListener("resize", onResize, {passive: true});
        global.addEventListener("pointermove", onMove, {passive: true});
        global.addEventListener("pointerdown", onDown, {passive: true});
        global.addEventListener("pointerup", onUp, {passive: true});
        global.addEventListener("pointercancel", onUp, {passive: true});
        global.addEventListener("blur", onUp);
        document.addEventListener("visibilitychange", onVisibility);
        if (motionQuery && motionQuery.addEventListener) {
            motionQuery.addEventListener("change", onMotionChange);
        }
        start();

        return {
            kind: renderer.kind,
            setLight: function (value) {
                light = Boolean(value);
                if (reduced) {
                    renderStatic();
                }
            },
            destroy: function () {
                destroyed = true;
                global.cancelAnimationFrame(raf);
                global.removeEventListener("resize", onResize);
                global.removeEventListener("pointermove", onMove);
                global.removeEventListener("pointerdown", onDown);
                global.removeEventListener("pointerup", onUp);
                global.removeEventListener("pointercancel", onUp);
                global.removeEventListener("blur", onUp);
                document.removeEventListener("visibilitychange", onVisibility);
                if (motionQuery && motionQuery.removeEventListener) {
                    motionQuery.removeEventListener("change", onMotionChange);
                }
            }
        };
    }

    global.AlterLaunchAntigravity = {mount: mount, defaults: DEFAULTS};
})(window);
