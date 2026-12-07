/* License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl-3.0). */

import {Component, onMounted, onPatched, onWillUnmount, useRef, useState} from "@odoo/owl";

const DEFAULT_COLORS = [
    "#0507e7",
    "#cecece",
    "#252797",
    "#5634ea",
    "#3b82f6",
    "#cecece",
    "#06b6d4",
];

function hexToRgbTuple(hex) {
    const clean = String(hex || "#166fff").replace("#", "").trim();
    const full = clean.length === 3 ? clean.split("").map((c) => c + c).join("") : clean.padEnd(6, "0").slice(0, 6);
    const num = parseInt(full, 16);
    if (Number.isNaN(num)) {
        return [0.09, 0.44, 1.0];
    }
    return [((num >> 16) & 255) / 255, ((num >> 8) & 255) / 255, (num & 255) / 255];
}

const VERT_SRC = `
attribute vec2 a_pos;
varying vec2 v_uv;
void main() {
    v_uv = a_pos * 0.5 + 0.5;
    gl_Position = vec4(a_pos, 0.0, 1.0);
}
`;

const FRAG_SRC = `
precision highp float;
varying vec2 v_uv;
uniform float u_time;
uniform vec2 u_mouse;
uniform float u_pulse;
uniform float u_speed;
uniform float u_amp;
uniform float u_wavy;
uniform float u_energy;
uniform float u_glow;
uniform float u_intensity;
uniform float u_scale;
uniform float u_rim;
uniform float u_disp;
uniform vec3 u_c0;
uniform vec3 u_c1;
uniform vec3 u_c2;
uniform vec3 u_c3;

float strandField(vec2 p, float phase, float freq, float thick, float amp, float t) {
    float wave = sin(p.x * freq + t + phase) * amp
               + cos(p.x * (freq * 1.45) - t * 0.8 + phase * 1.7) * (amp * 0.42);
    float d = abs(p.y - wave);
    float core = smoothstep(thick, 0.0, d);
    float aura = exp(-d * (8.5 / max(thick, 0.03))) * 0.55;
    return core + aura;
}

void main() {
    vec2 uv = (v_uv - 0.5) * 2.0;
    float r = length(uv);
    float orbR = 0.88;
    if (r > 1.0) {
        gl_FragColor = vec4(0.0);
        return;
    }

    float z = sqrt(max(0.001, orbR * orbR - r * r));
    vec3 normal = normalize(vec3(uv, z));
    float fresnel = pow(1.0 - max(0.0, normal.z), 2.35);

    // Subtle glass refraction & mouse interaction
    vec2 tilt = (u_mouse - 0.5) * 0.35;
    float distort = 1.0 + 0.24 * (1.0 - normal.z) + u_pulse * 0.14 * sin(r * 14.0 - u_time * 4.0);
    vec2 sp = (uv * (u_scale * 0.72) + tilt) * distort;
    float t = u_time * u_speed;

    float amp = 0.22 * u_amp * (1.0 + u_pulse * 0.35);
    float thick = 0.055;
    float f = 2.6 * u_wavy;

    float s0 = strandField(vec2(sp.x, sp.y * 1.05), 0.2, f, thick, amp, t);
    float s1 = strandField(vec2(sp.x * 0.92 + sp.y * 0.28, sp.y - 0.08), 2.1, f * 1.15, thick * 0.88, amp * 0.92, t * 1.18);
    float s2 = strandField(vec2(sp.x * 0.86 - sp.y * 0.32, sp.y + 0.09), 4.2, f * 0.9, thick * 1.05, amp * 1.08, t * 0.86);

    vec3 inner = vec3(0.02, 0.03, 0.10);
    inner += u_c0 * (s0 * 0.95);
    inner += mix(u_c2, u_c3, 0.5 + 0.5 * sin(t + sp.x * 3.0)) * (s1 * 0.92);
    inner += mix(u_c1, u_c3, 0.65) * (s2 * 0.78);
    inner *= u_intensity * (0.9 + 0.25 * u_energy);

    // Chromatic dispersion rim inside the glass orb
    vec3 rimCol = vec3(
        fresnel * (0.28 + 0.20 * u_disp) * u_c3.r + fresnel * 0.38,
        fresnel * (0.55 + 0.15 * u_disp) * u_c3.g + fresnel * 0.42,
        fresnel * (0.95 + 0.25 * u_disp)
    ) * u_rim;

    // Specular glass highlight
    vec3 lightDir = normalize(vec3(-0.45, 0.62, 0.65));
    float spec = pow(max(0.0, dot(normal, lightDir)), 28.0) * 0.72;
    vec3 col = inner + rimCol * 0.72 + vec3(0.88, 0.95, 1.0) * spec;

    float sphereMask = 1.0 - smoothstep(orbR - 0.03, orbR + 0.04, r);
    float outerHalo = smoothstep(1.0, orbR - 0.02, r) * fresnel * 0.42 * u_glow * 0.5;
    vec3 finalCol = mix(u_c3 * 0.55, col, sphereMask);
    float alpha = clamp(sphereMask + outerHalo, 0.0, 1.0);

    gl_FragColor = vec4(finalCol * alpha, alpha);
}
`;

export class StrandsOrb extends Component {
    setup() {
        this.canvasRef = useRef("orbCanvas");
        this.state = useState({hovered: false});
        this._raf = 0;
        this._gl = null;
        this._ctx2d = null;
        this._prog = null;
        this._uniforms = {};
        this._startTime = performance.now();
        this._mouse = [0.5, 0.5];
        this._pulse = 0.0;
        this._mq =
            typeof window !== "undefined" && window.matchMedia
                ? window.matchMedia("(prefers-reduced-motion: reduce)")
                : null;
        this._systemReduced = Boolean(this._mq && this._mq.matches);
        this._onMotionChange = (ev) => {
            this._systemReduced = Boolean(ev.matches);
            if (this.isReducedMotion) {
                this._stopLoop();
                this._pulse = 0.0;
                this._mouse = [0.5, 0.5];
                this._renderFrame(1.6);
            } else if (!this._raf) {
                this._tick();
            }
        };
        this._onVisibilityChange = () => {
            if (typeof document !== "undefined" && document.hidden) {
                this._stopLoop();
            } else if (!this.isReducedMotion && !this._raf) {
                this._tick();
            }
        };

        onMounted(() => {
            this._mq?.addEventListener?.("change", this._onMotionChange);
            if (typeof document !== "undefined") {
                document.addEventListener("visibilitychange", this._onVisibilityChange);
            }
            this._initRenderer();
        });

        onPatched(() => {
            if (this.isReducedMotion) {
                this._renderFrame(1.6);
            }
        });

        onWillUnmount(() => {
            this._mq?.removeEventListener?.("change", this._onMotionChange);
            if (typeof document !== "undefined") {
                document.removeEventListener("visibilitychange", this._onVisibilityChange);
            }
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

    _stopLoop() {
        if (this._raf && typeof window !== "undefined") {
            window.cancelAnimationFrame(this._raf);
            this._raf = 0;
        }
    }

    get colors() {
        return Array.isArray(this.props.colors) && this.props.colors.length >= 4
            ? this.props.colors
            : DEFAULT_COLORS;
    }

    onPointerMove(ev) {
        if (this.props.interactive === false || this.isReducedMotion) {
            return;
        }
        const rect = this.canvasRef.el?.getBoundingClientRect();
        if (!rect || !rect.width || !rect.height) {
            return;
        }
        this._mouse = [
            Math.max(0, Math.min(1, (ev.clientX - rect.left) / rect.width)),
            Math.max(0, Math.min(1, 1 - (ev.clientY - rect.top) / rect.height)),
        ];
    }

    onPointerLeave() {
        this._mouse = [0.5, 0.5];
    }

    onClickOrb() {
        if (this.props.clickPulse !== false && !this.isReducedMotion) {
            this._pulse = 1.0;
        }
    }

    _initRenderer() {
        const canvas = this.canvasRef.el;
        if (!canvas) {
            return;
        }
        const gl = canvas.getContext("webgl", {alpha: true, premultipliedAlpha: true, antialias: true});
        if (gl) {
            const vs = gl.createShader(gl.VERTEX_SHADER);
            gl.shaderSource(vs, VERT_SRC);
            gl.compileShader(vs);
            const fs = gl.createShader(gl.FRAGMENT_SHADER);
            gl.shaderSource(fs, FRAG_SRC);
            gl.compileShader(fs);
            const prog = gl.createProgram();
            gl.attachShader(prog, vs);
            gl.attachShader(prog, fs);
            gl.linkProgram(prog);
            if (gl.getProgramParameter(prog, gl.LINK_STATUS)) {
                this._gl = gl;
                this._prog = prog;
                const buf = gl.createBuffer();
                gl.bindBuffer(gl.ARRAY_BUFFER, buf);
                gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 1, -1, -1, 1, 1, 1]), gl.STATIC_DRAW);
                const loc = gl.getAttribLocation(prog, "a_pos");
                gl.enableVertexAttribArray(loc);
                gl.vertexAttribPointer(loc, 2, gl.FLOAT, false, 0, 0);
                for (const name of [
                    "u_time", "u_mouse", "u_pulse", "u_speed", "u_amp",
                    "u_wavy", "u_energy", "u_glow", "u_intensity", "u_scale",
                    "u_rim", "u_disp", "u_c0", "u_c1", "u_c2", "u_c3",
                ]) {
                    this._uniforms[name] = gl.getUniformLocation(prog, name);
                }
                this._tick();
                return;
            }
        }
        this._ctx2d = canvas.getContext("2d");
        this._tick();
    }

    _renderFrame(now) {
        const canvas = this.canvasRef.el;
        if (!canvas) {
            return;
        }
        const cols = this.colors;

        if (this._gl && this._prog) {
            const gl = this._gl;
            gl.viewport(0, 0, canvas.width, canvas.height);
            gl.clearColor(0, 0, 0, 0);
            gl.clear(gl.COLOR_BUFFER_BIT);
            gl.useProgram(this._prog);
            const u = this._uniforms;
            gl.uniform1f(u.u_time, now);
            gl.uniform2f(u.u_mouse, this._mouse[0], this._mouse[1]);
            gl.uniform1f(u.u_pulse, this._pulse);
            gl.uniform1f(u.u_speed, Number(this.props.speed ?? 1.65));
            gl.uniform1f(u.u_amp, Number(this.props.amplitude ?? 1.05));
            gl.uniform1f(u.u_wavy, Number(this.props.waviness ?? 1.4));
            gl.uniform1f(u.u_energy, Number(this.props.energy ?? 0.85));
            gl.uniform1f(u.u_glow, Number(this.props.glow ?? 2.05));
            gl.uniform1f(u.u_intensity, Number(this.props.intensity ?? 1.15));
            gl.uniform1f(u.u_scale, Number(this.props.scale ?? 1.45));
            gl.uniform1f(u.u_rim, Number(this.props.rim ?? 1.1));
            gl.uniform1f(u.u_disp, Number(this.props.dispersion ?? 1.25));
            const c0 = cols[0];
            const c1 = cols[1] || cols[0];
            const c2 = cols.length >= 7 ? (cols[3] || cols[2]) : (cols[2] || cols[1] || cols[0]);
            const c3 = cols.length >= 7 ? (cols[6] || cols[4] || cols[3]) : (cols[3] || cols[2] || cols[0]);
            gl.uniform3fv(u.u_c0, new Float32Array(hexToRgbTuple(c0)));
            gl.uniform3fv(u.u_c1, new Float32Array(hexToRgbTuple(c1)));
            gl.uniform3fv(u.u_c2, new Float32Array(hexToRgbTuple(c2)));
            gl.uniform3fv(u.u_c3, new Float32Array(hexToRgbTuple(c3)));
            gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);
        } else if (this._ctx2d) {
            const ctx = this._ctx2d;
            const w = canvas.width;
            const h = canvas.height;
            const cx = w / 2;
            const cy = h / 2;
            const rad = Math.min(cx, cy) - 6;
            const c0 = cols[0] || "#0507e7";
            const c2 = cols[2] || cols[1] || c0;
            const c3 = cols[cols.length - 1] || "#06b6d4";
            ctx.clearRect(0, 0, w, h);
            ctx.save();
            ctx.beginPath();
            ctx.arc(cx, cy, rad, 0, Math.PI * 2);
            ctx.clip();

            const bg = ctx.createRadialGradient(cx * 0.72, cy * 0.65, rad * 0.1, cx, cy, rad);
            bg.addColorStop(0, c2);
            bg.addColorStop(0.65, "rgba(10, 12, 34, 0.92)");
            bg.addColorStop(1, c3);
            ctx.fillStyle = bg;
            ctx.fillRect(0, 0, w, h);

            const count = Number(this.props.count ?? 3);
            const speed = Number(this.props.speed ?? 1.65);
            for (let i = 0; i < count; i++) {
                ctx.beginPath();
                const col = cols[i % cols.length] || c0;
                ctx.strokeStyle = col;
                ctx.lineWidth = 3.2;
                ctx.shadowColor = c3 || col;
                ctx.shadowBlur = 12;
                for (let x = 0; x <= w; x += 4) {
                    const nx = (x / w) * Math.PI * 2.4;
                    const y = cy + Math.sin(nx + now * speed + i * 2.1) * (rad * 0.34) * Math.cos(nx * 0.5 - now * 0.7);
                    if (x === 0) {
                        ctx.moveTo(x, y);
                    } else {
                        ctx.lineTo(x, y);
                    }
                }
                ctx.stroke();
            }
            ctx.restore();

            ctx.beginPath();
            ctx.arc(cx, cy, rad, 0, Math.PI * 2);
            ctx.strokeStyle = c3;
            ctx.lineWidth = 2;
            ctx.stroke();
        }
    }

    _tick = () => {
        this._raf = 0;
        const canvas = this.canvasRef.el;
        if (!canvas) {
            return;
        }
        if (this.isReducedMotion) {
            this._pulse = 0.0;
            this._renderFrame(1.6);
            return;
        }
        const now = (performance.now() - this._startTime) / 1000;
        this._pulse = Math.max(0, this._pulse * 0.94 - 0.004);
        this._renderFrame(now);
        if (typeof document === "undefined" || !document.hidden) {
            this._raf = window.requestAnimationFrame(this._tick);
        }
    };
}

StrandsOrb.template = "alter3d_workspace_ui.StrandsOrb";
StrandsOrb.props = {
    colors: {type: Array, optional: true},
    count: {type: Number, optional: true},
    speed: {type: Number, optional: true},
    amplitude: {type: Number, optional: true},
    waviness: {type: Number, optional: true},
    energy: {type: Number, optional: true},
    glow: {type: Number, optional: true},
    intensity: {type: Number, optional: true},
    scale: {type: Number, optional: true},
    rim: {type: Number, optional: true},
    dispersion: {type: Number, optional: true},
    interactive: {type: Boolean, optional: true},
    clickPulse: {type: Boolean, optional: true},
    disableAnimations: {type: Boolean, optional: true},
    size: {type: Number, optional: true},
};
