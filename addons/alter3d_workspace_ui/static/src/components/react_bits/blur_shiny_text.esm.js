/* License LGPL-3.0 or later; BlurShinyText adapted from React Bits BlurText & ShinyText (MIT, static/src/licenses/01-React-Bits-MIT.md). */

import {Component, onMounted, onPatched, onWillUnmount, onWillUpdateProps, useRef} from "@odoo/owl";

export class BlurShinyText extends Component {
    setup() {
        this.rootRef = useRef("root");
        this._animations = [];
        this._mounted = false;
        this._needsReplay = true;
        this._lastSig = this._signature(this.props);

        this._mediaQuery =
            typeof window !== "undefined" && window.matchMedia
                ? window.matchMedia("(prefers-reduced-motion: reduce)")
                : null;
        this._reduced = Boolean(this._mediaQuery && this._mediaQuery.matches);
        this._onMediaChange = (ev) => {
            this._reduced = Boolean(ev.matches);
            if (this._isReduced()) {
                this._cancelAnimations();
            }
        };

        onMounted(() => {
            this._mounted = true;
            if (this._mediaQuery?.addEventListener) {
                this._mediaQuery.addEventListener("change", this._onMediaChange);
            }
            this._playEntrance();
        });

        onWillUpdateProps((nextProps) => {
            const sig = this._signature(nextProps);
            if (sig !== this._lastSig) {
                this._lastSig = sig;
                this._needsReplay = true;
            }
        });

        onPatched(() => {
            if (this._needsReplay) {
                this._needsReplay = false;
                this._playEntrance();
            }
        });

        onWillUnmount(() => {
            this._mounted = false;
            this._cancelAnimations();
            if (this._mediaQuery?.removeEventListener) {
                this._mediaQuery.removeEventListener("change", this._onMediaChange);
            }
        });
    }

    _signature(props) {
        return `${props.text ?? ""}|${props.replayKey ?? ""}|${props.animateBy ?? "words"}`;
    }

    _isReduced() {
        return (
            this._reduced ||
            Boolean(this.props.disableAnimations) ||
            (typeof document !== "undefined" && document.documentElement?.dataset?.alterMotion === "none")
        );
    }

    _cancelAnimations() {
        for (const anim of this._animations) {
            anim.onfinish = null;
            anim.cancel();
        }
        this._animations = [];
    }

    get resolvedTag() {
        const t = String(this.props.tag || "span").toLowerCase();
        if (t === "h1" || t === "h2" || t === "h3" || t === "p" || t === "div") {
            return t;
        }
        return "span";
    }

    get rootClass() {
        return [
            "alter-blur-shiny",
            this._isReduced() ? "is-static" : "is-animated",
            this.props.className || "",
        ]
            .filter(Boolean)
            .join(" ");
    }

    get rootStyle() {
        const speed = Number(this.props.speed ?? 3.2);
        const dur = Number.isFinite(speed) && speed > 0.4 ? speed : 3.2;
        return `--bs-shine-speed:${dur}s;`;
    }

    get segments() {
        const raw = String(this.props.text ?? "");
        if (!raw) {
            return [];
        }
        if (this.props.animateBy === "letters") {
            return Array.from(raw).map((ch, idx) => ({
                key: `c-${idx}-${ch}`,
                text: ch === " " ? "\u00a0" : ch,
                hasSpace: false,
            }));
        }
        const words = raw.split(/\s+/).filter(Boolean);
        return words.map((word, idx) => ({
            key: `w-${idx}-${word}`,
            text: word,
            hasSpace: idx < words.length - 1,
        }));
    }

    _playEntrance() {
        this._needsReplay = false;
        this._cancelAnimations();
        const root = this.rootRef.el;
        if (!root || this._isReduced()) {
            return;
        }
        const els = Array.from(root.querySelectorAll(".alter-blur-shiny__seg"));
        const stagger = Math.max(0, Number(this.props.delay ?? 75));
        els.forEach((node, idx) => {
            if (typeof node.animate !== "function") {
                return;
            }
            const anim = node.animate(
                [
                    {opacity: 0, filter: "blur(10px)", transform: "translate3d(0, 10px, 0)"},
                    {opacity: 0.72, filter: "blur(3px)", transform: "translate3d(0, -2px, 0)", offset: 0.65},
                    {opacity: 1, filter: "blur(0px)", transform: "translate3d(0, 0, 0)"},
                ],
                {
                    duration: 460,
                    delay: Math.min(idx * stagger, 520),
                    easing: "cubic-bezier(0.22, 1, 0.36, 1)",
                    fill: "backwards",
                }
            );
            this._animations.push(anim);
        });
    }
}

BlurShinyText.template = "alter3d_workspace_ui.BlurShinyText";
BlurShinyText.props = {
    text: {type: String},
    tag: {type: String, optional: true},
    replayKey: {type: [String, Number], optional: true},
    animateBy: {type: String, optional: true},
    delay: {type: Number, optional: true},
    speed: {type: Number, optional: true},
    disableAnimations: {type: Boolean, optional: true},
    className: {type: String, optional: true},
};
