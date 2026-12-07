/*!
 * MagicBento card engine - plain-script port of the approved ERP Operations MagicBento
 * (addons/alter3d_workspace_ui/static/src/components/react_bits/magic_bento_engine.esm.js).
 *
 * MagicBento physics adapted from React Bits by David Haz (https://reactbits.dev)
 * Copyright (c) 2026 David Haz - MIT + Commons Clause License Condition v1.0
 * (full text: /alter3d_ecommerce/static/src/launch/licenses/01-React-Bits-MIT.md).
 * The above copyright notice and this permission notice shall be included in all
 * copies or substantial portions of the Software.
 *
 * Launch page settings: 32px radius, 12px gap (CSS grid), 300px spotlight at 0.11,
 * 225px edge glow at 0.85, 80ms stagger with the spring entry, glow #b5cdff (dark) or
 * #23467d (light). Stars, tilt, magnetism and click effects stay off, as in the ERP.
 * Only CSSOM custom properties are written (no style attributes in markup), so the
 * engine runs under a strict style-src 'self' Content Security Policy.
 */
(function (global) {
    "use strict";

    var STAGGER = 80;
    var SPRING_LINEAR =
        "linear(0, 0.0603, 0.2033, 0.3821, 0.5633, 0.7258, 0.8584, 0.9574, 1.0242, 1.0634, 1.0809, 1.0828, 1.0747, 1.0613, 1.046, 1.0313, 1.0186, 1.0085, 1.0012, 0.9965, 0.994, 0.9931, 0.9933, 0.9941, 0.9953, 0.9966, 0.9978, 0.9988, 1)";
    var GLOW = {
        dark: "181, 205, 255",
        light: "35, 70, 125"
    };

    function attach(root, initial) {
        if (!root) {
            return {updateOptions: function () {}, destroy: function () {}};
        }
        var opts = {
            theme: (initial && initial.theme) || "dark",
            radius: 32,
            spotlightRadius: 300,
            glowAlpha: 0.85,
            spotAlpha: 0.11,
            intro: !initial || initial.intro !== false
        };
        var mq = global.matchMedia ? global.matchMedia("(prefers-reduced-motion: reduce)") : null;
        var reduced = Boolean(mq && mq.matches);
        var pointer = {x: -1e5, y: -1e5, inside: false};
        var light = {x: -1e5, y: -1e5, near: 0, ready: false};
        var wave = {x: 0, y: 0, t: -1, duration: 1.7, reach: 800};
        var cells = [];
        var cards = [];
        var rects = [];
        var states = [];
        var bounds = null;
        var dirty = true;
        var raf = 0;
        var last = 0;
        var entered = false;
        var destroyed = false;
        var timers = [];

        function motion() {
            return !reduced;
        }

        function collect() {
            cells = Array.prototype.slice.call(root.querySelectorAll(".magic-bento__cell"));
            cards = cells.map(function (cell) {
                return cell.querySelector(".magic-bento__card");
            });
        }

        function applyTheme() {
            var r = root.style;
            r.setProperty("--mb-radius", opts.radius + "px");
            r.setProperty("--mb-inner-radius", Math.round(Math.min(12, Math.max(6, opts.radius * 0.5))) + "px");
            r.setProperty("--mb-spot-size", opts.spotlightRadius + "px");
            r.setProperty("--mb-border-size", Math.round(opts.spotlightRadius * 0.75) + "px");
            r.setProperty("--mb-glow-alpha", String(opts.glowAlpha));
            r.setProperty("--mb-spot-alpha", String(opts.spotAlpha));
            if (global.CSS && global.CSS.supports && global.CSS.supports("transition-timing-function", "linear(0, 1)")) {
                r.setProperty("--mb-spring", SPRING_LINEAR);
            }
            var theme = opts.theme === "light" ? "light" : "dark";
            root.setAttribute("data-mb-theme", theme);
            r.setProperty("--mb-glow-rgb", GLOW[theme]);
        }

        function measure() {
            dirty = false;
            collect();
            bounds = root.getBoundingClientRect();
            rects = cards.map(function (card) {
                return card ? card.getBoundingClientRect() : null;
            });
        }

        function write(card, state, name, value) {
            if (state.w[name] === value) {
                return;
            }
            state.w[name] = value;
            card.style.setProperty(name, value);
        }

        function stateFor(i, card) {
            if (!states[i] || states[i].card !== card) {
                states[i] = {card: card, hot: 0, active: false, w: {}};
            }
            return states[i];
        }

        function frame(now) {
            raf = 0;
            if (destroyed) {
                return;
            }
            var dt = Math.min(0.05, (now - last) / 1000 || 0);
            last = now;
            if (dirty) {
                measure();
            }
            if (!motion()) {
                return;
            }
            var busy = false;
            var margin = opts.spotlightRadius * 0.5;
            var near = pointer.inside && bounds &&
                pointer.x > bounds.left - margin && pointer.x < bounds.right + margin &&
                pointer.y > bounds.top - margin && pointer.y < bounds.bottom + margin ? 1 : 0;
            if (!light.ready && near) {
                light.x = pointer.x;
                light.y = pointer.y;
                light.ready = true;
            }
            var follow = 1 - Math.exp(-dt / 0.05);
            light.x += (pointer.x - light.x) * follow;
            light.y += (pointer.y - light.y) * follow;
            var fade = 1 - Math.exp(-dt / (near > light.near ? 0.12 : 0.4));
            light.near += (near - light.near) * fade;
            if (Math.abs(near - light.near) < 0.002) {
                light.near = near;
            } else {
                busy = true;
            }
            if (Math.abs(pointer.x - light.x) + Math.abs(pointer.y - light.y) > 0.3) {
                busy = true;
            }
            var waveRadius = 0;
            var waveAlpha = 0;
            if (wave.t >= 0) {
                wave.t += dt;
                var p = Math.min(1, wave.t / wave.duration);
                waveRadius = wave.reach * (1 - Math.pow(1 - p, 2.2));
                waveAlpha = Math.pow(1 - p, 1.3);
                if (p >= 1) {
                    wave.t = -1;
                    waveAlpha = 0;
                } else {
                    busy = true;
                }
            }
            for (var i = 0; i < cards.length; i++) {
                var card = cards[i];
                var rect = rects[i];
                if (!card || !rect) {
                    continue;
                }
                var st = stateFor(i, card);
                var px = pointer.x - rect.left;
                var py = pointer.y - rect.top;
                var inside = pointer.inside && entered && px >= 0 && py >= 0 && px <= rect.width && py <= rect.height;
                if (inside !== st.active) {
                    st.active = inside;
                    if (inside) {
                        card.setAttribute("data-active", "");
                    } else {
                        card.removeAttribute("data-active");
                    }
                }
                var target = inside ? 1 : 0;
                st.hot += (target - st.hot) * (1 - Math.exp(-dt / (target > st.hot ? 0.14 : 0.32)));
                if (Math.abs(target - st.hot) < 0.002) {
                    st.hot = target;
                } else {
                    busy = true;
                }
                write(card, st, "--mb-x", (light.x - rect.left).toFixed(1) + "px");
                write(card, st, "--mb-y", (light.y - rect.top).toFixed(1) + "px");
                write(card, st, "--mb-near", light.near.toFixed(3));
                write(card, st, "--mb-hot", st.hot.toFixed(3));
                write(card, st, "--mb-wx", (wave.x - rect.left).toFixed(1) + "px");
                write(card, st, "--mb-wy", (wave.y - rect.top).toFixed(1) + "px");
                write(card, st, "--mb-wr", waveRadius.toFixed(1) + "px");
                write(card, st, "--mb-wa", waveAlpha.toFixed(3));
            }
            if (busy && !destroyed) {
                raf = global.requestAnimationFrame(frame);
            }
        }

        function wake() {
            if (raf || destroyed || !motion()) {
                return;
            }
            last = global.performance.now();
            raf = global.requestAnimationFrame(frame);
        }

        function enter() {
            collect();
            entered = true;
            if (!motion() || !opts.intro) {
                root.removeAttribute("data-intro");
                cells.forEach(function (cell) {
                    cell.style.setProperty("--mb-delay", "0ms");
                    cell.setAttribute("data-state", "in");
                });
                return;
            }
            cells.forEach(function (cell, idx) {
                cell.style.setProperty("--mb-delay", idx * STAGGER + "ms");
                cell.setAttribute("data-state", "in");
            });
            timers.push(global.setTimeout(function () {
                measure();
                if (bounds && motion()) {
                    wave.x = bounds.left;
                    wave.y = bounds.top;
                    wave.t = 0;
                    wave.duration = 1.7;
                    wave.reach = Math.hypot(bounds.width, bounds.height) + 140;
                }
                wake();
            }, 260));
            timers.push(global.setTimeout(function () {
                cells.forEach(function (cell) {
                    cell.style.setProperty("--mb-delay", "0ms");
                });
            }, cells.length * STAGGER + 2600));
        }

        function onMove(ev) {
            if (!motion()) {
                return;
            }
            pointer.x = ev.clientX;
            pointer.y = ev.clientY;
            pointer.inside = true;
            wake();
        }

        function onOut(ev) {
            if (ev.relatedTarget) {
                return;
            }
            pointer.inside = false;
            wake();
        }

        function onScroll() {
            dirty = true;
            wake();
        }

        function onMotion(ev) {
            reduced = Boolean(ev.matches);
            if (reduced) {
                global.cancelAnimationFrame(raf);
                raf = 0;
                wave.t = -1;
                root.removeAttribute("data-motion");
                root.removeAttribute("data-intro");
                for (var i = 0; i < cards.length; i++) {
                    var card = cards[i];
                    if (card) {
                        var st = stateFor(i, card);
                        st.hot = 0;
                        st.active = false;
                        card.removeAttribute("data-active");
                        write(card, st, "--mb-near", "0");
                        write(card, st, "--mb-hot", "0");
                        write(card, st, "--mb-wa", "0");
                    }
                }
            } else {
                root.setAttribute("data-motion", "");
                dirty = true;
                wake();
            }
        }

        collect();
        applyTheme();
        if (motion()) {
            root.setAttribute("data-motion", "");
            if (opts.intro) {
                root.setAttribute("data-intro", "");
            }
        }
        measure();
        var ro = global.ResizeObserver ? new global.ResizeObserver(onScroll) : null;
        if (ro) {
            ro.observe(root);
        }
        void root.getBoundingClientRect();
        global.requestAnimationFrame(function () {
            if (!destroyed) {
                enter();
            }
        });
        global.addEventListener("pointermove", onMove, {passive: true});
        global.addEventListener("pointerdown", onMove, {passive: true});
        global.addEventListener("scroll", onScroll, {passive: true, capture: true});
        global.addEventListener("resize", onScroll, {passive: true});
        document.addEventListener("pointerout", onOut);
        if (mq && mq.addEventListener) {
            mq.addEventListener("change", onMotion);
        }

        return {
            updateOptions: function (next) {
                if (next && next.theme) {
                    opts.theme = next.theme;
                }
                applyTheme();
                dirty = true;
                wake();
            },
            refresh: function () {
                dirty = true;
                wake();
            },
            destroy: function () {
                destroyed = true;
                global.cancelAnimationFrame(raf);
                timers.forEach(global.clearTimeout);
                if (ro) {
                    ro.disconnect();
                }
                global.removeEventListener("pointermove", onMove);
                global.removeEventListener("pointerdown", onMove);
                global.removeEventListener("scroll", onScroll, {capture: true});
                global.removeEventListener("resize", onScroll);
                document.removeEventListener("pointerout", onOut);
                if (mq && mq.removeEventListener) {
                    mq.removeEventListener("change", onMotion);
                }
            }
        };
    }

    global.AlterLaunchMagicBento = {attach: attach};
})(window);
