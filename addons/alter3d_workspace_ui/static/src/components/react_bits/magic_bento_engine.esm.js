/* License LGPL-3.0 or later; MagicBento physics adapted from React Bits (MIT, static/src/licenses/01-React-Bits-MIT.md). */

const MIN_CELL = 150;
const MIN_PAIR = 200;
const STAGGER = 80;
const DEFAULT_TILT = 6;
const DEFAULT_MAGNET = 6;

const SPRING_LINEAR =
    "linear(0, 0.0603, 0.2033, 0.3821, 0.5633, 0.7258, 0.8584, 0.9574, 1.0242, 1.0634, 1.0809, 1.0828, 1.0747, 1.0613, 1.046, 1.0313, 1.0186, 1.0085, 1.0012, 0.9965, 0.994, 0.9931, 0.9933, 0.9941, 0.9953, 0.9966, 0.9978, 0.9988, 1)";

const DEFAULT_GLOW_BY_THEME = {
    dark: [181, 205, 255], // #b5cdff
    light: [35, 70, 125], // #23467d
};

const clamp = (value, min, max) => Math.min(max, Math.max(min, value));

const parseRgb = (value) => {
    if (!value) {
        return null;
    }
    const text = String(value).trim();
    const hex = /^#?([0-9a-f]{3}|[0-9a-f]{6})$/i.exec(text);
    if (hex) {
        const full = hex[1].length === 3 ? hex[1].replace(/./g, (d) => d + d) : hex[1];
        return [0, 2, 4].map((index) => parseInt(full.slice(index, index + 2), 16));
    }
    const numbers = text.match(/[\d.]+/g);
    if (numbers && numbers.length >= 3 && /^(rgba?\(|[\d.\s,]+$)/i.test(text)) {
        return numbers.slice(0, 3).map((ch) => clamp(Math.round(parseFloat(ch)), 0, 255));
    }
    return null;
};

export function attachMagicBento(root, initialOptions = {}) {
    if (!root) {
        return {
            updateOptions() {},
            replay() {},
            sync() {},
            destroy() {},
        };
    }

    const opts = {
        manageGrid: Boolean(initialOptions.manageGrid),
        columns: Math.max(1, Math.round(initialOptions.columns || 4)),
        rowHeight: Math.max(80, Number(initialOptions.rowHeight || 138)),
        gap: Math.max(0, Number(initialOptions.gap ?? 12)),
        radius: Math.max(0, Number(initialOptions.radius ?? 32)),
        theme: initialOptions.theme ?? null,
        glowColor: initialOptions.glowColor ?? null,
        glowAlpha: Number(initialOptions.glowAlpha ?? 0.85),
        spotAlpha: Number(initialOptions.spotAlpha ?? 0.11),
        spotlightRadius: Math.max(40, Number(initialOptions.spotlightRadius || 300)),
        enableBorderGlow: initialOptions.enableBorderGlow !== false,
        enableSpotlight: initialOptions.enableSpotlight !== false,
        enableTilt: Boolean(initialOptions.enableTilt),
        enableMagnetism: Boolean(initialOptions.enableMagnetism),
        tiltMax: Number(initialOptions.tiltMax ?? DEFAULT_TILT),
        magnetMax: Number(initialOptions.magnetMax ?? DEFAULT_MAGNET),
        clickEffect: Boolean(initialOptions.clickEffect),
        intro: initialOptions.intro !== false,
        disableAnimations: Boolean(initialOptions.disableAnimations),
    };

    const mediaQuery =
        typeof window !== "undefined" && window.matchMedia
            ? window.matchMedia("(prefers-reduced-motion: reduce)")
            : null;
    let reducedMotion = Boolean(mediaQuery && mediaQuery.matches);

    const getMotion = () =>
        !opts.disableAnimations &&
        !reducedMotion &&
        document.documentElement?.dataset?.alterMotion !== "none";

    const pointer = {x: -1e5, y: -1e5, inside: false, down: -1};
    const light = {x: -1e5, y: -1e5, near: 0, ready: false};
    const states = [];
    const wave = {x: 0, y: 0, t: -1, duration: 1.1, reach: 800};

    let cells = [];
    let cards = [];
    let rects = [];
    let bounds = null;
    let dirty = true;
    let raf = 0;
    let last = 0;
    let visible = true;
    let entered = false;
    let settleTimer = 0;
    let introTimer = 0;
    let destroyed = false;
    let activeCols = opts.columns;

    const stateFor = (index, cardEl) => {
        if (!states[index] || states[index].cardEl !== cardEl) {
            states[index] = {
                cardEl,
                hot: 0,
                rx: 0,
                ry: 0,
                tx: 0,
                ty: 0,
                vrx: 0,
                vry: 0,
                vtx: 0,
                vty: 0,
                press: 1,
                vpress: 0,
                active: false,
                written: {},
            };
        }
        return states[index];
    };

    const write = (element, state, name, value) => {
        if (state.written[name] === value) {
            return;
        }
        state.written[name] = value;
        element.style.setProperty(name, value);
    };

    const collectNodes = () => {
        cells = Array.from(root.querySelectorAll(".magic-bento__cell")).filter(
            (cell) => cell.closest(".magic-bento") === root
        );
        cards = cells.map((cell) => {
            const direct = cell.querySelector(":scope > .magic-bento__card");
            if (direct) {
                return direct;
            }
            const nested = cell.querySelector(".magic-bento__card");
            return nested && nested.closest(".magic-bento__cell") === cell ? nested : null;
        });
        states.length = cards.length;
    };

    const applyThemeAndMetrics = () => {
        const corner = Math.max(0, Number(opts.radius ?? 32));
        root.style.setProperty("--mb-radius", `${corner}px`);
        root.style.setProperty("--mb-inner-radius", `${Math.round(clamp(corner * 0.5, 6, 12))}px`);
        root.style.setProperty("--mb-spot-size", `${Math.max(40, opts.spotlightRadius)}px`);
        root.style.setProperty("--mb-border-size", `${Math.round(Math.max(40, opts.spotlightRadius) * 0.75)}px`);
        root.style.setProperty("--mb-glow-alpha", String(opts.glowAlpha));
        root.style.setProperty("--mb-spot-alpha", String(opts.spotAlpha));

        if (typeof CSS !== "undefined" && CSS.supports?.("transition-timing-function", "linear(0, 1)")) {
            root.style.setProperty("--mb-spring", SPRING_LINEAR);
        }

        if (opts.theme === "light" || opts.theme === "dark") {
            root.dataset.mbTheme = opts.theme;
        } else {
            delete root.dataset.mbTheme;
        }

        const explicitRgb = parseRgb(opts.glowColor);
        if (explicitRgb) {
            root.style.setProperty("--mb-glow-rgb", explicitRgb.join(", "));
        } else if (opts.theme === "light" || opts.theme === "dark") {
            root.style.setProperty("--mb-glow-rgb", DEFAULT_GLOW_BY_THEME[opts.theme].join(", "));
        } else {
            root.style.removeProperty("--mb-glow-rgb");
        }
    };

    const applyResponsiveGrid = () => {
        if (!opts.manageGrid) {
            return;
        }
        const width = root.clientWidth;
        if (width <= 0) {
            return;
        }
        const cellW = (count) => (width - opts.gap * (count - 1)) / count;
        const nextCols =
            cellW(opts.columns) >= MIN_CELL
                ? opts.columns
                : opts.columns >= 2 && cellW(2) >= MIN_PAIR
                  ? 2
                  : 1;
        activeCols = Math.max(1, nextCols);
        root.style.gridTemplateColumns = `repeat(${activeCols}, minmax(0, 1fr))`;
        root.style.gridAutoRows =
            activeCols === 1 ? `minmax(${opts.rowHeight}px, auto)` : `${opts.rowHeight}px`;
        root.style.gap = `${opts.gap}px`;
        root.dataset.cols = String(activeCols);

        cells.forEach((cell) => {
            const wantCol = Math.max(1, Number(cell.dataset.colSpan || 1));
            const wantRow = Math.max(1, Number(cell.dataset.rowSpan || 1));
            cell.style.gridColumn = `span ${Math.min(activeCols, wantCol)}`;
            cell.style.gridRow = `span ${wantRow}`;
        });
    };

    const applyMotionAttributes = () => {
        const motion = getMotion();
        if (motion) {
            root.dataset.motion = "";
        } else {
            delete root.dataset.motion;
        }
        if (motion && opts.intro) {
            root.dataset.intro = "";
        } else {
            delete root.dataset.intro;
        }
    };

    const measure = () => {
        dirty = false;
        collectNodes();
        bounds = root.getBoundingClientRect();
        rects = cards.map((card, i) => {
            const target = card || cells[i];
            return target ? target.getBoundingClientRect() : null;
        });
    };

    const startWave = (x, y, duration) => {
        if (!getMotion() || !bounds) {
            return;
        }
        wave.x = x;
        wave.y = y;
        wave.t = 0;
        wave.duration = duration;
        wave.reach =
            Math.max(
                Math.hypot(x - bounds.left, y - bounds.top),
                Math.hypot(x - bounds.right, y - bounds.top),
                Math.hypot(x - bounds.left, y - bounds.bottom),
                Math.hypot(x - bounds.right, y - bounds.bottom)
            ) + 140;
    };

    const resetVisualState = () => {
        cards.forEach((card, index) => {
            if (!card) {
                return;
            }
            const state = stateFor(index, card);
            state.hot = 0;
            state.rx = 0;
            state.ry = 0;
            state.tx = 0;
            state.ty = 0;
            state.vrx = 0;
            state.vry = 0;
            state.vtx = 0;
            state.vty = 0;
            state.press = 1;
            state.vpress = 0;
            delete card.dataset.active;
            write(card, state, "--mb-near", "0.000");
            write(card, state, "--mb-hot", "0.000");
            write(card, state, "--mb-rx", "0.000deg");
            write(card, state, "--mb-ry", "0.000deg");
            write(card, state, "--mb-tx", "0.00px");
            write(card, state, "--mb-ty", "0.00px");
            write(card, state, "--mb-press", "1.0000");
            write(card, state, "--mb-wa", "0.000");
        });
    };

    const frame = (now) => {
        raf = 0;
        if (destroyed) {
            return;
        }
        const dt = Math.min(0.05, (now - last) / 1000 || 0);
        last = now;
        if (dirty) {
            measure();
        }
        const motion = getMotion();
        if (!motion) {
            resetVisualState();
            return;
        }

        let busy = false;
        const margin = opts.spotlightRadius * 0.5;
        const near =
            pointer.inside &&
            bounds &&
            pointer.x > bounds.left - margin &&
            pointer.x < bounds.right + margin &&
            pointer.y > bounds.top - margin &&
            pointer.y < bounds.bottom + margin
                ? 1
                : 0;

        if (!light.ready && near) {
            light.x = pointer.x;
            light.y = pointer.y;
            light.ready = true;
        }

        const follow = 1 - Math.exp(-dt / 0.05);
        light.x += (pointer.x - light.x) * follow;
        light.y += (pointer.y - light.y) * follow;
        const fade = 1 - Math.exp(-dt / (near > light.near ? 0.12 : 0.4));
        light.near += (near - light.near) * fade;
        if (Math.abs(near - light.near) < 0.002) {
            light.near = near;
        } else {
            busy = true;
        }
        if (Math.abs(pointer.x - light.x) + Math.abs(pointer.y - light.y) > 0.3) {
            busy = true;
        }

        let waveRadius = 0;
        let waveAlpha = 0;
        if (wave.t >= 0) {
            wave.t += dt;
            const progress = Math.min(1, wave.t / wave.duration);
            waveRadius = wave.reach * (1 - Math.pow(1 - progress, 2.2));
            waveAlpha = Math.pow(1 - progress, 1.3);
            if (progress >= 1) {
                wave.t = -1;
                waveAlpha = 0;
            } else {
                busy = true;
            }
        }

        cards.forEach((card, index) => {
            const rect = rects[index];
            if (!card || !rect) {
                return;
            }
            const state = stateFor(index, card);
            const lx = light.x - rect.left;
            const ly = light.y - rect.top;
            const px = pointer.x - rect.left;
            const py = pointer.y - rect.top;
            const inside =
                pointer.inside &&
                entered &&
                px >= 0 &&
                py >= 0 &&
                px <= rect.width &&
                py <= rect.height;

            if (inside !== state.active) {
                state.active = inside;
                if (inside) {
                    card.dataset.active = "";
                } else {
                    delete card.dataset.active;
                }
            }

            const hotTarget = inside && opts.enableSpotlight ? 1 : 0;
            state.hot +=
                (hotTarget - state.hot) *
                (1 - Math.exp(-dt / (hotTarget > state.hot ? 0.14 : 0.32)));
            if (Math.abs(hotTarget - state.hot) < 0.002) {
                state.hot = hotTarget;
            } else {
                busy = true;
            }

            const u = clamp(px / Math.max(1, rect.width), 0, 1) - 0.5;
            const v = clamp(py / Math.max(1, rect.height), 0, 1) - 0.5;
            const tilt = inside && opts.enableTilt && motion;
            const magnet = inside && opts.enableMagnetism && motion;
            const targets = [
                tilt ? -v * 2 * opts.tiltMax : 0,
                tilt ? u * 2 * opts.tiltMax : 0,
                magnet ? u * 2 * opts.magnetMax : 0,
                magnet ? v * 2 * opts.magnetMax : 0,
            ];
            const keys = [
                ["rx", "vrx"],
                ["ry", "vry"],
                ["tx", "vtx"],
                ["ty", "vty"],
            ];
            const steps = Math.max(1, Math.ceil(dt / (1 / 240)));
            const h = dt / steps;
            keys.forEach(([key, velocity], k) => {
                for (let step = 0; step < steps; step++) {
                    state[velocity] += (170 * (targets[k] - state[key]) - 20 * state[velocity]) * h;
                    state[key] += state[velocity] * h;
                }
                if (Math.abs(targets[k] - state[key]) < 0.002 && Math.abs(state[velocity]) < 0.01) {
                    state[key] = targets[k];
                    state[velocity] = 0;
                } else {
                    busy = true;
                }
            });

            const pressTarget = pointer.down === index && opts.clickEffect && motion ? 0.985 : 1;
            for (let step = 0; step < steps; step++) {
                state.vpress += (420 * (pressTarget - state.press) - 28 * state.vpress) * h;
                state.press += state.vpress * h;
            }
            if (Math.abs(pressTarget - state.press) < 0.0002 && Math.abs(state.vpress) < 0.001) {
                state.press = pressTarget;
                state.vpress = 0;
            } else {
                busy = true;
            }

            write(card, state, "--mb-x", `${lx.toFixed(1)}px`);
            write(card, state, "--mb-y", `${ly.toFixed(1)}px`);
            write(card, state, "--mb-near", (opts.enableBorderGlow ? light.near : 0).toFixed(3));
            write(card, state, "--mb-hot", state.hot.toFixed(3));
            write(card, state, "--mb-rx", `${state.rx.toFixed(3)}deg`);
            write(card, state, "--mb-ry", `${state.ry.toFixed(3)}deg`);
            write(card, state, "--mb-tx", `${state.tx.toFixed(2)}px`);
            write(card, state, "--mb-ty", `${state.ty.toFixed(2)}px`);
            write(card, state, "--mb-press", state.press.toFixed(4));
            write(card, state, "--mb-wx", `${(wave.x - rect.left).toFixed(1)}px`);
            write(card, state, "--mb-wy", `${(wave.y - rect.top).toFixed(1)}px`);
            write(card, state, "--mb-wr", `${waveRadius.toFixed(1)}px`);
            write(card, state, "--mb-wa", waveAlpha.toFixed(3));
        });

        if (busy && visible && !destroyed) {
            raf = requestAnimationFrame(frame);
        }
    };

    const wake = () => {
        if (raf || !visible || destroyed) {
            return;
        }
        last = performance.now();
        raf = requestAnimationFrame(frame);
    };

    const cardIndex = (target) => {
        if (!(target instanceof Element)) {
            return -1;
        }
        const card = target.closest(".magic-bento__card");
        return card instanceof HTMLElement ? cards.indexOf(card) : -1;
    };

    const onPointerMove = (event) => {
        pointer.x = event.clientX;
        pointer.y = event.clientY;
        pointer.inside = true;
        wake();
    };

    const onPointerOut = (event) => {
        if (event.relatedTarget) {
            return;
        }
        pointer.inside = false;
        pointer.down = -1;
        wake();
    };

    const onPointerDown = (event) => {
        pointer.x = event.clientX;
        pointer.y = event.clientY;
        pointer.inside = true;
        pointer.down = cardIndex(event.target);
        wake();
    };

    const release = () => {
        if (pointer.down < 0) {
            return;
        }
        pointer.down = -1;
        wake();
    };

    const onClick = (event) => {
        const index = cardIndex(event.target);
        const card = cards[index];
        if (!card || !opts.clickEffect || !getMotion()) {
            return;
        }
        if (dirty) {
            measure();
        }
        if (event.detail === 0) {
            const rect = card.getBoundingClientRect();
            startWave(rect.left + rect.width / 2, rect.top + rect.height / 2, 1.1);
        } else {
            startWave(event.clientX, event.clientY, 1.1);
        }
        wake();
    };

    const onScroll = () => {
        dirty = true;
        wake();
    };

    const onMediaChange = (event) => {
        reducedMotion = Boolean(event.matches);
        applyMotionAttributes();
        if (!getMotion()) {
            cancelAnimationFrame(raf);
            raf = 0;
            resetVisualState();
            cells.forEach((cell) => {
                cell.style.setProperty("--mb-delay", "0ms");
                cell.dataset.state = "in";
            });
            entered = true;
        }
    };

    const enter = () => {
        if (destroyed) {
            return;
        }
        collectNodes();
        applyMotionAttributes();
        window.clearTimeout(introTimer);
        window.clearTimeout(settleTimer);
        entered = true;
        if (!getMotion() || !opts.intro) {
            cells.forEach((cell) => {
                cell.style.setProperty("--mb-delay", "0ms");
                cell.dataset.state = "in";
            });
            return;
        }
        let order = 0;
        cells.forEach((cell) => {
            cell.style.setProperty("--mb-delay", `${order++ * STAGGER}ms`);
            cell.dataset.state = "in";
        });
        if (dirty) {
            measure();
        }
        introTimer = window.setTimeout(() => {
            if (destroyed) {
                return;
            }
            measure();
            if (bounds) {
                startWave(bounds.left, bounds.top, 1.7);
            }
            wake();
        }, 260);
        settleTimer = window.setTimeout(() => {
            if (destroyed) {
                return;
            }
            cells.forEach((cell) => cell.style.setProperty("--mb-delay", "0ms"));
        }, order * STAGGER + 2600);
        wake();
    };

    const replay = () => {
        if (destroyed) {
            return;
        }
        cancelAnimationFrame(raf);
        raf = 0;
        window.clearTimeout(introTimer);
        window.clearTimeout(settleTimer);
        collectNodes();
        applyThemeAndMetrics();
        applyMotionAttributes();
        if (!getMotion()) {
            entered = true;
            cells.forEach((cell) => {
                cell.style.setProperty("--mb-delay", "0ms");
                cell.dataset.state = "in";
            });
            return;
        }
        entered = false;
        wave.t = -1;
        cells.forEach((cell) => {
            delete cell.dataset.state;
            cell.style.setProperty("--mb-delay", "0ms");
        });
        // Commit start pose (translate3d(0,16px,0) scale(0.97), opacity:0) so transitionrun fires cleanly
        void root.getBoundingClientRect();
        raf = requestAnimationFrame(() => {
            raf = 0;
            enter();
        });
    };

    collectNodes();
    applyThemeAndMetrics();
    applyMotionAttributes();
    applyResponsiveGrid();
    measure();

    const resizeObserver = new ResizeObserver(() => {
        if (destroyed) {
            return;
        }
        collectNodes();
        applyResponsiveGrid();
        dirty = true;
        wake();
    });
    resizeObserver.observe(root);

    let visibilityObserver = null;
    if (typeof IntersectionObserver !== "undefined") {
        visibilityObserver = new IntersectionObserver((entries) => {
            visible = entries.some((entry) => entry.isIntersecting);
            if (visible) {
                dirty = true;
                wake();
            }
        });
        visibilityObserver.observe(root);
    }

    if (getMotion() && opts.intro) {
        cells.forEach((cell) => {
            delete cell.dataset.state;
        });
        void root.getBoundingClientRect();
        raf = requestAnimationFrame(() => {
            raf = 0;
            enter();
        });
    } else {
        entered = true;
        cells.forEach((cell) => {
            cell.style.setProperty("--mb-delay", "0ms");
            cell.dataset.state = "in";
        });
    }

    window.addEventListener("pointermove", onPointerMove, {passive: true});
    window.addEventListener("pointerdown", onPointerDown, {passive: true});
    window.addEventListener("pointerup", release, {passive: true});
    window.addEventListener("pointercancel", release, {passive: true});
    window.addEventListener("scroll", onScroll, {passive: true, capture: true});
    window.addEventListener("resize", onScroll, {passive: true});
    document.addEventListener("pointerout", onPointerOut);
    root.addEventListener("click", onClick);
    if (mediaQuery && mediaQuery.addEventListener) {
        mediaQuery.addEventListener("change", onMediaChange);
    }

    return {
        updateOptions(next = {}) {
            if (destroyed) {
                return;
            }
            Object.assign(opts, next);
            applyThemeAndMetrics();
            applyMotionAttributes();
            collectNodes();
            applyResponsiveGrid();
            dirty = true;
            if (!getMotion()) {
                cancelAnimationFrame(raf);
                raf = 0;
                resetVisualState();
                cells.forEach((cell) => {
                    cell.style.setProperty("--mb-delay", "0ms");
                    cell.dataset.state = "in";
                });
                entered = true;
            } else {
                cells.forEach((cell) => {
                    if (entered && cell.dataset.state !== "in") {
                        cell.style.setProperty("--mb-delay", "0ms");
                        cell.dataset.state = "in";
                    }
                });
                wake();
            }
        },
        replay,
        sync() {
            if (destroyed) {
                return;
            }
            collectNodes();
            applyThemeAndMetrics();
            applyResponsiveGrid();
            cells.forEach((cell) => {
                if ((entered || !getMotion()) && cell.dataset.state !== "in") {
                    cell.style.setProperty("--mb-delay", "0ms");
                    cell.dataset.state = "in";
                }
            });
            dirty = true;
            wake();
        },
        destroy() {
            if (destroyed) {
                return;
            }
            destroyed = true;
            cancelAnimationFrame(raf);
            raf = 0;
            window.clearTimeout(settleTimer);
            window.clearTimeout(introTimer);
            resizeObserver.disconnect();
            if (visibilityObserver) {
                visibilityObserver.disconnect();
            }
            window.removeEventListener("pointermove", onPointerMove);
            window.removeEventListener("pointerdown", onPointerDown);
            window.removeEventListener("pointerup", release);
            window.removeEventListener("pointercancel", release);
            window.removeEventListener("scroll", onScroll, {capture: true});
            window.removeEventListener("resize", onScroll);
            document.removeEventListener("pointerout", onPointerOut);
            root.removeEventListener("click", onClick);
            if (mediaQuery && mediaQuery.removeEventListener) {
                mediaQuery.removeEventListener("change", onMediaChange);
            }
        },
    };
}
