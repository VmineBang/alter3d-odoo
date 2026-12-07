/* License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl-3.0). */

import {Component, onMounted, onWillUnmount, useRef, useState} from "@odoo/owl";
import {NavBar} from "@web/webclient/navbar/navbar";
import {patch} from "@web/core/utils/patch";
import {registry} from "@web/core/registry";
import {useBus, useService} from "@web/core/utils/hooks";
import {_t} from "@web/core/l10n/translation";
import {user} from "@web/core/user";

import {AlterLateralRail} from "@alter3d_workspace_ui/components/shell/alter_lateral_rail.esm";
import {AnimatedList} from "@alter3d_workspace_ui/components/react_bits/animated_list.esm";
import {FuzzyText} from "@alter3d_workspace_ui/components/react_bits/fuzzy_text.esm";
import {SwipeRow} from "@alter3d_workspace_ui/components/react_bits/swipe_row.esm";

// Remove duplicate stock systray items replaced cleanly by AlterTopShell right toolbar
const systrayRegistry = registry.category("systray");
for (const key of [
    "AppMenuTheme",
    "web_responsive.AppsMenuPreferences",
    "web.user_menu",
    "SwitchCompanyMenu",
    "mail.activity_menu",
]) {
    if (systrayRegistry.contains(key)) {
        systrayRegistry.remove(key);
    }
}

const MAX_AVATAR_UPLOAD_BYTES = 5 * 1024 * 1024;
const ALLOWED_AVATAR_MIMES = new Set(["image/png", "image/jpeg", "image/webp"]);

const ROUTE_LABEL_FALLBACK = {
    overview: () => _t("Overview"),
    workshop: () => _t("Workshop"),
    discuss: () => _t("Discuss"),
    customers: () => _t("Customers"),
    sales: () => _t("Sales"),
    inventory: () => _t("Inventory"),
    shipping: () => _t("Shipping"),
    pieces: () => _t("Client pieces"),
};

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

export class AlterAppSubNav extends Component {
    setup() {
        this.uiState = useService("alter3d_ui_state");
        this.sharedState = useState(this.uiState.state);
        this.menuService = useService("menu");
        this.state = useState({
            openSectionId: null,
            dropdownStyle: "",
            rev: 0,
        });

        this._triggerBtn = null;

        useBus(this.env.bus, "MENUS:APP-CHANGED", () => {
            this.state.openSectionId = null;
            this.state.rev += 1;
        });

        useBus(this.env.bus, "ACTION_MANAGER:UI-UPDATED", () => {
            this.state.openSectionId = null;
            this.state.rev += 1;
        });

        this._onDocPointerDown = (ev) => {
            if (!this.state.openSectionId) {
                return;
            }
            const target = ev.target;
            if (
                target instanceof Element &&
                (target.closest(".alter-app-subnav") || target.closest(".alter-subnav-dropdown"))
            ) {
                return;
            }
            this.state.openSectionId = null;
        };

        this._onDocKeyDown = (ev) => {
            if (ev.key === "Escape" && this.state.openSectionId) {
                ev.preventDefault();
                this.state.openSectionId = null;
                this._triggerBtn?.focus?.();
            }
        };

        this._onViewportShift = () => {
            if (this.state.openSectionId) {
                this.state.openSectionId = null;
            }
        };

        onMounted(() => {
            document.addEventListener("pointerdown", this._onDocPointerDown);
            document.addEventListener("keydown", this._onDocKeyDown);
            window.addEventListener("resize", this._onViewportShift, {passive: true});
        });

        onWillUnmount(() => {
            document.removeEventListener("pointerdown", this._onDocPointerDown);
            document.removeEventListener("keydown", this._onDocKeyDown);
            window.removeEventListener("resize", this._onViewportShift);
        });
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
        if (app.xmlid === "alter3d_workspace_ui.menu_alter3d_workspace_home_root") {
            return [];
        }
        const tree = this.menuService.getMenuAsTree(app.id);
        const children = Array.isArray(tree?.childrenTree) ? tree.childrenTree : [];
        return children.map((sec) => {
            const nested = flattenSectionChildren(sec.childrenTree || []);
            return {
                id: sec.id,
                xmlid: sec.xmlid || "",
                name: sec.name,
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
        if (this.sharedState.activeRouteKey === "overview") {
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

    onSectionClick(section, ev) {
        if (!section.hasChildren) {
            this.state.openSectionId = null;
            this.menuService.selectMenu(section.menu);
            return;
        }
        if (this.state.openSectionId === section.id) {
            this.state.openSectionId = null;
            return;
        }
        const btn = ev.currentTarget;
        this._triggerBtn = btn;
        const rect = btn.getBoundingClientRect();
        const maxLeft = Math.max(12, window.innerWidth - 268);
        const left = Math.min(rect.left, maxLeft);
        const top = Math.min(rect.bottom + 6, window.innerHeight - 120);
        this.state.dropdownStyle = `left:${Math.round(left)}px;top:${Math.round(top)}px;`;
        this.state.openSectionId = section.id;
    }

    onSelectLeaf(entry) {
        this.state.openSectionId = null;
        if (entry?.menu) {
            this.menuService.selectMenu(entry.menu);
        }
    }
}

AlterAppSubNav.template = "alter3d_workspace_ui.AlterAppSubNav";
AlterAppSubNav.props = {
    navBar: {type: Object, optional: true},
};

export class AlterTopShell extends Component {
    setup() {
        this.uiState = useService("alter3d_ui_state");
        this.sharedState = useState(this.uiState.state);
        this.menuService = useService("menu");
        this.orm = useService("orm");
        this.actionService = useService("action");
        this.notification = useService("notification");

        this.logoMarkRef = useRef("logoMark");
        this.photoInputRef = useRef("photoInput");

        this.state = useState({
            openMenu: null, // 'mode' | 'lang' | 'messages' | 'notifications' | 'profile' | null
            msgTab: "all", // 'all' | 'whatsapp' | 'internal'
            profileNameDraft: String(this.sharedState.userProfile?.displayName || user?.name || ""),
            profileSaving: false,
            profileError: "",
            avatarFailedUrl: "",
            rev: 0,
        });

        useBus(this.env.bus, "MENUS:APP-CHANGED", () => {
            this.state.rev += 1;
        });

        useBus(this.env.bus, "ACTION_MANAGER:UI-UPDATED", () => {
            this.state.rev += 1;
        });

        useBus(this.env.bus, "ALTER3D:LIVE_SYNC", () => {
            this.uiState.loadShellNotifications?.(false);
        });

        this._onDocPointerDown = (ev) => {
            if (!this.state.openMenu) {
                return;
            }
            const target = ev.target;
            if (
                target instanceof Element &&
                (target.closest(".alter-shell-dropdown") ||
                    target.closest(".alter-messages-wrap") ||
                    target.closest(".alter-notifications-wrap") ||
                    target.closest(".alter-user-profile-wrap"))
            ) {
                return;
            }
            this.state.openMenu = null;
        };

        this._onDocKeyDown = (ev) => {
            if (ev.key === "Escape") {
                if (this.sharedState.dirtyLeavePrompt) {
                    ev.preventDefault();
                    this.uiState.cancelDirtyLeave();
                    return;
                }
                if (this.state.openMenu) {
                    ev.preventDefault();
                    const closed = this.state.openMenu;
                    this.state.openMenu = null;
                    const triggerMap = {
                        mode: '[data-testid="shell-mode-trigger"]',
                        lang: '[data-testid="shell-lang-trigger"]',
                        messages: '[data-testid="shell-messages-btn"]',
                        notifications: '[data-testid="shell-notifications-btn"]',
                        profile: '[data-testid="shell-user-profile-btn"]',
                    };
                    const sel = triggerMap[closed];
                    if (sel) {
                        window.requestAnimationFrame(() => {
                            document.querySelector(sel)?.focus?.({preventScroll: true});
                        });
                    }
                }
            }
        };

        onMounted(() => {
            document.addEventListener("pointerdown", this._onDocPointerDown);
            document.addEventListener("keydown", this._onDocKeyDown);
        });

        onWillUnmount(() => {
            document.removeEventListener("pointerdown", this._onDocPointerDown);
            document.removeEventListener("keydown", this._onDocKeyDown);
        });
    }

    get shellTone() {
        return this.sharedState.shellTone || "dark";
    }

    get isReducedMotion() {
        return Boolean(this.sharedState.reducedMotion || this.sharedState.animationLevel === "none");
    }

    get logoSrc() {
        return this.shellTone === "light"
            ? "/alter3d_workspace_ui/static/src/img/react_bits/alt-symbol.svg?v=4"
            : "/alter3d_workspace_ui/static/src/img/react_bits/alt-symbol-reverse.svg?v=4";
    }

    get homeNavItem() {
        const raw = this.sharedState.allowedNavItems || [];
        return (
            raw.find((i) => {
                const key = String(i.key || i.value || i.id || "").toLowerCase();
                return i.is_home || key === "overview" || key === "workspace";
            }) || {
                key: "overview",
                label: _t("Overview"),
                action_xmlid: "alter3d_workspace_ui.action_alter3d_adjustable_workspace_client",
                is_home: true,
            }
        );
    }

    get navItems() {
        const raw = this.sharedState.allowedNavItems || [];
        const appsEntry = {
            key: "__apps__",
            value: "__apps__",
            label: _t("Apps"),
            href: "#apps",
            isAppsToggle: true,
            testid: "shell-apps-btn",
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
                };
            });
        return [appsEntry, ...rest];
    }

    get isOverviewActive() {
        if (this.sharedState.launcherOpen) {
            return false;
        }
        const key = String(this.sharedState.activeRouteKey || "overview").toLowerCase();
        return key === "overview" || key === "workspace";
    }

    get activeRouteValue() {
        if (this.sharedState.launcherOpen) {
            return "__apps__";
        }
        return this.sharedState.activeRouteKey || "overview";
    }

    get isMobileRailOpen() {
        return Boolean(this.sharedState.mobileRailOpen);
    }

    get canGoBack() {
        void this.state.rev;
        return Boolean(this.sharedState.canGoBack || this.uiState?.canGoBack?.());
    }

    get modeItems() {
        return [
            {value: "dark", label: _t("Dark")},
            {value: "light", label: _t("Light")},
            {value: "mix", label: _t("Mix")},
        ];
    }

    get activeModeLabel() {
        const cur = this.sharedState.themeMode || "dark";
        const found = this.modeItems.find((m) => m.value === cur);
        return found ? found.label : _t("Dark");
    }

    get otherModeItems() {
        const cur = this.sharedState.themeMode || "dark";
        return this.modeItems.filter((m) => m.value !== cur);
    }

    get activeLangCode() {
        return this.sharedState.isFrench ? "FR" : "EN";
    }

    get otherLangItems() {
        if (this.sharedState.isFrench) {
            return [{code: "en_US", short: "EN", label: "English (EN)", testid: "shell-lang-en"}];
        }
        return [{code: "fr_FR", short: "FR", label: "Français (FR)", testid: "shell-lang-fr"}];
    }

    get showWaRestorePill() {
        return Boolean(
            this.sharedState.canViewWhatsapp && this.sharedState.waDisplayMode === "minimized"
        );
    }

    get waUnreadCount() {
        return Math.max(0, Number(this.sharedState.waUnreadCount || 0) || 0);
    }

    get internalUnreadCount() {
        return Math.max(0, Number(this.sharedState.internalUnreadCount || 0) || 0);
    }

    get totalUnreadMessages() {
        const wa = this.sharedState.canViewWhatsapp ? this.waUnreadCount : 0;
        return wa + this.internalUnreadCount;
    }

    get shellMessages() {
        return this.sharedState.shellMessages || {
            whatsappItems: [],
            internalItems: [],
            loading: false,
        };
    }

    get visibleShellMessages() {
        const box = this.shellMessages;
        const wa = this.sharedState.canViewWhatsapp ? box.whatsappItems || [] : [];
        const internal = box.internalItems || [];
        if (this.state.msgTab === "whatsapp") {
            return wa;
        }
        if (this.state.msgTab === "internal") {
            return internal;
        }
        return [...wa, ...internal].sort((a, b) => (b.sort_ts || 0) - (a.sort_ts || 0));
    }

    get unreadNotificationsCount() {
        return Math.max(0, Number(this.sharedState.shellNotifications?.unreadCount || 0) || 0);
    }

    get notificationItems() {
        return this.sharedState.shellNotifications?.items || [];
    }

    get profileDisplayName() {
        return String(this.sharedState.userProfile?.displayName || user?.name || "User").trim() || "User";
    }

    get profileAvatarUrl() {
        return (
            this.sharedState.userProfile?.imageDataUrl ||
            this.sharedState.userProfile?.avatarUrl ||
            (user?.userId ? `/web/image/res.users/${user.userId}/avatar_128` : "/web/static/img/placeholder.png")
        );
    }

    get hasCustomPhoto() {
        return Boolean(this.sharedState.userProfile?.hasCustomImage);
    }

    get showProfileAvatarImage() {
        const url = this.profileAvatarUrl;
        return Boolean(this.hasCustomPhoto && url && this.state.avatarFailedUrl !== url);
    }

    get profileInitials() {
        const parts = this.profileDisplayName
            .replace(/[^\p{L}\p{N}\s]/gu, " ")
            .trim()
            .split(/\s+/)
            .filter(Boolean);
        if (parts.length >= 2) {
            return (Array.from(parts[0])[0] + Array.from(parts[1])[0]).toUpperCase();
        }
        return Array.from(parts[0] || "U").slice(0, 2).join("").toUpperCase();
    }

    onAvatarError() {
        this.state.avatarFailedUrl = this.profileAvatarUrl || "broken";
    }

    get allowedCompanies() {
        return Array.isArray(this.sharedState.allowedCompanies) ? this.sharedState.allowedCompanies : [];
    }

    get activeCompanyId() {
        return Number(this.sharedState.companyId || 0);
    }

    get dirtyPrompt() {
        return this.sharedState.dirtyLeavePrompt || null;
    }

    get labels() {
        const isFr = Boolean(this.sharedState.isFrench);
        const tr = (enText, frFallback) => {
            const val = _t(enText);
            return isFr && val === enText ? frFallback : val;
        };
        return {
            skip: _t("Skip to content"),
            overview: _t("Overview"),
            back: tr("Back", "Retour"),
            erpNav: _t("ERP navigation"),
            displayMode: _t("Display mode"),
            apps: this.sharedState.launcherOpen ? _t("Overview") : _t("Apps"),
            restore: _t("Restore"),
            messages: _t("Messages"),
            notifications: tr("Notifications", "Notifications"),
            noNotifications: tr("No pending notifications", "Aucune notification en attente"),
            markAllRead: tr("Mark read", "Tout lu"),
            myActivities: tr("Activities", "Activités"),
            myProfile: tr("My profile", "Mon profil"),
            uploadPhoto: tr("Upload photo", "Changer la photo"),
            removePhoto: tr("Remove", "Retirer"),
            displayName: tr("Display name", "Nom affiché"),
            company: tr("Company", "Société"),
            preferences: tr("Preferences", "Préférences"),
            logout: _t("Log out"),
            all: _t("All"),
            internal: _t("Internal"),
            noMessages: _t("No messages"),
            unsavedTitle: _t("Unsaved changes"),
            unsavedBody: _t("Save or discard your changes before leaving this form?"),
            save: _t("Save"),
            discard: _t("Discard"),
            cancel: tr("Stay", "Rester"),
            erpUnreachableTitle: tr("ERP Connection Lost", "Connexion ERP perdue"),
            retry: tr("Retry", "Réessayer"),
            toggleNav: _t("Toggle navigation"),
            photoUpdated: tr("Profile updated.", "Profil mis à jour."),
            photoRemoved: tr("Profile photo removed.", "Photo de profil retirée."),
            badPhotoFormat: tr(
                "Use a PNG, JPEG, or WebP image under 5 MB.",
                "Utilisez une image PNG, JPEG ou WebP de moins de 5 Mo."
            ),
        };
    }

    get waSwipeActions() {
        const isFr = Boolean(this.sharedState.isFrench);
        const openRaw = _t("Open");
        const readRaw = _t("Mark read");
        return [
            {
                key: "open",
                label: isFr && openRaw === "Open" ? "Ouvrir" : openRaw,
                tone: "primary",
            },
            {
                key: "read",
                label: isFr && readRaw === "Mark read" ? "Lu" : readRaw,
                tone: "neutral",
            },
        ];
    }

    onSkipToContent(ev) {
        ev.preventDefault();
        const main =
            document.querySelector(".o_action_manager main") ||
            document.querySelector(".o_action_manager .o_content") ||
            document.querySelector(".o_action_manager");
        if (main instanceof HTMLElement) {
            if (!main.hasAttribute("tabindex")) {
                main.setAttribute("tabindex", "-1");
            }
            main.focus({preventScroll: false});
        }
    }

    onLogoPointerEnter(event) {
        const mark = this.logoMarkRef.el;
        if (!mark || event?.pointerType === "touch" || this.isReducedMotion || typeof mark.animate !== "function") {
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

    onLogoClick() {
        this.state.openMenu = null;
        this.uiState.openRoute(this.homeNavItem);
    }

    onBackClick() {
        this.state.openMenu = null;
        this.uiState.goBack();
    }

    onToggleMobileRail() {
        this.state.openMenu = null;
        this.uiState.setMobileRailOpen();
    }

    toggleShellMenu(name) {
        this.state.openMenu = this.state.openMenu === name ? null : name;
    }

    onSelectMode(item) {
        this.state.openMenu = null;
        if (item?.value) {
            this.uiState.setThemeMode(item.value);
        }
    }

    onSwitchLang(langCode) {
        this.state.openMenu = null;
        this.uiState.setLanguage(langCode);
    }

    onRestoreWhatsApp() {
        this.state.openMenu = null;
        this.uiState.restoreWhatsAppFromShell();
    }

    onToggleMessagesMenu() {
        const next = this.state.openMenu === "messages" ? null : "messages";
        this.state.openMenu = next;
        if (next === "messages") {
            this.uiState.loadShellMessages(true);
        }
    }

    onToggleNotificationsMenu() {
        const next = this.state.openMenu === "notifications" ? null : "notifications";
        this.state.openMenu = next;
        if (next === "notifications") {
            this.uiState.loadShellNotifications(true);
        }
    }

    async onMarkAllNotificationsRead() {
        await this.uiState.markNotificationsRead();
    }

    async onOpenMyActivities() {
        this.state.openMenu = null;
        try {
            await this.actionService.doAction({
                type: "ir.actions.act_window",
                name: this.labels.myActivities,
                res_model: "mail.activity",
                views: [[false, "list"], [false, "form"]],
                domain: [["user_id", "=", Number(user?.userId || 0)]],
                target: "current",
            });
        } catch {
            // Fallback to Discuss if mail.activity window is unavailable for role
            this.uiState.openRoute({key: "discuss", action_xmlid: "mail.action_discuss"});
        }
    }

    async onClickNotification(nf) {
        this.state.openMenu = null;
        if (!nf) {
            return;
        }
        if (nf.res_model && Number(nf.res_id) > 0) {
            try {
                await this.actionService.doAction({
                    type: "ir.actions.act_window",
                    res_model: nf.res_model,
                    res_id: Number(nf.res_id),
                    views: [[false, "form"]],
                    target: "current",
                });
                return;
            } catch {
                // Fall through to activities view
            }
        }
        await this.onOpenMyActivities();
    }

    onToggleProfileMenu() {
        const next = this.state.openMenu === "profile" ? null : "profile";
        this.state.openMenu = next;
        this.state.profileError = "";
        if (next === "profile") {
            this.state.profileNameDraft = this.profileDisplayName;
            this.uiState.loadUserProfile().then((prof) => {
                if (prof?.displayName && !this.state.profileSaving) {
                    this.state.profileNameDraft = prof.displayName;
                }
            });
        }
    }

    onProfileNameInput(ev) {
        this.state.profileNameDraft = ev?.target?.value || "";
        this.state.profileError = "";
    }

    onTriggerPhotoInput() {
        this.state.profileError = "";
        this.photoInputRef.el?.click?.();
    }

    async onPhotoFileSelected(ev) {
        const input = ev?.target;
        const file = input?.files?.[0];
        if (input) {
            input.value = "";
        }
        if (!file || this.state.profileSaving) {
            return;
        }
        if (!ALLOWED_AVATAR_MIMES.has(file.type) || file.size <= 0 || file.size > MAX_AVATAR_UPLOAD_BYTES) {
            this.state.profileError = this.labels.badPhotoFormat;
            return;
        }
        this.state.profileSaving = true;
        this.state.profileError = "";
        try {
            const dataUrl = await new Promise((resolve, reject) => {
                const reader = new FileReader();
                reader.onload = () => resolve(String(reader.result || ""));
                reader.onerror = () => reject(new Error("File read error"));
                reader.readAsDataURL(file);
            });
            const trimmedName = String(this.state.profileNameDraft || "").trim() || this.profileDisplayName;
            await this.uiState.updateUserProfile(trimmedName, dataUrl);
            this.notification?.add?.(this.labels.photoUpdated, {type: "success"});
        } catch (err) {
            this.state.profileError = err?.data?.message || err?.message || this.labels.badPhotoFormat;
        } finally {
            this.state.profileSaving = false;
        }
    }

    async onRemoveProfilePhoto() {
        if (this.state.profileSaving) {
            return;
        }
        this.state.profileSaving = true;
        this.state.profileError = "";
        try {
            const trimmedName = String(this.state.profileNameDraft || "").trim() || this.profileDisplayName;
            await this.uiState.updateUserProfile(trimmedName, "");
            this.notification?.add?.(this.labels.photoRemoved, {type: "info"});
        } catch (err) {
            this.state.profileError = err?.data?.message || err?.message || "Error";
        } finally {
            this.state.profileSaving = false;
        }
    }

    async onSaveProfileName() {
        const cleaned = String(this.state.profileNameDraft || "").trim();
        if (!cleaned || this.state.profileSaving) {
            return;
        }
        this.state.profileSaving = true;
        this.state.profileError = "";
        try {
            await this.uiState.updateUserProfile(cleaned, null);
            this.notification?.add?.(this.labels.photoUpdated, {type: "success"});
        } catch (err) {
            this.state.profileError = err?.data?.message || err?.message || "Error";
        } finally {
            this.state.profileSaving = false;
        }
    }

    onSwitchCompany(companyId) {
        this.state.openMenu = null;
        this.uiState.switchCompany(companyId);
    }

    async onOpenPreferences() {
        this.state.openMenu = null;
        try {
            const actionDesc = await this.orm.call("res.users", "action_get", []);
            if (actionDesc && typeof actionDesc === "object") {
                actionDesc.res_id = Number(user?.userId || this.sharedState.userProfile?.userId || 0);
                await this.actionService.doAction(actionDesc);
                return;
            }
        } catch {
            // Fallback to Alter dashboard settings
        }
        await this.actionService.doAction("alter3d_workspace_ui.action_alter3d_my_dashboard_settings");
    }

    onLogout() {
        this.state.openMenu = null;
        try {
            window.navigator.serviceWorker?.controller?.postMessage("user_logout");
        } catch {
            // Ignore
        }
        window.location.href = "/web/session/logout";
    }

    onSelectMsgTab(tab) {
        this.state.msgTab = tab;
    }

    onClickShellMessage(msg) {
        this.state.openMenu = null;
        if (!msg) {
            return;
        }
        if (msg.source === "whatsapp") {
            this.uiState.openWhatsAppThreadFromShell(msg.thread_key);
        } else {
            this.uiState.openInternalMessageFromShell(msg);
        }
    }

    onSwipeMessageAction(action, msg) {
        if (!action || !msg) {
            return;
        }
        if (action.key === "open") {
            this.onClickShellMessage(msg);
        } else if (action.key === "read" && msg.source === "whatsapp") {
            this.uiState.markWhatsappReadFromShell(msg.thread_key);
        }
    }

    onRetryConnection() {
        this.uiState.retryConnection();
    }

    onSaveDirtyLeave() {
        this.uiState.confirmDirtyLeave("save");
    }

    onDiscardDirtyLeave() {
        this.uiState.confirmDirtyLeave("discard");
    }

    onCancelDirtyLeave() {
        this.uiState.cancelDirtyLeave();
    }
}

AlterTopShell.template = "alter3d_workspace_ui.AlterTopShell";
AlterTopShell.components = {AnimatedList, FuzzyText, SwipeRow};
AlterTopShell.props = {
    navBar: {type: Object, optional: true},
};

Object.assign(NavBar.components, {AlterTopShell, AlterLateralRail, AlterAppSubNav});

patch(NavBar.prototype, {
    setup() {
        super.setup();
        this.alterUiState = useService("alter3d_ui_state");
    },
});
