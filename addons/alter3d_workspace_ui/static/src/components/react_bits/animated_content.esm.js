/* License LGPL-3.0 or later; AnimatedContent adapted from React Bits (MIT, static/src/licenses/01-React-Bits-MIT.md). */

import {Component, onMounted, onPatched, onWillUnmount, onWillUpdateProps, useRef} from "@odoo/owl";

const EASE_MAP = {
    "expo.out": "cubic-bezier(0.16, 1, 0.3, 1)",
    "power3.out": "cubic-bezier(0.22, 1, 0.36, 1)",
    "power2.out": "cubic-bezier(0.25, 0.46, 0.45, 0.94)",
    "power3.in": "cubic-bezier(0.55, 0.055, 0.675, 0.19)",
    linear: "linear",
};

export class AnimatedContent extends Component {
    setup() {
        this.rootRef = useRef("root");
        this._observer = null;
        this._animations = [];
        this._played = false;
        this._lastReplayKey = this.props.replayKey;
        this._pendingReplay = false;

        onMounted(() => {
            this._initMotion();
        });

        onWillUpdateProps((nextProps) => {
            if (nextProps.replayKey !== undefined && nextProps.replayKey !== this._lastReplayKey) {
                this._lastReplayKey = nextProps.replayKey;
                this._pendingReplay = true;
            }
            if (nextProps.disableAnimations && !this.props.disableAnimations) {
                this._cancelAnimations();
                if (this.rootRef.el) {
                    this.rootRef.el.style.visibility = "visible";
                }
            }
        });

        onPatched(() => {
            if (this._pendingReplay) {
                this._pendingReplay = false;
                const el = this.rootRef.el;
                if (el) {
                    this._cancelAnimations();
                    this._played = false;
                    this._play(el);
                }
            }
        });

        onWillUnmount(() => {
            this._cleanup();
        });
    }

    _cancelAnimations() {
        for (const anim of this._animations) {
            anim.onfinish = null;
            anim.cancel();
        }
        this._animations = [];
    }

    _cleanup() {
        this._observer?.disconnect();
        this._observer = null;
        this._cancelAnimations();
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

    _play(el) {
        if (this._played && this.props.once !== false) {
            return;
        }
        this._played = true;

        const stagger = Math.max(0, Number(this.props.stagger ?? 0));
        const targets = stagger > 0 && el.children.length ? Array.from(el.children) : [el];

        el.style.visibility = "visible";
        if (this._isReduced() || typeof el.animate !== "function") {
            this.props.onComplete?.();
            return;
        }

        const distance = Number(this.props.distance ?? 100);
        const horizontal = this.props.direction === "horizontal";
        const sign = this.props.reverse ? -1 : 1;
        const durationMs = Math.max(1, Math.round(Number(this.props.duration ?? 0.8) * 1000));
        const baseDelayMs = Math.max(0, Math.round(Number(this.props.delay ?? 0) * 1000));
        const ease = EASE_MAP[this.props.ease || "expo.out"] || EASE_MAP["expo.out"];
        const animateOpacity = this.props.animateOpacity !== false;
        const initialOpacity = Number(this.props.initialOpacity ?? 0);
        const scale = Number(this.props.scale ?? 1);
        const blur = Math.max(0, Number(this.props.blur ?? 0));
        const rotate = Number(this.props.rotate ?? 0);
        const tilt = Number(this.props.tilt ?? 0);

        const buildTransform = (isStart) => {
            if (!isStart) {
                return "translate3d(0px, 0px, 0px) scale(1)";
            }
            const parts = [];
            if (tilt) {
                parts.push("perspective(900px)");
            }
            const dx = horizontal ? distance * sign : 0;
            const dy = horizontal ? 0 : distance * sign;
            parts.push(`translate3d(${dx}px, ${dy}px, 0px)`);
            if (scale !== 1) {
                parts.push(`scale(${scale})`);
            }
            if (rotate) {
                parts.push(`rotate(${rotate * sign}deg)`);
            }
            if (tilt) {
                parts.push(horizontal ? `rotateY(${-tilt * sign}deg)` : `rotateX(${tilt * sign}deg)`);
            }
            return parts.join(" ");
        };

        const fromFrame = {
            transform: buildTransform(true),
            opacity: animateOpacity ? initialOpacity : 1,
        };
        const toFrame = {
            transform: buildTransform(false),
            opacity: 1,
        };
        if (blur > 0) {
            fromFrame.filter = `blur(${blur}px)`;
            toFrame.filter = "blur(0px)";
        }

        this.props.onStart?.();
        let remaining = targets.length;
        targets.forEach((target, idx) => {
            const anim = target.animate([fromFrame, toFrame], {
                duration: durationMs,
                delay: baseDelayMs + Math.round(idx * stagger * 1000),
                easing: ease,
                fill: "backwards",
            });
            anim.onfinish = () => {
                remaining -= 1;
                if (remaining <= 0) {
                    this.props.onComplete?.();
                }
            };
            this._animations.push(anim);
        });
    }

    _initMotion() {
        const el = this.rootRef.el;
        if (!el) {
            return;
        }
        const trigger = this.props.trigger || "mount";
        if (trigger === "mount" || this._isReduced() || typeof IntersectionObserver === "undefined") {
            this._play(el);
            return;
        }
        el.style.visibility = "hidden";
        const threshold = Math.min(1, Math.max(0, Number(this.props.threshold ?? 0.1)));
        this._observer = new IntersectionObserver(
            (entries) => {
                if (entries.some((e) => e.isIntersecting)) {
                    this._play(el);
                    if (this.props.once !== false) {
                        this._observer?.disconnect();
                        this._observer = null;
                    }
                }
            },
            {threshold}
        );
        this._observer.observe(el);
    }
}

AnimatedContent.template = "alter3d_workspace_ui.AnimatedContent";
AnimatedContent.props = {
    distance: {type: Number, optional: true},
    direction: {type: String, optional: true},
    reverse: {type: Boolean, optional: true},
    duration: {type: Number, optional: true},
    replayKey: {type: Number, optional: true},
    ease: {type: String, optional: true},
    initialOpacity: {type: Number, optional: true},
    animateOpacity: {type: Boolean, optional: true},
    scale: {type: Number, optional: true},
    blur: {type: Number, optional: true},
    rotate: {type: Number, optional: true},
    tilt: {type: Number, optional: true},
    threshold: {type: Number, optional: true},
    delay: {type: Number, optional: true},
    stagger: {type: Number, optional: true},
    trigger: {type: String, optional: true},
    once: {type: Boolean, optional: true},
    disableAnimations: {type: Boolean, optional: true},
    onStart: {type: Function, optional: true},
    onComplete: {type: Function, optional: true},
    className: {type: String, optional: true},
    style: {type: String, optional: true},
    slots: {type: Object, optional: true},
};

export const AlterAnimatedContent = AnimatedContent;
