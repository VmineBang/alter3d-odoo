/* License LGPL-3.0 or later; FuseButton delayed-confirmation pill CTA with Undo cancel window. */

import {Component, onWillUnmount, useState} from "@odoo/owl";

export class FuseButton extends Component {
    setup() {
        this.state = useState({
            phase: "idle", // 'idle' | 'burning' | 'running' | 'done'
            progress: 0,
            remainingMs: 0,
        });

        this._raf = 0;
        this._resetTimer = 0;
        this._startedAt = 0;

        onWillUnmount(() => {
            this._clearTimers();
        });
    }

    get durationMs() {
        const d = Number(this.props.duration ?? 2600);
        return Number.isFinite(d) && d >= 400 ? d : 2600;
    }

    get rootClass() {
        const tone = this.props.tone || "primary";
        return [
            "alter-fuse-btn",
            `alter-fuse-btn--${tone}`,
            `is-${this.state.phase}`,
            this.props.className || "",
        ]
            .filter(Boolean)
            .join(" ");
    }

    get displayLabel() {
        if (this.state.phase === "burning") {
            const sec = Math.max(1, Math.ceil(this.state.remainingMs / 1000));
            return `${this.props.undoLabel || "Undo"} (${sec}s)`;
        }
        if (this.state.phase === "running") {
            return "...";
        }
        if (this.state.phase === "done") {
            return this.props.doneLabel || "Done";
        }
        return this.props.label || "Confirm";
    }

    get fuseStyle() {
        const pct = Math.min(100, Math.max(0, this.state.progress * 100));
        return `width:${pct.toFixed(1)}%;`;
    }

    _clearTimers() {
        if (this._raf) {
            cancelAnimationFrame(this._raf);
            this._raf = 0;
        }
        if (this._resetTimer) {
            window.clearTimeout(this._resetTimer);
            this._resetTimer = 0;
        }
    }

    async _triggerConfirm() {
        this.state.phase = "running";
        this.state.progress = 1;
        try {
            await this.props.onConfirm?.();
            this.state.phase = "done";
            this._resetTimer = window.setTimeout(() => {
                this.state.phase = "idle";
                this.state.progress = 0;
                this.state.remainingMs = 0;
            }, 1400);
        } catch {
            this.state.phase = "idle";
            this.state.progress = 0;
            this.state.remainingMs = 0;
        }
    }

    onClick() {
        if (this.props.disabled || this.state.phase === "running") {
            return;
        }
        if (this.state.phase === "burning") {
            // Undo / cancel during fuse burn!
            this._clearTimers();
            this.state.phase = "idle";
            this.state.progress = 0;
            this.state.remainingMs = 0;
            this.props.onCancel?.();
            return;
        }
        if (this.state.phase === "done") {
            return;
        }

        const total = this.durationMs;
        this._clearTimers();
        this.state.phase = "burning";
        this.state.progress = 0;
        this.state.remainingMs = total;
        this._startedAt = performance.now();

        const tick = (now) => {
            if (this.state.phase !== "burning") {
                return;
            }
            const elapsed = now - this._startedAt;
            const ratio = Math.min(1, elapsed / total);
            this.state.progress = ratio;
            this.state.remainingMs = Math.max(0, total - elapsed);
            if (ratio >= 1) {
                this._raf = 0;
                this._triggerConfirm();
                return;
            }
            this._raf = requestAnimationFrame(tick);
        };
        this._raf = requestAnimationFrame(tick);
    }
}

FuseButton.template = "alter3d_workspace_ui.FuseButton";
FuseButton.props = {
    label: {type: String},
    undoLabel: {type: String, optional: true},
    doneLabel: {type: String, optional: true},
    duration: {type: Number, optional: true},
    tone: {type: String, optional: true},
    disabled: {type: Boolean, optional: true},
    disableAnimations: {type: Boolean, optional: true},
    onConfirm: {type: Function, optional: true},
    onCancel: {type: Function, optional: true},
    className: {type: String, optional: true},
};
