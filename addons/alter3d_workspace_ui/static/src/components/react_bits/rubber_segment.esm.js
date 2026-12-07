/* License LGPL-3.0 or later; RubberSegment adapted from React Bits (MIT, static/src/licenses/01-React-Bits-MIT.md). */

import {Component, onMounted, onPatched, onWillUnmount, useRef} from "@odoo/owl";

const SIZES = {
    sm: {height: 28, font: 12, pad: 10, min: 36},
    md: {height: 36, font: 13, pad: 14, min: 44},
    lg: {height: 44, font: 14, pad: 18, min: 48},
};

const DEADZONE = 4;
const SLOP = 10;
const RUBBER = 0.55;
const FLICK = 110;

const clamp = (value, min, max) => Math.min(max, Math.max(min, value));
const rubber = (over, dim) => (over * dim * RUBBER) / (dim + RUBBER * Math.abs(over));
const project = (v, glide) => {
    const d = 1 - 0.1 * Math.pow(0.05, glide / 100);
    return ((v / 1000) * d) / (1 - d);
};
const velocityOf = (hist, now) => {
    const recent = hist.filter(([t]) => now - t <= 100);
    if (recent.length < 2) {
        return 0;
    }
    const [t0, x0] = recent[0];
    const [t1, x1] = recent[recent.length - 1];
    return t1 - t0 >= 8 ? ((x1 - x0) / (t1 - t0)) * 1000 : 0;
};
const nearestSlot = (slots, x) => {
    let best = 0;
    for (let i = 1; i < slots.length; i++) {
        if (Math.abs((slots[i].l + slots[i].r) / 2 - x) < Math.abs((slots[best].l + slots[best].r) / 2 - x)) {
            best = i;
        }
    }
    return best;
};

export class RubberSegment extends Component {
    setup() {
        this.trackRef = useRef("track");
        this.thumbRef = useRef("thumb");
        this._slots = [];
        this._box = null;
        this._innerW = 0;
        this._edgeL = 0;
        this._edgeR = 0;
        this._velL = 0;
        this._velR = 0;
        this._targetL = 0;
        this._targetR = 0;
        this._raf = 0;
        this._lastNow = 0;
        this._handoffTimer = 0;
        this._drag = null;
        this._resizeObserver = null;
        this._committed = this.activeIndex;
        this._mounted = false;

        this._mediaQuery =
            typeof window !== "undefined" && window.matchMedia
                ? window.matchMedia("(prefers-reduced-motion: reduce)")
                : null;
        this._reduced = Boolean(this._mediaQuery && this._mediaQuery.matches);
        this._onMediaChange = (ev) => {
            this._reduced = Boolean(ev.matches);
            if (this._isReduced()) {
                this._jumpTo(this.activeIndex);
            }
        };

        onMounted(() => {
            this._mounted = true;
            if (this._mediaQuery && this._mediaQuery.addEventListener) {
                this._mediaQuery.addEventListener("change", this._onMediaChange);
            }
            this._measure();
            if (typeof ResizeObserver !== "undefined" && this.trackRef.el) {
                this._resizeObserver = new ResizeObserver(() => this._measure());
                this._resizeObserver.observe(this.trackRef.el);
            }
            if (typeof document !== "undefined" && document.fonts && document.fonts.ready) {
                document.fonts.ready.then(() => {
                    if (this._mounted) {
                        this._measure();
                    }
                });
            }
        });

        onPatched(() => {
            if (!this._drag && this._committed !== this.activeIndex) {
                const from = this._committed;
                this._committed = this.activeIndex;
                this._measureSlotsOnly();
                this._travel(from, this.activeIndex);
            }
        });

        onWillUnmount(() => {
            this._mounted = false;
            cancelAnimationFrame(this._raf);
            this._raf = 0;
            window.clearTimeout(this._handoffTimer);
            if (this._resizeObserver) {
                this._resizeObserver.disconnect();
                this._resizeObserver = null;
            }
            if (this._mediaQuery && this._mediaQuery.removeEventListener) {
                this._mediaQuery.removeEventListener("change", this._onMediaChange);
            }
        });
    }

    _isReduced() {
        return this._reduced || Boolean(this.props.disableAnimations);
    }

    get normalizedItems() {
        const raw = Array.isArray(this.props.items) ? this.props.items : [];
        return raw.map((item) =>
            typeof item === "string" ? {value: item, label: item} : {value: item.value, label: item.label}
        );
    }

    get activeIndex() {
        const list = this.normalizedItems;
        const idx = list.findIndex((item) => item.value === this.props.value);
        return idx >= 0 ? idx : 0;
    }

    get insetPx() {
        return Number(this.props.inset ?? 3);
    }

    get radiusPx() {
        return Number(this.props.radius ?? 10);
    }

    get thumbRadiusPx() {
        return Math.max(0, this.radiusPx - this.insetPx);
    }

    get rootClass() {
        return `rubber-segment ${this.props.className || ""}`.trim();
    }

    get rootStyle() {
        const preset = SIZES[this.props.size] || SIZES.sm;
        return [
            `--rs-track:${this.props.trackColor || "#27272a"}`,
            `--rs-thumb:${this.props.thumbColor || "#fafafa"}`,
            `--rs-ink:${this.props.textColor || "#fafafa"}`,
            `--rs-ink-active:${this.props.activeTextColor || "#18181b"}`,
            `--rs-radius:${this.radiusPx}px`,
            `--rs-inset:${this.insetPx}px`,
            `--rs-thumb-radius:${this.thumbRadiusPx}px`,
            `--rs-h:${preset.height}px`,
            `--rs-font:${preset.font}px`,
            `--rs-pad:${preset.pad}px`,
            `--rs-min:${preset.min}px`,
        ].join(";");
    }

    _paintClip() {
        const thumb = this.thumbRef.el;
        if (!thumb) {
            return;
        }
        const rightInset = Math.max(0, this._innerW - this._edgeR);
        const leftInset = Math.max(0, this._edgeL);
        thumb.style.clipPath = `inset(0 ${rightInset.toFixed(2)}px 0 ${leftInset.toFixed(2)}px round ${this.thumbRadiusPx}px)`;
    }

    _getItemButtons() {
        const track = this.trackRef.el;
        if (!track) {
            return [];
        }
        return Array.from(track.querySelectorAll(":scope > .rubber-segment__item"));
    }

    _measureSlotsOnly() {
        const track = this.trackRef.el;
        if (!track) {
            return;
        }
        const rect = track.getBoundingClientRect();
        this._box = rect;
        const inset = this.insetPx;
        const buttons = this._getItemButtons();
        this._slots = buttons.map((el) => {
            const r = el.getBoundingClientRect();
            return {l: r.left - rect.left - inset, r: r.right - rect.left - inset};
        });
        this._innerW = Math.max(0, rect.width - inset * 2);
    }

    _measure() {
        this._measureSlotsOnly();
        this._jumpTo(this._committed);
    }

    _jumpTo(index) {
        const s = this._slots[index];
        if (!s) {
            return;
        }
        window.clearTimeout(this._handoffTimer);
        cancelAnimationFrame(this._raf);
        this._raf = 0;
        this._edgeL = s.l;
        this._edgeR = s.r;
        this._targetL = s.l;
        this._targetR = s.r;
        this._velL = 0;
        this._velR = 0;
        this._paintClip();
    }

    _startSpring(targetL, targetR, stiffness = 360, damping = 28) {
        this._targetL = targetL;
        this._targetR = targetR;
        if (this._isReduced()) {
            this._edgeL = targetL;
            this._edgeR = targetR;
            this._velL = 0;
            this._velR = 0;
            this._paintClip();
            return;
        }
        this._stiffness = stiffness;
        this._damping = damping;
        if (!this._raf) {
            this._lastNow = performance.now();
            this._raf = requestAnimationFrame(this._stepSpring.bind(this));
        }
    }

    _stepSpring(now) {
        this._raf = 0;
        if (!this._mounted) {
            return;
        }
        const dt = Math.min(0.04, Math.max(0.004, (now - this._lastNow) / 1000));
        this._lastNow = now;
        const steps = Math.max(1, Math.ceil(dt / (1 / 240)));
        const h = dt / steps;
        const k = this._stiffness || 360;
        const c = this._damping || 28;
        for (let i = 0; i < steps; i++) {
            this._velL += (k * (this._targetL - this._edgeL) - c * this._velL) * h;
            this._edgeL += this._velL * h;
            this._velR += (k * (this._targetR - this._edgeR) - c * this._velR) * h;
            this._edgeR += this._velR * h;
        }
        const doneL = Math.abs(this._targetL - this._edgeL) < 0.15 && Math.abs(this._velL) < 1;
        const doneR = Math.abs(this._targetR - this._edgeR) < 0.15 && Math.abs(this._velR) < 1;
        if (doneL) {
            this._edgeL = this._targetL;
            this._velL = 0;
        }
        if (doneR) {
            this._edgeR = this._targetR;
            this._velR = 0;
        }
        this._paintClip();
        if (!doneL || !doneR) {
            this._raf = requestAnimationFrame(this._stepSpring.bind(this));
        }
    }

    _travel(from, to) {
        const a = this._slots[from];
        const b = this._slots[to];
        if (!b) {
            return;
        }
        window.clearTimeout(this._handoffTimer);
        if (this._isReduced() || !a) {
            this._jumpTo(to);
            return;
        }
        // Phase 1: rubber dilation spanning source -> target
        const stretchL = Math.min(a.l, b.l);
        const stretchR = Math.max(a.r, b.r);
        this._startSpring(stretchL, stretchR, 420, 34);
        // Phase 2: spring snap onto destination slot
        this._handoffTimer = window.setTimeout(() => {
            if (!this._mounted) {
                return;
            }
            this._startSpring(b.l, b.r, 340, 26);
        }, 125);
    }

    _commit(index) {
        const list = this.normalizedItems;
        if (index < 0 || index >= list.length) {
            return;
        }
        this._committed = index;
        if (index === this.activeIndex) {
            return;
        }
        if (this.props.onChange) {
            this.props.onChange(list[index].value, index);
        }
    }

    _localX(ev) {
        const left = this._box ? this._box.left : 0;
        return ev.clientX - left - this.insetPx;
    }

    onItemPointerDown(index, ev) {
        if (this.props.disabled || this._drag || ev.button !== 0) {
            return;
        }
        this._measureSlotsOnly();
        try {
            ev.currentTarget.setPointerCapture(ev.pointerId);
        } catch {
            // Pointer capture optional in synthetic browsers
        }
        const x = this._localX(ev);
        const draggable = this.props.draggable !== false;
        const onThumb = draggable && x >= this._edgeL && x <= this._edgeR;
        this._drag = {
            id: ev.pointerId,
            x0: x,
            slot: index,
            onThumb,
            live: false,
            offset: 0,
            w: 0,
            hist: [[ev.timeStamp, x]],
        };
        if (onThumb) {
            window.clearTimeout(this._handoffTimer);
            cancelAnimationFrame(this._raf);
            this._raf = 0;
            this._velL = 0;
            this._velR = 0;
        } else if (!this._isReduced()) {
            ev.currentTarget.dataset.pressed = "";
        }
    }

    onTrackPointerMove(ev) {
        const d = this._drag;
        if (!d || ev.pointerId !== d.id || !d.onThumb) {
            return;
        }
        const x = this._localX(ev);
        d.hist.push([ev.timeStamp, x]);
        if (d.hist.length > 8) {
            d.hist.shift();
        }
        if (!d.live) {
            if (Math.abs(x - d.x0) < DEADZONE) {
                return;
            }
            d.live = true;
            d.offset = x - this._edgeL;
            d.w = this._edgeR - this._edgeL;
            if (this.trackRef.el) {
                this.trackRef.el.dataset.held = "";
            }
        }
        const width = this._innerW;
        const l = x - d.offset;
        const maxL = width - d.w;
        if (this._isReduced()) {
            const c = clamp(l, 0, maxL);
            this._edgeL = c;
            this._edgeR = c + d.w;
        } else if (l < 0) {
            this._edgeL = 0;
            this._edgeR = d.w - rubber(-l, d.w);
        } else if (l > maxL) {
            this._edgeR = width;
            this._edgeL = maxL + rubber(l - maxL, d.w);
        } else {
            this._edgeL = l;
            this._edgeR = l + d.w;
        }
        this._paintClip();
    }

    _releaseDrag() {
        const d = this._drag;
        this._drag = null;
        if (this.trackRef.el) {
            delete this.trackRef.el.dataset.held;
        }
        if (d) {
            const buttons = this._getItemButtons();
            const el = buttons[d.slot];
            if (el) {
                delete el.dataset.pressed;
            }
        }
        return d;
    }

    onTrackPointerUp(ev) {
        const d = this._drag;
        if (!d || ev.pointerId !== d.id) {
            return;
        }
        this._releaseDrag();
        const x = this._localX(ev);
        if (!d.live) {
            if (Math.abs(x - d.x0) <= SLOP && d.slot !== this._committed) {
                const from = this._committed;
                this._commit(d.slot);
                this._travel(from, d.slot);
            }
            return;
        }
        const v = velocityOf(d.hist, ev.timeStamp);
        const flick = Math.abs(v) > FLICK;
        const list = this.normalizedItems;
        let to = nearestSlot(this._slots, (this._edgeL + this._edgeR) / 2 + project(v, 75));
        if (flick && to === this._committed) {
            to = clamp(to + Math.sign(v), 0, list.length - 1);
        }
        this._commit(to);
        const b = this._slots[to];
        if (!b) {
            return;
        }
        if (this._isReduced()) {
            this._jumpTo(to);
        } else {
            this._startSpring(b.l, b.r, flick ? 310 : 360, flick ? 22 : 28);
        }
    }

    onTrackPointerCancel(ev) {
        const d = this._drag;
        if (!d || ev.pointerId !== d.id) {
            return;
        }
        this._releaseDrag();
        if (!d.live) {
            return;
        }
        const b = this._slots[this._committed];
        if (b) {
            if (this._isReduced()) {
                this._jumpTo(this._committed);
            } else {
                this._startSpring(b.l, b.r, 360, 28);
            }
        }
    }

    onItemClick(index, ev) {
        // Handle keyboard activation (Enter/Space) or synthetic .click() in tests
        if (this.props.disabled || index === this._committed) {
            return;
        }
        if (ev.detail === 0 || !this._drag) {
            this._measureSlotsOnly();
            const from = this._committed;
            this._commit(index);
            this._travel(from, index);
        }
    }

    onItemKeyDown(ev) {
        if (this.props.disabled) {
            return;
        }
        const list = this.normalizedItems;
        const last = list.length - 1;
        const idx = this.activeIndex;
        let next = null;
        if (ev.key === "ArrowRight" || ev.key === "ArrowDown") {
            next = Math.min(last, idx + 1);
        } else if (ev.key === "ArrowLeft" || ev.key === "ArrowUp") {
            next = Math.max(0, idx - 1);
        } else if (ev.key === "Home") {
            next = 0;
        } else if (ev.key === "End") {
            next = last;
        }
        if (next === null) {
            return;
        }
        ev.preventDefault();
        if (next === idx) {
            return;
        }
        this._measureSlotsOnly();
        const from = this._committed;
        this._commit(next);
        this._travel(from, next);
        const buttons = this._getItemButtons();
        if (buttons[next]) {
            buttons[next].focus();
        }
    }
}

RubberSegment.template = "alter3d_workspace_ui.RubberSegment";
RubberSegment.props = {
    items: {type: Array},
    value: {type: String},
    onChange: {type: Function},
    size: {type: String, optional: true},
    radius: {type: Number, optional: true},
    inset: {type: Number, optional: true},
    trackColor: {type: String, optional: true},
    thumbColor: {type: String, optional: true},
    textColor: {type: String, optional: true},
    activeTextColor: {type: String, optional: true},
    equalSlots: {type: Boolean, optional: true},
    draggable: {type: Boolean, optional: true},
    disabled: {type: Boolean, optional: true},
    disableAnimations: {type: Boolean, optional: true},
    ariaLabel: {type: String, optional: true},
    className: {type: String, optional: true},
};
