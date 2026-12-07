/* License LGPL-3.0 or later; ClickSpark canvas effect adapted from React Bits (MIT, static/src/licenses/01-React-Bits-MIT.md). */

import {Component, onMounted, onWillUnmount, useRef} from "@odoo/owl";

const EASINGS = {
    linear: (t) => t,
    "ease-in": (t) => t * t,
    "ease-out": (t) => 1 - Math.pow(1 - t, 3),
    "ease-in-out": (t) => (t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2),
    spring: (t) => 1 + 2.4 * Math.pow(t - 1, 3) + 1.4 * Math.pow(t - 1, 2),
};

const SHAPES = ["line", "streak", "dot", "star"];
const MAX_BURSTS = 32;
const GRAVITY = 500;
const REDUCED_MS = 320;

const clamp = (value, min, max) => Math.min(max, Math.max(min, value));
const smoothstep = (a, b, x) => {
    const t = clamp((x - a) / (b - a), 0, 1);
    return t * t * (3 - 2 * t);
};

const toColors = (value) => {
    const list = (Array.isArray(value) ? value : [value]).filter(Boolean);
    return list.length ? list : ["#ffffff"];
};

const starPath = (ctx, x, y, radius, rotation) => {
    const pinch = radius * 0.16;
    ctx.beginPath();
    ctx.moveTo(x + Math.cos(rotation) * radius, y + Math.sin(rotation) * radius);
    for (let i = 1; i <= 4; i++) {
        const a = rotation + (i * Math.PI) / 2;
        const mid = a - Math.PI / 4;
        ctx.quadraticCurveTo(
            x + Math.cos(mid) * pinch,
            y + Math.sin(mid) * pinch,
            x + Math.cos(a) * radius,
            y + Math.sin(a) * radius
        );
    }
    ctx.closePath();
};

const channels = (ctx, color) => {
    ctx.fillStyle = color;
    const normal = String(ctx.fillStyle);
    const hex = /^#([0-9a-f]{6})$/i.exec(normal);
    if (hex) {
        const value = parseInt(hex[1], 16);
        return [(value >> 16) & 255, (value >> 8) & 255, value & 255];
    }
    const rgb = /^rgba?\(([^)]+)\)$/i.exec(normal);
    if (rgb) {
        return rgb[1]
            .split(",")
            .slice(0, 3)
            .map((part) => parseFloat(part));
    }
    return [255, 255, 255];
};

export class ClickSpark extends Component {
    setup() {
        this.rootRef = useRef("root");
        this.layerRef = useRef("layer");
        this._cleanup = null;

        onMounted(() => {
            this._mountEngine();
        });

        onWillUnmount(() => {
            if (this._cleanup) {
                this._cleanup();
                this._cleanup = null;
            }
        });
    }

    get wrapperClass() {
        return `o_rb_spark_wrap ${this.props.className || ""}`.trim();
    }

    get layerZIndex() {
        return this.props.layer === "back" ? -1 : 2;
    }

    _readSettings() {
        const p = this.props;
        return {
            colors: toColors(p.sparkColor || "#ffffff"),
            size: Math.max(0, Number(p.sparkSize ?? 14)),
            radius: Math.max(0, Number(p.sparkRadius ?? 30)) * Math.max(0, Number(p.extraScale ?? 1)),
            count: clamp(Math.round(Number(p.sparkCount ?? 8)), 1, 64),
            width: Math.max(0.5, Number(p.sparkWidth ?? 2)),
            duration: Math.max(60, Number(p.duration ?? 500)),
            ease: EASINGS[p.easing] || EASINGS["ease-out"],
            shape: SHAPES.includes(p.shape) ? p.shape : "line",
            randomness: clamp(Number(p.randomness ?? 0.2), 0, 1),
            gravity: Math.max(0, Number(p.gravity ?? 0)),
            spread: clamp(Number(p.spread ?? 360), 0, 360),
            direction: Number(p.direction ?? 0),
            glow: clamp(Number(p.glow ?? 0), 0, 1),
            ring: Boolean(p.ring),
            disabled: Boolean(p.disabled),
        };
    }

    _mountEngine() {
        const root = this.rootRef.el;
        const layer = this.layerRef.el;
        if (!root || !layer) {
            return;
        }

        const mediaQuery =
            typeof window !== "undefined" && window.matchMedia
                ? window.matchMedia("(prefers-reduced-motion: reduce)")
                : null;
        let reduced = Boolean(mediaQuery && mediaQuery.matches);
        const onMediaChange = (ev) => {
            reduced = Boolean(ev.matches);
        };
        if (mediaQuery && mediaQuery.addEventListener) {
            mediaQuery.addEventListener("change", onMediaChange);
        }

        const bursts = [];
        let raf = 0;
        let lastPress = {time: -1e9, x: 0, y: 0};

        const drop = (s, seconds) => 0.5 * s.gravity * GRAVITY * seconds * seconds;
        const position = (burst, spark, distance, seconds) => [
            burst.x + Math.cos(spark.angle) * distance,
            burst.y + Math.sin(spark.angle) * distance + drop(burst.settings, seconds),
        ];

        const drawSpark = (ctx, burst, spark, elapsed) => {
            const s = burst.settings;
            const life = reduced ? REDUCED_MS : s.duration * spark.life;
            const p = elapsed / life;
            if (p >= 1) {
                return false;
            }
            const e = reduced ? 0.55 : s.ease(clamp(p, 0, 1));
            const seconds = reduced ? 0 : elapsed / 1000;
            const distance = s.radius * spark.reach * e;
            const width = s.width * spark.scale;
            const fade = reduced ? 1 - p : 1 - smoothstep(s.shape === "line" ? 0.55 : 0.7, 1, p);
            if (fade <= 0) {
                return true;
            }
            ctx.strokeStyle = spark.color;
            ctx.fillStyle = spark.color;

            if (s.shape === "line") {
                const length = s.size * spark.scale * (reduced ? 0.5 : Math.pow(1 - p, 1.6));
                const [x1, y1] = position(burst, spark, distance, seconds);
                const [x2, y2] = position(burst, spark, distance + Math.max(0.01, length), seconds);
                ctx.lineCap = "round";
                if (spark.glow > 0) {
                    ctx.globalAlpha = fade * 0.14 * spark.glow;
                    ctx.lineWidth = width * 4.5;
                    ctx.beginPath();
                    ctx.moveTo(x1, y1);
                    ctx.lineTo(x2, y2);
                    ctx.stroke();
                }
                ctx.globalAlpha = fade;
                ctx.lineWidth = width;
                ctx.beginPath();
                ctx.moveTo(x1, y1);
                ctx.lineTo(x2, y2);
                ctx.stroke();
                return true;
            }

            if (s.shape === "dot") {
                const [x, y] = position(burst, spark, distance, seconds);
                const radius = width * 1.25 * (1 - 0.5 * e);
                ctx.globalAlpha = fade;
                ctx.beginPath();
                ctx.arc(x, y, radius, 0, Math.PI * 2);
                ctx.fill();
                return true;
            }

            const [x, y] = position(burst, spark, distance, seconds);
            const twinkle = reduced ? 1 - p : Math.pow(Math.sin(Math.PI * clamp(p * 1.1, 0, 1)), 0.7);
            const radius = s.size * 0.6 * spark.scale * twinkle;
            const rotation = spark.angle + spark.spin * p * Math.PI * 0.5;
            if (radius <= 0.05) {
                return true;
            }
            ctx.globalAlpha = fade;
            starPath(ctx, x, y, radius, rotation);
            ctx.fill();
            return true;
        };

        const drawRing = (ctx, burst, elapsed) => {
            const s = burst.settings;
            const life = reduced ? REDUCED_MS : s.duration * 0.8;
            const p = elapsed / life;
            if (p >= 1) {
                return false;
            }
            const radius = 2 + s.radius * 0.6 * (reduced ? 0.6 : EASINGS["ease-out"](p));
            ctx.globalAlpha = Math.pow(1 - p, 2) * 0.7;
            ctx.strokeStyle = (burst.sparks[0] && burst.sparks[0].color) || s.colors[0];
            ctx.lineWidth = Math.max(0.5, s.width * (1 - p) * 0.9);
            ctx.beginPath();
            ctx.arc(burst.x, burst.y, radius, 0, Math.PI * 2);
            ctx.stroke();
            return true;
        };

        const remove = (burst) => {
            burst.canvas.remove();
            const index = bursts.indexOf(burst);
            if (index >= 0) {
                bursts.splice(index, 1);
            }
        };

        const frame = (now) => {
            raf = 0;
            for (const burst of [...bursts]) {
                const elapsed = now - burst.start;
                const ctx = burst.ctx;
                ctx.setTransform(1, 0, 0, 1, 0, 0);
                ctx.clearRect(0, 0, burst.canvas.width, burst.canvas.height);
                ctx.setTransform(
                    burst.ratio,
                    0,
                    0,
                    burst.ratio,
                    -burst.left * burst.ratio,
                    -burst.top * burst.ratio
                );
                let alive = false;
                if (burst.settings.ring && drawRing(ctx, burst, elapsed)) {
                    alive = true;
                }
                for (const spark of burst.sparks) {
                    if (drawSpark(ctx, burst, spark, elapsed)) {
                        alive = true;
                    }
                }
                ctx.globalAlpha = 1;
                if (!alive) {
                    remove(burst);
                }
            }
            if (bursts.length) {
                raf = requestAnimationFrame(frame);
            }
        };

        const spawn = (clientX, clientY) => {
            const s = this._readSettings();
            if (s.disabled) {
                return;
            }
            const rect = root.getBoundingClientRect();
            const offset = Math.floor(Math.random() * s.colors.length);
            const full = s.spread >= 359.5;
            const arc = (s.spread * Math.PI) / 180;
            const heading = ((s.direction - 90) * Math.PI) / 180;
            const step = full ? (Math.PI * 2) / s.count : s.count > 1 ? arc / (s.count - 1) : 0;
            const sparks = Array.from({length: s.count}, (_, i) => {
                const base = full
                    ? heading + step * i
                    : s.count > 1
                      ? heading - arc / 2 + step * i
                      : heading;
                const jitter = (Math.random() - 0.5) * s.randomness;
                return {
                    angle: base + jitter * (step || arc || 1) * 0.9,
                    reach: 1 + (Math.random() - 0.5) * 0.7 * s.randomness,
                    scale: 1 + (Math.random() - 0.5) * 0.8 * s.randomness,
                    life: 1 + (Math.random() - 0.5) * 0.5 * s.randomness,
                    spin: Math.random() - 0.5,
                    color: s.colors[(i + offset) % s.colors.length],
                    clear: "",
                    glow: 0,
                };
            });
            const longest = s.duration * (1 + 0.25 * s.randomness);
            const fall = drop(s, longest / 1000);
            const reach =
                s.radius * (1 + 0.35 * s.randomness) * (s.ease === EASINGS.spring ? 1.15 : 1) +
                s.size * (1 + 0.4 * s.randomness) +
                s.width * (s.glow > 0 ? 6 : 2) +
                6;
            const box = {
                left: Math.max(clientX - reach, 0),
                top: Math.max(clientY - reach, 0),
                right: Math.min(clientX + reach, window.innerWidth),
                bottom: Math.min(clientY + reach + fall, window.innerHeight),
            };
            if (box.right - box.left < 1 || box.bottom - box.top < 1) {
                return;
            }
            const ratio = Math.min(window.devicePixelRatio || 1, 2);
            const canvas = document.createElement("canvas");
            canvas.width = Math.ceil((box.right - box.left) * ratio);
            canvas.height = Math.ceil((box.bottom - box.top) * ratio);
            Object.assign(canvas.style, {
                position: "absolute",
                left: `${box.left - rect.left}px`,
                top: `${box.top - rect.top}px`,
                width: `${box.right - box.left}px`,
                height: `${box.bottom - box.top}px`,
                display: "block",
                pointerEvents: "none",
            });
            canvas.setAttribute("aria-hidden", "true");
            layer.appendChild(canvas);
            const ctx = canvas.getContext("2d");
            if (!ctx) {
                canvas.remove();
                return;
            }
            for (const spark of sparks) {
                const [r, g, b] = channels(ctx, spark.color);
                spark.clear = `rgba(${r}, ${g}, ${b}, 0)`;
                spark.glow = s.glow * (0.35 + 0.65 * ((0.2126 * r + 0.7152 * g + 0.0722 * b) / 255));
            }
            bursts.push({
                x: clientX,
                y: clientY,
                start: performance.now(),
                sparks,
                settings: {...s},
                canvas,
                ctx,
                ratio,
                left: box.left,
                top: box.top,
            });
            while (bursts.length > MAX_BURSTS) {
                remove(bursts[0]);
            }
            if (!raf) {
                raf = requestAnimationFrame(frame);
            }
        };

        const isTargetDisabled = (target) => {
            if (!(target instanceof Element)) {
                return false;
            }
            const btn = target.closest("button");
            return Boolean(btn && btn.disabled);
        };

        const onPointerDown = (event) => {
            if (event.pointerType !== "mouse" || event.button !== 0 || isTargetDisabled(event.target)) {
                return;
            }
            lastPress = {time: performance.now(), x: event.clientX, y: event.clientY};
            spawn(event.clientX, event.clientY);
        };

        const onClick = (event) => {
            if (isTargetDisabled(event.target)) {
                return;
            }
            if ("pointerType" in event && event.pointerType === "mouse") {
                return;
            }
            if (event.detail === 0) {
                const target = event.target instanceof Element ? event.target : root;
                const rect = target.getBoundingClientRect();
                spawn(rect.left + rect.width / 2, rect.top + rect.height / 2);
                return;
            }
            const recent =
                performance.now() - lastPress.time < 700 &&
                Math.hypot(event.clientX - lastPress.x, event.clientY - lastPress.y) < 12;
            if (!recent) {
                spawn(event.clientX, event.clientY);
            }
        };

        root.addEventListener("pointerdown", onPointerDown);
        root.addEventListener("click", onClick);

        this._cleanup = () => {
            cancelAnimationFrame(raf);
            raf = 0;
            root.removeEventListener("pointerdown", onPointerDown);
            root.removeEventListener("click", onClick);
            if (mediaQuery && mediaQuery.removeEventListener) {
                mediaQuery.removeEventListener("change", onMediaChange);
            }
            for (const burst of [...bursts]) {
                remove(burst);
            }
        };
    }
}

ClickSpark.template = "alter3d_workspace_ui.ClickSpark";
ClickSpark.props = {
    sparkColor: {type: [String, Array], optional: true},
    sparkSize: {type: Number, optional: true},
    sparkRadius: {type: Number, optional: true},
    sparkCount: {type: Number, optional: true},
    sparkWidth: {type: Number, optional: true},
    duration: {type: Number, optional: true},
    easing: {type: String, optional: true},
    extraScale: {type: Number, optional: true},
    shape: {type: String, optional: true},
    randomness: {type: Number, optional: true},
    gravity: {type: Number, optional: true},
    spread: {type: Number, optional: true},
    direction: {type: Number, optional: true},
    glow: {type: Number, optional: true},
    ring: {type: Boolean, optional: true},
    layer: {type: String, optional: true},
    disabled: {type: Boolean, optional: true},
    className: {type: String, optional: true},
    slots: {type: Object, optional: true},
};
