/* License LGPL-3.0 or later; SpotlightCard adapted from React Bits (MIT, static/src/licenses/01-React-Bits-MIT.md). */

import {Component, onWillUnmount, useRef} from "@odoo/owl";

export class SpotlightCard extends Component {
    setup() {
        this.rootRef = useRef("root");
        this._raf = 0;
        this._pending = null;

        onWillUnmount(() => {
            if (this._raf) {
                cancelAnimationFrame(this._raf);
                this._raf = 0;
            }
        });
    }

    _isReduced() {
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
            "alter-spotlight-card",
            this.props.interactive ? "is-interactive" : "",
            this.props.className || "",
        ]
            .filter(Boolean)
            .join(" ");
    }

    get rootStyle() {
        const parts = [];
        const radius = Number(this.props.spotlightRadius ?? 320);
        if (Number.isFinite(radius) && radius > 0) {
            parts.push(`--spot-radius:${radius}px`);
        }
        if (this.props.spotlightColor) {
            parts.push(`--spot-color:${this.props.spotlightColor}`);
        }
        if (this.props.style) {
            parts.push(this.props.style);
        }
        return parts.join(";");
    }

    _scheduleSpot(x, y, opacity) {
        this._pending = {x, y, opacity};
        if (this._raf) {
            return;
        }
        this._raf = requestAnimationFrame(() => {
            this._raf = 0;
            const el = this.rootRef.el;
            const next = this._pending;
            if (!el || !next) {
                return;
            }
            if (next.x !== null && next.y !== null) {
                el.style.setProperty("--spot-x", `${next.x.toFixed(1)}px`);
                el.style.setProperty("--spot-y", `${next.y.toFixed(1)}px`);
            }
            el.style.setProperty("--spot-opacity", String(next.opacity));
        });
    }

    onPointerMove(ev) {
        if (this._isReduced() || ev.pointerType === "touch") {
            return;
        }
        const el = this.rootRef.el;
        if (!el) {
            return;
        }
        const rect = el.getBoundingClientRect();
        this._scheduleSpot(ev.clientX - rect.left, ev.clientY - rect.top, 1);
    }

    onPointerEnter(ev) {
        if (this._isReduced() || ev.pointerType === "touch") {
            return;
        }
        const el = this.rootRef.el;
        if (!el) {
            return;
        }
        const rect = el.getBoundingClientRect();
        this._scheduleSpot(ev.clientX - rect.left, ev.clientY - rect.top, 1);
    }

    onPointerLeave() {
        this._scheduleSpot(null, null, 0);
    }

    onFocusIn() {
        if (this._isReduced()) {
            return;
        }
        const el = this.rootRef.el;
        if (!el) {
            return;
        }
        const rect = el.getBoundingClientRect();
        this._scheduleSpot(rect.width * 0.5, rect.height * 0.5, 0.72);
    }

    onFocusOut() {
        this._scheduleSpot(null, null, 0);
    }

    onCardClick(ev) {
        this.props.onClick?.(ev);
    }
}

SpotlightCard.template = "alter3d_workspace_ui.SpotlightCard";
SpotlightCard.props = {
    spotlightColor: {type: String, optional: true},
    spotlightRadius: {type: Number, optional: true},
    interactive: {type: Boolean, optional: true},
    disableAnimations: {type: Boolean, optional: true},
    className: {type: String, optional: true},
    style: {type: String, optional: true},
    onClick: {type: Function, optional: true},
    slots: {type: Object, optional: true},
};
