/* License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl-3.0). */

import {Component, onMounted, onPatched, onWillStart, onWillUnmount, useRef, useState} from "@odoo/owl";
import {useHotkey} from "@web/core/hotkeys/hotkey_hook";
import {_t} from "@web/core/l10n/translation";
import {registry} from "@web/core/registry";
import {useService} from "@web/core/utils/hooks";

import {AlterCountUp} from "@alter3d_workspace_ui/components/react_bits/count_up.esm";
import {AlterPillNav} from "@alter3d_workspace_ui/components/react_bits/pill_nav.esm";
import {AnimatedContent} from "@alter3d_workspace_ui/components/react_bits/animated_content.esm";
import {AnimatedList} from "@alter3d_workspace_ui/components/react_bits/animated_list.esm";
import {BlurShinyText} from "@alter3d_workspace_ui/components/react_bits/blur_shiny_text.esm";
import {ClickSpark} from "@alter3d_workspace_ui/components/react_bits/click_spark.esm";
import {FuseButton} from "@alter3d_workspace_ui/components/react_bits/fuse_button.esm";
import {FuzzyText} from "@alter3d_workspace_ui/components/react_bits/fuzzy_text.esm";
import {LatticeLoader} from "@alter3d_workspace_ui/components/react_bits/lattice_loader.esm";
import {attachMagicBento} from "@alter3d_workspace_ui/components/react_bits/magic_bento_engine.esm";
import {SpotlightCard} from "@alter3d_workspace_ui/components/react_bits/spotlight_card.esm";
import {StatusMark} from "@alter3d_workspace_ui/components/react_bits/status_mark.esm";
import {StrandsOrb} from "@alter3d_workspace_ui/components/react_bits/strands_orb.esm";
import {SwipeRow} from "@alter3d_workspace_ui/components/react_bits/swipe_row.esm";
import {VoicePill} from "@alter3d_workspace_ui/components/react_bits/voice_pill.esm";
import {WakeSlider} from "@alter3d_workspace_ui/components/react_bits/wake_slider.esm";
import {ADHKAR_LIST, BASMALA_TEXT, QURAN_AYAT} from "@alter3d_workspace_ui/components/workspace_dashboard/spiritual_feed.esm";

const STRANDS_ORB_COLORS = ["#0507e7", "#cecece", "#252797", "#5634ea", "#3b82f6", "#cecece", "#06b6d4"];
const ORB_COLOR_PRESETS = [
    {key: "cobalt", label: "Cobalt", labelFr: "Cobalt", colors: ["#0507e7", "#cecece", "#5634ea", "#06b6d4"]},
    {key: "ember", label: "Ember", labelFr: "Ambre Royal", colors: ["#166fff", "#f59e0b", "#7c3aed", "#ec4899"]},
    {key: "cyan", label: "Cyan", labelFr: "Glacier", colors: ["#0284c7", "#e0f2fe", "#2563eb", "#22d3ee"]},
    {key: "emerald", label: "Emerald", labelFr: "Émeraude", colors: ["#059669", "#d1fae5", "#0d9488", "#34d399"]},
    {key: "gold", label: "Gold", labelFr: "Or Mushaf", colors: ["#b45309", "#fef3c7", "#d97706", "#f59e0b"]},
];
const GRID_ROW_UNIT_PX = 2;
const GRID_ROW_GAP_PX = 8;
const GRID_ROW_PITCH_PX = GRID_ROW_UNIT_PX + GRID_ROW_GAP_PX;
const MIN_WIDGET_HEIGHT_PX = 80;
const MAX_WIDGET_HEIGHT_PX = 2400;
const DEFAULT_WIDGET_EST_HEIGHT = {
    ops_brand_welcome: 236,
    ops_live_pulse_radar: 236,
    ops_voice_quick_note: 240,
    ops_workshop_activity_chart: 276,
    ops_watchtower_printers: 276,
    ops_kpi_primary: 124,
    ops_kpi_active_jobs: 124,
    ops_kpi_dispatch: 124,
    ops_kpi_open_filament: 124,
    ops_print_queue: 256,
    ops_workspace_bento: 256,
    ops_live_whatsapp_inbox: 276,
    ops_live_ai_chat: 256,
    ops_social_accounts: 188,
};
const SPIRITUAL_MODES = ["full_ayah", "full_dhikr", "random_single"];
const SPIRITUAL_INTERVALS = [1, 5, 10, 15, 30];
const SPIRITUAL_PREFS_STORAGE_KEY = "alter3d_spiritual_prefs_v1";

const WIDTH_MODES = [
    {key: "quarter", cols: 3, label: "25%"},
    {key: "golden_minor", cols: 5, label: "38% φ"},
    {key: "medium", cols: 6, label: "50%"},
    {key: "golden_major", cols: 7, label: "62% φ"},
    {key: "three_quarter", cols: 9, label: "75%"},
    {key: "full", cols: 12, label: "100%"},
];

const WIDTH_COLS_MAP = {
    quarter: 3,
    small: 4,
    golden_minor: 5,
    medium: 6,
    golden_major: 7,
    wide: 8,
    three_quarter: 9,
    full: 12,
};

const COLS_TO_WIDTH_MODE = {
    2: "quarter",
    3: "quarter",
    4: "small",
    5: "golden_minor",
    6: "medium",
    7: "golden_major",
    8: "wide",
    9: "three_quarter",
    10: "three_quarter",
    11: "full",
    12: "full",
};

const HEIGHT_MODES = [
    {key: "auto", minPx: 0},
    {key: "short", minPx: 168},
    {key: "medium", minPx: 260},
    {key: "tall", minPx: 380},
];

const HEIGHT_PX_MAP = {
    auto: 0,
    short: 168,
    compact: 184,
    medium: 260,
    golden: 330,
    tall: 400,
};

export class Alter3dAdjustableWorkspace extends Component {
    setup() {
        this.orm = useService("orm");
        this.actionService = useService("action");
        this.notification = useService("notification");
        this.uiState = useService("alter3d_ui_state");
        this.sharedState = useState(this.uiState.state);

        this.widthModes = WIDTH_MODES;
        this.heightModes = HEIGHT_MODES;
        this.rootRef = useRef("overviewRoot");
        this.upperBentoRef = useRef("upperBento");
        this.lowerBentoRef = useRef("lowerBento");
        this.dragPreviewRef = useRef("dragPreview");
        this.waDialogRef = useRef("waDialog");
        this.waFeedRef = useRef("waFeed");

        this._timers = new Set();
        this._upperBento = null;
        this._upperBentoEl = null;
        this._lowerBento = null;
        this._lowerBentoEl = null;
        this._lastBentoTheme = null;
        this._lastBentoReduced = null;
        this._pendingBentoReplay = false;
        this._resizeSession = null;
        this._pointerDrag = null;
        this._pointerDragRaf = 0;
        this._gridResizeObserver = null;
        this._observedCardEls = new Set();
        this._waTriggerEl = null;
        this._waSavedScrollTop = 0;
        this._liveSyncIntervalId = null;
        this._clockIntervalId = null;
        this._liveRefreshInFlight = false;
        this._boundPointerMove = this._onResizePointerMove.bind(this);
        this._boundPointerUp = this._onResizePointerUp.bind(this);
        this._boundDragPointerMove = this._onDragPointerMove.bind(this);
        this._boundDragPointerUp = this._onDragPointerUp.bind(this);
        this._boundDragKeyDown = this._onDragKeyDown.bind(this);
        this.boundOnProdPeriodSelect = this.onProdPeriodSelect.bind(this);
        this.boundOnBentoSectionSelect = this.onBentoSectionSelect.bind(this);
        this.boundConfirmResetLayout = this.confirmResetLayout.bind(this);
        this.boundCancelResetLayout = this.cancelResetLayout.bind(this);
        this.boundOnVoiceMemoStop = this.onVoiceMemoStop.bind(this);
        this.boundOnVoiceMemoTranscript = this.onVoiceMemoTranscript.bind(this);
        this.boundOnWaVoiceStop = this.onWaVoiceStop.bind(this);
        this.boundOnWaVoiceTranscript = this.onWaVoiceTranscript.bind(this);
        this.boundOnAiVoiceStop = this.onAiVoiceStop.bind(this);
        this.boundOnAiVoiceTranscript = this.onAiVoiceTranscript.bind(this);
        this.boundOnPulseRowAction = this.onPulseRowAction.bind(this);
        this.boundOnPulseRowClick = this.onPulseRowClick.bind(this);
        this.boundOnPulseFuseAction = this.onPulseFuseAction.bind(this);
        this.boundOnQueueRowAction = this.onQueueRowAction.bind(this);
        this.boundOnQueueRowClick = this.onQueueRowClick.bind(this);

        this._onBusWaRestore = () => {
            this.setWaDisplayMode("expanded");
        };
        this._onBusWaOpenThread = (ev) => {
            const rawKey =
                ev?.detail?.threadKey ??
                ev?.detail?.thread_key ??
                ev?.detail?.threadId ??
                ev?.detail?.id;
            if (rawKey !== undefined && rawKey !== null && rawKey !== "") {
                const keyStr = String(rawKey);
                const matched = this.waThreads.find(
                    (t) => String(t.id) === keyStr || (t.partner_id && String(t.partner_id) === keyStr)
                );
                const resolvedKey = matched ? String(matched.id) : keyStr;
                this.state.waActiveThreadId = resolvedKey;
                this.state.waReadThreads = {...this.state.waReadThreads, [resolvedKey]: true};
                this.state.waMobilePane = "thread";
                this._persistWaStore();
                this.uiState?.setWaUnreadCount?.(this.waTotalUnreadCount);
                this._markWaThreadReadOnServer(resolvedKey);
                if (!matched) {
                    this._silentLiveRefresh();
                }
            }
            this.setWaDisplayMode("expanded");
        };
        this._onBusLiveSyncPulse = () => {
            this._silentLiveRefresh();
        };
        this._onVisibilityChange = () => {
            if (typeof document !== "undefined" && document.visibilityState === "visible") {
                this._silentLiveRefresh();
            }
        };
        this._onBusWaStateChanged = (ev) => {
            const nextMode = ev?.detail?.mode;
            if (nextMode && nextMode !== this.state.waDisplayMode) {
                this._applyWaDisplayMode(nextMode, null, false);
            }
        };
        this._onBusThemeChanged = () => {
            this.state.themeRevision += 1;
        };
        this._onDocCompInspectorPointerDown = (ev) => {
            if (this.state.openComponentEditorId === null) {
                return;
            }
            const target = ev.target;
            if (
                target instanceof Element &&
                (target.closest(".o_widget_comp_inspector") ||
                    target.closest('[data-testid^="edit-elements-btn-"]') ||
                    target.closest('[data-testid^="comp-inspector-btn-"]'))
            ) {
                return;
            }
            this.closeComponentEditor();
        };
        this._onDocCompInspectorKeyDown = (ev) => {
            if (ev.key === "Escape" && this.state.openComponentEditorId !== null) {
                ev.preventDefault();
                ev.stopPropagation();
                this.closeComponentEditor();
            }
        };

        useHotkey(
            "escape",
            () => this._closeTopOverlay(),
            {
                bypassEditableProtection: true,
                isAvailable: () =>
                    Boolean(
                        this.state.waLightboxMedia ||
                            this.state.openComponentEditorId !== null ||
                            this.state.focusedWidgetId ||
                            this.state.waDisplayMode === "expanded" ||
                            this.state.rbActiveJobModal ||
                            this.state.activePrinterModal ||
                            this.state.prodDetailModal ||
                            this.state.confirmReset
                    ),
            }
        );

        this._mediaQuery =
            typeof window !== "undefined" && window.matchMedia
                ? window.matchMedia("(prefers-reduced-motion: reduce)")
                : null;
        this._onMediaChange = (ev) => {
            this.state.reducedMotion = Boolean(ev.matches);
        };

        const persistedWa = this._hydratePersistedWaStore();
        const persistedSpiritual = this._hydrateSpiritualPrefs();
        this._waPreExpandMode = persistedWa.preExpandMode || "dashboard";
        this._waScrollByThread = {...(persistedWa.scrollByThread || {})};
        const initialWaMode = this.uiState?.state?.waDisplayMode || "dashboard";

        this.state = useState({
            loading: true,
            reloading: false,
            loadError: "",
            themeRevision: 0,
            replayKey: 0,
            reducedMotion: Boolean(this._mediaQuery && this._mediaQuery.matches),

            // Production chart state
            prodPeriod: "7d",
            chartFocusKey: null,
            prodDetailModal: false,

            // Workspace Bento filter
            bentoGroup: "all",

            // Printer fleet sync & modals
            fleetSyncStatus: "idle",
            syncingPrinterId: null,
            lastFleetSyncedAt: "",
            activePrinterModal: null,

            // Print queue QC modal
            rbActiveJobModal: null,
            rbQcDimensionalOk: false,
            rbQcSurfaceOk: false,
            rbAcceptingQc: false,

            // Full Adjustable Edit Layout state (draft / save / cancel / reset)
            editLayout: false,
            draftWidgets: null,
            draftDensity: "comfortable",
            draftAnimationLevel: "subtle",
            draftSpiritualMode: persistedSpiritual.mode,
            draftSpiritualIntervalMin: persistedSpiritual.intervalMin,
            savingLayout: false,
            layoutSaveError: "",
            confirmReset: false,
            draggingWidgetId: null,
            draggingGalleryItem: null,
            dragOverWidgetId: null,
            dragInsertPosition: null,
            dragOverEndZone: false,
            pointerDragActive: null,
            pointerDragGhost: null,
            resizingCardId: null,
            resizePreviewWidth: null,
            resizePreviewHeight: null,
            resizePreviewCols: null,
            resizePreviewColStart: null,
            resizePreviewRowStart: null,
            resizePreviewHeightPx: null,
            openComponentEditorId: null,
            measuredCardHeights: {},
            measuredEditBarHeights: {},

            // Live studio clock, Quran/Adhkar (single-item Mushaf) & Voice Quick Memos + Focus Pop-Out
            studioClock: this._formatClockNow(),
            clockParts: this._getClockParts(),
            ayahIdx: new Date().getMinutes() % QURAN_AYAT.length,
            dhikrIdx: new Date().getHours() % ADHKAR_LIST.length,
            randomPoolIdx: new Date().getMinutes() % (QURAN_AYAT.length + ADHKAR_LIST.length),
            spiritualDisplayMode: persistedSpiritual.mode,
            spiritualIntervalMin: persistedSpiritual.intervalMin,
            focusedWidgetId: null,
            compactExpandedIds: {},
            voiceRecipient: "general",
            voiceDraftText: "",
            localVoiceMemos: [],
            voiceMemoSendingId: null,
            sendingTeamMemo: false,

            // 3-State WhatsApp Controller (hydrated from alter3d_ui_state + sessionStorage)
            waDisplayMode: initialWaMode === "expanded" ? "dashboard" : initialWaMode,
            waActiveThreadId: persistedWa.activeThreadId || "",
            waSearchQuery: "",
            waMobilePane: "list",
            waSelectedCustomerId: "",
            waDraftsByThread: {...(persistedWa.draftsByThread || {})},
            waReadThreads: {...(persistedWa.readThreads || {})},
            waSending: false,
            waLightboxMedia: null,
            waApprovingId: 0,
            waSendingDevis: false,
            waSyncing: false,
            lastWaSyncedAt: "",

            // 3-Role ERP Assistant
            aiPromptInput: "",
            aiSubmitting: false,
            aiDecidingId: null,
            aiShowHistory: false,
            aiShowSuggestions: false,
            aiShowHelp: false,
            aiSpeakingId: null,

            // Live backend payload
            payload: {
                dashboard_id: 0,
                user_name: "",
                user_lang: "en_US",
                is_french: false,
                company_id: 0,
                company_name: "Alter 3D Print",
                brand_slogan: "A different way to make it.",
                role_title: "",
                can_view_financial: false,
                can_view_whatsapp: false,
                can_sync_printers: false,
                wa_unread_count: 0,
                density: "comfortable",
                animation_level: "subtle",
                ui_theme_mode: "dark",
                theme_mode: "dark",
                theme_preview: "dark",
                overview_pilot: null,
                visible_cards: [],
                hidden_widgets: [],
                customizer_items: [],
                available_to_pin: [],
            },
        });

        onWillStart(async () => {
            await this.refreshWorkspace(false);
        });

        onMounted(() => {
            if (this._mediaQuery?.addEventListener) {
                this._mediaQuery.addEventListener("change", this._onMediaChange);
            }
            document.addEventListener("visibilitychange", this._onVisibilityChange);
            document.addEventListener("pointerdown", this._onDocCompInspectorPointerDown, true);
            document.addEventListener("keydown", this._onDocCompInspectorKeyDown);
            this.env.bus.addEventListener("ALTER3D:WA_RESTORE", this._onBusWaRestore);
            this.env.bus.addEventListener("ALTER3D:WA_OPEN_THREAD", this._onBusWaOpenThread);
            this.env.bus.addEventListener("ALTER3D:LIVE_SYNC_PULSE", this._onBusLiveSyncPulse);
            this.env.bus.addEventListener("ALTER3D:WA_STATE_CHANGED", this._onBusWaStateChanged);
            this.env.bus.addEventListener("ALTER3D:THEME_CHANGED", this._onBusThemeChanged);
            if (this.uiState?.state?.waDisplayMode === "expanded") {
                this._applyWaDisplayMode("expanded", null, false);
            }
            this._syncWaDialogElement();
            this._syncMagicBentoInstances();
            this._syncCardResizeObserver();
            this._startLiveSyncPolling();
            this._startStudioClock();
        });

        onPatched(() => {
            this._syncWaDialogElement();
            this._syncMagicBentoInstances();
            this._syncCardResizeObserver();
            if (this._pendingBentoReplay) {
                this._pendingBentoReplay = false;
                this._upperBento?.replay();
                this._lowerBento?.replay();
            }
        });

        onWillUnmount(() => {
            this._stopLiveSyncPolling();
            this._stopStudioClock();
            this._captureCurrentWaFeedScroll();
            this._persistWaStore();
            this._destroyMagicBentoInstances();
            this._destroyCardResizeObserver();
            this._cleanupResizeListeners();
            this._cleanupPointerDrag();
            this._clearAllTimers();
            document.removeEventListener("visibilitychange", this._onVisibilityChange);
            document.removeEventListener("pointerdown", this._onDocCompInspectorPointerDown, true);
            document.removeEventListener("keydown", this._onDocCompInspectorKeyDown);
            if (this._mediaQuery?.removeEventListener) {
                this._mediaQuery.removeEventListener("change", this._onMediaChange);
            }
            this.env.bus.removeEventListener("ALTER3D:WA_RESTORE", this._onBusWaRestore);
            this.env.bus.removeEventListener("ALTER3D:WA_OPEN_THREAD", this._onBusWaOpenThread);
            this.env.bus.removeEventListener("ALTER3D:LIVE_SYNC_PULSE", this._onBusLiveSyncPulse);
            this.env.bus.removeEventListener("ALTER3D:WA_STATE_CHANGED", this._onBusWaStateChanged);
            this.env.bus.removeEventListener("ALTER3D:THEME_CHANGED", this._onBusThemeChanged);
        });
    }

    // ------------------------------------------------------------------
    // Timers, Theme, Locale & Labels
    // ------------------------------------------------------------------
    _setTimer(fn, ms) {
        const id = window.setTimeout(() => {
            this._timers.delete(id);
            fn();
        }, ms);
        this._timers.add(id);
        return id;
    }

    _clearAllTimers() {
        for (const id of this._timers) {
            window.clearTimeout(id);
        }
        this._timers.clear();
    }

    get isFrench() {
        if (this.sharedState?.loaded) {
            return Boolean(this.sharedState.isFrench);
        }
        return Boolean(
            this.state.payload.is_french ||
                (this.state.payload.user_lang || "").toLowerCase().startsWith("fr")
        );
    }

    get localeTag() {
        return this.isFrench ? "fr-FR" : "en-US";
    }

    get surfaceTone() {
        void this.state.themeRevision;
        if (this.sharedState?.surfaceTone) {
            return this.sharedState.surfaceTone;
        }
        const mode = this.state.payload.theme_mode || "dark";
        return mode === "dark" ? "dark" : "light";
    }

    get isReducedMotion() {
        return Boolean(
            this.state.reducedMotion ||
                this.uiState?.isMotionReduced?.() ||
                (this.state.payload.animation_level || "subtle") === "none"
        );
    }

    get rootClassName() {
        const density = this.state.editLayout
            ? this.state.draftDensity
            : this.state.payload.density || "comfortable";
        const anim = this.state.editLayout
            ? this.state.draftAnimationLevel
            : this.state.payload.animation_level || "subtle";
        return [
            "o_alter3d_workspace_root",
            "o_alter_overview_root",
            `o_alter3d_density_${density}`,
            `o_alter3d_anim_${anim}`,
            this.state.editLayout ? "is_edit_layout" : "",
        ]
            .filter(Boolean)
            .join(" ");
    }

    _getClockParts() {
        const now = new Date();
        return {
            hh: String(now.getHours()).padStart(2, "0"),
            mm: String(now.getMinutes()).padStart(2, "0"),
            ss: String(now.getSeconds()).padStart(2, "0"),
        };
    }

    _formatClockNow() {
        const p = this._getClockParts();
        return `${p.hh}:${p.mm}:${p.ss}`;
    }

    _hydrateSpiritualPrefs() {
        const fallback = {mode: "full_ayah", intervalMin: 5};
        if (typeof window === "undefined") {
            return fallback;
        }
        try {
            const raw = window.localStorage.getItem(SPIRITUAL_PREFS_STORAGE_KEY);
            if (!raw) {
                return fallback;
            }
            const parsed = JSON.parse(raw);
            const mode = SPIRITUAL_MODES.includes(parsed?.mode) ? parsed.mode : "full_ayah";
            const iv = Number(parsed?.intervalMin);
            const intervalMin = SPIRITUAL_INTERVALS.includes(iv) ? iv : 5;
            return {mode, intervalMin};
        } catch {
            return fallback;
        }
    }

    _persistSpiritualPrefs(mode, intervalMin) {
        if (typeof window === "undefined") {
            return;
        }
        try {
            window.localStorage.setItem(
                SPIRITUAL_PREFS_STORAGE_KEY,
                JSON.stringify({
                    mode: SPIRITUAL_MODES.includes(mode) ? mode : "full_ayah",
                    intervalMin: SPIRITUAL_INTERVALS.includes(Number(intervalMin)) ? Number(intervalMin) : 5,
                })
            );
        } catch {
            // Ignore storage errors
        }
    }

    _advanceSpiritualItem() {
        const mode = this.activeSpiritualMode;
        if (mode === "full_dhikr") {
            this.state.dhikrIdx = (this.state.dhikrIdx + 1) % ADHKAR_LIST.length;
            return;
        }
        if (mode === "random_single") {
            const total = QURAN_AYAT.length + ADHKAR_LIST.length;
            if (total > 1) {
                let nextIdx = Math.floor(Math.random() * total);
                if (nextIdx === this.state.randomPoolIdx) {
                    nextIdx = (nextIdx + 1) % total;
                }
                this.state.randomPoolIdx = nextIdx;
            }
            return;
        }
        this.state.ayahIdx = (this.state.ayahIdx + 1) % QURAN_AYAT.length;
    }

    _startStudioClock() {
        this._stopStudioClock();
        if (typeof window === "undefined") {
            return;
        }
        this._spiritualSecCounter = 0;
        this.state.clockParts = this._getClockParts();
        this.state.studioClock = `${this.state.clockParts.hh}:${this.state.clockParts.mm}:${this.state.clockParts.ss}`;
        this._clockIntervalId = window.setInterval(() => {
            const parts = this._getClockParts();
            this.state.clockParts = parts;
            this.state.studioClock = `${parts.hh}:${parts.mm}:${parts.ss}`;
            this._spiritualSecCounter += 1;
            const periodSec = Math.max(60, Number(this.activeSpiritualIntervalMin || 5) * 60);
            if (this._spiritualSecCounter >= periodSec) {
                this._spiritualSecCounter = 0;
                this._advanceSpiritualItem();
            }
        }, 1000);
    }

    _stopStudioClock() {
        if (this._clockIntervalId !== null) {
            window.clearInterval(this._clockIntervalId);
            this._clockIntervalId = null;
        }
    }

    get ui() {
        const isFr = this.isFrench;
        const tr = (enText, frFallback) => {
            const val = _t(enText);
            return isFr && val === enText ? frFallback : val;
        };
        return {
            operations: _t("Operations"),
            operationsSubtitle: _t("Production, orders and workshop"),
            loading: _t("Loading…"),
            loadErrorTitle: _t("Unable to load workspace"),
            retry: _t("Retry"),
            newQuotation: _t("New quote"),
            openQueue: _t("Print queue"),
            replayEffects: _t("Replay"),
            editLayout: _t("Customize"),
            save: _t("Save"),
            cancel: _t("Cancel"),
            reset: _t("Reset"),
            restore: _t("Restore"),
            undo: _t("Undo"),
            done: _t("Done"),
            close: tr("Close", "Fermer"),
            search: _t("Search"),
            noResults: _t("No results"),
            width: _t("Width"),
            height: _t("Height"),
            moveUp: _t("Move up"),
            moveDown: _t("Move down"),
            hide: _t("Hide"),
            show: _t("Show"),
            pin: _t("Pin"),
            unpin: _t("Unpin"),
            collapse: _t("Collapse"),
            expandWidget: _t("Expand"),
            visible: _t("Visible"),
            hiddenWidgets: _t("Hidden widgets"),
            addWidget: _t("Add widget"),
            visualGalleryTitle: _t("Card gallery"),
            galleryDragHint: _t("Drag to grid or click +"),
            hiddenBadge: _t("Hidden"),
            availableBadge: _t("Available"),
            addCard: _t("Add"),
            dropHereEnd: _t("Drop card here to place at the end"),
            galleryAllVisible: _t("All permitted cards are already on your grid."),
            densityLabel: _t("Density"),
            compact: _t("Compact"),
            comfortable: _t("Comfortable"),
            motionLabel: _t("Motion"),
            motionOff: _t("Off"),
            motionSubtle: _t("Subtle"),
            motionRich: _t("Rich"),
            layoutSaved: _t("Layout saved"),
            layoutSaveError: _t("Couldn’t save. Try again."),
            resetConfirm: _t("Restore default layout?"),
            heightAuto: _t("Auto"),
            heightShort: _t("Short"),
            heightMedium: _t("Medium"),
            heightTall: _t("Tall"),

            // Production chart
            production: _t("Production"),
            jobsByFilament: _t("Jobs by filament"),
            productionPeriod: _t("Production period"),
            productionDetail: _t("Details"),
            noProductionPeriod: _t("No jobs recorded in this period."),
            reconciliationTotal: _t("Total jobs"),
            reconciliationTable: _t("Data table"),
            colFilament: _t("Filament"),
            colFinish: _t("Finish"),
            colJobs: _t("Jobs"),
            jobsWord: _t("jobs"),
            matte: _t("Matte"),
            brillant: _t("Brillant"),
            unassigned: _t("Unassigned"),
            qcPassRate: _t("QC Pass Rate"),
            filamentUsed: _t("Consumed filament"),

            // Printer fleet
            printerFleet: _t("Printer fleet"),
            sync: _t("Sync"),
            syncAll: _t("Sync All"),
            syncing: _t("Syncing"),
            synced: _t("Synced"),
            syncFailed: _t("Sync failed"),
            fleetUpdated: _t("Fleet updated"),
            printerDetails: _t("Details"),
            noFleet: _t("No owned printers registered yet."),
            ready: _t("Ready"),
            nozzle: _t("Nozzle"),
            bed: _t("Bed"),
            layer: _t("Layer"),
            eta: _t("ETA"),
            amsSlots: _t("AMS Loaded Filament Slots"),
            openPrinterRecord: _t("Open Printer Record"),
            cloudLive: _t("Cloud · Live"),
            localSim: _t("Local / Simulation"),
            cloudConnection: _t("Connection"),
            activeJobFile: _t("Active file"),
            lastTelemetry: _t("Last sync"),

            // Print queue
            printQueue: _t("Print queue"),
            workshop: _t("Workshop"),
            colJob: _t("Job"),
            colPrinter: _t("Printer"),
            colStatus: _t("Status"),
            colEta: _t("ETA"),
            emptyQueue: _t("No active print jobs in queue."),
            acceptQc: _t("Accept QC"),
            acceptReady: _t("Accept Ready"),
            qcAccepted: _t("QC accepted and marked Ready"),
            qcNeedsAttempt: _t("Job must finish printing before accepting QC."),
            qcFailedNotice: _t("Latest QC recorded FAIL. Open in Odoo for reinspection."),
            qcDimensional: _t("Dimensions OK"),
            qcSurface: _t("Surface & layer adhesion OK"),
            openInOdoo: _t("Open in Odoo"),

            // Personalization & Voice Memo / Quick Actions cards
            voiceMemo: tr("Team Memo & Voice", "Mémo & Voix d’équipe"),
            recordMemo: _t("Record"),
            sendToAssistant: _t("Send to Assistant"),
            sendToTeam: _t("Send"),
            noVoiceMemos: _t("Tap mic or pick a quick instruction to notify the team."),
            quickActions: _t("Quick Actions"),
            noQuickActions: _t("All caught up — no pending actions."),
            focusCard: _t("Focus card"),
            autoHeight: tr("Auto H", "Hauteur auto"),
            autoColumn: tr("Auto Col", "Colonne auto"),
            spiritualSectionLabel: _t("Quran & Dhikr"),
            spiritualModeLabel: _t("Display Mode"),
            spiritualModeAyah: _t("1 Complete Ayah"),
            spiritualModeDhikr: _t("1 Complete Dhikr"),
            spiritualModeRandom: _t("Random 1 by 1"),
            spiritualIntervalLabel: _t("Interval"),
            showMore: _t("Show more"),
            showLess: _t("Show less"),
            basmala: BASMALA_TEXT,

            // Workspace Bento
            workspace: _t("Workspace"),
            workspaceFilter: _t("Workspace card groups"),

            // WhatsApp
            whatsapp: _t("WhatsApp"),
            waExpand: _t("Expand"),
            waOpenInbox: _t("Open inbox"),
            waMinimize: _t("Minimize"),
            waRestore: _t("Restore"),
            waBackToDashboard: _t("Back to dashboard"),
            waSearchConversations: _t("Search conversations"),
            waSelectCustomerLabel: _t("Customer"),
            waReply: _t("Reply"),
            waQuotePdf: _t("Quote PDF"),
            waDispatchUpdate: _t("Dispatch update"),
            waSend: _t("Send"),
            waDisconnected: _t("Disconnected"),
            connecting: _t("Connecting"),
            unlinked: _t("Unlinked"),
            waLinkNotice: _t("Link this number to a consented customer before sending templates or Quote PDFs."),
            waBackToThreads: _t("Conversations"),
            waNoMessages: _t("No messages in this conversation."),
            waNoThreads: _t("No conversations found."),
            waFullLog: _t("Full Log"),
            waSelectCustomer: _t("Select a consented customer first."),
            waSelectQuote: _t("Select a quotation first."),
            waSentToast: _t("WhatsApp update sent."),
            waDevisSentToast: _t("Quote PDF dispatched on WhatsApp."),
            waSyncedToast: tr("WhatsApp synced.", "WhatsApp synchronisé."),
            waNoConnectedLineToast: tr(
                "No WhatsApp line connected — open WhatsApp to scan QR.",
                "Aucune ligne WhatsApp connectée — ouvrez WhatsApp pour scanner le QR."
            ),
            allSyncedToast: tr("Printers and WhatsApp synced.", "Imprimantes et WhatsApp synchronisés."),
            fleetOkWaFailedToast: tr(
                "Printers synced — WhatsApp sync failed.",
                "Imprimantes synchronisées — échec synchro WhatsApp."
            ),
            waOkFleetFailedToast: tr(
                "WhatsApp synced — printer sync failed.",
                "WhatsApp synchronisé — échec synchro imprimantes."
            ),
            waApproveSend: tr("✓ Approve & Send", "✓ Approuver & Envoyer"),
            waCancelSend: tr("✕ Cancel", "✕ Annuler"),
            waPendingApprovalBadge: tr("Pending approval", "En attente d'approbation"),
            waFunnelLeads: tr("Leads 30d", "Leads 30j"),
            waFunnelValidated: tr("Validated", "Fiches"),
            waFunnelQuotes: tr("Quotes", "Devis"),
            waFunnelSales: tr("Sales", "Ventes"),

            // ERP Assistant
            erpAssistant: _t("Assistant"),
            you: _t("You"),
            partner: _t("Partner"),
            history: _t("History"),
            latest: _t("Latest"),
            sources: _t("Sources"),
            suggestions: _t("Suggestions"),
            askPlaceholder: _t("Ask about orders, jobs or stock…"),
            aiEmpty: _t("Ask about active orders, print queue, spools, or dispatch."),
            approve: _t("Approve"),
            reject: _t("Reject"),
            openThreads: _t("Threads"),

            // Social channels
            socialChannels: _t("Social channels"),
            manageChannels: _t("Manage channels"),
            connected: _t("Connected"),
            notConnected: _t("Not connected"),
            errorStatus: _t("Error"),
            subscribers: _t("Subscribers"),
            open: _t("Open"),
            resizeHint: tr("Drag corner to resize", "Glisser le coin pour redimensionner"),
            compElementsBtn: tr("Elements", "Éléments"),
            autoPackBtn: tr("Compact layout", "Compacter la grille"),
            resetElementsBtn: tr("Reset elements", "Réinitialiser"),
            compTitleScale: tr("Title size", "Taille du titre"),
            compValueScale: tr("Numbers / KPI", "Chiffres / KPI"),
            compBodyScale: tr("Content & rows", "Contenu et lignes"),
            compMediaScale: tr("Visual / chart", "Visuels / graphiques"),
            compPadScale: tr("Inner padding", "Marge interne"),
            compOrbSize: tr("Orb size", "Taille de l’orbe"),
            compOrbPos: tr("Orb position", "Position de l’orbe"),
            compOrbColors: tr("Orb colors", "Couleurs de l’orbe"),
            compMushafSize: tr("Quran text size", "Taille du texte Coran"),
            compShowClock: tr("Show clock", "Afficher l’horloge"),
            compShowSubtitle: tr("Show role subtitle", "Afficher le sous-titre"),
            compShowPills: tr("Show quick pills", "Afficher les raccourcis"),
        };
    }

    getHeightLabel(key) {
        if (key === "short" || key === "compact") {
            return this.ui.heightShort;
        }
        if (key === "medium" || key === "golden") {
            return this.ui.heightMedium;
        }
        if (key === "tall") {
            return this.ui.heightTall;
        }
        return this.ui.heightAuto;
    }

    // ------------------------------------------------------------------
    // Data Loading & Workspace Payload Accessors
    // ------------------------------------------------------------------
    _startLiveSyncPolling() {
        this._stopLiveSyncPolling();
        if (typeof window === "undefined") {
            return;
        }
        this._liveSyncIntervalId = window.setInterval(() => {
            if (typeof document !== "undefined" && document.visibilityState !== "visible") {
                return;
            }
            this._silentLiveRefresh();
        }, 12000);
    }

    _stopLiveSyncPolling() {
        if (this._liveSyncIntervalId !== null) {
            window.clearInterval(this._liveSyncIntervalId);
            this._liveSyncIntervalId = null;
        }
    }

    async _silentLiveRefresh() {
        if (
            this._liveRefreshInFlight ||
            this.state.editLayout ||
            this.state.loading ||
            this.state.reloading ||
            this.state.savingLayout ||
            this.state.waSending ||
            this.state.waSendingDevis
        ) {
            return;
        }
        this._liveRefreshInFlight = true;
        try {
            const data = await this.orm.call("alter3d.user.dashboard", "rpc_load_my_workspace", []);
            if (!this.state.editLayout) {
                this.state.payload = data;
                this._syncStateAfterPayload(data);
            }
        } catch {
            // Silent background poll; avoid disrupting user actions
        } finally {
            this._liveRefreshInFlight = false;
        }
    }

    async _markWaThreadReadOnServer(threadKey) {
        if (!threadKey) {
            return;
        }
        try {
            await this.orm.call("alter3d.user.dashboard", "rpc_mark_whatsapp_read", [String(threadKey)]);
        } catch {
            // Ignore if offline or endpoint unavailable
        }
    }

    async refreshWorkspace(showToast = false) {
        this.state.reloading = true;
        this.state.loadError = "";
        try {
            const data = await this.orm.call("alter3d.user.dashboard", "rpc_load_my_workspace", []);
            this.state.payload = data;
            this.state.loading = false;
            this._syncStateAfterPayload(data);
            if (showToast) {
                this.notification.add(_t("Workspace refreshed."), {type: "info"});
            }
        } catch (err) {
            this.state.loading = false;
            this.state.loadError = err?.data?.message || err?.message || _t("Unable to load workspace");
            this.notification.add(this.state.loadError, {type: "danger"});
        } finally {
            this.state.reloading = false;
        }
    }

    _syncStateAfterPayload(data) {
        if (!data) {
            return;
        }
        this.uiState?.syncFromWorkspacePayload?.(data);

        if (SPIRITUAL_MODES.includes(data.spiritual_display_mode)) {
            this.state.spiritualDisplayMode = data.spiritual_display_mode;
        }
        if (SPIRITUAL_INTERVALS.includes(Number(data.spiritual_interval_min))) {
            this.state.spiritualIntervalMin = Number(data.spiritual_interval_min);
        }
        this._persistSpiritualPrefs(this.state.spiritualDisplayMode, this.state.spiritualIntervalMin);

        // Ensure WhatsApp active thread & unread count stay synced without clobbering active drafts
        const waData = this.waData;
        if (waData && Array.isArray(waData.threads) && waData.threads.length) {
            const stillExists = waData.threads.some((t) => String(t.id) === String(this.state.waActiveThreadId));
            if (!stillExists) {
                this.state.waActiveThreadId = String(waData.threads[0].id);
            }
        }
        this.uiState?.setWaUnreadCount?.(this.waTotalUnreadCount);

        // Keep printer modal synced if open
        if (this.state.activePrinterModal) {
            const units = this.fleetUnits;
            const fresh = units.find((u) => u.id === this.state.activePrinterModal.id);
            if (fresh) {
                this.state.activePrinterModal = fresh;
            }
        }
    }

    get overviewPilot() {
        return this.state.payload.overview_pilot || {};
    }

    get visibleCardsMap() {
        const map = {};
        for (const card of this.state.payload.visible_cards || []) {
            map[card.id] = card;
        }
        return map;
    }

    getWidgetComponentConfig(item) {
        const raw = item?.component_config || item?.card?.component_config || {};
        const cfg = typeof raw === "object" && raw ? raw : {};
        if (item?.widget_key === "ops_brand_welcome") {
            return {
                title_scale: Number(cfg.title_scale ?? 1),
                value_scale: Number(cfg.value_scale ?? 1),
                body_scale: Number(cfg.body_scale ?? 1),
                media_scale: Number(cfg.media_scale ?? 1),
                pad_scale: Number(cfg.pad_scale ?? 1),
                orb_size_px: Number(cfg.orb_size_px ?? 168),
                orb_position: cfg.orb_position || "right",
                orb_colors:
                    Array.isArray(cfg.orb_colors) && cfg.orb_colors.length >= 4
                        ? cfg.orb_colors
                        : ["#0507e7", "#cecece", "#5634ea", "#06b6d4"],
                mushaf_font_px: Number(cfg.mushaf_font_px ?? 22),
                show_clock: cfg.show_clock !== undefined ? Boolean(cfg.show_clock) : true,
                show_subtitle: cfg.show_subtitle !== undefined ? Boolean(cfg.show_subtitle) : false,
                show_pills: cfg.show_pills !== undefined ? Boolean(cfg.show_pills) : false,
            };
        }
        return {
            title_scale: Number(cfg.title_scale ?? 1),
            value_scale: Number(cfg.value_scale ?? 1),
            body_scale: Number(cfg.body_scale ?? 1),
            media_scale: Number(cfg.media_scale ?? 1),
            pad_scale: Number(cfg.pad_scale ?? 1),
        };
    }

    _getRawWidgetHeightPx(item) {
        if (item.is_collapsed || !item.is_visible) {
            return 0;
        }
        if (this.state.resizingCardId === item.id && Number(this.state.resizePreviewHeightPx) >= MIN_WIDGET_HEIGHT_PX) {
            return Math.max(MIN_WIDGET_HEIGHT_PX, Math.min(MAX_WIDGET_HEIGHT_PX, Number(this.state.resizePreviewHeightPx)));
        }
        const ch = Number(item.custom_height_px || 0);
        if (ch >= MIN_WIDGET_HEIGHT_PX && ch <= MAX_WIDGET_HEIGHT_PX) {
            return ch;
        }
        const hKey =
            this.state.resizingCardId === item.id && this.state.resizePreviewHeight
                ? this.state.resizePreviewHeight
                : item.height_mode || "auto";
        return HEIGHT_PX_MAP[hKey] || 0;
    }

    _getWidgetRowSpanPx(item) {
        if (!item.is_visible || item.is_collapsed) {
            return 6;
        }
        const customPx = this._getRawWidgetHeightPx(item);
        const surfPx =
            customPx >= MIN_WIDGET_HEIGHT_PX
                ? customPx
                : Number(this.state.measuredCardHeights[item.id] || DEFAULT_WIDGET_EST_HEIGHT[item.widget_key] || 240);
        return Math.max(8, Math.ceil((surfPx + GRID_ROW_GAP_PX) / GRID_ROW_PITCH_PX));
    }

    _rectsOverlap2D(a, b) {
        const aColEnd = a.colStart + a.cols;
        const bColEnd = b.colStart + b.cols;
        const aRowEnd = a.rowStart + a.rowSpan;
        const bRowEnd = b.rowStart + b.rowSpan;
        return a.colStart < bColEnd && aColEnd > b.colStart && a.rowStart < bRowEnd && aRowEnd > b.rowStart;
    }

    _compact2DPlacedRects(rects) {
        if (!Array.isArray(rects) || !rects.length) {
            return [];
        }
        const ordered = [...rects].sort((a, b) => {
            if (a.rowStart !== b.rowStart) {
                return a.rowStart - b.rowStart;
            }
            if (a.colStart !== b.colStart) {
                return a.colStart - b.colStart;
            }
            return Number(a.orderIdx || 0) - Number(b.orderIdx || 0);
        });
        const skyline = new Array(13).fill(1);
        for (const r of ordered) {
            const cols = Math.max(2, Math.min(12, Number(r.cols || 6)));
            const colStart = cols >= 12 ? 1 : Math.max(1, Math.min(13 - cols, Number(r.colStart || 1)));
            let topRow = 1;
            for (let c = colStart; c < colStart + cols; c++) {
                if (skyline[c] > topRow) {
                    topRow = skyline[c];
                }
            }
            r.colStart = colStart;
            r.cols = cols;
            r.rowStart = Math.max(1, Math.min(600, topRow));
            const nextBottom = r.rowStart + Math.max(4, Number(r.rowSpan || 8));
            for (let c = colStart; c < colStart + cols; c++) {
                skyline[c] = nextBottom;
            }
        }
        return ordered;
    }

    _compute2DPlacements(rawList) {
        const items = rawList.map((item, orderIdx) => {
            const cols = this.getWidgetEffectiveCols(item);
            const rawCS =
                this.state.resizingCardId === item.id && Number(this.state.resizePreviewColStart) >= 1
                    ? Number(this.state.resizePreviewColStart)
                    : Number(item.custom_col_start || 0);
            const rawRS =
                this.state.resizingCardId === item.id && Number(this.state.resizePreviewRowStart) >= 1
                    ? Number(this.state.resizePreviewRowStart)
                    : Number(item.custom_row_start || 0);
            const colStart = cols >= 12 ? 1 : rawCS >= 1 ? Math.max(1, Math.min(13 - cols, rawCS)) : 0;
            const rowSpan = this._getWidgetRowSpanPx(item);
            return {
                item,
                id: item.id,
                orderIdx,
                cols,
                colStart,
                rowStart: rawRS >= 1 ? rawRS : 0,
                rowSpan,
                isVisible: Boolean(item.is_visible),
            };
        });

        const visible = items.filter((p) => p.isVisible);
        const hidden = items.filter((p) => !p.isVisible);
        const placed = [];

        // Place explicitly 2D-positioned cards first (order and column choice preserved)
        for (const p of visible) {
            if (p.colStart >= 1 && p.rowStart >= 1) {
                placed.push(p);
            }
        }

        // Skyline bin-pack any remaining cards with auto col/row into earliest non-overlapping slot
        const fitsAt = (cand, existingList) => {
            for (const ex of existingList) {
                if (this._rectsOverlap2D(cand, ex)) {
                    return false;
                }
            }
            return true;
        };

        for (const p of visible) {
            if (p.colStart >= 1 && p.rowStart >= 1) {
                continue;
            }
            const fixedCol = p.colStart >= 1 ? p.colStart : 0;
            let bestRow = p.rowStart >= 1 ? p.rowStart : 1;
            let bestCol = fixedCol >= 1 ? fixedCol : 1;
            let found = false;
            const maxScanRow = 560;
            for (let r = bestRow; r <= maxScanRow && !found; r++) {
                if (fixedCol >= 1) {
                    const cand = {colStart: fixedCol, cols: p.cols, rowStart: r, rowSpan: p.rowSpan};
                    if (fitsAt(cand, placed)) {
                        bestRow = r;
                        bestCol = fixedCol;
                        found = true;
                    }
                } else {
                    for (let c = 1; c <= 13 - p.cols; c++) {
                        const cand = {colStart: c, cols: p.cols, rowStart: r, rowSpan: p.rowSpan};
                        if (fitsAt(cand, placed)) {
                            bestRow = r;
                            bestCol = c;
                            found = true;
                            break;
                        }
                    }
                }
            }
            p.colStart = bestCol;
            p.rowStart = bestRow;
            placed.push(p);
        }

        // Magnetic upward vertical gravity eliminates dead empty rows across all stacked cards
        this._compact2DPlacedRects(visible);

        let maxRowBottom = 1;
        for (const p of visible) {
            maxRowBottom = Math.max(maxRowBottom, p.rowStart + p.rowSpan);
        }

        // Hidden draft placeholders sit neatly below visible canvas in edit mode
        for (const h of hidden) {
            h.colStart = h.colStart >= 1 ? h.colStart : 1;
            h.rowStart = maxRowBottom;
            h.rowSpan = 6;
            maxRowBottom += 6;
        }

        const outMap = new Map();
        for (const p of items) {
            outMap.set(p.id, {
                colStart: p.colStart,
                rowStart: p.rowStart,
                cols: p.cols,
                rowSpan: p.rowSpan,
            });
        }
        return {byId: outMap, maxRowBottom};
    }

    formatProposalLabel(prop) {
        const isFr = this.isFrench;
        const typeLabels = {
            draft_quotation: isFr ? "Brouillon de devis" : "Quotation draft",
            draft_purchase_request: isFr ? "Demande d’achat" : "Purchase request",
            draft_whatsapp_message: isFr ? "Confirmation WhatsApp" : "WhatsApp confirmation",
            draft_stock_request: isFr ? "Demande de stock" : "Stock request",
            draft_activity_reminder: isFr ? "Rappel d’activité" : "Activity reminder",
        };
        const rawType = String(prop?.proposal_type || "").trim();
        const prettyType = typeLabels[rawType] || rawType.replace(/_/g, " ");
        const cleanName = String(prop?.name || "")
            .trim()
            .replace(/^AI Draft\s*\([^)]+\)\s*:\s*/i, "");
        return cleanName && prettyType ? `${cleanName} · ${prettyType}` : (cleanName || prettyType);
    }

    _resolve2DCollisions(widgets, anchorId = null) {
        const rects = widgets
            .filter((w) => w.is_visible)
            .map((w, orderIdx) => {
                const cols = this.getWidgetEffectiveCols(w);
                const rawCS = Number(w.custom_col_start || 0);
                const rawRS = Number(w.custom_row_start || 0);
                const colStart = cols >= 12 ? 1 : rawCS >= 1 ? Math.max(1, Math.min(13 - cols, rawCS)) : 1;
                return {
                    id: w.id,
                    orderIdx,
                    colStart,
                    cols,
                    rowStart: Math.max(1, rawRS || 1),
                    rowSpan: this._getWidgetRowSpanPx(w),
                    isAnchor: anchorId !== null && w.id === anchorId,
                };
            });

        rects.sort((a, b) => {
            if (a.isAnchor !== b.isAnchor) {
                return a.isAnchor ? -1 : 1;
            }
            if (a.rowStart !== b.rowStart) {
                return a.rowStart - b.rowStart;
            }
            return a.colStart - b.colStart;
        });

        for (let pass = 0; pass < 60; pass++) {
            let movedAny = false;
            for (let i = 0; i < rects.length; i++) {
                const a = rects[i];
                for (let j = i + 1; j < rects.length; j++) {
                    const b = rects[j];
                    if (this._rectsOverlap2D(a, b)) {
                        b.rowStart = a.rowStart + a.rowSpan;
                        movedAny = true;
                    }
                }
            }
            if (!movedAny) {
                break;
            }
        }

        this._compact2DPlacedRects(rects);

        const coordMap = new Map(rects.map((r) => [r.id, r]));
        return widgets.map((w) => {
            const r = coordMap.get(w.id);
            if (!r) {
                return w;
            }
            return {
                ...w,
                custom_col_start: r.cols >= 12 ? 1 : r.colStart,
                custom_row_start: Math.max(1, Math.min(600, r.rowStart)),
            };
        });
    }

    autoPackDraftLayout() {
        if (!Array.isArray(this.state.draftWidgets)) {
            return;
        }
        const sortedDraft = [...this.state.draftWidgets].sort((a, b) => {
            if (Boolean(a.is_pinned) !== Boolean(b.is_pinned)) {
                return a.is_pinned ? -1 : 1;
            }
            const rDiff = Number(a.custom_row_start || 9999) - Number(b.custom_row_start || 9999);
            if (rDiff !== 0) {
                return rDiff;
            }
            return Number(a.custom_col_start || 99) - Number(b.custom_col_start || 99);
        });
        const packed = this._compute2DPlacements(
            sortedDraft.map((w) => ({
                ...w,
                custom_row_start: 0,
                custom_col_start: w.width_mode === "full" || Number(w.custom_cols) >= 12 ? 0 : Number(w.custom_col_start || 0),
            }))
        );
        this.state.draftWidgets = sortedDraft.map((w) => {
            const p = packed.byId.get(w.id);
            return p
                ? {
                      ...w,
                      custom_col_start: p.cols >= 12 ? 1 : p.colStart,
                      custom_row_start: Math.max(1, Math.min(600, p.rowStart)),
                  }
                : w;
        });
    }

    get activeLayoutWidgets() {
        const cardById = this.visibleCardsMap;
        const baseList =
            this.state.editLayout && Array.isArray(this.state.draftWidgets)
                ? this.state.draftWidgets.map((dw, index) => {
                      const liveCard = cardById[dw.id] || null;
                      return {
                          ...dw,
                          custom_cols: Number(dw.custom_cols || 0),
                          custom_col_start: Number(dw.custom_col_start || 0),
                          custom_row_start: Number(dw.custom_row_start || 0),
                          custom_height_px: Number(dw.custom_height_px || 0),
                          component_config: dw.component_config || (liveCard ? liveCard.component_config : {}) || {},
                          index,
                          card: liveCard,
                          metrics: liveCard ? liveCard.metrics : null,
                          action_xmlid: liveCard ? liveCard.action_xmlid : "",
                          icon: liveCard ? liveCard.icon : "fa-th",
                      };
                  })
                : (this.state.payload.visible_cards || []).map((card, index) => ({
                      id: card.id,
                      widget_key: card.widget_key,
                      title: card.title,
                      subtitle: card.subtitle,
                      category: card.category,
                      sequence: card.sequence,
                      width_mode: card.width_mode,
                      height_mode: card.height_mode || "auto",
                      custom_cols: Number(card.custom_cols || 0),
                      custom_col_start: Number(card.custom_col_start || 0),
                      custom_row_start: Number(card.custom_row_start || 0),
                      custom_height_px: Number(card.custom_height_px || 0),
                      component_config: card.component_config || {},
                      is_visible: true,
                      is_collapsed: Boolean(card.is_collapsed),
                      is_pinned: Boolean(card.is_pinned),
                      index,
                      card,
                      metrics: card.metrics,
                      action_xmlid: card.action_xmlid,
                      icon: card.icon,
                  }));

        const placementResult = this._compute2DPlacements(baseList);
        this._lastCanvasMaxRows = placementResult.maxRowBottom;
        return baseList.map((item) => {
            const pl = placementResult.byId.get(item.id) || {colStart: 1, rowStart: 1, cols: 6, rowSpan: 12};
            return {
                ...item,
                _placedColStart: pl.colStart,
                _placedRowStart: pl.rowStart,
                _placedRowSpan: pl.rowSpan,
                _placedCols: pl.cols,
            };
        });
    }

    get gridCanvasStyle() {
        const maxRows = Math.max(40, Number(this._lastCanvasMaxRows || 60));
        if (this.state.editLayout) {
            return `--canvas-min-rows:${maxRows + 24};min-height:${(maxRows + 16) * GRID_ROW_PITCH_PX}px;`;
        }
        return `--canvas-min-rows:${maxRows};`;
    }

    get hiddenLayoutWidgets() {
        if (this.state.editLayout && Array.isArray(this.state.draftWidgets)) {
            return this.state.draftWidgets.filter((w) => !w.is_visible);
        }
        return this.state.payload.hidden_widgets || [];
    }

    getWidgetEffectiveCols(item) {
        if (this.state.resizingCardId === item.id && Number(this.state.resizePreviewCols) >= 2) {
            return Math.max(2, Math.min(12, Number(this.state.resizePreviewCols)));
        }
        const cc = Number(item.custom_cols || 0);
        if (cc >= 2 && cc <= 12) {
            return cc;
        }
        const wKey =
            this.state.resizingCardId === item.id && this.state.resizePreviewWidth
                ? this.state.resizePreviewWidth
                : item.width_mode || "medium";
        return WIDTH_COLS_MAP[wKey] || 6;
    }

    getWidgetEffectiveHeightPx(item) {
        return this._getRawWidgetHeightPx(item);
    }

    getWidgetStyle(item) {
        const cols = this.getWidgetEffectiveCols(item);
        const phoneCols = cols <= 3 ? 1 : 2;
        const hPx = this.getWidgetEffectiveHeightPx(item);
        const exactHeightStr = hPx >= MIN_WIDGET_HEIGHT_PX ? `${hPx}px` : "auto";
        const colStart = Number(item._placedColStart || item.custom_col_start || 1);
        const rowStart = Number(item._placedRowStart || item.custom_row_start || 1);
        const rowSpan = Number(item._placedRowSpan || this._getWidgetRowSpanPx(item));
        const safeColStart = cols >= 12 ? 1 : Math.max(1, Math.min(13 - cols, colStart));
        const cfg = this.getWidgetComponentConfig(item);
        let styleStr =
            `--w-span:${cols};--w-col-start:${safeColStart};` +
            `--w-row-start:${Math.max(1, rowStart)};--w-row-span:${Math.max(4, rowSpan)};` +
            `--phone-span:${phoneCols};--h-min:${exactHeightStr};--h-exact:${exactHeightStr};` +
            `--comp-title-scale:${cfg.title_scale};--comp-value-scale:${cfg.value_scale};` +
            `--comp-body-scale:${cfg.body_scale};--comp-media-scale:${cfg.media_scale};` +
            `--comp-pad-scale:${cfg.pad_scale};`;
        if (item.widget_key === "ops_brand_welcome") {
            styleStr += `--comp-orb-px:${cfg.orb_size_px}px;--comp-mushaf-px:${cfg.mushaf_font_px}px;`;
        }
        return styleStr;
    }

    getWidgetClasses(item) {
        const wKey =
            this.state.resizingCardId === item.id && this.state.resizePreviewWidth
                ? this.state.resizePreviewWidth
                : item.width_mode || "medium";
        const cols = this.getWidgetEffectiveCols(item);
        const hPx = this.getWidgetEffectiveHeightPx(item);
        const isDragOver = this.state.dragOverWidgetId === item.id;
        const colStart = Number(item._placedColStart || item.custom_col_start || 1);
        return [
            "o_alter_widget",
            `is_key_${item.widget_key}`,
            `is_width_${wKey}`,
            cols <= 4 ? "is_narrow_card" : "",
            colStart >= 8 ? "is_right_anchored" : "",
            hPx >= MIN_WIDGET_HEIGHT_PX ? "has_custom_height" : "",
            item.is_collapsed ? "is_collapsed" : "",
            item.is_pinned ? "is_pinned" : "",
            !item.is_visible ? "is_hidden_draft" : "",
            this.state.editLayout ? "is_editable" : "",
            this.state.openComponentEditorId === item.id ? "has_comp_editor" : "",
            this.state.draggingWidgetId === item.id ? "is_dragging" : "",
            isDragOver ? "is_drag_over" : "",
            isDragOver && this.state.dragInsertPosition === "before" ? "is_drag_insert_before" : "",
            isDragOver && this.state.dragInsertPosition === "after" ? "is_drag_insert_after" : "",
            this.state.resizingCardId === item.id ? "is_resizing" : "",
        ]
            .filter(Boolean)
            .join(" ");
    }

    getNormalizedWidthValue(wMode) {
        if (wMode === "small") {
            return "quarter";
        }
        if (wMode === "wide") {
            return "three_quarter";
        }
        return WIDTH_MODES.some((m) => m.key === wMode) ? wMode : "medium";
    }

    getNormalizedHeightValue(hMode) {
        if (hMode === "compact") {
            return "short";
        }
        if (hMode === "golden") {
            return "medium";
        }
        return HEIGHT_MODES.some((m) => m.key === hMode) ? hMode : "auto";
    }

    getResizeHudText(item) {
        const cols = this.getWidgetEffectiveCols(item);
        const hPx = this.getWidgetEffectiveHeightPx(item);
        return hPx > 0 ? `${cols}/12 · ${hPx}px` : `${cols}/12 · ${this.ui.heightAuto}`;
    }

    // ------------------------------------------------------------------
    // Edit Layout: Draft / Save / Cancel / Reset / Drag / Resize
    // ------------------------------------------------------------------
    enterEditLayout() {
        const items = (this.state.payload.customizer_items || []).map((w) => ({
            ...w,
            custom_cols: Number(w.custom_cols || 0),
            custom_col_start: Number(w.custom_col_start || 0),
            custom_row_start: Number(w.custom_row_start || 0),
            custom_height_px: Number(w.custom_height_px || 0),
            component_config: typeof w.component_config === "object" && w.component_config ? {...w.component_config} : {},
            is_visible: Boolean(w.is_visible),
            is_collapsed: Boolean(w.is_collapsed),
            is_pinned: Boolean(w.is_pinned),
        }));
        const placed = this._compute2DPlacements(items);
        this.state.draftWidgets = items.map((w) => {
            if (!w.is_visible) {
                return w;
            }
            const pl = placed.byId.get(w.id);
            return pl
                ? {
                      ...w,
                      custom_col_start: pl.cols >= 12 ? 1 : pl.colStart,
                      custom_row_start: pl.rowStart,
                  }
                : w;
        });
        this.state.draftDensity = this.state.payload.density || "comfortable";
        this.state.draftAnimationLevel = this.state.payload.animation_level || "subtle";
        this.state.draftSpiritualMode = this.state.spiritualDisplayMode || "full_ayah";
        this.state.draftSpiritualIntervalMin = Number(this.state.spiritualIntervalMin || 5);
        this.state.layoutSaveError = "";
        this.state.confirmReset = false;
        this.state.openComponentEditorId = null;
        this.state.editLayout = true;
    }

    cancelEditLayout() {
        this._cleanupPointerDrag();
        this._clearDragState();
        this.state.editLayout = false;
        this.state.draftWidgets = null;
        this.state.confirmReset = false;
        this.state.openComponentEditorId = null;
        this.state.layoutSaveError = "";
    }

    async saveEditLayout() {
        const dashId = this.state.payload.dashboard_id;
        if (!dashId || !Array.isArray(this.state.draftWidgets) || this.state.savingLayout) {
            return;
        }
        this._cleanupPointerDrag();
        this._clearDragState();
        this.state.savingLayout = true;
        this.state.layoutSaveError = "";
        const compacted = this._compute2DPlacements(this.state.draftWidgets);
        const specs = this.state.draftWidgets.map((w) => {
            const pl = compacted.byId.get(w.id);
            const saveColStart =
                w.is_visible && pl
                    ? pl.cols >= 12
                        ? 1
                        : pl.colStart
                    : Number(w.custom_col_start || 0);
            const saveRowStart =
                w.is_visible && pl
                    ? Math.max(1, Math.min(600, Number(pl.rowStart || 1)))
                    : Number(w.custom_row_start || 0);
            return {
                id: w.id,
                width_mode: w.width_mode,
                height_mode: w.height_mode,
                custom_cols: Number(w.custom_cols || 0),
                custom_col_start: saveColStart,
                custom_row_start: saveRowStart,
                custom_height_px: Number(w.custom_height_px || 0),
                component_config: w.component_config || {},
                is_visible: Boolean(w.is_visible),
                is_collapsed: Boolean(w.is_collapsed),
                is_pinned: Boolean(w.is_pinned),
            };
        });
        const nextSpMode = SPIRITUAL_MODES.includes(this.state.draftSpiritualMode)
            ? this.state.draftSpiritualMode
            : "full_ayah";
        const nextSpInterval = SPIRITUAL_INTERVALS.includes(Number(this.state.draftSpiritualIntervalMin))
            ? Number(this.state.draftSpiritualIntervalMin)
            : 5;
        try {
            const data = await this.orm.call(
                "alter3d.user.dashboard",
                "action_save_layout_snapshot",
                [[dashId], specs],
                {
                    density: this.state.draftDensity,
                    animation_level: this.state.draftAnimationLevel,
                    spiritual_display_mode: nextSpMode,
                    spiritual_interval_min: nextSpInterval,
                }
            );
            this.state.spiritualDisplayMode = nextSpMode;
            this.state.spiritualIntervalMin = nextSpInterval;
            this._spiritualSecCounter = 0;
            this._persistSpiritualPrefs(nextSpMode, nextSpInterval);
            this.state.payload = data;
            this.state.editLayout = false;
            this.state.draftWidgets = null;
            this.state.confirmReset = false;
            this.state.openComponentEditorId = null;
            this._syncStateAfterPayload(data);
            this.notification.add(this.ui.layoutSaved, {type: "success"});
        } catch {
            this.state.layoutSaveError = this.ui.layoutSaveError;
            this.notification.add(this.ui.layoutSaveError, {type: "danger"});
        } finally {
            this.state.savingLayout = false;
        }
    }

    requestResetLayout() {
        this.state.confirmReset = true;
    }

    cancelResetLayout() {
        this.state.confirmReset = false;
    }

    async confirmResetLayout() {
        const dashId = this.state.payload.dashboard_id;
        if (!dashId) {
            return;
        }
        this.state.savingLayout = true;
        try {
            const data = await this.orm.call(
                "alter3d.user.dashboard",
                "action_reset_default_widgets",
                [[dashId]]
            );
            this.state.payload = data;
            this.state.confirmReset = false;
            this.state.editLayout = false;
            this.state.draftWidgets = null;
            this.state.openComponentEditorId = null;
            this.state.layoutSaveError = "";
            this._clearDragState();
            this._syncStateAfterPayload(data);
            this.notification.add(this.ui.layoutSaved, {type: "info"});
        } catch {
            this.state.layoutSaveError = this.ui.layoutSaveError;
            this.notification.add(this.ui.layoutSaveError, {type: "danger"});
        } finally {
            this.state.savingLayout = false;
        }
    }

    _patchDraftWidget(widgetId, patch, resolveCollisions = false) {
        if (!Array.isArray(this.state.draftWidgets)) {
            return;
        }
        let next = this.state.draftWidgets.map((w) => (w.id === widgetId ? {...w, ...patch} : w));
        if (resolveCollisions) {
            next = this._resolve2DCollisions(next, widgetId);
        }
        this.state.draftWidgets = next;
    }

    onDraftWidthChange(widgetId, ev) {
        const val = ev?.target?.value;
        if (val) {
            this._patchDraftWidget(widgetId, {width_mode: val, custom_cols: 0}, true);
        }
    }

    onDraftHeightChange(widgetId, ev) {
        const val = ev?.target?.value;
        if (val) {
            this._patchDraftWidget(widgetId, {height_mode: val, custom_height_px: 0}, true);
        }
    }

    onDraftMove(widgetId, delta) {
        if (!Array.isArray(this.state.draftWidgets)) {
            return;
        }
        const list = [...this.state.draftWidgets];
        const idx = list.findIndex((w) => w.id === widgetId);
        const target = idx + delta;
        if (idx < 0 || target < 0 || target >= list.length) {
            return;
        }
        const rowA = Number(list[idx].custom_row_start || 0);
        const rowB = Number(list[target].custom_row_start || 0);
        const a = {...list[idx], custom_row_start: rowB};
        const b = {...list[target], custom_row_start: rowA};
        list[idx] = b;
        list[target] = a;
        this.state.draftWidgets = this._resolve2DCollisions(list, widgetId);
    }

    onResetWidgetColStart(widgetId, ev = null) {
        if (ev) {
            ev.stopPropagation();
        }
        if (this.state.editLayout && Array.isArray(this.state.draftWidgets)) {
            this._patchDraftWidget(widgetId, {custom_col_start: 0, custom_row_start: 0}, true);
        }
    }

    toggleComponentEditor(widgetId, ev = null) {
        if (ev) {
            ev.stopPropagation();
        }
        this.state.openComponentEditorId = this.state.openComponentEditorId === widgetId ? null : widgetId;
    }

    closeComponentEditor(ev = null) {
        if (ev) {
            ev.stopPropagation();
        }
        this.state.openComponentEditorId = null;
    }

    onUpdateComponentConfig(widgetId, key, value) {
        if (!this.state.editLayout || !Array.isArray(this.state.draftWidgets)) {
            return;
        }
        const target = this.state.draftWidgets.find((w) => w.id === widgetId);
        if (!target) {
            return;
        }
        const nextCfg = {...(target.component_config || {}), [key]: value};
        const shouldResolve = key === "orb_size_px" || key === "orb_position" || key === "mushaf_font_px" || key === "pad_scale";
        this._patchDraftWidget(widgetId, {component_config: nextCfg}, shouldResolve);
    }

    onUpdateOrbColor(widgetId, colorIdx, ev) {
        if (!this.state.editLayout || !Array.isArray(this.state.draftWidgets)) {
            return;
        }
        const target = this.state.draftWidgets.find((w) => w.id === widgetId);
        if (!target) {
            return;
        }
        const hex = String(ev?.target?.value || "").trim().toLowerCase();
        if (!/^#[0-9a-f]{6}$/.test(hex)) {
            return;
        }
        const curCfg = this.getWidgetComponentConfig(target);
        const nextCols = [...(curCfg.orb_colors || ["#0507e7", "#cecece", "#5634ea", "#06b6d4"])];
        while (nextCols.length < 4) {
            nextCols.push("#166fff");
        }
        nextCols[colorIdx] = hex;
        this.onUpdateComponentConfig(widgetId, "orb_colors", nextCols);
    }

    onSelectOrbPreset(widgetId, presetKey) {
        const preset = ORB_COLOR_PRESETS.find((p) => p.key === presetKey);
        if (preset) {
            this.onUpdateComponentConfig(widgetId, "orb_colors", [...preset.colors]);
        }
    }

    onResetComponentConfig(widgetId, ev = null) {
        if (ev) {
            ev.stopPropagation();
        }
        if (this.state.editLayout && Array.isArray(this.state.draftWidgets)) {
            this._patchDraftWidget(widgetId, {component_config: {}}, true);
        }
    }

    get orbColorPresets() {
        return ORB_COLOR_PRESETS;
    }

    onDraftToggleVisible(widgetId, forceVal = null) {
        if (!Array.isArray(this.state.draftWidgets)) {
            return;
        }
        const current = this.state.draftWidgets.find((w) => w.id === widgetId);
        if (!current) {
            return;
        }
        const nextVal = typeof forceVal === "boolean" ? forceVal : !current.is_visible;
        this._patchDraftWidget(widgetId, {is_visible: nextVal});
    }

    onDraftTogglePin(widgetId) {
        if (!Array.isArray(this.state.draftWidgets)) {
            return;
        }
        const current = this.state.draftWidgets.find((w) => w.id === widgetId);
        if (!current) {
            return;
        }
        this._patchDraftWidget(widgetId, {is_pinned: !current.is_pinned});
    }

    onDraftToggleCollapse(widgetId) {
        if (this.state.editLayout && Array.isArray(this.state.draftWidgets)) {
            const current = this.state.draftWidgets.find((w) => w.id === widgetId);
            if (current) {
                this._patchDraftWidget(widgetId, {is_collapsed: !current.is_collapsed});
            }
            return;
        }
        this.onQuickCollapseWidget(widgetId);
    }

    async onQuickCollapseWidget(widgetId) {
        const dashId = this.state.payload.dashboard_id;
        const card = this.visibleCardsMap[widgetId];
        if (!dashId || !card) {
            return;
        }
        try {
            const data = await this.orm.call(
                "alter3d.user.dashboard",
                "action_collapse_widget",
                [[dashId], widgetId, !card.is_collapsed]
            );
            this.state.payload = data;
            this._syncStateAfterPayload(data);
        } catch {
            this.notification.add(this.ui.layoutSaveError, {type: "danger"});
        }
    }

    async onPinAvailableWidget(widgetKey) {
        await this._pinAvailableWidgetAt(widgetKey, null);
    }

    onComponentScaleInput(widgetId, key, ev) {
        const val = parseFloat(ev?.target?.value);
        if (Number.isFinite(val)) {
            this.onUpdateComponentConfig(widgetId, key, val);
        }
    }

    onComponentIntInput(widgetId, key, ev) {
        const val = parseInt(ev?.target?.value, 10);
        if (Number.isFinite(val)) {
            this.onUpdateComponentConfig(widgetId, key, val);
        }
    }

    onComponentSelectChange(widgetId, key, ev) {
        const val = String(ev?.target?.value || "").trim();
        if (val) {
            this.onUpdateComponentConfig(widgetId, key, val);
        }
    }

    onComponentBoolToggle(widgetId, key, ev) {
        this.onUpdateComponentConfig(widgetId, key, Boolean(ev?.target?.checked));
    }

    async _pinAvailableWidgetAt(widgetKey, insertIdx = null, colStart = 0, rowStart = 0) {
        const dashId = this.state.payload.dashboard_id;
        if (!dashId || !widgetKey) {
            return;
        }
        try {
            const data = await this.orm.call(
                "alter3d.user.dashboard",
                "action_pin_widget",
                [[dashId], widgetKey]
            );
            this.state.payload = data;
            this._syncStateAfterPayload(data);
            if (this.state.editLayout && Array.isArray(this.state.draftWidgets)) {
                const existingIds = new Set(this.state.draftWidgets.map((w) => w.id));
                const added = (data.customizer_items || [])
                    .filter((c) => !existingIds.has(c.id))
                    .map((c) => ({
                        ...c,
                        custom_cols: Number(c.custom_cols || 0),
                        custom_col_start: Number(colStart || 0),
                        custom_row_start: Number(rowStart || 0),
                        custom_height_px: Number(c.custom_height_px || 0),
                        component_config: typeof c.component_config === "object" && c.component_config ? {...c.component_config} : {},
                    }));
                if (added.length) {
                    const nextList = [...this.state.draftWidgets];
                    if (typeof insertIdx === "number" && insertIdx >= 0 && insertIdx <= nextList.length) {
                        nextList.splice(insertIdx, 0, ...added);
                    } else {
                        nextList.push(...added);
                    }
                    const placedList = this._resolve2DCollisions(nextList, added[0].id);
                    this.state.draftWidgets = placedList;
                }
            }
        } catch (err) {
            this.notification.add(err?.data?.message || err?.message || this.ui.layoutSaveError, {
                type: "danger",
            });
        }
    }

    get galleryCards() {
        const hiddenItems = this.hiddenLayoutWidgets.map((hw) => ({
            ...hw,
            sourceKind: "hidden",
            width_mode: hw.width_mode || "medium",
            height_mode: hw.height_mode || "auto",
            previewKind: this.getGalleryPreviewKind(hw.widget_key, hw.category),
            widthBadge: this.getGalleryWidthBadge(hw.width_mode || "medium"),
            testid: `restore-widget-${hw.widget_key}`,
        }));
        const availItems = (this.state.payload.available_to_pin || []).map((av) => ({
            ...av,
            id: null,
            sourceKind: "available",
            width_mode: av.default_width || "medium",
            height_mode: av.default_height || "auto",
            previewKind: this.getGalleryPreviewKind(av.widget_key, av.category),
            widthBadge: this.getGalleryWidthBadge(av.default_width || "medium"),
            testid: `pin-avail-${av.widget_key}`,
        }));
        return [...hiddenItems, ...availItems];
    }

    getGalleryPreviewKind(widgetKey, category) {
        if (widgetKey === "ops_workshop_activity_chart") {
            return "production";
        }
        if (widgetKey === "ops_watchtower_printers") {
            return "fleet";
        }
        if (
            widgetKey === "ops_kpi_primary" ||
            widgetKey === "ops_kpi_active_jobs" ||
            widgetKey === "ops_kpi_dispatch" ||
            widgetKey === "ops_kpi_open_filament"
        ) {
            return "kpi";
        }
        if (widgetKey === "ops_print_queue") {
            return "queue";
        }
        if (widgetKey === "ops_workspace_bento") {
            return "bento";
        }
        if (widgetKey === "ops_live_whatsapp_inbox") {
            return "whatsapp";
        }
        if (widgetKey === "ops_live_ai_chat" || widgetKey === "ops_voice_quick_note") {
            return "assistant";
        }
        if (widgetKey === "ops_social_accounts") {
            return "social";
        }
        if (widgetKey === "ops_brand_welcome" || widgetKey === "ops_live_pulse_radar") {
            return "bento";
        }
        if (category === "financial" || String(widgetKey || "").startsWith("fin_")) {
            return "financial";
        }
        return "generic";
    }

    getGalleryWidthBadge(widthMode) {
        const norm = this.getNormalizedWidthValue(widthMode);
        const found = WIDTH_MODES.find((m) => m.key === norm);
        return found ? found.label : "50%";
    }

    onGalleryAddClick(item) {
        if (!item) {
            return;
        }
        if (item.sourceKind === "hidden" && item.id) {
            this.onDraftToggleVisible(item.id, true);
        } else if (item.widget_key) {
            this.onPinAvailableWidget(item.widget_key);
        }
    }

    onGalleryDragStart(item, ev) {
        if (!this.state.editLayout || this.state.resizingCardId || !item) {
            return;
        }
        this.state.draggingWidgetId = null;
        this.state.draggingGalleryItem = {
            sourceKind: item.sourceKind,
            id: item.id || null,
            widget_key: item.widget_key,
            title: item.title,
            width_mode: item.width_mode || "medium",
            height_mode: item.height_mode || "auto",
        };
        if (ev?.dataTransfer) {
            ev.dataTransfer.effectAllowed = "copyMove";
            ev.dataTransfer.setData("text/plain", String(item.widget_key || item.id || ""));
        }
    }

    onSetDraftDensity(density) {
        this.state.draftDensity = density;
    }

    onSetDraftAnim(level) {
        this.state.draftAnimationLevel = level;
    }

    _clearDragState() {
        this.state.draggingWidgetId = null;
        this.state.draggingGalleryItem = null;
        this.state.dragOverWidgetId = null;
        this.state.dragInsertPosition = null;
        this.state.dragOverEndZone = false;
        this.state.pointerDragActive = null;
        this.state.pointerDragGhost = null;
    }

    // ------------------------------------------------------------------
    // Smooth 60fps Pointer Drag & 2D Grid Placement (Order + 12-Col Slot)
    // ------------------------------------------------------------------
    get pointerDragGhostStyle() {
        const g = this.state.pointerDragGhost;
        if (!g) {
            return "";
        }
        return `left:${g.leftPx}px;top:${g.topPx}px;width:${g.widthPx}px;height:${g.heightPx}px;`;
    }

    get pointerDragPreviewBaseStyle() {
        const p = this.state.pointerDragActive;
        if (!p) {
            return "";
        }
        return `width:${p.widthPx}px;height:${p.heightPx}px;transform:translate3d(${p.x}px,${p.y}px,0) scale(1.015);`;
    }

    _isInteractiveDragTarget(target) {
        if (!target || typeof target.closest !== "function") {
            return false;
        }
        return Boolean(
            target.closest(
                "select, button, input, textarea, a, label, option, summary, " +
                    ".o_widget_comp_inspector, " +
                    ".o_card_resize_handle, .o_card_resize_edge_r, .o_card_resize_edge_l, " +
                    ".o_card_resize_edge_b, .o_card_resize_edge_t, " +
                    "[contenteditable='true']"
            )
        );
    }

    onCardPointerDown(wItem, ev) {
        if (!this.state.editLayout || this.state.resizingCardId || !wItem) {
            return;
        }
        if (ev.button !== undefined && ev.button !== 0) {
            return;
        }
        if (this._isInteractiveDragTarget(ev.target)) {
            return;
        }
        const cardEl = ev.currentTarget?.closest?.(".o_alter_widget") || ev.currentTarget;
        if (!cardEl) {
            return;
        }
        const rect = cardEl.getBoundingClientRect();
        const cols = this.getWidgetEffectiveCols(wItem);
        const rowSpan = Number(wItem._placedRowSpan || this._getWidgetRowSpanPx(wItem));
        this._cleanupPointerDrag();
        this._pointerDrag = {
            source: "card",
            widgetId: wItem.id,
            widgetKey: wItem.widget_key,
            title: wItem.title,
            subtitle: wItem.subtitle || "",
            cols,
            rowSpan,
            startX: ev.clientX,
            startY: ev.clientY,
            lastX: ev.clientX,
            lastY: ev.clientY,
            offsetX: Math.min(Math.max(24, ev.clientX - rect.left), Math.max(24, rect.width - 24)),
            offsetY: Math.min(Math.max(16, ev.clientY - rect.top), 56),
            previewWidth: Math.min(460, Math.max(220, Math.round(rect.width))),
            previewHeight: Math.min(180, Math.max(96, Math.round(rect.height))),
            cardHeight: Math.round(rect.height),
            activated: false,
            targetOrderIdx: null,
            targetColStart: Number(wItem._placedColStart || wItem.custom_col_start || 1),
            targetRowStart: Number(wItem._placedRowStart || wItem.custom_row_start || 1),
        };
        window.addEventListener("pointermove", this._boundDragPointerMove, {passive: false});
        window.addEventListener("pointerup", this._boundDragPointerUp);
        window.addEventListener("pointercancel", this._boundDragPointerUp);
        window.addEventListener("keydown", this._boundDragKeyDown);
    }

    onGalleryPointerDown(gItem, ev) {
        if (!this.state.editLayout || this.state.resizingCardId || !gItem) {
            return;
        }
        if (ev.button !== undefined && ev.button !== 0) {
            return;
        }
        if (this._isInteractiveDragTarget(ev.target)) {
            return;
        }
        const cardEl = ev.currentTarget;
        const rect = cardEl ? cardEl.getBoundingClientRect() : {left: ev.clientX - 110, top: ev.clientY - 24, width: 240, height: 140};
        const cols = WIDTH_COLS_MAP[gItem.width_mode] || 6;
        const estH = Number(DEFAULT_WIDGET_EST_HEIGHT[gItem.widget_key] || 220);
        const rowSpan = Math.max(8, Math.ceil((estH + GRID_ROW_GAP_PX) / GRID_ROW_PITCH_PX));
        this._cleanupPointerDrag();
        this._pointerDrag = {
            source: "gallery",
            galleryItem: {
                sourceKind: gItem.sourceKind,
                id: gItem.id || null,
                widget_key: gItem.widget_key,
                title: gItem.title,
                subtitle: gItem.subtitle || "",
                width_mode: gItem.width_mode || "medium",
                height_mode: gItem.height_mode || "auto",
            },
            widgetId: null,
            widgetKey: gItem.widget_key,
            title: gItem.title,
            subtitle: gItem.subtitle || "",
            cols,
            rowSpan,
            startX: ev.clientX,
            startY: ev.clientY,
            lastX: ev.clientX,
            lastY: ev.clientY,
            offsetX: Math.min(Math.max(24, ev.clientX - rect.left), 140),
            offsetY: Math.min(Math.max(16, ev.clientY - rect.top), 40),
            previewWidth: 280,
            previewHeight: 118,
            cardHeight: 148,
            activated: false,
            targetOrderIdx: null,
            targetColStart: 1,
            targetRowStart: 1,
        };
        window.addEventListener("pointermove", this._boundDragPointerMove, {passive: false});
        window.addEventListener("pointerup", this._boundDragPointerUp);
        window.addEventListener("pointercancel", this._boundDragPointerUp);
        window.addEventListener("keydown", this._boundDragKeyDown);
    }

    _onDragKeyDown(ev) {
        if (ev.key === "Escape" && this._pointerDrag) {
            ev.preventDefault();
            this._cleanupPointerDrag();
            this._clearDragState();
        }
    }

    _onDragPointerMove(ev) {
        const sess = this._pointerDrag;
        if (!sess) {
            return;
        }
        sess.lastX = ev.clientX;
        sess.lastY = ev.clientY;
        if (!sess.activated) {
            const dist = Math.hypot(ev.clientX - sess.startX, ev.clientY - sess.startY);
            if (dist < 5) {
                return;
            }
            sess.activated = true;
            if (typeof document !== "undefined") {
                document.body.classList.add("o_alter_ptr_dragging");
            }
            if (sess.source === "card") {
                this.state.draggingWidgetId = sess.widgetId;
                this.state.draggingGalleryItem = null;
            } else {
                this.state.draggingWidgetId = null;
                this.state.draggingGalleryItem = sess.galleryItem;
            }
            this.state.pointerDragActive = {
                title: sess.title,
                subtitle: sess.subtitle,
                widthPx: sess.previewWidth,
                heightPx: sess.previewHeight,
                x: Math.round(ev.clientX - sess.offsetX),
                y: Math.round(ev.clientY - sess.offsetY),
                metaText: `${sess.cols}/12`,
            };
            this._startPointerDragLoop();
        }
        ev.preventDefault();
        this._updatePointerDragTarget(ev.clientX, ev.clientY);
    }

    _startPointerDragLoop() {
        if (this._pointerDragRaf || typeof window === "undefined") {
            return;
        }
        const tick = () => {
            this._pointerDragRaf = 0;
            const sess = this._pointerDrag;
            if (!sess || !sess.activated) {
                return;
            }
            const x = Math.round(sess.lastX - sess.offsetX);
            const y = Math.round(sess.lastY - sess.offsetY);
            const previewEl = this.dragPreviewRef.el;
            if (previewEl) {
                previewEl.style.transform = `translate3d(${x}px, ${y}px, 0) scale(1.015)`;
            }
            // Smooth auto-scroll when pointer nears top or bottom of workspace scroll root
            const scroller = this.rootRef.el;
            if (scroller) {
                const sRect = scroller.getBoundingClientRect();
                const edge = 88;
                let scrolled = false;
                if (sess.lastY < sRect.top + edge) {
                    const ratio = Math.min(1, Math.max(0, (sRect.top + edge - sess.lastY) / edge));
                    const delta = Math.max(4, Math.round(ratio * 18));
                    if (scroller.scrollTop > 0) {
                        scroller.scrollTop -= delta;
                        scrolled = true;
                    }
                } else if (sess.lastY > sRect.bottom - edge) {
                    const ratio = Math.min(1, Math.max(0, (sess.lastY - (sRect.bottom - edge)) / edge));
                    const delta = Math.max(4, Math.round(ratio * 18));
                    const maxScroll = scroller.scrollHeight - scroller.clientHeight;
                    if (scroller.scrollTop < maxScroll) {
                        scroller.scrollTop += delta;
                        scrolled = true;
                    }
                }
                if (scrolled) {
                    this._updatePointerDragTarget(sess.lastX, sess.lastY);
                }
            }
            this._pointerDragRaf = window.requestAnimationFrame(tick);
        };
        this._pointerDragRaf = window.requestAnimationFrame(tick);
    }

    _updatePointerDragTarget(clientX, clientY) {
        const sess = this._pointerDrag;
        const gridEl = this.upperBentoRef.el;
        if (!sess || !gridEl || !Array.isArray(this.state.draftWidgets)) {
            return;
        }
        const gridRect = gridEl.getBoundingClientRect();
        if (!gridRect || gridRect.width < 120) {
            return;
        }

        const cs = window.getComputedStyle(gridEl);
        const gapPx = parseFloat(cs.columnGap || cs.gap || "8") || 8;
        const colUnit = (gridRect.width + gapPx) / 12;

        // Free 2D (X column 1..12 + Y row 1..580) target snapped magnetically upward without gaps
        let colStart = 1;
        if (sess.cols < 12) {
            const relLeft = clientX - sess.offsetX - gridRect.left;
            const rawCol = Math.round(relLeft / Math.max(12, colUnit)) + 1;
            colStart = Math.max(1, Math.min(13 - sess.cols, rawCol));
        }
        const relTop = Math.max(0, clientY - sess.offsetY - gridRect.top);
        let rowStart = Math.max(1, Math.min(580, Math.round(relTop / GRID_ROW_PITCH_PX) + 1));

        // Preview exact compacted landing row/col (identical to drop + save)
        const previewTargetId = sess.source === "card" ? sess.widgetId : -99999;
        const previewDraft =
            sess.source === "card"
                ? this.state.draftWidgets.map((w) =>
                      w.id === previewTargetId
                          ? {
                                ...w,
                                custom_col_start: sess.cols >= 12 ? 1 : colStart,
                                custom_row_start: rowStart,
                            }
                          : w
                  )
                : [
                      ...this.state.draftWidgets,
                      {
                          id: previewTargetId,
                          widget_key: sess.widgetKey,
                          width_mode: sess.galleryItem?.width_mode || "medium",
                          height_mode: sess.galleryItem?.height_mode || "auto",
                          custom_cols: sess.cols,
                          custom_col_start: sess.cols >= 12 ? 1 : colStart,
                          custom_row_start: rowStart,
                          custom_height_px: 0,
                          is_visible: true,
                          is_collapsed: false,
                      },
                  ];
        const previewResolved = this._resolve2DCollisions(previewDraft, previewTargetId);
        const snappedTarget = previewResolved.find((w) => w.id === previewTargetId);
        if (snappedTarget) {
            colStart = Number(snappedTarget.custom_col_start || colStart);
            rowStart = Number(snappedTarget.custom_row_start || rowStart);
        }

        sess.targetColStart = colStart;
        sess.targetRowStart = rowStart;
        sess.targetOrderIdx = null;

        const ghostLeftPx = Math.max(0, Math.round((colStart - 1) * colUnit));
        const ghostWidthPx = Math.max(
            48,
            Math.min(Math.round(gridRect.width - ghostLeftPx), Math.round(sess.cols * colUnit - gapPx))
        );
        const ghostTopPx = Math.max(0, (rowStart - 1) * GRID_ROW_PITCH_PX);
        const ghostHeightPx = Math.max(70, (sess.rowSpan || 10) * GRID_ROW_PITCH_PX - GRID_ROW_GAP_PX);
        const colRangeEnd = colStart + sess.cols - 1;
        const rowLabel = this.isFrench ? "L" : "R";
        const badgeText =
            sess.cols >= 12
                ? `12/12 · ${rowLabel}${rowStart} · ${sess.title}`
                : `Col ${colStart}–${colRangeEnd} · ${rowLabel}${rowStart}`;

        if (this.state.dragOverWidgetId !== null) {
            this.state.dragOverWidgetId = null;
        }
        if (this.state.dragInsertPosition !== null) {
            this.state.dragInsertPosition = null;
        }
        if (this.state.dragOverEndZone !== false) {
            this.state.dragOverEndZone = false;
        }

        const prevG = this.state.pointerDragGhost;
        const roundedTop = Math.round(ghostTopPx);
        const roundedHeight = Math.round(ghostHeightPx);
        if (
            !prevG ||
            prevG.leftPx !== ghostLeftPx ||
            prevG.topPx !== roundedTop ||
            prevG.widthPx !== ghostWidthPx ||
            prevG.heightPx !== roundedHeight ||
            prevG.badgeText !== badgeText
        ) {
            this.state.pointerDragGhost = {
                leftPx: ghostLeftPx,
                topPx: roundedTop,
                widthPx: ghostWidthPx,
                heightPx: roundedHeight,
                colStart,
                rowStart,
                badgeText,
            };
        }
        if (this.state.pointerDragActive) {
            const nextMeta =
                sess.cols >= 12 ? `12/12 · ${rowLabel}${rowStart}` : `${sess.cols}/12 · Col ${colStart} · ${rowLabel}${rowStart}`;
            if (this.state.pointerDragActive.metaText !== nextMeta) {
                this.state.pointerDragActive = {
                    ...this.state.pointerDragActive,
                    metaText: nextMeta,
                };
            }
        }
    }

    async _onDragPointerUp() {
        const sess = this._pointerDrag;
        this._cleanupPointerDrag();
        if (!sess) {
            return;
        }
        const wasActivated = sess.activated;
        const targetColStart = Math.max(1, Number(sess.targetColStart || 1));
        const targetRowStart = Math.max(1, Number(sess.targetRowStart || 1));
        this._clearDragState();

        if (!wasActivated || !this.state.editLayout || !Array.isArray(this.state.draftWidgets)) {
            return;
        }

        let list = [...this.state.draftWidgets];
        if (sess.source === "card") {
            list = list.map((w) =>
                w.id === sess.widgetId
                    ? {
                          ...w,
                          custom_col_start: sess.cols >= 12 ? 1 : targetColStart,
                          custom_row_start: targetRowStart,
                      }
                    : w
            );
            list = this._resolve2DCollisions(list, sess.widgetId);
            list.sort((a, b) => {
                if (Boolean(a.is_pinned) !== Boolean(b.is_pinned)) {
                    return a.is_pinned ? -1 : 1;
                }
                const rDiff = Number(a.custom_row_start || 0) - Number(b.custom_row_start || 0);
                if (rDiff !== 0) {
                    return rDiff;
                }
                return Number(a.custom_col_start || 0) - Number(b.custom_col_start || 0);
            });
            this.state.draftWidgets = list;
            return;
        }

        if (sess.source === "gallery" && sess.galleryItem) {
            const gItem = sess.galleryItem;
            if (gItem.sourceKind === "hidden") {
                const targetW = list.find(
                    (w) => (gItem.id && w.id === gItem.id) || w.widget_key === gItem.widget_key
                );
                if (!targetW) {
                    return;
                }
                list = list.map((w) =>
                    w.id === targetW.id
                        ? {
                              ...w,
                              is_visible: true,
                              is_collapsed: false,
                              custom_col_start: sess.cols >= 12 ? 1 : targetColStart,
                              custom_row_start: targetRowStart,
                          }
                        : w
                );
                this.state.draftWidgets = this._resolve2DCollisions(list, targetW.id);
            } else if (gItem.sourceKind === "available" && gItem.widget_key) {
                await this._pinAvailableWidgetAt(
                    gItem.widget_key,
                    list.length,
                    sess.cols >= 12 ? 1 : targetColStart,
                    targetRowStart
                );
            }
        }
    }

    _cleanupPointerDrag() {
        if (this._pointerDragRaf && typeof window !== "undefined") {
            window.cancelAnimationFrame(this._pointerDragRaf);
            this._pointerDragRaf = 0;
        }
        if (typeof window !== "undefined") {
            window.removeEventListener("pointermove", this._boundDragPointerMove);
            window.removeEventListener("pointerup", this._boundDragPointerUp);
            window.removeEventListener("pointercancel", this._boundDragPointerUp);
            window.removeEventListener("keydown", this._boundDragKeyDown);
        }
        if (typeof document !== "undefined") {
            document.body.classList.remove("o_alter_ptr_dragging");
        }
        this._pointerDrag = null;
    }

    _autoScrollWhileDragging(ev) {
        const scroller = this.rootRef.el;
        if (!scroller || !ev || !ev.clientY) {
            return;
        }
        const rect = scroller.getBoundingClientRect();
        const edge = 90;
        if (ev.clientY < rect.top + edge) {
            const ratio = Math.min(1, Math.max(0, (rect.top + edge - ev.clientY) / edge));
            scroller.scrollTop -= Math.max(6, Math.round(ratio * 22));
        } else if (ev.clientY > rect.bottom - edge) {
            const ratio = Math.min(1, Math.max(0, (ev.clientY - (rect.bottom - edge)) / edge));
            scroller.scrollTop += Math.max(6, Math.round(ratio * 22));
        }
    }

    onOverviewDragOver(ev) {
        if (!this.state.editLayout || (!this.state.draggingWidgetId && !this.state.draggingGalleryItem)) {
            return;
        }
        this._autoScrollWhileDragging(ev);
    }

    // Drag-and-drop reorder & Gliss gallery drop in Edit Layout mode
    onCardDragStart(widgetId, ev) {
        if (!this.state.editLayout || this.state.resizingCardId) {
            ev?.preventDefault?.();
            return;
        }
        if (ev?.target?.closest?.("select, button, input, .o_card_resize_handle, .o_card_resize_edge_r, .o_card_resize_edge_b")) {
            ev.preventDefault();
            return;
        }
        this.state.draggingGalleryItem = null;
        this.state.draggingWidgetId = widgetId;
        if (ev.dataTransfer) {
            ev.dataTransfer.effectAllowed = "move";
            ev.dataTransfer.setData("text/plain", String(widgetId));
        }
    }

    onCardDragOver(widgetId, ev) {
        if (!this.state.editLayout || (!this.state.draggingWidgetId && !this.state.draggingGalleryItem)) {
            return;
        }
        ev.preventDefault();
        if (ev.dataTransfer) {
            ev.dataTransfer.dropEffect = this.state.draggingGalleryItem ? "copy" : "move";
        }
        const rect = ev.currentTarget?.getBoundingClientRect?.();
        let insertPos = "before";
        if (rect) {
            const isWide = rect.width > 520;
            const isBefore = isWide
                ? ev.clientY < rect.top + rect.height / 2
                : ev.clientX < rect.left + rect.width / 2;
            insertPos = isBefore ? "before" : "after";
        }
        if (this.state.dragOverWidgetId !== widgetId) {
            this.state.dragOverWidgetId = widgetId;
        }
        if (this.state.dragInsertPosition !== insertPos) {
            this.state.dragInsertPosition = insertPos;
        }
        this.state.dragOverEndZone = false;
        this._autoScrollWhileDragging(ev);
    }

    async onCardDrop(targetId, ev) {
        if (!this.state.editLayout || !Array.isArray(this.state.draftWidgets)) {
            return;
        }
        ev.preventDefault();
        ev.stopPropagation();
        const sourceId = this.state.draggingWidgetId;
        const galleryItem = this.state.draggingGalleryItem;
        const insertPos = this.state.dragInsertPosition || "before";
        this._clearDragState();

        const list = [...this.state.draftWidgets];
        const targetIdx = list.findIndex((w) => w.id === targetId);
        if (targetIdx < 0) {
            return;
        }

        if (sourceId) {
            if (sourceId === targetId) {
                return;
            }
            const fromIdx = list.findIndex((w) => w.id === sourceId);
            if (fromIdx < 0) {
                return;
            }
            const [moved] = list.splice(fromIdx, 1);
            const refreshedTargetIdx = list.findIndex((w) => w.id === targetId);
            const dropIdx = insertPos === "after" ? refreshedTargetIdx + 1 : refreshedTargetIdx;
            list.splice(dropIdx, 0, moved);
            this.state.draftWidgets = list;
            return;
        }

        if (galleryItem) {
            let insertIdx = insertPos === "after" ? targetIdx + 1 : targetIdx;
            if (galleryItem.sourceKind === "hidden") {
                const oldIdx = list.findIndex(
                    (w) =>
                        (galleryItem.id && w.id === galleryItem.id) ||
                        w.widget_key === galleryItem.widget_key
                );
                if (oldIdx < 0) {
                    return;
                }
                const [existing] = list.splice(oldIdx, 1);
                if (oldIdx < insertIdx) {
                    insertIdx = Math.max(0, insertIdx - 1);
                }
                list.splice(insertIdx, 0, {
                    ...existing,
                    is_visible: true,
                    is_collapsed: false,
                });
                this.state.draftWidgets = list;
            } else if (galleryItem.sourceKind === "available" && galleryItem.widget_key) {
                await this._pinAvailableWidgetAt(galleryItem.widget_key, insertIdx);
            }
        }
    }

    onEndZoneDragOver(ev) {
        if (!this.state.editLayout || (!this.state.draggingWidgetId && !this.state.draggingGalleryItem)) {
            return;
        }
        ev.preventDefault();
        if (ev.dataTransfer) {
            ev.dataTransfer.dropEffect = this.state.draggingGalleryItem ? "copy" : "move";
        }
        this.state.dragOverWidgetId = null;
        this.state.dragInsertPosition = null;
        this.state.dragOverEndZone = true;
        this._autoScrollWhileDragging(ev);
    }

    async onEndZoneDrop(ev) {
        if (!this.state.editLayout || !Array.isArray(this.state.draftWidgets)) {
            return;
        }
        ev.preventDefault();
        ev.stopPropagation();
        const sourceId = this.state.draggingWidgetId;
        const galleryItem = this.state.draggingGalleryItem;
        this._clearDragState();

        const list = [...this.state.draftWidgets];
        if (sourceId) {
            const fromIdx = list.findIndex((w) => w.id === sourceId);
            if (fromIdx < 0) {
                return;
            }
            const [moved] = list.splice(fromIdx, 1);
            list.push(moved);
            this.state.draftWidgets = list;
            return;
        }

        if (galleryItem) {
            if (galleryItem.sourceKind === "hidden") {
                const oldIdx = list.findIndex(
                    (w) =>
                        (galleryItem.id && w.id === galleryItem.id) ||
                        w.widget_key === galleryItem.widget_key
                );
                if (oldIdx < 0) {
                    return;
                }
                const [existing] = list.splice(oldIdx, 1);
                list.push({
                    ...existing,
                    is_visible: true,
                    is_collapsed: false,
                });
                this.state.draftWidgets = list;
            } else if (galleryItem.sourceKind === "available" && galleryItem.widget_key) {
                await this._pinAvailableWidgetAt(galleryItem.widget_key, null);
            }
        }
    }

    onCardDragEnd() {
        this._clearDragState();
    }

    // Corner & edge pointer drag-to-resize handle (True 2D Diagonal & Up/Down/Left/Right 80..2400px)
    _sumColumnChildrenHeightPx(el) {
        if (!el) {
            return 0;
        }
        const cs = window.getComputedStyle(el);
        const padV = (parseFloat(cs.paddingTop) || 0) + (parseFloat(cs.paddingBottom) || 0);
        const borderV = (parseFloat(cs.borderTopWidth) || 0) + (parseFloat(cs.borderBottomWidth) || 0);
        if (cs.display !== "flex" || cs.flexDirection !== "column") {
            return el.getBoundingClientRect().height;
        }
        const gap = parseFloat(cs.rowGap || cs.gap) || 0;
        let childSum = 0;
        let visibleCount = 0;
        for (const ch of el.children) {
            const ccs = window.getComputedStyle(ch);
            if (ccs.display === "none" || ccs.position === "absolute" || ccs.position === "fixed") {
                continue;
            }
            const mt = parseFloat(ccs.marginTop) || 0;
            const mb = parseFloat(ccs.marginBottom) || 0;
            let h = ch.getBoundingClientRect().height;
            if (
                parseFloat(ccs.flexGrow || "0") > 0 &&
                ccs.display === "flex" &&
                ccs.flexDirection === "column" &&
                !ch.classList.contains("o_ai_stream") &&
                !ch.classList.contains("o_wa_thread_list") &&
                !ch.classList.contains("o_voice_memo_list")
            ) {
                h = this._sumColumnChildrenHeightPx(ch);
            }
            childSum += h + mt + mb;
            visibleCount += 1;
        }
        const totalGap = visibleCount > 1 ? gap * (visibleCount - 1) : 0;
        return padV + borderV + childSum + totalGap;
    }

    _measureNaturalCardSurfacePx(cardEl) {
        if (!cardEl) {
            return 0;
        }
        const magicContent = cardEl.querySelector(
            ":scope > .magic-bento__cell > .magic-bento__card > .magic-bento__content"
        );
        const surfEl = cardEl.querySelector(
            ":scope > .o_alter_panel, :scope > .o_queue_card, :scope > .o_wa_card, :scope > .o_workspace_section"
        );
        const box = magicContent || surfEl;
        if (!box) {
            return 0;
        }
        const raw = Math.ceil(this._sumColumnChildrenHeightPx(box) + (magicContent ? 2 : 0));
        return Math.max(80, Math.min(MAX_WIDGET_HEIGHT_PX, raw));
    }

    _measureAllAutoCardsNow() {
        const gridEl = this.upperBentoRef.el;
        if (!gridEl || this.state.resizingCardId || this._pointerDrag?.activated) {
            return;
        }
        const nextCards = {...this.state.measuredCardHeights};
        let changed = false;
        for (const cardEl of gridEl.querySelectorAll(".o_alter_widget[data-widget-id]")) {
            const wid = Number(cardEl.dataset.widgetId || 0);
            if (!wid || cardEl.classList.contains("has_custom_height") || cardEl.classList.contains("is_collapsed")) {
                continue;
            }
            const sh = this._measureNaturalCardSurfacePx(cardEl);
            if (sh >= 80 && Math.abs((nextCards[wid] || 0) - sh) > 2) {
                nextCards[wid] = sh;
                changed = true;
            }
        }
        if (changed) {
            this.state.measuredCardHeights = nextCards;
        }
    }

    _syncCardResizeObserver() {
        const gridEl = this.upperBentoRef.el;
        if (!gridEl || typeof ResizeObserver === "undefined") {
            return;
        }
        if (!this._gridResizeObserver) {
            this._gridResizeObserver = new ResizeObserver(() => {
                this._measureAllAutoCardsNow();
            });
        }
        for (const cardEl of gridEl.querySelectorAll(".o_alter_widget[data-widget-id]")) {
            const targets = cardEl.querySelectorAll(
                ":scope > .magic-bento__cell > .magic-bento__card > .magic-bento__content, " +
                    ":scope > .o_alter_panel, :scope > .o_queue_card, :scope > .o_wa_card, :scope > .o_workspace_section, " +
                    ":scope .o_bento_facts_grid, :scope .o_welcome_main_layout"
            );
            for (const tEl of targets) {
                if (!this._observedCardEls.has(tEl)) {
                    this._gridResizeObserver.observe(tEl);
                    this._observedCardEls.add(tEl);
                }
            }
        }
        if (typeof window !== "undefined") {
            window.requestAnimationFrame(() => this._measureAllAutoCardsNow());
        }
    }

    _destroyCardResizeObserver() {
        if (this._gridResizeObserver) {
            this._gridResizeObserver.disconnect();
            this._gridResizeObserver = null;
        }
        this._observedCardEls.clear();
    }

    onResizePointerDown(item, ev, axis = "both") {
        if (ev.button !== undefined && ev.button !== 0) {
            return;
        }
        ev.preventDefault();
        ev.stopPropagation();
        ev.currentTarget.setPointerCapture?.(ev.pointerId);
        const cardEl = ev.currentTarget.closest(".o_alter_widget");
        const gridEl = cardEl && cardEl.closest(".o_alter_widgets_grid");
        if (!cardEl || !gridEl) {
            return;
        }
        const surfEl =
            cardEl.querySelector(
                ":scope > .magic-bento__cell, :scope > .o_alter_panel, :scope > .o_queue_card, :scope > .o_wa_card, :scope > .o_workspace_section"
            ) || cardEl;
        const gridRect = gridEl.getBoundingClientRect();
        const cardRect = cardEl.getBoundingClientRect();
        const surfRect = surfEl.getBoundingClientRect();
        const initialCols = this.getWidgetEffectiveCols(item);
        const initialColStart = Number(item._placedColStart || item.custom_col_start || 1);
        const initialRowStart = Number(item._placedRowStart || item.custom_row_start || 1);
        const initialHeightPx =
            Number(item.custom_height_px || 0) >= MIN_WIDGET_HEIGHT_PX
                ? Number(item.custom_height_px)
                : HEIGHT_PX_MAP[item.height_mode] || 0;
        const validAxes = new Set(["width", "width-l", "height", "height-t", "both", "both-bl", "both-tr", "both-tl"]);
        const cleanAxis = validAxes.has(axis) ? axis : "both";
        const isWidthAxis = cleanAxis.startsWith("both") || cleanAxis.startsWith("width");
        const isHeightAxis = cleanAxis.startsWith("both") || cleanAxis.startsWith("height");
        this._resizeSession = {
            cardId: item.id,
            axis: cleanAxis,
            startX: ev.clientX,
            startY: ev.clientY,
            startWidthPx: cardRect.width,
            startHeightPx: surfRect.height,
            gridWidthPx: Math.max(320, gridRect.width),
            initialCols,
            initialColStart,
            initialRowStart,
            initialHeightPx,
            initialWidthMode: item.width_mode || "medium",
            initialHeightMode: item.height_mode || "auto",
            widthTouched: cleanAxis === "width" || cleanAxis === "width-l",
            heightTouched: cleanAxis === "height" || cleanAxis === "height-t",
        };
        this.state.resizingCardId = item.id;
        this.state.resizePreviewCols = initialCols;
        this.state.resizePreviewColStart = initialColStart;
        this.state.resizePreviewRowStart = initialRowStart;
        this.state.resizePreviewHeightPx = initialHeightPx;
        this.state.resizePreviewWidth = item.width_mode || "medium";
        this.state.resizePreviewHeight = item.height_mode || "auto";
        if (typeof document !== "undefined" && (isWidthAxis || isHeightAxis)) {
            document.body.classList.add("o_alter_ptr_resizing");
        }
        window.addEventListener("pointermove", this._boundPointerMove);
        window.addEventListener("pointerup", this._boundPointerUp);
        window.addEventListener("pointercancel", this._boundPointerUp);
    }

    _onResizePointerMove(ev) {
        const sess = this._resizeSession;
        if (!sess) {
            return;
        }
        const rawDx = ev.clientX - sess.startX;
        const rawDy = ev.clientY - sess.startY;
        const isLeft = sess.axis === "both-bl" || sess.axis === "both-tl" || sess.axis === "width-l";
        const isTop = sess.axis === "height-t" || sess.axis === "both-tr" || sess.axis === "both-tl";
        const dx = isLeft ? -rawDx : rawDx;
        const dy = isTop ? -rawDy : rawDy;

        if (sess.axis.startsWith("both") || sess.axis.startsWith("width")) {
            if (sess.axis.startsWith("width") || Math.abs(dx) >= 4 || sess.widthTouched) {
                sess.widthTouched = true;
                const targetWidthPx = Math.max(96, sess.startWidthPx + dx);
                const cols = Math.max(2, Math.min(12, Math.round((targetWidthPx / sess.gridWidthPx) * 12)));
                this.state.resizePreviewCols = cols;
                this.state.resizePreviewWidth = COLS_TO_WIDTH_MODE[cols] || "medium";
                if (isLeft) {
                    const deltaCols = sess.initialCols - cols;
                    this.state.resizePreviewColStart = Math.max(1, Math.min(13 - cols, sess.initialColStart + deltaCols));
                }
            }
        }

        if (sess.axis.startsWith("both") || sess.axis.startsWith("height")) {
            if (sess.axis.startsWith("height") || Math.abs(dy) >= 4 || sess.heightTouched) {
                sess.heightTouched = true;
                const heightPx = Math.max(
                    MIN_WIDGET_HEIGHT_PX,
                    Math.min(MAX_WIDGET_HEIGHT_PX, Math.round(sess.startHeightPx + dy))
                );
                this.state.resizePreviewHeightPx = heightPx;
                if (isTop) {
                    const rowDelta = Math.round((sess.startHeightPx - heightPx) / GRID_ROW_PITCH_PX);
                    this.state.resizePreviewRowStart = Math.max(1, sess.initialRowStart + rowDelta);
                }
                if (heightPx < 220) {
                    this.state.resizePreviewHeight = "short";
                } else if (heightPx < 360) {
                    this.state.resizePreviewHeight = "medium";
                } else {
                    this.state.resizePreviewHeight = "tall";
                }
            }
        }
    }

    async _onResizePointerUp() {
        const sess = this._resizeSession;
        this._cleanupResizeListeners();
        if (typeof document !== "undefined") {
            document.body.classList.remove("o_alter_ptr_resizing");
        }
        if (!sess) {
            return;
        }
        const finalCols = Number(this.state.resizePreviewCols || sess.initialCols || 6);
        const finalColStart = Number(this.state.resizePreviewColStart || sess.initialColStart || 1);
        const finalRowStart = Number(this.state.resizePreviewRowStart || sess.initialRowStart || 1);
        const finalHeightPx = Number(this.state.resizePreviewHeightPx || 0);
        const finalWidth = this.state.resizePreviewWidth || sess.initialWidthMode;
        const finalHeight = this.state.resizePreviewHeight || sess.initialHeightMode;
        this._resizeSession = null;
        this.state.resizingCardId = null;
        this.state.resizePreviewWidth = null;
        this.state.resizePreviewHeight = null;
        this.state.resizePreviewCols = null;
        this.state.resizePreviewColStart = null;
        this.state.resizePreviewRowStart = null;
        this.state.resizePreviewHeightPx = null;

        if (
            finalCols === sess.initialCols &&
            finalColStart === sess.initialColStart &&
            finalRowStart === sess.initialRowStart &&
            finalHeightPx === sess.initialHeightPx &&
            finalWidth === sess.initialWidthMode &&
            finalHeight === sess.initialHeightMode
        ) {
            return;
        }
        if (this.state.editLayout && Array.isArray(this.state.draftWidgets)) {
            this._patchDraftWidget(
                sess.cardId,
                {
                    width_mode: finalWidth,
                    height_mode: finalHeight,
                    custom_cols: finalCols,
                    custom_col_start: finalCols >= 12 ? 1 : finalColStart,
                    custom_row_start: finalRowStart,
                    custom_height_px: finalHeightPx,
                },
                true
            );
            return;
        }
        const dashId = this.state.payload.dashboard_id;
        if (!dashId) {
            return;
        }
        try {
            const data = await this.orm.call(
                "alter3d.user.dashboard",
                "action_resize_widget",
                [[dashId], sess.cardId],
                {
                    width_mode: finalWidth,
                    height_mode: finalHeight,
                    custom_cols: finalCols,
                    custom_col_start: finalCols >= 12 ? 1 : finalColStart,
                    custom_row_start: finalRowStart,
                    custom_height_px: finalHeightPx,
                }
            );
            this.state.payload = data;
            this._syncStateAfterPayload(data);
        } catch {
            this.notification.add(this.ui.layoutSaveError, {type: "danger"});
        }
    }

    _cleanupResizeListeners() {
        window.removeEventListener("pointermove", this._boundPointerMove);
        window.removeEventListener("pointerup", this._boundPointerUp);
        window.removeEventListener("pointercancel", this._boundPointerUp);
    }

    // ------------------------------------------------------------------
    // Production Analytics Chart (Filament + Finish Sheen Contract)
    // ------------------------------------------------------------------
    get prodPeriodItems() {
        const periods = this.overviewPilot.production_periods || {};
        return ["7d", "30d", "90d"].map((key) => ({
            value: key,
            label:
                (periods[key] && periods[key].label) ||
                (key === "7d"
                    ? this.isFrench
                        ? "7 jours"
                        : "7 days"
                    : key === "30d"
                      ? this.isFrench
                          ? "30 jours"
                          : "30 days"
                      : this.isFrench
                        ? "90 jours"
                        : "90 days"),
        }));
    }

    onProdPeriodSelect(item) {
        const val = typeof item === "string" ? item : item?.value;
        if (val === "7d" || val === "30d" || val === "90d") {
            this.state.prodPeriod = val;
            this.state.chartFocusKey = null;
        }
    }

    get activeProductionPeriod() {
        const periods = this.overviewPilot.production_periods || {};
        return (
            periods[this.state.prodPeriod] ||
            periods["7d"] || {
                key: "7d",
                label: "7 days",
                labels: [],
                series: [],
                buckets: [],
                reconciliation_total: 0,
                y_max: 4,
                y_ticks: [4, 2, 0],
                has_data: false,
            }
        );
    }

    get productionQcSummary() {
        return (
            this.overviewPilot.qc_summary || {
                qc_pass_pct: 100,
                succeeded_attempts: 0,
                failed_attempts: 0,
                verified_consumed_grams: 0,
                active_spools_count: 0,
            }
        );
    }

    getSwatchBackground(entry) {
        const raw = String((entry && entry.hex) || "#7a7486").trim();
        const m3 = /^#([0-9a-f]{3})$/i.exec(raw);
        const hex = m3
            ? `#${m3[1][0]}${m3[1][0]}${m3[1][1]}${m3[1][1]}${m3[1][2]}${m3[1][2]}`
            : /^#[0-9a-f]{6}$/i.test(raw)
              ? raw
              : "#7a7486";
        if (entry && (entry.is_glossy || String(entry.finish || "").toLowerCase() === "brillant")) {
            const gleam = [1, 3, 5].map((i) => Math.round((parseInt(hex.slice(i, i + 2), 16) + 255) / 2));
            return `linear-gradient(122deg, ${hex} 0 35%, rgb(${gleam.join(", ")}) 51%, ${hex} 68% 100%)`;
        }
        return hex;
    }

    getBarStyle(bar) {
        const pct = Math.max(4, Math.min(100, Number(bar?.height_pct || 0)));
        return `height:${pct}%;background:${this.getSwatchBackground(bar)};`;
    }

    getBarKey(bucketKey, seriesKey) {
        return `${bucketKey}::${seriesKey}`;
    }

    getBarAriaLabel(bucketLabel, bar) {
        const count = Number(bar?.count || 0);
        const label = bar?.label || this.ui.unassigned;
        return `${bucketLabel}, ${label}, ${count} ${this.ui.jobsWord}`;
    }

    setChartFocus(key) {
        this.state.chartFocusKey = key;
    }

    openProdDetailModal() {
        this.state.prodDetailModal = true;
    }

    closeProdDetailModal() {
        this.state.prodDetailModal = false;
    }

    // ------------------------------------------------------------------
    // Merged Upper Printer Fleet (P1S First, A1 Second)
    // ------------------------------------------------------------------
    get fleetUnits() {
        const fleet = this.overviewPilot.fleet || {};
        if (Array.isArray(fleet.units) && fleet.units.length) {
            return fleet.units;
        }
        const wtCard = (this.state.payload.visible_cards || []).find(
            (c) => c.widget_key === "ops_watchtower_printers"
        );
        return (wtCard && wtCard.metrics && wtCard.metrics.printers) || [];
    }

    get canSyncFleet() {
        return Boolean(this.state.payload.can_sync_printers || this.overviewPilot.fleet?.can_sync);
    }

    async onSyncFleet(printerId = false, options = {}) {
        if (!this.canSyncFleet || this.state.fleetSyncStatus === "working") {
            return false;
        }
        const silentToast = Boolean(options && options.silentToast);
        this.state.fleetSyncStatus = "working";
        this.state.syncingPrinterId = printerId || "all";
        try {
            const data = await this.orm.call(
                "alter3d.user.dashboard",
                "rpc_sync_watchtower_printer",
                [printerId || false]
            );
            this.state.payload = data;
            this._syncStateAfterPayload(data);
            this.state.lastFleetSyncedAt = data?.synced_at_display || this._formatClockNow();
            this.state.fleetSyncStatus = "done";
            if (!silentToast) {
                this.notification.add(this.ui.fleetUpdated, {type: "success"});
            }
            this._setTimer(() => {
                if (this.state.fleetSyncStatus === "done") {
                    this.state.fleetSyncStatus = "idle";
                }
            }, 3400);
            return true;
        } catch (err) {
            this.state.fleetSyncStatus = "error";
            if (!silentToast) {
                this.notification.add(err?.data?.message || err?.message || this.ui.syncFailed, {
                    type: "danger",
                });
            }
            this._setTimer(() => {
                if (this.state.fleetSyncStatus === "error") {
                    this.state.fleetSyncStatus = "idle";
                }
            }, 3400);
            return false;
        } finally {
            this.state.syncingPrinterId = null;
        }
    }

    async onSyncDashboardWhatsapp(options = {}) {
        if (!this.state.payload?.can_view_whatsapp || this.state.waSyncing) {
            return false;
        }
        const silentToast = Boolean(options && options.silentToast);
        this.state.waSyncing = true;
        try {
            const data = await this.orm.call("alter3d.user.dashboard", "rpc_sync_whatsapp_dashboard", [false]);
            this.state.payload = data;
            this._syncStateAfterPayload(data);
            this.uiState?.loadShellMessages?.(true);
            this.state.lastWaSyncedAt = data?.synced_at_display || this._formatClockNow();
            const syncRes = data?.whatsapp_sync_result || {};
            const connCount = Number(syncRes.connected_lines ?? 0);
            if (!silentToast) {
                if (connCount > 0 || !syncRes.synced_live_lines) {
                    this.notification.add(this.ui.waSyncedToast, {type: "success"});
                } else {
                    this.notification.add(this.ui.waNoConnectedLineToast, {type: "warning"});
                }
            }
            return true;
        } catch (err) {
            if (!silentToast) {
                this.notification.add(err?.data?.message || err?.message || this.ui.syncFailed, {
                    type: "danger",
                });
            }
            return false;
        } finally {
            this.state.waSyncing = false;
        }
    }

    openPrinterModal(printer) {
        this.state.activePrinterModal = printer;
    }

    closePrinterModal() {
        this.state.activePrinterModal = null;
    }

    async openPrinterRecord(printerId) {
        if (!printerId) {
            return;
        }
        this.state.activePrinterModal = null;
        await this.actionService.doAction({
            type: "ir.actions.act_window",
            res_model: "alter3d.printer",
            res_id: printerId,
            views: [[false, "form"]],
            target: "current",
        });
    }

    getPrinterActiveFilamentLabel(prt) {
        const slots = (prt && prt.ams_slots) || [];
        const loaded = slots.find((s) => s.loaded && s.material);
        if (!loaded) {
            return "";
        }
        return loaded.color_name ? `${loaded.material} · ${loaded.color_name}` : loaded.material;
    }

    clampPct(val) {
        const n = Number(val || 0);
        return Math.max(0, Math.min(100, Number.isFinite(n) ? n : 0));
    }

    // ------------------------------------------------------------------
    // Print Queue & QC Modal (P5-07 Dual Checkboxes Preserved)
    // ------------------------------------------------------------------
    get printQueueRows() {
        return this.overviewPilot.print_queue || [];
    }

    openJobModal(job) {
        this.state.rbQcDimensionalOk = false;
        this.state.rbQcSurfaceOk = false;
        this.state.rbActiveJobModal = job;
    }

    closeJobModal() {
        this.state.rbQcDimensionalOk = false;
        this.state.rbQcSurfaceOk = false;
        this.state.rbActiveJobModal = null;
    }

    onRbQcDimensionalChange(ev) {
        this.state.rbQcDimensionalOk = Boolean(ev.target.checked);
    }

    onRbQcSurfaceChange(ev) {
        this.state.rbQcSurfaceOk = Boolean(ev.target.checked);
    }

    async openJobInOdoo(jobId) {
        if (!jobId) {
            return;
        }
        this.state.rbActiveJobModal = null;
        await this.actionService.doAction({
            type: "ir.actions.act_window",
            res_model: "alter3d.print.job",
            res_id: jobId,
            views: [[false, "form"]],
            target: "current",
        });
    }

    async onAcceptJobQc(job) {
        if (
            !job ||
            !job.id ||
            this.state.rbAcceptingQc ||
            !this.state.rbQcDimensionalOk ||
            !this.state.rbQcSurfaceOk
        ) {
            return;
        }
        this.state.rbAcceptingQc = true;
        try {
            const data = await this.orm.call("alter3d.user.dashboard", "rpc_accept_print_job_qc", [
                job.id,
                Boolean(this.state.rbQcDimensionalOk),
                Boolean(this.state.rbQcSurfaceOk),
            ]);
            this.state.payload = data;
            this._syncStateAfterPayload(data);
            const updatedQueue = (data.overview_pilot && data.overview_pilot.print_queue) || [];
            const refreshedJob = updatedQueue.find((row) => row.id === job.id);
            this.state.rbActiveJobModal = refreshedJob || {
                ...job,
                status: "done",
                label: this.ui.ready,
                progress: 1,
                eta: this.ui.ready,
                can_accept_qc: false,
            };
            this.notification.add(this.ui.qcAccepted, {type: "success"});
        } catch (err) {
            this.notification.add(err?.data?.message || err?.message || this.ui.qcNeedsAttempt, {
                type: "warning",
            });
        } finally {
            this.state.rbAcceptingQc = false;
        }
    }

    // ------------------------------------------------------------------
    // Workspace Bento Filtering (All | Workshop | Finance | Governance)
    // ------------------------------------------------------------------
    onBentoSectionSelect(item) {
        const val = typeof item === "string" ? item : item?.value;
        if (val) {
            this.state.bentoGroup = val;
        }
    }

    getFilteredBentoTiles(bentoData) {
        const tiles = (bentoData && bentoData.tiles) || [];
        const active = this.state.bentoGroup || "all";
        if (active === "all") {
            return tiles;
        }
        return tiles.filter((t) => t.group === active);
    }

    // ------------------------------------------------------------------
    // 3-State WhatsApp Controller (Minimized / Dashboard / Expanded Dialog)
    // ------------------------------------------------------------------
    get waData() {
        const waCard = (this.state.payload.visible_cards || []).find(
            (c) => c.widget_key === "ops_live_whatsapp_inbox"
        );
        return (waCard && waCard.metrics && waCard.metrics.whatsapp_data) || null;
    }

    get waThreads() {
        return (this.waData && this.waData.threads) || [];
    }

    get waFilteredThreads() {
        const q = (this.state.waSearchQuery || "").trim().toLowerCase();
        if (!q) {
            return this.waThreads;
        }
        return this.waThreads.filter((th) =>
            `${th.person || ""} ${th.preview || ""} ${th.phone_display || ""} ${th.phone_masked || ""}`
                .toLowerCase()
                .includes(q)
        );
    }

    get waActiveThread() {
        const threads = this.waThreads;
        if (!threads.length) {
            return null;
        }
        return (
            threads.find((t) => String(t.id) === String(this.state.waActiveThreadId)) || threads[0]
        );
    }

    getThreadUnread(thread) {
        if (!thread) {
            return 0;
        }
        if (this.state.waReadThreads[String(thread.id)]) {
            return 0;
        }
        return Number(thread.unread_count || 0);
    }

    get waTotalUnreadCount() {
        return this.waThreads.reduce((acc, th) => acc + this.getThreadUnread(th), 0);
    }

    _getThreadDraftObj(threadId) {
        const key = String(threadId || "");
        const existing = this.state.waDraftsByThread[key];
        if (existing) {
            return existing;
        }
        const waData = this.waData || {};
        const defaultSession = waData.sessions && waData.sessions.length ? String(waData.sessions[0].id) : "";
        const quotes = this.getWaThreadQuotations(this.waActiveThread);
        const defaultQuote = quotes.length ? String(quotes[0].id) : "";
        return {
            text: "",
            family: "order_ready",
            quoteId: defaultQuote,
            sessionId: defaultSession,
        };
    }

    get activeWaDraft() {
        const th = this.waActiveThread;
        return this._getThreadDraftObj(th ? th.id : "__default__");
    }

    _hydratePersistedWaStore() {
        const uiSt = this.uiState?.state;
        const serviceDrafts = (uiSt && uiSt.waDraftsByThread) || {};
        const serviceScrolls = (uiSt && uiSt.waScrollByThread) || {};
        const serviceActive = (uiSt && uiSt.waActiveThreadKey) || "";

        const mergeDraftTexts = (baseObj) => {
            const merged = {...(baseObj || {})};
            for (const [k, txt] of Object.entries(serviceDrafts)) {
                if (!merged[k]) {
                    merged[k] = {text: String(txt || ""), family: "order_ready", quoteId: "", sessionId: ""};
                } else if (typeof txt === "string" && txt && !merged[k].text) {
                    merged[k] = {...merged[k], text: txt};
                }
            }
            return merged;
        };

        const fromService = uiSt && uiSt._waControllerStore;
        if (fromService && typeof fromService === "object") {
            return {
                activeThreadId: fromService.activeThreadId || serviceActive || "",
                draftsByThread: mergeDraftTexts(fromService.draftsByThread),
                readThreads: {...(fromService.readThreads || {})},
                scrollByThread: {...(fromService.scrollByThread || {}), ...serviceScrolls},
                preExpandMode: fromService.preExpandMode || "dashboard",
            };
        }
        try {
            const raw = window.sessionStorage.getItem("alter3d_wa_controller_v1");
            if (raw) {
                const parsed = JSON.parse(raw);
                if (parsed && typeof parsed === "object") {
                    const hydrated = {
                        activeThreadId: String(parsed.activeThreadId || serviceActive || ""),
                        draftsByThread: mergeDraftTexts(
                            parsed.draftsByThread && typeof parsed.draftsByThread === "object"
                                ? parsed.draftsByThread
                                : {}
                        ),
                        readThreads:
                            parsed.readThreads && typeof parsed.readThreads === "object"
                                ? parsed.readThreads
                                : {},
                        scrollByThread: {
                            ...(parsed.scrollByThread && typeof parsed.scrollByThread === "object"
                                ? parsed.scrollByThread
                                : {}),
                            ...serviceScrolls,
                        },
                        preExpandMode: parsed.preExpandMode === "minimized" ? "minimized" : "dashboard",
                    };
                    if (uiSt) {
                        uiSt._waControllerStore = hydrated;
                    }
                    return hydrated;
                }
            }
        } catch {
            // Ignore storage access / JSON errors
        }
        return {
            activeThreadId: serviceActive || "",
            draftsByThread: mergeDraftTexts({}),
            readThreads: {},
            scrollByThread: {...serviceScrolls},
            preExpandMode: "dashboard",
        };
    }

    _persistWaStore() {
        const snapshot = {
            activeThreadId: String(this.state?.waActiveThreadId || ""),
            draftsByThread: {...(this.state?.waDraftsByThread || {})},
            readThreads: {...(this.state?.waReadThreads || {})},
            scrollByThread: {...(this._waScrollByThread || {})},
            preExpandMode: this._waPreExpandMode === "minimized" ? "minimized" : "dashboard",
        };
        if (this.uiState?.state) {
            this.uiState.state._waControllerStore = snapshot;
        }
        if (snapshot.activeThreadId) {
            this.uiState?.setWaActiveThread?.(snapshot.activeThreadId);
        }
        try {
            window.sessionStorage.setItem("alter3d_wa_controller_v1", JSON.stringify(snapshot));
        } catch {
            // Ignore storage quota / privacy mode errors
        }
    }

    _captureCurrentWaFeedScroll() {
        const feed = this.waFeedRef.el;
        const th = this.waActiveThread;
        if (feed && th) {
            const tid = String(th.id);
            this._waScrollByThread[tid] = feed.scrollTop;
            this.uiState?.setWaScroll?.(tid, feed.scrollTop);
        }
    }

    _restoreWaFeedScroll(threadId = null) {
        const tid = String(threadId || (this.waActiveThread && this.waActiveThread.id) || "");
        if (!tid) {
            return;
        }
        const savedLocal = this._waScrollByThread[tid];
        const savedSvc = this.uiState?.getWaScroll?.(tid);
        const saved = typeof savedLocal === "number" ? savedLocal : savedSvc > 0 ? savedSvc : null;
        window.requestAnimationFrame(() => {
            const feed = this.waFeedRef.el;
            if (!feed) {
                return;
            }
            if (typeof saved === "number") {
                feed.scrollTop = saved;
            } else {
                feed.scrollTop = feed.scrollHeight;
            }
        });
    }

    onWaFeedScroll(ev) {
        const th = this.waActiveThread;
        if (th && ev?.target) {
            const tid = String(th.id);
            this._waScrollByThread[tid] = ev.target.scrollTop;
            this.uiState?.setWaScroll?.(tid, ev.target.scrollTop);
            this._persistWaStore();
        }
    }

    _patchActiveWaDraft(patch) {
        const th = this.waActiveThread;
        const key = String(th ? th.id : "__default__");
        const cur = this._getThreadDraftObj(key);
        const nextDraft = {...cur, ...patch};
        this.state.waDraftsByThread = {
            ...this.state.waDraftsByThread,
            [key]: nextDraft,
        };
        if (Object.prototype.hasOwnProperty.call(patch, "text")) {
            this.uiState?.setWaDraft?.(key, nextDraft.text || "");
        }
        this._persistWaStore();
    }

    isThreadUnlinked(thread) {
        if (!thread) {
            return false;
        }
        if (thread.is_linked === false) {
            return true;
        }
        return !thread.partner_id && thread.is_linked !== true;
    }

    getWaSessionStatusLabel(sess) {
        const st = String(sess?.state || "disconnected");
        if (st === "connected") {
            return this.ui.connected;
        }
        if (st === "qr_pending" || st === "connecting") {
            return this.ui.connecting;
        }
        return this.ui.waDisconnected;
    }

    getWaSessionToneClass(sess) {
        const st = String(sess?.state || "disconnected");
        if (st === "connected") {
            return "o_wa_session_pill is_green";
        }
        if (st === "qr_pending" || st === "connecting") {
            return "o_wa_session_pill is_amber";
        }
        return "o_wa_session_pill is_danger";
    }

    getWaThreadQuotations(thread) {
        if (!thread || this.isThreadUnlinked(thread) || !thread.partner_id) {
            return [];
        }
        const quotes = (this.waData && this.waData.quotations) || [];
        const pid = Number(thread.partner_id);
        const matched = quotes.filter((q) => Number(q.partner_id) === pid);
        return matched.length ? matched : quotes;
    }

    _syncWaDialogElement() {
        const dlg = this.waDialogRef.el;
        if (!dlg) {
            return;
        }
        const shouldOpen = this.state.waDisplayMode === "expanded";
        if (shouldOpen && !dlg.open) {
            try {
                dlg.showModal();
            } catch {
                // Fallback if dialog already shown
            }
            this._restoreWaFeedScroll();
        } else if (!shouldOpen && dlg.open) {
            try {
                dlg.close();
            } catch {
                // Ignore
            }
        }
    }

    _getScrollContainer() {
        return (
            this.rootRef.el ||
            this.rootRef.el?.closest?.(".o_action_manager") ||
            document.querySelector(".o_action_manager") ||
            document.documentElement
        );
    }

    _applyWaDisplayMode(nextMode, triggerEl = null, notifyService = true) {
        const prev = this.state.waDisplayMode;
        const mode = nextMode === "expanded" || nextMode === "minimized" ? nextMode : "dashboard";

        if (mode === "expanded" && prev !== "expanded") {
            this._waPreExpandMode = prev === "minimized" ? "minimized" : "dashboard";
            const scroller = this._getScrollContainer();
            this._waSavedScrollTop = scroller ? scroller.scrollTop : window.scrollY || 0;
            if (triggerEl instanceof HTMLElement) {
                this._waTriggerEl = triggerEl;
            }
        } else if (prev === "expanded" && mode !== "expanded") {
            this._captureCurrentWaFeedScroll();
        }

        this.state.waDisplayMode = mode;
        this._persistWaStore();
        if (notifyService) {
            this.uiState?.setWaDisplayMode?.(mode);
        }

        if (mode === "expanded") {
            this._restoreWaFeedScroll();
        } else if (prev === "expanded" && mode !== "expanded") {
            window.requestAnimationFrame(() => {
                const scroller = this._getScrollContainer();
                if (scroller && typeof scroller.scrollTop === "number") {
                    scroller.scrollTop = this._waSavedScrollTop;
                }
                if (this._waTriggerEl && document.contains(this._waTriggerEl)) {
                    this._waTriggerEl.focus();
                }
            });
        }
    }

    setWaDisplayMode(nextMode, ev = null) {
        this._applyWaDisplayMode(nextMode, ev?.currentTarget || null, true);
    }

    onWaDialogCancel(ev) {
        ev.preventDefault();
        this.setWaDisplayMode("dashboard");
    }

    onWaDialogBackdropClick(ev) {
        if (ev.target === ev.currentTarget) {
            this.setWaDisplayMode("dashboard");
        }
    }

    onSelectWaThread(thread, openExpanded = false, ev = null) {
        if (!thread) {
            return;
        }
        this._captureCurrentWaFeedScroll();
        const key = String(thread.id);
        this.state.waActiveThreadId = key;
        this.state.waSelectedCustomerId = thread.partner_id ? String(thread.partner_id) : "";
        this.state.waReadThreads = {...this.state.waReadThreads, [key]: true};
        this.state.waMobilePane = "thread";
        this._persistWaStore();
        this.uiState?.setWaUnreadCount?.(this.waTotalUnreadCount);
        this._markWaThreadReadOnServer(key);
        if (openExpanded) {
            this.setWaDisplayMode("expanded", ev);
        } else {
            this._restoreWaFeedScroll(key);
        }
    }

    onWaMobileBack() {
        this._captureCurrentWaFeedScroll();
        this._persistWaStore();
        this.state.waMobilePane = "list";
    }

    onWaSearchInput(ev) {
        this.state.waSearchQuery = ev?.target?.value || "";
    }

    onWaDraftTextInput(ev) {
        this._patchActiveWaDraft({text: ev?.target?.value || ""});
    }

    onWaDraftFamilyChange(ev) {
        this._patchActiveWaDraft({family: ev?.target?.value || "order_ready"});
    }

    onWaDraftQuoteChange(ev) {
        this._patchActiveWaDraft({quoteId: ev?.target?.value || ""});
    }

    onWaDraftSessionChange(ev) {
        this._patchActiveWaDraft({sessionId: ev?.target?.value || ""});
    }

    onWaSelectCustomerChange(ev) {
        const cid = String(ev?.target?.value || "");
        this.state.waSelectedCustomerId = cid;
        if (!cid) {
            return;
        }
        const matched = this.waThreads.find((t) => t.partner_id && String(t.partner_id) === cid);
        if (matched) {
            this.onSelectWaThread(matched, false);
        }
    }

    onWaVoiceTranscript(text) {
        const clean = String(text || "").trim();
        if (!clean) {
            return;
        }
        const cur = (this.activeWaDraft.text || "").trim();
        this._patchActiveWaDraft({text: cur ? `${cur} ${clean}` : clean});
    }

    onWaVoiceStop({durationMs, transcript} = {}) {
        const clean = String(transcript || "").trim();
        if (clean) {
            return;
        }
        const sec = Math.max(1, Math.round(Number(durationMs || 0) / 1000));
        const tag = this.isFrench ? `[Note vocale ${sec}s]` : `[Voice note ${sec}s]`;
        const cur = (this.activeWaDraft.text || "").trim();
        this._patchActiveWaDraft({text: cur ? `${cur} ${tag}` : tag});
    }

    onAiVoiceTranscript(text) {
        const clean = String(text || "").trim();
        if (clean) {
            this.state.aiPromptInput = clean;
        }
    }

    onAiVoiceStop({durationMs, transcript} = {}) {
        const clean = String(transcript || "").trim();
        if (clean) {
            this.state.aiPromptInput = clean;
            return;
        }
        const sec = Math.max(1, Math.round(Number(durationMs || 0) / 1000));
        if (!this.state.aiPromptInput.trim()) {
            this.state.aiPromptInput = this.isFrench
                ? `Note vocale atelier (${sec}s)`
                : `Workshop voice note (${sec}s)`;
        }
    }

    // ------------------------------------------------------------------
    // Voice Memo Card (ops_voice_quick_note) & Quick Actions (ops_live_pulse_radar) & Queue Swipe
    // ------------------------------------------------------------------
    getVoiceMemoItems(voiceData) {
        const local = (this.state.localVoiceMemos || []).map((m) => ({...m, isLocal: true}));
        const remote = ((voiceData && voiceData.notes) || []).map((n) => ({
            id: `srv_${n.id}`,
            text: n.text || "",
            time: n.time || "",
            reply: n.reply || "",
            isLocal: false,
        }));
        return [...local, ...remote].slice(0, 8);
    }

    onVoiceMemoTranscript(text) {
        const clean = String(text || "").trim();
        if (!clean) {
            return;
        }
        const list = [...(this.state.localVoiceMemos || [])];
        if (list.length && list[0].id === "live_draft") {
            list[0] = {...list[0], text: clean};
        } else {
            list.unshift({id: "live_draft", text: clean, time: this._formatClockNow(), sent: false});
        }
        this.state.localVoiceMemos = list;
    }

    onVoiceMemoStop({durationMs, transcript} = {}) {
        const clean = String(transcript || "").trim();
        const sec = Math.max(1, Math.round(Number(durationMs || 0) / 1000));
        const finalText =
            clean ||
            (this.isFrench
                ? `Mémo vocal atelier (${sec}s) — vérifier les commandes`
                : `Workshop voice memo (${sec}s) — check active orders`);
        const list = (this.state.localVoiceMemos || []).filter((m) => m.id !== "live_draft");
        list.unshift({
            id: `vm_${Date.now()}`,
            text: finalText,
            time: this._formatClockNow(),
            sent: false,
        });
        this.state.localVoiceMemos = list.slice(0, 6);
    }

    get strandsOrbColors() {
        return STRANDS_ORB_COLORS;
    }

    getWelcomeOrbColors(wItem) {
        const cfg = this.getWidgetComponentConfig(wItem);
        return Array.isArray(cfg.orb_colors) && cfg.orb_colors.length >= 4 ? cfg.orb_colors : STRANDS_ORB_COLORS;
    }

    getPrinterWakeRestHeight(wItem) {
        const cfg = this.getWidgetComponentConfig(wItem);
        return Math.max(8, Math.min(40, Math.round(18 * Number(cfg.media_scale || 1))));
    }

    getPrinterWakePeakHeight(wItem) {
        const cfg = this.getWidgetComponentConfig(wItem);
        return Math.max(18, Math.min(96, Math.round(48 * Number(cfg.media_scale || 1))));
    }

    get spiritualModeOptions() {
        return [
            {key: "full_ayah", label: this.ui.spiritualModeAyah},
            {key: "full_dhikr", label: this.ui.spiritualModeDhikr},
            {key: "random_single", label: this.ui.spiritualModeRandom},
        ];
    }

    get spiritualIntervalOptions() {
        return SPIRITUAL_INTERVALS;
    }

    get activeSpiritualMode() {
        const raw = this.state.editLayout
            ? this.state.draftSpiritualMode
            : this.state.spiritualDisplayMode;
        return SPIRITUAL_MODES.includes(raw) ? raw : "full_ayah";
    }

    get activeSpiritualIntervalMin() {
        const raw = Number(
            this.state.editLayout
                ? this.state.draftSpiritualIntervalMin
                : this.state.spiritualIntervalMin
        );
        return SPIRITUAL_INTERVALS.includes(raw) ? raw : 5;
    }

    get activeAyah() {
        return QURAN_AYAT[this.state.ayahIdx % QURAN_AYAT.length] || QURAN_AYAT[0];
    }

    get activeDhikr() {
        return ADHKAR_LIST[this.state.dhikrIdx % ADHKAR_LIST.length] || ADHKAR_LIST[0];
    }

    get activeSpiritualItem() {
        const mode = this.activeSpiritualMode;
        if (mode === "full_dhikr") {
            return {kind: "dhikr", ...this.activeDhikr};
        }
        if (mode === "random_single") {
            const total = QURAN_AYAT.length + ADHKAR_LIST.length;
            const idx = ((Number(this.state.randomPoolIdx || 0) % total) + total) % total;
            if (idx < QURAN_AYAT.length) {
                return {kind: "ayah", ...QURAN_AYAT[idx]};
            }
            return {kind: "dhikr", ...ADHKAR_LIST[idx - QURAN_AYAT.length]};
        }
        return {kind: "ayah", ...this.activeAyah};
    }

    onDraftSpiritualModeChange(ev) {
        const val = String(ev?.target?.value || "full_ayah");
        if (SPIRITUAL_MODES.includes(val)) {
            this.state.draftSpiritualMode = val;
            this._spiritualSecCounter = 0;
        }
    }

    onDraftSpiritualIntervalChange(ev) {
        const val = Number(ev?.target?.value || 5);
        if (SPIRITUAL_INTERVALS.includes(val)) {
            this.state.draftSpiritualIntervalMin = val;
            this._spiritualSecCounter = 0;
        }
    }

    get focusedWidget() {
        if (!this.state.focusedWidgetId) {
            return null;
        }
        return (this.activeLayoutWidgets || []).find((w) => Number(w.id) === Number(this.state.focusedWidgetId)) || null;
    }

    openWidgetFocus(wItem, ev = null) {
        if (ev) {
            ev.stopPropagation();
        }
        if (wItem && wItem.id) {
            this.state.focusedWidgetId = wItem.id;
        }
    }

    closeWidgetFocus() {
        this.state.focusedWidgetId = null;
    }

    async onResetWidgetAutoHeight(wItem, ev = null) {
        if (ev) {
            ev.stopPropagation();
        }
        if (!wItem) {
            return;
        }
        if (this.state.editLayout && Array.isArray(this.state.draftWidgets)) {
            this._patchDraftWidget(wItem.id, {height_mode: "auto", custom_height_px: 0});
            return;
        }
        const dashId = this.state.payload.dashboard_id;
        if (!dashId) {
            return;
        }
        try {
            const data = await this.orm.call("alter3d.user.dashboard", "action_resize_widget", [[dashId], wItem.id], {
                height_mode: "auto",
                custom_height_px: 0,
            });
            this.state.payload = data;
            this._syncStateAfterPayload(data);
        } catch {
            this.notification.add(this.ui.layoutSaveError, {type: "danger"});
        }
    }

    onVoiceRecipientChange(ev) {
        this.state.voiceRecipient = String(ev?.target?.value || "general");
    }

    onVoiceDraftInput(ev) {
        this.state.voiceDraftText = ev?.target?.value || "";
    }

    onPickVoicePreset(preset) {
        if (preset?.text) {
            this.state.voiceDraftText = preset.text;
        }
    }

    async onSendTeamMemo() {
        const txt = (this.state.voiceDraftText || "").trim();
        if (!txt || this.state.sendingTeamMemo) {
            return;
        }
        const recip = this.state.voiceRecipient || "general";
        if (recip === "assistant") {
            await this.onSendVoiceMemoToAssistant({id: `draft_${Date.now()}`, text: txt});
            this.state.voiceDraftText = "";
            return;
        }
        this.state.sendingTeamMemo = true;
        try {
            const res = await this.orm.call("alter3d.user.dashboard", "rpc_send_team_voice_memo", [
                recip,
                "",
                txt,
                0,
            ]);
            this.state.localVoiceMemos = [
                {id: `team_${Date.now()}`, text: `${res?.delivered_to || recip}: ${txt}`, time: this._formatClockNow(), sent: true},
                ...(this.state.localVoiceMemos || []),
            ].slice(0, 6);
            this.state.voiceDraftText = "";
            this.notification.add(
                this.isFrench ? `Consigne envoyée à ${res?.delivered_to || "l'équipe"}.` : `Instruction sent to ${res?.delivered_to || "team"}.`,
                {type: "success"}
            );
        } catch (err) {
            this.notification.add(err?.data?.message || err?.message || this.ui.layoutSaveError, {type: "danger"});
        } finally {
            this.state.sendingTeamMemo = false;
        }
    }

    async openWhatsappFullApp() {
        await this.openActionXmlId("alter3d_workspace_ui.action_alter3d_whatsapp_web_client");
    }

    async onSendVoiceMemoToAssistant(memo) {
        const prompt = String(memo?.text || "").trim();
        if (!prompt || this.state.voiceMemoSendingId) {
            return;
        }
        this.state.voiceMemoSendingId = memo.id;
        try {
            const data = await this.orm.call("alter3d.user.dashboard", "rpc_ask_dashboard_ai", [prompt]);
            this.state.payload = data;
            this._syncStateAfterPayload(data);
            this.state.localVoiceMemos = (this.state.localVoiceMemos || []).map((m) =>
                m.id === memo.id ? {...m, sent: true} : m
            );
            this.notification.add(
                this.isFrench ? "Mémo envoyé à l'assistant." : "Memo sent to Assistant.",
                {type: "success"}
            );
        } catch (err) {
            this.notification.add(err?.data?.message || err?.message || this.ui.layoutSaveError, {
                type: "danger",
            });
        } finally {
            this.state.voiceMemoSendingId = null;
        }
    }

    getPulseSwipeActions(row) {
        const readyLabel = row?.action_type === "whatsapp_unread" ? (this.isFrench ? "Lu" : "Read") : this.ui.ready;
        return [
            {key: "open", label: this.ui.open, icon: "fa-external-link", tone: "primary"},
            {key: "ready", label: readyLabel, icon: "fa-check", tone: "neutral"},
        ];
    }

    async onPulseRowAction(action, row) {
        if (!row) {
            return;
        }
        const key = action?.key || "open";
        if (key === "ready" && row.action_type === "whatsapp_unread" && row.id) {
            await this._markWaThreadReadOnServer(row.id);
            await this.refreshWorkspace(false);
            return;
        }
        if (key === "ready" && row.action_type === "print_job" && row.res_id) {
            const qjob = this.printQueueRows.find((j) => Number(j.id) === Number(row.res_id));
            if (qjob) {
                this.openJobModal(qjob);
                return;
            }
        }
        await this.onPulseRowClick(row);
    }

    async onPulseRowClick(row) {
        if (!row) {
            return;
        }
        if (row.action_type === "print_job" && row.res_id) {
            await this.openJobInOdoo(Number(row.res_id));
            return;
        }
        if (row.action_type === "whatsapp_unread" && row.id) {
            const matched = this.waThreads.find((t) => String(t.id) === String(row.id));
            if (matched) {
                this.onSelectWaThread(matched, true);
                return;
            }
        }
        if (row.action_xmlid) {
            await this.openActionXmlId(row.action_xmlid);
        }
    }

    async onPulseFuseAction(pulseData) {
        const doFleet = Boolean(pulseData?.can_sync_fleet && this.canSyncFleet);
        const doWa = Boolean(this.state.payload?.can_view_whatsapp);
        if (!doFleet && !doWa) {
            await this.refreshWorkspace(true);
            return;
        }
        const results = await Promise.allSettled([
            doFleet ? this.onSyncFleet(false, {silentToast: true}) : Promise.resolve(false),
            doWa ? this.onSyncDashboardWhatsapp({silentToast: true}) : Promise.resolve(false),
        ]);
        const fleetOk = results[0].status === "fulfilled" && results[0].value === true;
        const waOk = results[1].status === "fulfilled" && results[1].value === true;
        if (doFleet && doWa) {
            if (fleetOk && waOk) {
                this.notification.add(this.ui.allSyncedToast, {type: "success"});
            } else if (fleetOk && !waOk) {
                this.notification.add(this.ui.fleetOkWaFailedToast, {type: "warning"});
            } else if (!fleetOk && waOk) {
                this.notification.add(this.ui.waOkFleetFailedToast, {type: "warning"});
            } else {
                this.notification.add(this.ui.syncFailed, {type: "danger"});
            }
        } else if (doFleet) {
            this.notification.add(
                fleetOk ? this.ui.fleetUpdated : this.ui.syncFailed,
                {type: fleetOk ? "success" : "danger"}
            );
        } else if (doWa) {
            this.notification.add(
                waOk ? this.ui.waSyncedToast : this.ui.syncFailed,
                {type: waOk ? "success" : "danger"}
            );
        }
    }

    getQueueSwipeActions() {
        return [
            {key: "open", label: this.ui.open, icon: "fa-eye", tone: "primary"},
            {key: "workshop", label: this.ui.workshop, icon: "fa-wrench", tone: "neutral"},
        ];
    }

    async onQueueRowAction(action, job) {
        if (!job) {
            return;
        }
        if (action?.key === "workshop") {
            await this.openActionXmlId("alter3d_print_engine.action_alter3d_print_job");
            return;
        }
        this.openJobModal(job);
    }

    onQueueRowClick(job) {
        if (job) {
            this.openJobModal(job);
        }
    }

    onWaPrepareDispatchUpdate() {
        this._patchActiveWaDraft({
            family: "order_ready",
            text: this.isFrench
                ? "Commande prête au retrait / expédition."
                : "Order ready for pickup / dispatch.",
        });
    }

    async onSendWaQuotePdf() {
        const th = this.waActiveThread;
        if (!th || this.isThreadUnlinked(th)) {
            this.notification.add(this.ui.waLinkNotice, {type: "warning"});
            return;
        }
        const draft = this.activeWaDraft;
        const quotes = this.getWaThreadQuotations(th);
        const quoteId = Number(draft.quoteId || (quotes[0] && quotes[0].id) || 0);
        if (!quoteId) {
            this.notification.add(this.ui.waSelectQuote, {type: "warning"});
            return;
        }
        this.state.waSendingDevis = true;
        try {
            const sessionId = draft.sessionId ? Number(draft.sessionId) : false;
            const data = await this.orm.call(
                "alter3d.user.dashboard",
                "rpc_send_devis_whatsapp_dashboard",
                [quoteId, sessionId]
            );
            this.state.payload = data;
            this._syncStateAfterPayload(data);
            this.notification.add(this.ui.waDevisSentToast, {type: "success"});
        } catch (err) {
            this.notification.add(err?.data?.message || err?.message || this.ui.layoutSaveError, {
                type: "danger",
            });
        } finally {
            this.state.waSendingDevis = false;
        }
    }

    async onSendWaMessage() {
        const th = this.waActiveThread;
        if (th && this.isThreadUnlinked(th)) {
            this.notification.add(this.ui.waLinkNotice, {type: "warning"});
            return;
        }
        const draft = this.activeWaDraft;
        const fallbackPartnerId =
            !th && this.waData && this.waData.customers && this.waData.customers.length
                ? this.waData.customers[0].id
                : 0;
        const partnerId = Number(
            (th && th.partner_id) || this.state.waSelectedCustomerId || fallbackPartnerId || 0
        );
        if (!partnerId) {
            this.notification.add(this.ui.waSelectCustomer, {type: "warning"});
            return;
        }
        this.state.waSending = true;
        try {
            const sessionId = draft.sessionId ? Number(draft.sessionId) : false;
            const data = await this.orm.call(
                "alter3d.user.dashboard",
                "rpc_send_dashboard_whatsapp",
                [partnerId, draft.family || "order_ready", draft.text || "", sessionId]
            );
            this.state.payload = data;
            this._patchActiveWaDraft({text: ""});
            this._syncStateAfterPayload(data);
            this.notification.add(this.ui.waSentToast, {type: "success"});
        } catch (err) {
            this.notification.add(err?.data?.message || err?.message || this.ui.layoutSaveError, {
                type: "danger",
            });
        } finally {
            this.state.waSending = false;
        }
    }

    openWaLightbox(wm, ev = null) {
        if (ev) {
            ev.stopPropagation();
        }
        if (wm && wm.media_url) {
            this.state.waLightboxMedia = wm;
        }
    }

    closeWaLightbox(ev = null) {
        if (ev) {
            ev.stopPropagation();
        }
        this.state.waLightboxMedia = null;
    }

    async onApproveWaOutbound(msgId, ev = null) {
        if (ev) {
            ev.stopPropagation();
        }
        const mid = Number(msgId || 0);
        if (!mid || this.state.waApprovingId) {
            return;
        }
        this.state.waApprovingId = mid;
        try {
            const data = await this.orm.call("alter3d.user.dashboard", "rpc_approve_wa_outbound", [mid]);
            this.state.payload = data;
            this._syncStateAfterPayload(data);
            this.notification.add(
                this.isFrench ? "Document PDF approuvé et envoyé sur WhatsApp." : "PDF approved and dispatched on WhatsApp.",
                {type: "success"}
            );
        } catch (err) {
            this.notification.add(err?.data?.message || err?.message || this.ui.layoutSaveError, {type: "danger"});
        } finally {
            this.state.waApprovingId = 0;
        }
    }

    async onCancelWaOutbound(msgId, ev = null) {
        if (ev) {
            ev.stopPropagation();
        }
        const mid = Number(msgId || 0);
        if (!mid || this.state.waApprovingId) {
            return;
        }
        this.state.waApprovingId = mid;
        try {
            const data = await this.orm.call("alter3d.user.dashboard", "rpc_cancel_wa_outbound", [mid]);
            this.state.payload = data;
            this._syncStateAfterPayload(data);
            this.notification.add(
                this.isFrench ? "Envoi PDF WhatsApp annulé." : "Outbound WhatsApp PDF cancelled.",
                {type: "info"}
            );
        } catch (err) {
            this.notification.add(err?.data?.message || err?.message || this.ui.layoutSaveError, {type: "danger"});
        } finally {
            this.state.waApprovingId = 0;
        }
    }

    // ------------------------------------------------------------------
    // 3-Role ERP Assistant (Owner / Partner / AI + AnimatedContent Rise)
    // ------------------------------------------------------------------
    getVisibleAiMessages(aiData) {
        const all = (aiData && aiData.messages) || [];
        const slice = this.state.aiShowHistory ? all : all.slice(-4);
        return slice.map((m, idx) => ({
            ...m,
            animDelay: Math.min(idx, 5) * 0.08,
        }));
    }

    toggleAiHistory() {
        this.state.aiShowHistory = !this.state.aiShowHistory;
    }

    toggleAiSuggestions() {
        this.state.aiShowSuggestions = !this.state.aiShowSuggestions;
    }

    toggleAiHelp() {
        this.state.aiShowHelp = !this.state.aiShowHelp;
    }

    async openAiProviderSettings() {
        await this.openActionXmlId("alter3d_ai_copilot.action_alter3d_ai_providers");
    }

    async onSpeakAiMessage(msg) {
        if (!msg?.turn_id || this.state.aiSpeakingId) {
            return;
        }
        this.state.aiSpeakingId = msg.turn_id;
        try {
            const res = await this.orm.call("alter3d.user.dashboard", "rpc_synthesize_ai_reply_voice", [
                msg.turn_id,
            ]);
            if (res?.mode === "elevenlabs_audio" && res.audio_b64) {
                const audio = new Audio(`data:${res.mime_type || "audio/ogg"};base64,${res.audio_b64}`);
                await new Promise((resolve) => {
                    audio.onended = resolve;
                    audio.onerror = resolve;
                    audio.play().catch(resolve);
                });
            } else if (typeof window !== "undefined" && "speechSynthesis" in window) {
                window.speechSynthesis.cancel();
                const utt = new SpeechSynthesisUtterance(res?.text || msg.text || "");
                utt.lang = res?.lang || (this.isFrench ? "fr-FR" : "en-US");
                await new Promise((resolve) => {
                    utt.onend = resolve;
                    utt.onerror = resolve;
                    window.speechSynthesis.speak(utt);
                    setTimeout(resolve, 8000);
                });
            }
        } catch (err) {
            this.notification.add(err?.data?.message || err?.message || _t("Audio playback unavailable."), {
                type: "warning",
            });
        } finally {
            this.state.aiSpeakingId = null;
        }
    }

    onAiInput(ev) {
        this.state.aiPromptInput = ev?.target?.value || "";
    }

    onSelectAiSuggestion(promptText) {
        this.state.aiPromptInput = promptText;
        this.state.aiShowSuggestions = false;
    }

    async onAskAi() {
        const prompt = (this.state.aiPromptInput || "").trim();
        if (!prompt || this.state.aiSubmitting) {
            return;
        }
        this.state.aiSubmitting = true;
        try {
            const data = await this.orm.call("alter3d.user.dashboard", "rpc_ask_dashboard_ai", [prompt]);
            this.state.payload = data;
            this.state.aiPromptInput = "";
            this._syncStateAfterPayload(data);
            setTimeout(() => {
                const feed = this.rootRef?.el?.querySelector('[data-testid="ai-chat-feed"]');
                if (feed) {
                    feed.scrollTop = feed.scrollHeight;
                }
            }, 80);
            if (data.ai_result && data.ai_result.status === "proposal_created") {
                this.notification.add(
                    _t("Draft proposal created awaiting your validation."),
                    {type: "warning"}
                );
            }
        } catch (err) {
            this.notification.add(err?.data?.message || err?.message || _t("Assistant request failed."), {
                type: "danger",
            });
        } finally {
            this.state.aiSubmitting = false;
        }
    }

    async onDecideProposal(proposalId, decision) {
        this.state.aiDecidingId = proposalId;
        try {
            const data = await this.orm.call("alter3d.user.dashboard", "rpc_decide_ai_proposal", [
                proposalId,
                decision,
            ]);
            this.state.payload = data;
            this._syncStateAfterPayload(data);
            this.notification.add(
                decision === "approve"
                    ? _t("Draft proposal approved and executed.")
                    : _t("Draft proposal rejected."),
                {type: decision === "approve" ? "success" : "info"}
            );
        } catch (err) {
            this.notification.add(err?.data?.message || err?.message || _t("Could not decide proposal."), {
                type: "danger",
            });
        } finally {
            this.state.aiDecidingId = null;
        }
    }

    // ------------------------------------------------------------------
    // MagicBento Engine, Replay Effects & Non-Bento Panel Spotlight
    // ------------------------------------------------------------------
    _getMagicBentoOptions() {
        const tone = this.surfaceTone;
        return {
            manageGrid: false,
            theme: tone,
            glowColor: tone === "light" ? "#23467d" : "#b5cdff",
            radius: 32,
            glowAlpha: 0.85,
            spotAlpha: 0.11,
            spotlightRadius: 300,
            enableBorderGlow: true,
            enableSpotlight: true,
            enableTilt: false,
            enableMagnetism: false,
            clickEffect: false,
            intro: true,
            disableAnimations: this.isReducedMotion,
        };
    }

    _syncMagicBentoInstances() {
        const opts = this._getMagicBentoOptions();
        const optsChanged =
            opts.theme !== this._lastBentoTheme || opts.disableAnimations !== this._lastBentoReduced;
        this._lastBentoTheme = opts.theme;
        this._lastBentoReduced = opts.disableAnimations;

        const upperEl = this.upperBentoRef.el || null;
        if (upperEl !== this._upperBentoEl) {
            this._upperBento?.destroy();
            this._upperBento = upperEl ? attachMagicBento(upperEl, opts) : null;
            this._upperBentoEl = upperEl;
        } else if (this._upperBento) {
            if (optsChanged) {
                this._upperBento.updateOptions(opts);
            }
            this._upperBento.sync();
        }

        const lowerEl = this.lowerBentoRef.el || null;
        if (lowerEl !== this._lowerBentoEl) {
            this._lowerBento?.destroy();
            this._lowerBento = lowerEl ? attachMagicBento(lowerEl, opts) : null;
            this._lowerBentoEl = lowerEl;
        } else if (this._lowerBento) {
            if (optsChanged) {
                this._lowerBento.updateOptions(opts);
            }
            this._lowerBento.sync();
        }
    }

    _destroyMagicBentoInstances() {
        this._upperBento?.destroy();
        this._upperBento = null;
        this._upperBentoEl = null;
        this._lowerBento?.destroy();
        this._lowerBento = null;
        this._lowerBentoEl = null;
    }

    onReplayEffects() {
        this._pendingBentoReplay = true;
        this.state.replayKey += 1;
    }

    onPanelPointerMove(ev) {
        if (ev.pointerType !== "mouse" || this.isReducedMotion) {
            return;
        }
        const el = ev.currentTarget;
        if (!el) {
            return;
        }
        const box = el.getBoundingClientRect();
        el.style.setProperty("--spot-x", `${(ev.clientX - box.left).toFixed(1)}px`);
        el.style.setProperty("--spot-y", `${(ev.clientY - box.top).toFixed(1)}px`);
    }

    onPanelPointerLeave(ev) {
        const el = ev.currentTarget;
        if (!el) {
            return;
        }
        el.style.removeProperty("--spot-x");
        el.style.removeProperty("--spot-y");
    }

    // ------------------------------------------------------------------
    // Navigation, Actions & Overlays
    // ------------------------------------------------------------------
    _closeTopOverlay() {
        if (this.state.waLightboxMedia) {
            this.closeWaLightbox();
        } else if (this.state.openComponentEditorId !== null) {
            this.closeComponentEditor();
        } else if (this.state.focusedWidgetId) {
            this.closeWidgetFocus();
        } else if (this.state.waDisplayMode === "expanded") {
            this.setWaDisplayMode("dashboard");
        } else if (this.state.rbActiveJobModal) {
            this.closeJobModal();
        } else if (this.state.activePrinterModal) {
            this.closePrinterModal();
        } else if (this.state.prodDetailModal) {
            this.closeProdDetailModal();
        } else if (this.state.confirmReset) {
            this.cancelResetLayout();
        }
    }

    async onNewQuotation() {
        try {
            await this.actionService.doAction({
                type: "ir.actions.act_window",
                name: this.ui.newQuotation,
                res_model: "sale.order",
                views: [[false, "form"]],
                target: "current",
            });
        } catch {
            const qa = this.overviewPilot.quotation_action;
            if (qa && qa.action_xmlid) {
                await this.actionService.doAction(qa.action_xmlid);
            }
        }
    }

    async openActionXmlId(actionXmlId) {
        if (!actionXmlId) {
            return;
        }
        await this.actionService.doAction(actionXmlId, {clearBreadcrumbs: true});
    }

    async openSocialHub(socialData) {
        if (socialData && socialData.action_id) {
            await this.actionService.doAction(socialData.action_id, {clearBreadcrumbs: true});
            return;
        }
        await this.openActionXmlId("alter3d_social_hub.action_alter3d_social_account");
    }

    onCardKeyDown(actionXmlId, ev) {
        if (ev.key === "Enter" || ev.key === " ") {
            ev.preventDefault();
            this.openActionXmlId(actionXmlId);
        }
    }

    isSameStr(a, b) {
        return String(a || "") === String(b || "");
    }

    getSocialToneClass(connState) {
        if (connState === "connected") {
            return "o_badge is_green";
        }
        if (connState === "error") {
            return "o_badge is_danger";
        }
        return "o_badge is_amber";
    }

    getPrinterToneClass(tone) {
        if (tone === "green") {
            return "o_badge is_green";
        }
        if (tone === "amber") {
            return "o_badge is_amber";
        }
        return "o_badge is_quiet";
    }

    getKpiNumericValue(kpi) {
        const v = Number(kpi?.value ?? 0);
        return Number.isFinite(v) ? v : 0;
    }

    getKpiDecimals(kpi) {
        const d = Number(kpi?.decimals ?? 0);
        return Number.isFinite(d) ? Math.max(0, d) : 0;
    }

    getKpiKind(kpi) {
        if (kpi?.kind) {
            return kpi.kind;
        }
        if (kpi?.is_currency) {
            return "money";
        }
        if (kpi?.unit === "kg") {
            return "kg";
        }
        return "number";
    }

    getBentoNum(val) {
        const n = Number(val ?? 0);
        return Number.isFinite(n) ? n : 0;
    }
}

Alter3dAdjustableWorkspace.template = "alter3d_workspace_ui.AdjustableWorkspace";
Alter3dAdjustableWorkspace.components = {
    AlterCountUp,
    AlterPillNav,
    AnimatedContent,
    AnimatedList,
    BlurShinyText,
    ClickSpark,
    FuseButton,
    FuzzyText,
    LatticeLoader,
    SpotlightCard,
    StatusMark,
    StrandsOrb,
    SwipeRow,
    VoicePill,
    WakeSlider,
};
Alter3dAdjustableWorkspace.props = {"*": true};

registry.category("actions").add("alter3d_adjustable_workspace", Alter3dAdjustableWorkspace);
