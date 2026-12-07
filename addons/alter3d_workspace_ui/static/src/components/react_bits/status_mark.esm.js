/* License LGPL-3.0 or later; StatusMark adapted from React Bits (MIT, static/src/licenses/01-React-Bits-MIT.md). */

import {Component, onMounted, onPatched, onWillUnmount, useRef} from "@odoo/owl";

const IDLE_DASH = 0.3;
const TEXT = {
    pending: "Pending",
    running: "In progress",
    done: "Completed",
    failed: "Failed",
    cancelled: "Cancelled",
};

const clamp01 = (v) => Math.min(1, Math.max(0, v));

export class StatusMark extends Component {
    setup() {
        this.ringRef = useRef("ring");
        this._raf = 0;
        this._lastNow = 0;
        this._mounted = false;

        const init = this._targetState();
        this._mode = init.solid ? 1 : 0;
        this._arc = init.targetArc;
        this._travel = 0;

        this._mediaQuery =
            typeof window !== "undefined" && window.matchMedia
                ? window.matchMedia("(prefers-reduced-motion: reduce)")
                : null;
        this._reduced = Boolean(this._mediaQuery && this._mediaQuery.matches);
        this._onMediaChange = (ev) => {
            this._reduced = Boolean(ev.matches);
            this._syncAnimation();
        };

        onMounted(() => {
            this._mounted = true;
            if (this._mediaQuery && this._mediaQuery.addEventListener) {
                this._mediaQuery.addEventListener("change", this._onMediaChange);
            }
            this._writeAttrs();
            this._syncAnimation();
        });

        onPatched(() => {
            this._syncAnimation();
        });

        onWillUnmount(() => {
            this._mounted = false;
            cancelAnimationFrame(this._raf);
            this._raf = 0;
            if (this._mediaQuery && this._mediaQuery.removeEventListener) {
                this._mediaQuery.removeEventListener("change", this._onMediaChange);
            }
        });
    }

    _isReduced() {
        return this._reduced || Boolean(this.props.disableAnimations);
    }

    get statusVal() {
        return this.props.status || "pending";
    }

    get strokeWidthVal() {
        return Number(this.props.strokeWidth ?? 2);
    }

    get sizeVal() {
        return Number(this.props.size ?? 20);
    }

    get radiusVal() {
        return 10 - this.strokeWidthVal / 2;
    }

    get circumference() {
        return 2 * Math.PI * this.radiusVal;
    }

    get dashPitch() {
        return this.circumference / Math.max(1, Number(this.props.dashes ?? 8));
    }

    get isDeterminate() {
        return (
            this.statusVal === "running" &&
            this.props.progress !== null &&
            this.props.progress !== undefined &&
            Number.isFinite(Number(this.props.progress))
        );
    }

    get isIndeterminate() {
        return this.statusVal === "running" && !this.isDeterminate;
    }

    get hasLabel() {
        return this.props.label !== undefined && this.props.label !== null && this.props.label !== "";
    }

    get spokenLabel() {
        const base = TEXT[this.statusVal] || "Pending";
        if (this.isDeterminate) {
            return `${base}, ${Math.round(clamp01(Number(this.props.progress)) * 100)}%`;
        }
        return base;
    }

    get rootClass() {
        return `status-mark ${this.props.className || ""}`.trim();
    }

    get rootStyle() {
        const fontSize = Number(this.props.fontSize ?? 14);
        const drawDuration = Number(this.props.drawDuration ?? 240);
        const strikeDelay = Number(this.props.strikeDelay ?? 60);
        return [
            `--sm-size:${this.sizeVal}px`,
            `--sm-stroke:${this.strokeWidthVal}`,
            `--sm-color:${this.props.color || "currentColor"}`,
            `--sm-done:${this.props.doneColor || "#22c55e"}`,
            `--sm-error:${this.props.errorColor || "#ef4444"}`,
            `--sm-fill:${Number(this.props.fillOpacity ?? 0.06)}`,
            `--sm-font:${fontSize}px`,
            `--sm-draw:${drawDuration}ms`,
            `--sm-strike-delay:${120 + strikeDelay}ms`,
        ].join(";");
    }

    _targetState() {
        const st = this.statusVal;
        const solid = st === "running" || st === "done" || st === "failed";
        const arcLength = Number(this.props.arcLength ?? 0.68);
        const targetArc = this.isIndeterminate
            ? arcLength
            : this.isDeterminate
              ? clamp01(Number(this.props.progress))
              : 1;
        return {solid, targetMode: solid ? 1 : 0, targetArc, indeterminate: this.isIndeterminate};
    }

    _writeAttrs() {
        const ring = this.ringRef.el;
        if (!ring) {
            return;
        }
        const C = this.circumference;
        const P = this.dashPitch;
        const m = this._mode;
        const a = this._arc;
        const dash = IDLE_DASH * P + (a * C - IDLE_DASH * P) * m;
        const gap = (1 - IDLE_DASH) * P + ((1 - a) * C - (1 - IDLE_DASH) * P) * m;
        ring.setAttribute("stroke-dasharray", `${Math.max(0, dash).toFixed(3)} ${Math.max(0, gap).toFixed(3)}`);
        ring.setAttribute("stroke-dashoffset", this._travel.toFixed(3));
    }

    _syncAnimation() {
        cancelAnimationFrame(this._raf);
        this._raf = 0;
        const target = this._targetState();
        if (this._isReduced()) {
            this._mode = target.targetMode;
            this._arc = target.targetArc;
            this._travel = 0;
            this._writeAttrs();
            return;
        }
        if (this._mode === 0 && target.targetMode === 1) {
            this._arc = target.targetArc;
        }
        this._lastNow = performance.now();
        this._raf = requestAnimationFrame(this._tick.bind(this));
    }

    _tick(now) {
        this._raf = 0;
        if (!this._mounted) {
            return;
        }
        const dt = Math.min(0.05, Math.max(0.004, (now - this._lastNow) / 1000));
        this._lastNow = now;
        const target = this._targetState();
        const k = 1 - Math.exp(-dt / 0.11);
        this._mode += (target.targetMode - this._mode) * k;
        this._arc += (target.targetArc - this._arc) * k;

        let busy = false;
        if (Math.abs(target.targetMode - this._mode) < 0.002) {
            this._mode = target.targetMode;
        } else {
            busy = true;
        }
        if (Math.abs(target.targetArc - this._arc) < 0.002) {
            this._arc = target.targetArc;
        } else {
            busy = true;
        }

        if (target.indeterminate) {
            const spinSec = Math.max(0.3, Number(this.props.spinDuration ?? 1100) / 1000);
            const C = this.circumference;
            this._travel = (this._travel - (C * dt) / spinSec) % C;
            busy = true;
        } else if (Math.abs(this._travel) > 0.05) {
            this._travel += (0 - this._travel) * k;
            if (Math.abs(this._travel) <= 0.05) {
                this._travel = 0;
            } else {
                busy = true;
            }
        }

        this._writeAttrs();
        if (busy && this._mounted && !this._isReduced()) {
            this._raf = requestAnimationFrame(this._tick.bind(this));
        }
    }
}

StatusMark.template = "alter3d_workspace_ui.StatusMark";
StatusMark.props = {
    status: {type: String, optional: true},
    progress: {type: [Number, Boolean, {value: null}], optional: true},
    label: {type: String, optional: true},
    color: {type: String, optional: true},
    doneColor: {type: String, optional: true},
    errorColor: {type: String, optional: true},
    size: {type: Number, optional: true},
    strokeWidth: {type: Number, optional: true},
    dashes: {type: Number, optional: true},
    fontSize: {type: Number, optional: true},
    spinDuration: {type: Number, optional: true},
    arcLength: {type: Number, optional: true},
    drawDuration: {type: Number, optional: true},
    fillOpacity: {type: Number, optional: true},
    strike: {type: Boolean, optional: true},
    strikeDelay: {type: Number, optional: true},
    disableAnimations: {type: Boolean, optional: true},
    className: {type: String, optional: true},
};
