# Alter 3D Print Mobile App (`APP-01`, Stage 2 Capacitor Shell, `dz.alter3d.erp`)

This directory contains the Stage 2 Capacitor native Android/iOS wrapper (`appId`: `dz.alter3d.erp`) for Alter 3D Print ERP, synced with Odoo `19.0` (`alter3d_workspace_ui`, `alter3d_whatsapp`, `alter3d_ecommerce`, `alter3d_core`).

> **Strict Repository Hygiene Rule:** Never commit `node_modules/`, `google-services.json`, `GoogleService-Info.plist`, signing `.keystore`/`.jks` files, or server credentials into Git. All sensitive native artifacts are gitignored in [`.gitignore`](.gitignore).

---

## 1. Bento Mobile UI (`www/`)

The bundled mobile shell in `www/` uses the unified Alter 3D Print Bento design with Dark | Light | Mix theme modes (where `Mix` pairs the dark obsidian shell/drawer/dock with light workspace cards) and full FR | EN localization:

- Header & Lateral Drawer: Approved faceted `A` mark (`Symbol - graphite.svg` / `Symbol - reverse.svg`) + `Alter 3D PRINT`, lateral drawer toggle positioned directly under the logo opening expandable App sub-lists (Overview, Workshop/Printers/Molds, Discuss/WA, Clients, Sales, Stock, Shipping, Client Pieces), right toolbar with Notifications bell & badge + User Profile Pill (real name + square-rounded photo + 1-tap photo upload synced via `alter3d_get_my_profile` / `alter3d_update_my_profile`).
- Overview: Real user greeting, crisp `HH:MM:SS` clock digits, larger interactive Strands Glass Orb centered above the Mushaf Ash-Sharif Arabic Quran / Dhikr card (bundled local SIL OFL `AmiriQuran-Regular.woff2`, ornate ayah medallions `﴿٤٤﴾`, Surah name). Spiritual mode (`Full Ayah | Full Dhikr | Random 1-by-1`) and rotation timer live inside the Customize sheet only. Social Media remains on hold (hidden by default).
- Printers & Queue: Bambu P1S + AMS & A1 + AMS Lite cards with PNG printer photos, live/interactive 26-bar Wake Slider progress readout, 4-slot AMS tray color pills + `⊘ Empty`/`Vide`, swipeable Print Queue rows, and 2-box QC checklist modal.
- WhatsApp & Team Voice: Native WhatsApp Web emerald inbox with WhatsApp Parameters gear sheet (Line 1 Amine & Line 2 Chahine status/QR/sync, Read Receipts / Always Online / Reject Calls toggles, Purge Demo Messages action), automatic filtering of fake/zero-message chats when a live line is connected, Devis PDF send, and `#general` Team Memo & Voice.
- Clients, Molds, Pieces & Shipping: `1:1` square client cards (DZD `DA`, never `$`) with Ticket de lancement (`code`, `%`, `Africa/Algiers` expiry, status) detail sheet + direct `/coming-soon` launch page link, Molds & Client Pieces 3D Tilted preview lightbox, Yalidine 58-wilaya shipments, and clean FR/EN empty states whenever connected to a live ERP with zero records (demo sample data is shown strictly in offline demo mode).
- Connect Live ERP & Storage Security: Strict URL validation allowing only `https://` Alter 3D Print hosts mirrored from `capacitor.config.json` (`erp.alter3dprint.com`, `alter3dprint.com`, `*.alter3dprint.com`, `*.alter3d.local`) or local loopback (`127.0.0.1`, `localhost`, `10.0.2.2`), CSP `connect-src` restricted to those exact origins, zero `innerHTML` sinks, in-memory-only client/ticket/WhatsApp/email data (never cached in `localStorage`), short-lived HMAC `X-Alter-Mobile-Token` auth for Capacitor WebViews (`https://localhost`, `capacitor://localhost`), and Capacitor Push Notifications integration.

---

## 2. Building the Android `.apk` (Local Build Machine Only)

```bash
cd mobile_app
npm install
npm run cap:add:android
npm run cap:sync
npm run cap:open:android
```

Keep `"cleartext": false` in [`capacitor.config.json`](capacitor.config.json) when committing to Git (`scripts/check-source.ps1` enforces it).
