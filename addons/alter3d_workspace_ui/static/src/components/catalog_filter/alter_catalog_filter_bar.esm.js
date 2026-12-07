/* License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl-3.0). */

import {Component, onMounted, onWillUnmount, useEffect, useState} from "@odoo/owl";
import {Domain} from "@web/core/domain";
import {user} from "@web/core/user";
import {useBus, useService} from "@web/core/utils/hooks";
import {patch} from "@web/core/utils/patch";
import {Layout} from "@web/search/layout";

import {AlterPillNav} from "@alter3d_workspace_ui/components/react_bits/pill_nav.esm";
import {RubberSegment} from "@alter3d_workspace_ui/components/react_bits/rubber_segment.esm";

export const SUPPORTED_CATALOG_MODELS = new Set([
    "product.template",
    "product.product",
    "alter3d.filament.spool",
]);

const ALTER3D_PRODUCT_PILLS = [
    {value: "all", labelFr: "Tous", labelEn: "All", domain: []},
    {
        value: "filament",
        labelFr: "Filaments",
        labelEn: "Filaments",
        domain: [["alter3d_catalog_type", "=", "filament"]],
    },
    {
        value: "print_service",
        labelFr: "Impression 3D",
        labelEn: "3D Prints",
        domain: [["alter3d_catalog_type", "=", "print_service"]],
    },
    {
        value: "printer",
        labelFr: "Imprimantes",
        labelEn: "Printers",
        domain: [["alter3d_catalog_type", "=", "printer"]],
    },
    {
        value: "spare_part",
        labelFr: "Pièces & Buses",
        labelEn: "Parts & Nozzles",
        domain: [["alter3d_catalog_type", "=", "spare_part"]],
    },
    {
        value: "mold_silicone",
        labelFr: "Moules",
        labelEn: "Molds",
        domain: [["alter3d_catalog_type", "=", "mold_silicone"]],
    },
    {
        value: "resale",
        labelFr: "Accessoires",
        labelEn: "Accessories",
        domain: [["alter3d_catalog_type", "=", "resale"]],
    },
    {
        value: "service",
        labelFr: "Services",
        labelEn: "Services",
        domain: [["alter3d_catalog_type", "=", "service"]],
    },
];

const LAYL_PRODUCT_PILLS = [
    {value: "all", labelFr: "Tous", labelEn: "All", domain: []},
    {
        value: "candle",
        labelFr: "Bougies & Cires",
        labelEn: "Candles & Wax",
        domain: [["alter3d_catalog_type", "=", "candle"]],
    },
    {
        value: "mold_silicone",
        labelFr: "Moules",
        labelEn: "Molds",
        domain: [["alter3d_catalog_type", "=", "mold_silicone"]],
    },
    {
        value: "resale",
        labelFr: "Accessoires",
        labelEn: "Accessories",
        domain: [["alter3d_catalog_type", "=", "resale"]],
    },
    {
        value: "service",
        labelFr: "Services",
        labelEn: "Services",
        domain: [["alter3d_catalog_type", "=", "service"]],
    },
];

const SPOOL_MATERIAL_PILLS = [
    {value: "all", labelFr: "Toutes", labelEn: "All", materials: [], domain: []},
    {
        value: "pla",
        labelFr: "PLA",
        labelEn: "PLA",
        materials: ["PLA", "PLA+"],
        domain: [["material_type", "in", ["PLA", "PLA+"]]],
    },
    {
        value: "petg",
        labelFr: "PETG",
        labelEn: "PETG",
        materials: ["PETG"],
        domain: [["material_type", "=", "PETG"]],
    },
    {
        value: "tpu",
        labelFr: "TPU",
        labelEn: "TPU",
        materials: ["TPU"],
        domain: [["material_type", "=", "TPU"]],
    },
    {
        value: "abs_asa",
        labelFr: "ABS / ASA",
        labelEn: "ABS / ASA",
        materials: ["ABS", "ASA"],
        domain: [["material_type", "in", ["ABS", "ASA"]]],
    },
    {
        value: "technical",
        labelFr: "Techniques",
        labelEn: "Technical",
        materials: ["PA-CF", "PVA", "OTHER"],
        domain: [["material_type", "in", ["PA-CF", "PVA", "OTHER"]]],
    },
];

const SPOOL_STATE_SEGMENTS = [
    {value: "all", labelFr: "Toutes", labelEn: "All", domain: []},
    {value: "sealed", labelFr: "En stock", labelEn: "In Stock", domain: [["state", "=", "sealed"]]},
    {value: "active", labelFr: "Entamées", labelEn: "Opened", domain: [["state", "=", "active"]]},
    {
        value: "dry",
        labelFr: "À sécher",
        labelEn: "Dry Needed",
        domain: ["|", ["relative_humidity_pct", ">=", 35], ["in_drybox", "=", false]],
    },
];

export class AlterCatalogFilterBar extends Component {
    setup() {
        this.orm = useService("orm");
        this.uiState = useService("alter3d_ui_state");
        this.sharedState = useState(this.uiState.state);

        this.state = useState({
            activePrimary: "all",
            activeSpoolState: "all",
            counts: {},
            countsReady: false,
        });

        this._mounted = false;
        this._countReqSeq = 0;

        this.boundOnSelectPrimary = this.onSelectPrimary.bind(this);
        this.boundOnSelectSpoolState = this.onSelectSpoolState.bind(this);

        this._syncActiveFromSearchModel();

        if (this.env.searchModel) {
            useBus(this.env.searchModel, "update", () => {
                const prevState = this.state.activeSpoolState;
                this._syncActiveFromSearchModel();
                if (this.isSpoolModel && prevState !== this.state.activeSpoolState) {
                    this._loadCounts();
                }
            });
        }

        useEffect(
            () => {
                if (this._mounted) {
                    this._loadCounts();
                }
            },
            () => [this.props.resModel, this.sharedState.companyId, this.sharedState.companyName]
        );

        onMounted(() => {
            this._mounted = true;
            this._loadCounts();
        });

        onWillUnmount(() => {
            this._mounted = false;
        });
    }

    get isSpoolModel() {
        return this.props.resModel === "alter3d.filament.spool";
    }

    get isFrench() {
        if (typeof this.sharedState?.isFrench === "boolean") {
            return this.sharedState.isFrench;
        }
        const lang = String(user?.lang || user?.context?.lang || "").toLowerCase();
        return lang.startsWith("fr");
    }

    get surfaceTone() {
        return this.sharedState?.surfaceTone === "light" ? "light" : "dark";
    }

    get isReducedMotion() {
        return Boolean(this.sharedState?.reducedMotion || this.sharedState?.animationLevel === "none");
    }

    get isLaylCompany() {
        const coName = String(
            user?.activeCompany?.name || this.sharedState?.companyName || ""
        ).toLowerCase();
        return coName.includes("layl") || coName.includes("candle") || coName.includes("bougie");
    }

    get primarySlotKey() {
        return this.isSpoolModel ? "spool_material" : "product_category";
    }

    get primaryDefs() {
        if (this.isSpoolModel) {
            return SPOOL_MATERIAL_PILLS;
        }
        return this.isLaylCompany ? LAYL_PRODUCT_PILLS : ALTER3D_PRODUCT_PILLS;
    }

    get primaryPillItems() {
        const isFr = this.isFrench;
        const counts = this.state.counts || {};
        const showBadges = this.state.countsReady;
        return this.primaryDefs.map((def) => {
            const label = isFr ? def.labelFr : def.labelEn;
            const countVal = Object.prototype.hasOwnProperty.call(counts, def.value)
                ? counts[def.value]
                : 0;
            return {
                key: def.value,
                value: def.value,
                label,
                ariaLabel: showBadges ? `${label} (${countVal})` : label,
                badge: showBadges ? String(countVal) : null,
                testid: `catalog-pill-${def.value}`,
            };
        });
    }

    get spoolStateItems() {
        const isFr = this.isFrench;
        return SPOOL_STATE_SEGMENTS.map((seg) => ({
            value: seg.value,
            label: isFr ? seg.labelFr : seg.labelEn,
        }));
    }

    get pillBarColor() {
        return this.surfaceTone === "light" ? "#f0edf5" : "#211d29";
    }

    get pillTextColor() {
        return this.surfaceTone === "light" ? "#24202d" : "#f4f2f7";
    }

    get segmentTrackColor() {
        return this.surfaceTone === "light" ? "#f0edf5" : "#211d29";
    }

    get segmentTextColor() {
        return this.surfaceTone === "light" ? "#4c4559" : "#c7c1d4";
    }

    get ariaLabels() {
        const isFr = this.isFrench;
        if (this.isSpoolModel) {
            return {
                bar: isFr ? "Filtres rapides bobines" : "Quick spool filters",
                pills: isFr ? "Filtrer par matière" : "Filter by material",
                segment: isFr ? "Filtrer par état de bobine" : "Filter by spool status",
            };
        }
        return {
            bar: isFr ? "Filtres rapides produits" : "Quick product filters",
            pills: isFr ? "Filtrer par catégorie produit" : "Filter by product category",
            segment: "",
        };
    }

    _getBaseDomainForCounts() {
        const searchModel = this.env.searchModel;
        const domains = [];
        if (searchModel?.globalDomain?.length) {
            domains.push(searchModel.globalDomain);
        }
        if (this.isSpoolModel && this.state.activeSpoolState !== "all") {
            const seg = SPOOL_STATE_SEGMENTS.find((s) => s.value === this.state.activeSpoolState);
            if (seg?.domain?.length) {
                domains.push(seg.domain);
            }
        }
        if (!domains.length) {
            return [];
        }
        try {
            return Domain.and(domains).toList(searchModel?.domainEvalContext || {});
        } catch {
            return [];
        }
    }

    async _loadCounts() {
        const model = this.props.resModel;
        if (!SUPPORTED_CATALOG_MODELS.has(model)) {
            return;
        }
        const seq = ++this._countReqSeq;
        const groupField = this.isSpoolModel ? "material_type" : "alter3d_catalog_type";
        const baseDomain = this._getBaseDomainForCounts();

        try {
            const rows = await this.orm.silent.formattedReadGroup(
                model,
                baseDomain,
                [groupField],
                ["__count"]
            );
            if (!this._mounted || seq !== this._countReqSeq) {
                return;
            }
            const rawCounts = {};
            let total = 0;
            for (const row of rows || []) {
                const key = row[groupField] || "";
                const cnt = Number(row.__count || 0);
                rawCounts[key] = (rawCounts[key] || 0) + cnt;
                total += cnt;
            }

            const mapped = {all: total};
            if (this.isSpoolModel) {
                for (const def of SPOOL_MATERIAL_PILLS) {
                    if (def.value === "all") {
                        continue;
                    }
                    let bucket = 0;
                    for (const mat of def.materials) {
                        bucket += rawCounts[mat] || 0;
                    }
                    mapped[def.value] = bucket;
                }
            } else {
                for (const def of this.primaryDefs) {
                    if (def.value === "all") {
                        continue;
                    }
                    mapped[def.value] = rawCounts[def.value] || 0;
                }
            }
            this.state.counts = mapped;
            this.state.countsReady = true;
        } catch {
            if (this._mounted && seq === this._countReqSeq) {
                this.state.countsReady = false;
            }
        }
    }

    _syncActiveFromSearchModel() {
        const searchModel = this.env.searchModel;
        if (!searchModel) {
            this.state.activePrimary = "all";
            this.state.activeSpoolState = "all";
            return;
        }
        let nextPrimary = "all";
        let nextSpoolState = "all";
        for (const qElem of searchModel.query || []) {
            const item = searchModel.searchItems?.[qElem.searchItemId];
            if (!item?.alterCatalogSlot) {
                continue;
            }
            if (item.alterCatalogSlot === this.primarySlotKey && item.alterCatalogValue) {
                nextPrimary = String(item.alterCatalogValue);
            } else if (item.alterCatalogSlot === "spool_state" && item.alterCatalogValue) {
                nextSpoolState = String(item.alterCatalogValue);
            }
        }
        this.state.activePrimary = nextPrimary;
        this.state.activeSpoolState = nextSpoolState;
    }

    _applySlotFilter(slotKey, valueKey, domainList, description) {
        const searchModel = this.env.searchModel;
        if (!searchModel) {
            return;
        }
        const prevGroupIds = new Set();
        for (const qElem of searchModel.query || []) {
            const item = searchModel.searchItems?.[qElem.searchItemId];
            if (!item) {
                continue;
            }
            if (item.alterCatalogSlot === slotKey) {
                prevGroupIds.add(item.groupId);
            }
            if (
                slotKey === "product_category" &&
                ["all", "service", "print_service"].includes(valueKey) &&
                item.name === "goods" &&
                item.type === "filter"
            ) {
                prevGroupIds.add(item.groupId);
            }
        }

        const prevBlocked = Boolean(searchModel.blockNotification);
        searchModel.blockNotification = true;
        try {
            for (const gid of prevGroupIds) {
                searchModel.deactivateGroup(gid);
            }
            if (valueKey !== "all" && Array.isArray(domainList) && domainList.length > 0) {
                searchModel.createNewFilters([
                    {
                        description,
                        domain: new Domain(domainList).toString(),
                        invisible: "True",
                        alterCatalogSlot: slotKey,
                        alterCatalogValue: valueKey,
                    },
                ]);
            }
        } finally {
            searchModel.blockNotification = prevBlocked;
        }
        if (!prevBlocked) {
            searchModel._notify();
        }
    }

    onSelectPrimary(item) {
        const valueKey = String(item?.value || "all");
        const def = this.primaryDefs.find((d) => d.value === valueKey);
        if (!def) {
            return;
        }
        this.state.activePrimary = valueKey;
        const label = this.isFrench ? def.labelFr : def.labelEn;
        this._applySlotFilter(this.primarySlotKey, valueKey, def.domain, label);
    }

    onSelectSpoolState(value) {
        const valueKey = String(value || "all");
        const seg = SPOOL_STATE_SEGMENTS.find((s) => s.value === valueKey);
        if (!seg) {
            return;
        }
        this.state.activeSpoolState = valueKey;
        const label = this.isFrench ? seg.labelFr : seg.labelEn;
        this._applySlotFilter("spool_state", valueKey, seg.domain, label);
        this._loadCounts();
    }
}

AlterCatalogFilterBar.template = "alter3d_workspace_ui.AlterCatalogFilterBar";
AlterCatalogFilterBar.components = {AlterPillNav, RubberSegment};
AlterCatalogFilterBar.props = {
    resModel: {type: String},
};

if (Layout?.prototype) {
    patch(Layout.prototype, {
        setup() {
            super.setup(...arguments);
            this.components = {
                ...this.components,
                AlterCatalogFilterBar,
            };
        },
        get alterCatalogResModel() {
            return this.env.searchModel?.resModel || "";
        },
        get showAlterCatalogFilterBar() {
            if (this.env.inDialog || !this.props.display?.controlPanel) {
                return false;
            }
            const viewType = this.env.config?.viewType || "";
            if (viewType !== "list" && viewType !== "kanban") {
                return false;
            }
            return SUPPORTED_CATALOG_MODELS.has(this.alterCatalogResModel);
        },
    });
}
