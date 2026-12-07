/* License LGPL-3.0 or later; Non-Destructive Global ERP Odometer Enhancer (FINAL_IMPLEMENTATION.md §2). */

import {registry} from "@web/core/registry";
import {buildRollModel} from "@alter3d_workspace_ui/components/react_bits/count_up.esm";

const CELL = 1.2;
const DURATION_SEC = 0.42;
const STAGGER_SEC = 0.025;
const MAX_CONCURRENT_ROLLS = 12;

const ELIGIBLE_SELECTOR = [
    ".o_kanban_record .o_field_monetary",
    ".o_form_view .o_field_monetary",
    ".o_form_view .o_field_percentage",
].join(", ");

const SKIP_ANCESTOR_SELECTOR = [
    ".alter-numeric",
    ".alter-odo-portal-layer",
    ".o_alter3d_workspace_root",
    ".wa-native-surface",
    "[data-wa-native]",
    ".o_list_table",
    ".o_field_one2many",
    ".o_field_many2many",
    ".o-form-buttonbox",
    ".oe_button_box",
    ".oe_stat_button",
    ".o_stat_info",
    ".o_pivot",
    ".o_pager",
    ".o_cp_pager",
    ".o_searchview",
    ".o_graph_renderer",
    ".o_calendar_renderer",
    ".o_field_cell_editing",
    ".o_field_phone",
    ".o_field_date",
    ".o_field_datetime",
    ".o_field_char",
    ".o_field_many2one",
    ".o_field_reference",
    "svg",
].join(", ");

const SKIP_FIELD_NAMES = new Set([
    "id",
    "res_id",
    "record_id",
    "object_id",
    "phone",
    "mobile",
    "ref",
    "name",
    "barcode",
    "default_code",
    "sequence",
    "priority",
    "port",
    "year",
    "vat",
    "nif",
    "nis",
    "rc",
    "ai",
    "zip",
    "create_date",
    "write_date",
]);

const clamp01 = (v) => Math.min(1, Math.max(0, v));
const smooth = (a, b, x) => {
    const t = clamp01((x - a) / (b - a));
    return t * t * (3 - 2 * t);
};
const mod10 = (v) => ((v % 10) + 10) % 10;

export function parseEligibleNumericText(rawText) {
    const text = String(rawText || "").trim();
    if (!text || text.length > 34) {
        return null;
    }
    if (
        /[:/\\@]/.test(text) ||
        /\+\d{2,}/.test(text) ||
        /^0[567]\d[\s.-]?\d{2}/.test(text) ||
        /[A-Za-z]{2,}\d+/.test(text) ||
        /\d+[hHmMsS]\s+\d+/.test(text)
    ) {
        return null;
    }

    const match = text.match(/^([^\d\-−+]*)([-−+]?)(\d(?:[\d\s\u00a0\u202f.,]*\d)?)([^\d]*)$/);
    if (!match) {
        return null;
    }
    const [, prefix, signRaw, numBody, suffix] = match;
    if (!numBody || /\d/.test(prefix) || /\d/.test(suffix)) {
        return null;
    }
    if (/^\d{2}[\s\u00a0\u202f]\d{2}[\s\u00a0\u202f]\d{2}/.test(numBody)) {
        return null;
    }

    let separator = "";
    let decimalSeparator = ".";
    let digits = 0;
    let normalizedNum = numBody;

    const hasComma = numBody.includes(",");
    const hasDot = numBody.includes(".");
    const hasSpace = /[\s\u00a0\u202f]/.test(numBody);

    if (hasSpace) {
        separator = "\u00a0";
        if (hasComma) {
            decimalSeparator = ",";
            const parts = numBody.split(",");
            if (parts.length !== 2) {
                return null;
            }
            digits = parts[1].length;
            normalizedNum = `${parts[0].replace(/[\s\u00a0\u202f]/g, "")}.${parts[1]}`;
        } else if (hasDot) {
            decimalSeparator = ".";
            const parts = numBody.split(".");
            if (parts.length !== 2) {
                return null;
            }
            digits = parts[1].length;
            normalizedNum = `${parts[0].replace(/[\s\u00a0\u202f]/g, "")}.${parts[1]}`;
        } else {
            normalizedNum = numBody.replace(/[\s\u00a0\u202f]/g, "");
        }
    } else if (hasComma && hasDot) {
        if (numBody.lastIndexOf(",") > numBody.lastIndexOf(".")) {
            separator = ".";
            decimalSeparator = ",";
            const idx = numBody.lastIndexOf(",");
            digits = numBody.length - idx - 1;
            normalizedNum = `${numBody.slice(0, idx).replace(/\./g, "")}.${numBody.slice(idx + 1)}`;
        } else {
            separator = ",";
            decimalSeparator = ".";
            const idx = numBody.lastIndexOf(".");
            digits = numBody.length - idx - 1;
            normalizedNum = `${numBody.slice(0, idx).replace(/,/g, "")}.${numBody.slice(idx + 1)}`;
        }
    } else if (hasComma) {
        const parts = numBody.split(",");
        if (parts.length === 2 && parts[1].length !== 3) {
            decimalSeparator = ",";
            digits = parts[1].length;
            normalizedNum = `${parts[0]}.${parts[1]}`;
        } else {
            separator = ",";
            normalizedNum = numBody.replace(/,/g, "");
        }
    } else if (hasDot) {
        const parts = numBody.split(".");
        if (parts.length === 2 && parts[1].length !== 3) {
            decimalSeparator = ".";
            digits = parts[1].length;
            normalizedNum = numBody;
        } else if (parts.length === 2 && parts[1].length === 3 && Number(parts[0]) === 0) {
            decimalSeparator = ".";
            digits = 3;
            normalizedNum = numBody;
        } else {
            decimalSeparator = ".";
            digits = parts.length === 2 ? parts[1].length : 0;
            normalizedNum = numBody;
        }
    }

    const numericValue = Number(normalizedNum) * (signRaw === "-" || signRaw === "−" ? -1 : 1);
    if (!Number.isFinite(numericValue) || digits > 4) {
        return null;
    }

    return {
        rawText: text,
        value: numericValue,
        digits,
        separator,
        decimalSeparator,
        prefix,
        suffix,
    };
}

function isReducedMotionNow() {
    const media =
        typeof window !== "undefined" && window.matchMedia
            ? window.matchMedia("(prefers-reduced-motion: reduce)").matches
            : false;
    return media || document.documentElement?.dataset?.alterMotion === "none";
}

function ensurePortalLayer() {
    let layer = document.querySelector(".alter-odo-portal-layer");
    if (!layer) {
        layer = document.createElement("div");
        layer.className = "alter-odo-portal-layer";
        layer.setAttribute("aria-hidden", "true");
        document.body.appendChild(layer);
    }
    return layer;
}

function isClippedByContainer(el, elRect) {
    const clipParent = el.closest(".o_form_sheet, .o_list_renderer, .table-responsive, .o_content");
    if (!clipParent) {
        return false;
    }
    const pRect = clipParent.getBoundingClientRect();
    return (
        elRect.right > pRect.right + 1 ||
        elRect.left < pRect.left - 1 ||
        elRect.bottom > pRect.bottom + 1 ||
        elRect.top < pRect.top - 1
    );
}

/**
 * Non-destructive floating overlay odometer roll.
 * NEVER detaches, replaces, or mutates OWL-owned Text nodes inside `host`!
 * While rolling, `host` gets `.alter-odo-rolling` (color: transparent) and an
 * aria-hidden floating overlay positioned directly over `host` animates the digits.
 * On completion, cancellation, scroll, edit mode, or text change, the overlay is
 * removed immediately so OWL's own live Text node is always directly visible.
 */
function runOverlayOdometerRoll(host, fromVal, parsed, spin, onFinish) {
    if (!host || !host.isConnected || isReducedMotionNow()) {
        onFinish?.();
        return () => {};
    }

    const rect = host.getBoundingClientRect();
    if (rect.width <= 0 || rect.height <= 0 || isClippedByContainer(host, rect)) {
        onFinish?.();
        return () => {};
    }

    const cs = getComputedStyle(host);
    const inkSource = host.querySelector("span, a") || host;
    const inkColor = getComputedStyle(inkSource).color || cs.color;
    const model = buildRollModel(fromVal, parsed.value, spin, {
        compact: false,
        decimals: parsed.digits,
        places: parsed.digits,
        separator: parsed.separator,
        decimalSeparator: parsed.decimalSeparator,
    });

    const layer = ensurePortalLayer();
    const overlay = document.createElement("span");
    overlay.className = "alter-odo-overlay alter-numeric alter-numeric--inline";
    overlay.setAttribute("aria-hidden", "true");

    const justify =
        cs.textAlign === "right" || cs.textAlign === "end"
            ? "flex-end"
            : cs.textAlign === "center"
              ? "center"
              : "flex-start";

    Object.assign(overlay.style, {
        left: `${rect.left}px`,
        top: `${rect.top}px`,
        width: `${rect.width}px`,
        height: `${rect.height}px`,
        paddingTop: cs.paddingTop,
        paddingRight: cs.paddingRight,
        paddingBottom: cs.paddingBottom,
        paddingLeft: cs.paddingLeft,
        fontSize: cs.fontSize,
        fontWeight: "600",
        color: inkColor,
        justifyContent: justify,
    });

    const roll = document.createElement("span");
    roll.className = "alter-cu-roll";

    if (parsed.prefix) {
        const pre = document.createElement("span");
        pre.className = "alter-cu-slot";
        pre.textContent = parsed.prefix;
        roll.appendChild(pre);
    }

    const slotNodes = [];
    model.slots.forEach((slot) => {
        const el = document.createElement("span");
        const collapsed = slot.isChar
            ? slot.enter || (slot.follow !== undefined && model.columns[slot.follow]?.enter)
            : slot.enter;
        el.className = `alter-cu-slot ${slot.isChar ? "alter-cu-char" : "alter-cu-col"}${
            collapsed ? " is-collapsed" : ""
        }`;
        if (slot.isChar) {
            el.textContent = slot.char;
        } else {
            const strip = document.createElement("span");
            strip.className = "alter-cu-strip";
            slot.cells.forEach((c) => {
                const cell = document.createElement("span");
                cell.className = "alter-cu-cell";
                cell.textContent = c.digit;
                strip.appendChild(cell);
            });
            el.appendChild(strip);
        }
        slotNodes.push(el);
        roll.appendChild(el);
    });

    if (parsed.suffix) {
        const suf = document.createElement("span");
        suf.className = "alter-cu-slot";
        suf.textContent = parsed.suffix;
        roll.appendChild(suf);
    }

    overlay.appendChild(roll);
    layer.appendChild(overlay);
    host.classList.add("alter-odo-rolling");

    const layout = model.columns;
    const stagger = layout.length > 1 ? Math.min(STAGGER_SEC, (DURATION_SEC * 0.4) / (layout.length - 1)) : 0;
    const span = Math.max(0.001, DURATION_SEC - stagger * (layout.length - 1));

    const columns = layout.map((col) => {
        const box = slotNodes[col.slotIndex];
        const strip = box?.firstElementChild;
        return {
            ...col,
            box,
            strip,
            cells: strip ? Array.from(strip.children) : [],
            width: box ? box.scrollWidth : 0,
            base: Math.floor(col.from),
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
        node.style.width = settled ? "" : `${(presence * width).toFixed(2)}px`;
        node.style.opacity = settled ? "" : presence.toFixed(3);
    };

    const startedAt = performance.now();
    let raf = 0;
    let cleaned = false;

    const cleanup = () => {
        if (cleaned) {
            return;
        }
        cleaned = true;
        cancelAnimationFrame(raf);
        raf = 0;
        host.classList.remove("alter-odo-rolling");
        overlay.remove();
        onFinish?.();
    };

    const render = (t) => {
        const overall = clamp01(t / DURATION_SEC);
        columns.forEach((col, index) => {
            if (!col.strip) {
                return;
            }
            const u = clamp01((t - index * stagger) / span);
            const pos = col.from + col.delta * u;
            const base = Math.floor(pos);
            if (base !== col.base) {
                col.base = base;
                col.cells.forEach((cellEl, offset) => {
                    cellEl.textContent = String(mod10(base + offset - 1));
                });
            }
            col.strip.style.transform = `translateY(${(-(1 + pos - base) * CELL).toFixed(4)}em)`;
            if (col.enter || col.leave) {
                col.presence = col.enter ? smooth(0, 0.45, u) : 1 - smooth(0.55, 1, u);
                fade(col.box, col.width, col.presence, col.enter && u >= 1);
            }
        });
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
    };

    const tick = (now) => {
        raf = 0;
        if (cleaned || !host.isConnected || host.querySelector("input, textarea, select")) {
            cleanup();
            return;
        }
        // Keep overlay aligned if container shifted slightly; cancel cleanly if hidden/scrolled/clipped
        const curRect = host.getBoundingClientRect();
        if (curRect.width <= 0 || curRect.height <= 0 || isClippedByContainer(host, curRect)) {
            cleanup();
            return;
        }
        if (Math.abs(curRect.left - rect.left) > 0.5 || Math.abs(curRect.top - rect.top) > 0.5) {
            overlay.style.left = `${curRect.left}px`;
            overlay.style.top = `${curRect.top}px`;
            overlay.style.width = `${curRect.width}px`;
            overlay.style.height = `${curRect.height}px`;
        }
        // Abort immediately if OWL already mutated the live host text!
        const liveText = host.textContent?.trim() || "";
        if (liveText !== parsed.rawText) {
            cleanup();
            return;
        }
        const elapsed = (now - startedAt) / 1000;
        if (elapsed < DURATION_SEC) {
            render(elapsed);
            raf = requestAnimationFrame(tick);
        } else {
            render(Infinity);
            cleanup();
        }
    };
    raf = requestAnimationFrame(tick);

    return cleanup;
}

export const erpOdometerEnhancerService = {
    dependencies: [],

    start(env) {
        if (typeof document === "undefined" || typeof MutationObserver === "undefined") {
            return {};
        }

        const tracked = new WeakMap();
        const activeCancels = new Set();
        let activeRolls = 0;
        let scanScheduled = false;

        const cancelAllActiveRolls = () => {
            for (const fn of [...activeCancels]) {
                fn();
            }
            activeCancels.clear();
        };

        const isEligibleContainer = (el) => {
            if (!(el instanceof HTMLElement) || !el.isConnected) {
                return false;
            }
            if (el.closest(SKIP_ANCESTOR_SELECTOR)) {
                return false;
            }
            if (el.querySelector("input, textarea, select, [contenteditable='true'], button, a")) {
                return false;
            }
            const fieldName = el.getAttribute("name") || el.closest("[name]")?.getAttribute("name") || "";
            if (fieldName && (SKIP_FIELD_NAMES.has(fieldName) || fieldName.endsWith("_id"))) {
                return false;
            }
            if (el.children.length > 1) {
                return false;
            }
            if (el.children.length === 1 && !el.firstElementChild?.matches("span")) {
                return false;
            }
            return true;
        };

        const resolveTarget = (container) =>
            container.children.length === 1 && container.firstElementChild?.matches("span")
                ? container.firstElementChild
                : container;

        const playNode = (target, fromVal, parsed, spin) => {
            const meta = tracked.get(target);
            if (!meta) {
                return;
            }
            if (meta.cancel) {
                meta.cancel();
            }
            if (activeRolls >= MAX_CONCURRENT_ROLLS && !spin) {
                meta.played = true;
                return;
            }
            meta.running = true;
            activeRolls += 1;
            let cancelFn = null;
            cancelFn = runOverlayOdometerRoll(target, fromVal, parsed, spin, () => {
                meta.running = false;
                if (meta.cancel === cancelFn) {
                    meta.cancel = null;
                }
                if (cancelFn) {
                    activeCancels.delete(cancelFn);
                }
                activeRolls = Math.max(0, activeRolls - 1);
            });
            meta.cancel = cancelFn;
            activeCancels.add(cancelFn);
        };

        const viewObserver =
            typeof IntersectionObserver !== "undefined"
                ? new IntersectionObserver(
                      (entries) => {
                          for (const entry of entries) {
                              if (!entry.isIntersecting) {
                                  continue;
                              }
                              const target = entry.target;
                              viewObserver.unobserve(target);
                              const meta = tracked.get(target);
                              if (!meta || meta.played) {
                                  continue;
                              }
                              meta.played = true;
                              playNode(target, 0, meta.parsed, false);
                          }
                      },
                      {threshold: 0.05}
                  )
                : null;

        const enhanceNode = (container) => {
            const target = resolveTarget(container);
            const existing = tracked.get(target);

            if (!isEligibleContainer(container)) {
                if (existing?.cancel) {
                    existing.cancel();
                }
                return;
            }

            const rawText = target.textContent?.trim() || "";
            const parsed = parseEligibleNumericText(rawText);
            if (!parsed) {
                if (existing?.cancel) {
                    existing.cancel();
                }
                tracked.delete(target);
                return;
            }

            if (existing) {
                if (existing.rawText === rawText) {
                    return;
                }
                // Reactive OWL value update (e.g. list sum footer after filter, SO subtotal after qty onchange):
                // Cancel any active roll immediately so OWL's updated Text node is never obscured, then roll old -> new!
                const prevVal = existing.parsed ? existing.parsed.value : 0;
                if (existing.cancel) {
                    existing.cancel();
                }
                existing.rawText = rawText;
                existing.parsed = parsed;
                if (!isReducedMotionNow() && existing.played) {
                    playNode(target, prevVal, parsed, false);
                }
                return;
            }

            const meta = {container, rawText, parsed, played: false, running: false, cancel: null};
            tracked.set(target, meta);

            if (isReducedMotionNow()) {
                meta.played = true;
                return;
            }

            if (viewObserver) {
                viewObserver.observe(target);
            } else {
                meta.played = true;
                playNode(target, 0, parsed, false);
            }
        };

        const enhancedCards = new WeakSet();
        const enhancedAvatars = new WeakSet();
        const avatarSvgCache = new Map();

        const isSvgOrPlaceholderAvatar = (src) => {
            if (!src) {
                return Promise.resolve(false);
            }
            if (
                src.startsWith("data:image/svg+xml") ||
                src.includes("avatar_grey") ||
                src.includes("placeholder")
            ) {
                return Promise.resolve(true);
            }
            if (!src.includes("/web/image") || !src.includes("avatar")) {
                return Promise.resolve(false);
            }
            if (avatarSvgCache.has(src)) {
                return avatarSvgCache.get(src);
            }
            const probe = fetch(src, {method: "HEAD", credentials: "same-origin"})
                .then((res) => (res.headers.get("content-type") || "").toLowerCase().includes("svg"))
                .catch(() => false);
            avatarSvgCache.set(src, probe);
            return probe;
        };

        const extractMonogram = (card) => {
            const selectors = [
                "[name='complete_name']",
                "[name='display_name']",
                ".o_kanban_record_title",
                ".o_kanban_card_header_title",
                "main .fw-bold",
                ".fw-bold.fs-5",
                "main strong",
                "strong",
                ".fs-5",
                ".o_field_char:not(.o_alter_partner_phone):not([name='phone']):not([name='ref'])",
            ];
            let raw = "";
            for (const sel of selectors) {
                const candidate = card.querySelector(sel);
                const txt = (candidate?.textContent || "").trim();
                if (txt && !/^[+\d\s().-]+$/.test(txt)) {
                    raw = txt;
                    break;
                }
            }
            if (!raw) {
                const mainEl = card.querySelector("main");
                const firstLine = (mainEl?.textContent || "")
                    .split(/\r?\n/)
                    .map((s) => s.trim())
                    .find((s) => s && !/^[+\d\s().-]+$/.test(s));
                raw = firstLine || "";
            }
            if (!raw) {
                return "AS";
            }
            const parts = raw
                .replace(/[^\p{L}\p{N}\s-]/gu, " ")
                .split(/[\s-]+/)
                .filter(Boolean);
            if (parts.length >= 2) {
                return `${parts[0][0]}${parts[1][0]}`.toUpperCase();
            }
            if (parts.length === 1) {
                return parts[0].slice(0, 2).toUpperCase();
            }
            return raw.slice(0, 2).toUpperCase();
        };

        const enhanceKanbanCards = (root) => {
            const cards = root.querySelectorAll(".o_kanban_renderer .o_kanban_record");
            if (!cards.length) {
                return;
            }
            const reduced = isReducedMotionNow();
            cards.forEach((card, idx) => {
                if (!(card instanceof HTMLElement)) {
                    return;
                }
                if (!enhancedCards.has(card)) {
                    enhancedCards.add(card);
                    let spotRaf = 0;
                    let pendingSpot = null;
                    const flushSpot = () => {
                        spotRaf = 0;
                        if (!pendingSpot || !card.isConnected) {
                            return;
                        }
                        if (pendingSpot.x !== null) {
                            card.style.setProperty("--kb-x", `${pendingSpot.x.toFixed(1)}px`);
                            card.style.setProperty("--kb-y", `${pendingSpot.y.toFixed(1)}px`);
                        }
                        card.style.setProperty("--kb-hot", String(pendingSpot.hot));
                    };
                    const scheduleSpot = (x, y, hot) => {
                        pendingSpot = {x, y, hot};
                        if (!spotRaf) {
                            spotRaf = requestAnimationFrame(flushSpot);
                        }
                    };
                    card.addEventListener(
                        "pointerenter",
                        (ev) => {
                            if (isReducedMotionNow() || ev.pointerType === "touch") {
                                return;
                            }
                            const rect = card.getBoundingClientRect();
                            scheduleSpot(ev.clientX - rect.left, ev.clientY - rect.top, 1);
                        },
                        {passive: true}
                    );
                    card.addEventListener(
                        "pointermove",
                        (ev) => {
                            if (isReducedMotionNow() || ev.pointerType === "touch") {
                                return;
                            }
                            const rect = card.getBoundingClientRect();
                            scheduleSpot(ev.clientX - rect.left, ev.clientY - rect.top, 1);
                        },
                        {passive: true}
                    );
                    card.addEventListener(
                        "pointerleave",
                        () => {
                            scheduleSpot(null, null, 0);
                        },
                        {passive: true}
                    );

                    if (!reduced) {
                        card.style.setProperty("--kb-delay", `${Math.min(idx * 24, 320)}ms`);
                        card.dataset.alterKbEnter = "ready";
                        requestAnimationFrame(() => {
                            if (card.isConnected) {
                                card.dataset.alterKbEnter = "in";
                            }
                        });
                    }
                }

                // Replace stock Odoo yellow/lime SVG placeholder avatars with Cobalt/Slate Geist monograms
                const imgs = card.querySelectorAll(
                    "aside.o_kanban_aside_full img, .o_kanban_image_fill_left img, .o_kanban_image img, aside img, img.o_avatar"
                );
                for (const img of imgs) {
                    if (!(img instanceof HTMLImageElement) || enhancedAvatars.has(img)) {
                        continue;
                    }
                    const asideFrame = img.closest(
                        "aside.o_kanban_aside_full, .o_kanban_image_fill_left, .o_kanban_image, .o_image_64_cover"
                    );
                    const container =
                        asideFrame || img.closest(".o_field_image, .o_avatar") || img.parentElement;
                    if (!container || container.querySelector(".o_alter_monogram_tile")) {
                        continue;
                    }
                    enhancedAvatars.add(img);
                    const src = img.getAttribute("src") || "";
                    isSvgOrPlaceholderAvatar(src).then((isStock) => {
                        if (!isStock || !img.isConnected || !container.isConnected) {
                            return;
                        }
                        if (container.querySelector(".o_alter_monogram_tile")) {
                            return;
                        }
                        img.classList.add("d-none");
                        img.style.display = "none";
                        let wrap = img.parentElement;
                        while (wrap && wrap !== container && container.contains(wrap)) {
                            if (!wrap.querySelector(".o_alter_monogram_tile") && !(wrap.textContent || "").trim()) {
                                wrap.classList.add("o_alter_hidden_avatar_wrap");
                            }
                            wrap = wrap.parentElement;
                        }
                        container.classList.add("o_alter_has_monogram");
                        const tile = document.createElement("span");
                        tile.className = "o_alter_monogram_tile";
                        tile.setAttribute("aria-hidden", "true");
                        tile.textContent = extractMonogram(card);
                        container.appendChild(tile);
                    });
                }
            });
        };

        const scan = () => {
            scanScheduled = false;
            const root = document.querySelector(".o_action_manager");
            if (!root) {
                return;
            }
            const nodes = root.querySelectorAll(ELIGIBLE_SELECTOR);
            for (const node of nodes) {
                enhanceNode(node);
            }
            enhanceKanbanCards(root);
        };

        const scheduleScan = () => {
            if (scanScheduled) {
                return;
            }
            scanScheduled = true;
            requestAnimationFrame(scan);
        };

        // Observe characterData + childList + subtree so OWL blockdom Text.nodeValue updates are caught instantaneously!
        const observer = new MutationObserver((mutations) => {
            let needsScan = false;
            for (const m of mutations) {
                const el = m.target instanceof Element ? m.target : m.target?.parentElement;
                if (!el || el.closest(".alter-odo-portal-layer")) {
                    continue;
                }
                // If an actively rolling target or its ancestor mutated, cancel its overlay immediately
                const rolling = el.classList.contains("alter-odo-rolling")
                    ? el
                    : el.closest(".alter-odo-rolling");
                if (rolling) {
                    const meta = tracked.get(rolling);
                    if (meta?.cancel) {
                        meta.cancel();
                    }
                }
                needsScan = true;
            }
            if (needsScan) {
                scheduleScan();
            }
        });

        const attach = () => {
            const target = document.querySelector(".o_action_manager") || document.body;
            if (target) {
                observer.observe(target, {childList: true, subtree: true, characterData: true});
                scheduleScan();
            }
        };

        if (document.readyState === "loading") {
            document.addEventListener("DOMContentLoaded", attach, {once: true});
        } else {
            attach();
        }

        window.addEventListener("scroll", cancelAllActiveRolls, {passive: true, capture: true});
        window.addEventListener("resize", cancelAllActiveRolls, {passive: true});
        env.bus.addEventListener("ALTER3D:THEME_CHANGED", () => {
            // Cancel any in-flight floating overlay sampled under the old palette without triggering a replay
            cancelAllActiveRolls();
        });
        env.bus.addEventListener("ACTION_MANAGER:UI-UPDATED", () => {
            cancelAllActiveRolls();
            scheduleScan();
        });

        return {
            rescan: scheduleScan,
            cancelActiveRolls: cancelAllActiveRolls,
        };
    },
};

registry.category("services").add("alter3d_erp_odometer", erpOdometerEnhancerService);
