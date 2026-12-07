/* License LGPL-3.0 or later; PillNav adapted from React Bits (MIT, static/src/licenses/01-React-Bits-MIT.md). */

import {Component, onMounted, onPatched, onWillUnmount, onWillUpdateProps, useRef, useState} from "@odoo/owl";
import {_t} from "@web/core/l10n/translation";

const THEMES = {
    dark: {
        "--pn-surface": "rgba(38, 35, 46, 0.66)",
        "--pn-solid": "#26232e",
        "--pn-edge": "rgba(255, 255, 255, 0.08)",
        "--pn-rim": "rgba(255, 255, 255, 0.07)",
        "--pn-shadow": "0 22px 44px -20px rgba(0, 0, 0, 0.8), 0 6px 16px -8px rgba(0, 0, 0, 0.5)",
        "--pn-text": "rgba(244, 244, 245, 0.64)",
        "--pn-strong": "#f4f4f5",
        "--pn-pill": "linear-gradient(180deg, #ffffff 0%, #ebebf0 100%)",
        "--pn-pill-ink": "#121016",
        "--pn-pill-shadow": "inset 0 1px 0 rgba(255, 255, 255, 0.9), 0 6px 16px -6px rgba(0, 0, 0, 0.6)",
        "--pn-hover-fill": "rgba(181, 205, 255, 0.16)",
        "--pn-hover-ink": "#f4f4f5",
        "--pn-dot": "#f4f4f5",
        "--pn-ring": "rgba(244, 244, 245, 0.55)",
        "--pn-row-hover": "rgba(255, 255, 255, 0.06)",
        "--pn-tile": "linear-gradient(180deg, #3a3644 0%, #27242f 100%)",
        "--pn-tile-rim":
            "inset 0 0 0 1px rgba(255, 255, 255, 0.07), inset 0 1px 0 rgba(255, 255, 255, 0.12), 0 4px 10px -4px rgba(0, 0, 0, 0.7)",
    },
    light: {
        "--pn-surface": "rgba(240, 240, 243, 0.82)",
        "--pn-solid": "#f0f0f3",
        "--pn-edge": "rgba(24, 24, 27, 0.07)",
        "--pn-rim": "rgba(255, 255, 255, 0.95)",
        "--pn-shadow": "0 22px 44px -22px rgba(24, 24, 27, 0.3), 0 6px 16px -10px rgba(24, 24, 27, 0.16)",
        "--pn-text": "rgba(24, 24, 27, 0.62)",
        "--pn-strong": "#18181b",
        "--pn-pill": "linear-gradient(180deg, #2c2c31 0%, #18181b 100%)",
        "--pn-pill-ink": "#ffffff",
        "--pn-pill-shadow": "inset 0 1px 0 rgba(255, 255, 255, 0.12), 0 6px 14px -6px rgba(24, 24, 27, 0.45)",
        "--pn-hover-fill": "rgba(35, 70, 125, 0.10)",
        "--pn-hover-ink": "#18181b",
        "--pn-dot": "#18181b",
        "--pn-ring": "rgba(24, 24, 27, 0.45)",
        "--pn-row-hover": "rgba(24, 24, 27, 0.05)",
        "--pn-tile": "linear-gradient(180deg, #ffffff 0%, #f6f6f8 100%)",
        "--pn-tile-rim":
            "inset 0 0 0 1px rgba(24, 24, 27, 0.08), inset 0 1px 0 rgba(255, 255, 255, 1), 0 4px 10px -5px rgba(24, 24, 27, 0.25)",
    },
};

const SIZES = {
    sm: {
        "--pn-h": "36px",
        "--pn-pad": "3px",
        "--pn-inner": "30px",
        "--pn-x": "12px",
        "--pn-font": "13px",
        "--pn-gap": "6px",
        "--pn-mark": "18px",
    },
    md: {
        "--pn-h": "44px",
        "--pn-pad": "4px",
        "--pn-inner": "36px",
        "--pn-x": "16px",
        "--pn-font": "14px",
        "--pn-gap": "8px",
        "--pn-mark": "22px",
    },
    lg: {
        "--pn-h": "48px",
        "--pn-pad": "4px",
        "--pn-inner": "40px",
        "--pn-x": "15px",
        "--pn-font": "14px",
        "--pn-gap": "8px",
        "--pn-mark": "25px",
    },
};

const EASE_OUT = "cubic-bezier(0.22, 1, 0.36, 1)";
let nextPillNavUid = 1;

const clamp = (value, min, max) => Math.min(max, Math.max(min, value));

const contrastInk = (color) => {
    const hex = String(color || "")
        .trim()
        .replace("#", "");
    if (!/^([0-9a-f]{3}|[0-9a-f]{6})$/i.test(hex)) {
        return null;
    }
    const full =
        hex.length === 3
            ? hex
                  .split("")
                  .map((c) => c + c)
                  .join("")
            : hex;
    const channel = (index) => {
        const value = parseInt(full.slice(index, index + 2), 16) / 255;
        return value <= 0.04045 ? value / 12.92 : Math.pow((value + 0.055) / 1.055, 2.4);
    };
    const luminance = 0.2126 * channel(0) + 0.7152 * channel(2) + 0.0722 * channel(4);
    return luminance > 0.36 ? "#121016" : "#ffffff";
};

const readVar = (element, name) => parseFloat(getComputedStyle(element).getPropertyValue(name)) || 0;

export class AlterPillNav extends Component {
    setup() {
        this.panelId = `alter-pill-nav-panel-${nextPillNavUid++}`;
        this.rootRef = useRef("root");
        this.barRef = useRef("bar");
        this.trackRef = useRef("track");
        this.glideRef = useRef("glide");
        this.inkRef = useRef("ink");
        this.dotRef = useRef("dot");
        this.logoRef = useRef("logo");
        this.markRef = useRef("mark");
        this.toggleRef = useRef("toggle");
        this.panelRef = useRef("panel");
        this.measureRef = useRef("measure");
        this.measureListRef = useRef("measureList");

        this.state = useState({
            selected: Number(this.props.defaultActiveIndex ?? 0),
            collapsed: this.props.collapse === "always",
            open: false,
            panelShown: false,
        });

        this._mounted = false;
        this._introPending = Boolean(this.props.intro);
        this._slideAfterIntro = false;
        this._pendingCollapse = null;
        this._engine = null;
        this._cleanupEngine = null;
        this._collapseObserver = null;
        this._panelAnimations = [];
        this._prevOpen = false;
        this._prevCollapsed = this.state.collapsed;
        this._prevItemCount = this.normalizedItems.length;

        this._mediaQuery =
            typeof window !== "undefined" && window.matchMedia
                ? window.matchMedia("(prefers-reduced-motion: reduce)")
                : null;
        this._reduced = Boolean(this._mediaQuery && this._mediaQuery.matches);
        this._onMediaChange = (ev) => {
            this._reduced = Boolean(ev.matches);
            this._engine?.refresh();
        };

        this._onDocPointerDown = (event) => {
            if (!this.state.open) {
                return;
            }
            const target = event.target;
            if (target instanceof Node && this.rootRef.el?.contains(target)) {
                return;
            }
            this._setOpen(false);
        };

        this._onDocKeyDown = (event) => {
            if (!this.state.open || event.key !== "Escape") {
                return;
            }
            event.preventDefault();
            this._setOpen(false);
            this.toggleRef.el?.focus();
        };

        onMounted(() => {
            this._mounted = true;
            if (this._mediaQuery?.addEventListener) {
                this._mediaQuery.addEventListener("change", this._onMediaChange);
            }
            document.addEventListener("pointerdown", this._onDocPointerDown);
            document.addEventListener("keydown", this._onDocKeyDown);
            this._setupCollapseObserver();
            this._mountSpringEngine();
            this._runIntroIfNeeded();
        });

        onWillUpdateProps((nextProps) => {
            if (nextProps.collapse === "always" && !this.state.collapsed) {
                this.state.collapsed = true;
            } else if (nextProps.collapse === "never" && this.state.collapsed) {
                this.state.collapsed = false;
            }
        });

        onPatched(() => {
            const count = this.normalizedItems.length;
            if (this._prevCollapsed !== this.state.collapsed || this._prevItemCount !== count) {
                this._prevCollapsed = this.state.collapsed;
                this._prevItemCount = count;
                if (!this.state.collapsed && this.state.open) {
                    this.state.open = false;
                    this.state.panelShown = false;
                }
                this._mountSpringEngine();
                this._runIntroIfNeeded();
            } else {
                this._engine?.refresh();
            }

            if (this._prevOpen !== this.state.open) {
                this._prevOpen = this.state.open;
                this._animatePanel(this.state.open);
            }
        });

        onWillUnmount(() => {
            this._mounted = false;
            this._destroySpringEngine();
            this._cancelPanelAnimations();
            if (this._collapseObserver) {
                this._collapseObserver.disconnect();
                this._collapseObserver = null;
            }
            if (this._mediaQuery?.removeEventListener) {
                this._mediaQuery.removeEventListener("change", this._onMediaChange);
            }
            document.removeEventListener("pointerdown", this._onDocPointerDown);
            document.removeEventListener("keydown", this._onDocKeyDown);
        });
    }

    _isReduced() {
        return (
            this._reduced ||
            Boolean(this.props.disableAnimations) ||
            document.documentElement?.dataset?.alterMotion === "none"
        );
    }

    get normalizedItems() {
        const raw = Array.isArray(this.props.items) ? this.props.items : [];
        return raw.map((entry, idx) => {
            if (typeof entry === "string") {
                return {
                    key: `${entry}-${idx}`,
                    label: entry,
                    value: entry,
                    href: `#${encodeURIComponent(entry)}`,
                    ariaLabel: entry,
                    badge: null,
                    raw: entry,
                };
            }
            const value = entry.value ?? entry.key ?? entry.id ?? entry.href ?? entry.label;
            return {
                ...entry,
                key: `${entry.key ?? entry.value ?? entry.label ?? idx}-${idx}`,
                label: entry.label ?? String(value ?? ""),
                value,
                href: entry.href ?? "",
                ariaLabel: entry.ariaLabel || entry.label || "",
                badge: entry.badge ?? null,
                raw: entry,
            };
        });
    }

    get isControlled() {
        return this.props.activeValue !== undefined || this.props.activeHref !== undefined;
    }

    get activeIndex() {
        const items = this.normalizedItems;
        if (!this.isControlled) {
            return clamp(this.state.selected, -1, items.length - 1);
        }
        if (this.props.activeValue !== undefined) {
            return items.findIndex((item) => item.value === this.props.activeValue);
        }
        return items.findIndex((item) => item.href === this.props.activeHref);
    }

    get themeVal() {
        return this.props.theme === "light" ? "light" : "dark";
    }

    get layoutVal() {
        return this.props.layout === "joined" ? "joined" : "split";
    }

    get sizeVal() {
        return SIZES[this.props.size] ? this.props.size : "sm";
    }

    get surfaceVal() {
        return this.props.surface || "glass";
    }

    get itemStyleVal() {
        return this.props.itemStyle || "pill";
    }

    get hoverEffectVal() {
        return this.props.hoverEffect || "fill";
    }

    get indicatorVal() {
        return this.props.indicator || "pill";
    }

    get isJoined() {
        return this.layoutVal === "joined";
    }

    get isFill() {
        return this.hoverEffectVal === "fill";
    }

    get isGlide() {
        return !this.isFill && (this.hoverEffectVal === "glide" || this.indicatorVal === "pill");
    }

    get hasLogo() {
        return Boolean(this.props.logo);
    }

    get rootClass() {
        return [
            "pill-nav",
            this.isJoined ? "pill-nav__surface" : "",
            this.props.className || "",
        ]
            .filter(Boolean)
            .join(" ");
    }

    get logoClass() {
        return ["pill-nav__logo", this.isJoined ? "" : "pill-nav__surface"].filter(Boolean).join(" ");
    }

    get barClass() {
        return ["pill-nav__bar", this.isJoined ? "" : "pill-nav__surface"].filter(Boolean).join(" ");
    }

    get toggleClass() {
        return ["pill-nav__toggle", this.isJoined ? "pill-nav__toggle--bare" : "pill-nav__surface"].join(" ");
    }

    get toggleAriaLabel() {
        return this.state.open ? _t("Close menu") : _t("Open menu");
    }

    get rootStyle() {
        const palette = THEMES[this.themeVal] || THEMES.dark;
        const sizeVars = SIZES[this.sizeVal] || SIZES.sm;
        const vars = {...palette, ...sizeVars};

        if (this.surfaceVal === "glass") {
            vars["--pn-blur"] = "blur(20px) saturate(1.6)";
        } else if (this.surfaceVal === "solid") {
            vars["--pn-surface"] = palette["--pn-solid"];
            vars["--pn-blur"] = "none";
        } else if (this.surfaceVal === "none") {
            vars["--pn-surface"] = "transparent";
            vars["--pn-shadow"] = "none";
            vars["--pn-blur"] = "none";
            vars["--pn-edge"] = "transparent";
            vars["--pn-rim"] = "transparent";
        }

        if (this.props.barColor) {
            vars["--pn-surface"] = this.props.barColor;
            vars["--pn-solid"] = this.props.barColor;
        }
        if (this.props.textColor) {
            vars["--pn-strong"] = this.props.textColor;
            vars["--pn-text"] = `color-mix(in srgb, ${this.props.textColor} 64%, transparent)`;
        }

        const defaultHighlight = this.themeVal === "light" ? "#25232B" : "#f4f4f5";
        const defaultHighlightInk = this.themeVal === "light" ? "#ffffff" : "#15131B";
        const highlight = this.props.highlightColor ?? defaultHighlight;
        if (highlight) {
            vars["--pn-pill"] = highlight;
            vars["--pn-dot"] = highlight;
            vars["--pn-pill-shadow"] =
                this.themeVal === "light"
                    ? "inset 0 1px 0 rgba(255, 255, 255, 0.14), 0 6px 14px -6px rgba(24, 24, 27, 0.42)"
                    : "inset 0 1px 0 rgba(255, 255, 255, 0.9), 0 6px 16px -6px rgba(0, 0, 0, 0.55)";
            vars["--pn-pill-ink"] =
                this.props.highlightTextColor || contrastInk(highlight) || defaultHighlightInk;
        } else if (this.props.highlightTextColor) {
            vars["--pn-pill-ink"] = this.props.highlightTextColor;
        }

        return Object.entries(vars)
            .map(([k, v]) => `${k}:${v}`)
            .join(";");
    }

    isSlotOn(index) {
        return this.isFill && this.indicatorVal === "pill" && index === this.activeIndex;
    }

    _getSlots() {
        const track = this.trackRef.el;
        if (!track) {
            return [];
        }
        return Array.from(track.querySelectorAll(":scope > .pill-nav__list > .pill-nav__slot"));
    }

    _destroySpringEngine() {
        if (this._cleanupEngine) {
            this._cleanupEngine();
            this._cleanupEngine = null;
        }
        this._engine = null;
    }

    _mountSpringEngine() {
        this._destroySpringEngine();
        const root = this.rootRef.el;
        const track = this.trackRef.el;
        if (!root || !track || this.state.collapsed) {
            return;
        }

        const self = this;
        const reduce = () => self._isReduced();
        const phys = {
            x0: 0,
            x1: 0,
            v0: 0,
            v1: 0,
            alpha: 0,
            pop: 1,
            press: 1,
            pressVelocity: 0,
            dotX: 0,
            dotVelocity: 0,
            dotAlpha: 0,
            hover: -1,
            focus: false,
            sliding: false,
            pressing: false,
            waiting: this._slideAfterIntro && !reduce(),
        };
        this._slideAfterIntro = false;

        let rects = [];
        let trackWidth = 0;
        let trackHeight = 0;
        let raf = 0;
        let last = 0;

        const measure = () => {
            const tr = self.trackRef.el;
            if (!tr) {
                return;
            }
            trackWidth = tr.offsetWidth;
            trackHeight = tr.offsetHeight;
            const slots = self._getSlots();
            rects = slots.map((slot) => {
                const reach =
                    Math.ceil(2 * Math.sqrt(Math.pow(slot.offsetWidth / 2, 2) + Math.pow(slot.offsetHeight, 2))) + 2;
                slot.style.setProperty("--pn-fill", `${reach}px`);
                return {left: slot.offsetLeft, width: slot.offsetWidth};
            });
        };

        const glideIndex = () => {
            if (self.hoverEffectVal === "fill") {
                return -1;
            }
            if (self.hoverEffectVal === "glide" && phys.hover >= 0) {
                return phys.hover;
            }
            return self.indicatorVal === "pill" ? self.activeIndex : -1;
        };

        const sync = () => {
            const slots = self._getSlots();
            const isFill = self.hoverEffectVal === "fill";
            slots.forEach((slot, idx) => {
                const hovered = phys.hover === idx;
                slot.toggleAttribute("data-lit", hovered);
                slot.toggleAttribute("data-hover", hovered && isFill);
            });
            root.toggleAttribute("data-focus", phys.focus && phys.hover >= 0);
            root.toggleAttribute("data-dot-lit", isFill && phys.hover >= 0 && phys.hover === self.activeIndex);
        };

        const render = () => {
            const glideEl = self.glideRef.el;
            const ink = self.inkRef.el;
            const dot = self.dotRef.el;
            const width = Math.max(0, phys.x1 - phys.x0);
            const scale = phys.press * phys.pop;
            const target = rects[glideIndex()];
            const squash = target ? 1 - clamp((width / Math.max(target.width, 1) - 1) * 0.3, 0, 0.14) : 1;

            if (glideEl) {
                glideEl.style.width = `${width}px`;
                glideEl.style.transform = `translate3d(${phys.x0}px, 0, 0) scale(${scale}, ${scale * squash})`;
                glideEl.style.opacity = `${phys.alpha}`;
            }
            if (ink) {
                const half = (width * scale) / 2;
                const center = (phys.x0 + phys.x1) / 2;
                const inset = (trackHeight * (1 - scale * squash)) / 2;
                ink.style.clipPath = `inset(${inset}px ${Math.max(0, trackWidth - center - half)}px ${inset}px ${Math.max(0, center - half)}px round ${trackHeight / 2}px)`;
                ink.style.opacity = `${phys.alpha}`;
            }
            if (dot) {
                const pull = clamp(Math.abs(phys.dotVelocity) / 700, 0, 2.2);
                dot.style.transform = `translate3d(${phys.dotX}px, 0, 0) scaleX(${1 + pull})`;
                dot.style.opacity = `${phys.dotAlpha}`;
            }
        };

        const tick = (now) => {
            raf = 0;
            if (!self._mounted) {
                return;
            }
            const isRed = reduce();
            const dt = last ? Math.min(0.05, (now - last) / 1000) : 1 / 60;
            last = now;
            const bounce = clamp(Number(self.props.bounce ?? 0.06), 0, 1);
            const stretch = clamp(Number(self.props.stretch ?? 0.37), 0, 1);
            const zeta = 1 - 0.55 * bounce;
            const base = 520;
            let busy = false;

            const idx = glideIndex();
            const target = rects[idx];
            if (target && !phys.waiting) {
                const t0 = target.left;
                const t1 = target.left + target.width;
                if (phys.alpha < 0.02 && !phys.sliding) {
                    phys.x0 = t0;
                    phys.x1 = t1;
                    phys.v0 = 0;
                    phys.v1 = 0;
                    phys.pop = 0.9;
                }
                if (isRed) {
                    phys.x0 = t0;
                    phys.x1 = t1;
                    phys.v0 = 0;
                    phys.v1 = 0;
                } else {
                    const dir = Math.sign((t0 + t1) / 2 - (phys.x0 + phys.x1) / 2);
                    const lead = base * (1 + 0.9 * stretch);
                    const trail = base * (1 - 0.5 * stretch);
                    const k0 = dir < 0 ? lead : dir > 0 ? trail : base;
                    const k1 = dir > 0 ? lead : dir < 0 ? trail : base;
                    const steps = Math.max(1, Math.ceil(dt / (1 / 240)));
                    const h = dt / steps;
                    for (let i = 0; i < steps; i++) {
                        phys.v0 += (-k0 * (phys.x0 - t0) - 2 * zeta * Math.sqrt(k0) * phys.v0) * h;
                        phys.x0 += phys.v0 * h;
                        phys.v1 += (-k1 * (phys.x1 - t1) - 2 * zeta * Math.sqrt(k1) * phys.v1) * h;
                        phys.x1 += phys.v1 * h;
                    }
                }
                phys.alpha += (1 - phys.alpha) * (isRed ? 1 : 1 - Math.exp(-dt / 0.06));
                busy =
                    Math.abs(phys.x0 - t0) > 0.05 ||
                    Math.abs(phys.x1 - t1) > 0.05 ||
                    Math.abs(phys.v0) > 0.5 ||
                    Math.abs(phys.v1) > 0.5 ||
                    phys.alpha < 0.999;
                if (!busy) {
                    phys.sliding = false;
                }
            } else {
                phys.alpha += (0 - phys.alpha) * (isRed ? 1 : 1 - Math.exp(-dt / 0.07));
                if (phys.alpha > 0.002) {
                    busy = true;
                } else {
                    phys.alpha = 0;
                }
            }

            phys.pop += (1 - phys.pop) * (isRed ? 1 : 1 - Math.exp(-dt / 0.09));
            if (Math.abs(1 - phys.pop) > 0.001) {
                busy = true;
            }

            const pressTarget = phys.pressing ? 0.95 : 1;
            if (isRed) {
                phys.press = pressTarget;
                phys.pressVelocity = 0;
            } else {
                phys.pressVelocity += (-700 * (phys.press - pressTarget) - 30 * phys.pressVelocity) * dt;
                phys.press += phys.pressVelocity * dt;
            }
            if (Math.abs(phys.press - pressTarget) > 0.0005 || Math.abs(phys.pressVelocity) > 0.01) {
                busy = true;
            }

            const dotTarget = self.indicatorVal === "dot" ? rects[self.activeIndex] : null;
            if (dotTarget && !phys.waiting) {
                const center = dotTarget.left + dotTarget.width / 2;
                if (phys.dotAlpha < 0.02) {
                    phys.dotX = center;
                    phys.dotVelocity = 0;
                }
                if (isRed) {
                    phys.dotX = center;
                    phys.dotVelocity = 0;
                } else {
                    const k = 360;
                    const steps = Math.max(1, Math.ceil(dt / (1 / 240)));
                    const h = dt / steps;
                    for (let i = 0; i < steps; i++) {
                        phys.dotVelocity +=
                            (-k * (phys.dotX - center) - 2 * (1 - 0.5 * bounce) * Math.sqrt(k) * phys.dotVelocity) * h;
                        phys.dotX += phys.dotVelocity * h;
                    }
                }
                phys.dotAlpha += (1 - phys.dotAlpha) * (isRed ? 1 : 1 - Math.exp(-dt / 0.1));
                if (
                    Math.abs(phys.dotX - center) > 0.05 ||
                    Math.abs(phys.dotVelocity) > 0.5 ||
                    phys.dotAlpha < 0.999
                ) {
                    busy = true;
                }
            } else {
                phys.dotAlpha += (0 - phys.dotAlpha) * (isRed ? 1 : 1 - Math.exp(-dt / 0.1));
                if (phys.dotAlpha > 0.002) {
                    busy = true;
                } else {
                    phys.dotAlpha = 0;
                }
            }

            render();
            if (busy) {
                raf = requestAnimationFrame(tick);
            }
        };

        const wake = () => {
            if (!raf && self._mounted) {
                last = 0;
                raf = requestAnimationFrame(tick);
            }
        };

        const engine = {
            enter: (index, event) => {
                if (event?.pointerType === "touch") {
                    return;
                }
                phys.hover = index;
                phys.focus = false;
                sync();
                wake();
            },
            leave: () => {
                if (phys.focus) {
                    return;
                }
                phys.hover = -1;
                sync();
                wake();
            },
            focus: (index, event) => {
                const target = event?.target;
                const visible = target instanceof Element && target.matches(":focus-visible");
                phys.focus = visible;
                phys.hover = visible ? index : phys.hover;
                sync();
                wake();
            },
            blur: () => {
                if (!phys.focus) {
                    return;
                }
                phys.focus = false;
                phys.hover = -1;
                sync();
                wake();
            },
            press: (event) => {
                if (event && event.button > 0) {
                    return;
                }
                phys.pressing = true;
                wake();
            },
            release: () => {
                if (!phys.pressing) {
                    return;
                }
                phys.pressing = false;
                wake();
            },
            refresh: () => {
                measure();
                sync();
                wake();
            },
        };
        this._engine = engine;

        measure();
        sync();
        render();
        wake();

        let timer = 0;
        if (phys.waiting) {
            phys.x0 = 0;
            phys.x1 = 0;
            timer = window.setTimeout(() => {
                phys.waiting = false;
                if (glideIndex() >= 0) {
                    phys.alpha = 1;
                    phys.sliding = true;
                }
                wake();
            }, 420);
        }

        const ro =
            typeof ResizeObserver !== "undefined"
                ? new ResizeObserver(() => {
                      measure();
                      render();
                      wake();
                  })
                : null;
        if (ro) {
            ro.observe(track);
        }
        document.fonts?.ready?.then(() => engine.refresh()).catch(() => {});
        window.addEventListener("pointerup", engine.release);
        window.addEventListener("pointercancel", engine.release);

        this._cleanupEngine = () => {
            cancelAnimationFrame(raf);
            window.clearTimeout(timer);
            ro?.disconnect();
            window.removeEventListener("pointerup", engine.release);
            window.removeEventListener("pointercancel", engine.release);
        };
    }

    _setupCollapseObserver() {
        const root = this.rootRef.el;
        const measureEl = this.measureRef.el;
        if (!root || !measureEl) {
            return;
        }
        const evaluate = () => {
            if (!this._mounted) {
                return;
            }
            const mode = this.props.collapse || "never";
            if (mode === "always" || mode === "never") {
                const want = mode === "always";
                if (this.state.collapsed !== want) {
                    this.state.collapsed = want;
                }
                return;
            }
            const parent = root.parentElement;
            if (!parent) {
                return;
            }
            const styles = getComputedStyle(parent);
            const available =
                parent.clientWidth - (parseFloat(styles.paddingLeft) || 0) - (parseFloat(styles.paddingRight) || 0);
            const listWidth = Math.max(
                this.measureListRef.el?.scrollWidth ?? 0,
                this.measureListRef.el?.offsetWidth ?? 0
            );
            const height = readVar(root, "--pn-h") || 50;
            const pad = readVar(root, "--pn-pad") || 5;
            const gap = readVar(root, "--pn-gap") || 10;
            const inner = readVar(root, "--pn-inner") || 40;
            const need = this.isJoined
                ? pad * 2 + (this.hasLogo ? inner + 2 : 0) + listWidth
                : (this.hasLogo ? height + gap : 0) + listWidth + pad * 2;
            const next = available <= 0 ? root.offsetParent !== null : need > available + 0.5;
            if (this._introPending && next !== this.state.collapsed) {
                this._pendingCollapse = next;
            }
            if (this.state.collapsed !== next) {
                this.state.collapsed = next;
            }
        };
        evaluate();
        if (typeof ResizeObserver !== "undefined") {
            this._collapseObserver = new ResizeObserver(evaluate);
            if (root.parentElement) {
                this._collapseObserver.observe(root.parentElement);
            }
            this._collapseObserver.observe(measureEl);
        }
        document.fonts?.ready?.then(() => evaluate()).catch(() => {});
    }

    _runIntroIfNeeded() {
        const root = this.rootRef.el;
        if (!root || !this._introPending) {
            return;
        }
        if (this._pendingCollapse !== null && this._pendingCollapse !== this.state.collapsed) {
            return;
        }
        this._pendingCollapse = null;
        this._introPending = false;
        if (this._isReduced() || typeof root.animate !== "function") {
            return;
        }

        const pop = (el, delay) =>
            el?.animate?.(
                [
                    {opacity: 0, transform: "scale(0.6)"},
                    {opacity: 1, transform: "scale(1)"},
                ],
                {duration: 700, delay, easing: "cubic-bezier(0.34, 1.56, 0.64, 1)", fill: "backwards"}
            );
        const reveal = (el) => {
            if (!el?.animate) {
                return;
            }
            const w = el.offsetWidth;
            const h = el.offsetHeight;
            el.animate(
                [
                    {clipPath: `inset(0px ${Math.max(0, w - h)}px 0px 0px round ${h / 2}px)`},
                    {clipPath: `inset(0px 0px 0px 0px round ${h / 2}px)`},
                ],
                {duration: 760, delay: 90, easing: EASE_OUT, fill: "backwards"}
            );
        };

        pop(this.logoRef.el, 0);
        if (this.state.collapsed) {
            pop(this.toggleRef.el, 120);
            return;
        }
        this._slideAfterIntro = true;
        reveal(this.isJoined ? root : this.barRef.el);
        this._getSlots().forEach((slot, idx) => {
            slot?.animate?.(
                [
                    {opacity: 0, transform: "translateX(-10px)"},
                    {opacity: 1, transform: "translateX(0)"},
                ],
                {duration: 560, delay: 200 + idx * 50, easing: EASE_OUT, fill: "backwards"}
            );
        });
    }

    _cancelPanelAnimations() {
        for (const anim of this._panelAnimations) {
            anim.onfinish = null;
            anim.cancel();
        }
        this._panelAnimations = [];
    }

    _animatePanel(isOpen) {
        this._cancelPanelAnimations();
        const panel = this.panelRef.el;
        const root = this.rootRef.el;
        if (!panel || !root) {
            if (!isOpen) {
                this.state.panelShown = false;
            }
            return;
        }
        const reduce = this._isReduced() || typeof panel.animate !== "function";
        const width = panel.offsetWidth;
        const height = panel.offsetHeight;
        const header = this.isJoined ? root.offsetHeight : (this.toggleRef.el?.offsetHeight ?? 44);
        const start = this.isJoined
            ? `inset(0px 0px ${Math.max(0, height - header)}px 0px round ${header / 2}px)`
            : `inset(0px 0px ${Math.max(0, height - header)}px ${Math.max(0, width - header)}px round ${header / 2}px)`;
        const end = "inset(0px 0px 0px 0px round 24px)";
        const rows = panel.querySelectorAll("li");

        if (isOpen) {
            if (reduce) {
                return;
            }
            this._panelAnimations.push(
                panel.animate([{clipPath: start}, {clipPath: end}], {duration: 560, easing: EASE_OUT})
            );
            rows.forEach((row, index) => {
                this._panelAnimations.push(
                    row.animate(
                        [
                            {opacity: 0, transform: "translateY(-8px)"},
                            {opacity: 1, transform: "translateY(0)"},
                        ],
                        {duration: 420, delay: 90 + index * 40, easing: EASE_OUT, fill: "backwards"}
                    )
                );
            });
        } else {
            if (reduce) {
                this.state.panelShown = false;
                return;
            }
            const morph = panel.animate([{clipPath: end}, {clipPath: start}], {
                duration: 380,
                easing: "cubic-bezier(0.4, 0, 0.2, 1)",
                fill: "forwards",
            });
            morph.onfinish = () => {
                if (this._mounted && !this.state.open) {
                    this.state.panelShown = false;
                }
            };
            this._panelAnimations.push(morph);
            rows.forEach((row) => {
                this._panelAnimations.push(row.animate([{opacity: 1}, {opacity: 0}], {duration: 160, fill: "forwards"}));
            });
        }
    }

    _setOpen(next) {
        if (next) {
            this.state.panelShown = true;
        }
        this.state.open = next;
        this.props.onMenuToggle?.(next);
    }

    onToggleClick() {
        this._setOpen(!this.state.open);
    }

    onLogoPointerEnter(event) {
        const mark = this.markRef.el;
        if (!mark || event.pointerType === "touch" || this._isReduced() || typeof mark.animate !== "function") {
            return;
        }
        if (mark.getAnimations?.().length) {
            return;
        }
        mark.animate([{transform: "rotate(0deg)"}, {transform: "rotate(360deg)"}], {
            duration: 900,
            easing: "cubic-bezier(0.65, 0, 0.25, 1)",
        });
    }

    onLogoClick(event) {
        if (this.props.onLogoClick) {
            event.preventDefault();
            this.props.onLogoClick(event);
        }
    }

    onTrackLeave() {
        this._engine?.leave();
    }

    onSlotEnter(index, event) {
        this._engine?.enter(index, event);
    }

    onSlotPress(event) {
        this._engine?.press(event);
    }

    onSlotFocus(index, event) {
        this._engine?.focus(index, event);
    }

    onSlotBlur() {
        this._engine?.blur();
    }

    onChooseItem(item, index, event, closeMenu = false) {
        event?.preventDefault?.();
        if (!this.isControlled) {
            this.state.selected = index;
        }
        this.props.onSelect?.(item.raw ?? item, index, event);
        this.props.onItemClick?.(item.raw ?? item, index, event);
        if (closeMenu) {
            this._setOpen(false);
        }
    }
}

AlterPillNav.template = "alter3d_workspace_ui.AlterPillNav";
AlterPillNav.props = {
    items: {type: Array},
    activeValue: {type: [String, Number], optional: true},
    activeHref: {type: String, optional: true},
    defaultActiveIndex: {type: Number, optional: true},
    onSelect: {type: Function, optional: true},
    onItemClick: {type: Function, optional: true},
    logo: {type: String, optional: true},
    logoAlt: {type: String, optional: true},
    logoHref: {type: String, optional: true},
    onLogoClick: {type: Function, optional: true},
    theme: {type: String, optional: true},
    layout: {type: String, optional: true},
    size: {type: String, optional: true},
    surface: {type: String, optional: true},
    itemStyle: {type: String, optional: true},
    hoverEffect: {type: String, optional: true},
    indicator: {type: String, optional: true},
    highlightColor: {type: String, optional: true},
    highlightTextColor: {type: String, optional: true},
    barColor: {type: String, optional: true},
    textColor: {type: String, optional: true},
    bounce: {type: Number, optional: true},
    stretch: {type: Number, optional: true},
    intro: {type: Boolean, optional: true},
    collapse: {type: String, optional: true},
    onMenuToggle: {type: Function, optional: true},
    disableAnimations: {type: Boolean, optional: true},
    ariaLabel: {type: String, optional: true},
    className: {type: String, optional: true},
};

export const PillNav = AlterPillNav;
