/* License LGPL-3.0 or later; AnimatedList adapted from React Bits (MIT, static/src/licenses/01-React-Bits-MIT.md). */

import {Component, onMounted, onPatched, onWillUnmount, onWillUpdateProps, useRef, useState} from "@odoo/owl";

export class AnimatedList extends Component {
    setup() {
        this.rootRef = useRef("root");
        this.scrollRef = useRef("scroll");
        this.contentRef = useRef("content");

        this.state = useState({
            selectedIndex: Number.isInteger(this.props.initialSelectedIndex)
                ? this.props.initialSelectedIndex
                : -1,
            topGradientOpacity: 0,
            bottomGradientOpacity: 0,
            keyboardNav: false,
        });

        this._animations = [];
        this._mounted = false;
        this._lastItemsSig = this._computeItemsSignature(this.props);
        this._needsAnimate = true;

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
            this._updateGradients();
            this._animateChildren();
        });

        onWillUpdateProps((nextProps) => {
            const nextSig = this._computeItemsSignature(nextProps);
            if (nextSig !== this._lastItemsSig) {
                this._lastItemsSig = nextSig;
                this._needsAnimate = true;
            }
            if (nextProps.initialSelectedIndex !== undefined && nextProps.initialSelectedIndex !== this.props.initialSelectedIndex) {
                this.state.selectedIndex = nextProps.initialSelectedIndex;
            }
        });

        onPatched(() => {
            this._updateGradients();
            if (this._needsAnimate) {
                this._needsAnimate = false;
                this._animateChildren();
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

    _computeItemsSignature(props) {
        const items = Array.isArray(props.items) ? props.items : null;
        const rk = props.replayKey ?? "";
        if (!items) {
            return `slot:${rk}`;
        }
        return `${rk}:${items.length}:${items.map((it, i) => it?.key ?? it?.id ?? it?.value ?? i).join("|")}`;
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

    get hasItemsProp() {
        return Array.isArray(this.props.items);
    }

    get itemsList() {
        return Array.isArray(this.props.items) ? this.props.items : [];
    }

    get showGradientsVal() {
        return this.props.showGradients !== false;
    }

    get enableArrowNavigationVal() {
        return this.props.enableArrowNavigation !== false;
    }

    get displayScrollbarVal() {
        return Boolean(this.props.displayScrollbar);
    }

    get rootClass() {
        return [
            "alter-animated-list",
            this.displayScrollbarVal ? "is-scrollbar-visible" : "is-scrollbar-hidden",
            this.props.className || "",
        ]
            .filter(Boolean)
            .join(" ");
    }

    get listClass() {
        return ["alter-animated-list__items", this.props.listClassName || ""].filter(Boolean).join(" ");
    }

    get topGradientStyle() {
        return `opacity:${this.state.topGradientOpacity.toFixed(3)};`;
    }

    get bottomGradientStyle() {
        return `opacity:${this.state.bottomGradientOpacity.toFixed(3)};`;
    }

    itemKey(item, index) {
        return item?.key ?? item?.id ?? item?.value ?? `al-${index}`;
    }

    itemLabel(item) {
        if (typeof item === "string" || typeof item === "number") {
            return String(item);
        }
        return item?.label ?? item?.name ?? item?.title ?? String(item?.value ?? "");
    }

    itemClass(index) {
        return [
            "alter-animated-list__item",
            this.state.selectedIndex === index ? "is-selected" : "",
            this.props.itemClassName || "",
        ]
            .filter(Boolean)
            .join(" ");
    }

    _updateGradients() {
        const el = this.scrollRef.el;
        if (!el || !this.showGradientsVal) {
            this.state.topGradientOpacity = 0;
            this.state.bottomGradientOpacity = 0;
            return;
        }
        const {scrollTop, scrollHeight, clientHeight} = el;
        const maxScroll = Math.max(0, scrollHeight - clientHeight);
        if (maxScroll <= 2) {
            this.state.topGradientOpacity = 0;
            this.state.bottomGradientOpacity = 0;
            return;
        }
        this.state.topGradientOpacity = Math.min(scrollTop / 36, 1);
        const remaining = maxScroll - scrollTop;
        this.state.bottomGradientOpacity = remaining <= 2 ? 0 : Math.min(remaining / 36, 1);
    }

    _animateChildren() {
        this._needsAnimate = false;
        this._cancelAnimations();
        const container = this.contentRef.el;
        if (!container || this._isReduced()) {
            return;
        }
        let targets = [];
        if (this.hasItemsProp) {
            targets = Array.from(container.children);
        } else {
            const firstChild = container.firstElementChild;
            if (firstChild && firstChild.matches("ul, ol, div.app-grid") && firstChild.children.length > 0) {
                targets = Array.from(firstChild.children);
            } else {
                targets = Array.from(container.children);
            }
        }
        if (!targets.length) {
            return;
        }
        const staggerMs = Math.max(0, Math.round(Number(this.props.stagger ?? 0.032) * 1000));
        const durationMs = Math.max(80, Math.round(Number(this.props.duration ?? 0.24) * 1000));
        targets.slice(0, 48).forEach((node, idx) => {
            if (typeof node.animate !== "function") {
                return;
            }
            const anim = node.animate(
                [
                    {opacity: 0, transform: "translate3d(0, 8px, 0) scale(0.96)"},
                    {opacity: 1, transform: "translate3d(0, 0, 0) scale(1)"},
                ],
                {
                    duration: durationMs,
                    delay: Math.min(idx * staggerMs, 420),
                    easing: "cubic-bezier(0.22, 1, 0.36, 1)",
                    fill: "backwards",
                }
            );
            this._animations.push(anim);
        });
    }

    _scrollIndexIntoView(index) {
        const container = this.scrollRef.el;
        if (!container || index < 0) {
            return;
        }
        const selected = container.querySelector(`[data-al-index="${index}"]`);
        if (selected instanceof HTMLElement) {
            selected.scrollIntoView({block: "nearest", behavior: this._isReduced() ? "auto" : "smooth"});
        }
    }

    onScroll() {
        this._updateGradients();
    }

    onItemMouseEnter(index) {
        this.state.keyboardNav = false;
        this.state.selectedIndex = index;
    }

    onItemClick(item, index, ev) {
        this.state.selectedIndex = index;
        this.props.onItemSelect?.(item, index, ev);
    }

    onKeyDown(ev) {
        if (!this.enableArrowNavigationVal) {
            return;
        }
        if (!this.hasItemsProp) {
            const container = this.contentRef.el;
            if (!container) {
                return;
            }
            const focusables = Array.from(
                container.querySelectorAll('button:not(:disabled), [role="menuitem"]:not([aria-disabled="true"]), a[href]')
            );
            if (!focusables.length) {
                return;
            }
            const cur = focusables.indexOf(document.activeElement);
            if (ev.key === "ArrowDown") {
                ev.preventDefault();
                const next = cur < 0 ? 0 : Math.min(cur + 1, focusables.length - 1);
                focusables[next]?.focus();
            } else if (ev.key === "ArrowUp") {
                ev.preventDefault();
                const prev = cur <= 0 ? 0 : cur - 1;
                focusables[prev]?.focus();
            }
            return;
        }
        const count = this.itemsList.length;
        if (!count) {
            return;
        }
        if (ev.key === "ArrowDown") {
            ev.preventDefault();
            this.state.keyboardNav = true;
            const next = Math.min(this.state.selectedIndex + 1, count - 1);
            this.state.selectedIndex = next < 0 ? 0 : next;
            this._scrollIndexIntoView(this.state.selectedIndex);
        } else if (ev.key === "ArrowUp") {
            ev.preventDefault();
            this.state.keyboardNav = true;
            const prev = this.state.selectedIndex <= 0 ? 0 : this.state.selectedIndex - 1;
            this.state.selectedIndex = prev;
            this._scrollIndexIntoView(prev);
        } else if (ev.key === "Enter" && this.state.selectedIndex >= 0 && this.state.selectedIndex < count) {
            ev.preventDefault();
            const item = this.itemsList[this.state.selectedIndex];
            this.props.onItemSelect?.(item, this.state.selectedIndex, ev);
        }
    }
}

AnimatedList.template = "alter3d_workspace_ui.AnimatedList";
AnimatedList.props = {
    items: {type: Array, optional: true},
    onItemSelect: {type: Function, optional: true},
    showGradients: {type: Boolean, optional: true},
    enableArrowNavigation: {type: Boolean, optional: true},
    displayScrollbar: {type: Boolean, optional: true},
    initialSelectedIndex: {type: Number, optional: true},
    stagger: {type: Number, optional: true},
    duration: {type: Number, optional: true},
    replayKey: {type: [Number, String], optional: true},
    disableAnimations: {type: Boolean, optional: true},
    className: {type: String, optional: true},
    listClassName: {type: String, optional: true},
    itemClassName: {type: String, optional: true},
    role: {type: String, optional: true},
    ariaLabel: {type: String, optional: true},
    slots: {type: Object, optional: true},
};
