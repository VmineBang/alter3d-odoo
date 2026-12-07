/*
 * Alter 3D Print launch page - theme/locale pills, countdown, MagicBento cards,
 * Antigravity background and the launch ticket dialog (form -> WhatsApp code -> scratch).
 * License: LGPL-3.0-or-later, as the alter3d_ecommerce module.
 *
 * Plain browser script for a strict CSP (script-src 'self'): no inline code and no unsafe
 * DOM markup sinks. Text is written with textContent only. The ticket code and percent come
 * only from the server reply and are never stored in localStorage.
 */
(function () {
    "use strict";

    var app = document.getElementById("ls-app");
    if (!app) {
        return;
    }
    var html = document.documentElement;
    var cfg = {
        targetIso: app.getAttribute("data-target-iso") || "",
        initialLang: app.getAttribute("data-initial-lang") === "en" ? "en" : "fr",
        liveUrl: app.getAttribute("data-live-url") || "",
        campaign: app.getAttribute("data-campaign-state") || "none",
        mode: app.getAttribute("data-verification-mode") === "preview" ? "preview" : "live",
        csrf: app.getAttribute("data-csrf") || "",
        apiBase: app.getAttribute("data-api-base") || "/alter-launch/api"
    };

    var KEYS = {
        theme: "alter_launch_theme",
        lang: "alter_launch_lang",
        idem: "alter_launch_idem",
        token: "alter_launch_token",
        revealed: "alter_launch_revealed"
    };

    var STR = {
        fr: {
            title: "Alter 3D Print · Ouverture de la boutique",
            targetSentence: "Ouverture le {date}, heure d'Alger.",
            announceOpen: "La boutique Alter 3D Print est ouverte.",
            themeGroup: "Thème",
            langGroup: "Langue",
            err_required: "Ce champ est obligatoire.",
            err_phone_invalid: "Numéro WhatsApp invalide. Exemple : 0550 12 34 56 ou +213 550 12 34 56.",
            err_email_invalid: "Adresse e-mail invalide.",
            err_terms_required: "Acceptez le règlement pour participer.",
            err_too_long: "Ce texte est trop long.",
            err_wilaya_invalid: "Choisissez une wilaya dans la liste.",
            err_invalid: "Valeur invalide.",
            err_code_format: "Entrez les 6 chiffres reçus sur WhatsApp.",
            formFix: "Corrigez les champs signalés.",
            otpTtl: "Le code reste valable {min} min.",
            resend: "Renvoyer le code",
            resendWait: "Renvoyer le code ({s} s)",
            resent: "Nouveau code envoyé sur WhatsApp.",
            wrongCode: "Code incorrect. Encore {n} essais.",
            wrongCodeOne: "Code incorrect. Encore 1 essai.",
            wrongCodeNone: "Code incorrect.",
            expiredCode: "Ce code a expiré. Demandez-en un nouveau.",
            sessionExpired: "Votre inscription a expiré. Remplissez à nouveau le formulaire.",
            unknownSession: "Inscription introuvable. Remplissez à nouveau le formulaire.",
            rateLimited: "Trop de demandes. Réessayez dans {s} s.",
            rateLimitedShort: "Trop de demandes. Réessayez dans un instant.",
            networkError: "Connexion interrompue. Vérifiez votre réseau et réessayez.",
            timeoutError: "Le serveur met trop de temps à répondre. Réessayez dans un instant.",
            error: "Une erreur est survenue. Réessayez dans un instant.",
            sending: "Envoi…",
            verifying: "Vérification…",
            foil: "GRATTEZ ICI",
            scratchCanvas: "Carte à gratter. Grattez avec le doigt ou la souris, ou utilisez le bouton Révéler.",
            percentOff: "{p} %",
            percentWord: "de réduction",
            expiry: "Valable jusqu'au {date}, heure d'Alger.",
            expiryPlain: "Valable jusqu'au {date}.",
            copied: "Code copié.",
            copyFail: "Copie impossible. Notez le code à la main.",
            announceTicket: "Ticket attribué : {p} % de réduction. Code {code}.",
            msg: {
                closed: ["Tickets épuisés", "Les tickets de lancement ne sont plus disponibles. Merci pour votre intérêt."],
                not_open: ["Pas encore ouvert", "Les inscriptions ne sont pas encore ouvertes. Revenez à la date annoncée."],
                review: ["Vérification en cours", "Notre équipe vérifie votre demande. Nous vous répondrons sur WhatsApp."],
                support: ["Écrivez-nous", "Nous ne pouvons pas finaliser cette demande en ligne. Écrivez-nous sur WhatsApp, nous réglerons ça avec vous."],
                locked: ["Numéro bloqué pour le moment", "Trop d'essais avec ce numéro. Écrivez-nous sur WhatsApp pour continuer."],
                channel_unavailable: ["Vérification indisponible", "L'envoi du code WhatsApp ne fonctionne pas pour le moment. Réessayez plus tard."],
                rate_limited: ["Trop de demandes", "Réessayez dans quelques minutes."],
                network_error: ["Connexion interrompue", "Vérifiez votre réseau puis cliquez sur Réessayer."],
                timeout: ["Délai dépassé", "La demande a pris trop de temps. Cliquez sur Réessayer."],
                error: ["Erreur", "Une erreur est survenue. Réessayez dans un instant."]
            }
        },
        en: {
            title: "Alter 3D Print · Store opening",
            targetSentence: "Opens on {date}, Algiers time.",
            announceOpen: "The Alter 3D Print store is open.",
            themeGroup: "Theme",
            langGroup: "Language",
            err_required: "This field is required.",
            err_phone_invalid: "Invalid WhatsApp number. Example: 0550 12 34 56 or +213 550 12 34 56.",
            err_email_invalid: "Invalid email address.",
            err_terms_required: "Accept the rules to take part.",
            err_too_long: "This text is too long.",
            err_wilaya_invalid: "Choose a wilaya from the list.",
            err_invalid: "Invalid value.",
            err_code_format: "Enter the 6 digits you received on WhatsApp.",
            formFix: "Fix the highlighted fields.",
            otpTtl: "The code is valid for {min} min.",
            resend: "Resend code",
            resendWait: "Resend code ({s} s)",
            resent: "New code sent on WhatsApp.",
            wrongCode: "Wrong code. {n} tries left.",
            wrongCodeOne: "Wrong code. 1 try left.",
            wrongCodeNone: "Wrong code.",
            expiredCode: "This code has expired. Ask for a new one.",
            sessionExpired: "Your sign-up has expired. Please fill in the form again.",
            unknownSession: "We couldn't find your sign-up. Please fill in the form again.",
            rateLimited: "Too many requests. Try again in {s} s.",
            rateLimitedShort: "Too many requests. Try again shortly.",
            networkError: "Connection lost. Check your network and try again.",
            timeoutError: "The request timed out. Try again in a moment.",
            error: "Something went wrong. Try again in a moment.",
            sending: "Sending…",
            verifying: "Checking…",
            foil: "SCRATCH HERE",
            scratchCanvas: "Scratch card. Scratch with your finger or mouse, or use the Reveal button.",
            percentOff: "{p}%",
            percentWord: "off",
            expiry: "Valid until {date}, Algiers time.",
            expiryPlain: "Valid until {date}.",
            copied: "Code copied.",
            copyFail: "Couldn't copy. Please write the code down.",
            announceTicket: "Ticket issued: {p}% off. Code {code}.",
            msg: {
                closed: ["No tickets left", "Launch tickets are no longer available. Thanks for your interest."],
                not_open: ["Not open yet", "Sign-ups haven't opened yet. Come back on the announced date."],
                review: ["Under review", "Our team is checking your request. We'll reply on WhatsApp."],
                support: ["Message us", "We can't finish this request online. Message us on WhatsApp and we'll sort it out with you."],
                locked: ["Number locked for now", "Too many tries with this number. Message us on WhatsApp to continue."],
                channel_unavailable: ["Verification unavailable", "WhatsApp codes can't be sent right now. Try again later."],
                rate_limited: ["Too many requests", "Try again in a few minutes."],
                network_error: ["Connection lost", "Check your network connection, then click Try again."],
                timeout: ["Request timed out", "The server took too long to respond. Click Try again."],
                error: ["Error", "Something went wrong. Try again in a moment."]
            }
        }
    };

    var MESSAGE_STATUSES = ["closed", "not_open", "review", "support", "locked", "channel_unavailable"];
    var SUPPORT_STATUSES = ["support", "locked", "review"];

    var ui = {
        lang: cfg.initialLang,
        theme: "dark",
        busy: false,
        step: "form",
        fieldErrors: {},
        notices: {},
        message: null,
        otp: {masked: "", ttl: 0},
        resendLeft: 0,
        resendTimer: 0,
        ticket: null,
        scratch: null,
        countdownState: "",
        announcedOpen: false,
        ticketOpener: null,
        legalOpener: null
    };

    function byId(id) {
        return document.getElementById(id);
    }

    function t(key) {
        var dict = STR[ui.lang] || STR.fr;
        return Object.prototype.hasOwnProperty.call(dict, key) ? dict[key] : STR.fr[key] || "";
    }

    function fill(text, vars) {
        return String(text).replace(/\{(\w+)\}/g, function (m, name) {
            return vars && Object.prototype.hasOwnProperty.call(vars, name) ? String(vars[name]) : m;
        });
    }

    function store(kind, key, value) {
        try {
            var s = kind === "local" ? window.localStorage : window.sessionStorage;
            if (value === null) {
                s.removeItem(key);
            } else {
                s.setItem(key, value);
            }
        } catch (e) {
            /* storage can be blocked; the flow still works for this page view */
        }
    }

    function read(kind, key) {
        try {
            return (kind === "local" ? window.localStorage : window.sessionStorage).getItem(key);
        } catch (e) {
            return null;
        }
    }

    function idempotencyKey() {
        var key = read("session", KEYS.idem);
        if (key && /^[0-9a-f]{32}$/.test(key)) {
            return key;
        }
        var bytes = new Uint8Array(16);
        window.crypto.getRandomValues(bytes);
        key = Array.prototype.map.call(bytes, function (b) {
            return (b < 16 ? "0" : "") + b.toString(16);
        }).join("");
        store("session", KEYS.idem, key);
        return key;
    }

    function token() {
        return read("session", KEYS.token) || "";
    }

    function setToken(value) {
        store("session", KEYS.token, value || null);
        syncTicketCard();
    }

    function clearSession() {
        store("session", KEYS.token, null);
        store("session", KEYS.revealed, null);
        store("session", KEYS.idem, null);
        ui.ticket = null;
        syncTicketCard();
    }

    /* ------------------------------------------------------------------ API */

    function post(path, fields) {
        if (typeof navigator !== "undefined" && navigator.onLine === false) {
            return Promise.resolve({status: "network_error"});
        }
        var body = new URLSearchParams();
        body.set("csrf_token", cfg.csrf);
        Object.keys(fields).forEach(function (k) {
            body.set(k, fields[k] === undefined || fields[k] === null ? "" : String(fields[k]));
        });
        var controller = typeof window.AbortController === "function" ? new window.AbortController() : null;
        var timedOut = false;
        var timer = controller
            ? window.setTimeout(function () {
                  timedOut = true;
                  controller.abort();
              }, 15000)
            : 0;
        var fetchOpts = {
            method: "POST",
            credentials: "same-origin",
            cache: "no-store",
            headers: {
                "Content-Type": "application/x-www-form-urlencoded;charset=UTF-8",
                "Accept": "application/json"
            },
            body: body.toString()
        };
        if (controller) {
            fetchOpts.signal = controller.signal;
        }
        return window.fetch(cfg.apiBase + path, fetchOpts).then(function (res) {
            if (timer) {
                window.clearTimeout(timer);
            }
            var type = res.headers.get("Content-Type") || "";
            if (type.indexOf("application/json") === -1) {
                return {status: "error"};
            }
            return res.json().then(function (data) {
                return data && typeof data === "object" && typeof data.status === "string" ? data : {status: "error"};
            }, function () {
                return {status: "error"};
            });
        }, function (err) {
            if (timer) {
                window.clearTimeout(timer);
            }
            if (timedOut || (err && err.name === "AbortError")) {
                return {status: "timeout"};
            }
            return {status: "network_error"};
        });
    }

    /* ---------------------------------------------------------- theme/lang */

    function setTheme(name) {
        ui.theme = name === "light" || name === "mix" ? name : "dark";
        html.setAttribute("data-theme", ui.theme);
        document.querySelectorAll("[data-theme-value]").forEach(function (btn) {
            btn.setAttribute("aria-pressed", btn.getAttribute("data-theme-value") === ui.theme ? "true" : "false");
        });
        var meta = document.querySelector('meta[name="theme-color"]');
        if (meta) {
            meta.setAttribute("content", ui.theme === "light" ? "#f5f4f8" : "#0b0c12");
        }
        if (bento) {
            bento.updateOptions({theme: ui.theme === "dark" ? "dark" : "light"});
        }
        if (background) {
            background.setLight(ui.theme !== "dark");
        }
        store("local", KEYS.theme, ui.theme);
    }

    function setLang(lang) {
        ui.lang = lang === "en" ? "en" : "fr";
        html.setAttribute("lang", ui.lang);
        document.title = t("title");
        document.querySelectorAll("[data-lang-value]").forEach(function (btn) {
            btn.setAttribute("aria-pressed", btn.getAttribute("data-lang-value") === ui.lang ? "true" : "false");
        });
        document.querySelectorAll("[data-aria-fr]").forEach(function (el) {
            var v = el.getAttribute("data-aria-" + ui.lang);
            if (v) {
                el.setAttribute("aria-label", v);
            }
        });
        renderDynamic();
        store("local", KEYS.lang, ui.lang);
    }

    function renderDynamic() {
        renderErrors();
        Object.keys(ui.notices).forEach(renderNotice);
        renderOtpInfo();
        renderResend();
        renderMessage();
        renderTicket();
        if (ui.scratch) {
            ui.scratch.setLabel(t("foil"));
        }
        var canvas = byId("ls-scratch");
        if (canvas) {
            canvas.setAttribute("aria-label", t("scratchCanvas"));
        }
    }

    /* ------------------------------------------------------------ countdown */

    var countdown = byId("ls-countdown");
    var targetMs = cfg.targetIso ? Date.parse(cfg.targetIso) : NaN;
    var units = {};
    var motionQuery = window.matchMedia ? window.matchMedia("(prefers-reduced-motion: reduce)") : null;
    var reducedMotion = Boolean(motionQuery && motionQuery.matches);
    if (motionQuery && motionQuery.addEventListener) {
        motionQuery.addEventListener("change", function (ev) {
            reducedMotion = Boolean(ev.matches);
        });
    }

    function formatAlgiers(ms, lang) {
        try {
            return new Intl.DateTimeFormat(lang === "en" ? "en-GB" : "fr-FR", {
                timeZone: "Africa/Algiers",
                weekday: "long",
                day: "numeric",
                month: "long",
                year: "numeric",
                hour: "2-digit",
                minute: "2-digit"
            }).format(new Date(ms));
        } catch (e) {
            return "";
        }
    }

    function buildDigit(holder) {
        var slot = document.createElement("span");
        slot.className = "ls-digit";
        var cur = document.createElement("span");
        cur.className = "ls-digit__cur";
        cur.textContent = "0";
        var next = document.createElement("span");
        next.className = "ls-digit__next";
        next.textContent = "0";
        slot.appendChild(cur);
        slot.appendChild(next);
        slot.addEventListener("animationend", function (ev) {
            if (ev.target === next) {
                cur.textContent = next.textContent;
                slot.classList.remove("is-rolling");
            }
        });
        holder.appendChild(slot);
        return {slot: slot, cur: cur, next: next, value: "0"};
    }

    function setDigit(d, value) {
        if (d.value === value) {
            return;
        }
        d.value = value;
        if (reducedMotion || document.hidden) {
            d.slot.classList.remove("is-rolling");
            d.cur.textContent = value;
            d.next.textContent = value;
            return;
        }
        d.cur.textContent = d.slot.classList.contains("is-rolling") ? d.next.textContent : d.cur.textContent;
        d.slot.classList.remove("is-rolling");
        d.next.textContent = value;
        void d.slot.offsetWidth;
        d.slot.classList.add("is-rolling");
    }

    function setUnit(name, number, minDigits) {
        var u = units[name];
        if (!u) {
            return;
        }
        var text = String(number);
        while (text.length < minDigits) {
            text = "0" + text;
        }
        while (u.digits.length < text.length) {
            u.digits.unshift(null);
            var d = buildDigit(u.holder);
            u.holder.insertBefore(d.slot, u.holder.firstChild);
            u.digits[0] = d;
        }
        while (u.digits.length > text.length) {
            var gone = u.digits.shift();
            u.holder.removeChild(gone.slot);
        }
        for (var i = 0; i < text.length; i++) {
            setDigit(u.digits[i], text.charAt(i));
        }
    }

    function setCountdownState(next) {
        if (ui.countdownState === next) {
            return;
        }
        ui.countdownState = next;
        if (countdown) {
            countdown.setAttribute("data-state", next);
        }
        app.setAttribute("data-countdown-state", next);
        if (bento) {
            bento.refresh();
        }
    }

    function tick() {
        if (!Number.isFinite(targetMs)) {
            setCountdownState("unset");
            return;
        }
        var left = targetMs - Date.now();
        if (left <= 0) {
            setUnit("days", 0, 2);
            setUnit("hours", 0, 2);
            setUnit("minutes", 0, 2);
            setUnit("seconds", 0, 2);
            var wasCounting = ui.countdownState === "counting";
            setCountdownState("live");
            if (wasCounting && !ui.announcedOpen) {
                ui.announcedOpen = true;
                var live = byId("ls-live-announcer");
                if (live) {
                    live.textContent = t("announceOpen");
                }
            }
            return;
        }
        var total = Math.floor(left / 1000);
        setUnit("days", Math.floor(total / 86400), 2);
        setUnit("hours", Math.floor((total % 86400) / 3600), 2);
        setUnit("minutes", Math.floor((total % 3600) / 60), 2);
        setUnit("seconds", total % 60, 2);
        setCountdownState("counting");
        window.setTimeout(tick, 1000 - (Date.now() % 1000) + 8);
    }

    function initCountdown() {
        if (!countdown) {
            return;
        }
        countdown.querySelectorAll("[data-unit]").forEach(function (el) {
            var holder = el.querySelector("[data-digits]");
            if (holder) {
                units[el.getAttribute("data-unit")] = {holder: holder, digits: []};
            }
        });
        if (Number.isFinite(targetMs)) {
            ["fr", "en"].forEach(function (lang) {
                var el = byId("ls-target-" + lang);
                var formatted = formatAlgiers(targetMs, lang);
                if (el && formatted) {
                    el.textContent = fill(STR[lang].targetSentence, {date: formatted});
                }
            });
        }
        tick();
        document.addEventListener("visibilitychange", function () {
            if (!document.hidden && ui.countdownState === "counting") {
                var left = targetMs - Date.now();
                if (left <= 0) {
                    tick();
                }
            }
        });
    }

    /* ---------------------------------------------------------- ticket card */

    var ticketCard = byId("ls-ticket-card");

    function syncTicketCard() {
        if (!ticketCard) {
            return;
        }
        if (token()) {
            ticketCard.setAttribute("data-has-ticket", "");
        } else {
            ticketCard.removeAttribute("data-has-ticket");
        }
    }

    /* --------------------------------------------------------------- dialog */

    var dialog = byId("ls-dialog");
    var form = byId("ls-form");
    var otpForm = byId("ls-otp-form");

    function showStep(step) {
        ui.step = step;
        if (!dialog) {
            return;
        }
        dialog.setAttribute("data-step", step);
        var heading = dialog.querySelector('.ls-step[data-step="' + step + '"] [data-step-focus]');
        if (heading && dialog.open) {
            heading.focus({preventScroll: true});
        }
        if (step !== "scratch" && ui.scratch) {
            ui.scratch.destroy();
            ui.scratch = null;
        }
    }

    function setBusy(value, labelKey) {
        ui.busy = value;
        if (!dialog) {
            return;
        }
        dialog.toggleAttribute("data-busy", value);
        dialog.querySelectorAll("[data-submit]").forEach(function (btn) {
            btn.disabled = value;
            btn.setAttribute("aria-busy", value ? "true" : "false");
            var busyLabel = btn.querySelector(".ls-btn__busy");
            if (busyLabel) {
                busyLabel.textContent = value && labelKey ? t(labelKey) : "";
            }
        });
        var changeBtn = byId("ls-change-number");
        if (changeBtn) {
            changeBtn.disabled = value;
        }
    }

    function setNotice(step, key, vars, kind) {
        if (key) {
            ui.notices[step] = {key: key, vars: vars || {}, kind: kind || "error"};
        } else {
            delete ui.notices[step];
        }
        renderNotice(step);
    }

    function renderNotice(step) {
        var el = byId("ls-" + step + "-notice");
        if (!el) {
            return;
        }
        var n = ui.notices[step];
        el.textContent = n ? fill(t(n.key), n.vars) : "";
        el.classList.toggle("is-error", Boolean(n && n.kind === "error"));
        el.classList.toggle("is-ok", Boolean(n && n.kind === "ok"));
        el.setAttribute("role", n && n.kind === "error" ? "alert" : "status");
        el.hidden = !n;
    }

    function fieldInput(name) {
        if (name === "code") {
            return byId("ls-otp-code");
        }
        return form ? form.elements.namedItem(name) : null;
    }

    function renderErrors() {
        var names = ["full_name", "phone", "email", "street", "city", "wilaya_code", "company_name", "accept_terms", "marketing_opt_in", "code"];
        names.forEach(function (name) {
            var err = byId("ls-err-" + name);
            var input = fieldInput(name);
            var code = ui.fieldErrors[name];
            if (err) {
                err.textContent = code ? t("err_" + code) || t("err_invalid") : "";
                err.hidden = !code;
            }
            if (input && input.setAttribute) {
                if (code) {
                    input.setAttribute("aria-invalid", "true");
                } else {
                    input.removeAttribute("aria-invalid");
                }
            }
        });
    }

    function focusFirstError() {
        var order = ["full_name", "phone", "email", "street", "city", "wilaya_code", "company_name", "accept_terms", "code"];
        for (var i = 0; i < order.length; i++) {
            if (ui.fieldErrors[order[i]]) {
                var input = fieldInput(order[i]);
                if (input && input.focus) {
                    input.focus();
                }
                return;
            }
        }
    }

    function formValues() {
        var get = function (name) {
            var el = form.elements.namedItem(name);
            return el ? String(el.value || "").trim() : "";
        };
        return {
            full_name: get("full_name"),
            phone: get("phone"),
            email: get("email"),
            street: get("street"),
            city: get("city"),
            wilaya_code: get("wilaya_code"),
            company_name: get("company_name"),
            lang: ui.lang,
            accept_terms: form.elements.namedItem("accept_terms").checked ? "1" : "",
            marketing_opt_in: form.elements.namedItem("marketing_opt_in").checked ? "1" : ""
        };
    }

    function validate(values) {
        var errors = {};
        ["full_name", "phone", "email", "street", "city", "wilaya_code"].forEach(function (name) {
            if (!values[name]) {
                errors[name] = "required";
            }
        });
        if (values.email && !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(values.email)) {
            errors.email = "email_invalid";
        }
        if (values.phone) {
            var digits = values.phone.replace(/\D/g, "");
            if (digits.length < 9 || digits.length > 15 || /[^\d\s+().-]/.test(values.phone)) {
                errors.phone = "phone_invalid";
            }
        }
        if (values.accept_terms !== "1") {
            errors.accept_terms = "terms_required";
        }
        return errors;
    }

    function startResend(seconds) {
        window.clearInterval(ui.resendTimer);
        ui.resendLeft = Math.max(0, Math.round(Number(seconds) || 0));
        renderResend();
        if (ui.resendLeft > 0) {
            ui.resendTimer = window.setInterval(function () {
                ui.resendLeft -= 1;
                if (ui.resendLeft <= 0) {
                    ui.resendLeft = 0;
                    window.clearInterval(ui.resendTimer);
                }
                renderResend();
            }, 1000);
        }
    }

    function renderResend() {
        var btn = byId("ls-resend");
        if (!btn) {
            return;
        }
        btn.textContent = ui.resendLeft > 0 ? fill(t("resendWait"), {s: ui.resendLeft}) : t("resend");
        btn.disabled = ui.resendLeft > 0 || ui.busy;
    }

    function renderOtpInfo() {
        document.querySelectorAll(".ls-phone-slot").forEach(function (el) {
            el.textContent = ui.otp.masked || "";
        });
        var ttl = byId("ls-otp-ttl");
        if (ttl) {
            var minutes = Math.max(1, Math.round((Number(ui.otp.ttl) || 0) / 60));
            ttl.textContent = ui.otp.ttl ? fill(t("otpTtl"), {min: minutes}) : "";
        }
    }

    function showMessage(status) {
        ui.message = STR.fr.msg[status] ? status : "error";
        renderMessage();
        showStep("message");
    }

    function renderMessage() {
        if (!ui.message) {
            return;
        }
        var pair = (STR[ui.lang] || STR.fr).msg[ui.message];
        var title = byId("ls-msg-title");
        var text = byId("ls-msg-text");
        if (title) {
            title.textContent = pair[0];
        }
        if (text) {
            text.textContent = pair[1];
        }
        var support = byId("ls-msg-support");
        if (support) {
            support.hidden = SUPPORT_STATUSES.indexOf(ui.message) === -1;
        }
        var retry = byId("ls-msg-retry");
        if (retry) {
            retry.hidden = ["error", "network_error", "timeout", "channel_unavailable", "rate_limited"].indexOf(ui.message) === -1;
        }
    }

    function percentText(p) {
        return fill(t("percentOff"), {p: p});
    }

    function renderTicket() {
        var tk = ui.ticket;
        if (!tk) {
            return;
        }
        var pct = byId("ls-ticket-percent");
        var word = byId("ls-ticket-word");
        var code = byId("ls-ticket-code");
        var code2 = byId("ls-ticket-code-2");
        var exp = byId("ls-ticket-expiry");
        if (pct) {
            pct.textContent = "-" + percentText(tk.percent).replace(/ /g, "\u202f");
        }
        if (word) {
            word.textContent = t("percentWord");
        }
        if (code) {
            code.textContent = tk.code;
        }
        if (code2) {
            code2.textContent = tk.code;
        }
        if (exp) {
            var label = ui.lang === "en" ? tk.labelEn : tk.labelFr;
            if (!label && tk.expiresIso) {
                var ms = Date.parse(tk.expiresIso);
                label = Number.isFinite(ms) ? formatAlgiers(ms, ui.lang) : "";
            }
            exp.textContent = label ? fill(t(/alger|algiers/i.test(label) ? "expiryPlain" : "expiry"), {date: label}) : "";
        }
    }

    function acceptTicket(raw) {
        if (!raw || typeof raw !== "object") {
            return null;
        }
        var code = typeof raw.code === "string" ? raw.code.trim() : "";
        var percent = Number(raw.percent);
        if (!code || !Number.isFinite(percent) || percent <= 0 || percent > 100) {
            return null;
        }
        return {
            code: code,
            percent: Math.round(percent),
            expiresIso: typeof raw.expires_at_iso === "string" ? raw.expires_at_iso : "",
            labelFr: typeof raw.expires_label_fr === "string" ? raw.expires_label_fr : "",
            labelEn: typeof raw.expires_label_en === "string" ? raw.expires_label_en : ""
        };
    }

    function onRevealed() {
        if (!dialog) {
            return;
        }
        dialog.setAttribute("data-revealed", "");
        store("session", KEYS.revealed, token());
        var result = byId("ls-ticket-result");
        if (result) {
            result.removeAttribute("aria-hidden");
        }
        var live = byId("ls-dialog-live");
        if (live && ui.ticket) {
            live.textContent = fill(t("announceTicket"), {p: ui.ticket.percent, code: ui.ticket.code});
        }
        var heading = byId("ls-scratch-title");
        if (heading) {
            heading.focus({preventScroll: true});
        }
    }

    function showScratch() {
        renderTicket();
        dialog.removeAttribute("data-revealed");
        var result = byId("ls-ticket-result");
        if (result) {
            result.setAttribute("aria-hidden", "true");
        }
        var canvas = byId("ls-scratch");
        canvas.classList.remove("is-revealed", "is-crumbling");
        var wrap = byId("ls-scratch-wrap");
        wrap.classList.remove("is-revealed");
        setNotice("scratch", null);
        showStep("scratch");
        if (!dialog || !dialog.open) {
            return;
        }
        if (ui.scratch) {
            ui.scratch.destroy();
        }
        ui.scratch = window.AlterLaunchScratch.mount({
            canvas: canvas,
            fxCanvas: byId("ls-scratch-fx"),
            wrap: wrap,
            radius: 18,
            brush: 22,
            threshold: 0.6,
            label: t("foil"),
            onReveal: onRevealed
        });
        canvas.setAttribute("aria-label", t("scratchCanvas"));
        if (read("session", KEYS.revealed) && read("session", KEYS.revealed) === token()) {
            ui.scratch.revealNow();
        }
    }

    function handleReply(reply, context) {
        var status = reply && reply.status;
        if (status === "otp_sent") {
            if (reply.token) {
                setToken(String(reply.token));
            }
            ui.otp = {masked: String(reply.phone_masked || ""), ttl: Number(reply.ttl) || 0};
            renderOtpInfo();
            ui.fieldErrors = {};
            renderErrors();
            var codeInput = byId("ls-otp-code");
            if (context !== "resend" && codeInput) {
                codeInput.value = "";
            }
            setNotice("otp", context === "resend" ? "resent" : null, null, "ok");
            startResend(reply.resend_in);
            if (ui.step !== "otp") {
                showStep("otp");
            }
            return;
        }
        if (status === "issued") {
            var tk = acceptTicket(reply.ticket);
            if (!tk) {
                handleReply({status: "error"}, context);
                return;
            }
            if (reply.token) {
                setToken(String(reply.token));
            }
            ui.ticket = tk;
            showScratch();
            return;
        }
        if (status === "invalid") {
            var errors = reply.errors && typeof reply.errors === "object" ? reply.errors : {};
            ui.fieldErrors = {};
            Object.keys(errors).forEach(function (name) {
                ui.fieldErrors[name] = String(errors[name]);
            });
            renderErrors();
            if (ui.fieldErrors.code && ui.step === "otp") {
                setNotice("otp", null);
            } else {
                if (ui.step !== "form") {
                    showStep("form");
                }
                setNotice("form", "formFix");
            }
            focusFirstError();
            return;
        }
        if (status === "wrong_code") {
            var left = Number(reply.attempts_left);
            var key = !Number.isFinite(left) ? "wrongCodeNone" : left === 1 ? "wrongCodeOne" : left <= 0 ? "wrongCodeNone" : "wrongCode";
            setNotice("otp", key, {n: left});
            var input = byId("ls-otp-code");
            if (input) {
                input.select();
            }
            return;
        }
        if (status === "expired") {
            if (ui.step === "otp") {
                setNotice("otp", "expiredCode");
                startResend(0);
            } else {
                clearSession();
                showStep("form");
                setNotice("form", "sessionExpired");
            }
            return;
        }
        if (status === "unknown") {
            clearSession();
            showStep("form");
            setNotice("form", "unknownSession");
            return;
        }
        if (status === "rate_limited") {
            var wait = Math.max(0, Math.round(Number(reply.retry_in) || 0));
            if (ui.step === "form" || ui.step === "otp") {
                setNotice(ui.step, wait ? "rateLimited" : "rateLimitedShort", {s: wait});
                if (context === "resend" && wait) {
                    startResend(wait);
                }
            } else {
                showMessage("rate_limited");
            }
            return;
        }
        if (status === "network_error" || status === "timeout") {
            var netKey = status === "timeout" ? "timeoutError" : "networkError";
            if (ui.step === "form" || ui.step === "otp") {
                setNotice(ui.step, netKey);
            } else {
                showMessage(status);
            }
            return;
        }
        if (MESSAGE_STATUSES.indexOf(status) !== -1) {
            showMessage(status);
            return;
        }
        if (ui.step === "form" || ui.step === "otp") {
            setNotice(ui.step, "error");
        } else {
            showMessage("error");
        }
    }

    function call(path, fields, context, busyKey) {
        if (ui.busy) {
            return;
        }
        setBusy(true, busyKey);
        renderResend();
        post(path, fields).then(function (reply) {
            setBusy(false);
            renderResend();
            handleReply(reply, context);
        });
    }

    function openDialog(ev) {
        if (!dialog) {
            return;
        }
        if (!dialog.open) {
            ui.ticketOpener =
                (ev && ev.currentTarget && ev.currentTarget.focus ? ev.currentTarget : null) ||
                (document.activeElement && document.activeElement.focus ? document.activeElement : null) ||
                byId("ls-open-ticket");
            dialog.showModal();
        }
        var tok = token();
        if (tok) {
            showStep("loading");
            call("/ticket", {token: tok, idempotency_key: idempotencyKey()}, "ticket");
        } else {
            showStep("form");
            var first = form && form.elements.namedItem("full_name");
            if (first) {
                first.focus();
            }
        }
    }

    function closeDialog() {
        if (dialog && dialog.open) {
            dialog.close();
        }
    }

    function onDialogClosed() {
        if (ui.scratch) {
            ui.scratch.destroy();
            ui.scratch = null;
        }
        var opener = (ui.ticketOpener && ui.ticketOpener.isConnected ? ui.ticketOpener : null) || byId("ls-open-ticket");
        ui.ticketOpener = null;
        if (opener) {
            opener.focus({preventScroll: true});
        }
    }

    function submitForm(ev) {
        ev.preventDefault();
        if (ui.busy) {
            return;
        }
        var values = formValues();
        ui.fieldErrors = validate(values);
        renderErrors();
        if (Object.keys(ui.fieldErrors).length) {
            setNotice("form", "formFix");
            focusFirstError();
            return;
        }
        setNotice("form", null);
        values.idempotency_key = idempotencyKey();
        call("/register", values, "register", "sending");
    }

    function submitOtp(ev) {
        ev.preventDefault();
        if (ui.busy) {
            return;
        }
        var input = byId("ls-otp-code");
        var code = input ? input.value.replace(/\D/g, "") : "";
        ui.fieldErrors = {};
        if (code.length !== 6) {
            ui.fieldErrors.code = "code_format";
            renderErrors();
            if (input) {
                input.focus();
            }
            return;
        }
        renderErrors();
        setNotice("otp", null);
        call("/verify", {token: token(), code: code, idempotency_key: idempotencyKey()}, "verify", "verifying");
    }

    function resend() {
        if (ui.busy || ui.resendLeft > 0) {
            return;
        }
        setNotice("otp", null);
        call("/resend", {token: token()}, "resend", "sending");
    }

    function changeNumber() {
        window.clearInterval(ui.resendTimer);
        ui.resendLeft = 0;
        clearSession();
        ui.fieldErrors = {};
        renderErrors();
        setNotice("otp", null);
        setNotice("form", null);
        showStep("form");
        var phone = form && form.elements.namedItem("phone");
        if (phone) {
            phone.focus();
            phone.select();
        }
    }

    function copyCode() {
        if (!ui.ticket) {
            return;
        }
        var done = function () {
            setNotice("scratch", "copied", null, "ok");
        };
        var fail = function () {
            setNotice("scratch", "copyFail");
        };
        if (navigator.clipboard && navigator.clipboard.writeText) {
            navigator.clipboard.writeText(ui.ticket.code).then(done, fail);
        } else {
            fail();
        }
    }

    function initDialog() {
        if (!dialog) {
            return;
        }
        document.querySelectorAll("[data-action='open-ticket']").forEach(function (btn) {
            btn.addEventListener("click", openDialog);
        });
        dialog.querySelectorAll("[data-action='close']").forEach(function (btn) {
            btn.addEventListener("click", closeDialog);
        });
        dialog.addEventListener("close", onDialogClosed);
        if (form) {
            form.addEventListener("submit", submitForm);
            form.addEventListener("input", function (ev) {
                var name = ev.target && ev.target.name;
                if (name && ui.fieldErrors[name]) {
                    delete ui.fieldErrors[name];
                    renderErrors();
                }
            });
        }
        if (otpForm) {
            otpForm.addEventListener("submit", submitOtp);
        }
        var codeInput = byId("ls-otp-code");
        if (codeInput) {
            codeInput.addEventListener("input", function () {
                var clean = codeInput.value.replace(/\D/g, "").slice(0, 6);
                if (clean !== codeInput.value) {
                    codeInput.value = clean;
                }
                if (ui.fieldErrors.code) {
                    delete ui.fieldErrors.code;
                    renderErrors();
                }
            });
        }
        var resendBtn = byId("ls-resend");
        if (resendBtn) {
            resendBtn.addEventListener("click", resend);
        }
        var change = byId("ls-change-number");
        if (change) {
            change.addEventListener("click", changeNumber);
        }
        var reveal = byId("ls-reveal-btn");
        if (reveal) {
            reveal.addEventListener("click", function () {
                if (ui.scratch) {
                    ui.scratch.reveal();
                }
            });
        }
        var copy = byId("ls-copy-code");
        if (copy) {
            copy.addEventListener("click", copyCode);
        }
        var retry = byId("ls-msg-retry");
        if (retry) {
            retry.addEventListener("click", function () {
                if (token()) {
                    openDialog();
                } else {
                    showStep("form");
                }
            });
        }
        var legal = byId("ls-legal-dialog");
        if (legal) {
            document.querySelectorAll("[data-action='open-legal']").forEach(function (btn) {
                btn.addEventListener("click", function (ev) {
                    ui.legalOpener =
                        (ev && ev.currentTarget && ev.currentTarget.focus ? ev.currentTarget : null) ||
                        (document.activeElement && document.activeElement.focus ? document.activeElement : null) ||
                        btn;
                    legal.showModal();
                    var legalTitle = byId("ls-legal-title");
                    if (legalTitle && legalTitle.focus) {
                        legalTitle.focus({preventScroll: true});
                    }
                });
            });
            legal.querySelectorAll("[data-action='close-legal']").forEach(function (btn) {
                btn.addEventListener("click", function () {
                    legal.close();
                });
            });
            legal.addEventListener("close", function () {
                var opener = ui.legalOpener && ui.legalOpener.isConnected
                    ? ui.legalOpener
                    : document.querySelector("[data-action='open-legal']");
                ui.legalOpener = null;
                if (opener && opener.focus) {
                    opener.focus({preventScroll: true});
                }
            });
        }
    }

    /* ----------------------------------------------------------------- boot */

    var bento = null;
    var background = null;

    var urlLang = "";
    try {
        urlLang = (new URLSearchParams(window.location.search).get("lang") || "").trim().toLowerCase();
    } catch (_err) {
        urlLang = "";
    }
    var storedTheme = read("local", KEYS.theme);
    var storedLang = read("local", KEYS.lang);
    ui.theme = storedTheme === "light" || storedTheme === "mix" ? storedTheme : "dark";
    ui.lang =
        urlLang === "en" || urlLang === "fr"
            ? urlLang
            : (storedLang === "en" || storedLang === "fr" ? storedLang : cfg.initialLang);
    html.setAttribute("data-theme", ui.theme);
    html.setAttribute("lang", ui.lang);

    if (window.AlterLaunchAntigravity) {
        background = window.AlterLaunchAntigravity.mount(byId("ls-antigravity"), {light: ui.theme !== "dark"});
    }
    if (window.AlterLaunchMagicBento) {
        bento = window.AlterLaunchMagicBento.attach(byId("ls-bento"), {theme: ui.theme === "dark" ? "dark" : "light"});
    }

    document.querySelectorAll("[data-theme-value]").forEach(function (btn) {
        btn.addEventListener("click", function () {
            setTheme(btn.getAttribute("data-theme-value"));
        });
    });
    document.querySelectorAll("[data-lang-value]").forEach(function (btn) {
        btn.addEventListener("click", function () {
            setLang(btn.getAttribute("data-lang-value"));
        });
    });

    app.setAttribute("data-ready", "");
    setTheme(ui.theme);
    setLang(ui.lang);
    syncTicketCard();
    initCountdown();
    initDialog();
})();
