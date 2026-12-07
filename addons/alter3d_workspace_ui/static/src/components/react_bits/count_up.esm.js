/* License LGPL-3.0 or later; Odometer CountUp adapted from React Bits (MIT, static/src/licenses/01-React-Bits-MIT.md). */

import {Component, onMounted, onPatched, onWillUnmount, onWillUpdateProps, useRef, useState} from "@odoo/owl";

const CELL = 1.2;
const STAGGER = 0.07;
const UNITS = [
    [1e12, "T"],
    [1e9, "B"],
    [1e6, "M"],
    [1e3, "K"],
];

let nextCountUpUid = 1;

const clamp01 = (v) => Math.min(1, Math.max(0, v));
const smooth = (edge0, edge1, value) => {
    const t = clamp01((value - edge0) / (edge1 - edge0));
    return t * t * (3 - 2 * t);
};
const mod10 = (v) => ((v % 10) + 10) % 10;

const makeSpring = (overshoot) => {
    const log = Math.log(Math.min(0.5, Math.max(0.001, overshoot)));
    const zeta = -log / Math.sqrt(Math.PI * Math.PI + log * log);
    const damped = Math.PI / 0.52;
    const natural = damped / Math.sqrt(1 - zeta * zeta);
    const raw = (t) =>
        1 - Math.exp(-zeta * natural * t) * (Math.cos(damped * t) + ((zeta * natural) / damped) * Math.sin(damped * t));
    const residual = 1 - raw(1);
    return (t) => (t >= 1 ? 1 : raw(t) + residual * t * t * t);
};

const EASINGS = {
    linear: (t) => clamp01(t),
    easeOut: (t) => 1 - Math.pow(1 - clamp01(t), 3),
    expo: (t) => (t >= 1 ? 1 : (1 - Math.pow(2, -10 * t)) / (1 - Math.pow(2, -10))),
    spring: makeSpring(0.06),
};

const getDecimalPlaces = (num) => {
    if (!Number.isFinite(num)) {
        return 0;
    }
    const str = num.toString();
    if (str.includes(".")) {
        const dec = str.split(".")[1];
        if (parseInt(dec, 10) !== 0) {
            return Math.min(4, dec.length);
        }
    }
    return 0;
};

const unitFor = (value) => UNITS.find(([size]) => Math.abs(value) >= size * 0.9995) || [1, ""];

const scaleFor = (value, compact, decimals, places) => {
    if (!compact) {
        return {size: 1, label: "", digits: places};
    }
    const [size, label] = unitFor(value);
    const digits = decimals ?? (label ? (Math.abs(value) / size < 100 ? 1 : 0) : places);
    return {size, label, digits};
};

const splitNumber = (value, digits, size) => {
    const safe = Number.isFinite(value) ? value : 0;
    const fixed = (Math.abs(safe) / size).toFixed(digits);
    const [int, frac = ""] = fixed.split(".");
    return {negative: safe < 0 && Number(fixed) !== 0, int, frac};
};

const groupInt = (int, separator) => (separator ? int.replace(/\B(?=(\d{3})+(?!\d))/g, separator) : int);

export function resolveLocaleTag(explicitLocale) {
    if (explicitLocale) {
        return String(explicitLocale).replace("_", "-");
    }
    const docLang = (typeof document !== "undefined" && document.documentElement?.lang) || "";
    if (docLang.toLowerCase().startsWith("fr")) {
        return "fr-FR";
    }
    return "en-US";
}

export function resolveNumericParts(value, opts = {}) {
    const locale = resolveLocaleTag(opts.locale);
    const isFrench = locale.toLowerCase().startsWith("fr");
    const kind = opts.kind || (opts.currency ? "money" : "number");
    const currency = opts.currency || "DZD";
    const digits =
        opts.decimals !== undefined && opts.decimals !== null
            ? Math.max(0, Number(opts.decimals))
            : opts.precision !== undefined && opts.precision !== null
              ? Math.max(0, Number(opts.precision))
              : getDecimalPlaces(value);

    const numOpts = {minimumFractionDigits: digits, maximumFractionDigits: digits};
    let separator = opts.separator;
    let decimalSeparator = opts.decimalSeparator;
    try {
        const sampleParts = new Intl.NumberFormat(locale, {
            minimumFractionDigits: 1,
            maximumFractionDigits: 1,
        }).formatToParts(10000.1);
        if (separator === undefined) {
            separator = sampleParts.find((p) => p.type === "group")?.value ?? (isFrench ? "\u00a0" : ",");
        }
        if (decimalSeparator === undefined) {
            decimalSeparator = sampleParts.find((p) => p.type === "decimal")?.value ?? (isFrench ? "," : ".");
        }
    } catch {
        if (separator === undefined) {
            separator = isFrench ? "\u00a0" : ",";
        }
        if (decimalSeparator === undefined) {
            decimalSeparator = isFrench ? "," : ".";
        }
    }
    if (separator && /^[\s\u202f\u00a0]+$/.test(separator)) {
        separator = "\u00a0";
    }

    let prefix = opts.prefix ?? "";
    let suffix = opts.suffix ?? "";
    if (opts.prefix === undefined && opts.suffix === undefined && kind !== "number") {
        if (kind === "money" || kind === "currency") {
            suffix = `\u00a0${currency}`;
        } else if (kind === "percent") {
            suffix = isFrench ? "\u00a0%" : "%";
        } else if (kind === "kg") {
            suffix = "\u00a0kg";
        } else if (kind === "g") {
            suffix = "\u00a0g";
        } else if (kind === "temp") {
            suffix = "\u00a0°C";
        } else if (kind === "hours") {
            suffix = "\u00a0h";
        } else {
            try {
                const fullOpts =
                    kind === "money"
                        ? {...numOpts, style: "currency", currency, currencyDisplay: "code"}
                        : numOpts;
                const exact = new Intl.NumberFormat(locale, fullOpts).format(value);
                const formatted = new Intl.NumberFormat(locale, numOpts).format(value);
                const pos = exact.indexOf(formatted);
                if (pos >= 0) {
                    prefix = exact.slice(0, pos);
                    suffix = exact.slice(pos + formatted.length);
                }
            } catch {
                // Keep defaults
            }
        }
    }

    return {locale, digits, separator, decimalSeparator, prefix, suffix};
}

export function buildRollModel(a, b, spin, {compact, decimals, places, separator, decimalSeparator}) {
    const {size, label, digits} = scaleFor(b, compact, decimals, places);
    const pa = splitNumber(a, digits, size);
    const pb = splitNumber(b, digits, size);
    const length = Math.max(pa.int.length, pb.int.length);
    const slots = [];
    const columns = [];
    if (pa.negative || pb.negative) {
        slots.push({
            slotIndex: slots.length,
            isChar: true,
            char: "-",
            enter: !pa.negative,
            leave: !pb.negative,
        });
    }
    const digitAt = (parts, place) => {
        if (place < 0) {
            return Number(parts.frac[-place - 1]);
        }
        const index = parts.int.length - 1 - place;
        return index >= 0 ? Number(parts.int[index]) : null;
    };
    for (let place = length - 1; place >= -digits; place--) {
        if (place === -1) {
            slots.push({
                slotIndex: slots.length,
                isChar: true,
                char: decimalSeparator,
                enter: false,
                leave: false,
            });
        }
        const start = digitAt(pa, place);
        const end = digitAt(pb, place);
        const column = {
            slotIndex: slots.length,
            isChar: false,
            index: columns.length,
            place,
            from: start ?? 0,
            to: end ?? 0,
            enter: start === null,
            leave: end === null,
            cells: [-1, 0, 1, 2].map((off) => ({off, digit: String(mod10((start ?? 0) + off))})),
        };
        slots.push(column);
        columns.push(column);
        if (separator && place > 0 && place % 3 === 0) {
            slots.push({
                slotIndex: slots.length,
                isChar: true,
                char: separator,
                follow: column.index,
                enter: false,
                leave: false,
            });
        }
    }
    const up = spin || b >= a;
    columns.forEach((column, index) => {
        const rank = columns.length - 1 - index;
        const base = up ? mod10(column.to - column.from) : -mod10(column.from - column.to);
        const turns = spin
            ? Math.max(1, 3 - rank)
            : Math.min(Math.floor(Math.abs(b - a) / (size * Math.pow(10, column.place + 1))), Math.max(0, 3 - rank));
        column.delta = base + (up ? 10 : -10) * turns;
    });
    return {slots, columns, label};
}

export class AlterCountUp extends Component {
    setup() {
        this.uid = `alter-cu-${nextCountUpUid++}`;
        this.rootRef = useRef("root");
        this.liveRef = useRef("live");
        this.countTextRef = useRef("countText");
        this.svgRef = useRef("svg");

        this._raf = 0;
        this._delayTimer = 0;
        this._mounted = false;
        this._running = false;
        this._started = false;
        this._inView = this.triggerMode === "load";
        this._currentVal = this.startValue;
        this._lastTarget = this.endValue;
        this._lastReplayKey = this.props.replayKey;
        this._observer = null;
        this._needsAnimate = false;

        this._mediaQuery =
            typeof window !== "undefined" && window.matchMedia
                ? window.matchMedia("(prefers-reduced-motion: reduce)")
                : null;
        this._reduced = Boolean(this._mediaQuery && this._mediaQuery.matches);
        this._onMediaChange = (ev) => {
            this._reduced = Boolean(ev.matches);
            this.state.reduced = this._reduced;
            if (this._isReduced()) {
                this._stopTimers();
                this._currentVal = this.endValue;
                this.state.settled = true;
                this._applyStaticFinal();
            }
        };

        this.state = useState({
            playId: 0,
            playFrom: this.startValue,
            playTo: this.endValue,
            playSpin: false,
            reduced: this._reduced,
            settled: this._isReduced() || (this.startValue === 0 && this.endValue === 0),
        });

        onMounted(() => {
            this._mounted = true;
            if (this._mediaQuery?.addEventListener) {
                this._mediaQuery.addEventListener("change", this._onMediaChange);
            }
            if (this._isReduced() || (this.startValue === this.endValue && this.endValue === 0)) {
                this._currentVal = this.endValue;
                this._started = true;
                this.state.settled = true;
                this._applyStaticFinal();
                return;
            }
            if (this.triggerMode === "load" || typeof IntersectionObserver === "undefined") {
                this._inView = true;
                this._triggerInitialPlay();
            } else if (this.rootRef.el) {
                this._observer = new IntersectionObserver(
                    (entries) => {
                        if (entries.some((e) => e.isIntersecting)) {
                            this._inView = true;
                            this._observer?.disconnect();
                            this._observer = null;
                            this._triggerInitialPlay();
                        }
                    },
                    {threshold: 0.05}
                );
                this._observer.observe(this.rootRef.el);
            }
        });

        onWillUpdateProps((nextProps) => {
            const nextEnd = this._computeEndValue(nextProps);
            const nextStart = this._computeStartValue(nextProps);
            const targetChanged = nextEnd !== this._lastTarget;
            const replayChanged = nextProps.replayKey !== undefined && nextProps.replayKey !== this._lastReplayKey;
            const disabledChanged = Boolean(nextProps.disableAnimations) !== Boolean(this.props.disableAnimations);
            this._lastTarget = nextEnd;
            this._lastReplayKey = nextProps.replayKey;

            const willBeReduced =
                Boolean(nextProps.disableAnimations) ||
                this._reduced ||
                (typeof document !== "undefined" && document.documentElement?.dataset?.alterMotion === "none");

            if (willBeReduced) {
                this._stopTimers();
                this._currentVal = nextEnd;
                this.state.playFrom = nextEnd;
                this.state.playTo = nextEnd;
                this.state.playSpin = false;
                this.state.settled = true;
                return;
            }
            if (targetChanged || replayChanged || disabledChanged) {
                if (replayChanged) {
                    this._inView = true;
                    this._started = true;
                    this._observer?.disconnect();
                    this._observer = null;
                }
                if (nextEnd === 0 && nextStart === 0) {
                    this._stopTimers();
                    this._currentVal = 0;
                    this.state.playFrom = 0;
                    this.state.playTo = 0;
                    this.state.playSpin = false;
                    this.state.settled = true;
                    return;
                }
                if (this._inView) {
                    const fromVal = replayChanged || disabledChanged ? nextStart : this._currentVal;
                    this._startPlay(fromVal, nextEnd, false);
                } else {
                    this.state.playTo = nextEnd;
                }
            }
        });

        onPatched(() => {
            if (this._needsAnimate) {
                this._needsAnimate = false;
                this._runRollOrCountAnimation();
            } else if (this.state.settled && !this._running) {
                this._applyStaticFinal();
                this._applySettledRollDOM();
            }
        });

        onWillUnmount(() => {
            this._mounted = false;
            this._stopTimers();
            this._observer?.disconnect();
            this._observer = null;
            if (this._mediaQuery?.removeEventListener) {
                this._mediaQuery.removeEventListener("change", this._onMediaChange);
            }
        });
    }

    _stopTimers() {
        cancelAnimationFrame(this._raf);
        this._raf = 0;
        window.clearTimeout(this._delayTimer);
        this._delayTimer = 0;
        this._running = false;
    }

    _isReduced() {
        return (
            Boolean(this.state?.reduced) ||
            this._reduced ||
            Boolean(this.props.disableAnimations) ||
            (typeof document !== "undefined" && document.documentElement?.dataset?.alterMotion === "none")
        );
    }

    _rawTarget(props = this.props) {
        const val = props.to !== undefined ? props.to : props.value;
        const n = Number(val ?? 0);
        return Number.isFinite(n) ? n : 0;
    }

    _computeStartValue(props = this.props) {
        const from = Number(props.from ?? 0);
        const to = this._rawTarget(props);
        return props.direction === "down" ? to : from;
    }

    _computeEndValue(props = this.props) {
        const from = Number(props.from ?? 0);
        const to = this._rawTarget(props);
        return props.direction === "down" ? from : to;
    }

    get startValue() {
        return this._computeStartValue(this.props);
    }

    get endValue() {
        return this._computeEndValue(this.props);
    }

    get modeVal() {
        return this.props.mode === "count" ? "count" : "roll";
    }

    get easingVal() {
        return this.props.easing || "linear";
    }

    get triggerMode() {
        return this.props.trigger === "load" ? "load" : "view";
    }

    get durationVal() {
        const d = this.props.duration !== undefined ? Number(this.props.duration) : 2.4;
        return Number.isFinite(d) && d >= 0 ? d : 2.4;
    }

    get delayVal() {
        const d = this.props.delay !== undefined ? Number(this.props.delay) : 0;
        return Number.isFinite(d) && d >= 0 ? d : 0;
    }

    get replayOnHoverVal() {
        return this.props.replayOnHover === true;
    }

    get compactVal() {
        return this.props.format === "compact";
    }

    get formatting() {
        const explicitDecimals =
            this.props.decimals !== undefined && this.props.decimals !== null
                ? Number(this.props.decimals)
                : this.props.precision !== undefined && this.props.precision !== null
                  ? Number(this.props.precision)
                  : undefined;
        return resolveNumericParts(this.endValue, {
            locale: this.props.locale,
            kind: this.props.kind,
            currency: this.props.currency,
            decimals: explicitDecimals,
            separator: this.props.separator,
            decimalSeparator: this.props.decimalSeparator,
            prefix: this.props.prefix,
            suffix: this.props.suffix,
        });
    }

    get places() {
        const fmt = this.formatting;
        if (this.props.decimals !== undefined || this.props.precision !== undefined) {
            return fmt.digits;
        }
        return Math.max(getDecimalPlaces(this.startValue), getDecimalPlaces(this.endValue));
    }

    formatNumber(value) {
        const fmt = this.formatting;
        const explicitDecimals =
            this.props.decimals !== undefined || this.props.precision !== undefined ? fmt.digits : undefined;
        const {size, label, digits} = scaleFor(value, this.compactVal, explicitDecimals, this.places);
        const parts = splitNumber(value, digits, size);
        const body = `${parts.negative ? "-" : ""}${groupInt(parts.int, fmt.separator)}${
            parts.frac ? `${fmt.decimalSeparator}${parts.frac}` : ""
        }`;
        return `${fmt.prefix}${body}${label}${fmt.suffix}`;
    }

    get finalText() {
        return this.formatNumber(this.endValue);
    }

    get showStaticFinal() {
        return (
            this._isReduced() ||
            this.durationVal <= 0 ||
            (this.startValue === 0 && this.endValue === 0 && !this.state.playSpin)
        );
    }

    get rollModel() {
        if (this.modeVal !== "roll" || this.showStaticFinal) {
            return null;
        }
        const fmt = this.formatting;
        const explicitDecimals =
            this.props.decimals !== undefined || this.props.precision !== undefined ? fmt.digits : undefined;
        return buildRollModel(this.state.playFrom, this.state.playTo, this.state.playSpin, {
            compact: this.compactVal,
            decimals: explicitDecimals,
            places: this.places,
            separator: fmt.separator,
            decimalSeparator: fmt.decimalSeparator,
        });
    }

    get rootClass() {
        const sizeClass = this.props.size ? `alter-numeric--${this.props.size}` : "";
        return `alter-numeric ${sizeClass} ${this.props.className || ""}`.trim();
    }

    isSlotCollapsed(slot, model) {
        if (this.state.settled) {
            if (slot.isChar) {
                return Boolean(slot.leave || (slot.follow !== undefined && model.columns[slot.follow]?.leave));
            }
            return Boolean(slot.leave);
        }
        if (slot.isChar) {
            return Boolean(slot.enter || (slot.follow !== undefined && model.columns[slot.follow]?.enter));
        }
        return Boolean(slot.enter);
    }

    _triggerInitialPlay() {
        if (this._started || !this._mounted) {
            return;
        }
        this._started = true;
        if (this.startValue === 0 && this.endValue === 0) {
            this._currentVal = 0;
            this.state.settled = true;
            return;
        }
        this._startPlay(this.startValue, this.endValue, false);
    }

    _startPlay(fromVal, toVal, spin) {
        this._stopTimers();
        if (this._isReduced() || this.durationVal <= 0 || (fromVal === 0 && toVal === 0 && !spin)) {
            this._currentVal = toVal;
            this.state.settled = true;
            this._applyStaticFinal();
            return;
        }
        this._needsAnimate = true;
        this.state.playFrom = fromVal;
        this.state.playTo = toVal;
        this.state.playSpin = Boolean(spin);
        this.state.settled = false;
        this.state.playId += 1;
    }

    onPointerEnter(event) {
        if (
            !this.replayOnHoverVal ||
            this._running ||
            !this._started ||
            this._isReduced() ||
            (this.startValue === 0 && this.endValue === 0)
        ) {
            return;
        }
        if (event?.pointerType === "touch") {
            return;
        }
        if (this.modeVal === "roll") {
            this._startPlay(this.endValue, this.endValue, true);
        } else {
            this._startPlay(this.startValue, this.endValue, false);
        }
    }

    _applyStaticFinal() {
        if (this.countTextRef.el) {
            this.countTextRef.el.textContent = this.finalText;
        }
    }

    _applySettledRollDOM() {
        if (this.modeVal !== "roll" || this.showStaticFinal || !this.liveRef.el) {
            return;
        }
        const model = this.rollModel;
        if (!model) {
            return;
        }
        const slotNodes = Array.from(this.liveRef.el.querySelectorAll("[data-cu-slot]"));
        model.columns.forEach((col) => {
            const box = slotNodes[col.slotIndex];
            const strip = box?.firstElementChild;
            if (!box || !strip) {
                return;
            }
            const cells = Array.from(strip.children);
            cells.forEach((cellEl, offset) => {
                cellEl.textContent = String(mod10(col.to + offset - 1));
            });
            strip.style.transform = `translateY(${(-CELL).toFixed(4)}em)`;
            strip.style.filter = "";
            if (col.leave) {
                box.classList.add("is-collapsed");
                box.style.width = "0px";
                box.style.opacity = "0";
            } else {
                box.classList.remove("is-collapsed");
                box.style.width = "";
                box.style.opacity = "";
            }
        });
        model.slots.forEach((slot, idx) => {
            if (!slot.isChar) {
                return;
            }
            const node = slotNodes[idx];
            if (!node) {
                return;
            }
            const hidden =
                slot.leave || (slot.follow !== undefined && Boolean(model.columns[slot.follow]?.leave));
            if (hidden) {
                node.classList.add("is-collapsed");
                node.style.width = "0px";
                node.style.opacity = "0";
            } else {
                node.classList.remove("is-collapsed");
                node.style.width = "";
                node.style.opacity = "";
            }
        });
    }

    _runRollOrCountAnimation() {
        this._stopTimers();
        if (!this._mounted) {
            return;
        }
        const total = this.durationVal;
        if (this._isReduced() || total <= 0) {
            this._currentVal = this.state.playTo;
            this.state.settled = true;
            this._applyStaticFinal();
            return;
        }

        const ease = EASINGS[this.easingVal] || EASINGS.linear;
        const progress = (t) => (total > 0 ? clamp01(t / total) : 1);
        const playFrom = this.state.playFrom;
        const playTo = this.state.playTo;
        let renderFrame;

        if (this.modeVal === "roll" && this.liveRef.el) {
            const fmt = this.formatting;
            const explicitDecimals =
                this.props.decimals !== undefined || this.props.precision !== undefined ? fmt.digits : undefined;
            const model = buildRollModel(playFrom, playTo, this.state.playSpin, {
                compact: this.compactVal,
                decimals: explicitDecimals,
                places: this.places,
                separator: fmt.separator,
                decimalSeparator: fmt.decimalSeparator,
            });
            const slotNodes = Array.from(this.liveRef.el.querySelectorAll("[data-cu-slot]"));
            const blurNodes = this.svgRef.el
                ? Array.from(this.svgRef.el.querySelectorAll("feGaussianBlur"))
                : [];
            const fontSize = parseFloat(getComputedStyle(this.rootRef.el).fontSize) || 16;
            const cellPx = CELL * fontSize;
            const layout = model.columns;
            const stagger = layout.length > 1 ? Math.min(STAGGER, (total * 0.4) / (layout.length - 1)) : 0;
            const span = Math.max(0.001, total - stagger * (layout.length - 1));

            const columns = layout.map((col) => {
                const box = slotNodes[col.slotIndex];
                const strip = box?.firstElementChild || null;
                return {
                    ...col,
                    box,
                    strip,
                    blur: blurNodes[col.index] || null,
                    cells: strip ? Array.from(strip.children) : [],
                    width: box ? box.scrollWidth : 0,
                    ease:
                        this.easingVal === "spring"
                            ? makeSpring(Math.min(0.12, Math.max(0.01, 0.35 / Math.max(1, Math.abs(col.delta)))))
                            : ease,
                    base: Math.floor(col.from),
                    sigma: 0,
                    presence: col.enter ? 0 : 1,
                };
            });

            const marks = model.slots
                .map((slot, idx) => ({...slot, node: slotNodes[idx]}))
                .filter((slot) => slot.isChar && slot.node && (slot.enter || slot.leave || slot.follow !== undefined))
                .map((slot) => ({...slot, width: slot.node.scrollWidth}));

            const fade = (node, width, presence, settled) => {
                if (!node) {
                    return;
                }
                if (settled) {
                    node.classList.remove("is-collapsed");
                    node.style.width = "";
                    node.style.opacity = "";
                    return;
                }
                node.style.width = `${(presence * width).toFixed(2)}px`;
                node.style.opacity = presence.toFixed(3);
            };

            renderFrame = (t) => {
                columns.forEach((col, index) => {
                    if (!col.strip) {
                        return;
                    }
                    const u = clamp01((t - index * stagger) / span);
                    const pos = col.from + col.delta * col.ease(u);
                    const base = Math.floor(pos);
                    if (base !== col.base) {
                        col.base = base;
                        col.cells.forEach((cellEl, offset) => {
                            cellEl.textContent = String(mod10(base + offset - 1));
                        });
                    }
                    col.strip.style.transform = `translateY(${(-(1 + pos - base) * CELL).toFixed(4)}em)`;

                    const u0 = Math.max(0, u - 0.004);
                    const u1 = Math.min(1, u + 0.004);
                    const speed =
                        u1 > u0
                            ? (Math.abs(col.delta) * Math.abs(col.ease(u1) - col.ease(u0))) / (u1 - u0) / span
                            : 0;
                    const sigma = u > 0 && u < 1 ? Math.min(cellPx * 0.05, (speed * cellPx) / 600) : 0;
                    if (Math.abs(sigma - col.sigma) > 0.05 || (sigma === 0 && col.sigma !== 0)) {
                        col.sigma = sigma;
                        if (sigma > 0.2 && col.blur) {
                            col.blur.setAttribute("stdDeviation", `0 ${sigma.toFixed(2)}`);
                            col.strip.style.filter = `url(#${this.uid}-${index})`;
                        } else {
                            col.strip.style.filter = "";
                        }
                    }

                    if (col.enter || col.leave) {
                        col.presence = col.enter ? smooth(0, 0.45, u) : 1 - smooth(0.55, 1, u);
                        fade(col.box, col.width, col.presence, col.enter && u >= 1);
                    }
                });

                const overall = progress(t);
                marks.forEach((mark) => {
                    if (mark.follow !== undefined) {
                        const col = columns[mark.follow];
                        if (col && (col.enter || col.leave)) {
                            fade(mark.node, mark.width, col.presence, col.enter && col.presence >= 1);
                        }
                    } else {
                        const presence = mark.enter ? smooth(0, 0.3, overall) : 1 - smooth(0.7, 1, overall);
                        fade(mark.node, mark.width, presence, Boolean(mark.enter) && overall >= 1);
                    }
                });

                this._currentVal = playFrom + (playTo - playFrom) * ease(overall);
            };
        } else {
            renderFrame = (t) => {
                const val = playFrom + (playTo - playFrom) * ease(progress(t));
                this._currentVal = val;
                if (this.countTextRef.el) {
                    this.countTextRef.el.textContent = this.formatNumber(val);
                }
            };
        }

        const begin = () => {
            if (!this._mounted) {
                return;
            }
            this._running = true;
            this.props.onStart?.();
            const startMs = performance.now();
            const step = (now) => {
                this._raf = 0;
                if (!this._mounted) {
                    return;
                }
                const elapsedSec = (now - startMs) / 1000;
                if (elapsedSec < total) {
                    renderFrame(elapsedSec);
                    this._raf = requestAnimationFrame(step);
                } else {
                    renderFrame(Infinity);
                    this._currentVal = playTo;
                    this._running = false;
                    this.state.settled = true;
                    this.props.onEnd?.();
                }
            };
            this._raf = requestAnimationFrame(step);
        };

        const delayMs = this.state.playSpin ? 0 : Math.round(this.delayVal * 1000);
        if (delayMs > 0) {
            this._delayTimer = window.setTimeout(begin, delayMs);
        } else {
            begin();
        }
    }
}

AlterCountUp.template = "alter3d_workspace_ui.CountUp";
AlterCountUp.props = {
    to: {type: Number, optional: true},
    value: {type: Number, optional: true},
    from: {type: Number, optional: true},
    direction: {type: String, optional: true},
    mode: {type: String, optional: true},
    easing: {type: String, optional: true},
    trigger: {type: String, optional: true},
    delay: {type: Number, optional: true},
    duration: {type: Number, optional: true},
    replayOnHover: {type: Boolean, optional: true},
    format: {type: String, optional: true},
    decimals: {type: Number, optional: true},
    precision: {type: Number, optional: true},
    locale: {type: String, optional: true},
    kind: {type: String, optional: true},
    currency: {type: String, optional: true},
    separator: {type: String, optional: true},
    decimalSeparator: {type: String, optional: true},
    prefix: {type: String, optional: true},
    suffix: {type: String, optional: true},
    replayKey: {type: Number, optional: true},
    disableAnimations: {type: Boolean, optional: true},
    size: {type: String, optional: true},
    className: {type: String, optional: true},
    onStart: {type: Function, optional: true},
    onEnd: {type: Function, optional: true},
};

export const CountUp = AlterCountUp;
