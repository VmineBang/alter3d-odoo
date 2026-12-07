/* License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl-3.0). */

import {Component, onMounted, onPatched, onWillUnmount, useRef, useState} from "@odoo/owl";
import {useBus, useService} from "@web/core/utils/hooks";
import {_t} from "@web/core/l10n/translation";

const ROUTE_LABEL_FALLBACK = {
    overview: () => _t("Overview"),
    workshop: () => _t("Workshop"),
    discuss: () => _t("Discuss"),
    customers: () => _t("Customers"),
    sales: () => _t("Sales"),
    purchases: () => _t("Purchases"),
    expenses: () => _t("Expenses"),
    inventory: () => _t("Inventory"),
    shipping: () => _t("Shipping"),
    pieces: () => _t("Client pieces"),
};

const DAILY_ROUTE_SUBITEMS = {
    workshop: [
        {
            key: "print_queue",
            labelFr: "File d'impression",
            labelEn: "Print Queue",
            menuXmlids: ["alter3d_printer_hub.menu_alter3d_printer_queue_board"],
            fallbackKey: "printers",
        },
        {
            key: "print_jobs",
            labelFr: "Travaux 3D",
            labelEn: "Print Jobs",
            menuXmlids: ["alter3d_print_engine.menu_alter3d_print_jobs"],
            fallbackKey: "print",
        },
        {
            key: "printers",
            labelFr: "Imprimantes",
            labelEn: "Printers",
            menuXmlids: ["alter3d_printer_hub.menu_alter3d_printer_fleet"],
            fallbackKey: "printers",
        },
        {
            key: "spools",
            labelFr: "Bobines",
            labelEn: "Spools",
            menuXmlids: ["alter3d_filament.menu_alter3d_filament_spools"],
            fallbackKey: "filament",
        },
        {
            key: "molds",
            labelFr: "Moules",
            labelEn: "Molds",
            menuXmlids: ["alter3d_molds.menu_alter3d_mold_jobs"],
            fallbackKey: "molds",
        },
        {
            key: "maintenance",
            labelFr: "Maintenance",
            labelEn: "Maintenance",
            menuXmlids: ["alter3d_maintenance.menu_alter3d_machine_requests"],
            fallbackKey: "maintenance",
        },
    ],
    discuss: [
        {
            key: "whatsapp",
            labelFr: "WhatsApp",
            labelEn: "WhatsApp",
            requiresWhatsapp: true,
            menuXmlids: [
                "alter3d_workspace_ui.menu_alter3d_whatsapp_web",
                "alter3d_whatsapp.menu_alter3d_whatsapp_messages",
            ],
            fallbackKey: "whatsapp",
        },
        {
            key: "social_inbox",
            labelFr: "Messages Réseaux",
            labelEn: "Social Inbox",
            menuXmlids: [
                "alter3d_social_hub.menu_alter3d_social_comments",
                "alter3d_social_hub.menu_alter3d_social_accounts",
            ],
            fallbackKey: "social",
        },
        {
            key: "welcome_cards",
            labelFr: "Fiches Bienvenue",
            labelEn: "Welcome Cards",
            menuXmlids: ["alter3d_whatsapp.menu_alter3d_whatsapp_onboarding"],
        },
        {
            key: "alerts",
            labelFr: "Alertes",
            labelEn: "Alerts",
            menuXmlids: ["alter3d_whatsapp.menu_alter3d_owner_alerts"],
        },
        {
            key: "team_chat",
            labelFr: "Discussion équipe",
            labelEn: "Team Chat",
            menuXmlids: ["mail.menu_root_discuss", "mail.main_menu_discuss"],
            fallbackKey: "discuss",
        },
    ],
    customers: [
        {
            key: "customers",
            labelFr: "Clients",
            labelEn: "Customers",
            menuXmlids: [
                "alter3d_contacts.menu_alter3d_customers",
                "contacts.res_partner_menu_contacts",
            ],
            fallbackKey: "contacts",
        },
        {
            key: "suppliers",
            labelFr: "Fournisseurs",
            labelEn: "Suppliers",
            menuXmlids: [
                "alter3d_contacts.menu_alter3d_suppliers",
                "purchase.menu_procurement_management_supplier_name",
            ],
            fallbackKey: "purchase",
        },
    ],
    sales: [
        {
            key: "quotations",
            labelFr: "Devis",
            labelEn: "Quotations",
            menuXmlids: ["sale.menu_sale_quotations"],
            fallbackKey: "sales",
        },
        {
            key: "orders",
            labelFr: "Commandes",
            labelEn: "Orders",
            menuXmlids: ["sale.menu_sale_order"],
        },
        {
            key: "delivery_notes",
            labelFr: "Bons de Livraison",
            labelEn: "Delivery Notes",
            menuXmlids: ["alter3d_sales.menu_alter3d_bon_livraison"],
        },
        {
            key: "payments",
            labelFr: "Paiements",
            labelEn: "Payments",
            menuXmlids: ["alter3d_sales.menu_alter3d_sale_payments"],
            fallbackKey: "invoicing",
        },
        {
            key: "invoices",
            labelFr: "Factures",
            labelEn: "Invoices",
            requiresFinancial: true,
            menuXmlids: ["account.menu_action_move_out_invoice_type"],
            fallbackKey: "invoices",
        },
    ],
    purchases: [
        {
            key: "purchase_orders",
            labelFr: "Commandes d'achat",
            labelEn: "Purchase Orders",
            menuXmlids: [
                "purchase.menu_purchase_rfq",
                "purchase.menu_purchase_form_action",
                "alter3d_finance.menu_alter3d_achats_bc_receptions",
            ],
            fallbackKey: "purchases",
        },
        {
            key: "suppliers",
            labelFr: "Fournisseurs",
            labelEn: "Suppliers",
            menuXmlids: [
                "alter3d_contacts.menu_alter3d_suppliers",
                "purchase.menu_procurement_management_supplier_name",
            ],
            fallbackKey: "purchase",
        },
    ],
    expenses: [
        {
            key: "workshop_expenses",
            labelFr: "Charges & Reçus",
            labelEn: "Expenses",
            requiresFinancial: true,
            menuXmlids: ["alter3d_finance.menu_alter3d_workshop_expenses"],
            fallbackKey: "expenses",
        },
        {
            key: "petty_cash",
            labelFr: "Petite caisse",
            labelEn: "Petty Cash",
            requiresFinancial: true,
            menuXmlids: ["alter3d_finance.menu_alter3d_petty_cash"],
            fallbackKey: "finance",
        },
    ],
    inventory: [
        {
            key: "products",
            labelFr: "Produits",
            labelEn: "Products",
            menuXmlids: [
                "stock.menu_product_variant_config_stock",
                "sale.menu_product_template_action",
            ],
            fallbackKey: "products",
        },
        {
            key: "spools",
            labelFr: "Bobines",
            labelEn: "Spools",
            menuXmlids: ["alter3d_filament.menu_alter3d_filament_spools"],
            fallbackKey: "filament",
        },
        {
            key: "transfers",
            labelFr: "Transferts",
            labelEn: "Transfers",
            menuXmlids: [
                "alter3d_inventory.menu_alter3d_stock_request",
                "stock.in_picking",
                "stock.stock_picking_type_menu",
            ],
            fallbackKey: "inventory",
        },
        {
            key: "replenishment",
            labelFr: "Réapprovisionnement",
            labelEn: "Replenishment",
            menuXmlids: ["stock.menu_reordering_rules_replenish"],
        },
        {
            key: "inventory_count",
            labelFr: "Inventaire",
            labelEn: "Inventory Count",
            menuXmlids: ["stock.menu_action_inventory_tree"],
        },
    ],
    shipping: [
        {
            key: "shipments",
            labelFr: "Colis Yalidine",
            labelEn: "Yalidine Parcels",
            menuXmlids: ["alter3d_shipping.menu_alter3d_shipments"],
            fallbackKey: "shipping",
        },
        {
            key: "handover",
            labelFr: "Retraits comptoir",
            labelEn: "Counter Pickups",
            menuXmlids: ["alter3d_print_engine.menu_alter3d_print_handovers"],
            fallbackKey: "handover",
        },
    ],
    pieces: [],
};

const SUPPRESSED_SUBNAV_APP_XMLIDS = new Set([
    "alter3d_workspace_ui.menu_alter3d_workspace_home_root",
    "alter3d_print_engine.menu_alter3d_print_engine_root",
    "alter3d_printer_hub.menu_alter3d_printers_root",
    "alter3d_molds.menu_alter3d_molds_root",
    "alter3d_filament.menu_alter3d_filaments_root",
    "alter3d_shipping.menu_alter3d_shipping_root",
    "alter3d_documents.menu_alter3d_documents_root",
    "alter3d_files.menu_alter3d_files_root",
    "alter3d_maintenance.menu_alter3d_maintenance_root",
    "alter3d_whatsapp.menu_alter3d_whatsapp_root",
    "alter3d_social_hub.menu_alter3d_social_hub_root",
    "alter3d_ai_copilot.menu_alter3d_ai_copilot_root",
    "alter3d_finance.menu_alter3d_finance_root",
    "alter3d_security.menu_alter3d_governance_root",
    "alter3d_analytics.menu_alter3d_analytics_root",
    "alter3d_ops_hardening.menu_alter3d_ops_hardening_root",
    "alter3d_ecommerce.menu_alter3d_ecommerce_root",
    "alter3d_landing_cod.menu_alter3d_landing_cod_root",
    "alter3d_candles.menu_alter3d_candles_root",
    "alter3d_sales.menu_alter3d_sales_root",
    "mail.menu_root_discuss",
    "contacts.menu_contacts",
    "sale.sale_menu_root",
    "purchase.menu_purchase_root",
    "stock.menu_stock_root",
    "account.menu_finance",
    "maintenance.menu_maintenance_title",
    "base.menu_administration",
    "base.menu_management",
]);

const HIDDEN_TECHNICAL_SECTION_RE =
    /^(configuration|param[èe]tres|technique|technical|analyse|reporting|rapports)$/i;

const ROUTE_ICON_PATHS = {
    __apps__: [
        "M4 4h6.5v6.5H4z",
        "M13.5 4H20v6.5h-6.5z",
        "M4 13.5h6.5V20H4z",
        "M13.5 13.5H20V20h-6.5z",
    ],
    overview: [
        "M3 9.5L12 3l9 6.5V20a1 1 0 0 1-1 1h-5.5v-6.5h-5V21H4a1 1 0 0 1-1-1z",
    ],
    workshop: [
        "M6 4h12v3H6z",
        "M9 7v4l3 3 3-3V7",
        "M5 17h14v3H5z",
        "M8 14h8",
    ],
    discuss: [
        "M21 11.5a8.38 8.38 0 0 1-.9 3.8 8.5 8.5 0 0 1-7.6 4.7 8.38 8.38 0 0 1-3.8-.9L3 21l1.9-5.7a8.38 8.38 0 0 1-.9-3.8 8.5 8.5 0 0 1 4.7-7.6 8.38 8.38 0 0 1 3.8-.9h.5a8.48 8.48 0 0 1 8 8z",
    ],
    customers: [
        "M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2",
        "M9 11a4 4 0 1 0 0-8 4 4 0 0 0 0 8z",
        "M22 21v-2a4 4 0 0 0-3-3.87",
        "M16 3.13a4 4 0 0 1 0 7.75",
    ],
    sales: [
        "M20.59 13.41l-7.17 7.17a2 2 0 0 1-2.83 0L2 12V2h10l8.59 8.59a2 2 0 0 1 0 2.82z",
        "M7 7h.01",
    ],
    purchases: [
        "M6 2L3 6v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2V6l-3-4z",
        "M3 6h18",
        "M16 10a4 4 0 0 1-8 0",
    ],
    expenses: [
        "M5 3h14a1 1 0 0 1 1 1v17l-3.5-2-3.5 2-3.5-2L6 21V4a1 1 0 0 1-1-1z",
        "M9 9h6",
        "M9 13h6",
    ],
    inventory: [
        "M21 16V8a2 2 0 0 0-1-1.73l-7-4a2 2 0 0 0-2 0l-7 4A2 2 0 0 0 3 8v8a2 2 0 0 0 1 1.73l7 4a2 2 0 0 0 2 0l7-4A2 2 0 0 0 21 16z",
        "M3.27 6.96L12 12.01l8.73-5.05",
        "M12 22.08V12",
    ],
    shipping: [
        "M1 3h15v13H1z",
        "M16 8h4l3 3v5h-7z",
        "M5.5 21a2.5 2.5 0 1 0 0-5 2.5 2.5 0 0 0 0 5z",
        "M18.5 21a2.5 2.5 0 1 0 0-5 2.5 2.5 0 0 0 0 5z",
    ],
    pieces: [
        "M22 19a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h5l2 3h9a2 2 0 0 1 2 2z",
        "M8 13h8",
        "M8 17h5",
    ],
    default: [
        "M12 2a10 10 0 1 0 10 10A10 10 0 0 0 12 2z",
        "M12 8v8",
        "M8 12h8",
    ],
};

function iconPathsFor(key) {
    const norm = String(key || "").toLowerCase();
    return ROUTE_ICON_PATHS[norm] || ROUTE_ICON_PATHS.default;
}

function flattenSectionChildren(children = []) {
    const out = [];
    for (const child of children) {
        if (!child) {
            continue;
        }
        const grand = Array.isArray(child.childrenTree) ? child.childrenTree : [];
        if (grand.length) {
            out.push({
                id: child.id,
                xmlid: child.xmlid || "",
                name: child.name,
                isGroupHeader: true,
                menu: child,
            });
            for (const leaf of grand) {
                const great = Array.isArray(leaf.childrenTree) ? leaf.childrenTree : [];
                if (great.length) {
                    out.push({
                        id: leaf.id,
                        xmlid: leaf.xmlid || "",
                        name: leaf.name,
                        isGroupHeader: true,
                        menu: leaf,
                    });
                    for (const deep of great) {
                        out.push({
                            id: deep.id,
                            xmlid: deep.xmlid || "",
                            name: deep.name,
                            isGroupHeader: false,
                            menu: deep,
                        });
                    }
                } else {
                    out.push({
                        id: leaf.id,
                        xmlid: leaf.xmlid || "",
                        name: leaf.name,
                        isGroupHeader: false,
                        menu: leaf,
                    });
                }
            }
        } else {
            out.push({
                id: child.id,
                xmlid: child.xmlid || "",
                name: child.name,
                isGroupHeader: false,
                menu: child,
            });
        }
    }
    return out;
}

const DOCK_MAX_SCALE = 1.15;
const DOCK_DISTANCE = 112;

export class AlterLateralRail extends Component {
    setup() {
        this.uiState = useService("alter3d_ui_state");
        this.sharedState = useState(this.uiState.state);
        this.menuService = useService("menu");

        this.railRef = useRef("rail");
        this.listRef = useRef("routeList");
        this.glideRef = useRef("glide");

        this.state = useState({
            openRouteKey: null,
            flyoutRouteKey: null,
            routeFlyoutStyle: "",
            openSectionId: null,
            flyoutStyle: "",
            rev: 0,
            hoveredIndex: -1,
        });

        this._triggerBtn = null;
        this._wasMobileOpen = false;
        this._flyoutCloseTimer = 0;
        this._mounted = false;
        this._raf = 0;
        this._spotRaf = 0;
        this._pendingSpot = null;
        this._ro = null;
        this._phys = {
            pointerInside: false,
            pointerY: 0,
            scales: new Map(),
            glideTop: 0,
            glideHeight: 0,
            glideVTop: 0,
            glideVH: 0,
            glideAlpha: 0,
            glideInit: false,
            last: 0,
        };

        useBus(this.env.bus, "MENUS:APP-CHANGED", () => {
            this.state.openSectionId = null;
            this.state.flyoutRouteKey = null;
            this.state.rev += 1;
        });

        useBus(this.env.bus, "ACTION_MANAGER:UI-UPDATED", () => {
            this.state.openSectionId = null;
            this.state.flyoutRouteKey = null;
            this.state.rev += 1;
        });

        this._onDocPointerDown = (ev) => {
            const target = ev.target;
            if (!(target instanceof Element)) {
                return;
            }
            if (
                (this.state.openSectionId || this.state.flyoutRouteKey) &&
                !this.isExpandedEffective &&
                !target.closest(".alter-lateral-rail") &&
                !target.closest(".alter-rail-flyout")
            ) {
                this.state.openSectionId = null;
                this.state.flyoutRouteKey = null;
            }
        };

        this._onDocKeyDown = (ev) => {
            if (ev.key !== "Escape") {
                return;
            }
            if (this.state.flyoutRouteKey || this.state.openSectionId) {
                ev.preventDefault();
                this.state.flyoutRouteKey = null;
                this.state.openSectionId = null;
                this._triggerBtn?.focus?.();
                return;
            }
            if (this.sharedState.mobileRailOpen) {
                ev.preventDefault();
                this.onCloseMobileDrawer(true);
            }
        };

        this._onResize = () => {
            if (window.innerWidth > 840 && this.sharedState.mobileRailOpen) {
                this.uiState.setMobileRailOpen(false);
            }
            this.state.flyoutRouteKey = null;
            this._wakePhysics();
        };

        onMounted(() => {
            this._mounted = true;
            document.body?.classList.add("o_alter_rail_mounted");
            document.addEventListener("pointerdown", this._onDocPointerDown);
            document.addEventListener("keydown", this._onDocKeyDown);
            window.addEventListener("resize", this._onResize, {passive: true});
            if (typeof ResizeObserver !== "undefined" && this.listRef.el) {
                this._ro = new ResizeObserver(() => this._wakePhysics());
                this._ro.observe(this.listRef.el);
            }
            document.fonts?.ready?.then(() => this._wakePhysics()).catch(() => {});
            this._wakePhysics();
        });

        onPatched(() => {
            const nowOpen = this.isMobileOpen;
            if (nowOpen && !this._wasMobileOpen) {
                window.requestAnimationFrame(() => {
                    const closeBtn = this.railRef.el?.querySelector('[data-testid="rail-mobile-close-btn"]');
                    closeBtn?.focus?.({preventScroll: true});
                });
            }
            this._wasMobileOpen = nowOpen;
            this._wakePhysics();
        });

        onWillUnmount(() => {
            this._mounted = false;
            document.body?.classList.remove("o_alter_rail_mounted");
            cancelAnimationFrame(this._raf);
            cancelAnimationFrame(this._spotRaf);
            if (this._flyoutCloseTimer) {
                window.clearTimeout(this._flyoutCloseTimer);
                this._flyoutCloseTimer = 0;
            }
            this._ro?.disconnect();
            this._ro = null;
            document.removeEventListener("pointerdown", this._onDocPointerDown);
            document.removeEventListener("keydown", this._onDocKeyDown);
            window.removeEventListener("resize", this._onResize);
        });
    }

    get shellTone() {
        return this.sharedState.shellTone || "dark";
    }

    get isReducedMotion() {
        return Boolean(this.sharedState.reducedMotion || this.sharedState.animationLevel === "none");
    }

    get isExpanded() {
        return Boolean(this.sharedState.railExpanded);
    }

    get isMobileOpen() {
        return Boolean(this.sharedState.mobileRailOpen);
    }

    get isExpandedEffective() {
        return this.isExpanded || this.isMobileOpen;
    }

    get labels() {
        const isFr = Boolean(this.sharedState.isFrench);
        const tr = (enText, frFallback) => {
            const val = _t(enText);
            return isFr && val === enText ? frFallback : val;
        };
        return {
            apps: tr("Apps", "Applications"),
            erpNav: _t("ERP navigation"),
            workspaceRoutes: _t("Workspace routes"),
            appSections: _t("App sections"),
            expandRail: _t("Expand sidebar"),
            collapseRail: _t("Collapse sidebar"),
            closeNav: _t("Close navigation"),
        };
    }

    _getAuthorizedMenusByXmlid() {
        const byXmlid = new Map();
        const allMenus = this.menuService?.getAll?.() || [];
        for (const menu of allMenus) {
            if (menu?.xmlid && menu.actionID) {
                byXmlid.set(menu.xmlid, menu);
            }
        }
        return {byXmlid, hasMenus: allMenus.length > 0};
    }

    _findLauncherItemByKey(key) {
        if (!key) {
            return null;
        }
        const wanted = String(key);
        for (const cat of this.sharedState.launcherCategories || []) {
            for (const item of cat.items || []) {
                if (String(item.key || item.id || "") === wanted) {
                    return item;
                }
            }
        }
        return null;
    }

    _buildRouteMenuSubItems(routeKey) {
        void this.state.rev;
        const normKey = String(routeKey || "").toLowerCase();
        const specs = DAILY_ROUTE_SUBITEMS[normKey];
        if (!Array.isArray(specs) || specs.length === 0) {
            return [];
        }

        const isFr = Boolean(this.sharedState.isFrench);
        const canFin = Boolean(this.sharedState.canViewFinancial);
        const canWa = Boolean(this.sharedState.canViewWhatsapp);
        const {byXmlid, hasMenus} = this._getAuthorizedMenusByXmlid();
        const out = [];

        for (const spec of specs) {
            if (spec.requiresFinancial && !canFin) {
                continue;
            }
            if (spec.requiresWhatsapp && !canWa) {
                continue;
            }
            const label = isFr ? spec.labelFr : spec.labelEn;
            let matchedMenu = null;
            for (const xmlid of spec.menuXmlids || []) {
                const candidate = byXmlid.get(xmlid);
                if (candidate) {
                    matchedMenu = candidate;
                    break;
                }
            }
            if (matchedMenu) {
                out.push({
                    uid: `daily:${normKey}:${spec.key}`,
                    label,
                    xmlid: matchedMenu.xmlid || "",
                    isGroupHeader: false,
                    menu: matchedMenu,
                });
                continue;
            }
            if (!hasMenus && spec.fallbackKey) {
                const launcherItem = this._findLauncherItemByKey(spec.fallbackKey);
                if (launcherItem) {
                    out.push({
                        uid: `daily:${normKey}:${spec.key}`,
                        label,
                        xmlid: launcherItem.action_xmlid || "",
                        isGroupHeader: false,
                        routeItem: launcherItem,
                    });
                }
            }
        }
        return out;
    }

    get navItems() {
        const raw = this.sharedState.allowedNavItems || [];
        const appsEntry = {
            key: "__apps__",
            value: "__apps__",
            label: this.labels.apps,
            href: "#apps",
            isAppsToggle: true,
            testid: "shell-apps-btn",
            iconPaths: iconPathsFor("__apps__"),
            subItems: [],
        };
        const rest = raw
            .filter((entry) => {
                const key = String(entry.key || entry.value || entry.id || "").toLowerCase();
                return !entry.is_home && key !== "overview" && key !== "workspace" && key !== "__apps__";
            })
            .map((entry) => {
                const key = entry.key || entry.value || entry.id;
                const fallback = ROUTE_LABEL_FALLBACK[key];
                return {
                    ...entry,
                    key,
                    value: key,
                    label: entry.label || (fallback ? fallback() : key),
                    href: `#${key}`,
                    iconPaths: iconPathsFor(key),
                    subItems: this._buildRouteMenuSubItems(key),
                };
            });
        return [appsEntry, ...rest];
    }

    get flyoutRoute() {
        if (!this.state.flyoutRouteKey) {
            return null;
        }
        return this.navItems.find((it) => it.key === this.state.flyoutRouteKey && it.subItems?.length) || null;
    }

    get activeRouteValue() {
        if (this.sharedState.launcherOpen) {
            return "__apps__";
        }
        return this.sharedState.activeRouteKey || "overview";
    }

    get currentApp() {
        void this.state.rev;
        return this.menuService?.getCurrentApp?.() || null;
    }

    get appSections() {
        const app = this.currentApp;
        if (!app || !app.id) {
            return [];
        }
        if (SUPPRESSED_SUBNAV_APP_XMLIDS.has(String(app.xmlid || ""))) {
            return [];
        }
        const tree = this.menuService.getMenuAsTree(app.id);
        const children = Array.isArray(tree?.childrenTree) ? tree.childrenTree : [];
        return children
            .filter((sec) => !HIDDEN_TECHNICAL_SECTION_RE.test(String(sec?.name || "").trim()))
            .map((sec) => {
                const nested = flattenSectionChildren(sec.childrenTree || []);
                const words = String(sec.name || "").trim().split(/\s+/);
                const monogram =
                    words.length >= 2
                        ? `${words[0][0] || ""}${words[1][0] || ""}`.toUpperCase()
                        : String(sec.name || "•").slice(0, 2).toUpperCase();
                return {
                    id: sec.id,
                    xmlid: sec.xmlid || "",
                    name: sec.name,
                    monogram,
                    hasChildren: nested.length > 0,
                    items: nested,
                    menu: sec,
                };
            });
    }

    get showSubNav() {
        if (this.sharedState.launcherOpen) {
            return false;
        }
        const activeKey = String(this.sharedState.activeRouteKey || "overview").toLowerCase();
        if (
            activeKey === "overview" ||
            activeKey === "settings" ||
            activeKey === "parametres" ||
            activeKey === "rapports" ||
            activeKey === "reporting" ||
            activeKey === "finance" ||
            activeKey === "governance" ||
            Object.prototype.hasOwnProperty.call(DAILY_ROUTE_SUBITEMS, activeKey)
        ) {
            return false;
        }
        const appXmlid = String(this.currentApp?.xmlid || "");
        if (!appXmlid || SUPPRESSED_SUBNAV_APP_XMLIDS.has(appXmlid)) {
            return false;
        }
        return this.appSections.length > 0;
    }

    get openSection() {
        if (!this.state.openSectionId) {
            return null;
        }
        return this.appSections.find((s) => s.id === this.state.openSectionId) || null;
    }

    _scheduleSpotlight(x, y, opacity) {
        this._pendingSpot = {x, y, opacity};
        if (this._spotRaf) {
            return;
        }
        this._spotRaf = requestAnimationFrame(() => {
            this._spotRaf = 0;
            const el = this.railRef.el;
            const next = this._pendingSpot;
            if (!el || !next) {
                return;
            }
            if (next.x !== null && next.y !== null) {
                el.style.setProperty("--rail-spot-x", `${next.x.toFixed(1)}px`);
                el.style.setProperty("--rail-spot-y", `${next.y.toFixed(1)}px`);
            }
            el.style.setProperty("--rail-spot-opacity", String(next.opacity));
        });
    }

    onRailPointerMove(ev) {
        if (this.isReducedMotion || ev.pointerType === "touch") {
            return;
        }
        const el = this.railRef.el;
        if (!el) {
            return;
        }
        const rect = el.getBoundingClientRect();
        this._scheduleSpotlight(ev.clientX - rect.left, ev.clientY - rect.top, 1);
    }

    onRailPointerEnter(ev) {
        this.onRailPointerMove(ev);
    }

    onRailPointerLeave() {
        this._scheduleSpotlight(null, null, 0);
    }

    onListPointerMove(ev) {
        if (this.isReducedMotion || ev.pointerType === "touch") {
            return;
        }
        this._phys.pointerInside = true;
        this._phys.pointerY = ev.clientY;
        this._wakePhysics();
    }

    onListPointerLeave() {
        this._phys.pointerInside = false;
        this.state.hoveredIndex = -1;
        this._wakePhysics();
    }

    onRouteSlotEnter(item, idx, ev) {
        if (ev?.pointerType === "touch") {
            return;
        }
        this.state.hoveredIndex = idx;
        if (this._flyoutCloseTimer) {
            window.clearTimeout(this._flyoutCloseTimer);
            this._flyoutCloseTimer = 0;
        }
        if (!this.isExpandedEffective && item?.subItems?.length) {
            const targetEl = ev.currentTarget;
            if (targetEl instanceof HTMLElement) {
                const rect = targetEl.getBoundingClientRect();
                const top = Math.max(62, Math.min(rect.top, window.innerHeight - 280));
                const left = Math.min(rect.right + 8, window.innerWidth - 260);
                this.state.routeFlyoutStyle = `left:${Math.round(left)}px;top:${Math.round(top)}px;`;
                this.state.flyoutRouteKey = item.key;
                this.state.openSectionId = null;
            }
        }
    }

    onRouteSlotLeave() {
        if (this.isExpandedEffective || !this.state.flyoutRouteKey) {
            return;
        }
        if (this._flyoutCloseTimer) {
            window.clearTimeout(this._flyoutCloseTimer);
        }
        this._flyoutCloseTimer = window.setTimeout(() => {
            this._flyoutCloseTimer = 0;
            this.state.flyoutRouteKey = null;
        }, 160);
    }

    onFlyoutPointerEnter() {
        if (this._flyoutCloseTimer) {
            window.clearTimeout(this._flyoutCloseTimer);
            this._flyoutCloseTimer = 0;
        }
    }

    onFlyoutPointerLeave() {
        this.onRouteSlotLeave();
    }

    _wakePhysics() {
        if (!this._mounted || this._raf) {
            return;
        }
        this._phys.last = performance.now();
        this._raf = requestAnimationFrame((now) => this._tickPhysics(now));
    }

    _tickPhysics(now) {
        this._raf = 0;
        if (!this._mounted) {
            return;
        }
        const listEl = this.listRef.el;
        if (!listEl) {
            return;
        }
        const reduce = this.isReducedMotion;
        const dt = Math.min(1 / 30, Math.max(0.001, (now - (this._phys.last || now)) / 1000));
        this._phys.last = now;

        const slots = Array.from(listEl.querySelectorAll(":scope > .alter-rail-slot"));
        const items = this.navItems;
        const activeVal = this.activeRouteValue;
        const activeIdx = items.findIndex((it) => it.value === activeVal);

        let moving = false;
        const stiffness = 240;
        const damping = 18;
        const steps = Math.max(1, Math.ceil(dt * 120));
        const h = dt / steps;

        slots.forEach((slot, idx) => {
            const btn = slot.querySelector(".alter-rail-item");
            const iconWrap = slot.querySelector(".alter-rail-item__icon");
            if (!btn || !iconWrap) {
                return;
            }
            let st = this._phys.scales.get(idx);
            if (!st) {
                st = {s: 1, v: 0};
                this._phys.scales.set(idx, st);
            }
            let target = 1;
            if (!reduce && this._phys.pointerInside) {
                const r = btn.getBoundingClientRect();
                const midY = r.top + r.height / 2;
                const reach = Math.abs(this._phys.pointerY - midY) / DOCK_DISTANCE;
                if (reach < 1) {
                    target = 1 + (DOCK_MAX_SCALE - 1) * Math.pow(Math.cos((reach * Math.PI) / 2), 2);
                }
            }
            if (reduce) {
                st.s = target;
                st.v = 0;
            } else {
                for (let i = 0; i < steps; i++) {
                    st.v = (st.v + h * stiffness * (target - st.s)) / (1 + h * damping + h * h * stiffness);
                    st.s += st.v * h;
                }
                if (Math.abs(target - st.s) > 0.001 || Math.abs(st.v) > 0.005) {
                    moving = true;
                } else {
                    st.s = target;
                    st.v = 0;
                }
            }
            iconWrap.style.transform = `scale(${st.s.toFixed(4)})`;
        });

        const glideEl = this.glideRef.el;
        const activeSlot = activeIdx >= 0 ? slots[activeIdx] : null;
        const activeRow = activeSlot?.querySelector(".alter-rail-row") || activeSlot;
        if (glideEl) {
            if (activeSlot && activeRow) {
                const targetTop = activeSlot.offsetTop;
                const targetH = activeRow.offsetHeight || 42;
                if (!this._phys.glideInit || reduce) {
                    this._phys.glideTop = targetTop;
                    this._phys.glideHeight = targetH;
                    this._phys.glideVTop = 0;
                    this._phys.glideVH = 0;
                    this._phys.glideAlpha = 1;
                    this._phys.glideInit = true;
                } else {
                    const gK = 420;
                    const gZ = 2 * 0.88 * Math.sqrt(gK);
                    for (let i = 0; i < steps; i++) {
                        this._phys.glideVTop += (-gK * (this._phys.glideTop - targetTop) - gZ * this._phys.glideVTop) * h;
                        this._phys.glideTop += this._phys.glideVTop * h;
                        this._phys.glideVH += (-gK * (this._phys.glideHeight - targetH) - gZ * this._phys.glideVH) * h;
                        this._phys.glideHeight += this._phys.glideVH * h;
                    }
                    this._phys.glideAlpha += (1 - this._phys.glideAlpha) * (1 - Math.exp(-dt / 0.08));
                    if (
                        Math.abs(this._phys.glideTop - targetTop) > 0.1 ||
                        Math.abs(this._phys.glideHeight - targetH) > 0.1 ||
                        Math.abs(this._phys.glideVTop) > 0.4 ||
                        this._phys.glideAlpha < 0.995
                    ) {
                        moving = true;
                    } else {
                        this._phys.glideTop = targetTop;
                        this._phys.glideHeight = targetH;
                        this._phys.glideVTop = 0;
                        this._phys.glideVH = 0;
                        this._phys.glideAlpha = 1;
                    }
                }
                glideEl.style.transform = `translate3d(0, ${this._phys.glideTop.toFixed(2)}px, 0)`;
                glideEl.style.height = `${Math.max(0, this._phys.glideHeight).toFixed(2)}px`;
                glideEl.style.opacity = `${this._phys.glideAlpha.toFixed(3)}`;
            } else {
                this._phys.glideAlpha = reduce ? 0 : Math.max(0, this._phys.glideAlpha - dt * 8);
                glideEl.style.opacity = `${this._phys.glideAlpha.toFixed(3)}`;
                if (this._phys.glideAlpha > 0.01) {
                    moving = true;
                }
            }
        }

        if (moving) {
            this._raf = requestAnimationFrame((ts) => this._tickPhysics(ts));
        }
    }

    onToggleRouteSubList(routeKey) {
        this.state.openRouteKey = this.state.openRouteKey === routeKey ? null : routeKey;
        this._wakePhysics();
    }

    onSelectRoute(item) {
        this.state.openSectionId = null;
        this.state.flyoutRouteKey = null;
        if (item?.key === "__apps__" || item?.isAppsToggle) {
            this.uiState.toggleLauncher();
            return;
        }
        this.uiState.openRoute(item);
    }

    onSelectSubItem(sub) {
        this.state.flyoutRouteKey = null;
        this.state.openSectionId = null;
        this.uiState.setMobileRailOpen(false);
        if (!sub) {
            return;
        }
        if (sub.isAppsLauncher) {
            this.uiState.toggleLauncher(true);
            return;
        }
        if (sub.menu) {
            this.uiState.toggleLauncher(false);
            this.menuService.selectMenu(sub.menu);
            return;
        }
        if (sub.routeItem) {
            this.uiState.openRoute(sub.routeItem);
        }
    }

    onToggleRailExpanded() {
        this.state.openSectionId = null;
        this.state.flyoutRouteKey = null;
        this.uiState.toggleRailExpanded();
    }

    onCloseMobileDrawer(restoreFocus = true) {
        this.state.flyoutRouteKey = null;
        this.uiState.setMobileRailOpen(false);
        if (restoreFocus) {
            window.requestAnimationFrame(() => {
                const toggleBtn = document.querySelector('[data-testid="shell-mobile-rail-toggle"]');
                if (toggleBtn instanceof HTMLElement && toggleBtn.offsetParent !== null) {
                    toggleBtn.focus({preventScroll: true});
                }
            });
        }
    }

    onSectionClick(section, ev) {
        if (!section.hasChildren) {
            this.state.openSectionId = null;
            this.uiState.setMobileRailOpen(false);
            this.menuService.selectMenu(section.menu);
            return;
        }
        if (this.state.openSectionId === section.id) {
            this.state.openSectionId = null;
            return;
        }
        const btn = ev.currentTarget;
        this._triggerBtn = btn;
        if (!this.isExpandedEffective && btn) {
            const rect = btn.getBoundingClientRect();
            const top = Math.max(66, Math.min(rect.top, window.innerHeight - 240));
            const left = Math.min(rect.right + 10, window.innerWidth - 260);
            this.state.flyoutStyle = `left:${Math.round(left)}px;top:${Math.round(top)}px;`;
        } else {
            this.state.flyoutStyle = "";
        }
        this.state.openSectionId = section.id;
    }

    onSelectLeaf(entry) {
        this.state.openSectionId = null;
        this.uiState.setMobileRailOpen(false);
        if (entry?.menu) {
            this.menuService.selectMenu(entry.menu);
        }
    }
}

AlterLateralRail.template = "alter3d_workspace_ui.AlterLateralRail";
AlterLateralRail.props = {
    navBar: {type: Object, optional: true},
};
