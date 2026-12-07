/* License LGPL-3.0 or later; SwipeRow interactive gesture row adapted from React Bits patterns (MIT, static/src/licenses/01-React-Bits-MIT.md). */

import {Component, useRef, useState} from "@odoo/owl";

const clamp = (val, min, max) => Math.min(max, Math.max(min, val));

export class SwipeRow extends Component {
    setup() {
        this.trackRef = useRef("track");
        this.actionsRef = useRef("actions");
        this.state = useState({
            offsetX: 0,
            isDragging: false,
            isOpen: false,
        });

        this._drag = null;
        this._suppressClickUntil = 0;
    }

    get actionsList() {
        return Array.isArray(this.props.actions) ? this.props.actions : [];
    }

    get hasActions() {
        return this.actionsList.length > 0 && !this.props.disabled;
    }

    get maxRevealPx() {
        const el = this.actionsRef.el;
        if (el && el.offsetWidth > 0) {
            return el.offsetWidth;
        }
        return Math.max(84, this.actionsList.length * 76);
    }

    get thresholdPx() {
        const t = Number(this.props.threshold ?? 48);
        return Number.isFinite(t) && t > 8 ? t : 48;
    }

    get isReducedMotion() {
        const media =
            typeof window !== "undefined" && window.matchMedia
                ? window.matchMedia("(prefers-reduced-motion: reduce)").matches
                : false;
        return (
            media ||
            Boolean(this.props.disableAnimations) ||
            (typeof document !== "undefined" && document.documentElement?.dataset?.alterMotion === "none")
        );
    }

    get rootClass() {
        return [
            "alter-swipe-row",
            this.state.isDragging ? "is-dragging" : "",
            this.state.isOpen ? "is-open" : "",
            this.props.disabled ? "is-disabled" : "",
            this.props.className || "",
        ]
            .filter(Boolean)
            .join(" ");
    }

    get trackStyle() {
        return `transform:translate3d(${this.state.offsetX.toFixed(1)}px, 0, 0);`;
    }

    actionClass(act) {
        const tone = act?.tone || "neutral";
        return ["alter-swipe-row__action", `alter-swipe-row__action--${tone}`].join(" ");
    }

    close() {
        this.state.isOpen = false;
        this.state.offsetX = 0;
    }

    open() {
        if (!this.hasActions) {
            return;
        }
        this.state.isOpen = true;
        this.state.offsetX = -this.maxRevealPx;
    }

    onPointerDown(ev) {
        if (!this.hasActions || ev.button > 0) {
            return;
        }
        if (ev.target instanceof Element && ev.target.closest(".alter-swipe-row__actions, button[data-swipe-ignore]")) {
            return;
        }
        this._drag = {
            pointerId: ev.pointerId,
            startX: ev.clientX,
            startY: ev.clientY,
            baseX: this.state.isOpen ? -this.maxRevealPx : 0,
            lockedHorizontal: false,
            aborted: false,
        };
    }

    onPointerMove(ev) {
        const d = this._drag;
        if (!d || d.aborted || ev.pointerId !== d.pointerId) {
            return;
        }
        const dx = ev.clientX - d.startX;
        const dy = ev.clientY - d.startY;
        if (!d.lockedHorizontal) {
            if (Math.abs(dy) > 10 && Math.abs(dy) > Math.abs(dx)) {
                d.aborted = true;
                return;
            }
            if (Math.abs(dx) < 6) {
                return;
            }
            d.lockedHorizontal = true;
            this.state.isDragging = true;
            try {
                ev.currentTarget?.setPointerCapture?.(ev.pointerId);
            } catch {
                // Ignore if pointer capture is unavailable
            }
        }
        const maxW = this.maxRevealPx;
        const nextX = clamp(d.baseX + dx, -maxW - 14, 10);
        this.state.offsetX = nextX;
    }

    onPointerUp(ev) {
        const d = this._drag;
        if (!d || ev.pointerId !== d.pointerId) {
            return;
        }
        this._drag = null;
        this.state.isDragging = false;
        if (!d.lockedHorizontal) {
            return;
        }
        this._suppressClickUntil = Date.now() + 220;
        const maxW = this.maxRevealPx;
        const shouldOpen = this.state.offsetX <= -Math.min(this.thresholdPx, maxW * 0.55);
        if (shouldOpen) {
            this.open();
        } else {
            this.close();
        }
    }

    onPointerCancel() {
        if (!this._drag) {
            return;
        }
        this._drag = null;
        this.state.isDragging = false;
        if (this.state.isOpen) {
            this.open();
        } else {
            this.close();
        }
    }

    onTrackClick(ev) {
        if (Date.now() < this._suppressClickUntil) {
            ev.preventDefault();
            ev.stopPropagation();
            return;
        }
        if (this.state.isOpen) {
            this.close();
            return;
        }
        this.props.onRowClick?.(this.props.item, ev);
    }

    onKeyDown(ev) {
        if (!this.hasActions) {
            return;
        }
        if (ev.key === "ArrowLeft" && ev.shiftKey) {
            ev.preventDefault();
            this.open();
        } else if ((ev.key === "ArrowRight" && ev.shiftKey) || (ev.key === "Escape" && this.state.isOpen)) {
            ev.preventDefault();
            this.close();
        }
    }

    onActionClick(act, ev) {
        ev.stopPropagation();
        this.close();
        this.props.onAction?.(act, this.props.item, ev);
    }
}

SwipeRow.template = "alter3d_workspace_ui.SwipeRow";
SwipeRow.props = {
    actions: {type: Array, optional: true},
    onAction: {type: Function, optional: true},
    onRowClick: {type: Function, optional: true},
    item: {type: [Object, String, Number], optional: true},
    threshold: {type: Number, optional: true},
    disabled: {type: Boolean, optional: true},
    disableAnimations: {type: Boolean, optional: true},
    className: {type: String, optional: true},
    slots: {type: Object, optional: true},
};
