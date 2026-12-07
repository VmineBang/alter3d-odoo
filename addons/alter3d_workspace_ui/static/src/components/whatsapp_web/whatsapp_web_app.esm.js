/* License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl-3.0). */

import {Component, onMounted, onWillStart, onWillUnmount, useRef, useState} from "@odoo/owl";
import {_t} from "@web/core/l10n/translation";
import {registry} from "@web/core/registry";
import {useService} from "@web/core/utils/hooks";
import {VoicePill} from "@alter3d_workspace_ui/components/react_bits/voice_pill.esm";

const WA_PREFS_STORAGE_KEY = "alter3d_wa_prefs_v1";
const MAX_OUTBOUND_MEDIA_BYTES = 16 * 1024 * 1024; // 16 MB

function loadLocalWaPrefs() {
    try {
        const raw = window.localStorage.getItem(WA_PREFS_STORAGE_KEY);
        if (raw) {
            const parsed = JSON.parse(raw);
            if (parsed && typeof parsed === "object") {
                return {
                    soundEnabled: parsed.soundEnabled !== false,
                    desktopAlertsEnabled: Boolean(parsed.desktopAlertsEnabled),
                    starredIds: Array.isArray(parsed.starredIds) ? parsed.starredIds.map(String) : [],
                    archivedIds: Array.isArray(parsed.archivedIds) ? parsed.archivedIds.map(String) : [],
                };
            }
        }
    } catch {
        // Ignore storage errors
    }
    return {
        soundEnabled: true,
        desktopAlertsEnabled: false,
        starredIds: [],
        archivedIds: [],
    };
}

function saveLocalWaPrefs(prefs) {
    try {
        window.localStorage.setItem(WA_PREFS_STORAGE_KEY, JSON.stringify(prefs));
    } catch {
        // Ignore storage errors
    }
}

function readFileAsDataUrl(file) {
    return new Promise((resolve, reject) => {
        const reader = new FileReader();
        reader.onload = () => resolve(String(reader.result || ""));
        reader.onerror = () => reject(new Error("File read failed"));
        reader.readAsDataURL(file);
    });
}

export class Alter3dWhatsAppWebApp extends Component {
    setup() {
        this.orm = useService("orm");
        this.actionService = useService("action");
        this.notification = useService("notification");
        this.uiState = useService("alter3d_ui_state");
        this.sharedState = useState(this.uiState.state);

        this.feedRef = useRef("waWebFeed");
        this.paramsCloseBtnRef = useRef("paramsCloseBtn");
        this.mediaFileInputRef = useRef("mediaFileInput");
        this._paramsTriggerEl = null;
        this._syncInterval = null;
        this._qrInterval = null;

        this.boundOnVoiceTranscript = this.onVoiceTranscript.bind(this);
        this.boundOnVoiceStop = this.onVoiceStop.bind(this);

        this._onDocClick = () => {
            if (this.state.headerMenuOpen) {
                this.state.headerMenuOpen = false;
            }
        };

        this._onDocKeyDown = (ev) => {
            if (ev.key !== "Escape") {
                return;
            }
            if (this.state.lightboxMedia) {
                ev.preventDefault();
                this.closeLightbox();
            } else if (this.state.settingsOpen) {
                ev.preventDefault();
                this.closeQrSettings();
            } else if (this.state.headerMenuOpen) {
                ev.preventDefault();
                this.state.headerMenuOpen = false;
            } else if (this.state.newChatOpen) {
                ev.preventDefault();
                this.closeNewChatPopover();
            }
        };

        const localPrefs = loadLocalWaPrefs();

        this.state = useState({
            loading: true,
            loadError: "",
            waData: {
                threads: [],
                sessions: [],
                customers: [],
                linkable_customers: [],
                quotations: [],
                messages: [],
                families: [],
                is_disconnected: false,
                connection_message: "",
            },
            paramsData: {
                can_manage_lines: false,
                can_purge_demo: false,
                demo_messages_count: 0,
                synced_contacts_count: 0,
                gdrive_storage: {
                    offsite_status: "local_only",
                    offsite_encrypted: false,
                    encryption_cipher: "AES-256-GCM",
                    last_backup_ref: "",
                    last_backup_at: "",
                    wa_media_count: 0,
                    wa_media_size_mb: 0,
                    synced_contacts_count: 0,
                },
                lines: [],
            },
            stripSection: "chats", // 'chats' | 'status' | 'media' | 'starred' | 'archive'
            chatFilter: "all",     // 'all' | 'unread' | 'clients'
            mediaTabFilter: "all", // 'all' | 'image' | 'audio' | 'document'
            starredIds: localPrefs.starredIds,
            archivedIds: localPrefs.archivedIds,
            soundEnabled: localPrefs.soundEnabled,
            desktopAlertsEnabled: localPrefs.desktopAlertsEnabled,
            activeThreadId: this.sharedState.waActiveThreadKey || "",
            searchQuery: "",
            lineFilter: "all",
            mobilePane: this.sharedState.waActiveThreadKey ? "thread" : "list",
            selectedCustomerId: "",
            selectedSessionId: "",
            selectedQuoteId: "",
            selectedFamily: "order_ready",
            draftText: "",
            stagedMedia: null,
            pendingEmptyDocPick: false,
            linkTargetPartnerId: "",
            linkSearchQuery: "",
            linkingPartner: false,
            downloadingMediaIds: {},
            brokenAvatars: {},
            headerMenuOpen: false,
            newChatOpen: false,
            lightboxMedia: null,
            approvingId: 0,
            sending: false,
            sendingDevis: false,
            settingsOpen: false,
            paramsLineId: 0,
            lineBusy: false,
            qrSessionId: 0,
            qrLoading: false,
            qrData: null,
            qrError: "",
        });

        onWillStart(async () => {
            await this.loadInbox(true);
        });

        onMounted(() => {
            document.addEventListener("keydown", this._onDocKeyDown);
            document.addEventListener("click", this._onDocClick);
            this._syncInterval = window.setInterval(() => {
                if (typeof document !== "undefined" && document.visibilityState === "visible") {
                    this.loadInbox(false);
                }
            }, 9000);
        });

        onWillUnmount(() => {
            document.removeEventListener("keydown", this._onDocKeyDown);
            document.removeEventListener("click", this._onDocClick);
            if (this._syncInterval) {
                window.clearInterval(this._syncInterval);
                this._syncInterval = null;
            }
            if (this._qrInterval) {
                window.clearInterval(this._qrInterval);
                this._qrInterval = null;
            }
        });
    }

    get isFrench() {
        return Boolean(this.sharedState?.isFrench);
    }

    get surfaceTone() {
        const mode = String(this.sharedState?.themeMode || "").toLowerCase();
        if (mode === "light" || mode === "mix") {
            return "light";
        }
        if (mode === "dark") {
            return "dark";
        }
        if (typeof document !== "undefined") {
            const attr = document.documentElement?.dataset?.alterSurface || document.body?.dataset?.alterSurface;
            if (attr === "light") {
                return "light";
            }
        }
        return "dark";
    }

    _tr(enText, frText) {
        const val = _t(enText);
        return this.isFrench && val === enText ? frText : val;
    }

    get ui() {
        return {
            whatsapp: "WhatsApp",
            chatsTab: this._tr("Chats", "Discussions"),
            statusTab: this._tr("Updates & dispatches", "Statuts & envois"),
            mediaTab: this._tr("Media", "Médias"),
            starredTab: this._tr("Starred", "Importants"),
            archiveTab: this._tr("Archived", "Archivés"),
            newChat: this._tr("New chat", "Nouvelle discussion"),
            moreActions: this._tr("Menu", "Menu"),
            addErpCustomer: this._tr("Create customer in ERP", "Nouveau client ERP"),
            filterAll: this._tr("All", "Toutes"),
            filterUnread: this._tr("Unread", "Non lues"),
            filterClients: this._tr("Clients", "Clients"),
            filterContacts: this._tr("Contacts", "Contacts"),
            phoneContactsLabel: this._tr("WhatsApp Business contacts", "Contacts WhatsApp Business"),
            allLinesShort: this._tr("Lines", "Lignes"),
            allLines: this._tr("All lines", "Toutes les lignes"),
            photosLabel: this._tr("Photos", "Photos"),
            voiceLabel: this._tr("Voice", "Vocaux"),
            docsLabel: this._tr("Documents", "Documents"),
            photoFallback: this._tr("Photo", "Photo"),
            videoFallback: this._tr("Video", "Vidéo"),
            voiceFallback: this._tr("Voice message", "Message vocal"),
            noMediaItems: this._tr("No media files in current conversations.", "Aucun média dans les discussions."),
            emptySendDoc: this._tr("Send document", "Envoyer un document"),
            emptyAddContact: this._tr("Link / Add contact", "Lier / Ajouter le contact"),
            emptySendQuote: this._tr("Send quote PDF", "Envoyer un devis PDF"),
            emptySecurityFooter: this._tr(
                "R-21 transactional line · Private media backed up with AES-256-GCM",
                "Ligne transactionnelle R-21 · Médias privés sauvegardés en AES-256-GCM"
            ),
            linkInlinePrompt: this._tr(
                "Link this number to an ERP customer to send quotes or files:",
                "Associer ce contact à un client ERP pour envoyer devis et fichiers :"
            ),
            chooseCustomer: this._tr("Select ERP customer…", "Choisir un client ERP…"),
            linkBtn: this._tr("Link contact", "Lier le contact"),
            newCustomerBtn: this._tr("+ New client", "+ Nouveau client"),
            attachMedia: this._tr("Attach photo, video, audio or PDF", "Joindre photo, vidéo, audio ou PDF"),
            captionPlaceholder: this._tr("Add a caption…", "Ajouter une légende…"),
            download: this._tr("Download", "Télécharger"),
            paramsTitle: this._tr("WhatsApp Parameters", "Paramètres WhatsApp"),
            paramsShort: this._tr("Parameters", "Paramètres"),
            paramsSubtitle: this._tr(
                "Lines 1 & 2, contacts & media sync, Google Drive storage",
                "Lignes 1 & 2, synchro contacts & médias, stockage Google Drive"
            ),
            linesSection: this._tr("Business lines", "Lignes WhatsApp"),
            notPairedYet: this._tr("Not paired yet", "Non jumelée"),
            connectQr: this._tr("Connect QR", "Connecter QR"),
            syncContactsMedia: this._tr("Sync contacts & media", "Synchroniser contacts & médias"),
            restartInstance: this._tr("Restart", "Redémarrer"),
            logoutLine: this._tr("Log out", "Déconnecter"),
            gdriveSection: this._tr("Google Drive Encrypted Storage", "Stockage chiffré Google Drive"),
            filesWord: this._tr("media files", "fichiers médias"),
            contactsWord: this._tr("contacts", "contacts"),
            privateMediaHint: this._tr("private attachments", "pièces privées"),
            lastBackupLabel: this._tr("Last verified backup", "Dernière sauvegarde vérifiée"),
            evoSettingsSection: this._tr("Live instance settings", "Réglages d’instance"),
            readReceipts: this._tr("Read receipts", "Confirmations de lecture"),
            readReceiptsHint: this._tr(
                "Mark incoming customer messages as read on WhatsApp",
                "Marquer les messages reçus comme lus sur WhatsApp"
            ),
            alwaysOnline: this._tr("Always online", "Toujours en ligne"),
            alwaysOnlineHint: this._tr(
                "Keep active WhatsApp session online during workshop hours",
                "Maintenir la ligne en ligne pendant les horaires atelier"
            ),
            rejectCalls: this._tr("Reject voice/video calls", "Refuser les appels WhatsApp"),
            rejectCallsHint: this._tr(
                "Decline incoming WhatsApp calls automatically",
                "Refuser automatiquement les appels entrants"
            ),
            alertsSection: this._tr("Notifications", "Notifications"),
            notifSound: this._tr("Notification sound", "Son de notification"),
            notifSoundHint: this._tr("Play a short tone on new messages", "Jouer un signal discret à réception"),
            desktopAlerts: this._tr("Desktop alerts", "Alertes bureau"),
            desktopAlertsHint: this._tr("Show browser banner for unread chats", "Afficher une bannière navigateur"),
            cleanupSection: this._tr("Clean test threads", "Nettoyage des messages démo"),
            cleanupHint: this._tr(
                "Deletes non-live demo and simulation messages in the active company only. Real customer chats stay untouched.",
                "Supprime uniquement les messages démo/simulation de la société active. Les discussions réelles restent intactes."
            ),
            purgeDemoBtn: this._tr("Purge demo messages", "Purger messages démo"),
            noStatusUpdates: this._tr("No recent dispatch updates.", "Aucun envoi récent."),
            noStarredChats: this._tr("No starred conversations.", "Aucune discussion marquée."),
            noArchivedChats: this._tr("No archived conversations.", "Aucune discussion archivée."),
            loadingQr: this._tr("Loading QR…", "Chargement du QR…"),
            search: this._tr("Search or start a new chat", "Rechercher ou démarrer une discussion"),
            connected: this._tr("Connected", "Connecté"),
            qrPending: this._tr("Scan QR", "Scanner QR"),
            disconnected: this._tr("Disconnected", "Déconnecté"),
            noChats: this._tr("No conversations found.", "Aucune discussion trouvée."),
            noMessages: this._tr("No messages in this conversation.", "Aucun message dans cette discussion."),
            replyPlaceholder: this._tr("Type a message", "Écrire un message"),
            send: this._tr("Send", "Envoyer"),
            quotePdf: this._tr("Quote PDF", "Devis PDF"),
            dispatchUpdate: this._tr("Ready update", "Commande prête"),
            customer: this._tr("Client", "Client"),
            linkNotice: this._tr(
                "Link this contact to an ERP customer first.",
                "Associez d'abord ce contact à un client ERP."
            ),
            back: this._tr("Chats", "Discussions"),
            overview: this._tr("Overview", "Vue d’ensemble"),
            fullLog: this._tr("Message log", "Journal des messages"),
            lineSettings: this._tr("Lines & QR", "Lignes & QR"),
            sessionManager: this._tr("Advanced sessions", "Sessions avancées"),
            scanQrHint: this._tr(
                "Open WhatsApp -> Linked Devices -> Link a Device and scan:",
                "Ouvrez WhatsApp -> Appareils connectés -> Connecter un appareil et scannez :"
            ),
            refreshStatus: this._tr("Refresh status", "Actualiser le statut"),
            alreadyConnected: this._tr(
                "This WhatsApp line is connected and syncing live.",
                "Cette ligne WhatsApp est connectée et synchronisée en direct."
            ),
            close: this._tr("Close", "Fermer"),
            retry: this._tr("Retry", "Réessayer"),
            pairingCodeLabel: this._tr("Pairing code", "Code d'appairage"),
            qrAlt: this._tr("WhatsApp QR code", "QR code WhatsApp"),
            loadErrorFallback: this._tr("Unable to load WhatsApp.", "Impossible de charger WhatsApp."),
            sendFailedFallback: this._tr("Message send failed.", "Échec d'envoi du message."),
            mediaTooLarge: this._tr("File exceeds 16 MB WhatsApp limit.", "Le fichier dépasse la limite de 16 Mo."),
            devisFailedFallback: this._tr("Quote PDF send failed.", "Échec d'envoi du devis PDF."),
            qrFailedFallback: this._tr("Unable to load QR.", "Impossible de charger le QR."),
            settingsFailedFallback: this._tr("Settings update failed.", "Échec de mise à jour des réglages."),
            actionDoneFallback: this._tr("Done.", "Terminé."),
            actionFailedFallback: this._tr("Action failed.", "Échec de l'action."),
            purgeFailedFallback: this._tr("Purge failed.", "Échec de la purge."),
            linkFilterPlaceholder: this._tr("Filter name or number...", "Filtrer nom ou numéro..."),
            downloadMediaRetry: this._tr("Download", "Télécharger"),
            downloadingMedia: this._tr("Loading…", "Chargement…"),
            mediaExpiredNotice: this._tr(
                "Media expired on WhatsApp (sent before pairing). Ask the sender to resend or open it on your phone.",
                "Média expiré sur WhatsApp (envoyé avant la connexion). Demandez son renvoi ou ouvrez-le sur le téléphone."
            ),
            mediaLoadedNotice: this._tr("Media downloaded.", "Média téléchargé."),
            approveSendBtn: this._tr("✓ Approve & Send", "✓ Approuver & Envoyer"),
            cancelSendBtn: this._tr("✕ Cancel", "✕ Annuler"),
            pendingApprovalTitle: this._tr("Pending PDF approvals", "PDF en attente d'approbation"),
            pendingApprovalBadge: this._tr("Pending approval", "En attente d'approbation"),
            funnelLeads: this._tr("Leads 30d", "Leads 30j"),
            funnelValidated: this._tr("Validated", "Fiches"),
            funnelQuotes: this._tr("Quotes", "Devis"),
            funnelSales: this._tr("Sales", "Ventes"),
        };
    }

    get leadFunnel() {
        return this.state.waData?.lead_funnel || null;
    }

    get pendingApprovals() {
        return Array.isArray(this.state.waData?.pending_approvals) ? this.state.waData.pending_approvals : [];
    }

    get canApproveOutbound() {
        return Boolean(this.state.waData?.can_approve_outbound);
    }

    async onApprovePendingPdf(msgId, ev = null) {
        if (ev) {
            ev.stopPropagation();
        }
        const mid = Number(msgId || 0);
        if (!mid || this.state.approvingId) {
            return;
        }
        this.state.approvingId = mid;
        try {
            await this.orm.call("alter3d.user.dashboard", "rpc_approve_wa_outbound", [mid]);
            await this.loadInbox(false);
            this.notification.add(
                this.isFrench ? "Document PDF approuvé et envoyé sur WhatsApp." : "PDF approved and dispatched on WhatsApp.",
                {type: "success"}
            );
        } catch (err) {
            this.notification.add(err?.data?.message || err?.message || this.ui.actionFailedFallback, {type: "danger"});
        } finally {
            this.state.approvingId = 0;
        }
    }

    async onCancelPendingPdf(msgId, ev = null) {
        if (ev) {
            ev.stopPropagation();
        }
        const mid = Number(msgId || 0);
        if (!mid || this.state.approvingId) {
            return;
        }
        this.state.approvingId = mid;
        try {
            await this.orm.call("alter3d.user.dashboard", "rpc_cancel_wa_outbound", [mid]);
            await this.loadInbox(false);
            this.notification.add(
                this.isFrench ? "Envoi PDF WhatsApp annulé." : "Outbound WhatsApp PDF cancelled.",
                {type: "info"}
            );
        } catch (err) {
            this.notification.add(err?.data?.message || err?.message || this.ui.actionFailedFallback, {type: "danger"});
        } finally {
            this.state.approvingId = 0;
        }
    }

    formatMessageText(raw) {
        const txt = String(raw || "");
        if (!txt) {
            return "";
        }
        const trimmed = txt.trim();
        if (trimmed === "[Image]" || trimmed === "[Sticker]") {
            return this.ui.photoFallback;
        }
        if (trimmed === "[Video]") {
            return this.ui.videoFallback;
        }
        if (trimmed === "[Voice Note]") {
            return this.ui.voiceFallback;
        }
        if (trimmed === "[Document]") {
            return "Document";
        }
        if (trimmed.startsWith("[") && trimmed.endsWith("]") && trimmed.toLowerCase().includes("media")) {
            return this.ui.photoFallback;
        }
        return txt;
    }

    formatVoiceDuration(secVal) {
        const total = Math.max(0, Math.round(Number(secVal || 0)));
        const mins = Math.floor(total / 60);
        const secs = total % 60;
        return `${mins}:${secs < 10 ? "0" : ""}${secs}`;
    }

    getPreviewMediaIcon(th) {
        const kind = th?.last_attachment_kind || "none";
        let icon = "";
        if (kind === "image") {
            icon = "📷";
        } else if (kind === "video") {
            icon = "🎥";
        } else if (kind === "audio" || kind === "voice_ogg_opus" || th?.has_voice_note) {
            icon = "🎤";
        } else if (kind === "document" || kind === "pdf_a4" || kind === "pdf_a6") {
            icon = "📄";
        }
        if (icon && String(th?.preview || "").trimStart().startsWith(icon)) {
            return "";
        }
        return icon;
    }

    getMediaIconClass(kind, isVoice) {
        if (isVoice || kind === "audio" || kind === "voice_ogg_opus") {
            return "fa fa-microphone";
        }
        if (kind === "video") {
            return "fa fa-video-camera";
        }
        if (kind === "image") {
            return "fa fa-camera";
        }
        return "fa fa-file-pdf-o";
    }

    getDocBadge(wm) {
        const fname = String(wm?.media_filename || wm?.attachment_name || "").toLowerCase();
        if (fname.endsWith(".3mf")) {
            return "3MF";
        }
        if (fname.endsWith(".stl")) {
            return "STL";
        }
        if (fname.endsWith(".pdf") || wm?.attachment_kind === "pdf_a4" || wm?.attachment_kind === "pdf_a6") {
            return "PDF";
        }
        return "DOC";
    }

    shouldShowMediaCaption(wm, defaultLabel) {
        const cap = String(wm?.media_caption || wm?.body || "").trim();
        if (!cap) {
            return false;
        }
        return cap !== defaultLabel && cap !== "Photo" && cap !== "Vidéo" && cap !== "Video";
    }

    shouldShowDocCaption(wm) {
        const cap = String(wm?.media_caption || wm?.body || "").trim();
        const fname = String(wm?.media_filename || wm?.attachment_name || "").trim();
        if (!cap || cap === "Document" || cap === fname) {
            return false;
        }
        return true;
    }

    get sidebarHeading() {
        if (this.state.stripSection === "status") {
            return this.ui.statusTab;
        }
        if (this.state.stripSection === "media") {
            return this.ui.mediaTab;
        }
        if (this.state.stripSection === "starred") {
            return this.ui.starredTab;
        }
        if (this.state.stripSection === "archive") {
            return this.ui.archiveTab;
        }
        return this.ui.chatsTab;
    }

    get emptyListMessage() {
        if (this.state.stripSection === "starred") {
            return this.ui.noStarredChats;
        }
        if (this.state.stripSection === "archive") {
            return this.ui.noArchivedChats;
        }
        return this.ui.noChats;
    }

    get sessions() {
        return this.state.waData?.sessions || [];
    }

    get consentedCustomers() {
        return this.state.waData?.customers || [];
    }

    get syncedPhoneContacts() {
        const list = this.state.waData?.phone_contacts || [];
        const q = (this.state.searchQuery || "").trim().toLowerCase();
        if (!q) {
            return list;
        }
        return list.filter(
            (c) =>
                String(c.name || "").toLowerCase().includes(q) ||
                String(c.phone_display || "").toLowerCase().includes(q)
        );
    }

    get syncedPhoneContactsTotal() {
        return (this.state.waData?.phone_contacts || []).length;
    }

    selectSyncedPhoneContact(contact) {
        if (!contact) {
            return;
        }
        const ph = String(contact.phone_display || "").replace(/\D/g, "");
        const existing = this.threads.find((th) => {
            const thPh = String(th.phone_display || "").replace(/\D/g, "");
            return (ph && thPh && thPh === ph) || (contact.name && th.person === contact.name);
        });
        this.state.newChatOpen = false;
        if (existing) {
            this.selectThread(existing);
            return;
        }
        this.state.searchQuery = contact.name || contact.phone_display || "";
        this.notification.add(
            this.isFrench
                ? `${contact.name} (${contact.phone_display || ""}) — synchronisé depuis le téléphone.`
                : `${contact.name} (${contact.phone_display || ""}) — synced from phone.`,
            {type: "info"}
        );
    }

    get linkableCustomers() {
        const list = this.state.waData?.linkable_customers;
        if (Array.isArray(list) && list.length) {
            return list;
        }
        return this.consentedCustomers;
    }

    get filteredLinkableCustomers() {
        const list = this.linkableCustomers;
        const q = (this.state.linkSearchQuery || "").trim().toLowerCase();
        if (!q) {
            return list;
        }
        return list.filter(
            (lc) =>
                String(lc.name || "").toLowerCase().includes(q) ||
                String(lc.phone_display || "").toLowerCase().includes(q)
        );
    }

    get filteredLinkablePhoneContacts() {
        const list = this.state.waData?.phone_contacts || [];
        const q = (this.state.linkSearchQuery || "").trim().toLowerCase();
        if (!q) {
            return list;
        }
        return list.filter(
            (pc) =>
                String(pc.name || "").toLowerCase().includes(q) ||
                String(pc.phone_display || "").toLowerCase().includes(q)
        );
    }

    get hasConnectedLine() {
        return this.sessions.some((s) => s.state === "connected");
    }

    get connectedLineInitials() {
        const pLines = this.parameterLines;
        const conn = pLines.find((l) => l.state === "connected") || pLines[0];
        return conn?.initials || "WA";
    }

    get connectedLineBadgeTitle() {
        const pLines = this.parameterLines;
        const conn = pLines.find((l) => l.state === "connected") || pLines[0];
        if (!conn) {
            return this.ui.paramsTitle;
        }
        return `${conn.slot_badge}${conn.phone_display ? " · " + conn.phone_display : ""}`;
    }

    get gdriveSummary() {
        const gd = this.state.paramsData?.gdrive_storage || {};
        return {
            offsite_status: gd.offsite_status || "local_only",
            offsite_encrypted: Boolean(gd.offsite_encrypted),
            encryption_cipher: gd.encryption_cipher || "AES-256-GCM",
            last_backup_ref: gd.last_backup_ref || "",
            last_backup_at: gd.last_backup_at || "",
            wa_media_count: Number(gd.wa_media_count || 0),
            wa_media_size_mb: Number(gd.wa_media_size_mb || 0),
            synced_contacts_count: Number(gd.synced_contacts_count || this.state.paramsData?.synced_contacts_count || 0),
        };
    }

    get gdriveStatusLabel() {
        const st = this.gdriveSummary.offsite_status;
        if (st === "uploaded_verified") {
            return this._tr("Google Drive · Encrypted", "Google Drive · Chiffré");
        }
        if (st === "failed") {
            return this._tr("Sync warning", "Alerte synchro");
        }
        return this._tr("Local ready", "Sauvegarde locale");
    }

    get gdriveStatusToneClass() {
        const st = this.gdriveSummary.offsite_status;
        if (st === "uploaded_verified") {
            return "wa-gdrive-badge is-verified";
        }
        if (st === "failed") {
            return "wa-gdrive-badge is-failed";
        }
        return "wa-gdrive-badge is-local";
    }

    get totalUnreadCount() {
        return Math.max(0, Number(this.state.waData?.unread_total || 0) || 0);
    }

    get parameterLines() {
        const pLines = this.state.paramsData?.lines || [];
        if (pLines.length) {
            return pLines;
        }
        return this.sessions.map((s, idx) => {
            const slot = s.line_slot || (idx === 0 ? "line_1_owner" : "line_2_partner");
            const isPartner = slot === "line_2_partner";
            const badge = isPartner
                ? "Ligne 2 · Chahine"
                : slot === "line_1_owner"
                  ? "Ligne 1 · Amine"
                  : s.name || `Ligne ${idx + 1}`;
            return {
                id: s.id,
                exists_in_db: true,
                name: s.name,
                line_slot: slot,
                slot_badge: badge,
                push_name: s.push_name || s.name,
                initials: isPartner ? "CC" : "CA",
                phone_display: s.phone_display || "",
                transport_mode: s.transport_mode || "simulation",
                state: s.state || "disconnected",
                read_receipts: true,
                always_online: false,
                reject_calls: false,
            };
        });
    }

    get existingLines() {
        return this.parameterLines.filter((l) => l.exists_in_db && l.id > 0);
    }

    get activeSettingsLine() {
        const list = this.existingLines;
        if (!list.length) {
            return null;
        }
        return list.find((l) => Number(l.id) === Number(this.state.paramsLineId)) || list[0];
    }

    get recentDispatches() {
        const msgs = this.state.waData?.messages || [];
        return msgs.filter((m) => m.direction === "outbound").slice(-10).reverse();
    }

    get galleryMessages() {
        const msgs = (this.state.waData?.messages || []).filter(
            (m) => m.attachment_kind && m.attachment_kind !== "none"
        );
        const f = this.state.mediaTabFilter;
        const filtered = msgs.filter((m) => {
            if (f === "all") {
                return true;
            }
            if (f === "image") {
                return m.attachment_kind === "image" || m.attachment_kind === "video";
            }
            if (f === "audio") {
                return m.is_voice_note || m.attachment_kind === "audio" || m.attachment_kind === "voice_ogg_opus";
            }
            if (f === "document") {
                return (
                    m.attachment_kind === "document" ||
                    m.attachment_kind === "pdf_a4" ||
                    m.attachment_kind === "pdf_a6"
                );
            }
            return true;
        });
        return filtered.slice().reverse();
    }

    get threads() {
        const raw = this.state.waData?.threads || [];
        const pLines = this.state.paramsData?.lines || [];
        const hasLiveConnected = pLines.some(
            (l) => l.transport_mode === "live" && l.state === "connected"
        );
        if (!hasLiveConnected) {
            return raw;
        }
        return raw.filter((th) => Array.isArray(th.messages) && th.messages.length > 0);
    }

    isThreadStarred(threadId) {
        return this.state.starredIds.includes(String(threadId));
    }

    isThreadArchived(threadId) {
        return this.state.archivedIds.includes(String(threadId));
    }

    get filteredThreads() {
        const q = (this.state.searchQuery || "").trim().toLowerCase();
        const lineF = String(this.state.lineFilter || "all");
        const sec = this.state.stripSection;
        const cFilter = this.state.chatFilter;

        return this.threads.filter((th) => {
            const tid = String(th.id);
            const archived = this.isThreadArchived(tid);
            if (sec === "archive") {
                if (!archived) {
                    return false;
                }
            } else if (sec === "starred") {
                if (!this.isThreadStarred(tid)) {
                    return false;
                }
            } else if (archived) {
                return false;
            }
            if (cFilter === "unread" && !(Number(th.unread_count || 0) > 0)) {
                return false;
            }
            if (cFilter === "clients" && !th.is_linked) {
                return false;
            }
            if (lineF !== "all" && String(th.session_id || "") !== lineF) {
                return false;
            }
            if (!q) {
                return true;
            }
            const hay = `${th.person || ""} ${th.phone_display || ""} ${th.preview || ""}`.toLowerCase();
            return hay.includes(q);
        });
    }

    get activeThread() {
        if (!this.state.activeThreadId) {
            return null;
        }
        const list = this.threads;
        return list.find((t) => String(t.id) === String(this.state.activeThreadId)) || null;
    }

    get threadQuotes() {
        const th = this.activeThread;
        if (!th || !th.partner_id) {
            return [];
        }
        const pid = Number(th.partner_id);
        const all = this.state.waData?.quotations || [];
        const matched = all.filter((q) => Number(q.partner_id) === pid);
        return matched.length ? matched : all;
    }

    isUnlinked(th) {
        return Boolean(th && !th.partner_id);
    }

    getShortLineOption(sess) {
        if (sess?.line_slot === "line_1_owner") {
            return this.isFrench ? "Ligne 1" : "Line 1";
        }
        if (sess?.line_slot === "line_2_partner") {
            return this.isFrench ? "Ligne 2" : "Line 2";
        }
        return sess?.phone_display || sess?.name || "WhatsApp";
    }

    getSessionPillClass(sess) {
        if (sess?.state === "connected") {
            return "wa-web-line-pill is-connected";
        }
        if (sess?.state === "qr_pending" || sess?.state === "connecting") {
            return "wa-web-line-pill is-qr";
        }
        return "wa-web-line-pill is-off";
    }

    getSessionLabel(sess) {
        if (sess?.state === "connected") {
            return this.ui.connected;
        }
        if (sess?.state === "qr_pending" || sess?.state === "connecting") {
            return this.ui.qrPending;
        }
        return this.ui.disconnected;
    }

    onAvatarError(threadId) {
        this.state.brokenAvatars = {
            ...this.state.brokenAvatars,
            [String(threadId)]: true,
        };
    }

    _persistLocalPrefs() {
        saveLocalWaPrefs({
            soundEnabled: this.state.soundEnabled,
            desktopAlertsEnabled: this.state.desktopAlertsEnabled,
            starredIds: this.state.starredIds,
            archivedIds: this.state.archivedIds,
        });
    }

    selectStripSection(sec) {
        this.state.stripSection = sec;
        this.state.settingsOpen = false;
        this.state.headerMenuOpen = false;
    }

    setChatFilter(filterKey) {
        this.state.chatFilter = filterKey;
    }

    setMediaTabFilter(filterKey) {
        this.state.mediaTabFilter = filterKey;
    }

    toggleHeaderMenu() {
        this.state.headerMenuOpen = !this.state.headerMenuOpen;
    }

    toggleNewChatPopover() {
        this.state.newChatOpen = !this.state.newChatOpen;
        this.state.headerMenuOpen = false;
    }

    closeNewChatPopover() {
        this.state.newChatOpen = false;
    }

    startCustomerChat(cust) {
        if (!cust || !cust.id) {
            return;
        }
        this.state.newChatOpen = false;
        const existing = this.threads.find((t) => Number(t.partner_id) === Number(cust.id));
        if (existing) {
            this.selectThread(existing);
            return;
        }
        // Create optimistic local view bound to consented partner_id so staff can send immediately
        const syntheticThread = {
            id: String(cust.id),
            partner_id: cust.id,
            person: cust.name,
            initials: cust.initials || "",
            avatar_url: cust.avatar_url || "",
            is_silhouette: Boolean(cust.is_silhouette),
            phone_display: cust.phone_display || "",
            phone_masked: cust.phone_display || "",
            language: cust.language || "fr",
            is_linked: true,
            line_label: "",
            session_id: Number(this.state.selectedSessionId || 0),
            preview: "",
            last_attachment_kind: "none",
            last_direction: "outbound",
            first_message_id: 0,
            last_time: "",
            last_ts: "",
            unread_count: 0,
            has_voice_note: false,
            messages: [],
        };
        this.state.waData.threads = [syntheticThread, ...(this.state.waData.threads || [])];
        this.selectThread(syntheticThread);
    }

    jumpToMediaMessage(gm) {
        if (!gm) {
            return;
        }
        const targetThread = this.threads.find(
            (th) => Array.isArray(th.messages) && th.messages.some((m) => Number(m.id) === Number(gm.id))
        );
        if (targetThread) {
            this.state.stripSection = "chats";
            this.selectThread(targetThread);
            if (gm.attachment_kind === "image" && gm.media_url) {
                this.openLightbox(gm);
            }
        }
    }

    openLightbox(wm) {
        if (wm && wm.media_url) {
            this.state.lightboxMedia = wm;
        }
    }

    closeLightbox() {
        this.state.lightboxMedia = null;
    }

    toggleStarThread(threadId) {
        const tid = String(threadId || "");
        if (!tid) {
            return;
        }
        if (this.state.starredIds.includes(tid)) {
            this.state.starredIds = this.state.starredIds.filter((x) => x !== tid);
        } else {
            this.state.starredIds = [...this.state.starredIds, tid];
        }
        this._persistLocalPrefs();
    }

    toggleArchiveThread(threadId) {
        const tid = String(threadId || "");
        if (!tid) {
            return;
        }
        if (this.state.archivedIds.includes(tid)) {
            this.state.archivedIds = this.state.archivedIds.filter((x) => x !== tid);
        } else {
            this.state.archivedIds = [...this.state.archivedIds, tid];
        }
        this._persistLocalPrefs();
    }

    async loadParametersState() {
        try {
            const pRes = await this.orm.call("alter3d.whatsapp.session", "rpc_get_wa_parameters_state", []);
            if (pRes && typeof pRes === "object") {
                this.state.paramsData = pRes;
                const firstExisting = (pRes.lines || []).find((l) => l.exists_in_db && l.id > 0);
                if (!this.state.paramsLineId && firstExisting) {
                    this.state.paramsLineId = Number(firstExisting.id);
                }
            }
        } catch {
            // Keep graceful fallback
        }
    }

    async loadInbox(showSpinner = false) {
        if (this._inboxLoadingPromise) {
            return this._inboxLoadingPromise;
        }
        if (showSpinner) {
            this.state.loading = true;
            this.state.loadError = "";
        }
        this._inboxLoadingPromise = (async () => {
            try {
                const res = await this.orm.call("alter3d.user.dashboard", "rpc_get_whatsapp_web_state", [true]);
                await this.loadParametersState();
                this.state.loadError = "";
                if (res && res.whatsapp_data) {
                    this.state.waData = res.whatsapp_data;
                    if (res.unread_count !== undefined) {
                        this.uiState?.setWaUnreadCount?.(res.unread_count);
                    }
                    const sessList = res.whatsapp_data.sessions || [];
                    if (!this.state.selectedSessionId && sessList.length) {
                        const conn = sessList.find((s) => s.state === "connected") || sessList[0];
                        this.state.selectedSessionId = String(conn.id);
                    }
                    if (this.state.activeThreadId) {
                        const stillExists = this.threads.some(
                            (t) => String(t.id) === String(this.state.activeThreadId)
                        );
                        if (!stillExists) {
                            this.state.activeThreadId = "";
                        }
                    }
                    const quotes = this.threadQuotes;
                    if (quotes.length && !quotes.some((q) => String(q.id) === String(this.state.selectedQuoteId))) {
                        this.state.selectedQuoteId = String(quotes[0].id);
                    }
                }
            } catch (err) {
                const msg = err?.data?.message || err?.message || this.ui.loadErrorFallback;
                this.state.loadError = msg;
                if (showSpinner) {
                    this.notification.add(msg, {type: "danger"});
                }
            } finally {
                this.state.loading = false;
                this._inboxLoadingPromise = null;
            }
        })();
        return this._inboxLoadingPromise;
    }

    onLinkFilterInput(ev) {
        this.state.linkSearchQuery = ev?.target?.value || "";
    }

    async retryDownloadMedia(wm) {
        const msgId = Number(wm?.id || 0);
        if (!msgId || this.state.downloadingMediaIds[msgId]) {
            return;
        }
        this.state.downloadingMediaIds = {
            ...this.state.downloadingMediaIds,
            [msgId]: true,
        };
        try {
            const res = await this.orm.call("alter3d.user.dashboard", "rpc_retry_whatsapp_media_download", [msgId]);
            if (res && res.ok) {
                await this.loadInbox(false);
                this.notification.add(this.ui.mediaLoadedNotice, {type: "success"});
            } else {
                this.notification.add(this.ui.mediaExpiredNotice, {type: "warning"});
            }
        } catch (err) {
            const msg = err?.data?.message || err?.message || this.ui.mediaExpiredNotice;
            this.notification.add(msg, {type: "warning"});
        } finally {
            const next = {...this.state.downloadingMediaIds};
            delete next[msgId];
            this.state.downloadingMediaIds = next;
        }
    }

    selectThread(th) {
        if (!th) {
            return;
        }
        this.state.activeThreadId = String(th.id);
        this.state.selectedCustomerId = th.partner_id ? String(th.partner_id) : "";
        this.state.linkTargetPartnerId = "";
        this.state.linkSearchQuery = "";
        this.state.mobilePane = "thread";
        this.uiState?.setWaActiveThread?.(String(th.id));
        const quotes = this.threadQuotes;
        this.state.selectedQuoteId = quotes.length ? String(quotes[0].id) : "";
        if (th.session_id) {
            this.state.selectedSessionId = String(th.session_id);
        }
        this.orm.call("alter3d.user.dashboard", "rpc_mark_whatsapp_read", [String(th.id)]).catch(() => {});
        window.requestAnimationFrame(() => {
            if (this.feedRef.el) {
                this.feedRef.el.scrollTop = this.feedRef.el.scrollHeight;
            }
        });
    }

    deselectThread() {
        this.state.activeThreadId = "";
        this.state.mobilePane = "list";
        this.clearStagedMedia();
        this.uiState?.setWaActiveThread?.("");
    }

    onMobileBack() {
        this.state.mobilePane = "list";
    }

    onSearchInput(ev) {
        this.state.searchQuery = ev?.target?.value || "";
    }

    clearSearch() {
        this.state.searchQuery = "";
    }

    onLineFilterChange(val) {
        this.state.lineFilter = String(val || "all");
    }

    onLineSelectFilterChange(ev) {
        this.state.lineFilter = String(ev?.target?.value || "all");
    }

    onSessionSelect(ev) {
        this.state.selectedSessionId = String(ev?.target?.value || "");
    }

    onQuoteSelect(ev) {
        this.state.selectedQuoteId = String(ev?.target?.value || "");
    }

    onLinkTargetSelect(ev) {
        this.state.linkTargetPartnerId = String(ev?.target?.value || "");
    }

    async onConfirmLinkCustomer() {
        const th = this.activeThread;
        const rawTarget = String(this.state.linkTargetPartnerId || "").trim();
        if (!th || !rawTarget || this.state.linkingPartner) {
            return;
        }
        const msgId = Number(th.first_message_id || (th.messages && th.messages[0] && th.messages[0].id) || 0);
        if (!msgId) {
            return;
        }
        this.state.linkingPartner = true;
        try {
            if (rawTarget.startsWith("wa_ct:")) {
                const contactId = Number(rawTarget.slice(6) || 0);
                if (!contactId) {
                    return;
                }
                const res = await this.orm.call("alter3d.whatsapp.session", "rpc_link_wa_lid_to_phone_contact", [
                    msgId,
                    contactId,
                ]);
                if (res && res.thread_key) {
                    this.state.activeThreadId = String(res.thread_key);
                }
                this.state.linkTargetPartnerId = "";
                this.state.linkSearchQuery = "";
                await this.loadInbox(false);
                this.notification.add(
                    this.isFrench
                        ? `Discussion associée à ${res?.name || "ce contact"} (${res?.phone_display || ""}).`
                        : `Chat linked to ${res?.name || "contact"} (${res?.phone_display || ""}).`,
                    {type: "success"}
                );
            } else {
                const partnerId = Number(rawTarget || 0);
                if (!partnerId) {
                    return;
                }
                await this.orm.call("alter3d.user.dashboard", "rpc_link_whatsapp_thread_to_customer", [
                    msgId,
                    partnerId,
                    true,
                ]);
                this.state.activeThreadId = String(partnerId);
                this.state.linkTargetPartnerId = "";
                this.state.linkSearchQuery = "";
                await this.loadInbox(false);
                this.notification.add(
                    this.isFrench ? "Contact lié au client ERP." : "Contact linked to ERP customer.",
                    {type: "success"}
                );
            }
        } catch (err) {
            this.notification.add(err?.data?.message || err?.message || this.ui.actionFailedFallback, {type: "danger"});
        } finally {
            this.state.linkingPartner = false;
        }
    }

    async openCreateCustomer() {
        this.state.newChatOpen = false;
        await this.actionService.doAction("alter3d_contacts.action_alter3d_customers");
    }

    // Pic 2 Empty State Quick Actions
    onEmptyActionSendDocument() {
        const firstLinked = this.threads.find((t) => t.is_linked);
        if (firstLinked) {
            this.selectThread(firstLinked);
            window.requestAnimationFrame(() => this.triggerMediaPicker());
            return;
        }
        if (this.consentedCustomers.length) {
            this.startCustomerChat(this.consentedCustomers[0]);
            window.requestAnimationFrame(() => this.triggerMediaPicker());
            return;
        }
        this.state.newChatOpen = true;
    }

    onEmptyActionLinkContact() {
        const firstUnlinked = this.threads.find((t) => !t.is_linked);
        if (firstUnlinked) {
            this.selectThread(firstUnlinked);
            return;
        }
        this.state.newChatOpen = true;
    }

    onEmptyActionSendQuote() {
        const quotes = this.state.waData?.quotations || [];
        if (quotes.length) {
            const qPartnerId = Number(quotes[0].partner_id || 0);
            const matchedThread = this.threads.find((t) => Number(t.partner_id) === qPartnerId);
            if (matchedThread) {
                this.selectThread(matchedThread);
                return;
            }
            const matchedCust = this.consentedCustomers.find((c) => Number(c.id) === qPartnerId);
            if (matchedCust) {
                this.startCustomerChat(matchedCust);
                return;
            }
        }
        const firstLinked = this.threads.find((t) => t.is_linked);
        if (firstLinked) {
            this.selectThread(firstLinked);
            return;
        }
        this.state.newChatOpen = true;
    }

    // Media Attachment Picker & Send
    triggerMediaPicker() {
        const th = this.activeThread;
        if (th && this.isUnlinked(th)) {
            this.notification.add(this.ui.linkNotice, {type: "warning"});
            return;
        }
        this.mediaFileInputRef.el?.click?.();
    }

    async onMediaFileSelected(ev) {
        const file = ev?.target?.files?.[0];
        if (ev?.target) {
            ev.target.value = "";
        }
        if (!file) {
            return;
        }
        if (file.size > MAX_OUTBOUND_MEDIA_BYTES) {
            this.notification.add(this.ui.mediaTooLarge, {type: "danger"});
            return;
        }
        try {
            const dataUrl = await readFileAsDataUrl(file);
            const isImg = String(file.type || "").startsWith("image/");
            const kb = Math.max(1, Math.round(file.size / 1024));
            const sizeLabel = kb >= 1024 ? `${(kb / 1024).toFixed(1)} MB` : `${kb} KB`;
            this.state.stagedMedia = {
                filename: file.name,
                mimetype: file.type || "application/octet-stream",
                dataUrl,
                previewUrl: isImg ? dataUrl : "",
                sizeLabel,
            };
        } catch {
            this.notification.add(this.ui.sendFailedFallback, {type: "danger"});
        }
    }

    clearStagedMedia() {
        this.state.stagedMedia = null;
    }

    onDraftInput(ev) {
        this.state.draftText = ev?.target?.value || "";
    }

    onVoiceTranscript(text) {
        const clean = String(text || "").trim();
        if (clean) {
            this.state.draftText = this.state.draftText ? `${this.state.draftText} ${clean}` : clean;
        }
    }

    onVoiceStop({durationMs, transcript} = {}) {
        const clean = String(transcript || "").trim();
        if (!clean) {
            const sec = Math.max(1, Math.round(Number(durationMs || 0) / 1000));
            const tag = this.isFrench ? `Note vocale (${sec}s)` : `Voice note (${sec}s)`;
            this.state.draftText = this.state.draftText ? `${this.state.draftText} ${tag}` : tag;
        }
    }

    onInsertReadyUpdate() {
        this.state.selectedFamily = "order_ready";
        this.state.draftText = this.isFrench
            ? "Votre commande est prête pour le retrait ou l'expédition."
            : "Your order is ready for pickup or dispatch.";
    }

    async onSendMessage() {
        const th = this.activeThread;
        if (!th) {
            return;
        }
        if (this.isUnlinked(th)) {
            this.notification.add(this.ui.linkNotice, {type: "warning"});
            return;
        }
        const partnerId = Number(th.partner_id || this.state.selectedCustomerId || 0);
        if (!partnerId || this.state.sending) {
            return;
        }
        this.state.sending = true;
        try {
            const sessId = this.state.selectedSessionId ? Number(this.state.selectedSessionId) : false;
            const txt = (this.state.draftText || "").trim();

            if (this.state.stagedMedia) {
                const sm = this.state.stagedMedia;
                await this.orm.call("alter3d.user.dashboard", "rpc_send_whatsapp_media", [
                    String(partnerId),
                    sm.filename,
                    sm.mimetype,
                    sm.dataUrl,
                    txt,
                    this.state.selectedFamily || "order_ready",
                    sessId,
                ]);
                this.state.stagedMedia = null;
                this.state.draftText = "";
                await this.loadInbox(false);
                this.notification.add(
                    this.isFrench ? "Fichier envoyé sur WhatsApp." : "Media sent on WhatsApp.",
                    {type: "success"}
                );
            } else if (txt) {
                await this.orm.call("alter3d.user.dashboard", "rpc_send_whatsapp_manual_reply", [
                    String(partnerId),
                    txt,
                    this.state.selectedFamily || "order_ready",
                    sessId,
                ]);
                this.state.draftText = "";
                await this.loadInbox(false);
                this.notification.add(this.isFrench ? "Message envoyé." : "Message sent.", {type: "success"});
            } else {
                await this.orm.call("alter3d.user.dashboard", "rpc_send_dashboard_whatsapp", [
                    partnerId,
                    this.state.selectedFamily || "order_ready",
                    "",
                    sessId,
                ]);
                await this.loadInbox(false);
                this.notification.add(this.isFrench ? "Notification envoyée." : "Update sent.", {type: "success"});
            }
            window.requestAnimationFrame(() => {
                if (this.feedRef.el) {
                    this.feedRef.el.scrollTop = this.feedRef.el.scrollHeight;
                }
            });
        } catch (err) {
            this.notification.add(err?.data?.message || err?.message || this.ui.sendFailedFallback, {type: "danger"});
        } finally {
            this.state.sending = false;
        }
    }

    async onSendQuotePdf() {
        const th = this.activeThread;
        if (this.isUnlinked(th)) {
            this.notification.add(this.ui.linkNotice, {type: "warning"});
            return;
        }
        const qid = Number(this.state.selectedQuoteId || (this.threadQuotes[0] && this.threadQuotes[0].id) || 0);
        if (!qid || this.state.sendingDevis) {
            return;
        }
        this.state.sendingDevis = true;
        try {
            const sessId = this.state.selectedSessionId ? Number(this.state.selectedSessionId) : false;
            await this.orm.call("alter3d.user.dashboard", "rpc_send_devis_whatsapp_dashboard", [qid, sessId]);
            await this.loadInbox(false);
            this.notification.add(this.isFrench ? "Devis PDF envoyé." : "Quote PDF sent.", {type: "success"});
        } catch (err) {
            this.notification.add(err?.data?.message || err?.message || this.ui.devisFailedFallback, {type: "danger"});
        } finally {
            this.state.sendingDevis = false;
        }
    }

    async onSyncAllLines() {
        this.state.headerMenuOpen = false;
        if (this.state.lineBusy) {
            return;
        }
        this.state.lineBusy = true;
        try {
            const res = await this.orm.call("alter3d.whatsapp.session", "rpc_sync_all_company_sessions", []);
            if (res && typeof res === "object") {
                this.state.paramsData = res;
            }
            await this.loadInbox(false);
            this.uiState?.loadShellMessages?.(true);
            const connCount = Number(res?.connected_lines ?? 0);
            const syncedMsgs = Number(res?.synced_messages ?? 0);
            if (connCount > 0) {
                this.notification.add(
                    syncedMsgs > 0
                        ? this.isFrench
                            ? `WhatsApp synchronisé (${syncedMsgs} nouveau(x) message(s)).`
                            : `WhatsApp synced (${syncedMsgs} new message(s)).`
                        : this.isFrench
                          ? "Contacts et médias WhatsApp synchronisés."
                          : "WhatsApp contacts and media synced.",
                    {type: "success"}
                );
            } else {
                this.notification.add(
                    this.isFrench
                        ? "Aucune ligne WhatsApp connectée — scannez le QR dans Lignes & QR."
                        : "No WhatsApp line connected — scan QR in Lines & QR.",
                    {type: "warning"}
                );
            }
        } catch (err) {
            this.notification.add(err?.data?.message || err?.message || this.ui.actionFailedFallback, {type: "danger"});
        } finally {
            this.state.lineBusy = false;
        }
    }

    async toggleParamsDrawer(ev) {
        this.state.headerMenuOpen = false;
        const next = !this.state.settingsOpen;
        if (next) {
            this._paramsTriggerEl =
                (ev && ev.currentTarget instanceof HTMLElement ? ev.currentTarget : null) ||
                (document.activeElement instanceof HTMLElement ? document.activeElement : null);
            this.state.settingsOpen = true;
            window.requestAnimationFrame(() => {
                this.paramsCloseBtnRef.el?.focus?.({preventScroll: true});
            });
            await this.loadParametersState();
        } else {
            this.closeQrSettings();
        }
    }

    async openQrSettings(sess = null, ev = null) {
        this.state.headerMenuOpen = false;
        if (!this.state.settingsOpen) {
            this._paramsTriggerEl =
                (ev && ev.currentTarget instanceof HTMLElement ? ev.currentTarget : null) ||
                (document.activeElement instanceof HTMLElement ? document.activeElement : null);
        }
        this.state.settingsOpen = true;
        window.requestAnimationFrame(() => {
            this.paramsCloseBtnRef.el?.focus?.({preventScroll: true});
        });
        await this.loadParametersState();
        const target = sess || this.sessions.find((s) => s.state !== "connected") || this.sessions[0];
        if (target && target.id) {
            await this.loadSessionQr(target.id);
        }
    }

    closeQrSettings() {
        this.state.settingsOpen = false;
        this.state.qrError = "";
        if (this._qrInterval) {
            window.clearInterval(this._qrInterval);
            this._qrInterval = null;
        }
        const opener = this._paramsTriggerEl;
        this._paramsTriggerEl = null;
        if (opener && opener.isConnected && typeof opener.focus === "function") {
            window.requestAnimationFrame(() => opener.focus({preventScroll: true}));
        }
    }

    async loadSessionQr(sessionId) {
        this.state.qrSessionId = Number(sessionId);
        this.state.paramsLineId = Number(sessionId);
        this.state.qrLoading = true;
        this.state.qrError = "";
        try {
            const res = await this.orm.call("alter3d.user.dashboard", "rpc_get_whatsapp_qr", [Number(sessionId)]);
            this.state.qrData = res || null;
            if (res?.state === "connected") {
                await this.loadInbox(false);
            }
        } catch (err) {
            this.state.qrError = err?.data?.message || err?.message || this.ui.qrFailedFallback;
            this.state.qrData = null;
        } finally {
            this.state.qrLoading = false;
        }
    }

    async refreshQrState() {
        if (this.state.qrSessionId) {
            await this.loadSessionQr(this.state.qrSessionId);
        }
        await this.loadInbox(false);
    }

    onParamsLineSelect(ev) {
        this.state.paramsLineId = Number(ev?.target?.value || 0);
    }

    async onToggleInstanceSetting(fieldKey, ev) {
        const line = this.activeSettingsLine;
        if (!line || !line.id || this.state.lineBusy) {
            return;
        }
        const checked = Boolean(ev?.target?.checked);
        this.state.lineBusy = true;
        try {
            const res = await this.orm.call("alter3d.whatsapp.session", "rpc_update_wa_instance_settings", [
                Number(line.id),
                {[fieldKey]: checked},
            ]);
            if (res && typeof res === "object") {
                this.state.paramsData = res;
            }
            this.notification.add(
                this.isFrench ? "Réglages WhatsApp enregistrés." : "WhatsApp settings saved.",
                {type: "success"}
            );
        } catch (err) {
            this.notification.add(err?.data?.message || err?.message || this.ui.settingsFailedFallback, {type: "danger"});
        } finally {
            this.state.lineBusy = false;
        }
    }

    async onLineAction(sessionId, actionName) {
        if (!sessionId || this.state.lineBusy) {
            return;
        }
        this.state.lineBusy = true;
        try {
            const res = await this.orm.call("alter3d.whatsapp.session", "rpc_wa_session_action", [
                Number(sessionId),
                actionName,
            ]);
            if (res && typeof res === "object") {
                this.state.paramsData = res;
            }
            await this.loadInbox(false);
            this.uiState?.loadShellMessages?.(true);
            const msgMap = {
                sync_now: this.isFrench ? "Contacts et médias synchronisés." : "Contacts and media synced.",
                restart: this.isFrench ? "Instance redémarrée." : "Instance restarted.",
                logout: this.isFrench ? "Ligne déconnectée." : "Line logged out.",
            };
            this.notification.add(msgMap[actionName] || this.ui.actionDoneFallback, {type: "info"});
        } catch (err) {
            this.notification.add(err?.data?.message || err?.message || this.ui.actionFailedFallback, {type: "danger"});
        } finally {
            this.state.lineBusy = false;
        }
    }

    onToggleSound(ev) {
        this.state.soundEnabled = Boolean(ev?.target?.checked);
        this._persistLocalPrefs();
    }

    async onToggleDesktopAlerts(ev) {
        const next = Boolean(ev?.target?.checked);
        if (next && typeof window !== "undefined" && "Notification" in window) {
            try {
                if (window.Notification.permission === "default") {
                    await window.Notification.requestPermission();
                }
            } catch {
                // Ignore browser permission errors
            }
        }
        this.state.desktopAlertsEnabled = next;
        this._persistLocalPrefs();
    }

    async onPurgeDemoMessages() {
        if (this.state.lineBusy) {
            return;
        }
        this.state.lineBusy = true;
        try {
            const res = await this.orm.call("alter3d.whatsapp.message", "rpc_purge_non_live_demo_messages", []);
            const cnt = Number(res?.purged_count || 0);
            await this.loadInbox(false);
            this.uiState?.loadShellMessages?.(true);
            this.notification.add(
                this.isFrench
                    ? `${cnt} message(s) démo supprimé(s).`
                    : `${cnt} demo message(s) purged.`,
                {type: "success"}
            );
        } catch (err) {
            this.notification.add(err?.data?.message || err?.message || this.ui.purgeFailedFallback, {type: "danger"});
        } finally {
            this.state.lineBusy = false;
        }
    }

    async openOverview() {
        await this.actionService.doAction("alter3d_workspace_ui.action_alter3d_adjustable_workspace_client");
    }

    async openSessionAdmin() {
        this.closeQrSettings();
        await this.actionService.doAction("alter3d_whatsapp.action_alter3d_whatsapp_sessions");
    }

    async openMessageLog() {
        this.state.headerMenuOpen = false;
        await this.actionService.doAction("alter3d_whatsapp.action_alter3d_whatsapp_messages");
    }
}

Alter3dWhatsAppWebApp.template = "alter3d_workspace_ui.WhatsAppWebApp";
Alter3dWhatsAppWebApp.components = {VoicePill};
Alter3dWhatsAppWebApp.props = {"*": true};

registry.category("actions").add("alter3d_whatsapp_web", Alter3dWhatsAppWebApp);
