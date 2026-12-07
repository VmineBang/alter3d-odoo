/* License LGPL-3.0 or later; FuzzyText adapted from React Bits (MIT, static/src/licenses/01-React-Bits-MIT.md). */

import {Component, onMounted, onPatched, onWillUnmount, useRef} from "@odoo/owl";

export class FuzzyText extends Component {
    setup() {
        this.rootRef = useRef("root");
        this.canvasRef = useRef("canvas");
        this._raf = 0;
        this._hovering = false;
        this._mounted = false;
        this._offscreen = null;
        this._offWidth = 0;
        this._offHeight = 0;
        this._hMargin = 20;
        this._vMargin = 4;
        this._lastSig = "";

        this._mediaQuery =
            typeof window !== "undefined" && window.matchMedia
                ? window.matchMedia("(prefers-reduced-motion: reduce)")
                : null;
        this._reduced = Boolean(this._mediaQuery && this._mediaQuery.matches);
        this._onMediaChange = (ev) => {
            this._reduced = Boolean(ev.matches);
            this._rebuildAndStart();
        };

        onMounted(() => {
            this._mounted = true;
            if (this._mediaQuery?.addEventListener) {
                this._mediaQuery.addEventListener("change", this._onMediaChange);
            }
            this._rebuildAndStart();
            if (typeof document !== "undefined" && document.fonts?.ready) {
                document.fonts.ready.then(() => {
                    if (this._mounted) {
                        this._rebuildAndStart(true);
                    }
                });
            }
        });

        onPatched(() => {
            const sig = this._signature();
            if (sig !== this._lastSig) {
                this._rebuildAndStart(true);
            }
        });

        onWillUnmount(() => {
            this._mounted = false;
            this._stopLoop();
            if (this._mediaQuery?.removeEventListener) {
                this._mediaQuery.removeEventListener("change", this._onMediaChange);
            }
        });
    }

    get rootClass() {
        return ["alter-fuzzy-text", this.props.className || ""].filter(Boolean).join(" ");
    }

    get displayText() {
        return String(this.props.text ?? "");
    }

    _isReduced() {
        return (
            this._reduced ||
            Boolean(this.props.disableAnimations) ||
            (typeof document !== "undefined" && document.documentElement?.dataset?.alterMotion === "none")
        );
    }

    _resolvedFontSize() {
        const raw = this.props.fontSize;
        if (typeof raw === "number" && Number.isFinite(raw)) {
            return `${raw}px`;
        }
        if (typeof raw === "string" && raw.trim()) {
            return /^\d+(\.\d+)?$/.test(raw.trim()) ? `${raw.trim()}px` : raw.trim();
        }
        return "14px";
    }

    _signature() {
        return [
            this.displayText,
            this._resolvedFontSize(),
            this.props.fontWeight ?? 700,
            this.props.fontFamily ?? "",
            this.props.color ?? "",
            this.props.baseIntensity ?? 0.18,
            this.props.hoverIntensity ?? 0.5,
            this.props.fuzzRange ?? 14,
            this.props.direction ?? "horizontal",
            this._isReduced() ? "1" : "0",
        ].join("|");
    }

    _stopLoop() {
        if (this._raf) {
            cancelAnimationFrame(this._raf);
            this._raf = 0;
        }
    }

    _rebuildOffscreen() {
        const canvas = this.canvasRef.el;
        const root = this.rootRef.el;
        if (!canvas || !root) {
            return false;
        }
        const text = this.displayText;
        const fontWeight = String(this.props.fontWeight ?? 700);
        const fontSizeStr = this._resolvedFontSize();
        const fontFamily =
            this.props.fontFamily ||
            (typeof window !== "undefined" ? getComputedStyle(root).fontFamily : "") ||
            '"Geist", system-ui, sans-serif';
        const color =
            this.props.color ||
            (typeof window !== "undefined" ? getComputedStyle(root).color : "") ||
            "#f4f2f7";

        const off = this._offscreen || document.createElement("canvas");
        const offCtx = off.getContext("2d");
        if (!offCtx) {
            return false;
        }

        const fontSpec = `${fontWeight} ${fontSizeStr} ${fontFamily}`;
        offCtx.font = fontSpec;
        const metrics = offCtx.measureText(text || " ");
        const numericPx = parseFloat(fontSizeStr) || 14;
        const ascent = metrics.actualBoundingBoxAscent || numericPx * 0.82;
        const descent = metrics.actualBoundingBoxDescent || numericPx * 0.24;
        const textW = Math.ceil(metrics.width || numericPx);
        const textH = Math.ceil(ascent + descent);

        const fuzz = Math.max(4, Number(this.props.fuzzRange ?? 14));
        this._hMargin = Math.ceil(fuzz * 0.85) + 4;
        this._vMargin = 3;

        const offW = Math.max(12, textW + 10);
        const offH = Math.max(14, textH + 4);
        off.width = offW;
        off.height = offH;

        offCtx.clearRect(0, 0, offW, offH);
        offCtx.font = fontSpec;
        offCtx.fillStyle = color;
        offCtx.textBaseline = "alphabetic";
        offCtx.fillText(text, 5, Math.ceil(ascent) + 2);

        this._offscreen = off;
        this._offWidth = offW;
        this._offHeight = offH;

        const outW = offW + this._hMargin * 2;
        const outH = offH + this._vMargin * 2;
        canvas.width = outW;
        canvas.height = outH;
        canvas.style.width = `${outW}px`;
        canvas.style.height = `${outH}px`;
        return true;
    }

    _drawFrame() {
        const canvas = this.canvasRef.el;
        const off = this._offscreen;
        if (!canvas || !off) {
            return;
        }
        const ctx = canvas.getContext("2d");
        if (!ctx) {
            return;
        }
        const outW = canvas.width;
        const outH = canvas.height;
        ctx.clearRect(0, 0, outW, outH);

        if (this._isReduced()) {
            ctx.drawImage(off, this._hMargin, this._vMargin);
            return;
        }

        const base = Number(this.props.baseIntensity ?? 0.18);
        const hover = Number(this.props.hoverIntensity ?? 0.5);
        const intensity = this._hovering && this.props.enableHover !== false ? hover : base;
        const fuzzRange = Math.max(2, Number(this.props.fuzzRange ?? 14));
        const dir = this.props.direction || "horizontal";

        if (dir === "vertical") {
            for (let col = 0; col < this._offWidth; col++) {
                const dy = Math.floor(intensity * (Math.random() - 0.5) * fuzzRange);
                ctx.drawImage(
                    off,
                    col,
                    0,
                    1,
                    this._offHeight,
                    this._hMargin + col,
                    this._vMargin + dy,
                    1,
                    this._offHeight
                );
            }
        } else {
            for (let row = 0; row < this._offHeight; row++) {
                const dx = Math.floor(intensity * (Math.random() - 0.5) * fuzzRange);
                const dy =
                    dir === "both" ? Math.floor(intensity * (Math.random() - 0.5) * (fuzzRange * 0.35)) : 0;
                ctx.drawImage(
                    off,
                    0,
                    row,
                    this._offWidth,
                    1,
                    this._hMargin + dx,
                    this._vMargin + row + dy,
                    this._offWidth,
                    1
                );
            }
        }
    }

    _rebuildAndStart(force = false) {
        const sig = this._signature();
        if (!force && sig === this._lastSig && this._offscreen) {
            return;
        }
        this._lastSig = sig;
        this._stopLoop();
        if (!this._rebuildOffscreen()) {
            return;
        }
        this._drawFrame();
        if (this._isReduced()) {
            return;
        }
        const tick = () => {
            this._raf = 0;
            if (!this._mounted || this._isReduced()) {
                return;
            }
            this._drawFrame();
            this._raf = requestAnimationFrame(tick);
        };
        this._raf = requestAnimationFrame(tick);
    }

    onPointerEnter() {
        if (this.props.enableHover !== false) {
            this._hovering = true;
        }
    }

    onPointerLeave() {
        this._hovering = false;
    }
}

FuzzyText.template = "alter3d_workspace_ui.FuzzyText";
FuzzyText.props = {
    text: {type: String},
    fontSize: {type: [Number, String], optional: true},
    fontWeight: {type: [Number, String], optional: true},
    fontFamily: {type: String, optional: true},
    color: {type: String, optional: true},
    baseIntensity: {type: Number, optional: true},
    hoverIntensity: {type: Number, optional: true},
    fuzzRange: {type: Number, optional: true},
    enableHover: {type: Boolean, optional: true},
    direction: {type: String, optional: true},
    disableAnimations: {type: Boolean, optional: true},
    className: {type: String, optional: true},
};
