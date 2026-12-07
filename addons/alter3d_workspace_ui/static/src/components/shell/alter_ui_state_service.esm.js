/* License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl-3.0). */

import {onMounted, onWillUnmount, reactive} from "@odoo/owl";
import {registry} from "@web/core/registry";
import {_t} from "@web/core/l10n/translation";
import {user} from "@web/core/user";
import {patch} from "@web/core/utils/patch";
import {FormController} from "@web/views/form/form_controller";

const activeFormControllers = new Set();
const userEditedFormViews = new WeakMap();

if (FormController?.prototype) {
    patch(FormController.prototype, {
        setup() {
            super.setup(...arguments);
            onMounted(() => {
                activeFormControllers.add(this);
            });
            onWillUnmount(() => {
                activeFormControllers.delete(this);
            });
        },
    });
}

const THEME_STORAGE_KEY = "alter3d_ui_theme_mode";
const LEGACY_PREVIEW_THEME_KEY = "alter-ui-mode";
const RAIL_EXPANDED_STORAGE_KEY = "alter3d_lateral_rail_expanded";
const WA_STATE_STORAGE_KEY = "alter3d_wa_display_mode";
const WA_DRAFTS_STORAGE_KEY = "alter3d_wa_drafts_by_thread";
const WA_ACTIVE_THREAD_STORAGE_KEY = "alter3d_wa_active_thread";
const LAUNCHER_UI_STORAGE_KEY = "alter3d_launcher_ui_state";
const LAUNCHER_RELOAD_FLAG_KEY = "alter3d_restore_launcher_after_reload";
const NAV_HISTORY_MAX = 30;

export function normalizeThemeMode(raw) {
    const val = String(raw || "").trim().toLowerCase();
    if (val === "dark" || val === "light" || val === "mix") {
        return val;
    }
    if (
        val === "react_bits_matte" ||
        val === "vision_cornell_dark" ||
        val === "option_1_linear_atelier" ||
        val === "option_4_swiss_telemetry"
    ) {
        return "dark";
    }
    if (
        val === "coreui_cobalt_light" ||
        val === "vision_cornell_light" ||
        val === "option_2_mercury_executive" ||
        val === "option_3_claude_editorial"
    ) {
        return "light";
    }
    return "dark";
}

function readLocalTheme() {
    try {
        const stored =
            window.localStorage.getItem(THEME_STORAGE_KEY) ||
            window.localStorage.getItem(LEGACY_PREVIEW_THEME_KEY) ||
            "dark";
        return normalizeThemeMode(stored);
    } catch {
        return "dark";
    }
}

function writeLocalTheme(mode) {
    try {
        window.localStorage.setItem(THEME_STORAGE_KEY, mode);
    } catch {
        // Ignore storage quota / privacy mode errors
    }
}

function readLocalRailExpanded() {
    try {
        const raw = window.localStorage.getItem(RAIL_EXPANDED_STORAGE_KEY);
        if (raw === "0" || raw === "false" || raw === "compact") {
            return false;
        }
        if (raw === "1" || raw === "true" || raw === "expanded") {
            return true;
        }
    } catch {
        // Ignore storage errors
    }
    return true;
}

function writeLocalRailExpanded(expanded) {
    try {
        window.localStorage.setItem(RAIL_EXPANDED_STORAGE_KEY, expanded ? "1" : "0");
    } catch {
        // Ignore storage errors
    }
}

function consumeLauncherReloadState() {
    try {
        const shouldRestore = window.sessionStorage.getItem(LAUNCHER_RELOAD_FLAG_KEY) === "1";
        window.sessionStorage.removeItem(LAUNCHER_RELOAD_FLAG_KEY);
        if (!shouldRestore) {
            return {open: false, query: "", categoryKey: null};
        }
        const saved = readSessionJson(LAUNCHER_UI_STORAGE_KEY, {});
        return {
            open: Boolean(saved.open),
            query: typeof saved.query === "string" ? saved.query : "",
            categoryKey: saved.categoryKey ? String(saved.categoryKey) : null,
        };
    } catch {
        return {open: false, query: "", categoryKey: null};
    }
}

function persistLauncherUiState(snapshot) {
    writeSessionJson(LAUNCHER_UI_STORAGE_KEY, {
        open: Boolean(snapshot.open),
        query: typeof snapshot.query === "string" ? snapshot.query : "",
        categoryKey: snapshot.categoryKey ? String(snapshot.categoryKey) : null,
    });
}

function readSessionWaMode() {
    try {
        const val = window.sessionStorage.getItem(WA_STATE_STORAGE_KEY);
        if (val === "dashboard" || val === "expanded" || val === "minimized") {
            return val;
        }
    } catch {
        // Ignore
    }
    return "dashboard";
}

function writeSessionWaMode(mode) {
    try {
        window.sessionStorage.setItem(WA_STATE_STORAGE_KEY, mode);
    } catch {
        // Ignore
    }
}

function readSessionJson(key, fallback) {
    try {
        const raw = window.sessionStorage.getItem(key);
        if (raw) {
            const parsed = JSON.parse(raw);
            if (parsed && typeof parsed === "object") {
                return parsed;
            }
        }
    } catch {
        // Ignore
    }
    return fallback;
}

function writeSessionJson(key, value) {
    try {
        window.sessionStorage.setItem(key, JSON.stringify(value));
    } catch {
        // Ignore
    }
}

function readSessionString(key, fallback = null) {
    try {
        const raw = window.sessionStorage.getItem(key);
        return raw !== null ? raw : fallback;
    } catch {
        return fallback;
    }
}

export function applyThemeDomAttributes(mode, animationLevel = "subtle", reducedMotion = false) {
    const normalized = normalizeThemeMode(mode);
    const shellTone = normalized === "light" ? "light" : "dark";
    const surfaceTone = normalized === "dark" ? "dark" : "light";
    const motion = reducedMotion ? "none" : animationLevel || "subtle";

    const applyTo = (el) => {
        if (!el) {
            return;
        }
        el.dataset.alterMode = normalized;
        el.dataset.alterShell = shellTone;
        el.dataset.alterSurface = surfaceTone;
        el.dataset.alterMotion = motion;
        el.dataset.mode = normalized;
        el.dataset.shell = shellTone;
        el.dataset.surface = surfaceTone;
        if (reducedMotion || motion === "none") {
            el.dataset.alterReducedMotion = "1";
        } else {
            delete el.dataset.alterReducedMotion;
        }
    };

    if (typeof document !== "undefined") {
        applyTo(document.documentElement);
        applyTo(document.body);
    }

    return {themeMode: normalized, shellTone, surfaceTone};
}

const ROUTE_APP_XMLID_MAP = {
    overview: "alter3d_workspace_ui.menu_alter3d_workspace_home_root",
    workspace: "alter3d_workspace_ui.menu_alter3d_workspace_home_root",
    workshop: "alter3d_print_engine.menu_alter3d_print_engine_root",
    print: "alter3d_print_engine.menu_alter3d_print_engine_root",
    discuss: "mail.menu_root_discuss",
    customers: "contacts.menu_contacts",
    contacts: "contacts.menu_contacts",
    sales: "sale.sale_menu_root",
    inventory: "stock.menu_stock_root",
    filament: "alter3d_filament.menu_alter3d_filaments_root",
    shipping: "alter3d_shipping.menu_alter3d_shipping_root",
    pieces: "alter3d_documents.menu_alter3d_documents_root",
    documents: "alter3d_documents.menu_alter3d_documents_root",
    files: "alter3d_files.menu_alter3d_files_root",
    reporting: "alter3d_analytics.menu_alter3d_analytics_root",
    analytics: "alter3d_analytics.menu_alter3d_analytics_root",
    ads: "alter3d_analytics.menu_alter3d_analytics_root",
    invoicing: "account.menu_finance",
    finance: "alter3d_finance.menu_alter3d_finance_root",
    governance: "alter3d_security.menu_alter3d_governance_root",
    purchase: "purchase.menu_purchase_root",
    maintenance: "maintenance.menu_maintenance_title",
    repair: "alter3d_maintenance.menu_alter3d_maintenance_root",
    molds: "alter3d_molds.menu_alter3d_molds_root",
    printers: "alter3d_printer_hub.menu_alter3d_printers_root",
    whatsapp: "alter3d_whatsapp.menu_alter3d_whatsapp_root",
    social: "alter3d_social_hub.menu_alter3d_social_hub_root",
    copilot: "alter3d_ai_copilot.menu_alter3d_ai_copilot_root",
    ecommerce: "alter3d_ecommerce.menu_alter3d_ecommerce_root",
    funnels: "alter3d_landing_cod.menu_alter3d_landing_cod_root",
    export: "alter3d_export.menu_alter3d_export_root",
    health: "alter3d_ops_hardening.menu_alter3d_ops_hardening_root",
    settings: "base.menu_administration",
    apps: "base.menu_management",
};

function findMenuInTree(node, predicate) {
    if (!node) {
        return null;
    }
    if (predicate(node)) {
        return node;
    }
    for (const child of node.childrenTree || []) {
        const hit = findMenuInTree(child, predicate);
        if (hit) {
            return hit;
        }
    }
    return null;
}

function findMatchingRootApp(menuService, item, actionObj = null) {
    const apps = menuService?.getApps?.() || [];
    if (!apps.length) {
        return null;
    }
    if (item?.menu_id) {
        const direct = apps.find((a) => Number(a.id) === Number(item.menu_id));
        if (direct) {
            return direct;
        }
    }
    const wantedActionId = Number(item?.action_id || actionObj?.id || 0);
    if (wantedActionId > 0) {
        for (const app of apps) {
            if (Number(app.actionID) === wantedActionId) {
                return app;
            }
            const tree = menuService.getMenuAsTree(app.id);
            if (findMenuInTree(tree, (n) => Number(n.actionID) === wantedActionId)) {
                return app;
            }
        }
    }
    const key = String(item?.key || item?.value || item?.id || "").toLowerCase();
    const mappedXml = ROUTE_APP_XMLID_MAP[key];
    if (mappedXml) {
        const byXml = apps.find((a) => a.xmlid === mappedXml);
        if (byXml) {
            return byXml;
        }
    }
    return null;
}

function detectCurrentLang() {
    const uLang = user?.lang || user?.context?.lang || "";
    if (String(uLang).toLowerCase().startsWith("fr")) {
        return "fr_FR";
    }
    const docLang = (typeof document !== "undefined" && document.documentElement?.lang) || "";
    if (docLang.toLowerCase().startsWith("fr")) {
        return "fr_FR";
    }
    return "en_US";
}

function inferRouteKeyFromAction(action, allowedNavItems) {
    if (!action) {
        return "overview";
    }
    const tag = String(action.tag || "");
    const xmlId = String(action.xml_id || "");
    const resModel = String(action.res_model || "");
    const actionId = Number(action.id || 0);

    if (tag === "alter3d_adjustable_workspace" || xmlId.includes("adjustable_workspace")) {
        return "overview";
    }
    if (Array.isArray(allowedNavItems)) {
        const direct = allowedNavItems.find(
            (item) =>
                (actionId && Number(item.action_id) === actionId) ||
                (xmlId && item.action_xmlid && item.action_xmlid === xmlId)
        );
        if (direct) {
            return direct.key || direct.value || "overview";
        }
    }
    if (
        resModel === "alter3d.print.job" ||
        resModel === "alter3d.print.attempt" ||
        resModel === "alter3d.printer" ||
        resModel === "alter3d.mold.job" ||
        resModel === "alter3d.printer.queue.slot"
    ) {
        return "workshop";
    }
    if (tag === "mail.action_discuss" || resModel === "discuss.channel" || xmlId.includes("discuss")) {
        return "discuss";
    }
    if (resModel === "res.partner") {
        return "customers";
    }
    if (
        resModel === "sale.order" ||
        resModel === "alter3d.sale.payment" ||
        resModel === "alter3d.quote.version"
    ) {
        return "sales";
    }
    if (resModel === "purchase.order") {
        return "purchases";
    }
    if (
        resModel === "alter3d.petty.cash.expense" ||
        resModel === "alter3d.petty.cash" ||
        resModel === "alter3d.expense.category"
    ) {
        return "expenses";
    }
    if (
        resModel === "alter3d.filament.spool" ||
        resModel === "alter3d.filament.consumption" ||
        resModel === "alter3d.stock.request" ||
        resModel === "alter3d.barcode" ||
        resModel.startsWith("stock.") ||
        resModel.startsWith("product.")
    ) {
        return "inventory";
    }
    if (
        resModel === "alter3d.shipment" ||
        resModel === "alter3d.print.handover" ||
        resModel === "alter3d.courier.account" ||
        resModel === "alter3d.dz.wilaya" ||
        resModel === "alter3d.export.dossier"
    ) {
        return "shipping";
    }
    if (
        resModel === "alter3d.client.piece" ||
        resModel === "alter3d.file.asset" ||
        resModel === "alter3d.product.media"
    ) {
        return "pieces";
    }
    return "";
}

function buildFallbackNavItems(menuService) {
    const apps = menuService?.getApps?.() || [];
    const byXml = (needle) =>
        apps.find((a) => String(a.xmlid || "").includes(needle) || String(a.name || "").toLowerCase().includes(needle));
    const items = [
        {
            key: "overview",
            value: "overview",
            label: _t("Overview"),
            action_xmlid: "alter3d_workspace_ui.action_alter3d_adjustable_workspace_client",
            is_home: true,
        },
    ];
    const mappings = [
        ["workshop", _t("Workshop"), "alter3d_print_engine.action_alter3d_print_job", "print"],
        ["discuss", _t("Discuss"), "mail.action_discuss", "discuss"],
        ["customers", _t("Customers"), "alter3d_contacts.action_alter3d_customers", "contact"],
        ["sales", _t("Sales"), "sale.action_quotations_with_onboarding", "sale"],
        ["inventory", _t("Inventory"), "alter3d_filament.action_alter3d_filament_spool", "stock"],
        ["shipping", _t("Shipping"), "alter3d_shipping.action_alter3d_shipments", "shipping"],
        ["pieces", _t("Client pieces"), "alter3d_documents.action_alter3d_client_piece", "document"],
    ];
    for (const [key, label, xmlid, hint] of mappings) {
        const match = byXml(hint);
        if (match || apps.length === 0) {
            items.push({
                key,
                value: key,
                label,
                action_xmlid: xmlid,
                menu_id: match?.id || 0,
            });
        }
    }
    return items;
}

function buildFallbackLauncherCategories(menuService) {
    const apps = menuService?.getApps?.() || [];
    const items = [
        {
            key: "operations",
            label: _t("Operations"),
            mark: "workspace",
            items: [
                {
                    key: "files",
                    id: "files",
                    label: _t("Client Pieces"),
                    action_xmlid: "alter3d_documents.action_alter3d_client_piece",
                },
                {
                    key: "molds",
                    id: "molds",
                    label: _t("Molds"),
                    action_xmlid: "alter3d_molds.action_alter3d_mold_job",
                },
            ],
        },
        {
            key: "commercial",
            label: _t("Commercial"),
            mark: "sales",
            items: [
                {key: "sales", id: "sales", label: _t("Sales"), action_xmlid: "sale.action_quotations_with_onboarding"},
                {key: "contacts", id: "contacts", label: _t("Customers"), action_xmlid: "alter3d_contacts.action_alter3d_customers"},
            ],
        },
        {
            key: "production",
            label: _t("Production"),
            mark: "print",
            items: [
                {key: "print", id: "print", label: _t("Print Jobs"), action_xmlid: "alter3d_print_engine.action_alter3d_print_job"},
                {key: "filament", id: "filament", label: _t("Spools"), action_xmlid: "alter3d_filament.action_alter3d_filament_spool"},
                {key: "shipping", id: "shipping", label: _t("Shipments"), action_xmlid: "alter3d_shipping.action_alter3d_shipments"},
            ],
        },
        {
            key: "communication",
            label: _t("Communication"),
            mark: "discuss",
            items: [
                {key: "discuss", id: "discuss", label: _t("Team Chat"), action_xmlid: "mail.action_discuss"},
                {key: "whatsapp", id: "whatsapp", label: "WhatsApp", action_xmlid: "alter3d_workspace_ui.action_alter3d_whatsapp_web_client"},
                {key: "social", id: "social", label: "Social", action_xmlid: "alter3d_social_hub.action_alter3d_social_account"},
            ],
        },
        {
            key: "rapports",
            label: _t("Reports"),
            mark: "analytics",
            items: [
                {key: "reporting", id: "reporting", label: _t("Workshop BI"), action_xmlid: "alter3d_analytics.action_alter3d_kpi_operational"},
                {key: "prefs", id: "prefs", label: _t("Home Preferences"), action_xmlid: "alter3d_workspace_ui.action_alter3d_my_dashboard_settings"},
            ],
        },
    ];
    if (apps.some((a) => String(a.xmlid || "").includes("settings") || String(a.xmlid || "").includes("administration"))) {
        items.push({
            key: "parametres",
            label: _t("Settings"),
            mark: "settings",
            items: [
                {key: "settings", id: "settings", label: _t("General Settings"), action_xmlid: "base_setup.action_general_configuration"},
                {key: "team", id: "team", label: _t("Team & Access"), action_xmlid: "alter3d_workspace_ui.action_alter3d_team_users"},
            ],
        });
    }
    return items;
}

function getActiveFormRoot() {
    if (typeof document === "undefined") {
        return null;
    }
    return (
        document.querySelector(".o_action_manager .o_form_view") ||
        document.querySelector(".o_form_view")
    );
}

function getActiveMainFormController(formRoot = null) {
    const root = formRoot || getActiveFormRoot();
    for (const ctrl of activeFormControllers) {
        const el = ctrl?.rootRef?.el || ctrl?.__owl__?.bdom?.el || null;
        if (!(el instanceof HTMLElement) || !el.isConnected) {
            continue;
        }
        if (el.closest(".modal, .o_dialog")) {
            continue;
        }
        if (!root || el === root || root.contains(el) || el.contains(root)) {
            return ctrl;
        }
    }
    return null;
}

function isEditableMainFormTarget(target) {
    if (!(target instanceof HTMLElement)) {
        return false;
    }
    if (
        target.closest(
            ".modal, .o_dialog, .o-mail-Chatter, .o-mail-Composer, .o_searchview, .o_control_panel"
        )
    ) {
        return false;
    }
    const formView = target.closest(".o_action_manager .o_form_view");
    if (!formView) {
        return false;
    }
    return Boolean(target.closest(".o_form_renderer, .o_form_sheet, .o_form_nosheet"));
}

function markUserEditedForm(formRoot, currentController = null) {
    if (formRoot instanceof HTMLElement) {
        userEditedFormViews.set(formRoot, {
            edited: true,
            controller: currentController || null,
        });
    }
}

function clearUserEditedForm(formRoot) {
    if (formRoot instanceof HTMLElement) {
        userEditedFormViews.delete(formRoot);
    }
}

function hasUserEditedForm(formRoot, currentController = null) {
    if (!(formRoot instanceof HTMLElement)) {
        return false;
    }
    const meta = userEditedFormViews.get(formRoot);
    if (!meta?.edited) {
        return false;
    }
    if (meta.controller && currentController && meta.controller !== currentController) {
        userEditedFormViews.delete(formRoot);
        return false;
    }
    return true;
}

function isActiveFormDirty(currentController = null) {
    if (typeof document === "undefined") {
        return false;
    }
    const formRoot = getActiveFormRoot();
    if (!(formRoot instanceof HTMLElement) || !isElementVisible(formRoot)) {
        return false;
    }
    // Odoo 19 marks .o_form_dirty on .o_form_renderer (not .o_form_view)
    if (
        formRoot.classList.contains("o_form_dirty") ||
        formRoot.querySelector(".o_form_renderer.o_form_dirty, .o_form_status_indicator.o_dirty")
    ) {
        return true;
    }
    const ctrl = getActiveMainFormController(formRoot);
    const rootRecord = ctrl?.model?.root || null;
    const statusBtnsVisible = Boolean(
        formRoot.querySelector(".o_form_status_indicator_buttons:not(.invisible):not(.d-none)")
    );
    if (rootRecord && typeof rootRecord.dirty === "boolean") {
        if (rootRecord.dirty) {
            return true;
        }
        // Catch active keystroke before input blur commits to Odoo's record model
        return Boolean(hasUserEditedForm(formRoot, currentController) && statusBtnsVisible);
    }
    // Fallback when FormController reference is unavailable: never treat untouched isNew status buttons as dirty
    return Boolean(hasUserEditedForm(formRoot, currentController) && statusBtnsVisible);
}

function isElementVisible(el) {
    if (!(el instanceof HTMLElement)) {
        return false;
    }
    if (el.classList.contains("o_invisible_modifier") || el.classList.contains("d-none")) {
        return false;
    }
    if (el.closest(".o_invisible_modifier, .d-none, .tab-pane:not(.active)")) {
        return false;
    }
    const style = window.getComputedStyle(el);
    if (style.display === "none" || style.visibility === "hidden" || style.opacity === "0") {
        return false;
    }
    const rect = el.getBoundingClientRect();
    return rect.width > 0 && rect.height > 0;
}

function isFieldContainerEmpty(fieldEl) {
    if (!(fieldEl instanceof HTMLElement)) {
        return false;
    }
    if (fieldEl instanceof HTMLSelectElement) {
        return !fieldEl.value || fieldEl.value === "false";
    }
    if (fieldEl instanceof HTMLInputElement) {
        if (fieldEl.type === "checkbox" || fieldEl.type === "radio") {
            return fieldEl.required && !fieldEl.checked;
        }
        if (fieldEl.type === "hidden" || fieldEl.type === "file") {
            return false;
        }
        return String(fieldEl.value || "").trim() === "";
    }
    if (fieldEl instanceof HTMLTextAreaElement) {
        return String(fieldEl.value || "").trim() === "";
    }

    // Many2many tags / badge chips
    if (fieldEl.querySelector(".o_tag, .o_tag_badge_text, .o_badge_text")) {
        return false;
    }

    // Radio groups
    const radios = fieldEl.querySelectorAll('input[type="radio"]');
    if (radios.length > 0) {
        return !fieldEl.querySelector('input[type="radio"]:checked');
    }

    // Rich text / contenteditable fields
    const editable = fieldEl.querySelector('[contenteditable="true"], .note-editable');
    if (editable instanceof HTMLElement && isElementVisible(editable)) {
        return String(editable.textContent || "").trim() === "";
    }

    // Select inputs inside widget
    const selects = Array.from(fieldEl.querySelectorAll("select")).filter((s) => isElementVisible(s));
    if (selects.length > 0) {
        return selects.every((s) => !s.value || s.value === "false");
    }

    // Standard text / numeric / date / many2one autocomplete inputs
    const textInputs = Array.from(
        fieldEl.querySelectorAll(
            'input:not([type="hidden"]):not([type="checkbox"]):not([type="radio"]):not([type="file"]):not([type="button"]):not([type="submit"]), textarea'
        )
    ).filter((inp) => isElementVisible(inp));
    if (textInputs.length > 0) {
        return textInputs.every((inp) => String(inp.value || "").trim() === "");
    }

    // Boolean checkbox required field
    const checkboxes = fieldEl.querySelectorAll('input[type="checkbox"][required]');
    if (checkboxes.length > 0) {
        return Array.from(checkboxes).some((cb) => !cb.checked);
    }

    // Readonly / display-only empty required field
    if (fieldEl.classList.contains("o_field_empty")) {
        return true;
    }
    return false;
}

function findInvalidOrEmptyRequiredFields(formRoot) {
    if (!(formRoot instanceof HTMLElement)) {
        return [];
    }
    const found = [];
    const seen = new Set();
    const pushUnique = (node) => {
        if (!(node instanceof HTMLElement)) {
            return;
        }
        const owner = node.closest(".o_field_widget") || node;
        if (seen.has(owner)) {
            return;
        }
        seen.add(owner);
        found.push(owner);
    };

    // 1. Any field already marked invalid by Odoo (even inside an inactive tab)
    for (const inv of formRoot.querySelectorAll(".o_field_invalid")) {
        if (inv instanceof HTMLElement && !inv.closest(".o_invisible_modifier, .d-none")) {
            pushUnique(inv);
        }
    }

    // 2. Visible required fields that are currently empty
    for (const req of formRoot.querySelectorAll(".o_required_modifier, [required]")) {
        if (!(req instanceof HTMLElement)) {
            continue;
        }
        if (!isElementVisible(req)) {
            continue;
        }
        if (isFieldContainerEmpty(req)) {
            pushUnique(req);
        }
    }
    return found;
}

function highlightAndFocusInvalidFields(formRoot, invalidList) {
    if (formRoot instanceof HTMLElement) {
        for (const stale of formRoot.querySelectorAll(".o_alter_required_invalid")) {
            stale.classList.remove("o_alter_required_invalid");
        }
    }
    const targets = Array.isArray(invalidList) ? invalidList.filter((el) => el instanceof HTMLElement) : [];
    if (!targets.length) {
        return;
    }
    const clearOnEdit = (owner, control) => {
        const handler = () => {
            owner.classList.remove("o_alter_required_invalid");
            control?.classList?.remove("o_alter_required_invalid");
        };
        const target = control || owner;
        target.addEventListener("input", handler, {once: true});
        target.addEventListener("change", handler, {once: true});
    };

    for (const owner of targets) {
        owner.classList.add("o_alter_required_invalid");
        const innerControl = owner.matches("input, textarea, select")
            ? owner
            : owner.querySelector(
                  'input:not([type="hidden"]), textarea, select, [contenteditable="true"], .o_input'
              );
        if (innerControl instanceof HTMLElement) {
            innerControl.classList.add("o_alter_required_invalid");
        }
        clearOnEdit(owner, innerControl instanceof HTMLElement ? innerControl : null);
    }

    const first = targets[0];
    // Activate Odoo 19 invalid notebook tab (.o_notebook .nav-link.o_page_invalid) or matching inactive tab pane safely
    if (formRoot instanceof HTMLElement) {
        const invalidNotebookTab = formRoot.querySelector(
            ".o_notebook .nav-link.o_page_invalid:not(.active)"
        );
        if (invalidNotebookTab instanceof HTMLElement) {
            invalidNotebookTab.click();
        } else {
            const tabPane = first.closest(".tab-pane:not(.active)");
            if (tabPane?.id) {
                const expectedTarget = `#${tabPane.id}`;
                const tabLink = Array.from(formRoot.querySelectorAll(".nav-tabs .nav-link")).find(
                    (link) =>
                        link.getAttribute("href") === expectedTarget ||
                        link.getAttribute("data-bs-target") === expectedTarget
                );
                if (tabLink instanceof HTMLElement) {
                    tabLink.click();
                }
            }
        }
    }

    const focusTarget = first.matches('input:not([type="hidden"]):not(:disabled), textarea:not(:disabled), select:not(:disabled)')
        ? first
        : first.querySelector(
              'input:not([type="hidden"]):not(:disabled), textarea:not(:disabled), select:not(:disabled), [contenteditable="true"]'
          ) || first;

    try {
        focusTarget.scrollIntoView({behavior: "smooth", block: "center"});
    } catch {
        // Ignore scroll errors
    }
    if (typeof focusTarget.focus === "function") {
        window.requestAnimationFrame(() => {
            try {
                focusTarget.focus({preventScroll: true});
            } catch {
                // Ignore focus errors
            }
        });
    }
}

function hasServerErrorDialog() {
    if (typeof document === "undefined") {
        return false;
    }
    return Boolean(document.querySelector(".o_error_dialog, .o_technical_modal"));
}

function countDangerNotifications() {
    if (typeof document === "undefined") {
        return 0;
    }
    return document.querySelectorAll(
        ".o_notification.border-danger, .o_notification.bg-danger, .o_notification_bar.bg-danger, " +
            ".o_notification_bar .alert-danger, .o_notification .alert-danger"
    ).length;
}

function hasNewDangerNotification(prevCount = 0) {
    if (typeof document === "undefined") {
        return false;
    }
    if (hasServerErrorDialog()) {
        return true;
    }
    const curCount = countDangerNotifications();
    return curCount > prevCount || (prevCount === 0 && curCount > 0);
}

function findActiveOdooBackTarget() {
    if (typeof document === "undefined") {
        return null;
    }
    const cp =
        document.querySelector(".o_action_manager .o_control_panel") ||
        document.querySelector(".o_control_panel");
    if (!(cp instanceof HTMLElement) || !isElementVisible(cp)) {
        return null;
    }
    const backCandidates = Array.from(cp.querySelectorAll(".o_back_button")).filter((el) =>
        isElementVisible(el)
    );
    if (backCandidates.length > 0) {
        const last = backCandidates[backCandidates.length - 1];
        const inner = last.matches("a, button") ? last : last.querySelector("a, button");
        return inner instanceof HTMLElement && isElementVisible(inner) ? inner : last;
    }
    const crumbLinks = Array.from(
        cp.querySelectorAll(
            ".o_breadcrumb .breadcrumb-item:not(.active):not(.o_last_breadcrumb_item) > a, " +
                ".o_breadcrumb .breadcrumb-item:not(.active):not(.o_last_breadcrumb_item) > button"
        )
    ).filter((el) => isElementVisible(el));
    if (crumbLinks.length > 0) {
        return crumbLinks[crumbLinks.length - 1];
    }
    return null;
}

function buildNavHistoryEntry(ctrl, routeKey, item = null, fromOpenRoute = false) {
    const act = ctrl?.action || null;
    const props = ctrl?.props || {};
    const actionId = Number(act?.id || item?.action_id || 0);
    const actionXmlId = String(act?.xml_id || item?.action_xmlid || "");
    const tag = String(act?.tag || item?.tag || "");
    const resModel = String(act?.res_model || props?.resModel || "");
    const resId = Number(props?.resId || act?.res_id || 0);
    const viewType = String(ctrl?.view?.type || props?.type || "");
    const menuId = Number(item?.menu_id || 0);
    const key = String(routeKey || item?.key || item?.value || item?.id || "");
    const primaryRef = actionId || actionXmlId || tag || resModel || menuId || key;
    if (!primaryRef) {
        return null;
    }
    const signature = [key, primaryRef, viewType, resId || ""].join("|");
    return {
        signature,
        key,
        action_id: actionId,
        action_xmlid: actionXmlId,
        tag,
        res_model: resModel,
        res_id: resId,
        view_type: viewType,
        menu_id: menuId,
        label: String(act?.name || item?.label || key || ""),
        _fromOpenRoute: Boolean(fromOpenRoute),
    };
}

function waitForFormClean(timeoutMs = 3500, intervalMs = 50, currentController = null) {
    return new Promise((resolve) => {
        if (!isActiveFormDirty(currentController)) {
            resolve(true);
            return;
        }
        const started = Date.now();
        const timer = window.setInterval(() => {
            if (!isActiveFormDirty(currentController)) {
                window.clearInterval(timer);
                resolve(true);
                return;
            }
            if (Date.now() - started >= timeoutMs) {
                window.clearInterval(timer);
                resolve(false);
            }
        }, intervalMs);
    });
}

function waitForFormSaveResult(formRoot, prevDangerCount, currentController = null, timeoutMs = 3500, intervalMs = 60) {
    return new Promise((resolve) => {
        const started = Date.now();
        let settledCleanAt = 0;
        const timer = window.setInterval(() => {
            const activeRoot = getActiveFormRoot() || formRoot;
            const hasInvalid = Boolean(
                activeRoot?.querySelector(".o_field_invalid, .o_notebook .nav-link.o_page_invalid")
            );
            const hasDanger = hasNewDangerNotification(prevDangerCount);
            if (hasInvalid || hasDanger) {
                window.clearInterval(timer);
                resolve({ok: false, reason: hasInvalid ? "invalid" : "danger"});
                return;
            }
            if (!isActiveFormDirty(currentController)) {
                if (!settledCleanAt) {
                    settledCleanAt = Date.now();
                }
                if (Date.now() - settledCleanAt >= 140) {
                    window.clearInterval(timer);
                    const finalRoot = getActiveFormRoot() || formRoot;
                    const finalInvalid = Boolean(
                        finalRoot?.querySelector(".o_field_invalid, .o_notebook .nav-link.o_page_invalid")
                    );
                    const finalDanger = hasNewDangerNotification(prevDangerCount);
                    resolve({ok: !finalInvalid && !finalDanger && !isActiveFormDirty(currentController)});
                }
                return;
            }
            settledCleanAt = 0;
            if (Date.now() - started >= timeoutMs) {
                window.clearInterval(timer);
                resolve({ok: false, reason: "timeout"});
            }
        }, intervalMs);
    });
}

function normalizeShellMessages(res, fallbackWaUnread = 0) {
    const rawWa = Array.isArray(res?.whatsapp_items)
        ? res.whatsapp_items
        : Array.isArray(res?.wa_items)
          ? res.wa_items
          : [];
    const rawInternal = Array.isArray(res?.internal_items) ? res.internal_items : [];

    const whatsappItems = rawWa.map((it, idx) => {
        const threadKey = String(it.thread_key || it.thread_id || it.id || `wa_${idx}`);
        return {
            uid: `wa:${threadKey}`,
            source: "whatsapp",
            thread_key: threadKey,
            title: String(it.person || it.title || it.partner_name || it.phone_masked || "WhatsApp"),
            preview: String(it.preview || it.body || it.last_message || ""),
            time_label: String(it.last_time || it.time_label || it.date_label || it.timestamp || ""),
            line_label: String(it.line_label || it.session_name || ""),
            unread_count: Math.max(0, Number(it.unread_count ?? (it.is_unread ? 1 : 0)) || 0),
            is_linked: it.is_linked !== false,
            sort_ts: Number(it.last_ts || it.sort_ts || 0),
        };
    });

    const internalItems = rawInternal.map((it, idx) => {
        const channelId = it.channel_id || it.res_id || null;
        const msgId = it.id || channelId || idx;
        return {
            uid: `mail:${msgId}`,
            source: "internal",
            id: msgId,
            channel_id: channelId,
            res_model: it.res_model || "discuss.channel",
            res_id: it.res_id || channelId,
            title: String(it.person || it.author_name || it.title || it.subject || it.channel_name || _t("Internal")),
            preview: String(it.preview || it.body || it.snippet || ""),
            time_label: String(it.last_time || it.time_label || it.date_label || it.timestamp || ""),
            line_label: String(it.title || it.channel_name || it.model_label || _t("Internal")),
            unread_count: Math.max(0, Number(it.unread_count ?? (it.is_unread ? 1 : 0)) || 0),
            sort_ts: Number(it.last_ts || it.sort_ts || 0),
        };
    });

    const waUnreadCount = Math.max(0, Number(res?.wa_unread_count ?? fallbackWaUnread) || 0);
    const internalUnreadCount = Math.max(0, Number(res?.internal_unread_count ?? 0) || 0);
    const totalUnreadCount = Math.max(
        0,
        Number(res?.total_unread_count ?? waUnreadCount + internalUnreadCount) || 0
    );

    return {
        whatsappItems,
        internalItems,
        waUnreadCount,
        internalUnreadCount,
        totalUnreadCount,
    };
}

export const alterUiStateService = {
    dependencies: ["orm", "action", "menu", "notification", "bus_service", "title"],

    start(env, {orm, action, menu, notification, bus_service, title}) {
        try {
            title?.setParts?.({zopenerp: "Alter 3D Print"});
        } catch {
            // Ignore
        }
        const initialMode = readLocalTheme();
        const mediaQuery =
            typeof window !== "undefined" && window.matchMedia
                ? window.matchMedia("(prefers-reduced-motion: reduce)")
                : null;
        const initialReduced = Boolean(mediaQuery && mediaQuery.matches);
        const initialLang = detectCurrentLang();

        const applied = applyThemeDomAttributes(initialMode, "subtle", initialReduced);
        if (typeof document !== "undefined") {
            document.documentElement.lang = initialLang.startsWith("fr") ? "fr" : "en";
        }

        const restoredLauncher = consumeLauncherReloadState();
        let preserveLauncherOnBootAction = Boolean(restoredLauncher.open);
        if (preserveLauncherOnBootAction && typeof window !== "undefined") {
            window.setTimeout(() => {
                preserveLauncherOnBootAction = false;
            }, 4000);
        }
        let themeRequestSeq = 0;

        const state = reactive({
            loaded: false,
            loading: false,
            themeMode: applied.themeMode,
            shellTone: applied.shellTone,
            surfaceTone: applied.surfaceTone,
            lang: initialLang,
            isFrench: initialLang.startsWith("fr"),
            animationLevel: "subtle",
            reducedMotion: initialReduced,
            launcherOpen: restoredLauncher.open,
            launcherQuery: restoredLauncher.query,
            launcherCategoryKey: restoredLauncher.categoryKey,
            railExpanded: readLocalRailExpanded(),
            mobileRailOpen: false,
            activeRouteKey: "overview",
            navHistoryStack: [],
            canGoBack: false,
            waDisplayMode: readSessionWaMode(),
            waUnreadCount: 0,
            internalUnreadCount: 0,
            shellMessages: {
                whatsappItems: [],
                internalItems: [],
                waUnreadCount: 0,
                internalUnreadCount: 0,
                totalUnreadCount: 0,
                loading: false,
                lastFetchedAt: 0,
            },
            dirtyLeavePrompt: null,
            erpUnreachable: typeof navigator !== "undefined" && navigator.onLine === false,
            waActiveThreadKey: readSessionString(WA_ACTIVE_THREAD_STORAGE_KEY, null),
            waDraftsByThread: readSessionJson(WA_DRAFTS_STORAGE_KEY, {}),
            waScrollByThread: {},
            canViewWhatsapp: false,
            canViewFinancial: false,
            companyId: 0,
            companyName: "Alter 3D Print",
            allowedCompanies: [],
            userProfile: {
                userId: Number(user?.userId || 0),
                partnerId: Number(user?.partnerId || 0),
                displayName: String(user?.name || ""),
                login: String(user?.login || ""),
                email: "",
                hasCustomImage: false,
                imageDataUrl: "",
                avatarUrl: user?.userId
                    ? `/web/image/res.users/${user.userId}/avatar_128`
                    : "/web/static/img/placeholder.png",
            },
            shellNotifications: {
                items: [],
                unreadCount: 0,
                loading: false,
                lastFetchedAt: 0,
            },
            allowedNavItems: buildFallbackNavItems(menu),
            launcherCategories: buildFallbackLauncherCategories(menu),
            switchingLang: false,
        });

        let subscribedWaChannel = null;
        const syncBusCompanyChannel = (companyId) => {
            const cid = Number(companyId || 0);
            if (!cid || !bus_service?.addChannel) {
                return;
            }
            const nextChannel = `alter3d_wa_company_${cid}`;
            if (subscribedWaChannel === nextChannel) {
                return;
            }
            try {
                if (subscribedWaChannel && bus_service.deleteChannel) {
                    bus_service.deleteChannel(subscribedWaChannel);
                }
                bus_service.addChannel(nextChannel);
                subscribedWaChannel = nextChannel;
            } catch {
                // Ignore if bus_service is unavailable
            }
        };

        const refreshDom = () => {
            const res = applyThemeDomAttributes(state.themeMode, state.animationLevel, state.reducedMotion);
            state.themeMode = res.themeMode;
            state.shellTone = res.shellTone;
            state.surfaceTone = res.surfaceTone;
            if (typeof document !== "undefined") {
                const railMode = state.railExpanded ? "expanded" : "compact";
                document.documentElement.lang = state.isFrench ? "fr" : "en";
                document.documentElement.dataset.alterRail = railMode;
                if (document.body) {
                    document.body.dataset.alterRail = railMode;
                    document.body.classList.toggle("o_alter_launcher_open", Boolean(state.launcherOpen));
                }
            }
        };

        if (mediaQuery?.addEventListener) {
            mediaQuery.addEventListener("change", (ev) => {
                state.reducedMotion = Boolean(ev.matches);
                refreshDom();
            });
        }

        const applyPayload = (data) => {
            if (!data || typeof data !== "object") {
                return;
            }
            const rawMode = data.theme_mode || data.ui_theme_mode || data.theme_preview;
            if (rawMode) {
                state.themeMode = normalizeThemeMode(rawMode);
                writeLocalTheme(state.themeMode);
            }
            if (data.lang || data.user_lang) {
                const l = String(data.lang || data.user_lang);
                state.lang = l;
                state.isFrench = l.toLowerCase().startsWith("fr");
            }
            if (data.animation_level) {
                state.animationLevel = data.animation_level;
            }
            if (data.company_id !== undefined) {
                state.companyId = Number(data.company_id || 0);
                syncBusCompanyChannel(state.companyId);
            }
            if (data.company_name) {
                state.companyName = String(data.company_name);
            }
            if (Array.isArray(data.allowed_companies)) {
                state.allowedCompanies = data.allowed_companies;
            }
            if (data.wa_unread_count !== undefined && data.wa_unread_count !== null) {
                state.waUnreadCount = Math.max(0, Number(data.wa_unread_count) || 0);
            }
            if (data.internal_unread_count !== undefined && data.internal_unread_count !== null) {
                state.internalUnreadCount = Math.max(0, Number(data.internal_unread_count) || 0);
            }
            if (data.can_view_whatsapp !== undefined) {
                state.canViewWhatsapp = Boolean(data.can_view_whatsapp);
            }
            if (data.can_view_financial !== undefined) {
                state.canViewFinancial = Boolean(data.can_view_financial);
            }
            if (Array.isArray(data.nav_routes) && data.nav_routes.length) {
                state.allowedNavItems = data.nav_routes;
            }
            if (Array.isArray(data.launcher_categories) && data.launcher_categories.length) {
                state.launcherCategories = data.launcher_categories;
            }
            state.loaded = true;
            refreshDom();
        };

        let loadPromise = null;
        let consecutivePollFailures = 0;
        const markReachable = () => {
            consecutivePollFailures = 0;
            if (state.erpUnreachable) {
                state.erpUnreachable = false;
            }
        };

        const isNetworkDisconnectError = (err) => {
            if (typeof navigator !== "undefined" && navigator.onLine === false) {
                return true;
            }
            if (!err) {
                return false;
            }
            if (err.data?.name || err.exceptionName) {
                return false;
            }
            const name = String(err.name || "");
            const msg = String(err.message || "").toLowerCase();
            return (
                name.includes("ConnectionLost") ||
                name.includes("NetworkError") ||
                msg.includes("failed to fetch") ||
                msg.includes("network") ||
                msg.includes("connection")
            );
        };

        const loadShellState = async (force = false) => {
            if (state.loaded && !force) {
                return state;
            }
            if (loadPromise && !force) {
                return loadPromise;
            }
            state.loading = true;
            loadPromise = (async () => {
                try {
                    const data = await orm.call("alter3d.user.dashboard", "rpc_get_shell_state", []);
                    markReachable();
                    applyPayload(data);
                } catch (err) {
                    if (isNetworkDisconnectError(err)) {
                        consecutivePollFailures += 1;
                        if (typeof navigator !== "undefined" && navigator.onLine === false) {
                            state.erpUnreachable = true;
                        }
                    }
                    // Fallback gracefully when called during bootstrap or restricted context
                    state.allowedNavItems = buildFallbackNavItems(menu);
                    state.launcherCategories = buildFallbackLauncherCategories(menu);
                    state.loaded = true;
                    refreshDom();
                } finally {
                    state.loading = false;
                    loadPromise = null;
                }
                return state;
            })();
            return loadPromise;
        };

        const setThemeMode = async (mode) => {
            const normalized = normalizeThemeMode(mode);
            const reqId = ++themeRequestSeq;
            state.themeMode = normalized;
            writeLocalTheme(normalized);
            refreshDom();
            env.bus.trigger("ALTER3D:THEME_CHANGED", {
                themeMode: state.themeMode,
                shellTone: state.shellTone,
                surfaceTone: state.surfaceTone,
            });
            try {
                const res = await orm.call("alter3d.user.dashboard", "rpc_set_theme_mode", [normalized]);
                if (reqId !== themeRequestSeq) {
                    return state.themeMode;
                }
                if (res && typeof res === "object") {
                    const savedMode = res.theme_mode || res.ui_theme_mode || res.theme_preview;
                    if (savedMode) {
                        state.themeMode = normalizeThemeMode(savedMode);
                        writeLocalTheme(state.themeMode);
                    }
                    if (res.animation_level) {
                        state.animationLevel = res.animation_level;
                    }
                    if (!state.loaded) {
                        applyPayload(res);
                    } else {
                        refreshDom();
                    }
                }
            } catch {
                // Local theme already applied and stored; avoid disrupting user navigation or open overlays
            }
            return state.themeMode;
        };

        const setLauncherViewState = (patch = {}) => {
            if (patch.query !== undefined) {
                state.launcherQuery = String(patch.query || "");
            }
            if (patch.categoryKey !== undefined) {
                state.launcherCategoryKey = patch.categoryKey ? String(patch.categoryKey) : null;
            }
            persistLauncherUiState({
                open: state.launcherOpen,
                query: state.launcherQuery,
                categoryKey: state.launcherCategoryKey,
            });
        };

        const setLanguage = async (langCode) => {
            const target = String(langCode || "").toLowerCase().startsWith("fr") ? "fr_FR" : "en_US";
            if (state.switchingLang || state.lang === target) {
                return;
            }
            state.switchingLang = true;
            try {
                await orm.call("alter3d.user.dashboard", "rpc_switch_user_language", [target]);
                state.lang = target;
                state.isFrench = target === "fr_FR";
                persistLauncherUiState({
                    open: state.launcherOpen,
                    query: state.launcherQuery,
                    categoryKey: state.launcherCategoryKey,
                });
                try {
                    if (state.launcherOpen) {
                        window.sessionStorage.setItem(LAUNCHER_RELOAD_FLAG_KEY, "1");
                    } else {
                        window.sessionStorage.removeItem(LAUNCHER_RELOAD_FLAG_KEY);
                    }
                } catch {
                    // Ignore
                }
                refreshDom();
                window.location.reload();
            } catch (err) {
                state.switchingLang = false;
                notification?.add?.(
                    err?.data?.message || err?.message || _t("Couldn’t save. Try again."),
                    {type: "danger"}
                );
            }
        };

        const setWaDisplayMode = (mode) => {
            const next = mode === "expanded" || mode === "minimized" ? mode : "dashboard";
            state.waDisplayMode = next;
            writeSessionWaMode(next);
            env.bus.trigger("ALTER3D:WA_STATE_CHANGED", {mode: next, unread: state.waUnreadCount});
        };

        const setWaUnreadCount = (count) => {
            state.waUnreadCount = Math.max(0, Number(count) || 0);
        };

        const setWaActiveThread = (threadKey) => {
            const val = threadKey ? String(threadKey) : null;
            state.waActiveThreadKey = val;
            try {
                if (val) {
                    window.sessionStorage.setItem(WA_ACTIVE_THREAD_STORAGE_KEY, val);
                } else {
                    window.sessionStorage.removeItem(WA_ACTIVE_THREAD_STORAGE_KEY);
                }
            } catch {
                // Ignore
            }
        };

        const getWaDraft = (threadKey) => {
            if (!threadKey) {
                return "";
            }
            return String(state.waDraftsByThread[String(threadKey)] || "");
        };

        const setWaDraft = (threadKey, text) => {
            if (!threadKey) {
                return;
            }
            const k = String(threadKey);
            const next = {...state.waDraftsByThread};
            if (text) {
                next[k] = String(text);
            } else {
                delete next[k];
            }
            state.waDraftsByThread = next;
            writeSessionJson(WA_DRAFTS_STORAGE_KEY, next);
        };

        const clearWaDraft = (threadKey) => setWaDraft(threadKey, "");

        const getWaScroll = (threadKey) => {
            if (!threadKey) {
                return 0;
            }
            return Number(state.waScrollByThread[String(threadKey)] || 0);
        };

        const setWaScroll = (threadKey, scrollTop) => {
            if (!threadKey) {
                return;
            }
            state.waScrollByThread = {
                ...state.waScrollByThread,
                [String(threadKey)]: Math.max(0, Number(scrollTop) || 0),
            };
        };

        const toggleRailExpanded = (forceState) => {
            const next = typeof forceState === "boolean" ? forceState : !state.railExpanded;
            state.railExpanded = next;
            writeLocalRailExpanded(next);
            refreshDom();
        };

        const setMobileRailOpen = (forceState) => {
            state.mobileRailOpen = typeof forceState === "boolean" ? forceState : !state.mobileRailOpen;
        };

        const toggleLauncher = (forceState) => {
            const next = typeof forceState === "boolean" ? forceState : !state.launcherOpen;
            state.launcherOpen = next;
            state.mobileRailOpen = false;
            persistLauncherUiState({
                open: state.launcherOpen,
                query: state.launcherQuery,
                categoryKey: state.launcherCategoryKey,
            });
            refreshDom();
            syncCanGoBack();
        };

        let shellMessagesPromise = null;
        const loadShellMessages = async (force = false) => {
            if (shellMessagesPromise && !force) {
                return shellMessagesPromise;
            }
            state.shellMessages.loading = true;
            shellMessagesPromise = (async () => {
                try {
                    const res = await orm.call("alter3d.user.dashboard", "rpc_get_shell_messages", []);
                    const norm = normalizeShellMessages(res, state.waUnreadCount);
                    state.waUnreadCount = norm.waUnreadCount;
                    state.internalUnreadCount = norm.internalUnreadCount;
                    state.shellMessages = {
                        ...norm,
                        loading: false,
                        lastFetchedAt: Date.now(),
                    };
                } catch {
                    state.shellMessages = {
                        ...state.shellMessages,
                        loading: false,
                    };
                } finally {
                    shellMessagesPromise = null;
                }
                return state.shellMessages;
            })();
            return shellMessagesPromise;
        };

        let lastPollAt = 0;
        let pollInFlight = false;
        const pollLiveSync = async (force = false) => {
            if (!state.loaded || state.switchingLang || pollInFlight) {
                return null;
            }
            if (!force && typeof document !== "undefined" && document.visibilityState !== "visible") {
                return null;
            }
            const now = Date.now();
            if (!force && now - lastPollAt < 6500) {
                return null;
            }
            pollInFlight = true;
            lastPollAt = now;
            try {
                const res = await orm.call("alter3d.user.dashboard", "rpc_poll_live_sync", []);
                markReachable();
                if (res && typeof res === "object") {
                    const prevWa = state.waUnreadCount;
                    const prevInt = state.internalUnreadCount;
                    if (res.wa_unread_count !== undefined && res.wa_unread_count !== null) {
                        state.waUnreadCount = Math.max(0, Number(res.wa_unread_count) || 0);
                    }
                    if (res.internal_unread_count !== undefined && res.internal_unread_count !== null) {
                        state.internalUnreadCount = Math.max(0, Number(res.internal_unread_count) || 0);
                    }
                    if (Array.isArray(res.whatsapp_items) || Array.isArray(res.internal_items)) {
                        const norm = normalizeShellMessages(res, state.waUnreadCount);
                        state.shellMessages = {
                            ...norm,
                            loading: false,
                            lastFetchedAt: Date.now(),
                        };
                    } else if (state.waUnreadCount !== prevWa || state.internalUnreadCount !== prevInt) {
                        loadShellMessages(true);
                    }
                    env.bus.trigger("ALTER3D:LIVE_SYNC", res);
                    env.bus.trigger("ALTER3D:LIVE_SYNC_PULSE", res);
                }
                return res;
            } catch (err) {
                if (isNetworkDisconnectError(err)) {
                    consecutivePollFailures += 1;
                    if (
                        (typeof navigator !== "undefined" && navigator.onLine === false) ||
                        consecutivePollFailures >= 2
                    ) {
                        state.erpUnreachable = true;
                    }
                }
                return null;
            } finally {
                pollInFlight = false;
            }
        };

        const retryConnection = async () => {
            consecutivePollFailures = 0;
            if (typeof navigator !== "undefined" && navigator.onLine === false) {
                state.erpUnreachable = true;
                return false;
            }
            await Promise.allSettled([loadShellState(true), pollLiveSync(true), loadShellMessages(true)]);
            return !state.erpUnreachable;
        };

        const markWhatsappReadFromShell = async (threadKey) => {
            const normalizedKey = threadKey ? String(threadKey) : "";
            if (!normalizedKey) {
                return false;
            }
            try {
                const res = await orm.call("alter3d.user.dashboard", "rpc_mark_whatsapp_read", [normalizedKey]);
                if (res && res.wa_unread_count !== undefined) {
                    state.waUnreadCount = Math.max(0, Number(res.wa_unread_count) || 0);
                }
                await loadShellMessages(true);
                return true;
            } catch {
                return false;
            }
        };

        const getHomeNavItem = () =>
            state.allowedNavItems.find((i) => {
                const k = String(i.key || i.value || i.id || "").toLowerCase();
                return i.is_home || k === "overview" || k === "workspace";
            }) || {
                key: "overview",
                label: _t("Overview"),
                action_xmlid: "alter3d_workspace_ui.action_alter3d_adjustable_workspace_client",
                is_home: true,
            };

        const computeCanGoBack = () => {
            if (state.launcherOpen) {
                return true;
            }
            if (findActiveOdooBackTarget()) {
                return true;
            }
            if (state.navHistoryStack.length > 1) {
                return true;
            }
            const curKey = String(state.activeRouteKey || "overview").toLowerCase();
            return curKey !== "overview" && curKey !== "workspace";
        };

        const syncCanGoBack = () => {
            state.canGoBack = computeCanGoBack();
            return state.canGoBack;
        };

        let suppressNextHistoryPush = false;
        let suppressHistoryTimer = 0;
        const armBackHistorySuppression = () => {
            suppressNextHistoryPush = true;
            if (suppressHistoryTimer && typeof window !== "undefined") {
                window.clearTimeout(suppressHistoryTimer);
            }
            if (typeof window !== "undefined") {
                suppressHistoryTimer = window.setTimeout(() => {
                    suppressNextHistoryPush = false;
                    suppressHistoryTimer = 0;
                }, 1400);
            }
        };

        const recordNavHistory = (entry, {replace = false} = {}) => {
            if (!entry || !entry.signature) {
                syncCanGoBack();
                return;
            }
            if (replace) {
                state.navHistoryStack = [entry];
                syncCanGoBack();
                return;
            }
            const stack = state.navHistoryStack;
            const top = stack.length ? stack[stack.length - 1] : null;
            if (top && top.signature === entry.signature) {
                stack[stack.length - 1] = {...top, ...entry, _fromOpenRoute: false};
                syncCanGoBack();
                return;
            }
            if (
                top &&
                top._fromOpenRoute &&
                !entry._fromOpenRoute &&
                ((top.key && entry.key && top.key === entry.key) ||
                    (top.action_id && entry.action_id && top.action_id === entry.action_id) ||
                    (top.action_xmlid && entry.action_xmlid && top.action_xmlid === entry.action_xmlid))
            ) {
                stack[stack.length - 1] = {...top, ...entry, _fromOpenRoute: false};
                syncCanGoBack();
                return;
            }
            if (
                top &&
                !entry._fromOpenRoute &&
                top.res_model &&
                top.res_model === entry.res_model &&
                top.view_type === "form" &&
                entry.view_type === "form" &&
                !top.res_id &&
                entry.res_id
            ) {
                stack[stack.length - 1] = {...top, ...entry};
                syncCanGoBack();
                return;
            }
            stack.push(entry);
            if (stack.length > NAV_HISTORY_MAX) {
                stack.splice(0, stack.length - NAV_HISTORY_MAX);
            }
            syncCanGoBack();
        };

        const openRoute = async (item, options = {}) => {
            if (!item) {
                return false;
            }
            if (!options?.bypassDirtyCheck && isActiveFormDirty(action?.currentController || null)) {
                state.dirtyLeavePrompt = {
                    targetKind: "route",
                    item,
                    resolving: false,
                    error: "",
                };
                return false;
            }
            preserveLauncherOnBootAction = false;
            state.launcherOpen = false;
            state.mobileRailOpen = false;
            state.launcherQuery = "";
            state.launcherCategoryKey = null;
            persistLauncherUiState({open: false, query: "", categoryKey: null});
            refreshDom();
            const key = item.key || item.value || item.id || "";
            if (key) {
                state.activeRouteKey = key;
            }
            if (!options?.skipHistoryPush) {
                const seedEntry = buildNavHistoryEntry(null, key, item, true);
                if (seedEntry) {
                    recordNavHistory(seedEntry, {replace: Boolean(options?.replaceHistory)});
                }
            } else {
                armBackHistorySuppression();
                syncCanGoBack();
            }
            const opts = {clearBreadcrumbs: true};
            const matchedApp = findMatchingRootApp(menu, item);
            try {
                if (item.menu_id && !item.action_id && !item.action_xmlid) {
                    await menu.selectMenu(Number(item.menu_id));
                    return true;
                }
                if (matchedApp && typeof menu.setCurrentMenu === "function") {
                    menu.setCurrentMenu(matchedApp);
                }
                if (item.action_id && Number(item.action_id) > 0) {
                    await action.doAction(Number(item.action_id), opts);
                    return true;
                }
                if (item.action_xmlid) {
                    await action.doAction(item.action_xmlid, opts);
                    return true;
                }
                if (matchedApp) {
                    await menu.selectMenu(matchedApp);
                    return true;
                }
                if (item.tag) {
                    await action.doAction({type: "ir.actions.client", tag: item.tag, target: "main"}, opts);
                    return true;
                }
            } catch (err) {
                notification?.add?.(
                    err?.data?.message || err?.message || _t("No results"),
                    {type: "warning"}
                );
            }
            return false;
        };

        const navigateToHistoryEntry = async (entry) => {
            if (!entry) {
                return openRoute(getHomeNavItem(), {bypassDirtyCheck: true, replaceHistory: true});
            }
            const k = String(entry.key || "").toLowerCase();
            if (k === "overview" || k === "workspace") {
                return openRoute(getHomeNavItem(), {bypassDirtyCheck: true, skipHistoryPush: true});
            }
            armBackHistorySuppression();
            try {
                if (entry.res_model && entry.view_type === "form" && Number(entry.res_id) > 0) {
                    await action.doAction({
                        type: "ir.actions.act_window",
                        res_model: entry.res_model,
                        res_id: Number(entry.res_id),
                        views: [[false, "form"]],
                        target: "current",
                    });
                    return true;
                }
                return openRoute(
                    {
                        key: entry.key,
                        action_id: entry.action_id,
                        action_xmlid: entry.action_xmlid,
                        tag: entry.tag,
                        menu_id: entry.menu_id,
                    },
                    {bypassDirtyCheck: true, skipHistoryPush: true}
                );
            } catch {
                return openRoute(getHomeNavItem(), {bypassDirtyCheck: true, replaceHistory: true});
            }
        };

        const canGoBack = () => computeCanGoBack();

        const goBack = async (options = {}) => {
            if (state.launcherOpen) {
                toggleLauncher(false);
                return true;
            }
            if (!options?.bypassDirtyCheck && isActiveFormDirty(action?.currentController || null)) {
                state.dirtyLeavePrompt = {
                    targetKind: "back",
                    item: null,
                    resolving: false,
                    error: "",
                };
                return false;
            }
            const nativeBackTarget = findActiveOdooBackTarget();
            if (nativeBackTarget instanceof HTMLElement) {
                if (state.navHistoryStack.length > 1) {
                    state.navHistoryStack.pop();
                }
                armBackHistorySuppression();
                syncCanGoBack();
                nativeBackTarget.click();
                return true;
            }
            if (state.navHistoryStack.length > 1) {
                state.navHistoryStack.pop();
                const prev = state.navHistoryStack[state.navHistoryStack.length - 1];
                syncCanGoBack();
                return navigateToHistoryEntry(prev);
            }
            const curKey = String(state.activeRouteKey || "overview").toLowerCase();
            if (curKey !== "overview" && curKey !== "workspace") {
                return openRoute(getHomeNavItem(), {bypassDirtyCheck: true, replaceHistory: true});
            }
            syncCanGoBack();
            return false;
        };

        const cancelDirtyLeave = () => {
            state.dirtyLeavePrompt = null;
        };

        const finishDirtyLeaveTarget = async (prompt, beforeCtrl = null) => {
            if (prompt?.targetKind === "back") {
                if (beforeCtrl && action?.currentController && action.currentController !== beforeCtrl) {
                    if (state.navHistoryStack.length > 1) {
                        state.navHistoryStack.pop();
                    }
                    syncCanGoBack();
                    return true;
                }
                return goBack({bypassDirtyCheck: true});
            }
            return openRoute(prompt?.item, {bypassDirtyCheck: true});
        };

        const confirmDirtyLeave = async (choice) => {
            const prompt = state.dirtyLeavePrompt;
            if (!prompt || prompt.resolving) {
                return false;
            }
            prompt.resolving = true;
            prompt.error = "";

            if (choice === "discard") {
                const beforeCtrl = action?.currentController || null;
                const formRoot = getActiveFormRoot();
                clearUserEditedForm(formRoot);
                const mainCtrl = getActiveMainFormController(formRoot);
                const cancelBtn = document.querySelector(
                    ".o_action_manager .o_form_view .o_form_button_cancel, " +
                        ".o_action_manager .o_control_panel .o_form_button_cancel, " +
                        ".o_form_view .o_form_button_cancel, " +
                        ".o_control_panel .o_form_button_cancel"
                );
                if (cancelBtn instanceof HTMLElement) {
                    cancelBtn.click();
                } else if (typeof mainCtrl?.model?.root?.discard === "function") {
                    try {
                        await mainCtrl.model.root.discard();
                    } catch {
                        // Ignore discard errors when leaving
                    }
                }
                let cleaned = await waitForFormClean(1500, 40, beforeCtrl);
                if (!cleaned && typeof mainCtrl?.model?.root?.discard === "function") {
                    try {
                        await mainCtrl.model.root.discard();
                    } catch {
                        // Ignore
                    }
                    clearUserEditedForm(getActiveFormRoot() || formRoot);
                    cleaned = await waitForFormClean(400, 40, beforeCtrl);
                }
                const postRoot = getActiveFormRoot() || formRoot;
                const stillRendererDirty = Boolean(
                    postRoot?.querySelector(".o_form_renderer.o_form_dirty, .o_form_status_indicator.o_dirty")
                );
                state.dirtyLeavePrompt = null;
                if (cleaned || !stillRendererDirty) {
                    return finishDirtyLeaveTarget(prompt, beforeCtrl);
                }
                return false;
            }

            if (choice === "save") {
                const formRoot = getActiveFormRoot();
                const currentCtrl = action?.currentController || null;
                const requiredMsg = state.isFrench
                    ? "Veuillez remplir les champs obligatoires en rouge avant d'enregistrer."
                    : "Fill all highlighted required fields before saving.";
                const saveFailedMsg = state.isFrench
                    ? "Impossible d'enregistrer le formulaire. Vérifiez les erreurs affichées."
                    : "Could not save the form. Check the displayed errors.";

                const activateInvalidNotebookTab = (rootEl) => {
                    if (!(rootEl instanceof HTMLElement)) {
                        return null;
                    }
                    const inactiveInvalidTab = rootEl.querySelector(
                        ".o_notebook .nav-link.o_page_invalid:not(.active)"
                    );
                    if (inactiveInvalidTab instanceof HTMLElement) {
                        inactiveInvalidTab.click();
                        return inactiveInvalidTab;
                    }
                    return rootEl.querySelector(".o_notebook .nav-link.o_page_invalid");
                };

                const focusInvalidWithTabSwitch = (rootEl, initialInvalid) => {
                    const invalidTab = activateInvalidNotebookTab(rootEl);
                    if (initialInvalid.length > 0) {
                        highlightAndFocusInvalidFields(rootEl, initialInvalid);
                    }
                    if (invalidTab) {
                        window.requestAnimationFrame(() => {
                            window.requestAnimationFrame(() => {
                                const freshRoot = getActiveFormRoot() || rootEl;
                                const freshInvalid = findInvalidOrEmptyRequiredFields(freshRoot);
                                if (freshInvalid.length > 0) {
                                    highlightAndFocusInvalidFields(freshRoot, freshInvalid);
                                }
                            });
                        });
                    }
                };

                const saveBtn = document.querySelector(
                    ".o_action_manager .o_form_view .o_form_button_save, " +
                        ".o_action_manager .o_control_panel .o_form_button_save, " +
                        ".o_form_view .o_form_button_save, " +
                        ".o_control_panel .o_form_button_save"
                );
                const isSaveDisabled = Boolean(
                    saveBtn instanceof HTMLElement &&
                        (saveBtn.disabled ||
                            saveBtn.hasAttribute("disabled") ||
                            saveBtn.classList.contains("disabled") ||
                            saveBtn.getAttribute("aria-disabled") === "true")
                );

                // Pre-save validation: refuse incomplete required fields, invalid tabs, or disabled save immediately (no 3.5s wait)
                const preInvalid = findInvalidOrEmptyRequiredFields(formRoot);
                const preHasInvalidTab = Boolean(formRoot?.querySelector(".o_notebook .nav-link.o_page_invalid"));
                if (preInvalid.length > 0 || preHasInvalidTab || !(saveBtn instanceof HTMLElement) || isSaveDisabled) {
                    state.dirtyLeavePrompt = null;
                    focusInvalidWithTabSwitch(formRoot, preInvalid);
                    const hasServerErr = hasServerErrorDialog() || countDangerNotifications() > 0;
                    if (!hasServerErr || preInvalid.length > 0 || preHasInvalidTab) {
                        notification?.add?.(
                            preInvalid.length > 0 || preHasInvalidTab || isSaveDisabled ? requiredMsg : saveFailedMsg,
                            {type: "warning"}
                        );
                    }
                    return false;
                }

                const prevDangerCount = countDangerNotifications();
                saveBtn.click();

                const saveRes = await waitForFormSaveResult(formRoot, prevDangerCount, currentCtrl, 3500, 60);
                const postFormRoot = getActiveFormRoot() || formRoot;
                const postInvalid = findInvalidOrEmptyRequiredFields(postFormRoot);
                const postHasInvalidTab = Boolean(postFormRoot?.querySelector(".o_notebook .nav-link.o_page_invalid"));
                const hasInvalidNodes = Boolean(postFormRoot?.querySelector(".o_field_invalid")) || postHasInvalidTab;
                const hasErrorDialog = hasServerErrorDialog();
                const hasDangerNotif = hasNewDangerNotification(prevDangerCount);
                const stillDirty = isActiveFormDirty(action?.currentController || currentCtrl);

                if (
                    !saveRes.ok ||
                    stillDirty ||
                    postInvalid.length > 0 ||
                    hasInvalidNodes ||
                    hasDangerNotif ||
                    hasErrorDialog
                ) {
                    state.dirtyLeavePrompt = null;
                    if (postInvalid.length > 0 || hasInvalidNodes) {
                        focusInvalidWithTabSwitch(postFormRoot, postInvalid);
                        notification?.add?.(requiredMsg, {type: "warning"});
                    } else if (!hasErrorDialog && !hasDangerNotif) {
                        notification?.add?.(saveFailedMsg, {type: "warning"});
                    }
                    return false;
                }

                clearUserEditedForm(postFormRoot);
                state.dirtyLeavePrompt = null;
                return finishDirtyLeaveTarget(prompt, null);
            }

            state.dirtyLeavePrompt = null;
            return false;
        };

        const openWhatsAppThreadFromShell = async (threadKey = null) => {
            const normalizedKey = threadKey ? String(threadKey) : null;
            if (normalizedKey) {
                setWaActiveThread(normalizedKey);
                if (state._waControllerStore && typeof state._waControllerStore === "object") {
                    state._waControllerStore.activeThreadId = normalizedKey;
                }
                try {
                    const raw = window.sessionStorage.getItem("alter3d_wa_controller_v1");
                    const parsed = raw ? JSON.parse(raw) : {};
                    if (parsed && typeof parsed === "object") {
                        parsed.activeThreadId = normalizedKey;
                        window.sessionStorage.setItem("alter3d_wa_controller_v1", JSON.stringify(parsed));
                    }
                } catch {
                    // Ignore storage errors
                }
                orm.call("alter3d.user.dashboard", "rpc_mark_whatsapp_read", [normalizedKey])
                    .then((res) => {
                        if (res && res.wa_unread_count !== undefined) {
                            state.waUnreadCount = Math.max(0, Number(res.wa_unread_count) || 0);
                        }
                        loadShellMessages(true);
                    })
                    .catch(() => {});
            }

            if (state.activeRouteKey !== "overview" || state.launcherOpen) {
                const home = state.allowedNavItems.find((i) => i.is_home || i.key === "overview") || {
                    key: "overview",
                    action_xmlid: "alter3d_workspace_ui.action_alter3d_adjustable_workspace_client",
                    is_home: true,
                };
                const navigated = await openRoute(home);
                if (!navigated) {
                    return false;
                }
                await Promise.resolve();
                await new Promise((resolve) => window.setTimeout(resolve, 60));
            }
            setWaDisplayMode("expanded");
            env.bus.trigger("ALTER3D:WA_RESTORE", {mode: "expanded", threadKey: normalizedKey});
            if (normalizedKey) {
                env.bus.trigger("ALTER3D:WA_OPEN_THREAD", {
                    threadKey: normalizedKey,
                    threadId: normalizedKey,
                    id: normalizedKey,
                });
            }
            return true;
        };

        const openInternalMessageFromShell = async (item) => {
            const target = {
                key: "discuss",
                action_xmlid: "mail.action_discuss",
            };
            const navigated = await openRoute(target);
            if (!navigated) {
                return false;
            }
            const channelId = Number(item?.channel_id || item?.res_id || 0);
            if (channelId > 0) {
                try {
                    await action.doAction("mail.action_discuss", {
                        additionalContext: {active_id: `discuss.channel_${channelId}`},
                    });
                } catch {
                    // Already navigated to Discuss
                }
            }
            return true;
        };

        const restoreWhatsAppFromShell = async () => openWhatsAppThreadFromShell(state.waActiveThreadKey);

        const syncRouteFromController = ({recordHistory = false} = {}) => {
            const ctrl = action?.currentController;
            if (!ctrl?.action) {
                syncCanGoBack();
                return;
            }
            const inferred = inferRouteKeyFromAction(ctrl.action, state.allowedNavItems);
            if (inferred !== undefined) {
                state.activeRouteKey = inferred;
            }
            // Keep menuService currentApp aligned so AlterAppSubNav always displays the active app's sections
            const matchedApp = findMatchingRootApp(menu, {key: inferred, action_id: ctrl.action.id}, ctrl.action);
            if (matchedApp && menu.getCurrentApp?.()?.id !== matchedApp.id && typeof menu.setCurrentMenu === "function") {
                menu.setCurrentMenu(matchedApp);
            }
            if (recordHistory) {
                const navEntry = buildNavHistoryEntry(ctrl, inferred, null, false);
                if (suppressNextHistoryPush) {
                    suppressNextHistoryPush = false;
                    if (suppressHistoryTimer && typeof window !== "undefined") {
                        window.clearTimeout(suppressHistoryTimer);
                        suppressHistoryTimer = 0;
                    }
                    if (navEntry) {
                        if (state.navHistoryStack.length) {
                            state.navHistoryStack[state.navHistoryStack.length - 1] = navEntry;
                        } else {
                            state.navHistoryStack = [navEntry];
                        }
                    }
                } else if (navEntry) {
                    recordNavHistory(navEntry);
                }
            }
            syncCanGoBack();
        };

        const OVERVIEW_CRUMB_LABELS = new Set([
            "vue d'ensemble",
            "vue d\u2019ensemble",
            "overview",
            "opérations",
            "operations",
            "alter 3d print",
        ]);

        const stripOverviewRootBreadcrumb = () => {
            if (typeof document === "undefined") {
                return;
            }
            const run = () => {
                const cps = document.querySelectorAll(".o_control_panel");
                for (const cp of cps) {
                    const lastCrumb = cp.querySelector(".o_last_breadcrumb_item");
                    if (!lastCrumb) {
                        continue;
                    }
                    const items = Array.from(
                        cp.querySelectorAll(".o_breadcrumb .breadcrumb-item:not(.active):not(.o_last_breadcrumb_item)")
                    );
                    for (const li of items) {
                        const txt = String(li.textContent || "").trim().toLowerCase();
                        if (OVERVIEW_CRUMB_LABELS.has(txt)) {
                            li.classList.add("o_alter_hidden_root_crumb");
                        }
                    }
                    const ols = cp.querySelectorAll(".o_breadcrumb ol.breadcrumb");
                    for (const ol of ols) {
                        const visibleLi = Array.from(ol.children).some(
                            (child) => !child.classList.contains("o_alter_hidden_root_crumb")
                        );
                        ol.classList.toggle("d-none", !visibleLi);
                    }
                }
            };
            run();
            if (typeof window !== "undefined") {
                window.requestAnimationFrame(run);
            }
        };

        env.bus.addEventListener("ACTION_MANAGER:UI-UPDATED", () => {
            try {
                title?.setParts?.({zopenerp: "Alter 3D Print"});
            } catch {
                // Ignore
            }
            if (preserveLauncherOnBootAction) {
                preserveLauncherOnBootAction = false;
            } else if (state.launcherOpen) {
                state.launcherOpen = false;
                persistLauncherUiState({
                    open: false,
                    query: state.launcherQuery,
                    categoryKey: state.launcherCategoryKey,
                });
                refreshDom();
            }
            syncRouteFromController({recordHistory: true});
            stripOverviewRootBreadcrumb();
        });

        env.bus.addEventListener("MENUS:APP-CHANGED", () => {
            syncRouteFromController({recordHistory: false});
        });

        if (typeof window !== "undefined") {
            window.addEventListener("popstate", () => {
                if (state.launcherOpen) {
                    state.launcherOpen = false;
                    persistLauncherUiState({
                        open: false,
                        query: state.launcherQuery,
                        categoryKey: state.launcherCategoryKey,
                    });
                    refreshDom();
                }
                window.setTimeout(syncRouteFromController, 40);
            });
        }

        const applyUserProfile = (prof) => {
            if (!prof || typeof prof !== "object") {
                return;
            }
            const uid = Number(prof.user_id || state.userProfile.userId || user?.userId || 0);
            state.userProfile = {
                userId: uid,
                partnerId: Number(prof.partner_id || state.userProfile.partnerId || 0),
                displayName: String(prof.display_name || user?.name || ""),
                login: String(prof.login || user?.login || ""),
                email: String(prof.email || ""),
                hasCustomImage: Boolean(prof.has_custom_image),
                imageDataUrl: String(prof.image_data_url || ""),
                avatarUrl: String(
                    prof.image_data_url ||
                        prof.avatar_url ||
                        (uid ? `/web/image/res.users/${uid}/avatar_128` : "/web/static/img/placeholder.png")
                ),
            };
            if (Array.isArray(prof.allowed_companies) && prof.allowed_companies.length) {
                state.allowedCompanies = prof.allowed_companies;
            }
            if (prof.company_id) {
                state.companyId = Number(prof.company_id);
            }
            if (prof.company_name) {
                state.companyName = String(prof.company_name);
            }
        };

        const loadUserProfile = async () => {
            try {
                const prof = await orm.call("res.users", "alter3d_get_my_profile", []);
                applyUserProfile(prof);
                return state.userProfile;
            } catch {
                return state.userProfile;
            }
        };

        const updateUserProfile = async (displayName = null, imageBase64 = null) => {
            const prof = await orm.call("res.users", "alter3d_update_my_profile", [displayName, imageBase64]);
            applyUserProfile(prof);
            env.bus.trigger("ALTER3D:PROFILE_UPDATED", state.userProfile);
            return state.userProfile;
        };

        let notificationsPromise = null;
        const loadShellNotifications = async (force = false) => {
            if (notificationsPromise && !force) {
                return notificationsPromise;
            }
            state.shellNotifications.loading = true;
            notificationsPromise = (async () => {
                try {
                    const res = await orm.call("res.users", "alter3d_get_my_notifications", []);
                    state.shellNotifications = {
                        items: Array.isArray(res?.items) ? res.items : [],
                        unreadCount: Math.max(0, Number(res?.unread_count || 0) || 0),
                        loading: false,
                        lastFetchedAt: Date.now(),
                    };
                } catch {
                    state.shellNotifications = {
                        ...state.shellNotifications,
                        loading: false,
                    };
                } finally {
                    notificationsPromise = null;
                }
                return state.shellNotifications;
            })();
            return notificationsPromise;
        };

        const markNotificationsRead = async () => {
            try {
                const res = await orm.call("res.users", "alter3d_mark_notifications_read", []);
                state.shellNotifications = {
                    items: Array.isArray(res?.items) ? res.items : [],
                    unreadCount: Math.max(0, Number(res?.unread_count || 0) || 0),
                    loading: false,
                    lastFetchedAt: Date.now(),
                };
            } catch {
                // Ignore
            }
            return state.shellNotifications;
        };

        const switchCompany = (companyId) => {
            const targetId = Number(companyId || 0);
            if (!targetId || targetId === Number(state.companyId)) {
                return;
            }
            if (typeof user?.activateCompanies === "function") {
                user.activateCompanies([targetId]);
            }
        };

        // Kick off non-blocking shell state bootstrap + profile + notifications + shell messages
        loadShellState(false).then(() => {
            loadUserProfile();
            loadShellMessages(false);
            loadShellNotifications(false);
        });

        let busRefreshTimer = 0;
        if (bus_service?.subscribe) {
            try {
                bus_service.subscribe("alter3d_wa_update", (payload) => {
                    if (payload && payload.wa_unread_count !== undefined && payload.wa_unread_count !== null) {
                        state.waUnreadCount = Math.max(0, Number(payload.wa_unread_count) || 0);
                    }
                    if (busRefreshTimer) {
                        window.clearTimeout(busRefreshTimer);
                    }
                    busRefreshTimer = window.setTimeout(() => {
                        busRefreshTimer = 0;
                        loadShellMessages(true);
                        const syncEv = payload || {};
                        env.bus.trigger("ALTER3D:LIVE_SYNC", syncEv);
                        env.bus.trigger("ALTER3D:LIVE_SYNC_PULSE", syncEv);
                    }, 350);
                });
                bus_service.start?.();
            } catch {
                // Ignore if bus_service is unavailable in isolated test environment
            }
        }

        if (typeof window !== "undefined") {
            window.setInterval(() => {
                pollLiveSync(false);
            }, 8000);
            window.addEventListener("offline", () => {
                state.erpUnreachable = true;
            });
            window.addEventListener("online", () => {
                retryConnection();
            });
            if (typeof document !== "undefined") {
                const trackFormEdit = (ev) => {
                    const target = ev.target;
                    if (!isEditableMainFormTarget(target)) {
                        return;
                    }
                    const formView = target.closest(".o_action_manager .o_form_view");
                    if (formView instanceof HTMLElement) {
                        markUserEditedForm(formView, action?.currentController || null);
                    }
                };
                document.addEventListener("input", trackFormEdit, true);
                document.addEventListener("change", trackFormEdit, true);
                document.addEventListener(
                    "click",
                    (ev) => {
                        const target = ev.target;
                        if (target instanceof Element && target.closest(".o_form_button_cancel")) {
                            clearUserEditedForm(getActiveFormRoot());
                        }
                    },
                    true
                );
                document.addEventListener("visibilitychange", () => {
                    if (document.visibilityState === "visible") {
                        pollLiveSync(false);
                    }
                });
            }
        }

        return {
            state,
            loadShellState,
            loadShellMessages,
            loadUserProfile,
            updateUserProfile,
            loadShellNotifications,
            markNotificationsRead,
            switchCompany,
            pollLiveSync,
            retryConnection,
            markWhatsappReadFromShell,
            setThemeMode,
            setLanguage,
            setWaDisplayMode,
            setWaUnreadCount,
            setWaActiveThread,
            getWaDraft,
            setWaDraft,
            clearWaDraft,
            getWaScroll,
            setWaScroll,
            restoreWhatsAppFromShell,
            openWhatsAppThreadFromShell,
            openInternalMessageFromShell,
            cancelDirtyLeave,
            confirmDirtyLeave,
            toggleRailExpanded,
            setMobileRailOpen,
            toggleLauncher,
            setLauncherViewState,
            openRoute,
            canGoBack,
            goBack,
            syncFromWorkspacePayload: applyPayload,
            isMotionReduced: () => Boolean(state.reducedMotion || state.animationLevel === "none"),
        };
    },
};

registry.category("services").add("alter3d_ui_state", alterUiStateService);
