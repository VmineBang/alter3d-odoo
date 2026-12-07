/* License LGPL-3.0 or later; Open Shelf Launcher adapted from React Bits Folder & Dock (MIT, static/src/licenses/01-React-Bits-MIT.md). */

import {Component, onMounted, onPatched, onWillUnmount, useRef, useState} from "@odoo/owl";
import {registry} from "@web/core/registry";
import {useService} from "@web/core/utils/hooks";
import {_t} from "@web/core/l10n/translation";

import {AnimatedList} from "@alter3d_workspace_ui/components/react_bits/animated_list.esm";

// =========================================================================
// 1. GLYPH REGISTRY (launcher-source/glyphs.js)
// =========================================================================
const STAMP_PATHS = {
    workspace: [
        "M3 4h8v11H3z M3 17h8v3H3z M13 9h8v11h-8z",
        "M13 4h8v3h-8z",
    ],
    discuss: [
        "M12 3a9 9 0 0 1 2.3 17.7l-4.1.3H4V15l-.7-3A8.7 8.7 0 0 1 12 3z",
        "M8 10h2v2H8zm3 0h2v2h-2zm3 0h2v2h-2z",
    ],
    contacts: [
        "M5 4h13v16H5z M8 17h7v-1a3.5 3.5 0 0 0-7 0zm3.5-6a2 2 0 1 0 0-4 2 2 0 0 0 0 4z",
        "M19.5 6H22v5h-2.5z",
    ],
    customers: [
        "M5 4h13v16H5z M8 17h7v-1a3.5 3.5 0 0 0-7 0zm3.5-6a2 2 0 1 0 0-4 2 2 0 0 0 0 4z",
        "M19.5 6H22v5h-2.5z",
    ],
    nativeSales: [
        "M3 14h5v6H3zm6-4h5v10H9z",
        "M15 4h5v16h-5z",
    ],
    dashboards: [
        "M4 4h16v11H4zm2 2v7h12V6zm4 10h4v2h3v2H7v-2h3z",
        "M8 10h2v2H8zm3-2h2v4h-2zm3-1h2v5h-2z",
    ],
    governance: [
        "M12 3l8 3v5c0 4.4-2.7 7.7-8 10-5.3-2.3-8-5.6-8-10V6zm-3.9 9.7 2.5 2.5 5.6-5.6-1.3-1.3-4.3 4.4-1.2-1.2z",
        "m8.1 12.7 2.5 2.5 5.6-5.6-1.3-1.3-4.3 4.4-1.2-1.2z",
    ],
    finance: [
        "M4 6h15v3H8v9H4a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2zm4 4h12a2 2 0 0 1 2 2v5a2 2 0 0 1-2 2H8z",
        "M16 13h4v3h-4a1.5 1.5 0 1 1 0-3z",
    ],
    sales: [
        "M12 3 21 12l-8 8a2 2 0 0 1-2.8 0L4 14V5a2 2 0 0 1 2-2zm-3.6 6a1.5 1.5 0 1 0 0-3 1.5 1.5 0 0 0 0 3z",
        "M12 3v5h5z",
    ],
    molds: [
        "M4 5h7v3L8 12l3 4v3H4z M13 5h7v14h-7v-3l3-4-3-4z",
        "m12 9 2.2 3-2.2 3-2.2-3z",
    ],
    invoicing: [
        "M6 3h12v18l-3-1.8-3 1.8-3-1.8L6 21zm2.5 10v1.5h7V13zm0 3v1.5h5V16z",
        "M8.5 7h7v3h-7z",
    ],
    files: [
        "M3 6h7l2 2h9v10H3z M5 9v7h14V9z",
        "M4 11h16v7H4z",
    ],
    pieces: [
        "M3 6h7l2 2h9v10H3z M5 9v7h14V9z",
        "M4 11h16v7H4z",
    ],
    print: [
        "M4 5h16v3H4zm1 12h14v3H5zm2-1 2-2h6l2 2z",
        "M10 8h4v3l-2 2-2-2z",
    ],
    workshop: [
        "M4 5h16v3H4zm1 12h14v3H5zm2-1 2-2h6l2 2z",
        "M10 8h4v3l-2 2-2-2z",
    ],
    shipping: [
        "M3 6h11v10H3z M7 15a2.5 2.5 0 1 1 0 5 2.5 2.5 0 0 1 0-5zm11 0a2.5 2.5 0 1 1 0 5 2.5 2.5 0 0 1 0-5z",
        "M15 9h4l3 4v3h-7z",
    ],
    filament: [
        "M11 3a9 9 0 1 0 9 9 9 9 0 0 0-9-9zm0 5.5a3.5 3.5 0 1 1 0 7 3.5 3.5 0 0 1 0-7z",
        "M17 15h5v3h-5z",
    ],
    printers: [
        "M5 3h14a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2zm1 6v9h12V9z",
        "M7 5h3v2H7zm3 7h4v2l-2 2-2-2z",
    ],
    repair: [
        "M19 4a5.4 5.4 0 0 0-7 6.8l-7.4 7.4a1.7 1.7 0 0 0 2.4 2.4l7.4-7.4A5.4 5.4 0 0 0 21 6.4l-3.4 3.4-2.2-2.2z",
        "M6 14.5l3.5 3.5-2.5 2.5a1.7 1.7 0 0 1-2.4-2.4z",
    ],
    whatsapp: [
        "M12 3a9 9 0 0 1 0 18c-1.5 0-2.9-.4-4.1-1L4 21l1-4.1A9 9 0 0 1 12 3zm-2 4-2 1c0 3.9 4.1 8 8 8l1-2-3-2-1.4 1.1A7 7 0 0 1 11 11l1-1.3z",
        "m10 7-2 1c0 3.9 4.1 8 8 8l1-2-3-2-1.4 1.1A7 7 0 0 1 11 11l1-1.3z",
    ],
    documents: [
        "M6 3h8l5 5v13H6zm3 8v1.5h7V11zm0 4v1.5h7V15z",
        "M14 3v5h5z",
    ],
    analytics: [
        "M5 14h3v6H5zm5-2h3v8h-3zm5 2h3v6h-3z",
        "M4 11 9.3 6l4 2.6L19 3h2v2l-7.4 6.7-4-2.6L5.4 13z",
    ],
    reporting: [
        "M5 14h3v6H5zm5-2h3v8h-3zm5 2h3v6h-3z",
        "M4 11 9.3 6l4 2.6L19 3h2v2l-7.4 6.7-4-2.6L5.4 13z",
    ],
    copilot: [
        "M11 6c.8 3.4 2.3 5 5.5 5.9-3.2.8-4.7 2.5-5.5 5.9-.9-3.4-2.5-5.1-5.8-5.9C8.5 11 10.1 9.4 11 6z",
        "M18 3c.3 1.5 1.2 2.4 3 3-1.8.4-2.7 1.3-3 3-.4-1.7-1.3-2.6-3-3 1.7-.6 2.6-1.5 3-3z M6 15c.4 1.7 1.3 2.5 3 3-1.7.4-2.6 1.3-3 3-.4-1.7-1.3-2.6-3-3 1.7-.5 2.6-1.3 3-3z",
    ],
    ads: [
        "M4 9h5l9-4v13l-9-4H4a2.5 2.5 0 0 1 0-5zm2 6h3l2 5H8z",
        "M19 9h3v5h-3z",
    ],
    ecommerce: [
        "M4 10h16v10H4zm5 3v5h6v-5z",
        "M5 4h14l2 5a2.9 2.9 0 0 1-4.5 1.8 2.9 2.9 0 0 1-4.5 0 2.9 2.9 0 0 1-4.5 0A2.9 2.9 0 0 1 3 9z",
    ],
    social: [
        "M7 9v6l10-5.7V7.6zm0 6 10 5v-1.9L7 13.2z M17 15a3 3 0 1 1 0 6 3 3 0 0 1 0-6z M17 3a3 3 0 1 1 0 6 3 3 0 0 1 0-6z",
        "M6 9a3 3 0 1 1 0 6 3 3 0 0 1 0-6z",
    ],
    funnels: [
        "M3 4h18v3l-7 7v3l-4 3v-6L3 7z",
        "m15 15 6-2-2 6-1.4-2.6z",
    ],
    export: [
        "M13.5 3H12a9 9 0 1 0 9 9v-1.5h-1.9v1.8h-3.3v1.5h3.1a7 7 0 0 1-5.7 5v-4.1h-1.7v4.2a7 7 0 0 1-3.8-1.3L9.2 14H5.3a7 7 0 0 1 0-4h4.4V8.3H6a7 7 0 0 1 5.5-3.4v3h1.7V5z",
        "M15 3h6v6h-2V6.4l-6 6-1.4-1.4 6-6H15z",
    ],
    health: [
        "M12 4c4.5 0 8 1.4 8 3.2s-3.5 3.2-8 3.2-8-1.4-8-3.2S7.5 4 12 4zM4 9.6c1.9 1.1 4.8 1.9 8 1.9s6.1-.8 8-1.9v2.7c-2.6-.9-5.5 0-6.5 2-4.4.4-8.5-.8-9.5-2.1zm0 5.4c2 1.1 4.7 1.6 8.7 1.5v2.7c-4.6.2-8.7-1.3-8.7-2.9z",
        "m15 17 2 2 4-4 1.4 1.4-5.4 5.3-3.4-3.3z",
    ],
    purchase: [
        "M3 6h18v13H3zm2 6v5h14v-5zm2 1.5h5V15H7z",
        "M3 6h18v3H3z",
    ],
    inventory: [
        "m3 8 8.3 4.1v9L3 17zm18 0v9l-8.3 4.1v-9z",
        "m3.7 6.8 8.3-4.2 8.3 4.2-8.3 4.2z",
    ],
    maintenance: [
        "M7.4 4a4.5 4.5 0 0 1 6.2 5.2l3.8 3.8a4.5 4.5 0 0 1 5.2 6.2l-2.5-2.4-2.4 2.4 2.4 2.5a4.5 4.5 0 0 1-6.2-5.2l-3.8-3.8A4.5 4.5 0 0 1 4.9 6.5l2.5 2.4 2.4-2.4z",
        "m4.4 18.6 4.3-4.3 1.4 1.4-4.3 4.3a1 1 0 1 1-1.4-1.4z",
    ],
    candles: [
        "M6 12h12v6a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2z",
        "M12.5 3c.2 2.6 3 3.5 3 5.6a3.5 3.5 0 0 1-7 0c0-1.4 1.2-2.7 4-5.6z",
    ],
    apps: [
        "M4 4h6.5v6.5H4zm0 9.5h6.5V20H4zm9.5 0H20V20h-6.5z",
        "M13.5 4H20v6.5h-6.5z",
    ],
    settings: [
        "M12 8.5a3.5 3.5 0 1 0 0 7 3.5 3.5 0 0 0 0-7zm8.2 4.6a7.7 7.7 0 0 0 .1-1.1 7.7 7.7 0 0 0-.1-1.1l2-1.6-2-3.4-2.4 1a7.4 7.4 0 0 0-1.9-1.1L15.5 3h-7l-.4 2.8a7.4 7.4 0 0 0-1.9 1.1l-2.4-1-2 3.4 2 1.6a7.7 7.7 0 0 0-.1 1.1c0 .4 0 .8.1 1.1l-2 1.6 2 3.4 2.4-1a7.4 7.4 0 0 0 1.9 1.1L8.5 21h7l.4-2.8a7.4 7.4 0 0 0 1.9-1.1l2.4 1 2-3.4z",
        "M12 9.5a2.5 2.5 0 1 1 0 5 2.5 2.5 0 0 1 0-5z",
    ],
};

const STAMP_DATA_URIS = Object.fromEntries(
    Object.entries(STAMP_PATHS).map(([key, [fg, accent]]) => {
        const svg = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><path d="${fg}" fill="#fff" fill-rule="evenodd"/><path d="${accent}" fill="#233751" fill-rule="evenodd"/></svg>`;
        return [key, `data:image/svg+xml,${encodeURIComponent(svg)}`];
    })
);

function stampUriFor(itemOrKey) {
    const raw =
        typeof itemOrKey === "string"
            ? itemOrKey
            : itemOrKey?.icon || itemOrKey?.id || itemOrKey?.key || "apps";
    const norm = String(raw || "apps").toLowerCase();
    if (STAMP_DATA_URIS[norm]) {
        return STAMP_DATA_URIS[norm];
    }
    for (const key of Object.keys(STAMP_DATA_URIS)) {
        if (norm.includes(key)) {
            return STAMP_DATA_URIS[key];
        }
    }
    return STAMP_DATA_URIS.apps;
}

const CATEGORY_DEFAULT_MARK = {
    operations: "workspace",
    commercial: "sales",
    production: "print",
    communication: "discuss",
    finance_governance: "finance",
    "sales-finance": "finance",
    "stock-shipping": "inventory",
    rapports: "analytics",
    parametres: "settings",
    settings_reporting: "analytics",
    workshop: "print",
    marketing: "ads",
    "team-files": "documents",
};

// =========================================================================
// 2. FOLDER 3D MATRIX3D FLAP ENGINE (Ported from vendor/Folder.jsx)
// =========================================================================
const TAU = Math.PI * 2;
const STEP = 1 / 240;
const FLAP_REST = [
    {x: 0.16, rise: 0, r: 3},
    {x: -0.17, rise: 0.05, r: -3.5},
    {x: 0, rise: 0.1, r: 0.5},
    {x: 0.25, rise: 0.08, r: 5},
    {x: -0.25, rise: 0.09, r: -5.5},
    {x: 0.08, rise: 0.12, r: 1.5},
];
const SPREAD_TURN = [4, -5, 3, -6, 5, -3];
const SPREAD_DROP = [0.03, -0.04, 0.05, -0.02, 0.04, -0.05];
const DROP_TURN = [-6, 4, -3, 7, -5, 3];
const FLAP_ANGLES = {open: -64, receive: -30, peek: -18, rest: 0};
const LAYERS = {out: 50, drag: 80, focus: 90};

const clamp = (value, min, max) => Math.min(max, Math.max(min, value));

const mixRgb = (rgb, target, amount) =>
    rgb.map((channel, i) => Math.round(channel + (target[i] - channel) * amount));
const rgbString = (rgb) => `rgb(${rgb[0]}, ${rgb[1]}, ${rgb[2]})`;
const luma = (rgb) => (0.2126 * rgb[0] + 0.7152 * rgb[1] + 0.0722 * rgb[2]) / 255;

const FOLDER_RGB = [122, 167, 255]; // #7AA7FF
const PAPER_RGB = [255, 255, 255]; // #FFFFFF
const BACK_TONE = mixRgb(FOLDER_RGB, [0, 0, 0], 0.16);

const multiply = (a, b) => {
    const out = new Array(16);
    for (let col = 0; col < 4; col++) {
        for (let row = 0; row < 4; row++) {
            out[col * 4 + row] =
                a[row] * b[col * 4] +
                a[4 + row] * b[col * 4 + 1] +
                a[8 + row] * b[col * 4 + 2] +
                a[12 + row] * b[col * 4 + 3];
        }
    }
    return out;
};

const chain = (...list) => list.reduce(multiply);
const move = (x, y, z = 0) => [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, x, y, z, 1];
const stretch = (x, y) => [x, 0, 0, 0, 0, y, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1];

const turnX = (degrees) => {
    const r = (degrees * Math.PI) / 180;
    const c = Math.cos(r);
    const s = Math.sin(r);
    return [1, 0, 0, 0, 0, c, s, 0, 0, -s, c, 0, 0, 0, 0, 1];
};

const turnY = (degrees) => {
    const r = (degrees * Math.PI) / 180;
    const c = Math.cos(r);
    const s = Math.sin(r);
    return [c, 0, -s, 0, 0, 1, 0, 0, s, 0, c, 0, 0, 0, 0, 1];
};

const turnZ = (degrees) => {
    const r = (degrees * Math.PI) / 180;
    const c = Math.cos(r);
    const s = Math.sin(r);
    return [c, s, 0, 0, -s, c, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1];
};

const toCss = (m) =>
    `matrix3d(${m.map((v) => (Math.abs(v) < 1e-7 ? 0 : Number(v.toFixed(6)))).join(", ")})`;

const measureFolder = (scale, labelWidth, hasLabel) => {
    const w = 224 * scale;
    const h = 176 * scale;
    const tabH = 20 * scale;
    const r = 12 * scale;
    const shoulder = tabH * 0.75;
    const frontTop = tabH + h * 0.3;
    const corners = [r, r, r, r];
    const maxTab = w - corners[0] - corners[1] - shoulder * 2 - 10 * scale;
    const tabW = clamp(
        hasLabel ? labelWidth + 14 * scale + shoulder : w * 0.34,
        Math.min(w * 0.3, maxTab),
        maxTab
    );
    const tabX = (w - tabW) / 2;
    const docW = w * 0.54;
    return {
        scale,
        w,
        h,
        tabH,
        r,
        shoulder,
        corners,
        tabW,
        tabX,
        frontTop,
        frontH: tabH + h - frontTop,
        docW,
        docH: docW * 1.22,
    };
};

const backPath = (g) => {
    const {w, h, tabX, tabW, tabH, shoulder} = g;
    const [tl, tr, br, bl] = g.corners;
    const top = tabH;
    const bottom = tabH + h;
    return [
        `M 0 ${top + tl}`,
        `Q 0 ${top} ${tl} ${top}`,
        `L ${tabX - shoulder} ${top}`,
        `C ${tabX} ${top} ${tabX} 0 ${tabX + shoulder} 0`,
        `L ${tabX + tabW - shoulder} 0`,
        `C ${tabX + tabW} 0 ${tabX + tabW} ${top} ${tabX + tabW + shoulder} ${top}`,
        `L ${w - tr} ${top}`,
        `Q ${w} ${top} ${w} ${top + tr}`,
        `L ${w} ${bottom - br}`,
        `Q ${w} ${bottom} ${w - br} ${bottom}`,
        `L ${bl} ${bottom}`,
        `Q 0 ${bottom} 0 ${bottom - bl}`,
        "Z",
    ].join(" ");
};

const placeFlap = (rank, count, phase, g, pointer) => {
    const rest = FLAP_REST[rank] ?? FLAP_REST[FLAP_REST.length - 1];
    const floor = g.tabH + g.h - 5 * g.scale - g.docH / 2;
    const mid = (count - 1) / 2;
    if (phase === "open") {
        const lift = g.tabH - g.h * 0.02;
        const gap = 12 * g.scale;
        const fit = Math.min(0.94, (g.w * 2.3 - gap * (count - 1)) / (count * g.docW));
        const step = g.docW * fit + gap;
        return {
            x: g.w / 2 + (rank - mid) * step,
            y: lift + SPREAD_DROP[rank] * g.h * 0.7,
            z: 0,
            r: SPREAD_TURN[rank] * 0.55,
            ry: 0,
            s: fit,
        };
    }
    const part = phase === "receive" ? 1.7 : phase === "peek" ? 1.3 : 1;
    const x = g.w / 2 + rest.x * g.w * part;
    if (phase === "rest") {
        return {x, y: floor - rest.rise * g.h, z: 0, r: rest.r, ry: 0, s: 1};
    }
    const near =
        phase === "peek" && pointer != null
            ? Math.max(0, 1 - Math.abs(pointer - x) / (g.w * 0.32))
            : 0;
    const rise = rest.rise + (phase === "receive" ? 0.03 : 0.1);
    return {
        x,
        y: floor - rise * g.h - near * near * g.h * 0.09,
        z: 0,
        r: rest.r * 1.6,
        ry: 0,
        s: 1,
    };
};

export class AlterShelfFolder extends Component {
    setup() {
        this.rootRef = useRef("root");
        this.groundRef = useRef("ground");
        this.backRef = useRef("back");
        this.frontRef = useRef("front");
        this.measureRef = useRef("measure");

        this.state = useState({
            labelWidth: 0,
            outside: [],
        });

        this._engine = null;
        this._cleanup = null;

        onMounted(() => {
            this._measureLabel();
            this._mountPhysics();
        });

        onPatched(() => {
            this._measureLabel();
            this._engine?.wake();
        });

        onWillUnmount(() => {
            this._cleanup?.();
            this._cleanup = null;
            this._engine = null;
        });
    }

    _measureLabel() {
        const node = this.measureRef.el;
        if (!node) {
            return;
        }
        const nextW = node.offsetWidth || 0;
        if (Math.abs(nextW - this.state.labelWidth) > 0.5) {
            this.state.labelWidth = nextW;
        }
    }

    get scale() {
        return Math.max(0.3, Number(this.props.size) || 1.3);
    }

    get geometry() {
        return measureFolder(this.scale, this.state.labelWidth, Boolean(this.props.category?.label));
    }

    get totalHeight() {
        const g = this.geometry;
        return g.tabH + g.h;
    }

    get shapePath() {
        return backPath(this.geometry);
    }

    get backClipStyle() {
        return `clip-path:path('${this.shapePath}');`;
    }

    get tabStyle() {
        const g = this.geometry;
        return `left:${g.tabX}px;width:${g.tabW}px;`;
    }

    get depthPx() {
        const g = this.geometry;
        return Math.round(Math.max(g.w, g.h) * 5);
    }

    get rootStyle() {
        const g = this.geometry;
        const frost = 0.25;
        const vars = {
            "--folder-rgb": FOLDER_RGB.join(", "),
            "--folder-base": rgbString(FOLDER_RGB),
            "--folder-front-top": rgbString(mixRgb(FOLDER_RGB, [255, 255, 255], 0.12)),
            "--folder-front-bottom": rgbString(mixRgb(FOLDER_RGB, [0, 0, 0], 0.06)),
            "--folder-inside-top": rgbString(mixRgb(FOLDER_RGB, [0, 0, 0], 0.08)),
            "--folder-inside-bottom": rgbString(BACK_TONE),
            "--folder-tab-ink": luma(BACK_TONE) > 0.6 ? "rgba(0, 0, 0, 0.72)" : "rgba(255, 255, 255, 0.92)",
            "--folder-paper": rgbString(PAPER_RGB),
            "--folder-paper-ink": rgbString(mixRgb(PAPER_RGB, [0, 0, 0], 0.11)),
            "--folder-paper-ink-strong": rgbString(mixRgb(PAPER_RGB, [0, 0, 0], 0.28)),
            "--folder-paper-text": rgbString(mixRgb(PAPER_RGB, [0, 0, 0], 0.72)),
            "--folder-w": `${g.w}px`,
            "--folder-h": `${g.h}px`,
            "--folder-tab-h": `${g.tabH}px`,
            "--folder-front-y": `${g.frontTop}px`,
            "--folder-front-h": `${g.frontH}px`,
            "--folder-r": `${g.r}px`,
            "--folder-front-radius": `${g.r}px`,
            "--folder-doc-w": `${g.docW}px`,
            "--folder-doc-h": `${g.docH}px`,
            "--folder-frost": `${(1.5 + frost * 10) * g.scale}px`,
            "--folder-depth": `${this.depthPx}px`,
            "--folder-scale": g.scale,
        };
        return Object.entries(vars)
            .map(([k, v]) => `${k}:${v}`)
            .join(";");
    }

    get previewItems() {
        return (this.props.category?.previewPapers || []).slice(0, 3);
    }

    get accessibleName() {
        return `${this.props.category?.label || "Apps"} folder`;
    }

    get showStamps() {
        return Boolean(this.props.isOpen);
    }

    get isFolderHovered() {
        return Boolean(this.props.isHovered && !this.props.isOpen);
    }

    isItemInteractive(index) {
        return Boolean(this.props.isOpen || this.state.outside.includes(index));
    }

    _getItemNodes() {
        const root = this.rootRef.el;
        if (!root) {
            return [];
        }
        return Array.from(root.querySelectorAll(".folder-item"));
    }

    _mountPhysics() {
        const root = this.rootRef.el;
        if (!root) {
            return;
        }
        const self = this;
        const isReduced = () =>
            Boolean(self.props.disableAnimations) ||
            (typeof window !== "undefined" &&
                window.matchMedia?.("(prefers-reduced-motion: reduce)").matches) ||
            document.documentElement?.dataset?.alterMotion === "none";

        const spring = (value) => ({value, velocity: 0});
        const phys = {
            raf: 0,
            last: 0,
            ready: false,
            hovered: false,
            pressed: false,
            pointerX: 0,
            pointerY: 0,
            deskX: 0,
            deskY: 0,
            hoveredItem: -1,
            phase: "rest",
            previous: "rest",
            changedAt: 0,
            front: spring(0),
            rx: spring(0),
            ry: spring(0),
            lift: spring(0),
            squash: spring(1),
            items: [],
            focus: -1,
            drag: null,
            receiving: false,
            receiveUntil: 0,
            suppressClick: false,
            dropCount: 0,
            intro: {phase: "done", start: 0, opening: false},
            anchor: spring(0),
            appear: 1,
        };

        const TILT = 0.5;
        const BOUNCE = 0.4;
        const SPEED = 1;

        const syncOutside = () => {
            const list = [];
            phys.items.forEach((item, index) => {
                if (item.place === "out") {
                    list.push(index);
                }
            });
            const prev = self.state.outside;
            if (prev.length !== list.length || !prev.every((v, i) => v === list[i])) {
                self.state.outside = list;
            }
        };

        const ensureItems = (n) => {
            while (phys.items.length < n) {
                phys.items.push({
                    x: spring(0),
                    y: spring(0),
                    z: spring(0),
                    r: spring(0),
                    ry: spring(0),
                    s: spring(1),
                    hover: spring(0),
                    mx: spring(0),
                    my: spring(0),
                    alpha: spring(1),
                    place: "inside",
                    rank: 0,
                    layer: "inside",
                    elevated: false,
                    insertUntil: 0,
                    insertFrom: null,
                    outX: 0,
                    outY: 0,
                    outR: 0,
                    outS: 1,
                    outOrder: 0,
                    localX: 0,
                    localY: 0,
                    fresh: true,
                });
            }
            if (phys.items.length > n) {
                phys.items.length = n;
                if (phys.focus >= n) {
                    phys.focus = -1;
                }
                syncOutside();
            }
        };

        const integrate = (item, target, omega, zeta, dt) => {
            const k = omega * omega;
            const d = 2 * zeta * omega;
            const steps = Math.max(1, Math.ceil(dt / STEP));
            const step = dt / steps;
            for (let i = 0; i < steps; i++) {
                item.velocity += (k * (target - item.value) - d * item.velocity) * step;
                item.value += item.velocity * step;
            }
            return Math.abs(target - item.value) > 0.01 || Math.abs(item.velocity) > 0.01;
        };

        const snap = (item, value) => {
            item.value = value;
            item.velocity = 0;
        };

        const toDesk = (clientX, clientY) => {
            const box = root.getBoundingClientRect();
            const kx = root.offsetWidth / (box.width || 1);
            const ky = root.offsetHeight / (box.height || 1);
            return [(clientX - box.left) * kx, (clientY - box.top) * ky];
        };

        const clipBounds = () => {
            const box = root.getBoundingClientRect();
            const kx = root.offsetWidth / (box.width || 1);
            const ky = root.offsetHeight / (box.height || 1);
            return {
                left: (0 - box.left) * kx,
                top: (0 - box.top) * ky,
                right: (window.innerWidth - box.left) * kx,
                bottom: (window.innerHeight - box.top) * ky,
            };
        };

        const overFolder = (x, y, g) => x >= 0 && x <= g.w && y >= 0 && y <= g.tabH + g.h;

        const inPocket = (item, g) => {
            if (phys.front.value < -45) {
                return false;
            }
            const halfW = (g.docW * item.s.value) / 2;
            const halfH = (g.docH * item.s.value) / 2;
            return (
                item.y.value + halfH > g.frontTop + 4 * g.scale &&
                item.x.value + halfW > 0 &&
                item.x.value - halfW < g.w
            );
        };

        const velocityOf = (samples) => {
            if (samples.length < 2) {
                return [0, 0];
            }
            const first = samples[0];
            const last = samples[samples.length - 1];
            const span = Math.max(0.016, (last[0] - first[0]) / 1000);
            return [(last[1] - first[1]) / span, (last[2] - first[2]) / span];
        };

        const phaseOf = (open, time) => {
            if (open) {
                return "open";
            }
            if (phys.receiving || time < phys.receiveUntil) {
                return "receive";
            }
            if ((phys.hovered || self.props.isHovered) && !phys.drag?.active) {
                return "peek";
            }
            return "rest";
        };

        const place = (rank, inside, phase, g) => {
            const pointer = phys.hovered ? ((phys.pointerX + 1) / 2) * g.w : null;
            return placeFlap(rank, inside, phase, g, pointer);
        };

        const approach = (slot, g) => ({
            ...slot,
            y: Math.min(slot.y, g.frontTop - g.docH * 0.5 * slot.s - 8 * g.scale),
        });

        const write = (g, count) => {
            const {w, h, tabH, frontH, docW, docH, scale} = g;
            const pivotX = w / 2;
            const pivotY = tabH + h / 2;
            const theta = phys.front.value;
            const angle = (theta * Math.PI) / 180;
            const zoom =
                (1 + phys.lift.value * 0.012) * phys.squash.value * (0.94 + 0.06 * phys.appear);
            root.style.opacity = phys.appear < 0.999 ? phys.appear.toFixed(3) : "";

            const desk = chain(
                move(pivotX, pivotY),
                turnX(phys.rx.value),
                turnY(phys.ry.value),
                stretch(zoom, zoom),
                move(-pivotX, -pivotY)
            );

            if (self.backRef.el) {
                self.backRef.el.style.transform = toCss(desk);
                self.backRef.el.style.setProperty(
                    "--folder-label",
                    (1 - clamp((-theta - 18) / 26, 0, 1)).toFixed(3)
                );
            }

            const frontMatrix = chain(
                desk,
                move(0, tabH + h, 2 * scale),
                turnX(theta),
                move(0, -frontH)
            );
            const facing = Math.sin(angle) * 0.5 + Math.cos(angle) * 0.86;
            const light = facing / 0.86;
            const glint = clamp((light - 1) * 0.9, 0, 0.18);
            const dim = clamp((1 - light) * 0.22, 0, 0.5);

            if (self.frontRef.el) {
                self.frontRef.el.style.transform = toCss(frontMatrix);
                self.frontRef.el.style.zIndex = "40";
                self.frontRef.el.dataset.face = "outer";
                self.frontRef.el.style.setProperty("--folder-glint", glint.toFixed(3));
                self.frontRef.el.style.setProperty("--folder-dim", dim.toFixed(3));
            }

            if (self.groundRef.el) {
                self.groundRef.el.style.transform = toCss(multiply(desk, move(0, tabH + h)));
                self.groundRef.el.style.opacity = (0.75 + phys.lift.value * 0.25).toFixed(3);
            }

            const itemNodes = self._getItemNodes();
            const outs = phys.items
                .map((item, index) => [item, index])
                .filter(([item]) => item.layer === "out")
                .sort((a, b) => a[0].outOrder - b[0].outOrder)
                .map(([, index]) => index);

            phys.items.forEach((item, index) => {
                const node = itemNodes[index];
                if (!node) {
                    return;
                }
                const z = 3 * scale + item.z.value + item.hover.value * 26 * scale;
                const matrix = chain(
                    desk,
                    move(item.x.value + item.mx.value, item.y.value + item.my.value, z),
                    turnY(item.ry.value),
                    turnZ(item.r.value),
                    stretch(item.s.value, item.s.value),
                    move(-docW / 2, -docH / 2)
                );
                let layer = 10 + count - item.rank;
                if (item.layer === "inside" && phys.phase === "open" && phys.hoveredItem === index) {
                    layer = 30;
                }
                if (item.layer === "out") {
                    layer = LAYERS.out + outs.indexOf(index);
                }
                if (item.layer === "drag") {
                    layer = LAYERS.drag;
                }
                if (item.layer === "focus") {
                    layer = LAYERS.focus;
                }
                node.style.transform = toCss(matrix);
                node.style.zIndex = String(layer);
                node.style.setProperty("--folder-lift", clamp(item.hover.value, 0, 2.4).toFixed(3));
                node.style.opacity =
                    item.alpha.value < 0.995 ? Math.max(0, item.alpha.value).toFixed(3) : "";
            });
        };

        const frame = (now) => {
            phys.raf = 0;
            const g = self.geometry;
            const count = self.previewItems.length;
            const reduce = isReduced();
            const open = Boolean(self.props.isOpen);
            ensureItems(count);

            const time = now / 1000;
            const dt = phys.last ? Math.min(0.05, (now - phys.last) / 1000) : 1 / 60;
            phys.last = now;
            const zeta = reduce ? 1 : 1 - 0.72 * BOUNCE;
            const frontOmega = TAU * 2 * SPEED;
            const itemOmega = TAU * 2.1 * SPEED;
            const soft = TAU * 1.6 * SPEED;
            const phase = phaseOf(open, time);
            if (phase !== phys.phase) {
                phys.previous = phys.phase;
                phys.phase = phase;
                phys.changedAt = now;
            }
            const elapsed = (now - phys.changedAt) / 1000;
            let busy = time < phys.receiveUntil;

            const ranks = [];
            phys.items.forEach((item, index) => {
                if (item.place === "inside") {
                    ranks.push(index);
                }
            });
            const inside = ranks.length;
            ranks.forEach((index, rank) => {
                phys.items[index].rank = rank;
            });
            if (phys.focus >= 0 && phase !== "open" && phys.items[phys.focus]?.place === "inside") {
                phys.focus = -1;
            }

            const intro = phys.intro;
            if (!phys.ready) {
                intro.opening = open;
            }
            if (intro.phase === "wait" && (open || phys.hovered || phys.drag?.active)) {
                intro.phase = "done";
            }
            if (intro.phase === "run" && !intro.opening && (open || phys.drag?.active)) {
                intro.phase = "done";
            }
            const introTime = intro.phase === "run" ? time - intro.start : 0;
            const staged = intro.phase !== "done" && !intro.opening && !reduce;
            const closeAt = (0.16 + inside * 0.085 + 0.3) / SPEED;
            const holding = staged && introTime < closeAt;
            const dropAt = (rank) => (0.16 + (inside - 1 - rank) * 0.085) / SPEED;
            const introPose = (item, slot) => ({
                ...slot,
                y: slot.y - (g.h * 0.8 + g.docH * 0.5),
                r: slot.r + (item.rank % 2 ? 9 : -7),
            });
            if (intro.phase === "run") {
                busy = true;
                if (introTime > (intro.opening ? 1.4 : closeAt + 1) / SPEED) {
                    intro.phase = "done";
                }
            }
            const appear =
                intro.phase === "wait"
                    ? 0
                    : intro.phase === "run"
                      ? clamp(introTime / (0.34 / SPEED), 0, 1)
                      : 1;
            phys.appear = reduce ? 1 : 1 - Math.pow(1 - appear, 3);

            const closing = phys.previous === "open" && phase !== "open";
            const frontDelay = closing && !reduce ? (0.06 + 0.035 * inside) / SPEED : 0;
            const frontPhase = elapsed < frontDelay ? phys.previous : phase;
            const frontTarget = holding ? -42 : FLAP_ANGLES[frontPhase];

            if (!phys.ready) {
                phys.ready = true;
                const openingIntro = intro.phase !== "done" && intro.opening && !reduce;
                if (openingIntro) {
                    phys.phase = "rest";
                    phys.previous = "rest";
                }
                snap(phys.front, openingIntro ? 0 : frontTarget);
                snap(phys.anchor, staged ? 1 : 0);
                phys.items.forEach((item) => {
                    const slot = place(item.rank, inside, openingIntro ? "rest" : phase, g);
                    const target = staged ? introPose(item, slot) : slot;
                    snap(item.x, target.x);
                    snap(item.y, target.y);
                    snap(item.z, target.z);
                    snap(item.r, target.r);
                    snap(item.ry, target.ry);
                    snap(item.s, target.s);
                    snap(item.alpha, staged ? 0 : 1);
                    snap(item.hover, 0);
                    item.fresh = false;
                });
            }

            if (intro.phase === "wait" && !reduce) {
                write(g, count);
                phys.last = 0;
                return;
            }

            if (reduce) {
                snap(phys.front, frontTarget);
                snap(phys.anchor, 0);
                snap(phys.rx, 0);
                snap(phys.ry, 0);
                snap(phys.lift, 0);
                snap(phys.squash, 1);
            } else {
                busy = integrate(phys.front, frontTarget, frontOmega, zeta, dt) || busy;
                const restitution = 0.2 + 0.35 * BOUNCE;
                if (phys.front.value > 0) {
                    phys.front.value = -phys.front.value;
                    phys.front.velocity = -phys.front.velocity * restitution;
                }
                if (elapsed < frontDelay) {
                    busy = true;
                }
                busy = integrate(phys.anchor, staged ? 1 : 0, frontOmega, 1, dt) || busy;
                const engaged = phys.hovered;
                busy = integrate(phys.rx, engaged ? -phys.pointerY * 8 * TILT : 0, soft, 1, dt) || busy;
                busy = integrate(phys.ry, engaged ? phys.pointerX * 10 * TILT : 0, soft, 1, dt) || busy;
                busy = integrate(phys.lift, (phys.hovered || self.props.isHovered) && phase !== "open" ? 1 : 0, soft, 1, dt) || busy;
                busy = integrate(phys.squash, phys.pressed ? 0.975 : 1, TAU * 3.2, 0.6, dt) || busy;
            }

            const opening = phase === "open" && phys.previous !== "open";
            const drag = phys.drag?.active ? phys.drag : null;
            const hover = phys.hoveredItem;
            const hovering = !drag && hover >= 0 && phys.items[hover] ? phys.items[hover] : null;
            const lead =
                hovering && hovering.place === "inside" && phase === "open"
                    ? place(hovering.rank, inside, "open", g)
                    : null;
            const focusScale = clamp(((g.tabH + g.h) * 1.18) / g.docH, 1.2, 2.2);
            const focusY = g.tabH + g.h * 0.36;

            phys.items.forEach((item, index) => {
                if (item.fresh) {
                    const start = place(item.rank, inside, "rest", g);
                    snap(item.x, start.x);
                    snap(item.y, start.y);
                    snap(item.r, start.r);
                    item.fresh = false;
                }
                let target;
                let omega = itemOmega;
                let damping = zeta;
                let lift = 0;
                let fade = 1;
                let magnet = false;
                if (phys.focus === index) {
                    target = {x: g.w / 2, y: focusY, z: 0, r: 0, ry: 0, s: focusScale};
                    lift = 2.4;
                    item.layer = "focus";
                } else if (drag && drag.index === index) {
                    const [vx] = velocityOf(drag.samples);
                    target = {
                        x: phys.deskX + drag.grabX,
                        y: phys.deskY + drag.grabY,
                        z: 0,
                        r: clamp(vx * 0.012, -14, 14),
                        ry: 0,
                        s: drag.scale * 1.05,
                    };
                    omega = TAU * 5;
                    damping = 0.78;
                    lift = 1.4;
                    if (!item.elevated && !inPocket(item, g)) {
                        item.elevated = true;
                    }
                    item.layer = item.elevated ? "drag" : "inside";
                } else if (item.place === "out") {
                    target = {x: item.outX, y: item.outY, z: 0, r: item.outR, ry: 0, s: item.outS};
                    lift = hover === index ? 1 : 0.15;
                    magnet = hover === index;
                    item.layer = "out";
                } else {
                    const order = item.rank;
                    const delay = reduce
                        ? 0
                        : opening
                          ? (0.05 + order * 0.045) / SPEED
                          : (order * 0.03) / SPEED;
                    const active = elapsed >= delay ? phase : phys.previous;
                    target = place(item.rank, inside, active, g);
                    if (elapsed < delay) {
                        busy = true;
                    }
                    if (staged && introTime < dropAt(item.rank)) {
                        target = introPose(item, target);
                        fade = 0;
                        item.layer = "inside";
                    } else if (item.insertUntil > time) {
                        busy = true;
                        target = approach(target, g);
                        item.layer = "drag";
                        lift = 0.6;
                    } else {
                        item.insertUntil = 0;
                        item.elevated = false;
                        item.layer = "inside";
                        if (lead && active === "open") {
                            if (hover === index) {
                                target = {
                                    ...target,
                                    y: target.y - 6 * g.scale,
                                    r: target.r * 0.2,
                                    ry: 0,
                                    s: target.s * 1.05,
                                };
                                lift = 1;
                                magnet = true;
                            } else {
                                const dist = target.x - lead.x;
                                target = {
                                    ...target,
                                    x:
                                        target.x +
                                        Math.sign(dist) *
                                            12 *
                                            g.scale *
                                            Math.max(0, 1 - Math.abs(dist) / (g.w * 1.1)),
                                };
                                lift = 0.2;
                            }
                        } else if (active === "open") {
                            lift = 0.2;
                        }
                    }
                }

                if (reduce) {
                    snap(item.x, target.x);
                    snap(item.y, target.y);
                    snap(item.z, target.z);
                    snap(item.r, target.r);
                    snap(item.ry, target.ry);
                    snap(item.s, target.s);
                    snap(item.hover, lift);
                    snap(item.alpha, fade);
                    snap(item.mx, 0);
                    snap(item.my, 0);
                } else {
                    busy = integrate(item.x, target.x, omega, damping, dt) || busy;
                    busy = integrate(item.y, target.y, omega, damping, dt) || busy;
                    if (item.layer === "inside") {
                        const tiltRad = (item.r.value * Math.PI) / 180;
                        const reach =
                            ((g.docW * Math.abs(Math.sin(tiltRad)) +
                                g.docH * Math.abs(Math.cos(tiltRad))) *
                                item.s.value) /
                            2;
                        const floor = g.tabH + g.h - 2 * g.scale - reach;
                        if (item.y.value > floor) {
                            item.y.value = floor;
                            if (item.y.velocity > 0) {
                                item.y.velocity *= -0.25;
                            }
                        }
                    }
                    busy = integrate(item.z, target.z, itemOmega, zeta, dt) || busy;
                    busy = integrate(item.r, target.r, omega, damping, dt) || busy;
                    busy = integrate(item.ry, target.ry, itemOmega, zeta, dt) || busy;
                    busy = integrate(item.s, target.s, itemOmega, zeta, dt) || busy;
                    busy = integrate(item.hover, lift, itemOmega, zeta, dt) || busy;
                    busy = integrate(item.alpha, fade, TAU * 3 * SPEED, 1, dt) || busy;
                    busy = integrate(item.mx, magnet ? item.localX * 7 * g.scale : 0, soft, 0.85, dt) || busy;
                    busy = integrate(item.my, magnet ? item.localY * 7 * g.scale : 0, soft, 0.85, dt) || busy;
                }
            });

            write(g, count);
            if ((busy || drag) && !reduce) {
                phys.raf = requestAnimationFrame(frame);
            } else {
                phys.last = 0;
            }
        };

        const wake = () => {
            if (!phys.raf) {
                phys.raf = requestAnimationFrame(frame);
            }
        };

        const beginIntro = () => {
            if (phys.intro.phase !== "wait") {
                return;
            }
            phys.intro.phase = "run";
            phys.intro.start = performance.now() / 1000;
            wake();
        };

        const startDrag = (drag, g) => {
            const item = phys.items[drag.index];
            if (!item) {
                return;
            }
            drag.active = true;
            drag.grabX = item.x.value - drag.downX;
            drag.grabY = item.y.value - drag.downY;
            drag.scale = item.place === "out" ? item.outS : item.s.value;
            drag.clip = clipBounds();
            phys.suppressClick = true;
            if (phys.focus === drag.index) {
                phys.focus = -1;
            }
            item.elevated = item.place === "out" || !inPocket(item, g);
            root.dataset.dragging = "";
        };

        const drop = (drag, cancelled) => {
            const g = self.geometry;
            const item = phys.items[drag.index];
            phys.receiving = false;
            delete root.dataset.dragging;
            if (!item) {
                return;
            }
            const time = performance.now() / 1000;
            const [vx, vy] = cancelled ? [0, 0] : velocityOf(drag.samples);
            if (overFolder(phys.deskX, phys.deskY, g)) {
                const entering = item.place === "out" || item.elevated;
                item.place = "inside";
                if (entering && !isReduced()) {
                    item.insertUntil = time + 0.24 / SPEED;
                    item.insertFrom = "top";
                    phys.receiveUntil = item.insertUntil + 0.14 / SPEED;
                }
                item.elevated = false;
                syncOutside();
                return;
            }
            const clip = drag.clip ?? clipBounds();
            const halfW = (g.docW * drag.scale) / 2;
            const halfH = (g.docH * drag.scale) / 2;
            const x = phys.deskX + drag.grabX + clamp(vx, -2400, 2400) * 0.09;
            const y = phys.deskY + drag.grabY + clamp(vy, -2400, 2400) * 0.09;
            item.place = "out";
            item.elevated = true;
            const margin = 8 * g.scale;
            const reachX = halfW * 1.08 + margin;
            const reachY = halfH * 1.08 + margin;
            item.outX = clamp(x, clip.left + reachX, Math.max(clip.left + reachX, clip.right - reachX));
            item.outY = clamp(y, clip.top + reachY, Math.max(clip.top + reachY, clip.bottom - reachY));
            item.outR = clamp(
                item.r.value * 0.5 + clamp(vx, -2400, 2400) * 0.003 + DROP_TURN[drag.index % 6] * 0.6,
                -12,
                12
            );
            item.outS = drag.scale;
            phys.dropCount += 1;
            item.outOrder = phys.dropCount;
            syncOutside();
        };

        const onEnter = (event) => {
            if (event.pointerType === "touch") {
                return;
            }
            if (!phys.hovered) {
                phys.hovered = true;
                self.props.onHoverChange?.(true);
            }
            wake();
        };

        const onMove = (event) => {
            const g = self.geometry;
            const drag = phys.drag;
            if (drag && event.pointerId === drag.id) {
                const [x, y] = toDesk(event.clientX, event.clientY);
                phys.deskX = x;
                phys.deskY = y;
                const now = performance.now();
                drag.samples.push([now, x, y]);
                while (drag.samples.length > 2 && now - drag.samples[0][0] > 100) {
                    drag.samples.shift();
                }
                if (!drag.active) {
                    const threshold = event.pointerType === "touch" ? 8 : 4;
                    if (Math.hypot(event.clientX - drag.clientX, event.clientY - drag.clientY) > threshold) {
                        startDrag(drag, g);
                    }
                }
                if (drag.active) {
                    const item = phys.items[drag.index];
                    phys.receiving = Boolean(
                        item && (item.place === "out" || item.elevated) && overFolder(phys.deskX, phys.deskY, g)
                    );
                }
                wake();
            }
            if (event.pointerType === "touch") {
                return;
            }
            const box = root.getBoundingClientRect();
            if (box.width > 0 && box.height > 0) {
                phys.pointerX = clamp(((event.clientX - box.left) / box.width) * 2 - 1, -1.5, 1.5);
                phys.pointerY = clamp(((event.clientY - box.top) / box.height) * 2 - 1, -1.5, 1.5);
            }
            const target = event.target?.closest?.("[data-folder-item]");
            const index = target && root.contains(target) ? Number(target.getAttribute("data-folder-item")) : -1;
            phys.hoveredItem = index;
            if (target && index >= 0 && !phys.drag?.active) {
                const rect = target.getBoundingClientRect();
                const item = phys.items[index];
                if (item && rect.width > 0 && rect.height > 0) {
                    item.localX = clamp(((event.clientX - rect.left) / rect.width) * 2 - 1, -1, 1);
                    item.localY = clamp(((event.clientY - rect.top) / rect.height) * 2 - 1, -1, 1);
                }
            }
            if (!phys.hovered) {
                phys.hovered = true;
                self.props.onHoverChange?.(true);
            }
            wake();
        };

        const onLeave = (event) => {
            if (event.pointerType === "touch" || phys.drag?.active) {
                return;
            }
            phys.hovered = false;
            phys.pressed = false;
            phys.hoveredItem = -1;
            self.props.onHoverChange?.(false);
            wake();
        };

        const onDown = (event) => {
            if (event.button > 0) {
                return;
            }
            phys.suppressClick = false;
            const target = event.target?.closest?.("[data-folder-item]");
            if (target && root.contains(target) && !isReduced()) {
                const [x, y] = toDesk(event.clientX, event.clientY);
                phys.deskX = x;
                phys.deskY = y;
                phys.drag = {
                    index: Number(target.getAttribute("data-folder-item")),
                    id: event.pointerId,
                    clientX: event.clientX,
                    clientY: event.clientY,
                    downX: x,
                    downY: y,
                    grabX: 0,
                    grabY: 0,
                    scale: 1,
                    clip: null,
                    active: false,
                    samples: [[performance.now(), x, y]],
                };
                try {
                    target.setPointerCapture(event.pointerId);
                } catch {
                    // Ignore capture errors in synthetic test events
                }
            } else {
                phys.pressed = true;
            }
            wake();
        };

        const onUp = (event) => {
            phys.pressed = false;
            const drag = phys.drag;
            if (drag && event.pointerId === drag.id) {
                phys.drag = null;
                if (drag.active) {
                    drop(drag, event.type === "pointercancel");
                }
            }
            wake();
        };

        root.addEventListener("pointerenter", onEnter);
        root.addEventListener("pointermove", onMove);
        root.addEventListener("pointerleave", onLeave);
        root.addEventListener("pointerdown", onDown);
        window.addEventListener("pointerup", onUp);
        window.addEventListener("pointercancel", onUp);

        let observer = null;
        if (!isReduced()) {
            phys.intro.phase = "wait";
            root.style.opacity = "0";
            if (typeof IntersectionObserver === "undefined") {
                beginIntro();
            } else {
                observer = new IntersectionObserver(
                    (entries) => {
                        if (!entries.some((entry) => entry.isIntersecting)) {
                            return;
                        }
                        observer?.disconnect();
                        beginIntro();
                    },
                    {threshold: 0.1}
                );
                observer.observe(root);
            }
        }

        this._engine = {
            wake,
            consumeClick: () => {
                if (!phys.suppressClick) {
                    return false;
                }
                phys.suppressClick = false;
                return true;
            },
            interactive: (index) =>
                Boolean(self.props.isOpen || phys.items[index]?.place === "out" || phys.focus === index),
            select: (index) => {
                phys.focus = phys.focus === index ? -1 : index;
                const app = self.previewItems[index];
                if (app) {
                    self.props.onSelectApp?.(app);
                }
                wake();
            },
        };
        wake();

        this._cleanup = () => {
            cancelAnimationFrame(phys.raf);
            root.removeEventListener("pointerenter", onEnter);
            root.removeEventListener("pointermove", onMove);
            root.removeEventListener("pointerleave", onLeave);
            root.removeEventListener("pointerdown", onDown);
            window.removeEventListener("pointerup", onUp);
            window.removeEventListener("pointercancel", onUp);
            observer?.disconnect();
        };
    }

    onStageClick() {
        this.props.onActivate?.();
    }

    onStageKeyDown(ev) {
        if (ev.target !== ev.currentTarget) {
            return;
        }
        if (ev.key === "Enter" || ev.key === " ") {
            ev.preventDefault();
            this.props.onActivate?.();
        }
    }

    onItemClick(index, ev) {
        if (!this._engine) {
            return;
        }
        if (this._engine.consumeClick()) {
            ev.stopPropagation();
            return;
        }
        if (!this._engine.interactive(index)) {
            return;
        }
        ev.stopPropagation();
        this._engine.select(index);
    }

    onItemKeyDown(index, ev) {
        if (!this.isItemInteractive(index)) {
            return;
        }
        if (ev.key === "Enter" || ev.key === " ") {
            ev.preventDefault();
            ev.stopPropagation();
            this._engine?.select(index);
        }
    }
}

AlterShelfFolder.template = "alter3d_workspace_ui.AlterShelfFolder";
AlterShelfFolder.props = {
    category: {type: Object},
    size: {type: Number},
    isOpen: {type: Boolean},
    isHovered: {type: Boolean, optional: true},
    pinned: {type: Boolean},
    theme: {type: String},
    disableAnimations: {type: Boolean, optional: true},
    onHoverChange: {type: Function, optional: true},
    onActivate: {type: Function, optional: true},
    onSelectApp: {type: Function, optional: true},
};

// =========================================================================
// 3. DOCK MAGNIFICATION & HOP ENGINE (Ported from vendor/Dock.jsx)
// =========================================================================
const DOCK_EDGE = 12;
const DOCK_HOP = 0.4;
const DOCK_HOP_TIME = 0.38;
const DOCK_BASE = 48;
const DOCK_MAGNIFICATION = 67;
const DOCK_DISTANCE = 140;
const DOCK_PANEL_HEIGHT = 66;
const DOCK_GAP = 9;
const DOCK_ROUNDNESS = 0.56;
const DOCK_SPRING = {mass: 0.1, stiffness: 150, damping: 12};

const DOCK_THEMES = {
    dark: {
        "--dock-panel": "#19151f",
        "--dock-panel-edge": "rgba(255, 255, 255, 0.08)",
        "--dock-panel-highlight": "transparent",
        "--dock-panel-shadow": "0 22px 44px -20px rgba(0, 0, 0, 0.8), 0 6px 16px -8px rgba(0, 0, 0, 0.5)",
        "--dock-tile": "transparent",
        "--dock-tile-edge": "transparent",
        "--dock-tile-highlight": "transparent",
        "--dock-tile-shadow": "none",
        "--dock-ink": "#f4f4f5",
        "--dock-label": "#24202c",
        "--dock-label-ink": "#f4f4f5",
        "--dock-dot": "#83acff",
        "--dock-press": "brightness(0.75)",
    },
    light: {
        "--dock-panel": "#f0edf5",
        "--dock-panel-edge": "rgba(24, 24, 27, 0.08)",
        "--dock-panel-highlight": "transparent",
        "--dock-panel-shadow": "0 22px 44px -22px rgba(24, 24, 27, 0.3), 0 6px 16px -10px rgba(24, 24, 27, 0.16)",
        "--dock-tile": "transparent",
        "--dock-tile-edge": "transparent",
        "--dock-tile-highlight": "transparent",
        "--dock-tile-shadow": "none",
        "--dock-ink": "#27272a",
        "--dock-label": "#ffffff",
        "--dock-label-ink": "#18181b",
        "--dock-dot": "#335b9b",
        "--dock-press": "brightness(0.9)",
    },
};

export class AlterShelfDock extends Component {
    setup() {
        this.rootRef = useRef("root");
        this.state = useState({
            fit: 1,
        });
        this._wake = null;
        this._actions = null;
        this._cleanup = null;
        this._ro = null;

        onMounted(() => {
            this._mountResize();
            this._mountPhysics();
        });

        onPatched(() => {
            this._measureFit();
            this._wake?.();
        });

        onWillUnmount(() => {
            this._ro?.disconnect();
            this._ro = null;
            this._cleanup?.();
            this._cleanup = null;
            this._wake = null;
            this._actions = null;
        });
    }

    get isVertical() {
        return this.props.orientation === "vertical";
    }

    get totalLength() {
        const count = (this.props.items || []).length;
        return (
            count * DOCK_BASE +
            DOCK_GAP * Math.max(0, count - 1) +
            (DOCK_PANEL_HEIGHT - DOCK_BASE) +
            (DOCK_MAGNIFICATION - DOCK_BASE)
        );
    }

    get basePx() {
        return DOCK_BASE * this.state.fit;
    }

    get peakPx() {
        return DOCK_MAGNIFICATION * this.state.fit;
    }

    get thicknessPx() {
        return DOCK_PANEL_HEIGHT * this.state.fit;
    }

    get gapPx() {
        return DOCK_GAP * this.state.fit;
    }

    get distancePx() {
        return DOCK_DISTANCE * this.state.fit;
    }

    get rootStyle() {
        const tokens = DOCK_THEMES[this.props.theme === "light" ? "light" : "dark"];
        const vars = {
            ...tokens,
            "--dock-accent": "#166fff",
            "--dock-base": `${this.basePx}px`,
            "--dock-thickness": `${this.thicknessPx}px`,
            "--dock-gap": `${this.gapPx}px`,
            "--dock-pad": `${(this.thicknessPx - this.basePx) / 2}px`,
            "--dock-reach": `${this.peakPx - this.basePx}px`,
            "--dock-round": DOCK_ROUNDNESS,
        };
        return Object.entries(vars)
            .map(([k, v]) => `${k}:${v}`)
            .join(";");
    }

    _measureFit() {
        const root = this.rootRef.el;
        if (!root) {
            return;
        }
        const host = root.offsetParent || document.documentElement;
        const rawSpan = this.isVertical
            ? host.clientHeight || window.innerHeight - 64
            : host.clientWidth || window.innerWidth;
        const room = rawSpan - DOCK_EDGE * 2;
        const len = this.totalLength;
        const next = len > 0 ? Math.min(1, Math.max(0.4, room / len)) : 1;
        const rounded = Math.round(next * 1000) / 1000;
        if (Math.abs(rounded - this.state.fit) > 0.002) {
            this.state.fit = rounded;
        }
    }

    _mountResize() {
        const root = this.rootRef.el;
        if (!root) {
            return;
        }
        this._measureFit();
        const host = root.offsetParent || document.documentElement;
        if (typeof ResizeObserver !== "undefined") {
            this._ro = new ResizeObserver(() => this._measureFit());
            this._ro.observe(host);
        }
    }

    _getItemNodes() {
        const root = this.rootRef.el;
        if (!root) {
            return [];
        }
        return Array.from(root.querySelectorAll(".dock-item"));
    }

    _mountPhysics() {
        const root = this.rootRef.el;
        if (!root) {
            return;
        }
        const self = this;
        const isReduced = () =>
            Boolean(self.props.disableAnimations) ||
            (typeof window !== "undefined" &&
                window.matchMedia?.("(prefers-reduced-motion: reduce)").matches) ||
            document.documentElement?.dataset?.alterMotion === "none";

        const motion = new Map();
        const pointer = {x: 0, y: 0, inside: false};
        let focused = -1;
        let lastBase = self.basePx;
        let raf = 0;
        let last = 0;
        let alive = true;

        const entry = (index) => {
            let st = motion.get(index);
            if (!st) {
                st = {
                    size: self.basePx,
                    velocity: 0,
                    lift: 0,
                    rise: 0,
                    launch: 0,
                    gravity: 0,
                    hopping: false,
                    drawn: "",
                    node: null,
                };
                motion.set(index, st);
            }
            return st;
        };

        const tick = (now) => {
            raf = 0;
            if (!alive) {
                return;
            }
            const reduce = isReduced();
            const base = self.basePx;
            const peak = self.peakPx;
            const gap = self.gapPx;
            const dist = Math.max(1, self.distancePx);
            const items = self.props.items || [];
            const dt = Math.min(1 / 30, Math.max(0.001, (now - last) / 1000));
            last = now;

            if (base !== lastBase && lastBase > 0) {
                const ratio = base / lastBase;
                motion.forEach((st) => {
                    st.size *= ratio;
                    st.velocity *= ratio;
                });
                lastBase = base;
            }

            const vertical = self.isVertical;
            const rect = root.getBoundingClientRect();
            const center = vertical ? rect.top + rect.height / 2 : rect.left + rect.width / 2;
            const spans = items.map(() => base);
            let cursor = -(spans.reduce((s, v) => s + v, 0) + gap * Math.max(0, spans.length - 1)) / 2;
            const rest = spans.map((span) => {
                const mid = cursor + span / 2;
                cursor += span + gap;
                return mid;
            });

            let focus = null;
            if (pointer.inside) {
                focus = (vertical ? pointer.y : pointer.x) - center;
            } else if (rest[focused] !== undefined) {
                focus = rest[focused];
            }

            const steps = Math.max(1, Math.ceil(dt * 240));
            const h = dt / steps;
            const k = DOCK_SPRING.stiffness / DOCK_SPRING.mass;
            const c = DOCK_SPRING.damping / DOCK_SPRING.mass;
            const nodes = self._getItemNodes();
            let moving = false;

            items.forEach((_, index) => {
                const node = nodes[index];
                if (!node) {
                    return;
                }
                const st = entry(index);
                const reach = focus === null ? 1 : Math.abs(focus - rest[index]) / dist;
                const target =
                    base + (peak - base) * (reach < 1 ? Math.pow(Math.cos((reach * Math.PI) / 2), 2) : 0);

                if (reduce) {
                    st.size = target;
                    st.velocity = 0;
                    st.lift = 0;
                    st.hopping = false;
                    node.removeAttribute("data-hop");
                } else {
                    for (let i = 0; i < steps; i++) {
                        st.velocity = (st.velocity + h * k * (target - st.size)) / (1 + h * c + h * h * k);
                        st.size += st.velocity * h;
                        if (!st.hopping) {
                            continue;
                        }
                        st.rise -= st.gravity * h;
                        st.lift += st.rise * h;
                        if (st.lift > 0) {
                            continue;
                        }
                        st.lift = 0;
                        st.rise *= -0.36;
                        if (st.rise < st.launch * 0.2) {
                            st.rise = 0;
                            st.hopping = false;
                            node.removeAttribute("data-hop");
                        }
                    }
                }

                if (Math.abs(st.velocity) < 0.01 && Math.abs(target - st.size) < 0.01) {
                    st.size = target;
                    st.velocity = 0;
                } else {
                    moving = true;
                }
                if (st.hopping) {
                    moving = true;
                }

                const size = Math.max(1, st.size);
                const drawn = `${size.toFixed(2)} ${st.lift.toFixed(2)}`;
                if (drawn === st.drawn && node === st.node) {
                    return;
                }
                st.drawn = drawn;
                st.node = node;
                const lift = -st.lift;
                const tile = node.querySelector(".dock-tile");
                node.style.width = `${size}px`;
                node.style.height = `${size}px`;
                if (tile) {
                    tile.style.transform = vertical
                        ? `translate(${st.lift}px, 0) scale(${size / base})`
                        : `translate(0, ${lift}px) scale(${size / base})`;
                }
            });

            if (moving) {
                raf = requestAnimationFrame(tick);
            }
        };

        const wake = () => {
            if (raf || !alive) {
                return;
            }
            last = performance.now();
            raf = requestAnimationFrame(tick);
        };

        const onMove = (event) => {
            pointer.x = event.clientX;
            pointer.y = event.clientY;
            pointer.inside = true;
            wake();
        };

        const onLeave = () => {
            pointer.inside = false;
            wake();
        };

        root.addEventListener("pointerenter", onMove);
        root.addEventListener("pointermove", onMove);
        root.addEventListener("pointerdown", onMove);
        root.addEventListener("pointerleave", onLeave);
        root.addEventListener("pointercancel", onLeave);

        this._wake = wake;
        this._actions = {
            hop: (index) => {
                const nodes = self._getItemNodes();
                const node = nodes[index];
                if (isReduced() || !node) {
                    return;
                }
                const st = entry(index);
                if (st.hopping) {
                    return;
                }
                const height = st.size * DOCK_HOP;
                st.gravity = (8 * height) / (DOCK_HOP_TIME * DOCK_HOP_TIME);
                st.launch = (st.gravity * DOCK_HOP_TIME) / 2;
                st.rise = st.launch;
                st.hopping = true;
                node.setAttribute("data-hop", "");
                wake();
            },
            focus: (index) => {
                focused = index;
                wake();
            },
        };

        wake();

        this._cleanup = () => {
            alive = false;
            cancelAnimationFrame(raf);
            root.removeEventListener("pointerenter", onMove);
            root.removeEventListener("pointermove", onMove);
            root.removeEventListener("pointerdown", onMove);
            root.removeEventListener("pointerleave", onLeave);
            root.removeEventListener("pointercancel", onLeave);
        };
    }

    onItemClick(item, index) {
        this._actions?.hop(index);
        this.props.onSelectCategory?.(item);
    }

    onItemFocus(index, ev) {
        if (ev.currentTarget?.matches?.(":focus-visible")) {
            this._actions?.focus(index);
        }
    }

    onItemBlur() {
        this._actions?.focus(-1);
    }

    onItemKeyDown(index, ev) {
        const nodes = this._getItemNodes();
        if (!nodes.length) {
            return;
        }
        let next;
        const prevKey = this.isVertical ? "ArrowUp" : "ArrowLeft";
        const nextKey = this.isVertical ? "ArrowDown" : "ArrowRight";
        if (ev.key === prevKey || ev.key === "ArrowLeft") {
            next = (index - 1 + nodes.length) % nodes.length;
        } else if (ev.key === nextKey || ev.key === "ArrowRight") {
            next = (index + 1) % nodes.length;
        } else if (ev.key === "Home") {
            next = 0;
        } else if (ev.key === "End") {
            next = nodes.length - 1;
        }
        if (next === undefined) {
            return;
        }
        ev.preventDefault();
        nodes[next]?.focus();
    }
}

AlterShelfDock.template = "alter3d_workspace_ui.AlterShelfDock";
AlterShelfDock.props = {
    items: {type: Array},
    theme: {type: String},
    orientation: {type: String, optional: true},
    disableAnimations: {type: Boolean, optional: true},
    onSelectCategory: {type: Function, optional: true},
};

// =========================================================================
// 4. OPEN SHELF LAUNCHER SHELL COMPONENT
// =========================================================================
export class OpenShelfLauncher extends Component {
    setup() {
        this.uiState = useService("alter3d_ui_state");
        this.sharedState = useState(this.uiState.state);
        this.menuService = useService("menu");
        this.searchRef = useRef("searchInput");

        this.state = useState({
            selectedCategoryKey: this.sharedState.launcherCategoryKey || null,
            hoveredCategoryKey: null,
            query: this.sharedState.launcherQuery || "",
            viewportWidth: typeof window !== "undefined" ? window.innerWidth : 1440,
        });

        this.boundOnDockSelect = this.onDockSelectCategory.bind(this);
        this.boundOnSelectApp = this.onSelectApp.bind(this);

        this._onResize = () => {
            this.state.viewportWidth = window.innerWidth;
        };

        this._onKeyDown = (ev) => {
            if (!this.sharedState.launcherOpen) {
                return;
            }
            if (ev.key === "/" && document.activeElement !== this.searchRef.el && !ev.ctrlKey && !ev.metaKey) {
                ev.preventDefault();
                this.searchRef.el?.focus();
                return;
            }
            if (ev.key === "Escape") {
                ev.preventDefault();
                if (this.state.query) {
                    this._setQuery("");
                } else if (this.state.selectedCategoryKey) {
                    this._setCategory(null);
                } else if (this.state.hoveredCategoryKey) {
                    this.state.hoveredCategoryKey = null;
                } else {
                    this.uiState.toggleLauncher(false);
                }
            }
        };

        onMounted(() => {
            window.addEventListener("resize", this._onResize, {passive: true});
            window.addEventListener("keydown", this._onKeyDown);
        });

        onWillUnmount(() => {
            window.removeEventListener("resize", this._onResize);
            window.removeEventListener("keydown", this._onKeyDown);
        });
    }

    _setQuery(next) {
        this.state.query = next;
        if (this.searchRef.el && this.searchRef.el.value !== next) {
            this.searchRef.el.value = next;
        }
        this.uiState.setLauncherViewState?.({query: next});
    }

    _setCategory(catKey) {
        this.state.selectedCategoryKey = catKey;
        this.uiState.setLauncherViewState?.({categoryKey: catKey});
    }

    get isOpen() {
        return Boolean(this.sharedState.launcherOpen);
    }

    get surfaceTone() {
        return this.sharedState.surfaceTone || "dark";
    }

    get isReducedMotion() {
        return Boolean(this.sharedState.reducedMotion || this.sharedState.animationLevel === "none");
    }

    get folderScale() {
        const w = this.state.viewportWidth;
        if (w <= 380) {
            return 0.37;
        }
        if (w <= 650) {
            return 0.42;
        }
        if (w <= 1040) {
            return 0.76;
        }
        return 1.3;
    }

    get columnsPerRow() {
        return this.state.viewportWidth <= 1040 ? 2 : 3;
    }

    get categories() {
        const raw = this.sharedState.launcherCategories || [];
        const cats = raw
            .filter((cat) => Array.isArray(cat.items) && cat.items.length > 0)
            .map((cat) => {
                const key = cat.key || cat.id || cat.label;
                const items = cat.items.map((app) => ({
                    ...app,
                    key: app.key || app.id || app.label,
                    stampSrc: stampUriFor(app),
                    categoryLabel: cat.label,
                    categoryKey: key,
                }));
                const markKey = cat.mark || CATEGORY_DEFAULT_MARK[key] || items[0]?.key || "apps";
                return {
                    key,
                    label: cat.label,
                    markSrc: stampUriFor(markKey),
                    items,
                    previewPapers: items.slice(0, 3),
                };
            });

        const nativeApps = this.menuService?.getApps?.() || [];
        if (nativeApps.length && cats.length) {
            const NATIVE_ROOT_MAP = {
                "account.menu_finance": {cat: "finance_governance", icon: "invoicing"},
                "stock.menu_stock_root": {cat: "production", icon: "inventory"},
                "mrp.menu_mrp_root": {cat: "production", icon: "molds"},
                "purchase.menu_purchase_root": {cat: "finance_governance", icon: "purchase"},
                "maintenance.menu_maintenance_title": {cat: "operations", icon: "maintenance"},
                "base.menu_management": {cat: "parametres", icon: "apps"},
                "spreadsheet_dashboard.spreadsheet_dashboard_menu_root": {
                    cat: "rapports",
                    icon: "analytics",
                },
            };
            const existingMenuIds = new Set(cats.flatMap((c) => c.items.map((i) => Number(i.menu_id || 0))));
            const existingKeys = new Set(cats.flatMap((c) => c.items.map((i) => String(i.key || ""))));

            for (const nativeApp of nativeApps) {
                const spec = NATIVE_ROOT_MAP[nativeApp.xmlid];
                if (!spec) {
                    continue;
                }
                const syntheticKey = `native_${nativeApp.xmlid.replace(/\./g, "_")}`;
                if (existingMenuIds.has(Number(nativeApp.id)) || existingKeys.has(syntheticKey)) {
                    continue;
                }
                const targetCat = cats.find((c) => c.key === spec.cat);
                if (!targetCat) {
                    continue;
                }
                const dupLabel = targetCat.items.some(
                    (it) =>
                        String(it.label || "").trim().toLowerCase() ===
                        String(nativeApp.name || "").trim().toLowerCase()
                );
                const resolvedLabel =
                    dupLabel && nativeApp.xmlid === "stock.menu_stock_root"
                        ? _t("Warehouse")
                        : dupLabel
                          ? null
                          : nativeApp.name;
                if (!resolvedLabel) {
                    continue;
                }
                targetCat.items.push({
                    key: syntheticKey,
                    id: syntheticKey,
                    label: resolvedLabel,
                    menu_id: nativeApp.id,
                    xmlid: nativeApp.xmlid,
                    stampSrc: stampUriFor(spec.icon),
                    categoryLabel: targetCat.label,
                    categoryKey: targetCat.key,
                });
                targetCat.previewPapers = targetCat.items.slice(0, 3);
            }
        }
        return cats;
    }

    get dockItems() {
        return this.categories.map((cat) => ({
            key: cat.key,
            label: cat.label,
            markSrc: cat.markSrc,
            active: this.state.selectedCategoryKey === cat.key,
            category: cat,
        }));
    }

    get categoryRows() {
        const cats = this.categories;
        const perRow = this.columnsPerRow;
        const rows = [];
        for (let i = 0; i < cats.length; i += perRow) {
            const slice = cats.slice(i, i + perRow);
            const selectedInRow = slice.find((c) => c.key === this.state.selectedCategoryKey) || null;
            rows.push({
                rowIndex: i,
                categories: slice,
                selectedCategory: selectedInRow,
            });
        }
        return rows;
    }

    get trimmedQuery() {
        return String(this.state.query || "").trim().toLowerCase();
    }

    get searchResults() {
        const q = this.trimmedQuery;
        if (!q) {
            return [];
        }
        const results = [];
        const seen = new Set();
        for (const cat of this.categories) {
            for (const app of cat.items) {
                const hay = `${app.label} ${cat.label} ${app.key} ${app.res_model || ""}`.toLowerCase();
                if (hay.includes(q) && !seen.has(app.key)) {
                    seen.add(app.key);
                    results.push(app);
                }
            }
        }
        return results;
    }

    get uiLabels() {
        return {
            title: _t("Apps"),
            searchPlaceholder: _t("Search apps"),
            noResults: _t("No results"),
            close: _t("Close"),
            backToErp: _t("Back to ERP"),
            launcherAria: _t("App launcher"),
        };
    }

    isCategoryOpen(catKey) {
        return this.state.selectedCategoryKey === catKey;
    }

    isCategoryHovered(catKey) {
        return this.state.hoveredCategoryKey === catKey && this.state.selectedCategoryKey !== catKey;
    }

    onFolderHoverChange(catKey, isHovered) {
        if (isHovered) {
            this.state.hoveredCategoryKey = catKey;
        } else if (this.state.hoveredCategoryKey === catKey) {
            this.state.hoveredCategoryKey = null;
        }
    }

    onFolderActivate(cat) {
        const next = this.state.selectedCategoryKey === cat.key ? null : cat.key;
        this._setCategory(next);
    }

    onCloseCategory() {
        this._setCategory(null);
    }

    onSearchInput(ev) {
        this._setQuery(ev.target.value);
    }

    onSelectApp(app) {
        this._setQuery("");
        this._setCategory(null);
        this.state.hoveredCategoryKey = null;
        this.uiState.openRoute(app);
    }

    onDockSelectCategory(dockItem) {
        const catKey = dockItem?.key;
        if (!catKey) {
            return;
        }
        this._setQuery("");
        this._setCategory(catKey);
        requestAnimationFrame(() => {
            document.getElementById(`${catKey}-apps`)?.scrollIntoView({block: "nearest"});
        });
    }

    onCloseLauncher() {
        this.uiState.toggleLauncher(false);
    }
}

OpenShelfLauncher.template = "alter3d_workspace_ui.OpenShelfLauncher";
OpenShelfLauncher.components = {AlterShelfFolder, AlterShelfDock, AnimatedList};
OpenShelfLauncher.props = {};

registry.category("main_components").add("AlterOpenShelfLauncher", {
    Component: OpenShelfLauncher,
});
