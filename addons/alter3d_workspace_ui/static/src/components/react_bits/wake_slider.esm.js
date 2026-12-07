/* License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl-3.0). */

import {Component, onMounted, onPatched, onWillUnmount, useRef, useState} from "@odoo/owl";

function clamp(val, min, max) {
    return Math.max(min, Math.min(max, val));
}

export class WakeSlider extends Component {
    setup() {
        this.trackRef = useRef("track");
        this.state = useState({
            hovering: false,
            hoverValue: null,
        });

        this._rafId = 0;
        this._lastFrameTs = 0;
        this._startTs = typeof performance !== "undefined" ? performance.now() : 0;
        this._barHeights = [];
        this._focusPos = 0;
        this._targetFocusPos = 0;
        this._focusVel = 0;
        this._wakeStrength = 0;
        this._isPointerDown = false;
        this._mq =
            typeof window !== "undefined" && window.matchMedia
                ? window.matchMedia("(prefers-reduced-motion: reduce)")
                : null;
        this._systemReduced = Boolean(this._mq && this._mq.matches);
        this._onMotionChange = (ev) => {
            this._systemReduced = Boolean(ev.matches);
            if (this.isReducedMotion) {
                this._stopLoop();
                this._applyBarHeightsImmediate();
            } else if (this._needsAnimationLoop()) {
                this._startLoop();
            }
        };

        onMounted(() => {
            this._mq?.addEventListener?.("change", this._onMotionChange);
            this._initBars();
            this._applyBarHeightsImmediate();
            if (this._needsAnimationLoop()) {
                this._startLoop();
            }
        });

        onPatched(() => {
            this._initBars();
            if (this._needsAnimationLoop()) {
                this._startLoop();
            } else {
                this._stopLoop();
                this._applyBarHeightsImmediate();
            }
        });

        onWillUnmount(() => {
            this._mq?.removeEventListener?.("change", this._onMotionChange);
            this._stopLoop();
        });
    }

    get isReducedMotion() {
        return Boolean(
            this.props.disableAnimations ||
                this._systemReduced ||
                (typeof document !== "undefined" && document.documentElement?.dataset?.alterMotion === "none")
        );
    }

    get barCount() {
        return Math.max(8, Math.min(48, Math.round(Number(this.props.barCount ?? 26))));
    }

    get restHeight() {
        return Math.max(8, Number(this.props.restHeight ?? 18));
    }

    get peakHeight() {
        return Math.max(this.restHeight + 4, Number(this.props.peakHeight ?? 48));
    }

    get reach() {
        return Math.max(1.5, Number(this.props.reach ?? 7));
    }

    get skew() {
        return clamp(Number(this.props.skew ?? 0.6), 0, 1.5);
    }

    get sensitivity() {
        return Math.max(0.4, Number(this.props.sensitivity ?? 1.65));
    }

    get glideMs() {
        return Math.max(100, Number(this.props.glide ?? 0.4) * 1000);
    }

    get smoothingMs() {
        return Math.max(24, Number(this.props.smoothing ?? 100));
    }

    get clampedValue() {
        const raw = Number(this.props.value ?? 0);
        return Number.isFinite(raw) ? clamp(raw, 0, 100) : 0;
    }

    get displayedValue() {
        if (this.state.hovering && this.state.hoverValue !== null && this.props.scrubReadout) {
            return Math.round(this.state.hoverValue);
        }
        return Math.round(this.clampedValue);
    }

    get readoutText() {
        const suffix = this.props.readoutSuffix !== undefined ? String(this.props.readoutSuffix) : "%";
        return `${this.displayedValue}${suffix}`;
    }

    get filledCount() {
        const val = this.clampedValue;
        if (val <= 0) {
            return 0;
        }
        return Math.max(1, Math.min(this.barCount, Math.round((val / 100) * this.barCount)));
    }

    get bars() {
        const count = this.barCount;
        const filled = this.filledCount;
        const frontierIdx = filled > 0 ? filled - 1 : -1;
        const arr = [];
        for (let i = 0; i < count; i++) {
            arr.push({
                index: i,
                isFilled: i < filled,
                isFrontier: i === frontierIdx,
            });
        }
        return arr;
    }

    get containerStyle() {
        return `--wake-peak-h:${this.peakHeight}px;--wake-rest-h:${this.restHeight}px;`;
    }

    get rootClassName() {
        return [
            "rb-wake-slider",
            this.props.active ? "is-active" : "",
            this.state.hovering ? "is-hovering" : "",
            this.isReducedMotion ? "is-reduced" : "",
            this.props.className || "",
        ]
            .filter(Boolean)
            .join(" ");
    }

    _initBars() {
        const n = this.barCount;
        if (this._barHeights.length !== n) {
            this._barHeights = new Array(n).fill(this.restHeight);
        }
    }

    _getFrontierPos() {
        const n = this.barCount;
        const pct = this.clampedValue / 100;
        return clamp(pct * (n - 1), 0, n - 1);
    }

    _needsAnimationLoop() {
        if (this.isReducedMotion) {
            return false;
        }
        return Boolean(this.state.hovering || this.props.active || this._wakeStrength > 0.02);
    }

    _computeBarTargetHeight(index, focusPos, strength, velSign) {
        const rest = this.restHeight;
        const peak = this.peakHeight;
        if (strength <= 0.005) {
            return rest;
        }
        const delta = index - focusPos;
        const skew = this.skew;
        const dir = velSign || 1;
        const isTrailing = delta * dir < 0;
        const reachScaled = this.reach * (isTrailing ? 1 + skew * 0.55 : Math.max(0.42, 1 - skew * 0.35));
        const normDist = Math.abs(delta) / Math.max(1, reachScaled);
        if (normDist >= 1) {
            return rest;
        }
        const bell = Math.pow(0.5 * (1 + Math.cos(Math.PI * normDist)), 1.3);
        const gain = clamp(bell * Math.min(1.22, this.sensitivity / 1.45) * strength, 0, 1);
        return rest + (peak - rest) * gain;
    }

    _applyBarHeightsImmediate() {
        const track = this.trackRef.el;
        if (!track) {
            return;
        }
        const barEls = track.querySelectorAll(".rb-wake-slider__bar");
        const frontier = this._getFrontierPos();
        const staticStrength = this.clampedValue > 0 ? (this.props.active ? 0.58 : 0.24) : 0;
        for (let i = 0; i < barEls.length; i++) {
            const h = this._computeBarTargetHeight(i, frontier, staticStrength, 1);
            this._barHeights[i] = h;
            barEls[i].style.height = `${h.toFixed(1)}px`;
        }
    }

    _startLoop() {
        if (this._rafId || typeof window === "undefined") {
            return;
        }
        this._lastFrameTs = performance.now();
        this._rafId = window.requestAnimationFrame(this._tick);
    }

    _stopLoop() {
        if (this._rafId && typeof window !== "undefined") {
            window.cancelAnimationFrame(this._rafId);
            this._rafId = 0;
        }
    }

    _tick = (now) => {
        this._rafId = 0;
        const track = this.trackRef.el;
        if (!track) {
            return;
        }
        const dtMs = clamp(now - (this._lastFrameTs || now), 4, 64);
        this._lastFrameTs = now;
        const tSec = (now - this._startTs) / 1000;

        const barEls = track.querySelectorAll(".rb-wake-slider__bar");
        const n = barEls.length;
        if (!n) {
            return;
        }
        this._initBars();

        const smoothAlpha = 1 - Math.exp(-dtMs / this.smoothingMs);
        const glideAlpha = 1 - Math.exp(-dtMs / this.glideMs);

        let targetStrength = 0;
        if (this.state.hovering) {
            targetStrength = 1.0;
            const prev = this._focusPos;
            this._focusPos += (this._targetFocusPos - this._focusPos) * smoothAlpha;
            const stepVel = this._focusPos - prev;
            this._focusVel = this._focusVel * 0.78 + stepVel * 0.22;
        } else if (this.props.active) {
            const frontier = this._getFrontierPos();
            const drift = Math.sin(tSec * 1.85) * Math.min(2.1, this.reach * 0.3);
            const liveTarget = clamp(frontier + drift, 0, n - 1);
            const prev = this._focusPos;
            this._focusPos += (liveTarget - this._focusPos) * glideAlpha;
            this._focusVel = this._focusPos - prev;
            targetStrength = 0.56 + 0.14 * Math.sin(tSec * 2.5);
        } else {
            const frontier = this._getFrontierPos();
            this._focusPos += (frontier - this._focusPos) * glideAlpha;
            this._focusVel *= 0.85;
            targetStrength = this.clampedValue > 0 ? 0.24 : 0;
        }

        const strengthAlpha = this.state.hovering ? smoothAlpha : glideAlpha;
        this._wakeStrength += (targetStrength - this._wakeStrength) * strengthAlpha;

        const velSign = Math.abs(this._focusVel) > 0.015 ? Math.sign(this._focusVel) : 1;
        let maxDelta = 0;
        for (let i = 0; i < n; i++) {
            const targetH = this._computeBarTargetHeight(i, this._focusPos, this._wakeStrength, velSign);
            const curH = this._barHeights[i] ?? this.restHeight;
            const nextH = curH + (targetH - curH) * smoothAlpha;
            maxDelta = Math.max(maxDelta, Math.abs(nextH - targetH));
            this._barHeights[i] = nextH;
            barEls[i].style.height = `${nextH.toFixed(1)}px`;
        }

        const keepRunning =
            !this.isReducedMotion &&
            (this.state.hovering ||
                this.props.active ||
                maxDelta > 0.08 ||
                Math.abs(this._wakeStrength - targetStrength) > 0.008);

        if (keepRunning) {
            this._rafId = window.requestAnimationFrame(this._tick);
        }
    };

    _updatePointer(ev) {
        if (this.props.interactive === false) {
            return;
        }
        const track = this.trackRef.el;
        if (!track) {
            return;
        }
        const rect = track.getBoundingClientRect();
        if (!rect || rect.width <= 0) {
            return;
        }
        const norm = clamp((ev.clientX - rect.left) / rect.width, 0, 1);
        this._targetFocusPos = norm * (this.barCount - 1);
        this.state.hoverValue = norm * 100;
        if (!this.state.hovering) {
            this._focusPos = this._targetFocusPos;
            this.state.hovering = true;
        }
        if (!this.isReducedMotion) {
            this._startLoop();
        }
        if (this._isPointerDown && typeof this.props.onScrub === "function") {
            this.props.onScrub(Math.round(norm * 100));
        }
    }

    onPointerEnter(ev) {
        this._updatePointer(ev);
    }

    onPointerMove(ev) {
        this._updatePointer(ev);
    }

    onPointerDown(ev) {
        if (this.props.interactive === false) {
            return;
        }
        this._isPointerDown = true;
        this._updatePointer(ev);
    }

    onPointerUp() {
        this._isPointerDown = false;
    }

    onPointerLeave() {
        this._isPointerDown = false;
        this.state.hovering = false;
        this.state.hoverValue = null;
        if (!this.isReducedMotion) {
            this._startLoop();
        }
    }
}

WakeSlider.template = "alter3d_workspace_ui.WakeSlider";
WakeSlider.props = {
    value: {type: Number, optional: true},
    barCount: {type: Number, optional: true},
    restHeight: {type: Number, optional: true},
    peakHeight: {type: Number, optional: true},
    reach: {type: Number, optional: true},
    skew: {type: Number, optional: true},
    sensitivity: {type: Number, optional: true},
    glide: {type: Number, optional: true},
    smoothing: {type: Number, optional: true},
    active: {type: Boolean, optional: true},
    interactive: {type: Boolean, optional: true},
    showReadout: {type: Boolean, optional: true},
    scrubReadout: {type: Boolean, optional: true},
    readoutSuffix: {type: String, optional: true},
    label: {type: String, optional: true},
    className: {type: String, optional: true},
    disableAnimations: {type: Boolean, optional: true},
    onScrub: {type: Function, optional: true},
};
