/* License LGPL-3.0 or later; LatticeLoader adapted from React Bits (MIT, static/src/licenses/01-React-Bits-MIT.md). */

import {Component, onMounted, onPatched, onWillUnmount, useRef, useState} from "@odoo/owl";

const ORBIT_3 = {cells: [0, 1, 2, 7, null, 3, 6, 5, 4], loop: 8, scale: 1.2};
const MARKS_3 = {done: [2, 3, 5, 7], error: [0, 2, 4, 6, 8]};

const fmtDs = (ds) =>
    ds < 600
        ? `${(ds / 10).toFixed(1)}s`
        : `${Math.floor(ds / 600)}m ${((ds % 600) / 10).toFixed(1)}s`;

export class LatticeLoader extends Component {
    setup() {
        this.timerRef = useRef("timer");
        this._interval = 0;
        this._ds = 0;
        this._startedAt = 0;
        this._prevStatus = this.props.status || "working";
        this.state = useState({timerText: "0.0s"});

        onMounted(() => {
            this._syncTimer(true);
        });

        onPatched(() => {
            const cur = this.props.status || "working";
            if (cur !== this._prevStatus) {
                this._prevStatus = cur;
                this._syncTimer(false);
            }
        });

        onWillUnmount(() => {
            window.clearInterval(this._interval);
            this._interval = 0;
        });
    }

    get statusVal() {
        return this.props.status || "working";
    }

    get markKey() {
        return this.statusVal === "error" ? "error" : "done";
    }

    get cellItems() {
        const step = Number(this.props.step ?? 90) * ORBIT_3.scale;
        const activeMark = MARKS_3[this.markKey] || MARKS_3.done;
        return ORBIT_3.cells.map((unit, idx) => ({
            key: `c_${idx}`,
            isHole: unit === null,
            delayStyle:
                unit === null || this.props.disableAnimations
                    ? ""
                    : `animation-delay:${Math.round(unit * step)}ms`,
            isMarkOn: activeMark.includes(idx),
        }));
    }

    get rootClass() {
        return `lattice-loader ${this.props.className || ""}`.trim();
    }

    get rootStyle() {
        const step = Number(this.props.step ?? 90) * ORBIT_3.scale;
        const cycle = Math.round(ORBIT_3.loop * step);
        const markColor =
            this.statusVal === "error"
                ? this.props.errorColor || "#ef4444"
                : this.props.doneColor || "#22c55e";
        return [
            "--ll-n:3",
            `--ll-cell:${Number(this.props.cellSize ?? 4)}px`,
            `--ll-gap:${Number(this.props.gap ?? 2)}px`,
            `--ll-font:${Number(this.props.fontSize ?? 13)}px`,
            `--ll-color:${this.props.color || "currentColor"}`,
            `--ll-mark:${markColor}`,
            `--ll-idle:${Number(this.props.idleOpacity ?? 0.18)}`,
            `--ll-cycle:${cycle}ms`,
        ].join(";");
    }

    get announceText() {
        if (this.statusVal === "working") {
            return `${this.props.label || "Syncing"}, in progress`;
        }
        const lbl =
            this.statusVal === "error"
                ? this.props.errorLabel || "Sync failed"
                : this.props.doneLabel || "Synced";
        return this.props.showTimer !== false ? `${lbl} ${this.state.timerText}` : lbl;
    }

    _syncTimer(isInitial) {
        window.clearInterval(this._interval);
        this._interval = 0;
        if (this.statusVal !== "working") {
            if (isInitial) {
                this.state.timerText = fmtDs(this._ds);
            }
            return;
        }
        this._startedAt = performance.now();
        this._ds = 0;
        this.state.timerText = "0.0s";
        this._interval = window.setInterval(() => {
            this._ds = Math.floor((performance.now() - this._startedAt) / 100);
            const nextTxt = fmtDs(this._ds);
            if (this.timerRef.el) {
                this.timerRef.el.textContent = nextTxt;
            } else {
                this.state.timerText = nextTxt;
            }
        }, 100);
    }
}

LatticeLoader.template = "alter3d_workspace_ui.LatticeLoader";
LatticeLoader.props = {
    label: {type: String, optional: true},
    doneLabel: {type: String, optional: true},
    errorLabel: {type: String, optional: true},
    status: {type: String, optional: true},
    shape: {type: String, optional: true},
    color: {type: String, optional: true},
    doneColor: {type: String, optional: true},
    errorColor: {type: String, optional: true},
    cellSize: {type: Number, optional: true},
    gap: {type: Number, optional: true},
    fontSize: {type: Number, optional: true},
    step: {type: Number, optional: true},
    idleOpacity: {type: Number, optional: true},
    showTimer: {type: Boolean, optional: true},
    disableAnimations: {type: Boolean, optional: true},
    className: {type: String, optional: true},
};
