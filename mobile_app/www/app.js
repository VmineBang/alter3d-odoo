/* Alter 3D Print Mobile ERP — Bento Edition (Dark / Light / Mix, Safe DOM Nodes Only) */
(function () {
  "use strict";

  const STORAGE_KEYS = {
    mode: "alter_mobile_mode",
    lang: "alter_mobile_lang",
    erpUrl: "alter3d_erp_base_url",
    erpConnected: "alter3d_erp_connected",
    profileName: "alter_mobile_profile_name",
    profileRole: "alter_mobile_profile_role",
    profilePhoto: "alter_mobile_profile_photo",
    spiritualMode: "alter_mobile_spiritual_mode",
    spiritualTimer: "alter_mobile_spiritual_timer",
    orbSizePx: "alter_mobile_orb_size",
    orbPos: "alter_mobile_orb_pos",
    orbColors: "alter_mobile_orb_colors",
    mushafPx: "alter_mobile_mushaf_px",
    overviewOrder: "alter_mobile_overview_order",
    overviewPrefs: "alter_mobile_overview_prefs",
    waSettings: "alter_mobile_wa_settings",
  };

  const LEGACY_SENSITIVE_STORAGE_KEYS = [
    "alter_mobile_profile_email",
    "alter_mobile_wa_threads",
    "alter_mobile_clients_cache",
    "alter_mobile_tickets_cache",
    "alter_mobile_session_token",
  ];

  const MOBILE_TOKEN_SESSION_KEY = "alter_mobile_session_token";

  const NON_PRIVATE_STORAGE_KEYS = new Set([
    STORAGE_KEYS.mode,
    STORAGE_KEYS.lang,
    STORAGE_KEYS.spiritualMode,
    STORAGE_KEYS.spiritualTimer,
    STORAGE_KEYS.orbSizePx,
    STORAGE_KEYS.orbPos,
    STORAGE_KEYS.orbColors,
    STORAGE_KEYS.mushafPx,
    STORAGE_KEYS.overviewOrder,
    STORAGE_KEYS.overviewPrefs,
    STORAGE_KEYS.erpUrl,
  ]);

  const DEFAULT_ORB_COLORS = ["#0507e7", "#cecece", "#5634ea", "#06b6d4"];
  const MOBILE_ORB_PRESETS = [
    { key: "cobalt", en: "Cobalt", fr: "Cobalt", colors: ["#0507e7", "#cecece", "#5634ea", "#06b6d4"] },
    { key: "cyan", en: "Glacier", fr: "Glacier", colors: ["#0284c7", "#e2e8f0", "#38bdf8", "#06b6d4"] },
    { key: "violet", en: "Iris", fr: "Iris", colors: ["#4f46e5", "#e0e7ff", "#7c3aed", "#3b82f6"] },
    { key: "emerald", en: "Bambu", fr: "Bambu", colors: ["#059669", "#d1fae5", "#10b981", "#06b6d4"] },
    { key: "ember", en: "Ember", fr: "Ambre", colors: ["#ea580c", "#fde68a", "#dc2626", "#f59e0b"] },
  ];
  const DEFAULT_OVERVIEW_ORDER = ["hero", "kpis", "production"];

  function getDefaultErpUrl() {
    try {
      const loc = window.location;
      if (loc && loc.pathname && loc.pathname.startsWith("/alter-mobile")) {
        return loc.origin;
      }
      if (loc && (loc.port === "18993" || loc.hostname === "127.0.0.1" || loc.hostname === "localhost")) {
        return "http://127.0.0.1:28069";
      }
    } catch (_err) {}
    return "https://erp.alter3d.local";
  }

  const PRIVATE_STORAGE_KEYS = [
    STORAGE_KEYS.erpConnected,
    STORAGE_KEYS.profileName,
    STORAGE_KEYS.profileRole,
    STORAGE_KEYS.profilePhoto,
    STORAGE_KEYS.waSettings,
    ...LEGACY_SENSITIVE_STORAGE_KEYS,
  ];

  let mobileSessionToken = "";

  function readSessionToken() {
    try {
      return String(window.sessionStorage.getItem(MOBILE_TOKEN_SESSION_KEY) || "").trim();
    } catch (_err) {
      return "";
    }
  }

  function setMobileToken(token) {
    const clean = String(token || "").trim();
    mobileSessionToken = clean;
    try {
      if (clean) {
        window.sessionStorage.setItem(MOBILE_TOKEN_SESSION_KEY, clean);
      } else {
        window.sessionStorage.removeItem(MOBILE_TOKEN_SESSION_KEY);
      }
    } catch (_err) {}
  }

  function purgeLegacySensitiveCache() {
    try {
      for (const key of LEGACY_SENSITIVE_STORAGE_KEYS) {
        window.localStorage.removeItem(key);
      }
    } catch (_err) {}
  }

  purgeLegacySensitiveCache();
  mobileSessionToken = readSessionToken();

  const MAX_PHOTO_BYTES = 5 * 1024 * 1024;
  const ALLOWED_PHOTO_MIMES = new Set(["image/png", "image/jpeg", "image/webp"]);
  const MAX_WA_MEDIA_BYTES = 16 * 1024 * 1024;
  const ALLOWED_WA_MEDIA_MIMES = new Set([
    "image/jpeg",
    "image/png",
    "image/webp",
    "image/gif",
    "video/mp4",
    "audio/ogg",
    "audio/mpeg",
    "audio/mp4",
    "application/pdf",
    "application/octet-stream",
  ]);
  const ALLOWED_WA_MEDIA_EXTS = new Set([
    ".jpg", ".jpeg", ".png", ".webp", ".gif",
    ".mp4", ".ogg", ".opus", ".mp3", ".m4a",
    ".pdf", ".3mf", ".stl",
  ]);
  const FILAMENT_BRAND_LABELS = {
    bambu_lab: { en: "Bambu Lab", fr: "Bambu Lab" },
    sunlu: { en: "SUNLU", fr: "SUNLU" },
    esun: { en: "eSUN", fr: "eSUN" },
    polymaker: { en: "Polymaker", fr: "Polymaker" },
    creality: { en: "Creality", fr: "Creality" },
    elegoo: { en: "Elegoo", fr: "Elegoo" },
    anycubic: { en: "Anycubic", fr: "Anycubic" },
    prusament: { en: "Prusament", fr: "Prusament" },
    eryone: { en: "Eryone", fr: "Eryone" },
    jayo: { en: "Jayo", fr: "Jayo" },
    kingroon: { en: "Kingroon", fr: "Kingroon" },
    generic_local: { en: "Generic / Local", fr: "Générique / Local" },
    unknown: { en: "Unbranded", fr: "Sans marque" },
  };
  const WAKE_BAR_COUNT = 26;
  const BASMALA = "بِسْمِ اللَّهِ الرَّحْمَٰنِ الرَّحِيمِ";

  const QURAN_AYAT = [
    {
      surahAr: "سُورَةُ الْحَشْرِ",
      arabic: "يَا أَيُّهَا الَّذِينَ آمَنُوا اتَّقُوا اللَّهَ وَلْتَنظُرْ نَفْسٌ مَّا قَدَّمَتْ لِغَدٍ ۖ وَاتَّقُوا اللَّهَ ۚ إِنَّ اللَّهَ خَبِيرٌ بِمَا تَعْمَلُونَ",
      ayahNumAr: "١٨",
      refEn: "Al-Hashr 59:18",
      refFr: "Al-Hashr 59:18",
    },
    {
      surahAr: "سُورَةُ الشَّرْحِ",
      arabic: "فَإِنَّ مَعَ الْعُسْرِ يُسْرًا ﴿٥﴾ إِنَّ مَعَ الْعُسْرِ يُسْرًا",
      ayahNumAr: "٦",
      refEn: "Ash-Sharh 94:5-6",
      refFr: "Ach-Charh 94:5-6",
    },
    {
      surahAr: "سُورَةُ الشَّرْحِ",
      arabic: "فَإِذَا فَرَغْتَ فَانصَبْ ﴿٧﴾ وَإِلَىٰ رَبِّكَ فَارْغَب",
      ayahNumAr: "٨",
      refEn: "Ash-Sharh 94:7-8",
      refFr: "Ach-Charh 94:7-8",
    },
    {
      surahAr: "سُورَةُ الطَّلَاقِ",
      arabic: "وَيَرْزُقْهُ مِنْ حَيْثُ لَا يَحْتَسِبُ ۚ وَمَن يَتَوَكَّلْ عَلَى اللَّهِ فَهُوَ حَسْبُهُ ۚ إِنَّ اللَّهَ بَالِغُ أَمْرِهِ ۚ قَدْ جَعَلَ اللَّهُ لِكُلِّ شَيْءٍ قَدْرًا",
      ayahNumAr: "٣",
      refEn: "At-Talaq 65:3",
      refFr: "At-Talaq 65:3",
    },
    {
      surahAr: "سُورَةُ الْبَقَرَةِ",
      arabic: "فَاذْكُرُونِي أَذْكُرْكُمْ وَاشْكُرُوا لِي وَلَا تَكْفُرُونِ",
      ayahNumAr: "١٥٢",
      refEn: "Al-Baqarah 2:152",
      refFr: "Al-Baqarah 2:152",
    },
    {
      surahAr: "سُورَةُ الرَّعْدِ",
      arabic: "الَّذِينَ آمَنُوا وَتَطْمَئِنُّ قُلُوبُهُم بِذِكْرِ اللَّهِ ۗ أَلَا بِذِكْرِ اللَّهِ تَطْمَئِنُّ الْقُلُوبُ",
      ayahNumAr: "٢٨",
      refEn: "Ar-Ra'd 13:28",
      refFr: "Ar-Ra'd 13:28",
    },
    {
      surahAr: "سُورَةُ إِبْرَاهِيمَ",
      arabic: "وَإِذْ تَأَذَّنَ رَبُّكُمْ لَئِن شَكَرْتُمْ لَأَزِيدَنَّكُمْ ۖ وَلَئِن كَفَرْتُمْ إِنَّ عَذَابِي لَشَدِيدٌ",
      ayahNumAr: "٧",
      refEn: "Ibrahim 14:7",
      refFr: "Ibrahim 14:7",
    },
    {
      surahAr: "سُورَةُ طٰهَ",
      arabic: "قَالَ رَبِّ اشْرَحْ لِي صَدْرِي ﴿٢٥﴾ وَيَسِّرْ لِي أَمْرِي ﴿٢٦﴾ وَاحْلُلْ عُقْدَةً مِّن لِّسَانِي ﴿٢٧﴾ يَفْقَهُوا قَوْلِي",
      ayahNumAr: "٢٨",
      refEn: "Ta-Ha 20:25-28",
      refFr: "Ta-Ha 20:25-28",
    },
    {
      surahAr: "سُورَةُ الضُّحَىٰ",
      arabic: "وَلَلْآخِرَةُ خَيْرٌ لَّكَ مِنَ الْأُولَىٰ ﴿٤﴾ وَلَسَوْفَ يُعْطِيكَ رَبُّكَ فَتَرْضَىٰ",
      ayahNumAr: "٥",
      refEn: "Ad-Duha 93:4-5",
      refFr: "Ad-Duha 93:4-5",
    },
    {
      surahAr: "سُورَةُ الشُّعَرَاءِ",
      arabic: "قَالَ كَلَّا ۖ إِنَّ مَعِيَ رَبِّي سَيَهْدِينِ",
      ayahNumAr: "٦٢",
      refEn: "Ash-Shu'ara 26:62",
      refFr: "Ach-Chou'ara 26:62",
    },
    {
      surahAr: "سُورَةُ الْحِجْرِ",
      arabic: "إِنَّا نَحْنُ نَزَّلْنَا الذِّكْرَ وَإِنَّا لَهُ لَحَافِظُونَ",
      ayahNumAr: "٩",
      refEn: "Al-Hijr 15:9",
      refFr: "Al-Hijr 15:9",
    },
    {
      surahAr: "سُورَةُ التَّوْبَةِ",
      arabic: "قُل لَّن يُصِيبَنَا إِلَّا مَا كَتَبَ اللَّهُ لَنَا هُوَ مَوْلَانَا ۚ وَعَلَى اللَّهِ فَلْيَتَوَكَّلِ الْمُؤْمِنُونَ",
      ayahNumAr: "٥١",
      refEn: "At-Tawbah 9:51",
      refFr: "At-Tawbah 9:51",
      noBasmala: true,
    },
    {
      surahAr: "سُورَةُ الْبَقَرَةِ",
      arabic: "وَمِنْهُم مَّن يَقُولُ رَبَّنَا آتِنَا فِي الدُّنْيَا حَسَنَةً وَفِي الْآخِرَةِ حَسَنَةً وَقِنَا عَذَابَ النَّارِ",
      ayahNumAr: "٢٠١",
      refEn: "Al-Baqarah 2:201",
      refFr: "Al-Baqarah 2:201",
    },
    {
      surahAr: "سُورَةُ الْكَهْفِ",
      arabic: "إِذْ أَوَى الْفِتْيَةُ إِلَى الْكَهْفِ فَقَالُوا رَبَّنَا آتِنَا مِن لَّدُنكَ رَحْمَةً وَهَيِّئْ لَنَا مِنْ أَمْرِنَا رَشَدًا",
      ayahNumAr: "١٠",
      refEn: "Al-Kahf 18:10",
      refFr: "Al-Kahf 18:10",
    },
    {
      surahAr: "سُورَةُ الْقَمَرِ",
      arabic: "وَلَقَدْ يَسَّرْنَا الْقُرْآنَ لِلذِّكْرِ فَهَلْ مِن مُّدَّكِرٍ",
      ayahNumAr: "١٧",
      refEn: "Al-Qamar 54:17",
      refFr: "Al-Qamar 54:17",
    },
    {
      surahAr: "سُورَةُ الْإِسْرَاءِ",
      arabic: "وَقُل رَّبِّ أَدْخِلْنِي مُدْخَلَ صِدْقٍ وَأَخْرِجْنِي مُخْرَجَ صِدْقٍ وَاجْعَل لِّي مِن لَّدُنكَ سُلْطَانًا نَّصِيرًا",
      ayahNumAr: "٨٠",
      refEn: "Al-Isra 17:80",
      refFr: "Al-Isra 17:80",
    },
  ];

  const ADHKAR_LIST = [
    { arabic: "سُبْحَانَ اللَّهِ وَبِحَمْدِهِ، سُبْحَانَ اللَّهِ الْعَظِيمِ", refEn: "Tasbih", refFr: "Tasbih" },
    { arabic: "لَا حَوْلَ وَلَا قُوَّةَ إِلَّا بِاللَّهِ الْعَلِيِّ الْعَظِيمِ", refEn: "Hawqala", refFr: "Hawqala" },
    { arabic: "أَسْتَغْفِرُ اللَّهَ الْعَظِيمَ وَأَتُوبُ إِلَيْهِ", refEn: "Istighfar", refFr: "Istighfar" },
    { arabic: "اللَّهُمَّ صَلِّ وَسَلِّمْ عَلَى نَبِيِّنَا مُحَمَّدٍ", refEn: "Salawat", refFr: "Salawat" },
    { arabic: "اللَّهُمَّ بَارِكْ لَنَا فِي رِزْقِنَا وَأَعْمَالِنَا وَأَوْقَاتِنَا", refEn: "Baraka", refFr: "Baraka" },
    { arabic: "اللَّهُمَّ لَا سَهْلَ إِلَّا مَا جَعَلْتَهُ سَهْلًا، وَأَنْتَ تَجْعَلُ الْحَزْنَ إِذَا شِئْتَ سَهْلًا", refEn: "Ease in work", refFr: "Facilitation" },
  ];

  const WILAYAS_58 = [
    "01 Adrar", "02 Chlef", "03 Laghouat", "04 Oum El Bouaghi", "05 Batna", "06 Béjaïa",
    "07 Biskra", "08 Béchar", "09 Blida", "10 Bouira", "11 Tamanrasset", "12 Tébessa",
    "13 Tlemcen", "14 Tiaret", "15 Tizi Ouzou", "16 Alger", "17 Djelfa", "18 Jijel",
    "19 Sétif", "20 Saïda", "21 Skikda", "22 Sidi Bel Abbès", "23 Annaba", "24 Guelma",
    "25 Constantine", "26 Médéa", "27 Mostaganem", "28 M'Sila", "29 Mascara", "30 Ouargla",
    "31 Oran", "32 El Bayadh", "33 Illizi", "34 Bordj Bou Arréridj", "35 Boumerdès", "36 El Tarf",
    "37 Tindouf", "38 Tissemsilt", "39 El Oued", "40 Khenchela", "41 Souk Ahras", "42 Tipaza",
    "43 Mila", "44 Aïn Defla", "45 Naâma", "46 Aïn Témouchent", "47 Ghardaïa", "48 Relizane",
    "49 Timimoun", "50 Bordj Badji Mokhtar", "51 Ouled Djellal", "52 Béni Abbès", "53 In Salah",
    "54 In Guezzam", "55 Touggourt", "56 Djanet", "57 El M'Ghair", "58 El Meniaa"
  ];

  const I18N = {
    en: {
      appTitle: "Alter 3D Print",
      online: "Online",
      offline: "Offline",
      modeDark: "Dark",
      modeLight: "Light",
      modeMix: "Mix",
      menuBtn: "Apps",
      backBtn: "Back",
      customizeBtn: "Customize",
      navOverview: "Overview",
      navPrinters: "Printers",
      navComms: "WhatsApp",
      navWorkshop: "Workshop",
      navConnect: "ERP",
      railTitle: "Alter 3D Print",
      railSubtitle: "Workspace Menu",
      welcomePrefix: "Salam",
      tagline: "A different way to make it.",
      dhikrLabel: "ذِكْرٌ",
      customizeTitle: "Customize Dashboard",
      themeModeLabel: "Theme Mode",
      spiritualModeLabel: "Quran & Dhikr Mode",
      modeFullAyah: "Full Ayah",
      modeFullDhikr: "Full Dhikr",
      modeRandomSingle: "Random 1-by-1",
      spiritualTimerLabel: "Rotation Timer",
      nextVerseNow: "Show next now",
      socialHoldLabel: "Social Media",
      socialHoldNote: "On hold — hidden until accounts are ready.",
      notifTitle: "Notifications",
      markAllRead: "Mark all read",
      noNotifs: "No unread notifications.",
      profileTitle: "My Profile",
      profileDisplayName: "Display Name",
      profilePhotoHint: "PNG, JPEG or WebP up to 5 MB",
      profileUploadBtn: "Upload Photo",
      profileRemovePhoto: "Remove Photo",
      profileSaveBtn: "Save Profile",
      profileSyncBtn: "Sync ERP",
      profileSavedLocal: "Profile updated locally.",
      profileSyncedErp: "Profile synced with Odoo ERP.",
      profileInvalidPhoto: "Choose a PNG, JPEG, or WebP image under 5 MB.",
      profileSwitchQuick: "Quick local preview",
      profileNameRequired: "Display name is required.",
      unsavedTitle: "Unsaved changes",
      unsavedBody: "Save your changes before leaving?",
      dirtyDiscardBtn: "Discard",
      dirtySaveBtn: "Save",
      requiredFieldsError: "Fill all highlighted required fields before saving.",
      loginUserRequired: "Enter your email or login.",
      loginPassRequired: "Enter your password.",
      qcChecksRequired: "Confirm both quality checks before saving.",
      kpiSales: "Sales",
      kpiSalesSub: "Confirmed quotes",
      kpiJobs: "Active Jobs",
      kpiJobsSub: "Prints & molds",
      kpiDispatch: "Dispatch",
      kpiDispatchSub: "Yalidine ready",
      kpiFilament: "Open Spools",
      kpiFilamentSub: "AMS + Drybox",
      productionTitle: "Filament Output",
      productionSub: "Finished parts by material",
      period7: "7d",
      period30: "30d",
      period90: "90d",
      printersTitle: "Bambu Printers",
      printersSub: "P1S + AMS · A1 + AMS Lite",
      printersSyncBtn: "Sync",
      printersSyncingBtn: "Syncing...",
      printersSyncedToast: "Printers synced.",
      syncFailedToast: "Sync failed. Check connection.",
      syncNeedsErpLogin: "Demo mode — sign in to ERP in Profile to sync live.",
      activePieceLbl: "Active piece",
      emptySlot: "Empty",
      printingState: "Printing",
      readyState: "Ready",
      queueTitle: "Print Queue",
      queueSub: "Swipe row or tap QC to inspect",
      qcBtn: "QC",
      qcDone: "QC Passed",
      qcModalTitle: "2-Point QC Checklist",
      qcDimLabel: "Dimensions & tolerances OK",
      qcSurfLabel: "Surface finish & layer adhesion OK",
      qcConfirmBtn: "Accept QC",
      cancel: "Cancel",
      close: "Close",
      waTitle: "Chats",
      waLinesSubtitle: "2 workshop lines",
      waConnected: "Connected",
      waLive: "Live",
      waSimulation: "Simulation",
      waScanQr: "Scan QR",
      waSettingsBtn: "Settings",
      waSettingsTitle: "WhatsApp Settings",
      waLiveFilterBanner: "Line connected · Test chats hidden",
      waSimFilterBanner: "Simulation preview · Demo chats visible",
      waSearchPh: "Search or start a chat",
      waFilterAll: "All",
      waFilterUnread: "Unread",
      waAllLines: "All lines",
      waNoChats: "No conversations yet.",
      waSendQuotePdf: "Quote PDF",
      waReadyUpdate: "Ready Update",
      waReadyTemplate: "Salam, your Alter 3D Print order is printed, quality-checked and ready for pickup or Yalidine.",
      waTypePh: "Type a message",
      waSend: "Send",
      waAttachMedia: "Attach media",
      waMediaPhoto: "Photo",
      waMediaVideo: "Video",
      waMediaAudio: "Voice note",
      waMediaDoc: "Document",
      waMediaSent: "Media sent on WhatsApp.",
      waMediaInvalid: "Use PNG, JPEG, WebP, GIF, MP4, OGG/MP3, PDF, 3MF, or STL under 16 MB.",
      waDownload: "Download",
      waMediaPreviewTitle: "Media preview",
      waUnlinkedNote: "Link this number to a client in Odoo to send a quote PDF.",
      waQrTitle: "Pair WhatsApp Line",
      waQrHint: "Open WhatsApp -> Linked Devices -> Link a Device and scan:",
      waQrCodeLbl: "Pairing code: ALTR-5402",
      waReadReceipts: "Read Receipts",
      waAlwaysOnline: "Always Online",
      waRejectCalls: "Reject Voice/Video Calls",
      waNotifSound: "Notification Sound",
      waSyncNow: "Sync Now",
      waSyncShort: "Sync",
      waSyncingBtn: "Syncing...",
      waNoConnectedLineToast: "No WhatsApp line connected — scan QR.",
      waPurgeDemoBtn: "Purge Demo Chats",
      waPurgeDone: "Demo and empty threads removed.",
      waSyncedToast: "WhatsApp sessions synced.",
      waSettingsSaved: "WhatsApp settings saved.",
      teamVoiceTitle: "Team Memo",
      teamVoiceSub: "#general & shop notes",
      voiceIdle: "Voice memo",
      voiceRecording: "Recording",
      voiceStop: "Stop",
      memoPlaceholder: "Write a shop-floor instruction...",
      memoSend: "Send",
      tabAll: "All",
      tabProducts: "Products",
      tabClients: "Clients",
      tabMolds: "Molds & Pieces",
      tabSalesStock: "Sales & Stock",
      tabShipping: "Yalidine 58",
      heroOrbSizeLbl: "Orb Size",
      heroOrbPosLbl: "Orb Position",
      heroOrbColorsLbl: "Orb Colors",
      heroMushafSizeLbl: "Quran Font Size",
      heroSubtitleToggle: "Show Subtitle",
      orbPosRight: "Right",
      orbPosLeft: "Left",
      orbPosCenter: "Center",
      overviewLayoutLabel: "Card Order & Sizes",
      elemTitleScale: "Title",
      elemValScale: "Value",
      elemBodyScale: "Text",
      elemMediaScale: "Visual",
      elemHeightLbl: "Height",
      elemWidthFull: "2 Cols",
      elemWidthHalf: "1 Col",
      loginSectionTitle: "Odoo Sign In",
      loginUserPh: "Email / Login",
      loginPassPh: "Password",
      loginSubmitBtn: "Sign In & Sync",
      loginMissingCreds: "Enter login and password.",
      loginFailed: "Sign in failed. Check login and password.",
      liveSyncedBadge: "Odoo synced",
      clientsTitle: "Clients",
      clientsSub: "Tap a client to view launch ticket",
      productsTitle: "Products",
      productsSub: "Catalog & stock by category",
      productsSearchPh: "Search products...",
      noProductsState: "No products recorded in Odoo yet.",
      noFilteredProductsState: "No products match this filter.",
      spoolsSearchPh: "Search spools...",
      needsDryingToggle: "Needs drying",
      needsDryingBadge: "Dry needed",
      noFilteredSpoolsState: "No spools match this filter.",
      resetFilterBtn: "Reset filter",
      dayUnit: "day",
      daysUnit: "days",
      inStockLbl: "in stock",
      launchPageBtn: "Launch Page",
      ticketCardTitle: "Launch Ticket",
      ticketCodeLbl: "Code",
      ticketIssuedLbl: "Issued",
      ticketExpiryLbl: "Expires",
      ticketStatusAvailable: "Available",
      ticketStatusReserved: "Reserved",
      ticketStatusRedeemed: "Redeemed",
      ticketStatusExpired: "Expired",
      ticketStatusInactive: "Inactive",
      ticketNone: "No launch ticket on file.",
      ticketOpenLaunchPage: "Open /coming-soon Launch Page",
      salesQuotesTitle: "Quotes (DZD)",
      salesQuotesSub: "Active workshop quotes",
      stockSpoolsTitle: "Open Spools",
      stockSpoolsSub: "Weight & drying status",
      spoolBrandPrefix: "Brand",
      moldsTitle: "Molds & Pieces",
      moldsSub: "Tap for 3D preview",
      shippingTitle: "Yalidine Parcels",
      shippingSub: "58 wilayas & COD check",
      wilayaFilterAll: "All 58 Wilayas",
      codPaidUpfront: "Paid upfront",
      codExactMatch: "Amount match",
      codMismatch: "Yalidine mismatch",
      codPending: "COD pending",
      connectTitle: "ERP Connection",
      connectSub: "HTTPS or local address only",
      erpUrlLabel: "ERP Base URL",
      erpUrlPh: "https://erp.alter3dprint.com",
      erpValidateBtn: "Validate & Save",
      erpOpenBtn: "Open /odoo",
      erpOpenLaunchBtn: "Open /coming-soon",
      erpPushBtn: "Push Alerts",
      erpUrlValid: "Validated & saved: ",
      erpUrlBlocked: "Blocked unsafe URL. Use an approved Alter 3D Print https:// host or local http:// (127.0.0.1, localhost, 10.0.2.2).",
      erpPushBrowser: "Browser mode: use Odoo 19 Web Push inside /odoo or the Android APK for FCM.",
      erpChecklistTitle: "Shop Checklist",
      erpChecklist: [
        "Weigh open spools before multi-hour prints (> 0 g required).",
        "Check nozzle diameter (0.2 / 0.4 / 0.6 / 0.8 mm) and clean PEI plate.",
        "Check drybox humidity before loading PETG, TPU, or PA-CF.",
        "Log reprint cause (adhesion, nozzle, power) when back online.",
      ],
      toastQcOk: "QC passed. Job marked Ready.",
      toastWaSent: "WhatsApp message sent.",
      toastDevisSent: "Quote PDF sent on WhatsApp.",
      toastMemoSent: "Team memo sent to ",
      ordersLbl: "orders",
      tiltedHint: "Drag or move pointer to tilt 3D preview",
      logoutBtn: "Log Out",
      loggedOutToast: "Signed out. Private cached data cleared.",
      sessionExpiredTitle: "Session expired — Reconnect",
      sessionExpiredBody: "Your ERP session expired. Private cached profile, WhatsApp, and client data were cleared.",
      offlineBannerTitle: "Offline — Reconnect",
      offlineBannerBody: "ERP connection is unavailable. Check your network and retry.",
      loggedOutBannerTitle: "Signed out — Reconnect",
      loggedOutBannerBody: "Private cached ERP state was cleared from this device.",
      retryBtn: "Retry",
      retryingBtn: "Retrying…",
      reconnectBtn: "Reconnect",
      noClientsState: "Sign in to ERP to load synced clients and launch tickets.",
      noClientsConnectedState: "No clients recorded in Odoo yet.",
      noMoldsState: "No client pieces or silicone molds recorded in Odoo yet.",
      noQuotesState: "No active quotations in Odoo.",
      noSpoolsState: "No open filament spools recorded in Odoo.",
      noShipmentsState: "No shipments recorded for this selection.",
      noPrintersState: "No printers configured in Odoo.",
      noQueueState: "No active print jobs in queue.",
      noProdState: "No completed filament jobs recorded for this period.",
      erpUnreachableDataState: "Data unavailable — ERP unreachable.",
      erpSyncingDataState: "Syncing live data from Odoo…",
      erpSyncErrorDataState: "Sync failed — check access or retry.",
      erpDisconnectedDataState: "Sign in to Odoo to view live data.",
      demoModeChip: "Demo mode",
      syncErrorChip: "Sync error",
      disconnectedChip: "Disconnected",
      guestName: "Guest",
    },
    fr: {
      appTitle: "Alter 3D Print",
      online: "En ligne",
      offline: "Hors ligne",
      modeDark: "Sombre",
      modeLight: "Clair",
      modeMix: "Mix",
      menuBtn: "Apps",
      backBtn: "Retour",
      customizeBtn: "Personnaliser",
      navOverview: "Accueil",
      navPrinters: "Parc 3D",
      navComms: "WhatsApp",
      navWorkshop: "Atelier",
      navConnect: "ERP",
      railTitle: "Alter 3D Print",
      railSubtitle: "Menu Atelier",
      welcomePrefix: "Salam",
      tagline: "Vous l’imaginez. On le fabrique.",
      dhikrLabel: "ذِكْرٌ",
      customizeTitle: "Personnaliser l'accueil",
      themeModeLabel: "Mode d'affichage",
      spiritualModeLabel: "Mode Coran & Dhikr",
      modeFullAyah: "Aya complète",
      modeFullDhikr: "Dhikr complet",
      modeRandomSingle: "Aléatoire 1 par 1",
      spiritualTimerLabel: "Intervalle de rotation",
      nextVerseNow: "Passer au suivant",
      socialHoldLabel: "Réseaux sociaux",
      socialHoldNote: "En pause — masqué jusqu'à l'ouverture des comptes.",
      notifTitle: "Notifications",
      markAllRead: "Tout marquer lu",
      noNotifs: "Aucune notification non lue.",
      profileTitle: "Mon profil",
      profileDisplayName: "Nom affiché",
      profilePhotoHint: "PNG, JPEG ou WebP jusqu'à 5 Mo",
      profileUploadBtn: "Changer la photo",
      profileRemovePhoto: "Retirer photo",
      profileSaveBtn: "Enregistrer",
      profileSyncBtn: "Synchroniser",
      profileSavedLocal: "Profil enregistré localement.",
      profileSyncedErp: "Profil synchronisé avec Odoo ERP.",
      profileInvalidPhoto: "Choisir une image PNG, JPEG ou WebP de moins de 5 Mo.",
      profileSwitchQuick: "Aperçu rapide local",
      profileNameRequired: "Le nom affiché est obligatoire.",
      unsavedTitle: "Modifications non enregistrées",
      unsavedBody: "Enregistrer vos modifications avant de quitter ?",
      dirtyDiscardBtn: "Ignorer",
      dirtySaveBtn: "Enregistrer",
      requiredFieldsError: "Remplissez les champs obligatoires en rouge avant d'enregistrer.",
      loginUserRequired: "Saisissez votre identifiant.",
      loginPassRequired: "Saisissez votre mot de passe.",
      qcChecksRequired: "Validez les deux points de contrôle avant d'enregistrer.",
      kpiSales: "Ventes",
      kpiSalesSub: "Devis confirmés",
      kpiJobs: "Tâches actives",
      kpiJobsSub: "Impressions & moules",
      kpiDispatch: "Expéditions",
      kpiDispatchSub: "Prêtes Yalidine",
      kpiFilament: "Bobines ouvertes",
      kpiFilamentSub: "AMS + Sécheur",
      productionTitle: "Production filament",
      productionSub: "Pièces terminées par matière",
      period7: "7j",
      period30: "30j",
      period90: "90j",
      printersTitle: "Imprimantes Bambu",
      printersSub: "P1S + AMS · A1 + AMS Lite",
      printersSyncBtn: "Synchroniser",
      printersSyncingBtn: "Synchro...",
      printersSyncedToast: "Imprimantes synchronisées.",
      syncFailedToast: "Échec de synchronisation.",
      syncNeedsErpLogin: "Mode démo — connectez l'ERP dans Profil pour synchroniser en direct.",
      activePieceLbl: "Pièce en cours",
      emptySlot: "Vide",
      printingState: "Impression",
      readyState: "Prêt",
      queueTitle: "File d’impression",
      queueSub: "Glisser la ligne ou ouvrir le contrôle qualité",
      qcBtn: "Contrôle",
      qcDone: "Validé",
      qcModalTitle: "Contrôle Qualité (2 points)",
      qcDimLabel: "Dimensions et tolérances conformes",
      qcSurfLabel: "État de surface et adhérence conformes",
      qcConfirmBtn: "Valider",
      cancel: "Annuler",
      close: "Fermer",
      waTitle: "Discussions",
      waLinesSubtitle: "2 lignes atelier",
      waConnected: "Connecté",
      waLive: "En direct",
      waSimulation: "Simulation",
      waScanQr: "Scanner QR",
      waSettingsBtn: "Paramètres",
      waSettingsTitle: "Paramètres WhatsApp",
      waLiveFilterBanner: "Ligne connectée · Fils de test masqués",
      waSimFilterBanner: "Mode simulation · Fils démo visibles",
      waSearchPh: "Rechercher ou démarrer une discussion",
      waFilterAll: "Toutes",
      waFilterUnread: "Non lues",
      waAllLines: "Toutes les lignes",
      waNoChats: "Aucune discussion pour le moment.",
      waSendQuotePdf: "Devis PDF",
      waReadyUpdate: "Commande prête",
      waReadyTemplate: "Salam, votre commande Alter 3D Print est prête (contrôle qualité validé) pour retrait ou livraison Yalidine.",
      waTypePh: "Écrire un message",
      waSend: "Envoyer",
      waAttachMedia: "Joindre un média",
      waMediaPhoto: "Photo",
      waMediaVideo: "Vidéo",
      waMediaAudio: "Message vocal",
      waMediaDoc: "Document",
      waMediaSent: "Média envoyé sur WhatsApp.",
      waMediaInvalid: "Formats acceptés : PNG, JPEG, WebP, GIF, MP4, OGG/MP3, PDF, 3MF ou STL (max 16 Mo).",
      waDownload: "Télécharger",
      waMediaPreviewTitle: "Aperçu du média",
      waUnlinkedNote: "Liez ce numéro à un client dans Odoo pour envoyer un devis PDF.",
      waQrTitle: "Associer la ligne WhatsApp",
      waQrHint: "Ouvrir WhatsApp -> Appareils connectés -> Connecter un appareil :",
      waQrCodeLbl: "Code d'appairage : ALTR-5402",
      waReadReceipts: "Confirmations de lecture",
      waAlwaysOnline: "Toujours en ligne",
      waRejectCalls: "Refuser les appels",
      waNotifSound: "Son des notifications",
      waSyncNow: "Synchroniser",
      waSyncShort: "Synchro",
      waSyncingBtn: "Synchro...",
      waNoConnectedLineToast: "Aucune ligne WhatsApp connectée — scannez le QR.",
      waPurgeDemoBtn: "Purger messages démo",
      waPurgeDone: "Messages démo et fils vides supprimés.",
      waSyncedToast: "Sessions WhatsApp synchronisées.",
      waSettingsSaved: "Paramètres WhatsApp enregistrés.",
      teamVoiceTitle: "Mémo équipe",
      teamVoiceSub: "#general et notes atelier",
      voiceIdle: "Note vocale",
      voiceRecording: "Enregistrement",
      voiceStop: "Arrêter",
      memoPlaceholder: "Écrire une consigne atelier...",
      memoSend: "Envoyer",
      tabAll: "Tout",
      tabProducts: "Produits",
      tabClients: "Clients",
      tabMolds: "Moules & Pièces",
      tabSalesStock: "Ventes & Stock",
      tabShipping: "Yalidine 58",
      heroOrbSizeLbl: "Taille Orbe",
      heroOrbPosLbl: "Position Orbe",
      heroOrbColorsLbl: "Couleurs Orbe",
      heroMushafSizeLbl: "Taille Coran",
      heroSubtitleToggle: "Afficher sous-titre",
      orbPosRight: "Droite",
      orbPosLeft: "Gauche",
      orbPosCenter: "Centre",
      overviewLayoutLabel: "Ordre & Tailles des cartes",
      elemTitleScale: "Titre",
      elemValScale: "Valeur",
      elemBodyScale: "Texte",
      elemMediaScale: "Visuel",
      elemHeightLbl: "Hauteur",
      elemWidthFull: "2 Cols",
      elemWidthHalf: "1 Col",
      loginSectionTitle: "Connexion Odoo",
      loginUserPh: "Email / Identifiant",
      loginPassPh: "Mot de passe",
      loginSubmitBtn: "Connexion & Sync",
      loginMissingCreds: "Saisir identifiant et mot de passe.",
      loginFailed: "Échec de connexion. Vérifiez vos identifiants.",
      liveSyncedBadge: "Odoo connecté",
      clientsTitle: "Clients",
      clientsSub: "Toucher un client pour voir son ticket",
      productsTitle: "Produits",
      productsSub: "Catalogue et stock par famille",
      productsSearchPh: "Rechercher un produit...",
      noProductsState: "Aucun produit enregistré dans Odoo pour le moment.",
      noFilteredProductsState: "Aucun produit pour ce filtre.",
      spoolsSearchPh: "Rechercher une bobine...",
      needsDryingToggle: "À sécher",
      needsDryingBadge: "À sécher",
      noFilteredSpoolsState: "Aucune bobine pour ce filtre.",
      resetFilterBtn: "Tout afficher",
      dayUnit: "jour",
      daysUnit: "jours",
      inStockLbl: "en stock",
      launchPageBtn: "Page lancement",
      ticketCardTitle: "Ticket de lancement",
      ticketCodeLbl: "Code",
      ticketIssuedLbl: "Émis le",
      ticketExpiryLbl: "Expire le",
      ticketStatusAvailable: "Disponible",
      ticketStatusReserved: "Réservé",
      ticketStatusRedeemed: "Utilisé",
      ticketStatusExpired: "Expiré",
      ticketStatusInactive: "Inactif",
      ticketNone: "Aucun ticket de lancement enregistré.",
      ticketOpenLaunchPage: "Ouvrir /coming-soon",
      salesQuotesTitle: "Devis (DA)",
      salesQuotesSub: "Devis atelier actifs",
      stockSpoolsTitle: "Bobines ouvertes",
      stockSpoolsSub: "Poids et séchage atelier",
      spoolBrandPrefix: "Marque",
      moldsTitle: "Moules & Pièces",
      moldsSub: "Toucher pour l'aperçu 3D",
      shippingTitle: "Colis Yalidine",
      shippingSub: "58 wilayas et suivi COD",
      wilayaFilterAll: "Toutes les 58 Wilayas",
      codPaidUpfront: "Payé d'avance",
      codExactMatch: "Montant conforme",
      codMismatch: "Écart Yalidine",
      codPending: "COD en attente",
      connectTitle: "Connexion ERP",
      connectSub: "HTTPS ou adresse locale uniquement",
      erpUrlLabel: "URL de base ERP",
      erpUrlPh: "https://erp.alter3dprint.com",
      erpValidateBtn: "Valider & Enregistrer",
      erpOpenBtn: "Ouvrir /odoo",
      erpOpenLaunchBtn: "Ouvrir /coming-soon",
      erpPushBtn: "Alertes Push",
      erpUrlValid: "URL validée et enregistrée : ",
      erpUrlBlocked: "URL refusée. Seuls les hôtes Alter 3D Print https:// autorisés ou http:// local (127.0.0.1, localhost, 10.0.2.2) sont acceptés.",
      erpPushBrowser: "Mode navigateur : utilisez le Web Push Odoo 19 dans /odoo ou l'APK Android pour FCM.",
      erpChecklistTitle: "Aide-mémoire",
      erpChecklist: [
        "Peser les bobines entamées avant tout tirage long (> 0 g requis).",
        "Vérifier la buse (0.2 / 0.4 / 0.6 / 0.8 mm) et nettoyer le plateau PEI.",
        "Contrôler l'humidité du sécheur avant de charger PETG, TPU ou PA-CF.",
        "Noter la cause (adhérence, buse, coupure) sur toute réimpression.",
      ],
      toastQcOk: "Contrôle validé, pièce marquée Prête.",
      toastWaSent: "Message WhatsApp envoyé.",
      toastDevisSent: "Devis PDF envoyé sur WhatsApp.",
      toastMemoSent: "Consigne envoyée à ",
      ordersLbl: "commandes",
      tiltedHint: "Glisser pour incliner l'aperçu 3D",
      logoutBtn: "Déconnexion",
      loggedOutToast: "Déconnecté. Données privées effacées.",
      sessionExpiredTitle: "Session expirée — Reconnecter",
      sessionExpiredBody: "Votre session ERP a expiré. Les données privées (profil, WhatsApp, clients) ont été effacées.",
      offlineBannerTitle: "Hors ligne — Reconnecter",
      offlineBannerBody: "Connexion ERP indisponible. Vérifiez votre réseau puis réessayez.",
      loggedOutBannerTitle: "Déconnecté — Reconnecter",
      loggedOutBannerBody: "Le cache privé ERP a été effacé de cet appareil.",
      retryBtn: "Réessayer",
      retryingBtn: "Nouvelle tentative…",
      reconnectBtn: "Reconnecter",
      noClientsState: "Connectez-vous à l'ERP pour charger les clients et tickets.",
      noClientsConnectedState: "Aucun client enregistré dans Odoo pour le moment.",
      noMoldsState: "Aucune pièce client ni moule silicone enregistré dans Odoo.",
      noQuotesState: "Aucun devis actif dans Odoo.",
      noSpoolsState: "Aucune bobine ouverte enregistrée dans Odoo.",
      noShipmentsState: "Aucune expédition enregistrée pour cette sélection.",
      noPrintersState: "Aucune imprimante configurée dans Odoo.",
      noQueueState: "Aucune tâche dans la file d'impression.",
      noProdState: "Aucune production enregistrée sur cette période.",
      erpUnreachableDataState: "Données indisponibles — ERP injoignable.",
      erpSyncingDataState: "Synchronisation avec Odoo en cours…",
      erpSyncErrorDataState: "Échec de synchronisation Odoo — réessayez.",
      erpDisconnectedDataState: "Connectez-vous à Odoo pour afficher les données en direct.",
      demoModeChip: "Mode démo",
      syncErrorChip: "Erreur synchro",
      disconnectedChip: "Déconnecté",
      guestName: "Invité",
    },
  };

  const PRODUCTION_DATA = {
    7: [
      { code: "PLA", count: 24, color: "#6D98D2" },
      { code: "PETG", count: 16, color: "#C78652" },
      { code: "TPU", count: 9, color: "#5E9F9E" },
      { code: "ABS", count: 7, color: "#D97757" },
      { code: "PA-CF", count: 5, color: "#5A6475" },
    ],
    30: [
      { code: "PLA", count: 94, color: "#6D98D2" },
      { code: "PETG", count: 62, color: "#C78652" },
      { code: "TPU", count: 31, color: "#5E9F9E" },
      { code: "ABS", count: 22, color: "#D97757" },
      { code: "PA-CF", count: 18, color: "#5A6475" },
    ],
    90: [
      { code: "PLA", count: 268, color: "#6D98D2" },
      { code: "PETG", count: 174, color: "#C78652" },
      { code: "TPU", count: 88, color: "#5E9F9E" },
      { code: "ABS", count: 59, color: "#D97757" },
      { code: "PA-CF", count: 44, color: "#5A6475" },
    ],
  };

  const PRINTERS = [
    {
      id: "p1s",
      name: "Bambu P1S · Atelier #1",
      model: "P1S + AMS",
      serial: "***4821",
      state: "printing",
      progress: 78,
      file: "engrenage_pacf_v4.3mf",
      temps: "Nozzle 220°C · Bed 60°C · Layer 184/236 · ETA 42m",
      tempsFr: "Buse 220°C · Plateau 60°C · Couche 184/236 · ETA 42m",
      img: "assets/bambu_p1s_matte.png",
      activeJobThumbnailUrl: "assets/piece-gear.svg",
      ams: [
        { slot: "A1", loaded: true, mat: "PLA", color: "#AE040F" },
        { slot: "A2", loaded: true, mat: "PLA+", color: "#166FFF" },
        { slot: "A3", loaded: true, mat: "PETG", color: "#C78652" },
        { slot: "A4", loaded: false, mat: "", color: "" },
      ],
    },
    {
      id: "a1",
      name: "Bambu A1 · Banc #2",
      model: "A1 + AMS Lite",
      serial: "***7109",
      state: "ready",
      progress: 100,
      file: "support_capteur_petg.3mf",
      temps: "Nozzle 28°C · Bed 25°C · 0.4mm Textured PEI",
      tempsFr: "Buse 28°C · Plateau 25°C · PEI texturé 0.4mm",
      img: "assets/bambu_a1.png",
      activeJobThumbnailUrl: "assets/piece-bracket.svg",
      ams: [
        { slot: "A1", loaded: true, mat: "TPU", color: "#5E9F9E" },
        { slot: "A2", loaded: true, mat: "PLA", color: "#6D98D2" },
        { slot: "A3", loaded: false, mat: "", color: "" },
        { slot: "A4", loaded: false, mat: "", color: "" },
      ],
    },
  ];

  const INITIAL_QUEUE = [
    { id: "PJ-418", title: "Engrenage hélicoïdal PA-CF ×6", titleFr: "Engrenage hélicoïdal PA-CF ×6", printer: "Bambu P1S #1", eta: "42m", qcDone: false, pieceThumbnailUrl: "assets/piece-gear.svg" },
    { id: "PJ-419", title: "Support capteur PETG Orange ×12", titleFr: "Support capteur PETG Orange ×12", printer: "Bambu A1 #2", eta: "Ready", qcDone: false, pieceThumbnailUrl: "assets/piece-bracket.svg" },
    { id: "PJ-420", title: "Coffret moule silicone RTV-2", titleFr: "Coffret moule silicone RTV-2", printer: "Bambu P1S #1", eta: "2h 15m", qcDone: false, pieceThumbnailUrl: "assets/piece-mold-tray.svg" },
  ];

  const INITIAL_WA_SESSIONS = [
    { id: "amine", label: "Amine", pushName: "Alter 3D Print · Amine", phone: "07 70 04 31 33", state: "connected", transportMode: "live" },
    { id: "chahine", label: "Chahine", pushName: "Alter 3D Print · Chahine", phone: "05 40 02 69 76", state: "qr_pending", transportMode: "live" },
  ];

  const INITIAL_WA_THREADS = [
    {
      id: "th-karim",
      sessionId: "amine",
      transportMode: "live",
      isSynthetic: false,
      person: "Karim Benali",
      initials: "KB",
      phone: "05 51 84 22 10",
      linked: true,
      unread: 2,
      time: "14:22",
      quotes: ["DEV-2026-0418 — 14 500 DA", "DEV-2026-0421 — 28 900 DA"],
      messages: [
        { dir: "in", body: "Salam Amine, le devis pour les 6 engrenages PA-CF est prêt ?", time: "14:20" },
        { dir: "in", attachmentKind: "image", mediaUrl: "assets/piece-gear.svg", mediaFilename: "engrenage_ref.png", body: "Voici la pièce modèle.", time: "14:20" },
        { dir: "out", body: "Wa alaykoum salam Karim, oui je vous envoie le PDF tout de suite.", time: "14:21" },
      ],
    },
    {
      id: "th-meca",
      sessionId: "amine",
      transportMode: "live",
      isSynthetic: false,
      person: "SARL MécaOran",
      initials: "MO",
      phone: "07 72 19 40 88",
      linked: true,
      unread: 1,
      time: "13:05",
      quotes: ["DEV-2026-0409 — 42 000 DA"],
      messages: [
        { dir: "in", body: "Bonjour, confirmez-vous l'envoi Yalidine Oran -> Alger aujourd'hui ?", time: "13:05" },
      ],
    },
    {
      id: "th-phone-only",
      sessionId: "chahine",
      transportMode: "live",
      isSynthetic: false,
      person: "+213 558 19 44 02",
      initials: "",
      phone: "+213 558 19 44 02",
      linked: false,
      unread: 0,
      time: "11:40",
      quotes: [],
      messages: [
        { dir: "in", body: "Salam, vous faites les moules silicone sur mesure ?", time: "11:40" },
      ],
    },
    // Synthetic & zero-message CRM seeds — strictly filtered out when a live session is connected
    {
      id: "th-demo-sim",
      sessionId: "amine",
      transportMode: "simulation",
      isSynthetic: true,
      person: "Demo Simulation Bot",
      initials: "DB",
      phone: "05 00 00 00 01",
      linked: false,
      unread: 0,
      time: "08:00",
      quotes: [],
      messages: [
        { dir: "in", body: "Test message (hidden when connected).", time: "08:00" },
      ],
    },
    {
      id: "th-crm-empty",
      sessionId: "amine",
      transportMode: "live",
      isSynthetic: false,
      person: "CRM Seed Contact (0 msgs)",
      initials: "CS",
      phone: "06 00 00 00 02",
      linked: true,
      unread: 0,
      time: "",
      quotes: [],
      messages: [],
    },
  ];

  const INITIAL_NOTIFICATIONS = [
    {
      id: "n1",
      unread: true,
      route: "printers",
      titleEn: "Bambu P1S at 78% (Layer 184/236)",
      titleFr: "Bambu P1S à 78% (Couche 184/236)",
      meta: "engrenage_pacf_v4.3mf · 2m",
    },
    {
      id: "n2",
      unread: true,
      route: "whatsapp",
      titleEn: "Karim Benali requested Quote PDF",
      titleFr: "Karim Benali attend le Devis PDF",
      meta: "WhatsApp Amine · 12m",
    },
    {
      id: "n3",
      unread: true,
      route: "workshop",
      titleEn: "Launch Ticket ALT-LCH-30K9 issued (-30%)",
      titleFr: "Ticket de lancement ALT-LCH-30K9 émis (-30%)",
      meta: "Karim Benali · 31 Oran",
    },
  ];

  const INSTRUCTION_CHIPS = {
    en: [
      { key: "queue", label: "Check Queue", text: "Workshop priority: verify print queue and launch next approved job." },
      { key: "dry", label: "Dry Spools", text: "Dry open PETG / TPU spools before starting the next batch." },
      { key: "qc", label: "QC Inspection", text: "Run 2-point QC inspection on finished prints and molds." },
      { key: "ship", label: "Ship / Yalidine", text: "Prepare Yalidine parcel label and send WhatsApp ready update." },
    ],
    fr: [
      { key: "queue", label: "Vérifier file", text: "Priorité atelier : vérifier la file d’impression et lancer la pièce suivante." },
      { key: "dry", label: "Sécher bobine", text: "Mettre les bobines PETG / TPU au séchoir avant le prochain tirage." },
      { key: "qc", label: "Contrôle QC", text: "Effectuer le contrôle qualité 2 points des pièces et moules terminés." },
      { key: "ship", label: "Expédier / Yalidine", text: "Préparer le bordereau Yalidine et notifier le client sur WhatsApp." },
    ],
  };

  const TEAM_RECIPIENTS = [
    { key: "general", en: "All Team (#general)", fr: "Équipe (#general)" },
    { key: "amine", en: "Amine (Owner)", fr: "Amine (Gérant)" },
    { key: "chahine", en: "Chahine (Partner)", fr: "Chahine (Associé)" },
    { key: "karim_op", en: "Karim (3D Operator)", fr: "Karim (Opérateur 3D)" },
    { key: "assistant", en: "ERP Assistant", fr: "Assistant ERP" },
  ];

  const CONNECTED_FALLBACK_RECIPIENTS = [
    { key: "general", en: "All Team (#general)", fr: "Équipe (#general)" },
    { key: "assistant", en: "ERP Assistant", fr: "Assistant ERP" },
  ];

  function getActiveTeamRecipients() {
    if (state.erpConnected) {
      return Array.isArray(state.liveTeamRecipients) && state.liveTeamRecipients.length
        ? state.liveTeamRecipients
        : CONNECTED_FALLBACK_RECIPIENTS;
    }
    return TEAM_RECIPIENTS;
  }

  function getRecipientLabel(rec) {
    if (!rec) return state.lang === "fr" ? "Équipe (#general)" : "All Team (#general)";
    return state.lang === "fr"
      ? (rec.fr || rec.label || rec.en || rec.key)
      : (rec.en || rec.label || rec.fr || rec.key);
  }

  const CLIENTS = [
    {
      id: "c1",
      partnerId: 101,
      initials: "KB",
      name: "Karim Benali",
      phone: "05 51 84 22 10",
      wilaya: "31 Oran",
      orders: 12,
      totalDa: "68 400 DA",
      launchTicket: {
        has_ticket: true,
        code: "ALT-LCH-30K9",
        percent: 30,
        issued_at: "2026-11-28 18:30",
        expiry_label: "28 déc. 2026 à 18:30 (Africa/Algiers)",
        expiry_label_en: "28 Dec 2026 at 18:30 (Africa/Algiers)",
        status: "available",
      },
    },
    {
      id: "c2",
      partnerId: 102,
      initials: "MO",
      name: "SARL MécaOran",
      phone: "07 72 19 40 88",
      wilaya: "16 Alger",
      orders: 8,
      totalDa: "142 000 DA",
      launchTicket: {
        has_ticket: true,
        code: "ALT-LCH-20M4",
        percent: 20,
        issued_at: "2026-11-15 14:00",
        expiry_label: "15 déc. 2026 à 14:00 (Africa/Algiers)",
        expiry_label_en: "15 Dec 2026 at 14:00 (Africa/Algiers)",
        status: "redeemed",
      },
    },
    {
      id: "c3",
      partnerId: 103,
      initials: "NK",
      name: "Nadia Khelifi",
      phone: "06 61 30 74 15",
      wilaya: "25 Constantine",
      orders: 5,
      totalDa: "31 500 DA",
      launchTicket: {
        has_ticket: true,
        code: "ALT-LCH-10N7",
        percent: 10,
        issued_at: "2026-11-22 10:15",
        expiry_label: "22 déc. 2026 à 10:15 (Africa/Algiers)",
        expiry_label_en: "22 Dec 2026 at 10:15 (Africa/Algiers)",
        status: "reserved",
      },
    },
    {
      id: "c4",
      partnerId: 104,
      initials: "YB",
      name: "Yacine Brahimi",
      phone: "05 49 12 90 03",
      wilaya: "19 Sétif",
      orders: 4,
      totalDa: "24 800 DA",
      launchTicket: {
        has_ticket: true,
        code: "ALT-LCH-05Y2",
        percent: 5,
        issued_at: "2026-10-10 09:00",
        expiry_label: "10 nov. 2026 à 09:00 (Africa/Algiers)",
        expiry_label_en: "10 Nov 2026 at 09:00 (Africa/Algiers)",
        status: "expired",
      },
    },
  ];

  const SALES_QUOTES = [
    { id: "DEV-2026-0421", client: "Karim Benali", amountDa: "28 900 DA", stateEn: "Sent · -30% Ticket", stateFr: "Envoyé · Ticket -30%", codMatchState: "pending" },
    { id: "DEV-2026-0418", client: "Karim Benali", amountDa: "14 500 DA", stateEn: "Confirmed", stateFr: "Confirmé", codMatchState: "paid_upfront" },
    { id: "DEV-2026-0409", client: "SARL MécaOran", amountDa: "42 000 DA", stateEn: "In Production", stateFr: "En production", codMatchState: "exact_match" },
  ];

  const PRODUCTS_CATALOG_DEMO = [
    { id: "prd-pla", sku: "FIL-PLA-BLK", nameEn: "PLA+ Matte Black 1 kg", nameFr: "PLA+ Noir Mat 1 kg", catalogType: "filament", priceDzd: 2900, qtyAvailable: 12, leadDays: 0 },
    { id: "prd-petg", sku: "FIL-PETG-ORG", nameEn: "PETG Technical Orange 1 kg", nameFr: "PETG Orange Technique 1 kg", catalogType: "filament", priceDzd: 3400, qtyAvailable: 8, leadDays: 0 },
    { id: "prd-print", sku: "IMP-PACF-01", nameEn: "Custom 3D Print (PA-CF)", nameFr: "Impression 3D sur mesure (PA-CF)", catalogType: "print_service", priceDzd: 1800, qtyAvailable: null, leadDays: 2 },
    { id: "prd-p1s", sku: "PRN-P1S-AMS", nameEn: "Bambu Lab P1S + AMS", nameFr: "Bambu Lab P1S + AMS", catalogType: "printer", priceDzd: 189000, qtyAvailable: 2, leadDays: 1 },
    { id: "prd-noz", sku: "PRT-NOZ-04H", nameEn: "Hardened Steel Nozzle 0.4 mm", nameFr: "Buse acier trempé 0.4 mm", catalogType: "spare_part", priceDzd: 4200, qtyAvailable: 6, leadDays: 0 },
    { id: "prd-mold", sku: "MLD-RTV2-01", nameEn: "Custom RTV-2 Silicone Mold", nameFr: "Moule Silicone RTV-2 sur mesure", catalogType: "mold_silicone", priceDzd: 8500, qtyAvailable: 4, leadDays: 3 },
    { id: "prd-pei", sku: "ACC-PEI-256", nameEn: "Textured PEI Plate 256×256", nameFr: "Plateau PEI texturé 256×256", catalogType: "resale", priceDzd: 6500, qtyAvailable: 5, leadDays: 0 },
    { id: "prd-cad", sku: "SRV-CAD-3MF", nameEn: "CAD Modeling & 3MF Prep", nameFr: "Modélisation CAO & 3MF", catalogType: "service", priceDzd: 3500, qtyAvailable: null, leadDays: 1 },
  ];

  const OPEN_SPOOLS = [
    { id: "SP-104", polymer: "PA-CF Black", materialType: "PA-CF", filamentBrand: "bambu_lab", weightG: 640, humidityPct: 18, inDrybox: true, needsDrying: false, location: "Drybox #1 · 18% RH", color: "#5A6475", photoUrl: "" },
    { id: "SP-112", polymer: "PLA+ Cobalt", materialType: "PLA+", filamentBrand: "sunlu", weightG: 820, humidityPct: 24, inDrybox: true, needsDrying: false, location: "P1S AMS A2", color: "#166FFF", photoUrl: "" },
    { id: "SP-119", polymer: "PETG Orange", materialType: "PETG", filamentBrand: "esun", weightG: 510, humidityPct: 39, inDrybox: false, needsDrying: true, location: "P1S AMS A3 · 39% RH", color: "#C78652", photoUrl: "" },
    { id: "SP-125", polymer: "TPU 95A Teal", materialType: "TPU", filamentBrand: "generic_local", weightG: 390, humidityPct: 28, inDrybox: true, needsDrying: false, location: "A1 AMS Lite A1", color: "#5E9F9E", photoUrl: "" },
    { id: "SP-131", polymer: "ABS+ Graphite", materialType: "ABS", filamentBrand: "polymaker", weightG: 710, humidityPct: 44, inDrybox: false, needsDrying: true, location: "Banc #2 · 44% RH", color: "#D97757", photoUrl: "" },
  ];

  const MOLDS_PIECES = [
    { id: "m1", title: "Helical Gear PA-CF", titleFr: "Engrenage Hélicoïdal PA-CF", sub: "Client: MécaOran · 142 g · 0.4 mm", img: "assets/piece-gear.svg" },
    { id: "m2", title: "RTV-2 Silicone Mold", titleFr: "Moule Silicone RTV-2", sub: "3 cavities · 420 g Shore 20A", img: "assets/piece-mold-tray.svg" },
    { id: "m3", title: "PETG Mounting Bracket", titleFr: "Équerre Fixation PETG", sub: "Client: Karim B. · ±0.15 mm", img: "assets/piece-bracket.svg" },
    { id: "m4", title: "Cobalt Relief Plaque", titleFr: "Plaque Relief Cobalt", sub: "PLA+ Cobalt · Master Sample", img: "assets/piece-logo-relief.svg" },
  ];

  const SHIPMENTS = [
    { id: "YAL-310948", client: "SARL MécaOran", wilaya: "16 Alger", statusEn: "In Transit", statusFr: "En transit", cod: "42 000 DA", codMatchState: "exact_match" },
    { id: "YAL-310952", client: "Nadia Khelifi", wilaya: "25 Constantine", statusEn: "Ready Pickup", statusFr: "Prêt dépôt", cod: "0 DA", codMatchState: "paid_upfront" },
    { id: "YAL-310960", client: "Yacine Brahimi", wilaya: "19 Sétif", statusEn: "Delivered", statusFr: "Livré", cod: "9 200 DA", codMatchState: "mismatch", codVarianceDzd: -450 },
    { id: "YAL-310964", client: "Atelier Oran", wilaya: "31 Oran", statusEn: "Stop Desk", statusFr: "Stop Desk", cod: "6 800 DA", codMatchState: "pending" },
  ];

  // ---------------------------------------------------------------------------
  // Safe DOM Helpers (createElement / textContent only)
  // ---------------------------------------------------------------------------
  function el(tag, props, ...children) {
    const node = document.createElement(tag);
    let deferredValue;
    if (props) {
      for (const [k, v] of Object.entries(props)) {
        if (v === undefined || v === null || v === false) continue;
        if (k === "className") {
          node.className = v;
        } else if (k === "style" && typeof v === "string") {
          node.setAttribute("style", v);
        } else if (k.startsWith("on") && typeof v === "function") {
          node.addEventListener(k.slice(2).toLowerCase(), v);
        } else if (k === "value" && "value" in node) {
          deferredValue = v;
        } else if (k === "checked" && "checked" in node) {
          node.checked = Boolean(v);
        } else if (k === "disabled" && "disabled" in node) {
          node.disabled = Boolean(v);
        } else {
          node.setAttribute(k, String(v));
        }
      }
    }
    for (const child of children.flat(Infinity)) {
      if (child === undefined || child === null || child === false) continue;
      if (child instanceof Node) {
        node.appendChild(child);
      } else {
        node.appendChild(document.createTextNode(String(child)));
      }
    }
    if (deferredValue !== undefined) {
      node.value = deferredValue;
    }
    return node;
  }

  function svgEl(viewBox, pathDefs, attrs = {}) {
    const ns = "http://www.w3.org/2000/svg";
    const s = document.createElementNS(ns, "svg");
    s.setAttribute("viewBox", viewBox);
    s.setAttribute("aria-hidden", "true");
    for (const [k, v] of Object.entries(attrs)) {
      s.setAttribute(k, String(v));
    }
    for (const def of pathDefs) {
      const p = document.createElementNS(ns, def.tag || "path");
      for (const [pk, pv] of Object.entries(def)) {
        if (pk !== "tag") p.setAttribute(pk, String(pv));
      }
      s.appendChild(p);
    }
    return s;
  }

  function brandMarkSvg(size = 22) {
    const ns = "http://www.w3.org/2000/svg";
    const s = document.createElementNS(ns, "svg");
    s.setAttribute("viewBox", "0 0 145 145");
    s.setAttribute("aria-hidden", "true");
    s.setAttribute("width", String(size));
    s.setAttribute("height", String(size));
    s.setAttribute("class", "brand-mark-svg");
    const isLightShell = state && state.mode === "light";
    const accentFill = isLightShell ? "#8C8C8C" : "#A2A2A0";
    const primaryFill = isLightShell ? "#242424" : "#F6F6F4";
    const grp = document.createElementNS(ns, "g");
    grp.setAttribute("transform", "translate(14.842026 12.000000) scale(0.54497140)");
    const facets = [
      { fill: accentFill, d: "M91.4 14.2L116 0L143.6 15.93L119 30.13L118.6 30.82L91 14.89Z M62 113.66L92.45 96.08L92.45 131.28Z M142 62.8L173 116.49L142 134.39Z" },
      { fill: primaryFill, "fill-rule": "evenodd", d: "M91.4 14.2L119 30.13L119 222.03L90.8 205.75L90.8 165.12L49.2 141.1L30.5 173.49L7.2 160.04Z M92 61.7L62 113.66L92 130.98Z" },
      { fill: primaryFill, d: "M142 62.8L173 116.49L142 98.6Z M165.6 151.9L185 140.7L204.4 174.3Z" },
    ];
    for (const def of facets) {
      const p = document.createElementNS(ns, "path");
      for (const [pk, pv] of Object.entries(def)) {
        p.setAttribute(pk, String(pv));
      }
      grp.appendChild(p);
    }
    s.appendChild(grp);
    return s;
  }

  function iconSvg(kind, size = 16) {
    const icons = {
      menu: [{ d: "M4 6h16M4 12h16M4 18h10", stroke: "currentColor", "stroke-width": "2", "stroke-linecap": "round", fill: "none" }],
      overview: [{ d: "M3 10.5L12 3l9 7.5V20a1 1 0 0 1-1 1h-5v-6H9v6H4a1 1 0 0 1-1-1z", stroke: "currentColor", "stroke-width": "1.8", "stroke-linejoin": "round", fill: "none" }],
      printers: [{ d: "M6 9V3h12v6M6 18H4a2 2 0 0 1-2-2v-5a2 2 0 0 1 2-2h16a2 2 0 0 1 2 2v5a2 2 0 0 1-2 2h-2M6 14h12v7H6z", stroke: "currentColor", "stroke-width": "1.8", "stroke-linejoin": "round", fill: "none" }],
      whatsapp: [{ d: "M21 11.5a8.5 8.5 0 0 1-12.4 7.6L3 21l1.9-5.4A8.5 8.5 0 1 1 21 11.5z", stroke: "currentColor", "stroke-width": "1.8", "stroke-linejoin": "round", fill: "none" }],
      workshop: [{ d: "M12 2l8 4.5v11L12 22l-8-4.5v-11zM12 22v-9.5M20 6.5l-8 6-8-6", stroke: "currentColor", "stroke-width": "1.8", "stroke-linejoin": "round", fill: "none" }],
      purchases: [
        { d: "M6 2L3 6v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2V6l-3-4zM3 6h18", stroke: "currentColor", "stroke-width": "1.8", "stroke-linejoin": "round", fill: "none" },
        { d: "M16 10a4 4 0 0 1-8 0", stroke: "currentColor", "stroke-width": "1.8", "stroke-linecap": "round", fill: "none" },
      ],
      expenses: [
        { d: "M5 3h14a1 1 0 0 1 1 1v17l-3.5-2-3.5 2-3.5-2L6 21V4a1 1 0 0 1-1-1z", stroke: "currentColor", "stroke-width": "1.8", "stroke-linejoin": "round", fill: "none" },
        { d: "M9 9h6M9 13h6", stroke: "currentColor", "stroke-width": "1.8", "stroke-linecap": "round", fill: "none" },
      ],
      connect: [{ d: "M10 13a5 5 0 0 0 7.07 0l2.83-2.83a5 5 0 0 0-7.07-7.07L11 4.93M14 11a5 5 0 0 0-7.07 0L4.1 13.83a5 5 0 0 0 7.07 7.07L13 19.07", stroke: "currentColor", "stroke-width": "1.8", "stroke-linecap": "round", fill: "none" }],
      clients: [
        { d: "M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2", stroke: "currentColor", "stroke-width": "1.8", "stroke-linecap": "round", fill: "none" },
        { tag: "circle", cx: "9", cy: "7", r: "4", stroke: "currentColor", "stroke-width": "1.8", fill: "none" },
        { d: "M22 21v-2a4 4 0 0 0-3-3.87M16 3.13a4 4 0 0 1 0 7.75", stroke: "currentColor", "stroke-width": "1.8", "stroke-linecap": "round", fill: "none" },
      ],
      sales: [{ d: "M20.6 13.4l-7.2 7.2a2 2 0 0 1-2.8 0L2 12V2h10l8.6 8.6a2 2 0 0 1 0 2.8z", stroke: "currentColor", "stroke-width": "1.8", "stroke-linejoin": "round", fill: "none" }],
      stock: [{ d: "M21 16V8a2 2 0 0 0-1-1.7L13 2.3a2 2 0 0 0-2 0L4 6.3A2 2 0 0 0 3 8v8a2 2 0 0 0 1 1.7l7 4a2 2 0 0 0 2 0l7-4a2 2 0 0 0 1-1.7z", stroke: "currentColor", "stroke-width": "1.8", "stroke-linejoin": "round", fill: "none" }],
      shipping: [
        { d: "M1 3h15v13H1zM16 8h4l3 3v5h-7z", stroke: "currentColor", "stroke-width": "1.8", "stroke-linejoin": "round", fill: "none" },
        { tag: "circle", cx: "5.5", cy: "18.5", r: "2.2", stroke: "currentColor", "stroke-width": "1.8", fill: "none" },
        { tag: "circle", cx: "18.5", cy: "18.5", r: "2.2", stroke: "currentColor", "stroke-width": "1.8", fill: "none" },
      ],
      pieces: [{ d: "M22 19a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h5l2 3h9a2 2 0 0 1 2 2z", stroke: "currentColor", "stroke-width": "1.8", "stroke-linejoin": "round", fill: "none" }],
      bell: [
        { d: "M18 8A6 6 0 0 0 6 8c0 7-3 9-3 9h18s-3-2-3-9", stroke: "currentColor", "stroke-width": "1.8", "stroke-linejoin": "round", fill: "none" },
        { d: "M13.73 21a2 2 0 0 1-3.46 0", stroke: "currentColor", "stroke-width": "1.8", "stroke-linecap": "round", fill: "none" },
      ],
      gear: [
        { tag: "circle", cx: "12", cy: "12", r: "3", stroke: "currentColor", "stroke-width": "1.8", fill: "none" },
        { d: "M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 1 1-4 0v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 1 1 0-4h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3a2 2 0 1 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9c.26.6.85 1 1.51 1H21a2 2 0 1 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1z", stroke: "currentColor", "stroke-width": "1.6", "stroke-linejoin": "round", fill: "none" },
      ],
      sliders: [{ d: "M4 21v-7M4 10V3M12 21v-9M12 8V3M20 21v-5M20 12V3M1 14h6M9 8h6M17 16h6", stroke: "currentColor", "stroke-width": "1.8", "stroke-linecap": "round", fill: "none" }],
      sun: [{ d: "M12 4v2m0 12v2M4 12h2m12 0h2m-3.6-5.6-1.4 1.4m-8 8-1.4 1.4m0-10.8L7 7.8m8 8 1.4 1.4M12 8a4 4 0 1 0 0 8 4 4 0 0 0 0-8z", stroke: "currentColor", "stroke-width": "1.8", "stroke-linecap": "round", fill: "none" }],
      moon: [{ d: "M20 14.5A8 8 0 0 1 9.5 4 8.5 8.5 0 1 0 20 14.5z", stroke: "currentColor", "stroke-width": "1.8", "stroke-linejoin": "round", fill: "none" }],
      mix: [
        { tag: "circle", cx: "12", cy: "12", r: "8.5", stroke: "currentColor", "stroke-width": "1.8", fill: "none" },
        { d: "M12 3.5a8.5 8.5 0 0 1 0 17z", fill: "currentColor" },
      ],
      back: [
        { d: "M19 12H5M11 6l-6 6 6 6", stroke: "currentColor", "stroke-width": "2", "stroke-linecap": "round", "stroke-linejoin": "round", fill: "none" },
      ],
      search: [
        { tag: "circle", cx: "11", cy: "11", r: "7", stroke: "currentColor", "stroke-width": "1.9", fill: "none" },
        { d: "M20 20l-3.5-3.5", stroke: "currentColor", "stroke-width": "1.9", "stroke-linecap": "round", fill: "none" },
      ],
      paperclip: [
        { d: "M21.44 11.05l-8.49 8.49a5.5 5.5 0 0 1-7.78-7.78l8.49-8.49a3.5 3.5 0 0 1 4.95 4.95l-8.5 8.49a1.5 1.5 0 0 1-2.12-2.12l7.78-7.78", stroke: "currentColor", "stroke-width": "1.8", "stroke-linecap": "round", "stroke-linejoin": "round", fill: "none" },
      ],
      send: [
        { d: "M22 2L11 13M22 2l-7 20-4-9-9-4 20-7z", stroke: "currentColor", "stroke-width": "1.8", "stroke-linecap": "round", "stroke-linejoin": "round", fill: "none" },
      ],
      user: [
        { tag: "circle", cx: "12", cy: "8.5", r: "3.8", stroke: "currentColor", "stroke-width": "1.8", fill: "none" },
        { d: "M5 19.5a7 7 0 0 1 14 0", stroke: "currentColor", "stroke-width": "1.8", "stroke-linecap": "round", fill: "none" },
      ],
      camera: [
        { d: "M23 19a2 2 0 0 1-2 2H3a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h4l2-3h6l2 3h4a2 2 0 0 1 2 2z", stroke: "currentColor", "stroke-width": "1.8", "stroke-linejoin": "round", fill: "none" },
        { tag: "circle", cx: "12", cy: "13", r: "4", stroke: "currentColor", "stroke-width": "1.8", fill: "none" },
      ],
      video: [
        { d: "M23 7l-7 5 7 5V7z", stroke: "currentColor", "stroke-width": "1.8", "stroke-linejoin": "round", fill: "none" },
        { tag: "rect", x: "1", y: "5", width: "15", height: "14", rx: "2", stroke: "currentColor", "stroke-width": "1.8", fill: "none" },
      ],
      mic: [
        { tag: "rect", x: "9", y: "2", width: "6", height: "11", rx: "3", stroke: "currentColor", "stroke-width": "1.8", fill: "none" },
        { d: "M19 10v1a7 7 0 0 1-14 0v-1M12 18v4M8 22h8", stroke: "currentColor", "stroke-width": "1.8", "stroke-linecap": "round", fill: "none" },
      ],
      doc: [
        { d: "M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z", stroke: "currentColor", "stroke-width": "1.8", "stroke-linejoin": "round", fill: "none" },
        { d: "M14 2v6h6M8 13h8M8 17h5", stroke: "currentColor", "stroke-width": "1.8", "stroke-linecap": "round", fill: "none" },
      ],
      download: [
        { d: "M12 3v12m0 0l-4-4m4 4l4-4M4 19h16", stroke: "currentColor", "stroke-width": "1.8", "stroke-linecap": "round", "stroke-linejoin": "round", fill: "none" },
      ],
      products: [
        { tag: "rect", x: "3", y: "3", width: "7", height: "7", rx: "1.5", stroke: "currentColor", "stroke-width": "1.8", fill: "none" },
        { tag: "rect", x: "14", y: "3", width: "7", height: "7", rx: "1.5", stroke: "currentColor", "stroke-width": "1.8", fill: "none" },
        { tag: "rect", x: "3", y: "14", width: "7", height: "7", rx: "1.5", stroke: "currentColor", "stroke-width": "1.8", fill: "none" },
        { tag: "rect", x: "14", y: "14", width: "7", height: "7", rx: "1.5", stroke: "currentColor", "stroke-width": "1.8", fill: "none" },
      ],
      droplet: [
        { d: "M12 2.69l5.66 5.66a8 8 0 1 1-11.31 0z", stroke: "currentColor", "stroke-width": "1.8", "stroke-linejoin": "round", fill: "none" },
      ],
      package: [
        { d: "M16.5 9.4l-9-5.19M21 16V8a2 2 0 0 0-1-1.73l-7-4a2 2 0 0 0-2 0l-7 4A2 2 0 0 0 3 8v8a2 2 0 0 0 1 1.73l7 4a2 2 0 0 0 2 0l7-4A2 2 0 0 0 21 16z", stroke: "currentColor", "stroke-width": "1.8", "stroke-linejoin": "round", fill: "none" },
        { d: "M3.27 6.96L12 12.01l8.73-5.05M12 22.08V12", stroke: "currentColor", "stroke-width": "1.8", "stroke-linecap": "round", "stroke-linejoin": "round", fill: "none" },
      ],
    };
    return svgEl("0 0 24 24", icons[kind] || icons.overview, { width: size, height: size });
  }

  function spoolThumbSvg(colorHex = "#166FFF") {
    const safeColor = /^#[0-9a-f]{3,8}$/i.test(String(colorHex || "").trim()) ? String(colorHex).trim() : "#166FFF";
    return svgEl(
      "0 0 48 48",
      [
        { tag: "circle", cx: "24", cy: "24", r: "20", fill: "#1f2430", stroke: "rgba(255,255,255,0.16)", "stroke-width": "1.5" },
        { tag: "circle", cx: "24", cy: "24", r: "14.5", fill: "none", stroke: safeColor, "stroke-width": "7.5" },
        { tag: "circle", cx: "24", cy: "24", r: "16.5", fill: "none", stroke: "rgba(255,255,255,0.22)", "stroke-width": "1", "stroke-dasharray": "6 5" },
        { tag: "circle", cx: "24", cy: "24", r: "8.2", fill: "#141720", stroke: "rgba(255,255,255,0.2)", "stroke-width": "1.2" },
        { tag: "circle", cx: "24", cy: "24", r: "3.4", fill: "#2e3545" },
      ],
      { width: 42, height: 42 }
    );
  }

  // ---------------------------------------------------------------------------
  // Strict URL Validation (mirrors capacitor.config.json allowNavigation)
  // ---------------------------------------------------------------------------
  const ALLOWED_HTTPS_HOSTS = new Set(["erp.alter3dprint.com", "alter3dprint.com"]);
  const ALLOWED_HTTPS_WILDCARD_SUFFIXES = [".alter3dprint.com", ".alter3d.local"];

  function isAllowedAlterHost(hostname) {
    const host = String(hostname || "").toLowerCase();
    if (!host) return false;
    if (ALLOWED_HTTPS_HOSTS.has(host)) return true;
    return ALLOWED_HTTPS_WILDCARD_SUFFIXES.some(
      (suffix) => host.endsWith(suffix) && host.length > suffix.length
    );
  }

  function validateErpUrl(raw) {
    const trimmed = String(raw || "").trim().replace(/\/+$/, "");
    if (!trimmed) {
      return { ok: false, normalized: "" };
    }
    let parsed;
    try {
      parsed = new URL(trimmed);
    } catch (_err) {
      return { ok: false, normalized: "" };
    }
    if (parsed.username || parsed.password) {
      return { ok: false, normalized: "" };
    }
    const proto = parsed.protocol.toLowerCase();
    const host = parsed.hostname.toLowerCase();
    const isLoopback = host === "127.0.0.1" || host === "localhost" || host === "10.0.2.2";
    if (proto === "https:" && (isAllowedAlterHost(host) || isLoopback)) {
      return { ok: true, normalized: parsed.origin };
    }
    if (proto === "http:" && isLoopback) {
      return { ok: true, normalized: parsed.origin };
    }
    return { ok: false, normalized: "" };
  }

  function getValidatedLaunchUrl() {
    const check = validateErpUrl(state.erpUrl);
    if (check.ok) {
      return `${check.normalized}/coming-soon`;
    }
    return "https://alter3dprint.com/coming-soon";
  }

  function resolveSafeMediaUrl(rawUrl) {
    const clean = String(rawUrl || "").trim();
    if (!clean) return "";
    if (/^data:image\/svg\+xml\b/i.test(clean)) {
      return "";
    }
    if (/^(?:data:(?:image\/(?:png|jpe?g|webp|gif)|audio\/|video\/|application\/pdf)[;,]|blob:)/i.test(clean)) {
      return clean;
    }
    if (/^(?:\.\/)?assets\/[a-z0-9_./-]+$/i.test(clean) && !clean.includes("..")) {
      return clean;
    }
    if (
      clean.startsWith("/alter3d/whatsapp/media/") ||
      clean.startsWith("/alter3d/whatsapp/contact-avatar/") ||
      clean.startsWith("/web/image/") ||
      clean.startsWith("/web/content/")
    ) {
      const check = validateErpUrl(state.erpUrl);
      try {
        if (window.location && window.location.pathname && window.location.pathname.startsWith("/alter-mobile")) {
          return clean;
        }
      } catch (_err) {}
      return check.ok ? `${check.normalized}${clean}` : "";
    }
    try {
      const parsed = new URL(clean);
      const check = validateErpUrl(parsed.origin);
      if (check.ok) {
        return `${check.normalized}${parsed.pathname}${parsed.search}`;
      }
    } catch (_err) {}
    return "";
  }

  function formatCleanGrams(rawVal) {
    if (rawVal === undefined || rawVal === null || rawVal === "") return "0 g";
    let num;
    if (typeof rawVal === "number") {
      num = rawVal;
    } else {
      const normalized = String(rawVal)
        .replace(/\s+/g, "")
        .replace(/g$/i, "")
        .replace(",", ".");
      num = parseFloat(normalized);
    }
    if (!Number.isFinite(num)) return "0 g";
    const rounded = Math.max(0, Math.round(num));
    const grouped = String(rounded).replace(/\B(?=(\d{3})+(?!\d))/g, " ");
    return `${grouped} g`;
  }

  function formatCleanDzd(rawVal) {
    if (rawVal === undefined || rawVal === null || rawVal === "") return "0 DA";
    let num;
    if (typeof rawVal === "number") {
      num = rawVal;
    } else {
      const normalized = String(rawVal)
        .replace(/\s+/g, "")
        .replace(/(?:da|dzd)$/i, "")
        .replace(/,/g, "");
      num = parseFloat(normalized);
    }
    if (!Number.isFinite(num)) return String(rawVal);
    const rounded = Math.round(num);
    const sign = rounded < 0 ? "-" : "";
    const grouped = String(Math.abs(rounded)).replace(/\B(?=(\d{3})+(?!\d))/g, " ");
    return `${sign}${grouped} DA`;
  }

  function formatFilamentBrand(rawBrand, rawLabel = "") {
    const lbl = String(rawLabel || "").trim();
    if (lbl && !/^unknown$/i.test(lbl)) return lbl;
    const key = String(rawBrand || "").trim().toLowerCase();
    if (!key) return state.lang === "fr" ? "Sans marque" : "Unbranded";
    const hit = FILAMENT_BRAND_LABELS[key];
    if (hit) return state.lang === "fr" ? hit.fr : hit.en;
    return String(rawBrand).trim();
  }

  function cleanWorkshopLabel(raw) {
    return String(raw || "")
      .replace(/\s*\((?:PRO|R|MOLDS|MOLD-CALC)-\d+\)/gi, "")
      .replace(/\s{2,}/g, " ")
      .trim();
  }

  function isLaylCompany() {
    return /(?:layl|candle|bougie)/i.test(String(state.companyName || ""));
  }

  function isCandleProduct(item) {
    if (!item || typeof item !== "object") return false;
    const cat = String(item.catalogType || item.alter3d_catalog_type || "").trim().toLowerCase();
    if (cat === "candle") return true;
    const combined = `${item.nameFr || ""} ${item.nameEn || ""} ${item.name || ""}`;
    return /\b(?:bougie|bougies|candle|candles|cire\s+de\s+soja|soy\s+wax)\b/i.test(combined);
  }

  function getProductCategories() {
    const fr = state.lang === "fr";
    if (isLaylCompany()) {
      return [
        { key: "all", label: fr ? "Tous" : "All" },
        { key: "candle", label: fr ? "Bougies & Cires" : "Candles & Wax" },
        { key: "mold_silicone", label: fr ? "Moules" : "Molds" },
        { key: "resale", label: fr ? "Accessoires" : "Accessories" },
        { key: "service", label: fr ? "Services" : "Services" },
      ];
    }
    return [
      { key: "all", label: fr ? "Tous" : "All" },
      { key: "filament", label: fr ? "Filaments" : "Filaments" },
      { key: "print_service", label: fr ? "Impression 3D" : "3D Printing" },
      { key: "printer", label: fr ? "Imprimantes" : "Printers" },
      { key: "spare_part", label: fr ? "Pièces" : "Parts" },
      { key: "mold_silicone", label: fr ? "Moules" : "Molds" },
      { key: "resale", label: fr ? "Accessoires" : "Accessories" },
      { key: "service", label: fr ? "Services" : "Services" },
    ];
  }

  function getSpoolMaterialCategories() {
    const fr = state.lang === "fr";
    return [
      { key: "all", label: fr ? "Toutes" : "All" },
      { key: "pla", label: "PLA" },
      { key: "petg", label: "PETG" },
      { key: "tpu", label: "TPU" },
      { key: "abs_asa", label: "ABS / ASA" },
      { key: "technical", label: fr ? "Techniques" : "Technical" },
    ];
  }

  function resolveSpoolMaterialBucket(sp) {
    const raw = `${(sp && (sp.materialType || sp.material_type)) || ""} ${(sp && sp.polymer) || ""}`.toUpperCase();
    if (/\bPETG\b/.test(raw)) return "petg";
    if (/\bTPU\b|\bTPE\b/.test(raw)) return "tpu";
    if (/\bABS\b|\bASA\b/.test(raw)) return "abs_asa";
    if (/\bPA\b|PA-?CF|NYLON|\bPC\b|\bPVA\b|CARBON|OTHER|TECH/.test(raw)) return "technical";
    if (/\bPLA\b|PLA\+/.test(raw)) return "pla";
    return "technical";
  }

  function spoolNeedsDrying(sp) {
    if (!sp || typeof sp !== "object") return false;
    if (sp.needsDrying === true || sp.needs_drying === true) return true;
    const hum = Number(sp.humidityPct ?? sp.relative_humidity_pct);
    if (Number.isFinite(hum) && hum >= 35) return true;
    if (sp.inDrybox === false || sp.in_drybox === false) return true;
    const loc = String(sp.location || "");
    const rhMatch = loc.match(/(\d+)\s*%\s*rh/i);
    if (rhMatch && Number(rhMatch[1]) >= 35) return true;
    return /s[eé]cher|humid/i.test(loc);
  }

  function renderPillFilterBar({ testId, ariaLabel, items, activeKey, onSelect }) {
    const bar = el(
      "div",
      {
        className: "rb-pill-bar",
        role: "tablist",
        "aria-label": ariaLabel,
        "data-testid": testId,
      },
      items.map((item, idx) => {
        const isActive = activeKey === item.key;
        return el(
          "button",
          {
            type: "button",
            role: "tab",
            "aria-selected": isActive ? "true" : "false",
            className: isActive ? "rb-pill-btn is-active" : "rb-pill-btn",
            "data-testid": `${testId}-${item.key}`,
            onClick: () => onSelect(item.key),
            onKeyDown: (ev) => {
              if (ev.key !== "ArrowRight" && ev.key !== "ArrowLeft") return;
              ev.preventDefault();
              const delta = ev.key === "ArrowRight" ? 1 : -1;
              const nextIdx = (idx + delta + items.length) % items.length;
              const nextItem = items[nextIdx];
              if (nextItem) {
                onSelect(nextItem.key);
                window.requestAnimationFrame(() => {
                  const nextBtn = document.querySelector(`[data-testid="${testId}-${nextItem.key}"]`);
                  if (nextBtn && typeof nextBtn.focus === "function") nextBtn.focus();
                });
              }
            },
          },
          el("span", null, item.label),
          typeof item.count === "number"
            ? el("span", { className: "rb-pill-count" }, String(item.count))
            : null
        );
      })
    );
    return el("div", { className: "rb-pill-bar-wrap" }, bar);
  }

  function getCodMatchMeta(matchState, varianceDzd = 0) {
    const key = String(matchState || "").trim().toLowerCase();
    if (key === "paid_upfront") {
      return { cls: "cod-match-badge is-paid-upfront", label: t("codPaidUpfront") };
    }
    if (key === "exact_match") {
      return { cls: "cod-match-badge is-exact-match", label: t("codExactMatch") };
    }
    if (key === "mismatch") {
      const vNum = Number(varianceDzd || 0);
      const suffix = Number.isFinite(vNum) && Math.abs(vNum) >= 1 ? ` (${formatCleanDzd(vNum)})` : "";
      return { cls: "cod-match-badge is-mismatch", label: `${t("codMismatch")}${suffix}` };
    }
    return { cls: "cod-match-badge is-pending", label: t("codPending") };
  }

  function isBannedWaLabel(raw) {
    const cleaned = String(raw || "").trim();
    if (!cleaned) return true;
    return /^(?:unlinked\s*contact|contact\s*non\s*li[eé]|uc|\?)$/i.test(cleaned);
  }

  function resolveWaContactDisplay(th) {
    const rawName = String((th && (th.person || th.partner_name || th.push_name)) || "").trim();
    const rawPhone = String((th && (th.phone || th.phone_display || th.phone_masked)) || "").trim();
    const cleanPhone = isBannedWaLabel(rawPhone) ? "" : rawPhone;
    let displayName = !isBannedWaLabel(rawName) ? rawName : cleanPhone;
    if (!displayName) {
      displayName = "Nouveau client WhatsApp (Fiche en attente)";
    }
    const looksLikePhone = /^[+\d\s().-]+$/.test(displayName);
    const isLidFallback = /^(?:WhatsApp\s*#|Nouveau client WhatsApp)/i.test(displayName);
    const isNamed = !looksLikePhone && !isLidFallback && /[a-z\u00C0-\u024F\u0600-\u06FF]/i.test(displayName);
    let initials = "";
    if (isNamed) {
      const cand = getInitials(displayName);
      initials = cand === "UC" ? displayName.slice(0, 1).toUpperCase() : cand;
    }
    const nameDigits = displayName.replace(/\D/g, "");
    const phoneDigits = cleanPhone.replace(/\D/g, "");
    const secondaryPhone = cleanPhone && (!nameDigits || nameDigits !== phoneDigits) ? cleanPhone : "";
    const avatarUrl = resolveSafeMediaUrl(th && (th.avatarUrl || th.avatar_url || ""));
    return { displayName, secondaryPhone, isNamed, initials, avatarUrl };
  }

  function cleanWaMessageText(rawBody) {
    const txt = String(rawBody || "").trim();
    if (!txt) return "";
    if (/^\[?(?:inbound\s+media\/event|m[eé]dia\s*\/\s*[eé]v[eé]nement\s+entrant)\]?$/i.test(txt)) {
      return "";
    }
    return txt;
  }

  function detectWaMediaKind(m) {
    if (!m || typeof m !== "object") return "none";
    const kind = String(m.attachmentKind || m.attachment_kind || "").toLowerCase();
    const mime = String(m.mediaMimetype || m.media_mimetype || "").toLowerCase();
    const fname = String(m.mediaFilename || m.attachmentName || m.pdf || "").toLowerCase();
    if (mime.includes("svg") || fname.endsWith(".svg")) return "none";
    if (kind === "image" || mime.startsWith("image/")) return "image";
    if (kind === "video" || mime.startsWith("video/")) return "video";
    if (kind === "audio" || kind === "voice_ogg_opus" || m.isVoiceNote || m.is_voice_note || mime.startsWith("audio/")) {
      return "audio";
    }
    if (kind === "document" || kind === "pdf_a4" || kind === "pdf_a6" || m.pdf || mime === "application/pdf") {
      return "document";
    }
    if (/\.(?:png|jpe?g|webp|gif)$/.test(fname)) return "image";
    if (/\.mp4$/.test(fname)) return "video";
    if (/\.(?:ogg|opus|mp3|m4a|wav)$/.test(fname)) return "audio";
    if (/\.(?:pdf|3mf|stl|docx?|xlsx?)$/.test(fname)) return "document";
    return "none";
  }

  function resolveWaMessageMediaUrl(m) {
    if (!m || typeof m !== "object") return "";
    if (m.mediaUrl) {
      const safe = resolveSafeMediaUrl(m.mediaUrl);
      if (safe) return safe;
    }
    const erpId = Number(m.erpId || (typeof m.id === "number" ? m.id : 0) || 0);
    const attId = Number(m.attachmentId || m.attachment_id || 0);
    const kind = detectWaMediaKind(m);
    if (erpId > 0 && (attId > 0 || kind !== "none")) {
      return resolveSafeMediaUrl(`/alter3d/whatsapp/media/${erpId}`);
    }
    if (attId > 0) {
      return resolveSafeMediaUrl(`/web/content/${attId}?download=true`);
    }
    return "";
  }

  function createModalCloseBtn(onClose, testId = "modal-close-btn") {
    return el(
      "button",
      {
        type: "button",
        className: "modal-close",
        "data-testid": testId,
        "aria-label": t("close"),
        title: t("close"),
        onClick: onClose,
      },
      "×"
    );
  }

  // ---------------------------------------------------------------------------
  // Private ERP State Wipe (Logout & HTTP 401 / Odoo Session Expired)
  // ---------------------------------------------------------------------------
  function isReducedMotion() {
    return Boolean(window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches);
  }

  function clearPrivateErpState(reason = "logged_out") {
    try {
      for (const key of PRIVATE_STORAGE_KEYS) {
        window.localStorage.removeItem(key);
      }
      const toRemove = [];
      for (let i = 0; i < window.localStorage.length; i++) {
        const k = window.localStorage.key(i);
        if (!k || NON_PRIVATE_STORAGE_KEYS.has(k)) continue;
        if (
          k.startsWith("alter_mobile_") ||
          k.startsWith("alter3d_") ||
          k.startsWith("alter_erp_") ||
          k.startsWith("wa_")
        ) {
          toRemove.push(k);
        }
      }
      for (const k of toRemove) {
        window.localStorage.removeItem(k);
      }
    } catch (_err) {}

    purgeLegacySensitiveCache();
    setMobileToken("");
    try {
      window.sessionStorage.clear();
    } catch (_err) {}

    state.erpConnected = false;
    state.sessionStatus = reason === "session_expired" ? "session_expired" : "logged_out";
    state.connectionIssue = "";
    state.liveBundleSyncedAt = "";
    state.liveBundleError = "";
    state.profile = {
      name: t("guestName"),
      role: "",
      email: "",
      photoUrl: "",
    };
    state.profileDraftName = "";
    state.profileError = "";
    state.waThreads = [];
    state.waContacts = [];
    state.waActiveThreadId = "";
    state.waMobilePane = "list";
    state.waReadFilter = "all";
    state.waDraft = "";
    state.waSelectedQuote = "";
    state.waMediaLightbox = null;
    state.waMediaSending = false;
    state.waSessions = state.waSessions.map((s) => ({
      ...s,
      erpId: 0,
      state: "disconnected",
    }));
    state.clients = [];
    state.moldsPieces = [];
    state.products = [];
    state.productCategoryFilter = "all";
    state.productSearch = "";
    state.selectedProductId = "";
    state.quotes = [];
    state.spools = [];
    state.spoolMaterialFilter = "all";
    state.spoolDryOnly = false;
    state.spoolSearch = "";
    state.selectedSpoolId = "";
    state.shipments = [];
    state.companyName = "Alter 3D Print";
    state.canViewFinancial = false;
    state.canViewWhatsapp = false;
    state.canPurchasing = false;
    state.waCanApproveOutbound = false;
    state.waPendingApprovals = [];
    state.waLeadFunnel = null;
    state.waApprovingId = 0;
    state.purchases = [];
    state.expenses = [];
    state.expenseCategories = [];
    state.custodyJournals = [];
    state.bonsLivraison = [];
    state.threeCaisses = null;
    state.expReceiptB64 = "";
    state.expReceiptName = "";
    state.printers = [];
    state.queue = [];
    state.activeClientId = null;
    state.notifications = [];
    state.memos = [];
    state.memoDraft = "";
    state.memoSending = false;
    state.voiceRecording = false;
    state.voiceElapsed = 0;
    if (voiceInterval) {
      window.clearInterval(voiceInterval);
      voiceInterval = 0;
    }
    state.liveTeamRecipients = [];
    state.voiceRecipient = "general";
    state.profileModalOpen = false;
    state.waSettingsOpen = false;
    state.notifModalOpen = false;
    state.waQrSessionId = null;
    state.qcModalJobId = null;
    state.tiltedModalPiece = null;
    state.dirtyLeavePrompt = null;
    state.formInvalidFields = {};
    state.navHistory = [];
    state.railOpen = false;
  }

  function enterConnectedErpMode() {
    const wasConnected = Boolean(state.erpConnected);
    state.erpConnected = true;
    saveKey(STORAGE_KEYS.erpConnected, "1");
    if (!wasConnected) {
      state.notifications = [];
      state.printers = [];
      state.queue = [];
      state.waSessions = [];
      state.waThreads = [];
      state.waContacts = [];
      state.waActiveThreadId = "";
      state.waSelectedQuote = "";
      state.memos = [];
      state.liveTeamRecipients = [];
      state.voiceRecipient = "general";
      state.clients = [];
      state.moldsPieces = [];
      state.products = [];
      state.quotes = [];
      state.spools = [];
      state.shipments = [];
    }
  }

  async function performLogout() {
    const check = validateErpUrl(state.erpUrl);
    if (check.ok && state.online) {
      try {
        const headers = { "Content-Type": "application/json", "X-Alter-Mobile": "1" };
        if (mobileSessionToken) {
          headers["X-Alter-Mobile-Token"] = mobileSessionToken;
        }
        await fetch(`${check.normalized}/alter-mobile/api/session`, {
          method: "POST",
          credentials: "include",
          headers,
          body: JSON.stringify({ action: "logout" }),
        });
      } catch (_err) {
        // Ignore network errors during logout wipe
      }
    }
    clearPrivateErpState("logged_out");
    state.liveKpis = null;
    state.liveProdByPeriod = null;
    state.liveBundleSyncedAt = "";
    state.liveBundleError = "";
    state.quotes = [];
    state.spools = [];
    state.shipments = [];
    showToast(t("loggedOutToast"));
    render();
  }

  // ---------------------------------------------------------------------------
  // Same-Origin / Loopback Mobile Bridge (/alter-mobile/api/session) & Bundle Sync
  // ---------------------------------------------------------------------------
  async function callMobileBridge(action, payload = {}, force = false) {
    const check = validateErpUrl(state.erpUrl);
    if (!check.ok || !state.online) {
      if (force) {
        state.connectionIssue = "offline";
        render();
      }
      return { ok: false, reason: "offline" };
    }
    if (!force && !state.erpConnected) {
      return { ok: false, reason: "standalone" };
    }
    const controller = typeof AbortController === "function" ? new AbortController() : null;
    const bridgeTimeoutMs = action === "sync_printers" || action === "sync_wa" ? 25000 : 12000;
    const timeoutId = controller ? window.setTimeout(() => controller.abort(), bridgeTimeoutMs) : 0;
    try {
      const reqHeaders = { "Content-Type": "application/json", "X-Alter-Mobile": "1" };
      if (mobileSessionToken && action !== "login") {
        reqHeaders["X-Alter-Mobile-Token"] = mobileSessionToken;
      }
      const resp = await fetch(`${check.normalized}/alter-mobile/api/session`, {
        method: "POST",
        credentials: "include",
        headers: reqHeaders,
        signal: controller ? controller.signal : undefined,
        body: JSON.stringify({ action, ...payload }),
      });
      if (timeoutId) window.clearTimeout(timeoutId);
      const data = await resp.json().catch(() => ({}));
      if (resp.status === 401) {
        const hadToken = Boolean(mobileSessionToken);
        setMobileToken("");
        if (action !== "login" && (state.erpConnected || hadToken)) {
          clearPrivateErpState("session_expired");
          render();
        }
        return { ok: false, reason: action === "login" ? "invalid_credentials" : "unauthenticated", error: data.error || "" };
      }
      if (!resp.ok || !data.ok) {
        if ((force || state.erpConnected) && (resp.status >= 500 || resp.status === 408 || resp.status === 429)) {
          state.connectionIssue = "offline";
          render();
        }
        return { ok: false, status: resp.status, reason: data.error || `http_${resp.status}`, error: data.error || "" };
      }
      const nextToken = (resp.headers && resp.headers.get("X-Alter-Mobile-Token")) || data.mobile_token || "";
      if (nextToken) {
        setMobileToken(nextToken);
      }
      state.connectionIssue = "";
      state.sessionStatus = "ok";
      enterConnectedErpMode();
      return { ok: true, data };
    } catch (_err) {
      if (timeoutId) window.clearTimeout(timeoutId);
      if (force || state.erpConnected) {
        state.connectionIssue = "offline";
        render();
      }
      return { ok: false, reason: "network" };
    }
  }

  function applyMobileBundle(bundle) {
    if (!bundle || typeof bundle !== "object") return;
    const hasKey = (k) => Object.prototype.hasOwnProperty.call(bundle, k);
    const isFullBundle =
      hasKey("workspace") &&
      hasKey("clients") &&
      hasKey("quotes") &&
      hasKey("spools") &&
      hasKey("shipments");
    if (hasKey("profile") && bundle.profile && typeof bundle.profile === "object") {
      const displayName = bundle.profile.display_name || bundle.profile.name || "";
      if (displayName) {
        state.profile.name = String(displayName).trim();
        if (!state.profileModalOpen) state.profileDraftName = state.profile.name;
        saveKey(STORAGE_KEYS.profileName, state.profile.name);
      }
      if (bundle.profile.role_label) {
        state.profile.role = String(bundle.profile.role_label).trim();
        saveKey(STORAGE_KEYS.profileRole, state.profile.role);
      }
      if (bundle.profile.email) {
        state.profile.email = String(bundle.profile.email).trim();
      }
      const hasCustomImg = bundle.profile.has_custom_image !== false;
      const imgB64 = hasCustomImg ? (bundle.profile.image_data_url || bundle.profile.image_128 || "") : "";
      if (typeof imgB64 === "string" && imgB64.length > 20) {
        const prefix = imgB64.startsWith("data:image/") ? "" : "data:image/png;base64,";
        state.profile.photoUrl = `${prefix}${imgB64}`;
        saveKey(STORAGE_KEYS.profilePhoto, state.profile.photoUrl);
      } else {
        state.profile.photoUrl = "";
        try {
          window.localStorage.removeItem(STORAGE_KEYS.profilePhoto);
        } catch (_e) {}
      }
    }

    const ws = bundle.workspace;
    if (ws && typeof ws === "object") {
      state.canViewFinancial = Boolean(ws.can_view_financial);
      state.canViewWhatsapp = Boolean(ws.can_view_whatsapp);
      if (ws.company_name) {
        const nextCo = String(ws.company_name).trim();
        if (nextCo && nextCo !== state.companyName) {
          state.companyName = nextCo;
          state.productCategoryFilter = "all";
        }
      }
      if (ws.ui_theme_mode && ["dark", "light", "mix"].includes(ws.ui_theme_mode)) {
        state.mode = ws.ui_theme_mode;
        saveKey(STORAGE_KEYS.mode, state.mode);
      }
      if (["full_ayah", "full_dhikr", "random_single"].includes(ws.spiritual_display_mode)) {
        state.spiritualMode = ws.spiritual_display_mode;
        saveKey(STORAGE_KEYS.spiritualMode, state.spiritualMode);
      }
      if (ws.spiritual_interval_min) {
        state.spiritualTimerMin = Number(ws.spiritual_interval_min) || 5;
        saveKey(STORAGE_KEYS.spiritualTimer, state.spiritualTimerMin);
      }
      const pilot = ws.overview_pilot;
      if (pilot && typeof pilot === "object") {
        if (pilot.kpis) state.liveKpis = pilot.kpis;
        if (pilot.production_periods) state.liveProdByPeriod = pilot.production_periods;
        if (pilot.fleet && Array.isArray(pilot.fleet.units)) {
          state.printers = pilot.fleet.units.map((u, idx) => {
            const modelLbl = u.short_model || u.printer_model_label || "Bambu";
            const defaultImg = /a1/i.test(modelLbl) ? "assets/bambu_a1.png" : "assets/bambu_p1s_matte.png";
            const thumbUrl = resolveSafeMediaUrl(u.active_job_thumbnail_url || u.piece_thumbnail_url || "");
            return {
              id: `erp-p-${u.id || idx}`,
              erpId: u.id,
              name: u.name || `Printer ${idx + 1}`,
              model: modelLbl,
              serial: u.masked_serial || "---",
              state: u.operational_state === "printing" ? "printing" : "ready",
              progress: Math.max(0, Math.min(100, Number(u.progress_pct || 0))),
              etaEn: u.eta_info || u.remaining_label || "Ready",
              etaFr: u.eta_info || u.remaining_label || "Prêt",
              temps: `${Math.round(Number(u.nozzle_actual || 0))}°C / ${Math.round(Number(u.bed_actual || 0))}°C`,
              tempsFr: `${Math.round(Number(u.nozzle_actual || 0))}°C / ${Math.round(Number(u.bed_actual || 0))}°C`,
              file: u.filename || u.job_ref || (u.operational_state === "printing" ? "Job" : (state.lang === "fr" ? "En veille" : "Idle")),
              img: defaultImg,
              activeJobThumbnailUrl: thumbUrl,
              ams: Array.isArray(u.ams_slots)
                ? u.ams_slots.map((sl) => ({
                    slot: sl.short_slot || `A${sl.slot_number || 1}`,
                    mat: sl.material || "",
                    color: sl.color_hex || "#6D98D2",
                    loaded: Boolean(sl.loaded),
                  }))
                : [],
            };
          });
        } else {
          state.printers = [];
        }
        if (Array.isArray(pilot.print_queue)) {
          state.queue = pilot.print_queue.map((q) => ({
            id: q.ref || `PJ-${q.id}`,
            erpId: q.id,
            title: q.title || q.ref,
            titleFr: q.title || q.ref,
            printer: q.printer || (state.lang === "fr" ? "Non assignée" : "Unassigned"),
            eta: q.eta || q.label || "—",
            qcDone: q.status === "done",
            canAcceptQc: Boolean(q.can_accept_qc),
            pieceThumbnailUrl: resolveSafeMediaUrl(q.piece_thumbnail_url || q.image_128_url || q.thumbnail_url || ""),
          }));
        } else {
          state.queue = [];
        }
      }

      const cards = Array.isArray(ws.visible_cards) ? ws.visible_cards : [];
      const voiceCard = cards.find((c) => c.widget_key === "ops_voice_note_hub");
      const rawTeamRecips = Array.isArray(ws.team_recipients)
        ? ws.team_recipients
        : (voiceCard && voiceCard.metrics && voiceCard.metrics.voice_note_data && Array.isArray(voiceCard.metrics.voice_note_data.team_recipients)
            ? voiceCard.metrics.voice_note_data.team_recipients
            : null);
      if (rawTeamRecips) {
        state.liveTeamRecipients = rawTeamRecips
          .filter((r) => r && typeof r.key === "string" && r.key.trim())
          .map((r) => ({
            key: String(r.key).trim(),
            label: String(r.label || ""),
            en: String(r.en || r.label || r.key),
            fr: String(r.fr || r.label || r.key),
          }));
        if (!getActiveTeamRecipients().some((r) => r.key === state.voiceRecipient)) {
          state.voiceRecipient = "general";
        }
      }
      const welcomeCard = cards.find((c) => c.widget_key === "ops_brand_welcome");
      if (welcomeCard) {
        state.welcomeWidgetId = Number(welcomeCard.id || 0);
        const cfg = welcomeCard.component_config || {};
        if (Number(cfg.orb_size_px) >= 56) {
          state.orbSizePx = Math.max(64, Math.min(240, Number(cfg.orb_size_px)));
          saveKey(STORAGE_KEYS.orbSizePx, state.orbSizePx);
        }
        if (["right", "left", "center"].includes(cfg.orb_position)) {
          state.orbPos = cfg.orb_position;
          saveKey(STORAGE_KEYS.orbPos, state.orbPos);
        } else if (cfg.orb_position === "right_tall") {
          state.orbPos = "right";
          saveKey(STORAGE_KEYS.orbPos, "right");
        }
        if (Array.isArray(cfg.orb_colors) && cfg.orb_colors.length >= 4) {
          state.orbColors = cfg.orb_colors.slice(0, 4);
          saveKey(STORAGE_KEYS.orbColors, JSON.stringify(state.orbColors));
        }
        if (Number(cfg.mushaf_font_px) >= 16) {
          state.mushafPx = Math.max(15, Math.min(34, Number(cfg.mushaf_font_px)));
          saveKey(STORAGE_KEYS.mushafPx, state.mushafPx);
        }
        if (typeof cfg.show_subtitle === "boolean") {
          state.showHeroSubtitle = cfg.show_subtitle;
        }
        state.overviewPrefs.hero = {
          ...(state.overviewPrefs.hero || {}),
          titleScale: clampScale(cfg.title_scale || 1),
          valScale: clampScale(cfg.value_scale || 1),
          bodyScale: clampScale(cfg.body_scale || 1),
          mediaScale: clampScale(cfg.media_scale || 1),
        };
        saveKey(STORAGE_KEYS.overviewPrefs, JSON.stringify(state.overviewPrefs));
      }
    }

    if (hasKey("whatsapp")) {
      if (bundle.whatsapp && bundle.whatsapp.can_view_whatsapp && bundle.whatsapp.whatsapp_data) {
        const wd = bundle.whatsapp.whatsapp_data;
        state.waCanApproveOutbound = Boolean(wd.can_approve_outbound);
        state.waPendingApprovals = Array.isArray(wd.pending_approvals) ? wd.pending_approvals : [];
        state.waLeadFunnel = wd.lead_funnel && typeof wd.lead_funnel === "object" ? wd.lead_funnel : null;
      if (Array.isArray(wd.sessions)) {
        state.waSessions = wd.sessions.map((s, idx) => ({
          id: s.line_slot === "line_2_partner" ? "chahine" : (s.line_slot === "line_1_owner" ? "amine" : `line-${s.id || idx}`),
          erpId: Number(s.id || 0),
          label: s.name || `Line ${idx + 1}`,
          phone: s.phone_display || "",
          state: s.session_state || s.state || "disconnected",
          transportMode: s.transport_mode || "simulation",
          pushName: s.push_name || "",
        }));
      }
      const wdQuotes = Array.isArray(wd.quotations) ? wd.quotations : [];
      const rawContacts = Array.isArray(wd.phone_contacts)
        ? wd.phone_contacts
        : (Array.isArray(wd.synced_contacts) ? wd.synced_contacts : []);
      state.waContacts = rawContacts.map((ct) => ({
        id: Number(ct.id || 0),
        name: String(ct.name || ct.push_name || ct.phone_display || "WhatsApp"),
        phoneDisplay: String(ct.phone_display || ""),
        lidId: String(ct.lid_id || ""),
      }));
      if (Array.isArray(wd.threads)) {
        const liveOnly = Boolean(wd.live_only_mode);
        const mapped = wd.threads.map((th) => {
          const matchedSess = state.waSessions.find((s) => Number(s.erpId) > 0 && Number(s.erpId) === Number(th.session_id));
          const pid = Number(th.partner_id || 0);
          const partnerQuotes = pid
            ? wdQuotes
                .filter((q) => Number(q.partner_id) === pid)
                .map((q) => ({ id: Number(q.id || 0), label: `${q.name} — ${q.amount_label || ""}`.trim() }))
            : [];
          const rawDisplay = resolveWaContactDisplay({
            id: String(th.id),
            person: th.person || "",
            phone: th.phone_display || th.phone_masked || "",
            avatar_url: th.avatar_url || "",
          });
          return {
            id: String(th.id),
            partnerId: pid,
            sessionId: matchedSess ? matchedSess.id : String(th.session_id || ""),
            sessionErpId: Number(th.session_id || (matchedSess && matchedSess.erpId) || 0),
            person: rawDisplay.displayName,
            initials: rawDisplay.initials,
            phone: th.phone_display || th.phone_masked || "",
            avatarUrl: rawDisplay.avatarUrl,
            linked: Boolean(th.is_linked || pid > 0),
            isUnlinkedLid: Boolean(th.is_unlinked_lid),
            unlinkedLidMessageId: Number(th.unlinked_lid_message_id || th.first_message_id || 0),
            isSynthetic: Boolean(th.is_synthetic),
            transportMode: liveOnly ? "live" : "simulation",
            unread: Number(th.unread_count || 0),
            time: th.last_time || "",
            lastTime: th.last_time || "",
            quotes: partnerQuotes.length ? partnerQuotes : wdQuotes.slice(0, 6).map((q) => ({ id: Number(q.id || 0), label: `${q.name} — ${q.amount_label || ""}`.trim() })),
            messages: Array.isArray(th.messages)
              ? th.messages.map((m) => ({
                  id: m.id,
                  erpId: Number(m.id || 0),
                  state: m.state || "",
                  dir: m.direction === "inbound" ? "in" : "out",
                  body: cleanWaMessageText(m.media_caption || m.voice_transcript || m.body || ""),
                  time: m.time_short || "",
                  pdf: m.attachment_name || "",
                  attachmentKind: m.attachment_kind || "none",
                  attachmentId: Number(m.attachment_id || 0),
                  attachmentName: m.attachment_name || "",
                  mediaMimetype: m.media_mimetype || "",
                  mediaFilename: m.media_filename || m.attachment_name || "",
                  mediaCaption: m.media_caption || "",
                  mediaUrl: resolveSafeMediaUrl(m.media_url || ""),
                  isVoiceNote: Boolean(m.is_voice_note),
                  voiceDurationSec: Number(m.voice_duration_sec || 0),
                  voiceTranscript: m.voice_transcript || "",
                }))
              : [],
          };
        });
        state.waThreads = liveOnly ? mapped.filter((th) => th.messages.length > 0 && !th.isSynthetic) : mapped;
        if (!state.waThreads.some((th) => th.id === state.waActiveThreadId)) {
          state.waActiveThreadId = state.waThreads[0] ? state.waThreads[0].id : "";
        }
      }
      } else {
        state.waSessions = [];
        state.waThreads = [];
        state.waContacts = [];
        state.waCanApproveOutbound = false;
        state.waPendingApprovals = [];
        state.waLeadFunnel = null;
        state.waActiveThreadId = "";
      }
    }

    if (hasKey("clients")) {
      state.clients = Array.isArray(bundle.clients) ? bundle.clients : [];
    }
    if (hasKey("quotes")) {
      state.quotes = Array.isArray(bundle.quotes)
        ? bundle.quotes.map((q) => ({
            ...q,
            amountDa: formatCleanDzd(q.amountDa || q.amount_total || 0),
            codMatchState: q.cod_amount_match_state || q.codMatchState || "",
          }))
        : [];
    }
    if (hasKey("spools")) {
      state.spools = Array.isArray(bundle.spools)
        ? bundle.spools.map((sp) => {
            const erpId = Number(sp.resId || sp.erpId || (typeof sp.id === "number" ? sp.id : 0) || 0);
            const rawThumb = sp.image_url || sp.spool_photo_url || sp.thumbnail_url || (erpId > 0 ? `/web/image/alter3d.filament.spool/${erpId}/image_128` : "");
            return {
              ...sp,
              materialType: sp.material_type || sp.materialType || "",
              humidityPct: sp.relative_humidity_pct !== undefined ? Number(sp.relative_humidity_pct) : sp.humidityPct,
              inDrybox: sp.in_drybox !== undefined ? Boolean(sp.in_drybox) : sp.inDrybox,
              needsDrying: sp.needs_drying !== undefined ? Boolean(sp.needs_drying) : sp.needsDrying,
              filamentBrand: sp.filament_brand || sp.filamentBrand || sp.brand || "unknown",
              filamentBrandLabel: sp.filament_brand_label || sp.filamentBrandLabel || "",
              weightG: sp.remaining_grams !== undefined ? sp.remaining_grams : sp.weightG,
              photoUrl: resolveSafeMediaUrl(rawThumb),
            };
          })
        : [];
    }
    if (hasKey("products")) {
      const mappedProducts = Array.isArray(bundle.products)
        ? bundle.products.map((pr, idx) => ({
            id: String(pr.id || `erp-prd-${idx}`),
            sku: String(pr.default_code || pr.sku || ""),
            nameEn: cleanWorkshopLabel(pr.nameEn || pr.name || ""),
            nameFr: cleanWorkshopLabel(pr.nameFr || pr.name || ""),
            catalogType: String(pr.alter3d_catalog_type || pr.catalogType || "resale").toLowerCase(),
            priceDzd: Number(pr.list_price ?? pr.priceDzd ?? 0),
            qtyAvailable: pr.type === "service" ? null : (pr.qty_available !== undefined ? Number(pr.qty_available) : (pr.qtyAvailable ?? null)),
            leadDays: Math.max(0, Math.round(Number(pr.sale_delay ?? pr.leadDays ?? 0))),
          }))
        : [];
      state.products = isLaylCompany() ? mappedProducts : mappedProducts.filter((pr) => !isCandleProduct(pr));
    }
    if (hasKey("shipments")) {
      state.shipments = Array.isArray(bundle.shipments)
        ? bundle.shipments.map((sh) => ({
            ...sh,
            cod: formatCleanDzd(sh.cod_expected_dzd !== undefined ? sh.cod_expected_dzd : sh.cod),
            codMatchState: sh.cod_amount_match_state || sh.codMatchState || sh.cod_match_state || "pending",
            hasLiveCodMatch: Boolean(sh.cod_amount_match_state || sh.codMatchState || sh.cod_match_state),
            codVarianceDzd: Number(sh.cod_variance_dzd || sh.codVarianceDzd || 0),
          }))
        : [];
    }
    if (hasKey("molds_pieces") || isFullBundle) {
      state.moldsPieces = Array.isArray(bundle.molds_pieces)
        ? bundle.molds_pieces.map((mp, idx) => ({
            id: String(mp.id || `erp-mp-${idx}`),
            title: String(mp.title || mp.name || ""),
            titleFr: String(mp.titleFr || mp.title_fr || mp.title || mp.name || ""),
            sub: String(mp.sub || mp.subtitle || ""),
            img: resolveSafeMediaUrl(mp.img || mp.image_url || mp.thumbnail_url || ""),
          })).filter((mp) => mp.img)
        : [];
    }
    if (hasKey("can_purchasing")) {
      state.canPurchasing = Boolean(bundle.can_purchasing);
    }
    if (hasKey("purchases")) {
      state.purchases = Array.isArray(bundle.purchases) ? bundle.purchases : [];
    }
    if (hasKey("expense_categories")) {
      state.expenseCategories = state.canViewFinancial && Array.isArray(bundle.expense_categories)
        ? bundle.expense_categories.map((c) => ({ ...c, name: cleanWorkshopLabel(c.name) }))
        : [];
      if (!state.expCategoryId && state.expenseCategories[0]) {
        state.expCategoryId = String(state.expenseCategories[0].id);
        state.expSpreadMonths = String(state.expenseCategories[0].defaultSpreadMonths || "1");
      }
    }
    if (hasKey("custody_journals")) {
      state.custodyJournals = state.canViewFinancial && Array.isArray(bundle.custody_journals) ? bundle.custody_journals : [];
      if (!state.expJournalId && state.custodyJournals[0]) {
        state.expJournalId = String(state.custodyJournals[0].id);
      }
    }
    if (hasKey("expenses")) {
      state.expenses = state.canViewFinancial && Array.isArray(bundle.expenses) ? bundle.expenses : [];
    }
    if (hasKey("bons_livraison")) {
      state.bonsLivraison = Array.isArray(bundle.bons_livraison) ? bundle.bons_livraison : [];
    }
    if (hasKey("three_caisses")) {
      state.threeCaisses = state.canViewFinancial && bundle.three_caisses && typeof bundle.three_caisses === "object"
        ? bundle.three_caisses
        : null;
    }
    if (isFullBundle) {
      state.liveBundleSyncedAt = formatNowClock();
      state.liveBundleError = "";
    }
  }

  async function enrichMobileSpoolsAndShipments() {
    if (!state.erpConnected || !state.online) return;
    let changed = false;

    const needsSpoolEnrich = state.spools.some(
      (sp) => !sp.photoUrl || !sp.filamentBrand || sp.filamentBrand === "unknown" || sp.humidityPct === undefined || !sp.materialType
    );
    if (needsSpoolEnrich && state.spools.length) {
      const spRes = await callOdooKw(
        "alter3d.filament.spool",
        "search_read",
        [[["state", "=", "active"]]],
        {
          fields: ["id", "name", "material_type", "filament_brand", "remaining_grams", "color_hex", "relative_humidity_pct", "in_drybox", "needs_drying"],
          limit: 40,
        }
      );
      if (spRes.ok && Array.isArray(spRes.result) && spRes.result.length) {
        const byName = new Map(spRes.result.map((r) => [String(r.name || ""), r]));
        state.spools.forEach((sp) => {
          const hit = byName.get(String(sp.id || ""));
          if (hit) {
            if (hit.material_type) sp.materialType = String(hit.material_type);
            if (hit.filament_brand) sp.filamentBrand = String(hit.filament_brand);
            if (hit.remaining_grams !== undefined) sp.weightG = hit.remaining_grams;
            if (hit.relative_humidity_pct !== undefined) sp.humidityPct = Number(hit.relative_humidity_pct);
            if (hit.in_drybox !== undefined) sp.inDrybox = Boolean(hit.in_drybox);
            if (hit.needs_drying !== undefined) sp.needsDrying = Boolean(hit.needs_drying);
            if (Number(hit.id) > 0 && !sp.photoUrl) {
              sp.photoUrl = resolveSafeMediaUrl(`/web/image/alter3d.filament.spool/${Number(hit.id)}/image_128`);
            }
            changed = true;
          }
        });
      }
    }

    const isSameOriginErp = (() => {
      try {
        const parsed = new URL(state.erpUrl);
        return Boolean(window.location && window.location.origin === parsed.origin);
      } catch (_err) {
        return false;
      }
    })();

    if (!mobileSessionToken || isSameOriginErp) {
      const prdRes = await callOdooKw(
        "product.template",
        "search_read",
        [[["active", "=", true], ["sale_ok", "=", true]]],
        {
          fields: ["id", "name", "default_code", "alter3d_catalog_type", "list_price", "qty_available", "sale_delay", "type"],
          limit: 60,
        }
      );
      if (prdRes.ok && Array.isArray(prdRes.result)) {
        const mapped = prdRes.result.map((r) => ({
          id: `erp-prd-${r.id}`,
          sku: String(r.default_code || ""),
          nameEn: cleanWorkshopLabel(r.name || ""),
          nameFr: cleanWorkshopLabel(r.name || ""),
          catalogType: String(r.alter3d_catalog_type || "resale").toLowerCase(),
          priceDzd: Number(r.list_price || 0),
          qtyAvailable: r.type === "service" ? null : Number(r.qty_available || 0),
          leadDays: Math.max(0, Math.round(Number(r.sale_delay || 0))),
        }));
        state.products = isLaylCompany() ? mapped : mapped.filter((p) => !isCandleProduct(p));
        changed = true;
      }
    }

    const needsShipEnrich = state.shipments.some((sh) => !sh.hasLiveCodMatch);
    if (needsShipEnrich && state.shipments.length) {
      const shRes = await callOdooKw(
        "alter3d.shipment",
        "search_read",
        [[]],
        { fields: ["id", "name", "tracking_number", "cod_amount_match_state", "cod_variance_dzd", "cod_expected_dzd"], limit: 30 }
      );
      if (shRes.ok && Array.isArray(shRes.result) && shRes.result.length) {
        const byRef = new Map();
        shRes.result.forEach((r) => {
          if (r.tracking_number) byRef.set(String(r.tracking_number), r);
          if (r.name) byRef.set(String(r.name), r);
        });
        state.shipments.forEach((sh) => {
          const hit = byRef.get(String(sh.id || ""));
          if (hit) {
            if (hit.cod_amount_match_state) {
              sh.codMatchState = String(hit.cod_amount_match_state);
              sh.hasLiveCodMatch = true;
            }
            if (hit.cod_variance_dzd !== undefined) {
              sh.codVarianceDzd = Number(hit.cod_variance_dzd || 0);
            }
            if (hit.cod_expected_dzd !== undefined) {
              sh.cod = formatCleanDzd(hit.cod_expected_dzd);
            }
            changed = true;
          }
        });
      }
    }

    if (changed) render();
  }

  async function syncMobileBundleFromErp(silent = true, force = false) {
    const res = await callMobileBridge("bundle", {}, force);
    if (res.ok && res.data && res.data.bundle) {
      state.liveBundleError = "";
      applyMobileBundle(res.data.bundle);
      if (!silent) showToast(t("profileSyncedErp"));
      render();
      enrichMobileSpoolsAndShipments();
      return true;
    }
    if (
      res &&
      res.reason !== "standalone" &&
      res.reason !== "unauthenticated" &&
      res.reason !== "invalid_credentials"
    ) {
      state.liveBundleError = String(res.reason || res.error || "sync_failed");
      render();
    }
    return false;
  }

  async function syncMobilePrintersNow(printerId = 0) {
    if (state.printersSyncing) return false;
    if (!state.erpConnected) {
      showToast(t("syncNeedsErpLogin"));
      return false;
    }
    state.printersSyncing = true;
    render();
    try {
      const payload = printerId > 0 ? { printer_id: printerId } : {};
      const res = await callMobileBridge("sync_printers", payload, false);
      if (res && res.ok && res.data && res.data.bundle) {
        state.liveBundleError = "";
        applyMobileBundle(res.data.bundle);
        showToast(t("printersSyncedToast"));
        return true;
      }
      const errMsg = String((res && (res.error || (res.data && res.data.error))) || "").trim();
      showToast(errMsg && !["network", "offline", "standalone"].includes(errMsg) ? errMsg : t("syncFailedToast"));
      return false;
    } catch (_err) {
      showToast(t("syncFailedToast"));
      return false;
    } finally {
      state.printersSyncing = false;
      render();
    }
  }

  async function syncMobileWhatsappNow(sessionErpId = 0) {
    if (state.waSyncing) return false;
    if (!state.erpConnected) {
      showToast(t("syncNeedsErpLogin"));
      return false;
    }
    state.waSyncing = true;
    render();
    try {
      const payload = Number(sessionErpId) > 0 ? { session_id: Number(sessionErpId) } : {};
      const res = await callMobileBridge("sync_wa", payload, false);
      if (res && res.ok && res.data) {
        if (res.data.bundle) {
          state.liveBundleError = "";
          applyMobileBundle(res.data.bundle);
        }
        const waSync = res.data.wa_sync || {};
        const connLines = Number(waSync.connected_lines ?? 0);
        const liveLines = Number(waSync.synced_live_lines ?? 0);
        if (connLines > 0 || !liveLines) {
          showToast(t("waSyncedToast"));
        } else {
          showToast(t("waNoConnectedLineToast"));
        }
        return true;
      }
      const errMsg = String((res && (res.error || (res.data && res.data.error))) || "").trim();
      showToast(errMsg && !["network", "offline", "standalone"].includes(errMsg) ? errMsg : t("syncFailedToast"));
      return false;
    } catch (_err) {
      showToast(t("syncFailedToast"));
      return false;
    } finally {
      state.waSyncing = false;
      render();
    }
  }

  async function loginMobileErp(login, password) {
    const cleanLogin = String(login || "").trim();
    if (!cleanLogin || !password) {
      state.erpLoginError = t("loginMissingCreds");
      render();
      return false;
    }
    state.erpLoginBusy = true;
    state.erpLoginError = "";
    render();
    const res = await callMobileBridge("login", { login: cleanLogin, password }, true);
    state.erpLoginBusy = false;
    if (res.ok && res.data && res.data.bundle) {
      state.liveBundleError = "";
      applyMobileBundle(res.data.bundle);
      state.erpLoginPass = "";
      state.erpValidation = { ok: true, text: `${t("erpUrlValid")}${state.erpUrl}` };
      showToast(t("profileSyncedErp"));
      render();
      enrichMobileSpoolsAndShipments();
      return true;
    }
    state.erpLoginError = t("loginFailed");
    render();
    return false;
  }

  async function saveMobileLayoutToErp() {
    if (!state.erpConnected) return;
    const specs = state.welcomeWidgetId
      ? [
          {
            id: state.welcomeWidgetId,
            component_config: {
              ...(state.overviewPrefs.hero ? {
                title_scale: clampScale(state.overviewPrefs.hero.titleScale),
                value_scale: clampScale(state.overviewPrefs.hero.valScale),
                body_scale: clampScale(state.overviewPrefs.hero.bodyScale),
                media_scale: clampScale(state.overviewPrefs.hero.mediaScale),
              } : {}),
              orb_size_px: Math.max(56, Math.min(280, Number(state.orbSizePx) || 132)),
              orb_position: state.orbPos || "right",
              orb_colors: state.orbColors,
              mushaf_font_px: Math.max(16, Math.min(44, Number(state.mushafPx) || 20)),
              show_subtitle: Boolean(state.showHeroSubtitle),
            },
          },
        ]
      : [];
    await callMobileBridge(
      "save_layout",
      {
        widget_specs: specs,
        spiritual_display_mode: state.spiritualMode,
        spiritual_interval_min: state.spiritualTimerMin,
      },
      false
    );
  }

  // ---------------------------------------------------------------------------
  // Odoo JSON-RPC Sync Helper (Profile & WhatsApp Parameters)
  // ---------------------------------------------------------------------------
  async function callOdooKw(model, method, args = [], kwargs = {}, force = false) {
    const check = validateErpUrl(state.erpUrl);
    if (!check.ok || !state.online) {
      if (force) {
        state.connectionIssue = "offline";
        render();
      }
      return { ok: false, reason: "offline" };
    }
    if (!force && !state.erpConnected) {
      return { ok: false, reason: "standalone" };
    }
    const controller = typeof AbortController === "function" ? new AbortController() : null;
    const kwTimeoutMs = method === "rpc_sync_watchtower_printer" || method === "rpc_sync_all_company_sessions" ? 25000 : 12000;
    const timeoutId = controller ? window.setTimeout(() => controller.abort(), kwTimeoutMs) : 0;
    try {
      const resp = await fetch(`${check.normalized}/web/dataset/call_kw/${model}/${method}`, {
        method: "POST",
        credentials: "include",
        headers: { "Content-Type": "application/json" },
        signal: controller ? controller.signal : undefined,
        body: JSON.stringify({
          jsonrpc: "2.0",
          method: "call",
          params: { model, method, args, kwargs },
          id: Date.now(),
        }),
      });
      if (timeoutId) window.clearTimeout(timeoutId);
      if (resp.status === 401) {
        clearPrivateErpState("session_expired");
        render();
        return { ok: false, reason: "session_expired" };
      }
      if (!resp.ok) {
        if (force || (state.erpConnected && (resp.status >= 500 || resp.status === 408 || resp.status === 429))) {
          state.connectionIssue = "offline";
          render();
        }
        return { ok: false, reason: `http_${resp.status}`, error: `HTTP ${resp.status}` };
      }
      const data = await resp.json();
      if (data && data.error) {
        const errCode = Number(data.error.code);
        const srvMsg = String((data.error.data && data.error.data.message) || data.error.message || "").trim();
        const errText = `${data.error.message || ""} ${data.error.data?.name || ""} ${data.error.data?.message || ""}`;
        if (errCode === 100 || /SessionExpiredException|session expired/i.test(errText)) {
          clearPrivateErpState("session_expired");
          render();
          return { ok: false, reason: "session_expired", error: srvMsg || "Session expired" };
        }
        return { ok: false, reason: "rpc_error", error: srvMsg || "RPC error" };
      }
      state.connectionIssue = "";
      if (state.sessionStatus !== "ok") {
        state.sessionStatus = "ok";
      }
      enterConnectedErpMode();
      return { ok: true, result: data ? data.result : null };
    } catch (_err) {
      if (timeoutId) window.clearTimeout(timeoutId);
      if (force || state.erpConnected) {
        state.connectionIssue = "offline";
        render();
      }
      return { ok: false, reason: "network" };
    }
  }

  async function syncProfileFromErp(silent = true, force = false) {
    const okBundle = await syncMobileBundleFromErp(silent, force);
    if (okBundle) return true;
    const res = await callOdooKw("res.users", "alter3d_get_my_profile", [], {}, force);
    if (res.ok && res.result && typeof res.result === "object") {
      const displayName = res.result.display_name || res.result.name || "";
      if (displayName) {
        state.profile.name = String(displayName).trim();
        if (!state.profileModalOpen) {
          state.profileDraftName = state.profile.name;
        }
        saveKey(STORAGE_KEYS.profileName, state.profile.name);
      }
      const roleLabel = res.result.role_label || res.result.company_name || "";
      if (roleLabel) {
        state.profile.role = String(roleLabel).trim();
        saveKey(STORAGE_KEYS.profileRole, state.profile.role);
      }
      if (res.result.email) {
        state.profile.email = String(res.result.email).trim();
      }
      const imgB64 = res.result.image_data_url || res.result.image_128 || res.result.avatar_128 || "";
      if (typeof imgB64 === "string" && imgB64.length > 20) {
        const prefix = imgB64.startsWith("data:image/") ? "" : "data:image/png;base64,";
        state.profile.photoUrl = `${prefix}${imgB64}`;
        saveKey(STORAGE_KEYS.profilePhoto, state.profile.photoUrl);
      } else if (res.result.has_custom_image === false) {
        state.profile.photoUrl = "";
        saveKey(STORAGE_KEYS.profilePhoto, "");
      }
      if (!silent) {
        showToast(t("profileSyncedErp"));
      }
      render();
      return true;
    }
    return false;
  }

  async function pushProfileToErp(displayName, photoDataUrl) {
    const bridgePayload = { display_name: displayName };
    if (!photoDataUrl) {
      bridgePayload.image_base64 = false;
    } else if (typeof photoDataUrl === "string" && photoDataUrl.startsWith("data:image/") && photoDataUrl.includes(",")) {
      bridgePayload.image_base64 = photoDataUrl.split(",")[1] || false;
    }
    if (mobileSessionToken) {
      const bridgeRes = await callMobileBridge("update_profile", bridgePayload, false);
      if (bridgeRes.ok && bridgeRes.data && bridgeRes.data.profile) {
        const prof = bridgeRes.data.profile;
        if (prof.display_name) {
          state.profile.name = String(prof.display_name).trim();
          saveKey(STORAGE_KEYS.profileName, state.profile.name);
        }
        if (prof.image_data_url) {
          state.profile.photoUrl = String(prof.image_data_url);
          saveKey(STORAGE_KEYS.profilePhoto, state.profile.photoUrl);
        } else if (prof.has_custom_image === false) {
          state.profile.photoUrl = "";
          saveKey(STORAGE_KEYS.profilePhoto, "");
        }
        return true;
      }
      return false;
    }
    const res = await callOdooKw("res.users", "alter3d_update_my_profile", [], bridgePayload);
    if (res.ok && res.result && typeof res.result === "object") {
      if (res.result.display_name) {
        state.profile.name = String(res.result.display_name).trim();
        saveKey(STORAGE_KEYS.profileName, state.profile.name);
      }
      if (res.result.image_data_url) {
        state.profile.photoUrl = String(res.result.image_data_url);
        saveKey(STORAGE_KEYS.profilePhoto, state.profile.photoUrl);
      } else if (res.result.has_custom_image === false) {
        state.profile.photoUrl = "";
        saveKey(STORAGE_KEYS.profilePhoto, "");
      }
    }
    return Boolean(res.ok);
  }

  async function syncWaParametersFromErp(force = false) {
    const res = await callOdooKw("alter3d.whatsapp.session", "rpc_get_wa_parameters_state", [], {}, force);
    if (!res.ok || !res.result || !Array.isArray(res.result.lines)) {
      return null;
    }
    const lines = res.result.lines;
    lines.forEach((ln, idx) => {
      const labelLow = String(ln.label || ln.name || "").toLowerCase();
      const target =
        state.waSessions.find((s) => labelLow.includes(String(s.id).toLowerCase())) ||
        state.waSessions[idx];
      if (target && Number(ln.id) > 0) {
        target.erpId = Number(ln.id);
        const nextState = ln.state || ln.session_state;
        if (nextState) target.state = String(nextState);
        if (ln.transport_mode) target.transportMode = String(ln.transport_mode);
        if (ln.push_name) target.pushName = String(ln.push_name);
        if (ln.phone_display) target.phone = String(ln.phone_display);
      }
    });
    const primary = lines.find((ln) => Number(ln.id) > 0 && (ln.state || ln.session_state) === "connected") || lines.find((ln) => Number(ln.id) > 0);
    if (primary) {
      state.waSettings.readReceipts = Boolean(primary.read_receipts);
      state.waSettings.alwaysOnline = Boolean(primary.always_online);
      state.waSettings.rejectCalls = Boolean(primary.reject_calls);
      saveKey(STORAGE_KEYS.waSettings, JSON.stringify(state.waSettings));
    }
    render();
    return res.result;
  }

  async function syncClientLaunchTicketFromErp(client) {
    if (!client || !client.partnerId || !state.erpConnected) {
      return;
    }
    const res = await callOdooKw("res.partner", "alter3d_get_launch_ticket_summary", [client.partnerId], {});
    if (!res.ok || !res.result || typeof res.result !== "object") {
      return;
    }
    const data = res.result;
    if (Object.keys(data).length === 0 || data.has_ticket === false) {
      client.launchTicket = null;
    } else if (data.has_ticket && data.code) {
      client.launchTicket = {
        has_ticket: true,
        code: String(data.code),
        percent: Number(data.percent) || 0,
        issued_at: data.issued_at ? String(data.issued_at) : "",
        expiry_label: data.expiry_label ? String(data.expiry_label) : String(data.expires_at || ""),
        expiry_label_en: data.expiry_label ? String(data.expiry_label) : String(data.expires_at || ""),
        status: String(data.status || "inactive"),
      };
    }
    if (state.activeClientId === client.id) {
      render();
    }
  }

  // ---------------------------------------------------------------------------
  // State Persistence & Initialization
  // ---------------------------------------------------------------------------
  function readSaved(key, fallback) {
    try {
      const v = window.localStorage.getItem(key);
      return v !== null && v !== "" ? v : fallback;
    } catch (_err) {
      return fallback;
    }
  }

  function saveKey(key, val) {
    try {
      if (val === "" || val === null || val === undefined) {
        window.localStorage.removeItem(key);
      } else {
        window.localStorage.setItem(key, String(val));
      }
    } catch (_err) {}
  }

  function readInitialMode() {
    try {
      const params = new URLSearchParams(window.location.search);
      const qp = params.get("mode");
      if (qp === "dark" || qp === "light" || qp === "mix") {
        saveKey(STORAGE_KEYS.mode, qp);
        return qp;
      }
    } catch (_err) {}
    const saved = readSaved(STORAGE_KEYS.mode, "dark");
    return saved === "light" || saved === "mix" ? saved : "dark";
  }

  function readInitialLang() {
    try {
      const params = new URLSearchParams(window.location.search);
      const qp = params.get("lang");
      if (qp === "fr" || qp === "en") {
        saveKey(STORAGE_KEYS.lang, qp);
        return qp;
      }
    } catch (_err) {}
    return readSaved(STORAGE_KEYS.lang, "en") === "fr" ? "fr" : "en";
  }

  function readWaSettings() {
    const defaults = {
      readReceipts: true,
      alwaysOnline: true,
      rejectCalls: false,
      notifSound: true,
    };
    try {
      const raw = window.localStorage.getItem(STORAGE_KEYS.waSettings);
      if (raw) {
        const parsed = JSON.parse(raw);
        if (parsed && typeof parsed === "object") {
          return { ...defaults, ...parsed };
        }
      }
    } catch (_err) {}
    return defaults;
  }

  function getInitials(name) {
    const clean = String(name || "")
      .replace(/[^\p{L}\p{N}\s]/gu, " ")
      .trim();
    const parts = clean ? clean.split(/\s+/).filter(Boolean) : [];
    if (parts.length >= 2) {
      const a = Array.from(parts[0])[0] || "";
      const b = Array.from(parts[1])[0] || "";
      return `${a}${b}`.toUpperCase() || "A3";
    }
    if (parts.length === 1) {
      return Array.from(parts[0]).slice(0, 2).join("").toUpperCase() || "A3";
    }
    return "A3";
  }

  function readJsonSaved(key, fallback) {
    try {
      const raw = window.localStorage.getItem(key);
      if (!raw) return fallback;
      const parsed = JSON.parse(raw);
      return parsed !== null && typeof parsed === "object" ? parsed : fallback;
    } catch (_err) {
      return fallback;
    }
  }

  function resolveInitialErpUrl() {
    const defUrl = getDefaultErpUrl();
    const saved = readSaved(STORAGE_KEYS.erpUrl, "");
    if (!saved || (saved === "https://erp.alter3d.local" && defUrl !== "https://erp.alter3d.local")) {
      return defUrl;
    }
    return saved;
  }

  function clampScale(val, minV = 0.7, maxV = 1.8) {
    const num = Number(val);
    if (!Number.isFinite(num)) return 1.0;
    return Math.round(Math.max(minV, Math.min(maxV, num)) * 100) / 100;
  }

  function getCardPrefs(key) {
    const defaults = { colSpan: key === "hero" || key === "production" ? 2 : 2, heightPx: 0, titleScale: 1, valScale: 1, bodyScale: 1, mediaScale: 1 };
    const saved = (state.overviewPrefs && state.overviewPrefs[key]) || {};
    return { ...defaults, ...saved };
  }

  const savedSpiritualMode = readSaved(STORAGE_KEYS.spiritualMode, "full_ayah");
  const savedSpiritualTimer = Number(readSaved(STORAGE_KEYS.spiritualTimer, "5")) || 5;
  const savedOrbColors = readJsonSaved(STORAGE_KEYS.orbColors, DEFAULT_ORB_COLORS);
  const savedOrder = readJsonSaved(STORAGE_KEYS.overviewOrder, DEFAULT_OVERVIEW_ORDER);
  const initialErpConnected = readSaved(STORAGE_KEYS.erpConnected, "0") === "1";

  const state = {
    mode: readInitialMode(), // "dark" | "light" | "mix"
    lang: readInitialLang(), // "en" | "fr"
    route: "overview",
    railOpen: false,
    railExpandedGroups: { workshop: true, discuss: false, clients: false, sales: false, purchases: false, expenses: false, stock: false, shipping: false, parametres: false },
    online: typeof navigator !== "undefined" ? navigator.onLine !== false : true,
    companyName: "Alter 3D Print",

    // Real User Profile (synced with alter3d_get_my_profile / alter3d_update_my_profile)
    profile: {
      name: readSaved(STORAGE_KEYS.profileName, "Amine"),
      role: readSaved(STORAGE_KEYS.profileRole, "Owner · Alter 3D Print"),
      email: "",
      photoUrl: readSaved(STORAGE_KEYS.profilePhoto, ""),
    },
    sessionStatus: "ok", // "ok" | "session_expired" | "logged_out"
    connectionIssue: "", // "" | "offline"
    retryingConnection: false,
    profileModalOpen: false,
    profileDraftName: "",
    profileError: "",

    // Notifications
    notifModalOpen: false,
    notifications: initialErpConnected ? [] : INITIAL_NOTIFICATIONS.map((n) => ({ ...n })),

    // Customize Sheet (Hero Orb, Mushaf, Card Order, Per-Card Element Sizers)
    customizeModalOpen: false,
    spiritualMode: ["full_ayah", "full_dhikr", "random_single"].includes(savedSpiritualMode) ? savedSpiritualMode : "full_ayah",
    spiritualTimerMin: [1, 5, 10, 15, 30].includes(savedSpiritualTimer) ? savedSpiritualTimer : 5,
    ayahIdx: 0,
    dhikrIdx: 0,
    randomIsDhikr: false,
    showSocialOnHold: false,
    showHeroSubtitle: false,
    orbSizePx: Math.max(64, Math.min(240, Number(readSaved(STORAGE_KEYS.orbSizePx, "132")) || 132)),
    orbPos: ["right", "left", "center"].includes(readSaved(STORAGE_KEYS.orbPos, "right")) ? readSaved(STORAGE_KEYS.orbPos, "right") : "right",
    orbColors: Array.isArray(savedOrbColors) && savedOrbColors.length >= 4 ? savedOrbColors.slice(0, 4) : [...DEFAULT_ORB_COLORS],
    mushafPx: Math.max(15, Math.min(34, Number(readSaved(STORAGE_KEYS.mushafPx, "20")) || 20)),
    overviewOrder: Array.isArray(savedOrder) && savedOrder.length === 3 ? savedOrder : [...DEFAULT_OVERVIEW_ORDER],
    overviewPrefs: readJsonSaved(STORAGE_KEYS.overviewPrefs, {}),
    welcomeWidgetId: 0,

    // Overview KPI & Production (hydrated live from Odoo when connected)
    prodPeriod: 30,
    liveProdByPeriod: null,
    liveKpis: null,

    // Printers & Wake Slider
    printers: initialErpConnected ? [] : PRINTERS.map((p) => ({ ...p, ams: p.ams.map((a) => ({ ...a })) })),
    printersSyncing: false,
    queue: initialErpConnected ? [] : INITIAL_QUEUE.map((q) => ({ ...q })),
    qcModalJobId: null,
    qcDim: false,
    qcSurf: false,

    // WhatsApp & Settings
    waSessions: initialErpConnected ? [] : INITIAL_WA_SESSIONS.map((s) => ({ ...s })),
    waSettings: readWaSettings(),
    waSettingsOpen: false,
    waQrSessionId: null,
    waLineFilter: "all",
    waReadFilter: "all",
    waMobilePane: "list",
    waSearch: "",
    waActiveThreadId: initialErpConnected ? "" : INITIAL_WA_THREADS[0].id,
    waThreads: initialErpConnected ? [] : INITIAL_WA_THREADS.map((t) => ({ ...t, messages: t.messages.map((m) => ({ ...m })) })),
    waContacts: [],
    waLinkingLidMsgId: 0,
    waDraft: "",
    waSelectedQuote: initialErpConnected ? "" : INITIAL_WA_THREADS[0].quotes[0],
    waMediaLightbox: null,
    waMediaSending: false,
    waSyncing: false,

    // Team Voice & Memos
    voiceRecording: false,
    voiceElapsed: 0,
    voiceRecipient: "general",
    liveTeamRecipients: [],
    memoDraft: "",
    memoSending: false,
    memos: initialErpConnected
      ? []
      : [
          {
            id: "m-1",
            toEn: "All Team (#general)",
            toFr: "Équipe (#general)",
            textEn: "P1S running PA-CF gears — check drybox RH < 20%.",
            textFr: "P1S sur engrenages PA-CF — vérifier sécheur RH < 20%.",
            time: "09:15",
          },
        ],

    // Workshop: Products, Clients (Launch Tickets), Molds & Pieces, Sales & Stock, Yalidine 58
    workshopTab: "all",
    wilayaFilter: "all",
    productCategoryFilter: "all",
    productSearch: "",
    selectedProductId: "",
    spoolMaterialFilter: "all",
    spoolDryOnly: false,
    spoolSearch: "",
    selectedSpoolId: "",
    clients: initialErpConnected ? [] : CLIENTS.map((c) => ({ ...c, launchTicket: c.launchTicket ? { ...c.launchTicket } : null })),
    moldsPieces: initialErpConnected ? [] : MOLDS_PIECES.map((mp) => ({ ...mp })),
    products: initialErpConnected ? [] : PRODUCTS_CATALOG_DEMO.map((pr) => ({ ...pr })),
    quotes: initialErpConnected ? [] : SALES_QUOTES.map((q) => ({ ...q })),
    spools: initialErpConnected ? [] : OPEN_SPOOLS.map((s) => ({ ...s })),
    shipments: initialErpConnected ? [] : SHIPMENTS.map((sh) => ({ ...sh })),
    canViewFinancial: false,
    canViewWhatsapp: false,
    canPurchasing: false,
    waCanApproveOutbound: false,
    waPendingApprovals: [],
    waLeadFunnel: null,
    waApprovingId: 0,
    purchases: [],
    expenses: [],
    expenseCategories: [],
    custodyJournals: [],
    bonsLivraison: [],
    threeCaisses: null,
    expCategoryId: "",
    expJournalId: "",
    expAmount: "",
    expSpreadMonths: "1",
    expDesc: "",
    expReceiptB64: "",
    expReceiptName: "",
    expSaving: false,
    blBusyId: 0,
    activeClientId: null,
    tiltedModalPiece: null,

    // Navigation History & Dirty Draft Guard
    navHistory: [],
    dirtyLeavePrompt: null,
    formInvalidFields: {},

    // Connect ERP
    erpUrl: resolveInitialErpUrl(),
    erpUrlDraft: resolveInitialErpUrl(),
    erpConnected: initialErpConnected,
    erpValidation: null,
    erpLoginUser: "",
    erpLoginPass: "",
    erpLoginBusy: false,
    erpLoginError: "",
    liveBundleSyncedAt: "",
    liveBundleError: "",
    pushNotice: "",
    toast: "",
  };

  let orbRaf = 0;
  let orbState = { mouse: [0.5, 0.5], pulse: 0, start: performance.now() };
  let wakeRafs = [];
  let clockElRef = null;
  let spiritualTimerHandle = 0;
  let voiceInterval = 0;
  let toastTimer = 0;
  let sparkCanvas = null;
  let sparks = [];
  let sparkRaf = 0;
  let lastOverlayOpenerTestId = "";

  function restoreFocusToOpener() {
    const tid = lastOverlayOpenerTestId;
    lastOverlayOpenerTestId = "";
    if (!tid) return;
    window.requestAnimationFrame(() => {
      const target = document.querySelector(`[data-testid="${tid}"]`);
      if (target && typeof target.focus === "function") {
        target.focus({ preventScroll: true });
      }
    });
  }

  function focusFieldByTestId(testId) {
    if (!testId) return;
    window.requestAnimationFrame(() => {
      const target = document.querySelector(`[data-testid="${testId}"]`);
      if (target && typeof target.focus === "function") {
        target.focus({ preventScroll: false });
        if (typeof target.scrollIntoView === "function") {
          target.scrollIntoView({ behavior: "smooth", block: "center" });
        }
      }
    });
  }

  function pushNavSnapshot() {
    const snap = {
      route: state.route,
      workshopTab: state.workshopTab,
      waMobilePane: state.waMobilePane,
      waActiveThreadId: state.waActiveThreadId,
    };
    const prev = state.navHistory[state.navHistory.length - 1];
    if (
      prev &&
      prev.route === snap.route &&
      prev.workshopTab === snap.workshopTab &&
      prev.waMobilePane === snap.waMobilePane &&
      prev.waActiveThreadId === snap.waActiveThreadId
    ) {
      return;
    }
    state.navHistory.push(snap);
    if (state.navHistory.length > 30) {
      state.navHistory.shift();
    }
  }

  function getActiveDirtyContext() {
    if (state.profileModalOpen) {
      if ((state.profileDraftName || "").trim() !== (state.profile.name || "").trim()) {
        return { kind: "profile" };
      }
      return null;
    }
    if (state.qcModalJobId) {
      const job = state.queue.find((q) => q.id === state.qcModalJobId);
      if (job && !job.qcDone && (state.qcDim || state.qcSurf)) {
        return { kind: "qc", jobId: job.id };
      }
      return null;
    }
    if (state.route === "connect") {
      const urlChanged = (state.erpUrlDraft || "").trim() !== (state.erpUrl || "").trim();
      const loginEdited = (state.erpLoginUser || "").trim().length > 0 || (state.erpLoginPass || "").length > 0;
      if (urlChanged || loginEdited) {
        return { kind: "connect", urlChanged, loginEdited };
      }
      return null;
    }
    if (state.route === "whatsapp") {
      const hasWaDraft = (state.waDraft || "").trim().length > 0;
      const hasMemoDraft = !state.memoSending && (state.memoDraft || "").trim().length > 0;
      if (hasWaDraft || hasMemoDraft) {
        return { kind: "whatsapp", hasWaDraft, hasMemoDraft };
      }
      return null;
    }
    return null;
  }

  function discardDirtyContext(ctx) {
    state.formInvalidFields = {};
    if (!ctx) return;
    if (ctx.kind === "profile") {
      state.profileDraftName = state.profile.name || "";
      state.profileError = "";
    } else if (ctx.kind === "qc") {
      state.qcDim = false;
      state.qcSurf = false;
    } else if (ctx.kind === "connect") {
      state.erpUrlDraft = state.erpUrl;
      state.erpLoginUser = "";
      state.erpLoginPass = "";
      state.erpLoginError = "";
    } else if (ctx.kind === "whatsapp") {
      state.waDraft = "";
      state.memoDraft = "";
    }
  }

  async function submitWaReplyText(thread, text) {
    const clean = String(text || "").trim();
    if (!thread || !clean) return false;
    thread.messages.push({ dir: "out", body: clean, time: formatNowClock().slice(0, 5) });
    thread.time = formatNowClock().slice(0, 5);
    state.waDraft = "";
    if (state.erpConnected) {
      const sessErpId = Number(thread.sessionErpId || (state.waSessions.find((s) => s.id === thread.sessionId) || {}).erpId || 0);
      await callMobileBridge("send_wa", {
        thread_key: thread.partnerId ? String(thread.partnerId) : thread.id,
        text: clean,
        template_family: "order_ready",
        session_id: sessErpId || false,
      });
    }
    showToast(t("toastWaSent"));
    return true;
  }

  async function acceptQcJob(job) {
    if (!job) return false;
    job.qcDone = true;
    const erpJobId = Number(job.erpId || 0);
    state.qcModalJobId = null;
    state.formInvalidFields = {};
    showToast(t("toastQcOk"));
    render();
    if (erpJobId && state.erpConnected) {
      const res = await callMobileBridge("accept_qc", {
        job_id: erpJobId,
        dimensional_ok: true,
        surface_ok: true,
      });
      if (res.ok && res.data && res.data.workspace) {
        applyMobileBundle({ workspace: res.data.workspace });
        render();
      }
    }
    return true;
  }

  async function submitTeamMemo(rawText, durationSec = 0) {
    if (state.memoSending) return false;
    const txt = String(rawText || "").trim();
    if (!txt) return false;
    const recipients = getActiveTeamRecipients();
    const targetObj = recipients.find((r) => r.key === state.voiceRecipient) || recipients[0];
    const recipKey = targetObj ? targetObj.key : "general";
    const toLbl = getRecipientLabel(targetObj);
    const nowHm = formatNowClock().slice(0, 5);
    const idPrefix = durationSec > 0 ? "v" : "m";
    state.memoSending = true;
    try {
      if (recipKey === "assistant") {
        if (state.erpConnected) {
          render();
          let res = null;
          let aiReply = "";
          let proposalId = 0;
          try {
            res = await callMobileBridge("ask_ai", { prompt: txt });
            const aiRes = (res && res.data && res.data.ai_result) || (res && res.ai_result);
            if (res && res.ok && aiRes && aiRes.reply) {
              aiReply = String(aiRes.reply);
              proposalId = Number(aiRes.proposal_id || 0);
            }
          } catch (_err) {
            aiReply = "";
          }
          if (!aiReply) {
            const errMsg = String(
              (res && res.error)
              || (res && res.data && res.data.error)
              || (state.lang === "fr" ? "Assistant ERP indisponible." : "ERP Assistant unavailable.")
            );
            showToast(errMsg);
            return false;
          }
          state.memos.unshift({
            id: `${idPrefix}-${Date.now()}`,
            to: toLbl,
            text: txt,
            time: nowHm,
          });
          if (durationSec === 0) state.memoDraft = "";
          state.memos.unshift({
            id: `ai-${Date.now()}`,
            to: state.lang === "fr" ? "Réponse Assistant" : "Assistant Reply",
            text: aiReply,
            time: formatNowClock().slice(0, 5),
            isAssistantReply: true,
            proposalId: proposalId > 0 ? proposalId : 0,
            proposalState: proposalId > 0 ? "pending" : "",
          });
          showToast(state.lang === "fr" ? "Réponse de l’Assistant reçue" : "Assistant reply received");
          return true;
        }
        state.memos.unshift({
          id: `${idPrefix}-${Date.now()}`,
          to: toLbl,
          text: txt,
          time: nowHm,
        });
        if (durationSec === 0) state.memoDraft = "";
        state.memos.unshift({
          id: `ai-${Date.now()}`,
          to: state.lang === "fr" ? "Réponse Assistant" : "Assistant Reply",
          text: state.lang === "fr"
            ? "Assistant ERP prêt (mode hors-ligne) : connectez votre session Odoo dans Réglages pour interroger les données en direct."
            : "ERP Assistant ready (offline mode): sign in to your Odoo session in Settings to query live records.",
          time: formatNowClock().slice(0, 5),
          isAssistantReply: true,
          proposalId: 0,
          proposalState: "",
        });
        showToast(state.lang === "fr" ? "Réponse de l’Assistant reçue" : "Assistant reply received");
        return true;
      }

      if (state.erpConnected) {
        render();
        let res = null;
        try {
          res = await callMobileBridge("send_memo", {
            recipient_key: recipKey,
            text: txt,
            duration_sec: Math.max(0, Number(durationSec || 0)),
          });
        } catch (_err) {
          res = null;
        }
        const memoRes = (res && res.data && res.data.memo_result) || {};
        if (res && res.ok && memoRes.ok !== false) {
          const deliveredTo = String(memoRes.delivered_to || toLbl);
          state.memos.unshift({
            id: `${idPrefix}-${Date.now()}`,
            to: deliveredTo,
            text: txt,
            time: nowHm,
          });
          if (durationSec === 0) state.memoDraft = "";
          showToast(`${t("toastMemoSent")}${deliveredTo}`);
          return true;
        }
        const errMsg = String(
          (res && res.error)
          || (res && res.data && res.data.error)
          || (state.lang === "fr" ? "Échec d’envoi du mémo." : "Failed to send memo.")
        );
        showToast(errMsg);
        return false;
      }

      state.memos.unshift({
        id: `${idPrefix}-${Date.now()}`,
        to: toLbl,
        text: txt,
        time: nowHm,
      });
      if (durationSec === 0) state.memoDraft = "";
      showToast(`${t("toastMemoSent")}${toLbl}`);
      return true;
    } finally {
      state.memoSending = false;
      render();
    }
  }

  async function attemptSaveDirtyContext(ctx) {
    if (!ctx) return true;
    state.formInvalidFields = {};

    if (ctx.kind === "profile") {
      const cleanName = (state.profileDraftName || "").trim();
      if (!cleanName) {
        state.formInvalidFields = { profileName: t("profileNameRequired") };
        state.profileError = t("profileNameRequired");
        render();
        showToast(t("requiredFieldsError"));
        focusFieldByTestId("profile-name-input");
        return false;
      }
      state.profile.name = cleanName;
      state.profileError = "";
      saveKey(STORAGE_KEYS.profileName, cleanName);
      const synced = await pushProfileToErp(state.profile.name, state.profile.photoUrl);
      showToast(synced ? t("profileSyncedErp") : t("profileSavedLocal"));
      return true;
    }

    if (ctx.kind === "qc") {
      if (!(state.qcDim && state.qcSurf)) {
        state.formInvalidFields = {
          qcDim: !state.qcDim ? t("qcChecksRequired") : "",
          qcSurf: !state.qcSurf ? t("qcChecksRequired") : "",
        };
        render();
        showToast(t("requiredFieldsError"));
        focusFieldByTestId(!state.qcDim ? "qc-dim-checkbox" : "qc-surf-checkbox");
        return false;
      }
      const job = state.queue.find((q) => q.id === ctx.jobId);
      await acceptQcJob(job);
      return true;
    }

    if (ctx.kind === "connect") {
      const invalid = {};
      let firstInvalidTestId = "";
      if (ctx.urlChanged) {
        const res = validateErpUrl(state.erpUrlDraft);
        if (!res.ok) {
          invalid.erpUrl = t("erpUrlBlocked");
          state.erpValidation = { ok: false, text: t("erpUrlBlocked") };
          if (!firstInvalidTestId) firstInvalidTestId = "erp-url-input";
        }
      }
      if (ctx.loginEdited) {
        if (!(state.erpLoginUser || "").trim()) {
          invalid.erpLoginUser = t("loginUserRequired");
          if (!firstInvalidTestId) firstInvalidTestId = "erp-login-user-input";
        }
        if (!(state.erpLoginPass || "")) {
          invalid.erpLoginPass = t("loginPassRequired");
          if (!firstInvalidTestId) firstInvalidTestId = "erp-login-pass-input";
        }
      }
      if (Object.keys(invalid).length) {
        state.formInvalidFields = invalid;
        render();
        showToast(t("requiredFieldsError"));
        focusFieldByTestId(firstInvalidTestId);
        return false;
      }
      if (ctx.urlChanged) {
        const res = validateErpUrl(state.erpUrlDraft);
        state.erpUrl = res.normalized;
        state.erpUrlDraft = res.normalized;
        enterConnectedErpMode();
        saveKey(STORAGE_KEYS.erpUrl, res.normalized);
        state.erpValidation = { ok: true, text: `${t("erpUrlValid")}${res.normalized}` };
        if (!ctx.loginEdited) {
          syncProfileFromErp(true, true);
        }
      }
      if (ctx.loginEdited) {
        const ok = await loginMobileErp(state.erpLoginUser, state.erpLoginPass);
        if (!ok) {
          state.formInvalidFields = { erpLoginPass: state.erpLoginError || t("loginFailed") };
          render();
          focusFieldByTestId("erp-login-pass-input");
          return false;
        }
      }
      return true;
    }

    if (ctx.kind === "whatsapp") {
      if (ctx.hasWaDraft) {
        const activeTh = state.waThreads.find((th) => th.id === state.waActiveThreadId) || state.waThreads[0];
        if (activeTh) {
          await submitWaReplyText(activeTh, state.waDraft);
        }
      }
      if (ctx.hasMemoDraft) {
        const sentOk = await submitTeamMemo(state.memoDraft, 0);
        if (!sentOk) {
          return false;
        }
      }
      return true;
    }

    return true;
  }

  function requestGuardedAction(onProceed) {
    const dirtyCtx = getActiveDirtyContext();
    if (dirtyCtx) {
      state.dirtyLeavePrompt = { ctx: dirtyCtx, onProceed, busy: false };
      render();
      return false;
    }
    onProceed();
    return true;
  }

  function hasAnyOverlayOpen() {
    return Boolean(
      state.dirtyLeavePrompt ||
      state.waMediaLightbox ||
      state.tiltedModalPiece ||
      state.waQrSessionId ||
      state.qcModalJobId ||
      state.activeClientId ||
      state.waSettingsOpen ||
      state.profileModalOpen ||
      state.notifModalOpen ||
      state.customizeModalOpen ||
      state.railOpen
    );
  }

  function canGoBack() {
    if (hasAnyOverlayOpen()) return true;
    if (state.route === "whatsapp" && state.waMobilePane === "chat") return true;
    if (state.route === "workshop" && state.workshopTab !== "all") return true;
    if (state.navHistory.length > 0) return true;
    return state.route !== "overview";
  }

  function performGoBack() {
    if (state.dirtyLeavePrompt) {
      state.dirtyLeavePrompt = null;
      render();
      return;
    }
    if (hasAnyOverlayOpen()) {
      closeTopOverlay();
      return;
    }
    requestGuardedAction(() => {
      state.formInvalidFields = {};
      if (state.route === "whatsapp" && state.waMobilePane === "chat") {
        state.waMobilePane = "list";
        render();
        return;
      }
      if (state.navHistory.length > 0) {
        const prev = state.navHistory.pop();
        state.route = prev.route || "overview";
        state.workshopTab = prev.workshopTab || "all";
        state.waMobilePane = prev.waMobilePane || "list";
        if (prev.waActiveThreadId) state.waActiveThreadId = prev.waActiveThreadId;
        window.scrollTo({ top: 0, behavior: "auto" });
        render();
        return;
      }
      if (state.route === "workshop" && state.workshopTab !== "all") {
        state.workshopTab = "all";
        render();
        return;
      }
      if (state.route !== "overview") {
        state.route = "overview";
        window.scrollTo({ top: 0, behavior: "auto" });
        render();
      }
    });
  }

  function closeTopOverlay() {
    if (state.dirtyLeavePrompt) {
      state.dirtyLeavePrompt = null;
      render();
      return true;
    }
    if (state.waMediaLightbox) {
      state.waMediaLightbox = null;
      render();
      restoreFocusToOpener();
      return true;
    }
    if (state.tiltedModalPiece) {
      state.tiltedModalPiece = null;
      render();
      restoreFocusToOpener();
      return true;
    }
    if (state.waQrSessionId) {
      state.waQrSessionId = null;
      render();
      restoreFocusToOpener();
      return true;
    }
    if (state.qcModalJobId) {
      requestGuardedAction(() => {
        state.qcModalJobId = null;
        state.formInvalidFields = {};
        render();
        restoreFocusToOpener();
      });
      return true;
    }
    if (state.activeClientId) {
      state.activeClientId = null;
      render();
      restoreFocusToOpener();
      return true;
    }
    if (state.waSettingsOpen) {
      state.waSettingsOpen = false;
      render();
      restoreFocusToOpener();
      return true;
    }
    if (state.profileModalOpen) {
      requestGuardedAction(() => {
        state.profileModalOpen = false;
        state.formInvalidFields = {};
        state.profileError = "";
        render();
        restoreFocusToOpener();
      });
      return true;
    }
    if (state.notifModalOpen) {
      state.notifModalOpen = false;
      render();
      restoreFocusToOpener();
      return true;
    }
    if (state.customizeModalOpen) {
      state.customizeModalOpen = false;
      saveMobileLayoutToErp();
      render();
      restoreFocusToOpener();
      return true;
    }
    if (state.railOpen) {
      state.railOpen = false;
      render();
      restoreFocusToOpener();
      return true;
    }
    return false;
  }

  function t(key) {
    return (I18N[state.lang] && I18N[state.lang][key]) || I18N.en[key] || key;
  }

  function emptyErpListText(connectedKey, fallbackKey) {
    if (!state.online || Boolean(state.connectionIssue)) {
      return t("erpUnreachableDataState");
    }
    if (Boolean(state.liveBundleError) && !state.liveBundleSyncedAt) {
      return t("erpSyncErrorDataState");
    }
    if (state.erpConnected && state.sessionStatus === "ok") {
      return state.liveBundleSyncedAt ? t(connectedKey) : t("erpSyncingDataState");
    }
    if (!state.erpConnected && state.sessionStatus === "ok" && fallbackKey) {
      return t(fallbackKey);
    }
    return t("erpDisconnectedDataState");
  }

  function showToast(msg) {
    state.toast = msg;
    if (toastTimer) window.clearTimeout(toastTimer);
    renderToastOnly();
    toastTimer = window.setTimeout(() => {
      state.toast = "";
      renderToastOnly();
    }, 2800);
  }

  function switchRoute(nextRoute, options = {}) {
    const execute = () => {
      if (!options.skipHistory && (state.route !== nextRoute || (options.workshopTab && state.workshopTab !== options.workshopTab))) {
        pushNavSnapshot();
      }
      state.route = nextRoute;
      if (options.workshopTab) {
        state.workshopTab = options.workshopTab;
      }
      if (nextRoute === "connect") {
        state.erpUrlDraft = state.erpUrl;
      }
      if (nextRoute === "whatsapp" && options.waPane) {
        state.waMobilePane = options.waPane;
      }
      state.formInvalidFields = {};
      state.toast = "";
      state.railOpen = false;
      window.scrollTo({ top: 0, behavior: "auto" });
      render();
    };
    if (options.skipGuard) {
      execute();
      return;
    }
    requestGuardedAction(execute);
  }

  function applyThemeAttrs() {
    const shell = state.mode === "light" ? "light" : "dark";
    const surface = state.mode === "dark" ? "dark" : "light";
    document.documentElement.setAttribute("lang", state.lang);
    document.documentElement.setAttribute("data-mode", state.mode);
    document.documentElement.setAttribute("data-shell", shell);
    document.documentElement.setAttribute("data-surface", surface);
    const metaTheme = document.querySelector('meta[name="theme-color"]');
    if (metaTheme) {
      metaTheme.setAttribute("content", shell === "dark" ? "#120F17" : "#FFFFFF");
    }
    const root = document.getElementById("app-root");
    if (root) {
      root.setAttribute("data-mode", state.mode);
      root.setAttribute("data-shell", shell);
      root.setAttribute("data-surface", surface);
    }
  }

  function cycleThemeMode() {
    const order = ["dark", "light", "mix"];
    const nextIdx = (order.indexOf(state.mode) + 1) % order.length;
    state.mode = order[nextIdx];
    saveKey(STORAGE_KEYS.mode, state.mode);
    render();
  }

  // ---------------------------------------------------------------------------
  // Spiritual Rotation Timer (Configured in Customize Sheet ONLY)
  // ---------------------------------------------------------------------------
  function advanceSpiritualItem() {
    if (state.spiritualMode === "full_ayah") {
      state.ayahIdx = (state.ayahIdx + 1) % QURAN_AYAT.length;
    } else if (state.spiritualMode === "full_dhikr") {
      state.dhikrIdx = (state.dhikrIdx + 1) % ADHKAR_LIST.length;
    } else {
      state.randomIsDhikr = !state.randomIsDhikr;
      if (state.randomIsDhikr) {
        state.dhikrIdx = (state.dhikrIdx + 1) % ADHKAR_LIST.length;
      } else {
        state.ayahIdx = (state.ayahIdx + 1) % QURAN_AYAT.length;
      }
    }
  }

  function restartSpiritualTimer() {
    if (spiritualTimerHandle) {
      window.clearInterval(spiritualTimerHandle);
      spiritualTimerHandle = 0;
    }
    const ms = Math.max(1, state.spiritualTimerMin) * 60 * 1000;
    spiritualTimerHandle = window.setInterval(() => {
      advanceSpiritualItem();
      if (state.route === "overview") {
        render();
      }
    }, ms);
  }

  // ---------------------------------------------------------------------------
  // ClickSpark Canvas Burst
  // ---------------------------------------------------------------------------
  function triggerClickSpark(x, y) {
    if (window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches) {
      return;
    }
    if (!sparkCanvas) {
      sparkCanvas = document.createElement("canvas");
      sparkCanvas.className = "click-spark-layer";
      document.body.appendChild(sparkCanvas);
    }
    sparkCanvas.width = window.innerWidth;
    sparkCanvas.height = window.innerHeight;
    const now = performance.now();
    for (let i = 0; i < 8; i++) {
      const ang = (Math.PI * 2 * i) / 8;
      sparks.push({ x, y, ang, start: now });
    }
    if (!sparkRaf) {
      const tick = (ts) => {
        const ctx = sparkCanvas.getContext("2d");
        ctx.clearRect(0, 0, sparkCanvas.width, sparkCanvas.height);
        sparks = sparks.filter((sp) => ts - sp.start < 360);
        for (const sp of sparks) {
          const prog = (ts - sp.start) / 360;
          const dist = prog * 22;
          const len = 7 * (1 - prog);
          ctx.strokeStyle = "#166FFF";
          ctx.lineWidth = 2;
          ctx.beginPath();
          ctx.moveTo(sp.x + Math.cos(sp.ang) * dist, sp.y + Math.sin(sp.ang) * dist);
          ctx.lineTo(sp.x + Math.cos(sp.ang) * (dist + len), sp.y + Math.sin(sp.ang) * (dist + len));
          ctx.stroke();
        }
        if (sparks.length) {
          sparkRaf = window.requestAnimationFrame(tick);
        } else {
          sparkRaf = 0;
          ctx.clearRect(0, 0, sparkCanvas.width, sparkCanvas.height);
        }
      };
      sparkRaf = window.requestAnimationFrame(tick);
    }
  }

  // ---------------------------------------------------------------------------
  // Strands Glass Orb (WebGL Shader Parity + Crisp 2D Canvas Fallback)
  // ---------------------------------------------------------------------------
  const STRANDS_COLORS = ["#0507e7", "#cecece", "#252797", "#5634ea", "#3b82f6", "#06b6d4"];

  const ORB_VERT = `
    attribute vec2 a_pos;
    varying vec2 v_uv;
    void main() {
      v_uv = a_pos * 0.5 + 0.5;
      gl_Position = vec4(a_pos, 0.0, 1.0);
    }
  `;

  function hexToVec3(hex, fallback) {
    const clean = String(hex || "").trim();
    const m = clean.match(/^#([0-9a-f]{6})$/i);
    if (!m) return fallback;
    const n = parseInt(m[1], 16);
    return [((n >> 16) & 255) / 255, ((n >> 8) & 255) / 255, (n & 255) / 255];
  }

  const ORB_FRAG = `
    precision highp float;
    varying vec2 v_uv;
    uniform float u_time;
    uniform vec2 u_mouse;
    uniform float u_pulse;
    uniform vec3 u_c0;
    uniform vec3 u_c1;
    uniform vec3 u_c2;
    uniform vec3 u_c3;
    float strandField(vec2 p, float phase, float freq, float thick, float amp, float t) {
      float wave = sin(p.x * freq + t + phase) * amp
                 + cos(p.x * (freq * 1.45) - t * 0.8 + phase * 1.7) * (amp * 0.42);
      float d = abs(p.y - wave);
      float core = smoothstep(thick, 0.0, d);
      float aura = exp(-d * (8.5 / max(thick, 0.03))) * 0.55;
      return core + aura;
    }
    void main() {
      vec2 uv = (v_uv - 0.5) * 2.0;
      float r = length(uv);
      float orbR = 0.88;
      if (r > 1.0) { gl_FragColor = vec4(0.0); return; }
      float z = sqrt(max(0.001, orbR * orbR - r * r));
      vec3 normal = normalize(vec3(uv, z));
      float fresnel = pow(1.0 - max(0.0, normal.z), 2.35);
      vec2 tilt = (u_mouse - 0.5) * 0.35;
      float distort = 1.0 + 0.24 * (1.0 - normal.z) + u_pulse * 0.14 * sin(r * 14.0 - u_time * 4.0);
      vec2 sp = (uv * 1.04 + tilt) * distort;
      float t = u_time * 1.65;
      float amp = 0.23 * (1.0 + u_pulse * 0.35);
      float thick = 0.055;
      float f = 3.6;
      float s0 = strandField(vec2(sp.x, sp.y * 1.05), 0.2, f, thick, amp, t);
      float s1 = strandField(vec2(sp.x * 0.92 + sp.y * 0.28, sp.y - 0.08), 2.1, f * 1.15, thick * 0.88, amp * 0.92, t * 1.18);
      float s2 = strandField(vec2(sp.x * 0.86 - sp.y * 0.32, sp.y + 0.09), 4.2, f * 0.9, thick * 1.05, amp * 1.08, t * 0.86);
      vec3 c0 = u_c0;
      vec3 c1 = u_c1;
      vec3 c2 = u_c2;
      vec3 c3 = u_c3;
      vec3 inner = vec3(0.02, 0.03, 0.10);
      inner += c0 * (s0 * 0.95);
      inner += mix(c2, c3, 0.5 + 0.5 * sin(t + sp.x * 3.0)) * (s1 * 0.92);
      inner += mix(c1, c3, 0.65) * (s2 * 0.78);
      inner *= 1.28;
      vec3 rimCol = mix(c2, c3, 0.55) * (fresnel * 1.25);
      vec3 lightDir = normalize(vec3(-0.45, 0.62, 0.65));
      float spec = pow(max(0.0, dot(normal, lightDir)), 28.0) * 0.72;
      vec3 col = inner + rimCol * 0.72 + vec3(0.88, 0.95, 1.0) * spec;
      float sphereMask = 1.0 - smoothstep(orbR - 0.03, orbR + 0.04, r);
      float outerHalo = smoothstep(1.0, orbR - 0.02, r) * fresnel * 0.42;
      vec3 finalCol = mix(c3 * 0.55, col, sphereMask);
      float alpha = clamp(sphereMask + outerHalo, 0.0, 1.0);
      gl_FragColor = vec4(finalCol * alpha, alpha);
    }
  `;

  function mountStrandsOrb(canvas) {
    if (!canvas) return;
    if (orbRaf) {
      window.cancelAnimationFrame(orbRaf);
      orbRaf = 0;
    }
    const reduced = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    const cols = Array.isArray(state.orbColors) && state.orbColors.length >= 4 ? state.orbColors : DEFAULT_ORB_COLORS;
    const cVec0 = hexToVec3(cols[0], [0.02, 0.03, 0.91]);
    const cVec1 = hexToVec3(cols[1], [0.81, 0.81, 0.81]);
    const cVec2 = hexToVec3(cols[2], [0.34, 0.20, 0.92]);
    const cVec3 = hexToVec3(cols[3], [0.02, 0.71, 0.83]);

    let gl = null;
    let prog = null;
    let uniforms = {};
    try {
      gl = canvas.getContext("webgl", { alpha: true, premultipliedAlpha: true, antialias: true });
      if (gl) {
        const vs = gl.createShader(gl.VERTEX_SHADER);
        gl.shaderSource(vs, ORB_VERT);
        gl.compileShader(vs);
        const fs = gl.createShader(gl.FRAGMENT_SHADER);
        gl.shaderSource(fs, ORB_FRAG);
        gl.compileShader(fs);
        prog = gl.createProgram();
        gl.attachShader(prog, vs);
        gl.attachShader(prog, fs);
        gl.linkProgram(prog);
        if (gl.getProgramParameter(prog, gl.LINK_STATUS)) {
          const buf = gl.createBuffer();
          gl.bindBuffer(gl.ARRAY_BUFFER, buf);
          gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 1, -1, -1, 1, 1, 1]), gl.STATIC_DRAW);
          const loc = gl.getAttribLocation(prog, "a_pos");
          gl.enableVertexAttribArray(loc);
          gl.vertexAttribPointer(loc, 2, gl.FLOAT, false, 0, 0);
          uniforms = {
            time: gl.getUniformLocation(prog, "u_time"),
            mouse: gl.getUniformLocation(prog, "u_mouse"),
            pulse: gl.getUniformLocation(prog, "u_pulse"),
            c0: gl.getUniformLocation(prog, "u_c0"),
            c1: gl.getUniformLocation(prog, "u_c1"),
            c2: gl.getUniformLocation(prog, "u_c2"),
            c3: gl.getUniformLocation(prog, "u_c3"),
          };
        } else {
          gl = null;
        }
      }
    } catch (_err) {
      gl = null;
    }

    const ctx = gl ? null : canvas.getContext("2d");

    const drawFrame = () => {
      if (!canvas.isConnected) return;
      const now = (performance.now() - orbState.start) / 1000;
      orbState.pulse = Math.max(0, orbState.pulse * 0.93 - 0.004);

      if (gl && prog) {
        gl.viewport(0, 0, canvas.width, canvas.height);
        gl.clearColor(0, 0, 0, 0);
        gl.clear(gl.COLOR_BUFFER_BIT);
        gl.useProgram(prog);
        gl.uniform1f(uniforms.time, now);
        gl.uniform2f(uniforms.mouse, orbState.mouse[0], 1 - orbState.mouse[1]);
        gl.uniform1f(uniforms.pulse, orbState.pulse);
        gl.uniform3fv(uniforms.c0, cVec0);
        gl.uniform3fv(uniforms.c1, cVec1);
        gl.uniform3fv(uniforms.c2, cVec2);
        gl.uniform3fv(uniforms.c3, cVec3);
        gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);
      } else if (ctx) {
        const w = canvas.width;
        const h = canvas.height;
        const cx = w / 2;
        const cy = h / 2;
        const rad = Math.min(cx, cy) - 6;
        ctx.clearRect(0, 0, w, h);
        ctx.save();
        ctx.beginPath();
        ctx.arc(cx, cy, rad, 0, Math.PI * 2);
        ctx.clip();

        const tiltX = (orbState.mouse[0] - 0.5) * 16;
        const tiltY = (orbState.mouse[1] - 0.5) * 16;
        const bg = ctx.createRadialGradient(cx * 0.72 + tiltX, cy * 0.65 + tiltY, rad * 0.08, cx, cy, rad);
        bg.addColorStop(0, cols[2]);
        bg.addColorStop(0.45, cols[0]);
        bg.addColorStop(0.85, "#11132e");
        bg.addColorStop(1, cols[3]);
        ctx.fillStyle = bg;
        ctx.fillRect(0, 0, w, h);

        for (let i = 0; i < 4; i++) {
          ctx.beginPath();
          ctx.strokeStyle = cols[i % cols.length];
          ctx.lineWidth = i === 1 ? 2.8 : 3.6;
          ctx.globalAlpha = i === 1 ? 0.88 : 0.75;
          ctx.shadowColor = cols[3];
          ctx.shadowBlur = 12;
          for (let x = 0; x <= w; x += 3) {
            const nx = (x / w) * Math.PI * 2.5;
            const amp = rad * (0.28 + orbState.pulse * 0.16);
            const y = cy + tiltY * 0.4 + Math.sin(nx + now * 1.7 + i * 1.6) * amp * Math.cos(nx * 0.5 - now * 0.8);
            if (x === 0) ctx.moveTo(x, y);
            else ctx.lineTo(x, y);
          }
          ctx.stroke();
        }

        ctx.globalAlpha = 0.44;
        const spec = ctx.createRadialGradient(cx * 0.65, cy * 0.55, 2, cx * 0.65, cy * 0.55, rad * 0.55);
        spec.addColorStop(0, "rgba(255,255,255,0.95)");
        spec.addColorStop(1, "rgba(255,255,255,0)");
        ctx.fillStyle = spec;
        ctx.fillRect(0, 0, w, h);
        ctx.restore();

        ctx.beginPath();
        ctx.arc(cx, cy, rad, 0, Math.PI * 2);
        ctx.strokeStyle = "rgba(175, 204, 255, 0.78)";
        ctx.lineWidth = 2.2;
        ctx.stroke();
      }

      if (!reduced) {
        orbRaf = window.requestAnimationFrame(drawFrame);
      }
    };
    drawFrame();
  }

  // ---------------------------------------------------------------------------
  // Pic 5 — Interactive / Live 26-Bar Wake Slider (Printer Progress)
  // ---------------------------------------------------------------------------
  function cancelWakeRafs() {
    for (const id of wakeRafs) {
      window.cancelAnimationFrame(id);
    }
    wakeRafs = [];
  }

  function createWakeSlider(printer) {
    const reach = 7;
    const skew = 0.6;
    const sensitivity = 1.65;
    const restH = 16;
    const peakH = 44;

    let displayPct = Math.max(0, Math.min(100, Number(printer.progress) || 0));
    let activeHoverIdx = -1;
    let isScrubbing = false;

    const bars = [];
    for (let i = 0; i < WAKE_BAR_COUNT; i++) {
      bars.push(el("span", { className: "wake-bar", "data-bar-idx": String(i) }));
    }

    const pctEl = el(
      "span",
      { className: "wake-pct-readout", "data-testid": `wake-pct-${printer.id}` },
      `${Math.round(displayPct)}%`
    );

    const barsBox = el(
      "div",
      {
        className: "wake-slider-bars",
        role: "slider",
        tabindex: "0",
        "aria-label": `${printer.model} progress`,
        "aria-valuemin": "0",
        "aria-valuemax": "100",
        "aria-valuenow": String(Math.round(displayPct)),
      },
      bars
    );

    function applyWakeVisuals(focusIdx, pctVal, liveBreath = 0) {
      const filledCount = Math.round((pctVal / 100) * WAKE_BAR_COUNT);
      pctEl.textContent = `${Math.round(pctVal)}%`;
      barsBox.setAttribute("aria-valuenow", String(Math.round(pctVal)));

      for (let i = 0; i < WAKE_BAR_COUNT; i++) {
        const bar = bars[i];
        let lift = 0;
        if (focusIdx >= 0) {
          const delta = i - focusIdx;
          const skewedDist = delta < 0 ? Math.abs(delta) / (1 + skew) : Math.abs(delta);
          if (skewedDist < reach) {
            const norm = 1 - skewedDist / reach;
            lift = Math.min(1, Math.pow(norm, 1.35) * sensitivity);
          }
        } else if (printer.state === "printing") {
          const tip = Math.max(0, filledCount - 1);
          const dist = Math.abs(i - tip);
          if (dist < 5.5) {
            const norm = 1 - dist / 5.5;
            lift = norm * (0.45 + 0.25 * Math.sin(liveBreath + i * 0.45));
          }
        }

        const heightPx = Math.round(restH + (peakH - restH) * Math.max(0, Math.min(1, lift)));
        bar.style.height = `${heightPx}px`;
        const isFilled = i < filledCount;
        const isPeak = isFilled && lift > 0.42;
        bar.className = isPeak ? "wake-bar is-filled is-peak" : isFilled ? "wake-bar is-filled" : "wake-bar";
      }
    }

    function indexFromPointer(ev) {
      const r = barsBox.getBoundingClientRect();
      if (!r.width) return -1;
      const ratio = Math.max(0, Math.min(1, (ev.clientX - r.left) / r.width));
      return { idx: ratio * (WAKE_BAR_COUNT - 1), pct: Math.round(ratio * 100) };
    }

    barsBox.addEventListener("pointerdown", (ev) => {
      isScrubbing = true;
      const res = indexFromPointer(ev);
      if (res && res.idx >= 0) {
        activeHoverIdx = res.idx;
        displayPct = res.pct;
        printer.progress = res.pct;
        applyWakeVisuals(activeHoverIdx, displayPct);
      }
    });

    barsBox.addEventListener("pointermove", (ev) => {
      const res = indexFromPointer(ev);
      if (res && res.idx >= 0) {
        activeHoverIdx = res.idx;
        if (isScrubbing) {
          displayPct = res.pct;
          printer.progress = res.pct;
        }
        applyWakeVisuals(activeHoverIdx, displayPct);
      }
    });

    const releasePointer = () => {
      isScrubbing = false;
      activeHoverIdx = -1;
      applyWakeVisuals(-1, displayPct);
    };

    barsBox.addEventListener("pointerup", releasePointer);
    barsBox.addEventListener("pointerleave", releasePointer);
    barsBox.addEventListener("keydown", (ev) => {
      if (ev.key === "ArrowRight" || ev.key === "ArrowUp") {
        ev.preventDefault();
        displayPct = Math.min(100, displayPct + 5);
        printer.progress = displayPct;
        applyWakeVisuals(-1, displayPct, 0);
      } else if (ev.key === "ArrowLeft" || ev.key === "ArrowDown") {
        ev.preventDefault();
        displayPct = Math.max(0, displayPct - 5);
        printer.progress = displayPct;
        applyWakeVisuals(-1, displayPct, 0);
      }
    });

    applyWakeVisuals(-1, displayPct, 0);

    const reduced = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    if (printer.state === "printing" && !reduced) {
      const start = performance.now();
      const step = (ts) => {
        if (!barsBox.isConnected) return;
        if (activeHoverIdx < 0 && !isScrubbing) {
          const phase = ((ts - start) / 1000) * 2.2;
          applyWakeVisuals(-1, displayPct, phase);
        }
        const rafId = window.requestAnimationFrame(step);
        wakeRafs.push(rafId);
      };
      wakeRafs.push(window.requestAnimationFrame(step));
    }

    return el(
      "div",
      { className: "wake-slider-wrap", "data-testid": `wake-slider-${printer.id}` },
      barsBox,
      pctEl
    );
  }

  // ---------------------------------------------------------------------------
  // Clock & CountUp
  // ---------------------------------------------------------------------------
  function formatNowClock() {
    const d = new Date();
    return [d.getHours(), d.getMinutes(), d.getSeconds()]
      .map((n) => String(n).padStart(2, "0"))
      .join(":");
  }

  window.setInterval(() => {
    if (clockElRef && clockElRef.isConnected) {
      clockElRef.textContent = formatNowClock();
    }
  }, 1000);

  function animateCountUp(node, target, suffix = "") {
    if (!node) return;
    if (window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches) {
      node.textContent = `${target}${suffix}`;
      return;
    }
    const dur = 480;
    const t0 = performance.now();
    const step = (ts) => {
      const p = Math.min(1, (ts - t0) / dur);
      const eased = 1 - Math.pow(1 - p, 3);
      node.textContent = `${Math.round(target * eased)}${suffix}`;
      if (p < 1 && node.isConnected) {
        window.requestAnimationFrame(step);
      }
    };
    window.requestAnimationFrame(step);
  }

  // ---------------------------------------------------------------------------
  // Overview Screen (Welcome Orb Above Mushaf, Crisp Clock Only, KPIs, Production)
  // ---------------------------------------------------------------------------
  function renderSpiritualMushafBlock() {
    const showDhikr =
      state.spiritualMode === "full_dhikr" ||
      (state.spiritualMode === "random_single" && state.randomIsDhikr);

    if (showDhikr) {
      const dhikr = ADHKAR_LIST[state.dhikrIdx % ADHKAR_LIST.length];
      return el(
        "div",
        { className: "mushaf-box", "data-testid": "spiritual-card", "data-spiritual-kind": "dhikr" },
        el("div", { className: "mushaf-surah-banner", dir: "rtl", lang: "ar" }, `❖ ${t("dhikrLabel")} ❖`),
        el("p", { className: "mushaf-verse", dir: "rtl", lang: "ar" }, dhikr.arabic),
        el("div", { className: "mushaf-ref-foot" }, state.lang === "fr" ? dhikr.refFr : dhikr.refEn)
      );
    }

    const ayah = QURAN_AYAT[state.ayahIdx % QURAN_AYAT.length];
    return el(
      "div",
      { className: "mushaf-box", "data-testid": "spiritual-card", "data-spiritual-kind": "ayah" },
      el(
        "div",
        { className: "mushaf-top-row", dir: "ltr" },
        el("div", { className: "mushaf-surah-banner", dir: "rtl", lang: "ar" }, `❖ ${ayah.surahAr} ❖`),
        ...(ayah.noBasmala ? [] : [el("div", { className: "mushaf-basmala", dir: "rtl", lang: "ar" }, BASMALA)])
      ),
      el(
        "p",
        { className: "mushaf-verse", dir: "rtl", lang: "ar" },
        `${ayah.arabic} `,
        el("span", { className: "mushaf-ayah-num" }, `﴿${ayah.ayahNumAr}﴾`)
      ),
      el("div", { className: "mushaf-ref-foot" }, state.lang === "fr" ? ayah.refFr : ayah.refEn)
    );
  }

  function buildCardScaleStyle(cardKey, extra = "") {
    const p = getCardPrefs(cardKey);
    const hCss = Number(p.heightPx) >= 80 ? `height:${Number(p.heightPx)}px;overflow-y:auto;` : "";
    return (
      `--m-title-scale:${p.titleScale};--m-val-scale:${p.valScale};` +
      `--m-body-scale:${p.bodyScale};--m-media-scale:${p.mediaScale};${hCss}${extra}`
    );
  }

  function renderOverview() {
    const clockNode = el(
      "div",
      { className: "clock-digits-pill", "data-testid": "live-clock-digits", "aria-label": "Clock" },
      formatNowClock()
    );
    clockElRef = clockNode;

    const orbPx = Math.max(64, Math.min(240, Number(state.orbSizePx) || 132));
    const backingPx = Math.max(180, Math.round(orbPx * 2));
    const orbCanvas = el("canvas", {
      className: "strands-orb-canvas",
      width: backingPx,
      height: backingPx,
      "aria-label": "Strands Orb",
    });

    const heroPrefsStyle = buildCardScaleStyle(
      "hero",
      `--m-orb-px:${orbPx}px;--m-mushaf-px:${Math.max(15, Math.min(34, Number(state.mushafPx) || 20))}px;`
    );

    const heroCard = el(
      "section",
      {
        className: "rb-card hero-card",
        "data-testid": "overview-hero-card",
        "data-orb-pos": state.orbPos || "right",
        style: heroPrefsStyle,
      },
      el(
        "div",
        { className: "hero-split" },
        el(
          "div",
          { className: "hero-text-col" },
          el(
            "div",
            { className: "hero-head-bar" },
            el(
              "div",
              { className: "hero-greeting-col" },
              el("h1", { className: "hero-title" }, `${t("welcomePrefix")}, ${state.profile.name}`),
              state.showHeroSubtitle ? el("p", { className: "hero-sub" }, t("tagline")) : null
            ),
            el(
              "div",
              { style: "display:flex;align-items:center;gap:6px;flex-wrap:wrap;" },
              state.liveBundleSyncedAt ? el("span", { className: "live-conn-pill", "data-testid": "live-synced-badge" }, t("liveSyncedBadge")) : null,
              clockNode
            )
          )
        ),
        el(
          "div",
          { className: "strands-center-stage", "data-testid": "mobile-orb-stage" },
          el(
            "div",
            {
              className: "strands-orb-wrap",
              role: "button",
              tabindex: "0",
              "data-testid": "strands-orb-btn",
              onPointerMove: (ev) => {
                const r = orbCanvas.getBoundingClientRect();
                if (r.width && r.height) {
                  orbState.mouse = [
                    Math.max(0, Math.min(1, (ev.clientX - r.left) / r.width)),
                    Math.max(0, Math.min(1, (ev.clientY - r.top) / r.height)),
                  ];
                }
              },
              onPointerLeave: () => {
                orbState.mouse = [0.5, 0.5];
              },
              onClick: (ev) => {
                if (!isReducedMotion()) {
                  orbState.pulse = 1.0;
                  triggerClickSpark(ev.clientX || 195, ev.clientY || 220);
                }
              },
              onKeyDown: (ev) => {
                if (ev.key === "Enter" || ev.key === " ") {
                  ev.preventDefault();
                  if (!isReducedMotion()) {
                    orbState.pulse = 1.0;
                  }
                }
              },
            },
            orbCanvas
          )
        )
      ),
      renderSpiritualMushafBlock()
    );

    const liveK = state.liveKpis;
    const useOfflineDemoOverview = !state.erpConnected && state.sessionStatus === "ok";
    const kpiValues = liveK
      ? [
          {
            label: (liveK.primary && liveK.primary.label) || t("kpiSales"),
            val: Number((liveK.primary && liveK.primary.value) || 0),
            suffix: liveK.primary && liveK.primary.unit ? ` ${liveK.primary.unit}` : "",
            sub: (liveK.primary && liveK.primary.subtitle) || t("kpiSalesSub"),
            route: "workshop",
            tab: "sales_stock",
          },
          {
            label: (liveK.active_jobs && liveK.active_jobs.label) || t("kpiJobs"),
            val: Number((liveK.active_jobs && liveK.active_jobs.value) || 0),
            suffix: "",
            sub: (liveK.active_jobs && liveK.active_jobs.subtitle) || t("kpiJobsSub"),
            route: "printers",
          },
          {
            label: (liveK.dispatch && liveK.dispatch.label) || t("kpiDispatch"),
            val: Number((liveK.dispatch && liveK.dispatch.value) || 0),
            suffix: "",
            sub: (liveK.dispatch && liveK.dispatch.subtitle) || t("kpiDispatchSub"),
            route: "workshop",
            tab: "shipping",
          },
          {
            label: (liveK.open_filament && liveK.open_filament.label) || t("kpiFilament"),
            val: Number((liveK.open_filament && liveK.open_filament.value) || 0),
            suffix: liveK.open_filament && liveK.open_filament.unit ? ` ${liveK.open_filament.unit}` : "",
            sub: (liveK.open_filament && liveK.open_filament.subtitle) || t("kpiFilamentSub"),
            route: "workshop",
            tab: "sales_stock",
          },
        ]
      : useOfflineDemoOverview
        ? [
            { label: t("kpiSales"), val: 34, suffix: "", sub: t("kpiSalesSub"), route: "workshop", tab: "sales_stock" },
            { label: t("kpiJobs"), val: 14, suffix: "", sub: t("kpiJobsSub"), route: "printers" },
            { label: t("kpiDispatch"), val: 9, suffix: "", sub: t("kpiDispatchSub"), route: "workshop", tab: "shipping" },
            { label: t("kpiFilament"), val: 18, suffix: "", sub: t("kpiFilamentSub"), route: "workshop", tab: "sales_stock" },
          ]
        : [
            { label: t("kpiSales"), val: 0, suffix: "", sub: t("kpiSalesSub"), route: "workshop", tab: "sales_stock" },
            { label: t("kpiJobs"), val: 0, suffix: "", sub: t("kpiJobsSub"), route: "printers" },
            { label: t("kpiDispatch"), val: 0, suffix: "", sub: t("kpiDispatchSub"), route: "workshop", tab: "shipping" },
            { label: t("kpiFilament"), val: 0, suffix: "", sub: t("kpiFilamentSub"), route: "workshop", tab: "sales_stock" },
          ];

    const kpiPrefs = getCardPrefs("kpis");
    const kpiSpanCls = Number(kpiPrefs.colSpan) === 2 ? "is-full" : "is-half";
    const kpiNodes = [];
    const kpiGrid = el(
      "section",
      { className: "kpi-grid", "data-testid": "overview-kpi-grid", style: buildCardScaleStyle("kpis") },
      kpiValues.map((k) => {
        const valEl = el("div", { className: "kpi-value" }, `${k.val}${k.suffix}`);
        kpiNodes.push({ node: valEl, val: k.val, suffix: k.suffix });
        return el(
          "button",
          {
            type: "button",
            className: `rb-card kpi-tile ${kpiSpanCls}`,
            onClick: () => {
              switchRoute(k.route, { workshopTab: k.tab });
            },
          },
          el("div", { className: "kpi-kicker" }, k.label),
          valEl,
          el("div", { className: "kpi-meta" }, k.sub)
        );
      })
    );

    const periodKey = `${state.prodPeriod}d`;
    const livePeriodObj = state.liveProdByPeriod && state.liveProdByPeriod[periodKey];
    const series =
      livePeriodObj && Array.isArray(livePeriodObj.series)
        ? livePeriodObj.series.slice(0, 5).map((s) => ({
            code: String(s.label || s.material || "PLA").slice(0, 10),
            count: Number(s.total || 0),
            color: s.hex || "#166fff",
          }))
        : useOfflineDemoOverview
          ? (PRODUCTION_DATA[state.prodPeriod] || PRODUCTION_DATA[30])
          : [];
    const maxVal = Math.max(...series.map((s) => s.count), 1);

    const prodCard = el(
      "section",
      { className: "rb-card", "data-testid": "overview-prod-card", style: buildCardScaleStyle("production") },
      el(
        "div",
        { className: "rb-card-head" },
        el(
          "div",
          null,
          el("h2", { className: "rb-card-title" }, t("productionTitle")),
          el("p", { className: "rb-card-sub" }, t("productionSub"))
        ),
        el(
          "div",
          { className: "seg-track" },
          [7, 30, 90].map((p) =>
            el(
              "button",
              {
                type: "button",
                className: state.prodPeriod === p ? "seg-btn is-active" : "seg-btn",
                onClick: () => {
                  state.prodPeriod = p;
                  render();
                },
              },
              t(`period${p}`)
            )
          )
        )
      ),
      series.length
        ? el(
            "div",
            { className: "chart-bars" },
            series.map((s) => {
              const pct = Math.max(10, Math.round((s.count / maxVal) * 100));
              return el(
                "div",
                { className: "chart-col" },
                el("span", { className: "chart-val" }, String(s.count)),
                el(
                  "div",
                  { className: "chart-bar-track" },
                  el("div", {
                    className: "chart-bar-fill",
                    style: `height:${pct}%;background:${s.color};`,
                  })
                ),
                el("span", { className: "chart-lbl" }, s.code)
              );
            })
          )
        : el("div", { className: "empty-state-box", "data-testid": "production-empty-state" }, emptyErpListText("noProdState"))
    );

    window.requestAnimationFrame(() => {
      mountStrandsOrb(orbCanvas);
      for (const item of kpiNodes) {
        animateCountUp(item.node, item.val, item.suffix);
      }
    });

    const cardMap = { hero: heroCard, kpis: kpiGrid, production: prodCard };
    const ordered = (Array.isArray(state.overviewOrder) ? state.overviewOrder : DEFAULT_OVERVIEW_ORDER)
      .map((k) => cardMap[k])
      .filter(Boolean);
    if (state.canViewFinancial && state.threeCaisses) {
      const tc = state.threeCaisses;
      const fr = state.lang === "fr";
      const threeCaissesCard = el(
        "section",
        { className: "rb-card three-caisses-card", "data-testid": "mobile-three-caisses-card" },
        el(
          "div",
          { className: "rb-card-head" },
          el(
            "div",
            null,
            el("h2", { className: "rb-card-title" }, "3 Caisses · Fayda Safya"),
            el("p", { className: "rb-card-sub" }, fr ? "Répartition du mois" : "Monthly split")
          ),
          el("span", { className: "status-badge mono" }, formatCleanDzd(tc.fayda_safya_net_profit_dzd || 0))
        ),
        el(
          "div",
          { className: "caisses-grid" },
          el(
            "div",
            { className: "caisse-box is-caisse1" },
            el("small", null, fr ? "Caisse 1 · Intouchable" : "Caisse 1 · Untouchable"),
            el("strong", { className: "mono" }, formatCleanDzd(tc.caisse1_total_untouchable_dzd || 0)),
            el("span", null, fr ? `Charges lissées: ${formatCleanDzd(tc.smoothed_fixed_expenses_dzd || 0)}` : `Smoothed fixed: ${formatCleanDzd(tc.smoothed_fixed_expenses_dzd || 0)}`)
          ),
          el(
            "div",
            { className: "caisse-box is-caisse2" },
            el("small", null, fr ? `Caisse 2 · Réinvest. (${Math.round(Number.isFinite(tc.reinvest_pct) ? tc.reinvest_pct : 35)}%)` : `Caisse 2 · Reinvest (${Math.round(Number.isFinite(tc.reinvest_pct) ? tc.reinvest_pct : 35)}%)`),
            el("strong", { className: "mono" }, formatCleanDzd(tc.caisse2_reinvestment_dzd || 0)),
            el("span", null, fr ? "Croissance parc & stock" : "Fleet & stock growth")
          ),
          el(
            "div",
            { className: "caisse-box is-caisse3" },
            el("small", null, fr ? `Caisse 3 · Dividendes (${Math.round(Number.isFinite(tc.dividends_pct) ? tc.dividends_pct : 65)}%)` : `Caisse 3 · Dividends (${Math.round(Number.isFinite(tc.dividends_pct) ? tc.dividends_pct : 65)}%)`),
            el("strong", { className: "mono" }, formatCleanDzd(tc.caisse3_dividends_total_dzd || 0)),
            el("span", null, `Amine: ${formatCleanDzd(tc.caisse3_amine_share_dzd || 0)} · Chahine: ${formatCleanDzd(tc.caisse3_chahine_share_dzd || 0)}`)
          )
        )
      );
      ordered.splice(2, 0, threeCaissesCard);
    }
    return el("div", { className: "screen-stack" }, ...ordered);
  }

  // ---------------------------------------------------------------------------
  // Printers Screen (Bambu P1S & A1 + Pic 5 26-Bar Wake Slider + Queue QC)
  // ---------------------------------------------------------------------------
  function renderPrinters() {
    const fleetHeader = el(
      "section",
      { className: "rb-card" },
      el(
        "div",
        { className: "rb-card-head", style: "margin-bottom:0;" },
        el(
          "div",
          null,
          el("h2", { className: "rb-card-title" }, t("printersTitle")),
          el("p", { className: "rb-card-sub" }, t("printersSub"))
        ),
        el(
          "button",
          {
            type: "button",
            className: "secondary-btn",
            style: "padding:6px 11px;font-size:12px;",
            "data-testid": "mobile-printers-sync-btn",
            disabled: state.printersSyncing ? "disabled" : undefined,
            onClick: () => {
              syncMobilePrintersNow(0);
            },
          },
          state.printersSyncing ? t("printersSyncingBtn") : t("printersSyncBtn")
        )
      )
    );

    const printerCards = state.printers.map((p) => {
      const pieceThumbUrl = resolveSafeMediaUrl(p.activeJobThumbnailUrl || "");
      const pieceStrip = pieceThumbUrl
        ? (() => {
            let stripBtn = null;
            const imgNode = el("img", {
              src: pieceThumbUrl,
              alt: p.file || p.name,
              loading: "lazy",
              onError: () => {
                if (stripBtn) stripBtn.style.display = "none";
              },
            });
            stripBtn = el(
              "button",
              {
                type: "button",
                className: "printer-piece-strip",
                "data-testid": `printer-piece-thumb-${p.id}`,
                onClick: () => {
                  lastOverlayOpenerTestId = `printer-piece-thumb-${p.id}`;
                  state.tiltedModalPiece = {
                    id: `printer-${p.id}`,
                    title: p.file || p.name,
                    titleFr: p.file || p.name,
                    sub: `${p.name} · ${state.lang === "fr" ? p.tempsFr : p.temps}`,
                    img: pieceThumbUrl,
                  };
                  render();
                },
              },
              el("div", { className: "printer-piece-thumb" }, imgNode),
              el(
                "div",
                { className: "printer-piece-meta" },
                el("span", { className: "printer-piece-kicker" }, t("activePieceLbl")),
                el("span", { className: "printer-piece-name mono" }, p.file)
              )
            );
            return stripBtn;
          })()
        : null;

      return el(
        "article",
        { className: "rb-card printer-card", "data-testid": `printer-${p.id}` },
        el(
          "div",
          { className: "printer-head" },
          el(
            "div",
            null,
            el("h3", { className: "printer-name" }, p.name),
            el(
              "div",
              { className: "printer-model" },
              el("span", null, p.model),
              el("span", { className: "mono" }, p.serial)
            )
          ),
          el(
            "span",
            { className: p.state === "printing" ? "status-badge is-printing" : "status-badge is-ready" },
            el("span", { className: "dot" }),
            p.state === "printing" ? t("printingState") : t("readyState")
          )
        ),
        el(
          "div",
          { className: "printer-body" },
          el(
            "div",
            { className: "printer-stats" },
            el("div", { className: "printer-meta-line mono", style: "font-weight:600;color:var(--ink);" }, p.file),
            el("div", { className: "printer-meta-line" }, state.lang === "fr" ? p.tempsFr : p.temps)
          ),
          el("img", { className: "printer-photo", src: p.img, alt: p.model })
        ),
        pieceStrip,
        createWakeSlider(p),
        el(
          "div",
          { className: "ams-grid", "aria-label": "AMS Slots" },
          p.ams.map((sl) =>
            el(
              "div",
              { className: sl.loaded ? "ams-pill" : "ams-pill is-empty" },
              sl.loaded
                ? el("span", { className: "ams-dot", style: `background:${sl.color};` })
                : el("span", { className: "ams-empty-mark" }, "⊘"),
              el("span", { className: "ams-text" }, sl.loaded ? `${sl.slot} · ${sl.mat}` : `${sl.slot} · ${t("emptySlot")}`)
            )
          )
        )
      );
    });

    const queueCard = el(
      "section",
      { className: "rb-card" },
      el(
        "div",
        { className: "rb-card-head" },
        el(
          "div",
          null,
          el("h2", { className: "rb-card-title" }, t("queueTitle")),
          el("p", { className: "rb-card-sub" }, t("queueSub"))
        )
      ),
      el(
        "div",
        { className: "queue-list" },
        state.queue.length
          ? state.queue.map((job) => {
              let startX = 0;
              const jobThumbUrl = resolveSafeMediaUrl(job.pieceThumbnailUrl || "");
              const jobThumbBtn = jobThumbUrl
                ? (() => {
                    const btn = el(
                      "button",
                      {
                        type: "button",
                        className: "queue-piece-thumb-btn",
                        "data-testid": `queue-thumb-${job.id}`,
                        "aria-label": state.lang === "fr" ? job.titleFr : job.title,
                        onClick: () => {
                          lastOverlayOpenerTestId = `queue-thumb-${job.id}`;
                          state.tiltedModalPiece = {
                            id: `job-${job.id}`,
                            title: job.title,
                            titleFr: job.titleFr || job.title,
                            sub: `${job.id} · ${job.printer} · ${job.eta}`,
                            img: jobThumbUrl,
                          };
                          render();
                        },
                      },
                      el("img", {
                        src: jobThumbUrl,
                        alt: state.lang === "fr" ? job.titleFr : job.title,
                        loading: "lazy",
                        onError: () => {
                          btn.style.display = "none";
                        },
                      })
                    );
                    return btn;
                  })()
                : null;
              const fore = el(
                "div",
                {
                  className: "swipe-row-fore",
                  onPointerDown: (ev) => { startX = ev.clientX; },
                  onPointerUp: (ev) => {
                    if (startX - ev.clientX > 44) {
                      fore.style.transform = "translateX(-82px)";
                    } else if (ev.clientX - startX > 30) {
                      fore.style.transform = "translateX(0px)";
                    }
                  },
                },
                jobThumbBtn,
                el(
                  "div",
                  { className: "queue-info" },
                  el("div", { className: "queue-title" }, `${job.id} · ${state.lang === "fr" ? job.titleFr : job.title}`),
                  el("div", { className: "queue-sub" }, `${job.printer} · ${job.eta}`)
                ),
                el(
                  "button",
                  {
                    type: "button",
                    className: job.qcDone ? "qc-btn is-done" : "qc-btn",
                    "data-testid": `queue-qc-btn-${job.id}`,
                    onClick: (ev) => {
                      triggerClickSpark(ev.clientX || 200, ev.clientY || 300);
                      lastOverlayOpenerTestId = `queue-qc-btn-${job.id}`;
                      state.qcModalJobId = job.id;
                      state.qcDim = job.qcDone;
                      state.qcSurf = job.qcDone;
                      state.formInvalidFields = {};
                      render();
                    },
                  },
                  job.qcDone ? `✓ ${t("qcDone")}` : t("qcBtn")
                )
              );

              return el(
                "div",
                { className: "swipe-row-wrap" },
                el(
                  "div",
                  { className: "swipe-row-actions-bg" },
                  el(
                    "button",
                    {
                      type: "button",
                      className: "swipe-bg-btn",
                      onClick: () => {
                        fore.style.transform = "translateX(0px)";
                        state.qcModalJobId = job.id;
                        state.qcDim = false;
                        state.qcSurf = false;
                        render();
                      },
                    },
                    t("qcBtn")
                  )
                ),
                fore
              );
            })
          : el("div", { className: "empty-state-box", "data-testid": "queue-empty-state" }, emptyErpListText("noQueueState"))
      )
    );

    const fleetNodes = printerCards.length
      ? printerCards
      : [
          el(
            "section",
            { className: "rb-card" },
            el("div", { className: "empty-state-box", "data-testid": "printers-empty-state" }, emptyErpListText("noPrintersState"))
          ),
        ];

    return el("div", { className: "screen-stack" }, fleetHeader, ...fleetNodes, queueCard);
  }

  // ---------------------------------------------------------------------------
  // WhatsApp Native Mobile View (Pic 2 & Pic 13 Parity + Inline Media + Picker)
  // ---------------------------------------------------------------------------
  function hasLiveConnectedSession() {
    return state.waSessions.some((s) => s.state === "connected" && s.transportMode === "live");
  }

  function getFilteredWaThreads(includeReadFilter = true) {
    const liveMode = hasLiveConnectedSession();
    const q = state.waSearch.trim().toLowerCase();
    return state.waThreads.filter((th) => {
      if (liveMode) {
        if (th.isSynthetic || th.transportMode !== "live") return false;
        if (!Array.isArray(th.messages) || th.messages.length === 0) return false;
      }
      if (state.waLineFilter !== "all") {
        const matchedSess = state.waSessions.find((s) => s.id === state.waLineFilter);
        const erpIdStr = matchedSess && matchedSess.erpId ? String(matchedSess.erpId) : "";
        const thSess = String(th.sessionId || "");
        const thErp = th.sessionErpId ? String(th.sessionErpId) : "";
        if (thSess !== state.waLineFilter && (!erpIdStr || (thSess !== erpIdStr && thErp !== erpIdStr))) {
          return false;
        }
      }
      if (includeReadFilter && state.waReadFilter === "unread" && !(Number(th.unread) > 0)) {
        return false;
      }
      if (!q) return true;
      const disp = resolveWaContactDisplay(th);
      return `${disp.displayName} ${disp.secondaryPhone} ${th.phone || ""}`.toLowerCase().includes(q);
    });
  }

  function buildWaAvatarNode(contactDisp) {
    if (contactDisp.avatarUrl) {
      let wrap = null;
      const img = el("img", {
        src: contactDisp.avatarUrl,
        alt: contactDisp.displayName,
        loading: "lazy",
        onError: () => {
          if (!wrap) return;
          wrap.replaceChildren(contactDisp.isNamed ? document.createTextNode(contactDisp.initials) : iconSvg("user", 18));
        },
      });
      wrap = el("span", { className: contactDisp.isNamed ? "wa-avatar is-named" : "wa-avatar" }, img);
      return wrap;
    }
    if (contactDisp.isNamed && contactDisp.initials) {
      return el("span", { className: "wa-avatar is-named" }, contactDisp.initials);
    }
    return el("span", { className: "wa-avatar", "aria-hidden": "true" }, iconSvg("user", 18));
  }

  function buildWaPreviewLine(th) {
    const last = Array.isArray(th.messages) && th.messages.length ? th.messages[th.messages.length - 1] : null;
    if (!last) return el("span", { className: "wa-thread-preview" }, "");
    const kind = detectWaMediaKind(last);
    const cleaned = cleanWaMessageText(last.body || last.voiceTranscript || "");
    if (kind === "image") {
      return el("span", { className: "wa-thread-preview" }, iconSvg("camera", 13), el("span", null, cleaned || t("waMediaPhoto")));
    }
    if (kind === "video") {
      return el("span", { className: "wa-thread-preview" }, iconSvg("video", 13), el("span", null, cleaned || t("waMediaVideo")));
    }
    if (kind === "audio") {
      return el("span", { className: "wa-thread-preview" }, iconSvg("mic", 13), el("span", null, cleaned || t("waMediaAudio")));
    }
    if (kind === "document") {
      const docName = last.mediaFilename || last.attachmentName || last.pdf || t("waMediaDoc");
      return el("span", { className: "wa-thread-preview" }, iconSvg("doc", 13), el("span", null, cleaned || docName));
    }
    return el("span", { className: "wa-thread-preview" }, cleaned);
  }

  function buildWaThreadRows(threads, activeThread) {
    if (!threads.length) {
      return [el("div", { className: "wa-empty-state" }, t("waNoChats"))];
    }
    return threads.map((th) => {
      const disp = resolveWaContactDisplay(th);
      const quoteList = Array.isArray(th.quotes) ? th.quotes : [];
      const firstQuoteVal = quoteList[0] ? (typeof quoteList[0] === "object" ? String(quoteList[0].id || quoteList[0].label) : quoteList[0]) : "";
      return el(
        "button",
        {
          type: "button",
          className: activeThread && activeThread.id === th.id ? "wa-thread-row is-active" : "wa-thread-row",
          "data-testid": `wa-thread-${th.id}`,
          onClick: () => {
            requestGuardedAction(() => {
              pushNavSnapshot();
              state.waActiveThreadId = th.id;
              state.waMobilePane = "chat";
              th.unread = 0;
              state.waSelectedQuote = firstQuoteVal;
              render();
            });
          },
        },
        buildWaAvatarNode(disp),
        el(
          "div",
          { className: "wa-thread-meta" },
          el(
            "div",
            { className: "wa-thread-top" },
            el("strong", null, disp.displayName),
            el("small", null, th.time || th.lastTime || "")
          ),
          disp.secondaryPhone ? el("div", { className: "wa-thread-phone" }, disp.secondaryPhone) : null,
          el(
            "div",
            { className: "wa-thread-bottom" },
            buildWaPreviewLine(th),
            th.unread > 0 ? el("span", { className: "wa-unread-count" }, String(th.unread)) : null
          )
        )
      );
    });
  }

  function renderWaBubbleMedia(m) {
    const kind = detectWaMediaKind(m);
    const mediaUrl = resolveWaMessageMediaUrl(m);
    const filename = m.mediaFilename || m.attachmentName || m.pdf || "";

    const makeRetryMediaBtn = () => {
      const erpId = Number(m.erpId || 0);
      if (!erpId) return null;
      return el(
        "button",
        {
          type: "button",
          className: "wa-hdr-btn",
          style: "margin-left:8px;padding:3px 9px;font-size:11px;",
          "data-testid": `wa-retry-media-${erpId}`,
          onClick: async () => {
            try {
              const res = await callMobileBridge("retry_wa_media", { message_id: erpId });
              const bridgeData = (res && res.data) || {};
              if (res && res.ok && bridgeData.bundle) {
                applyMobileBundle(bridgeData.bundle);
                render();
              }
              if (!res || !res.ok) {
                const reasonStr = String((res && res.reason) || "");
                if (
                  reasonStr === "network"
                  || reasonStr === "offline"
                  || (res && Number(res.status) >= 500)
                  || /^http_5/.test(reasonStr)
                ) {
                  showToast(
                    state.lang === "fr"
                      ? "Téléchargement indisponible — ERP injoignable."
                      : "Download unavailable — ERP unreachable."
                  );
                } else {
                  showToast(
                    String(
                      (res && res.error)
                      || bridgeData.error
                      || (state.lang === "fr" ? "Accès refusé ou média introuvable." : "Access denied or media not found.")
                    )
                  );
                }
              } else if (bridgeData.media_result && bridgeData.media_result.ok) {
                showToast(state.lang === "fr" ? "Média téléchargé." : "Media downloaded.");
              } else if (bridgeData.media_result && bridgeData.media_result.rate_limited) {
                showToast(
                  state.lang === "fr"
                    ? "Patientez quelques secondes avant de réessayer."
                    : "Wait a few seconds before retrying."
                );
              } else {
                showToast(
                  state.lang === "fr"
                    ? "Média expiré sur WhatsApp (envoyé avant la connexion)."
                    : "Media expired on WhatsApp (sent before pairing)."
                );
              }
            } catch (err) {
              showToast((err && err.message) || (state.lang === "fr" ? "Téléchargement indisponible." : "Download unavailable."));
            }
          },
        },
        iconSvg("download", 13),
        el("span", null, state.lang === "fr" ? "Télécharger" : "Download")
      );
    };

    if (kind === "image" && mediaUrl) {
      return el(
        "button",
        {
          type: "button",
          className: "wa-media-img-btn",
          "data-testid": `wa-media-img-${m.id || "local"}`,
          "aria-label": filename || t("waMediaPhoto"),
          onClick: () => {
            lastOverlayOpenerTestId = `wa-media-img-${m.id || "local"}`;
            state.waMediaLightbox = {
              url: mediaUrl,
              title: cleanWaMessageText(m.body) || filename || t("waMediaPhoto"),
              filename: filename || "photo.png",
            };
            render();
          },
        },
        el("img", {
          className: "wa-media-img",
          src: mediaUrl,
          alt: filename || t("waMediaPhoto"),
          loading: "lazy",
        })
      );
    }

    if (kind === "image" && !mediaUrl) {
      return el(
        "div",
        { className: "wa-pdf-chip" },
        el("span", null, filename || t("waMediaPhoto")),
        makeRetryMediaBtn()
      );
    }

    if (kind === "video" && mediaUrl) {
      return el("video", {
        className: "wa-media-video",
        controls: "controls",
        playsinline: "playsinline",
        preload: "metadata",
        src: mediaUrl,
        "data-testid": `wa-media-video-${m.id || "local"}`,
      });
    }

    if (kind === "video" && !mediaUrl) {
      return el(
        "div",
        { className: "wa-pdf-chip" },
        el("span", null, filename || t("waMediaVideo")),
        makeRetryMediaBtn()
      );
    }

    if (kind === "audio") {
      const dur = Number(m.voiceDurationSec || 0);
      const durLbl = dur > 0 ? `${Math.round(dur)}s` : "";
      return el(
        "div",
        { className: "wa-media-audio-wrap", "data-testid": `wa-media-audio-${m.id || "local"}` },
        mediaUrl
          ? el("audio", {
              className: "wa-media-audio",
              controls: "controls",
              preload: "metadata",
              src: mediaUrl,
            })
          : el(
              "div",
              { className: "wa-media-audio-meta" },
              iconSvg("mic", 14),
              el("span", null, `${t("waMediaAudio")}${durLbl ? ` · ${durLbl}` : ""}`),
              makeRetryMediaBtn()
            ),
        m.voiceTranscript ? el("div", { style: "font-size:11.5px;opacity:0.9;" }, m.voiceTranscript) : null
      );
    }

    if (kind === "document") {
      const docTitle = filename || t("waMediaDoc");
      const extLbl = docTitle.includes(".") ? docTitle.split(".").pop().toUpperCase().slice(0, 5) : "PDF";
      if (mediaUrl) {
        return el(
          "a",
          {
            className: "wa-media-doc-card",
            href: mediaUrl,
            target: "_blank",
            rel: "noopener noreferrer",
            download: docTitle,
            "data-testid": `wa-media-doc-${m.id || "local"}`,
          },
          el("span", { className: "wa-media-doc-icon" }, iconSvg("doc", 16)),
          el(
            "span",
            { className: "wa-media-doc-info" },
            el("span", { className: "wa-media-doc-name" }, docTitle),
            el("span", { className: "wa-media-doc-kind" }, `${extLbl} · ${t("waDownload")}`)
          ),
          iconSvg("download", 16)
        );
      }
      return el(
        "div",
        { className: "wa-pdf-chip" },
        iconSvg("doc", 13),
        el("span", null, `${extLbl} · ${docTitle}`),
        makeRetryMediaBtn()
      );
    }

    return null;
  }

  async function sendWhatsAppMediaFile(thread, file) {
    if (!thread || !file || state.waMediaSending) return;
    const ext = file.name && file.name.includes(".") ? `.${file.name.split(".").pop().toLowerCase()}` : "";
    const mime = String(file.type || "").toLowerCase();
    const isSvg = mime.includes("svg") || ext === ".svg";
    const mimeOk = !isSvg && (ALLOWED_WA_MEDIA_MIMES.has(mime) || ALLOWED_WA_MEDIA_EXTS.has(ext));
    if (!mimeOk || file.size <= 0 || file.size > MAX_WA_MEDIA_BYTES) {
      showToast(t("waMediaInvalid"));
      return;
    }

    state.waMediaSending = true;
    render();
    let localMsg = null;
    try {
      const dataUrl = await new Promise((resolve, reject) => {
        const reader = new FileReader();
        reader.onload = () => resolve(typeof reader.result === "string" ? reader.result : "");
        reader.onerror = () => reject(new Error("read_error"));
        reader.readAsDataURL(file);
      });
      if (/^data:image\/svg\+xml\b/i.test(dataUrl)) {
        showToast(t("waMediaInvalid"));
        return;
      }
      const rawB64 = dataUrl.includes(",") ? dataUrl.split(",")[1] : "";
      const effectiveMime = mime || (ext === ".pdf" ? "application/pdf" : ext === ".mp4" ? "video/mp4" : (ext === ".ogg" || ext === ".opus") ? "audio/ogg" : ext === ".mp3" ? "audio/mpeg" : "application/octet-stream");
      const kind = effectiveMime.startsWith("image/")
        ? "image"
        : effectiveMime.startsWith("video/")
          ? "video"
          : effectiveMime.startsWith("audio/")
            ? "audio"
            : "document";
      const caption = (state.waDraft || "").trim();
      const nowShort = formatNowClock().slice(0, 5);
      localMsg = {
        id: `local-${Date.now()}`,
        dir: "out",
        body: caption,
        time: nowShort,
        attachmentKind: kind,
        mediaMimetype: effectiveMime,
        mediaFilename: file.name,
        mediaUrl: dataUrl,
        isVoiceNote: kind === "audio",
      };
      thread.messages.push(localMsg);
      thread.time = nowShort;
      state.waDraft = "";

      if (state.erpConnected && rawB64) {
        if (!thread.linked && !thread.partnerId) {
          thread.messages = thread.messages.filter((m) => m.id !== localMsg.id);
          showToast(t("waUnlinkedNote"));
          return;
        }
        const sessErpId = Number(thread.sessionErpId || (state.waSessions.find((s) => s.id === thread.sessionId) || {}).erpId || 0);
        const threadKey = thread.partnerId ? String(thread.partnerId) : thread.id;
        const rpcParams = {
          thread_key: threadKey,
          filename: file.name,
          mimetype: effectiveMime,
          data_base64: rawB64,
          caption,
          template_family: "order_ready",
          session_id: sessErpId || false,
        };
        let rpcRes;
        let payloadResult = null;
        if (mobileSessionToken) {
          rpcRes = await callMobileBridge("send_wa_media", rpcParams);
          if (rpcRes.ok) {
            const bridgeData = rpcRes.data || {};
            const ws = bridgeData.workspace || {};
            payloadResult = {
              whatsapp_media_result: bridgeData.whatsapp_media_result || ws.whatsapp_media_result || null,
              whatsapp_data: ws.whatsapp_data || bridgeData.whatsapp_data || null,
            };
          }
        } else {
          rpcRes = await callOdooKw(
            "alter3d.user.dashboard",
            "rpc_send_whatsapp_media",
            [],
            rpcParams
          );
          if (rpcRes.ok) {
            payloadResult = rpcRes.result || null;
          }
        }
        if (!rpcRes || !rpcRes.ok) {
          thread.messages = thread.messages.filter((m) => m.id !== localMsg.id);
          const serverErr = String((rpcRes && (rpcRes.error || rpcRes.reason)) || "").trim();
          const isUnlinkedErr = /link this whatsapp contact|unlinked|non li[eé]/i.test(serverErr);
          if (isUnlinkedErr) {
            showToast(t("waUnlinkedNote"));
          } else if (serverErr && !["rpc_error", "network", "offline", "standalone"].includes(serverErr)) {
            showToast(serverErr);
          } else {
            showToast(t("waMediaInvalid"));
          }
          return;
        }
        if (payloadResult && payloadResult.whatsapp_media_result) {
          const mr = payloadResult.whatsapp_media_result;
          if (Number(mr.message_id) > 0) {
            localMsg.erpId = Number(mr.message_id);
            localMsg.id = Number(mr.message_id);
          }
          if (mr.media_url) {
            const safeUrl = resolveSafeMediaUrl(mr.media_url);
            if (safeUrl) localMsg.mediaUrl = safeUrl;
          }
        }
        if (payloadResult && payloadResult.whatsapp_data) {
          applyMobileBundle({ whatsapp: { can_view_whatsapp: true, whatsapp_data: payloadResult.whatsapp_data } });
        }
      }
      showToast(t("waMediaSent"));
    } catch (err) {
      if (localMsg) {
        thread.messages = thread.messages.filter((m) => m.id !== localMsg.id);
      }
      showToast((err && err.message && err.message !== "read_error") ? err.message : t("waMediaInvalid"));
    } finally {
      state.waMediaSending = false;
      render();
    }
  }

  async function handleMobileWaOutboundDecision(msgId, approve) {
    const mid = Number(msgId || 0);
    if (!mid || state.waApprovingId) return;
    state.waApprovingId = mid;
    render();
    try {
      const res = await callMobileBridge(approve ? "approve_wa_outbound" : "cancel_wa_outbound", {
        message_id: mid,
      });
      const bridgeData = (res && res.data) || {};
      if (res && res.ok && bridgeData.bundle) {
        applyMobileBundle(bridgeData.bundle);
        showToast(
          approve
            ? (state.lang === "fr" ? "PDF approuvé et envoyé sur WhatsApp." : "PDF approved and dispatched on WhatsApp.")
            : (state.lang === "fr" ? "Envoi PDF WhatsApp annulé." : "Outbound WhatsApp PDF cancelled.")
        );
      } else {
        showToast((res && res.error) || bridgeData.error || (state.lang === "fr" ? "Action refusée." : "Action refused."));
      }
    } catch (_err) {
      showToast(state.lang === "fr" ? "Erreur réseau." : "Network error.");
    } finally {
      state.waApprovingId = 0;
      render();
    }
  }

  function renderWhatsAppAndVoice() {
    const liveMode = hasLiveConnectedSession();
    const allLineThreads = getFilteredWaThreads(false);
    const unreadThreadCount = allLineThreads.filter((th) => Number(th.unread) > 0).length;
    const filteredThreads = getFilteredWaThreads(true);
    const activeThread =
      state.waThreads.find((th) => th.id === state.waActiveThreadId) ||
      filteredThreads[0] ||
      null;
    const showingChat = state.waMobilePane === "chat" && Boolean(activeThread);
    const threadsListEl = el(
      "div",
      { className: "wa-threads-list", "data-testid": "wa-threads-list" },
      buildWaThreadRows(filteredThreads, activeThread)
    );

    const mediaFileInput = el("input", {
      type: "file",
      accept: "image/png,image/jpeg,image/webp,image/gif,video/mp4,audio/ogg,audio/mpeg,audio/mp4,application/pdf,.3mf,.stl",
      style: "display:none;",
      "data-testid": "wa-media-file-input",
      onChange: (ev) => {
        const file = ev.target.files && ev.target.files[0];
        ev.target.value = "";
        if (file && activeThread) {
          sendWhatsAppMediaFile(activeThread, file);
        }
      },
    });

    const activeContact = activeThread ? resolveWaContactDisplay(activeThread) : null;
    const activeQuotes = activeThread && Array.isArray(activeThread.quotes) ? activeThread.quotes : [];

    const waFrame = el(
      "section",
      { className: "wa-frame", "data-testid": "wa-mobile-inbox", "data-wa-pane": showingChat ? "chat" : "list" },
      !showingChat
        ? [
            el(
              "header",
              { className: "wa-header" },
              el(
                "div",
                { className: "wa-brand" },
                el("span", { className: "wa-badge", "aria-hidden": "true" }, iconSvg("whatsapp", 16)),
                el(
                  "div",
                  null,
                  el("h2", { "data-testid": "wa-discussions-title" }, t("waTitle")),
                  el("small", null, t("waLinesSubtitle"))
                )
              ),
              el(
                "div",
                { className: "wa-header-actions" },
                el(
                  "button",
                  {
                    type: "button",
                    className: "wa-hdr-btn",
                    "data-testid": "wa-sync-btn",
                    "aria-label": t("waSyncNow"),
                    disabled: state.waSyncing ? "disabled" : undefined,
                    onClick: () => {
                      syncMobileWhatsappNow(0);
                    },
                  },
                  el("span", null, state.waSyncing ? t("waSyncingBtn") : t("waSyncShort"))
                ),
                el(
                  "button",
                  {
                    type: "button",
                    className: "wa-hdr-btn",
                    "data-testid": "wa-settings-btn",
                    "aria-label": t("waSettingsTitle"),
                    onClick: () => {
                      lastOverlayOpenerTestId = "wa-settings-btn";
                      state.waSettingsOpen = true;
                      syncWaParametersFromErp();
                      render();
                    },
                  },
                  iconSvg("gear", 14),
                  el("span", null, t("waSettingsBtn"))
                ),
                el(
                  "button",
                  {
                    type: "button",
                    className: "wa-hdr-btn",
                    "data-testid": "wa-open-qr-btn",
                    "aria-label": t("waQrTitle"),
                    onClick: () => {
                      lastOverlayOpenerTestId = "wa-open-qr-btn";
                      state.waQrSessionId = (state.waSessions[1] && state.waSessions[1].id) || "chahine";
                      render();
                    },
                  },
                  "QR"
                )
              )
            ),
            el(
              "div",
              { className: "wa-search-bar" },
              el(
                "div",
                { className: "wa-search-pill" },
                iconSvg("search", 15),
                el("input", {
                  type: "search",
                  className: "wa-search-input",
                  "data-testid": "wa-search-input",
                  "aria-label": t("waSearchPh"),
                  placeholder: t("waSearchPh"),
                  value: state.waSearch,
                  onInput: (ev) => {
                    state.waSearch = ev.target.value;
                    threadsListEl.replaceChildren(...buildWaThreadRows(getFilteredWaThreads(true), activeThread));
                  },
                })
              )
            ),
            el(
              "div",
              { className: "wa-filter-chips", role: "tablist", "aria-label": t("waTitle") },
              el(
                "button",
                {
                  type: "button",
                  role: "tab",
                  "aria-selected": state.waReadFilter === "all" ? "true" : "false",
                  className: state.waReadFilter === "all" ? "wa-chip is-active" : "wa-chip",
                  "data-testid": "wa-filter-all",
                  onClick: () => { state.waReadFilter = "all"; render(); },
                },
                t("waFilterAll")
              ),
              el(
                "button",
                {
                  type: "button",
                  role: "tab",
                  "aria-selected": state.waReadFilter === "unread" ? "true" : "false",
                  className: state.waReadFilter === "unread" ? "wa-chip is-active" : "wa-chip",
                  "data-testid": "wa-filter-unread",
                  onClick: () => { state.waReadFilter = "unread"; render(); },
                },
                el("span", null, t("waFilterUnread")),
                unreadThreadCount > 0 ? el("span", { className: "wa-chip-count" }, String(unreadThreadCount)) : null
              ),
              el(
                "button",
                {
                  type: "button",
                  role: "tab",
                  "aria-selected": state.waReadFilter === "contacts" ? "true" : "false",
                  className: state.waReadFilter === "contacts" ? "wa-chip is-active" : "wa-chip",
                  "data-testid": "wa-filter-contacts",
                  onClick: () => { state.waReadFilter = "contacts"; render(); },
                },
                el("span", null, state.lang === "fr" ? "Contacts" : "Contacts"),
                state.waContacts.length > 0 ? el("span", { className: "wa-chip-count" }, String(state.waContacts.length)) : null
              )
            ),
            el(
              "div",
              { className: "wa-lines-strip" },
              el(
                "button",
                {
                  type: "button",
                  className: state.waLineFilter === "all" ? "wa-line-pill is-active" : "wa-line-pill",
                  onClick: () => { state.waLineFilter = "all"; render(); },
                },
                t("waAllLines")
              ),
              state.waSessions.map((s) =>
                el(
                  "button",
                  {
                    type: "button",
                    className:
                      `wa-line-pill ${s.state === "qr_pending" ? "is-qr" : s.state === "connected" ? "" : "is-off"}` +
                      (state.waLineFilter === s.id ? " is-active" : ""),
                    "data-testid": `wa-session-${s.id}`,
                    onClick: () => {
                      if (s.state === "qr_pending") {
                        lastOverlayOpenerTestId = `wa-session-${s.id}`;
                        state.waQrSessionId = s.id;
                      } else {
                        state.waLineFilter = state.waLineFilter === s.id ? "all" : s.id;
                      }
                      render();
                    },
                  },
                  el("span", { className: "wa-line-dot" }),
                  el("span", null, `${s.label} ${s.phone}`.trim()),
                  el("small", null, `· ${s.state === "connected" ? t("waConnected") : t("waScanQr")}`)
                )
              )
            ),
            el(
              "div",
              { className: "wa-filter-banner", "data-testid": "wa-filter-banner" },
              el("span", null, state.waReadFilter === "contacts" ? (state.lang === "fr" ? "Contacts WhatsApp Business" : "WhatsApp Business Contacts") : (liveMode ? t("waLiveFilterBanner") : t("waSimFilterBanner"))),
              el("span", { className: "mono" }, `${state.waReadFilter === "contacts" ? state.waContacts.length : filteredThreads.length}`)
            ),
            state.waLeadFunnel && state.waLeadFunnel.new_leads !== undefined
              ? el(
                  "div",
                  { className: "mobile-wa-funnel-pills", "data-testid": "mobile-wa-funnel-pills" },
                  el("span", { className: "mobile-funnel-pill" }, el("small", null, state.lang === "fr" ? "Leads 30j" : "Leads 30d"), el("strong", null, String(state.waLeadFunnel.new_leads || 0))),
                  el("span", { className: "mobile-funnel-pill" }, el("small", null, state.lang === "fr" ? "Fiches" : "Validated"), el("strong", null, `${state.waLeadFunnel.validated_count || 0} (${state.waLeadFunnel.validation_pct || 0}%)`)),
                  el("span", { className: "mobile-funnel-pill" }, el("small", null, state.lang === "fr" ? "Devis" : "Quotes"), el("strong", null, String(state.waLeadFunnel.quotes_count || 0))),
                  el("span", { className: "mobile-funnel-pill" }, el("small", null, state.lang === "fr" ? "Ventes" : "Sales"), el("strong", null, String(state.waLeadFunnel.confirmed_sales_count || 0)))
                )
              : null,
            state.waPendingApprovals && state.waPendingApprovals.length
              ? el(
                  "div",
                  { className: "mobile-wa-pending-box", "data-testid": "mobile-wa-pending-approvals" },
                  state.waPendingApprovals.slice(0, 4).map((pa) =>
                    el(
                      "div",
                      { className: "mobile-wa-pending-card", "data-testid": `mobile-wa-pending-${pa.id}` },
                      el(
                        "div",
                        { className: "mobile-wa-pending-meta" },
                        el("strong", null, pa.partner_name || "Client"),
                        el("small", null, `${pa.filename || "PDF"}${pa.sale_order_name ? ` · ${pa.sale_order_name}` : ""}${pa.bon_livraison_ref ? ` · ${pa.bon_livraison_ref}` : ""}`)
                      ),
                      state.waCanApproveOutbound
                        ? el(
                            "div",
                            { className: "mobile-wa-pending-actions" },
                            el(
                              "button",
                              {
                                type: "button",
                                className: "wa-btn",
                                "data-testid": `mobile-wa-approve-${pa.id}`,
                                disabled: state.waApprovingId === pa.id,
                                onClick: () => handleMobileWaOutboundDecision(pa.id, true),
                              },
                              state.lang === "fr" ? "✓ Approuver & Envoyer" : "✓ Approve & Send"
                            ),
                            el(
                              "button",
                              {
                                type: "button",
                                className: "wa-btn is-outline",
                                "data-testid": `mobile-wa-cancel-${pa.id}`,
                                disabled: state.waApprovingId === pa.id,
                                onClick: () => handleMobileWaOutboundDecision(pa.id, false),
                              },
                              state.lang === "fr" ? "✕ Annuler" : "✕ Cancel"
                            )
                          )
                        : null
                    )
                  )
                )
              : null,
            state.waReadFilter === "contacts"
              ? el(
                  "div",
                  { className: "wa-threads-list", "data-testid": "wa-contacts-list" },
                  (() => {
                    const q = String(state.waSearch || "").trim().toLowerCase();
                    const visibleContacts = state.waContacts.filter((ct) => !q || `${ct.name} ${ct.phoneDisplay}`.toLowerCase().includes(q));
                    if (!visibleContacts.length) {
                      return [el("div", { className: "wa-empty-note" }, state.lang === "fr" ? "Aucun contact WhatsApp synchronisé." : "No synced WhatsApp contacts.")];
                    }
                    const activeLidThread = state.waThreads.find(
                      (th) => th.id === state.waActiveThreadId && th.isUnlinkedLid && (th.unlinkedLidMessageId > 0 || (th.messages && th.messages[0] && Number(th.messages[0].erpId) > 0))
                    );
                    const unlinkedLidThread = activeLidThread || state.waThreads.find(
                      (th) => th.isUnlinkedLid && (th.unlinkedLidMessageId > 0 || (th.messages && th.messages[0] && Number(th.messages[0].erpId) > 0))
                    );
                    return visibleContacts.map((ct) =>
                      el(
                        "div",
                        { className: "wa-thread-row", "data-testid": `wa-contact-row-${ct.id}` },
                        el(
                          "div",
                          { className: "wa-thread-main" },
                          el("strong", null, ct.name),
                          el("small", null, ct.phoneDisplay || (state.lang === "fr" ? "Numéro synchronisé" : "Synced number"))
                        ),
                        unlinkedLidThread
                          ? el(
                              "button",
                              {
                                type: "button",
                                className: "wa-hdr-btn",
                                "data-testid": `wa-link-lid-contact-${ct.id}`,
                                onClick: async () => {
                                  const msgId = Number(unlinkedLidThread.unlinkedLidMessageId || (unlinkedLidThread.messages && unlinkedLidThread.messages[0] && unlinkedLidThread.messages[0].erpId) || 0);
                                  if (!msgId || !ct.id) return;
                                  try {
                                    const res = await callMobileBridge("link_wa_lid_contact", {
                                      message_id: msgId,
                                      contact_id: ct.id,
                                    });
                                    const bridgeData = (res && res.data) || {};
                                    if (res && res.ok && bridgeData.bundle) {
                                      applyMobileBundle(bridgeData.bundle);
                                      state.waReadFilter = "all";
                                      showToast(state.lang === "fr" ? "Contact LID associé." : "LID contact linked.");
                                      render();
                                    }
                                  } catch (_err) {
                                    showToast(state.lang === "fr" ? "Association impossible." : "Unable to link contact.");
                                  }
                                },
                              },
                              state.lang === "fr" ? "Associer LID" : "Link LID"
                            )
                          : null
                      )
                    );
                  })()
                )
              : threadsListEl,
          ]
        : [
            el(
              "header",
              { className: "wa-chat-head" },
              el(
                "div",
                { className: "wa-chat-head-left" },
                el(
                  "button",
                  {
                    type: "button",
                    className: "wa-chat-back-btn",
                    "data-testid": "wa-chat-back-btn",
                    "aria-label": t("backBtn"),
                    onClick: () => performGoBack(),
                  },
                  iconSvg("back", 16)
                ),
                buildWaAvatarNode(activeContact),
                el(
                  "div",
                  { className: "wa-chat-head-info" },
                  el("h3", { "data-testid": "wa-active-contact-name" }, activeContact.displayName),
                  activeContact.secondaryPhone ? el("small", null, activeContact.secondaryPhone) : null
                )
              ),
              el(
                "button",
                {
                  type: "button",
                  className: "wa-hdr-btn",
                  "data-testid": "wa-settings-btn",
                  "aria-label": t("waSettingsTitle"),
                  onClick: () => {
                    lastOverlayOpenerTestId = "wa-settings-btn";
                    state.waSettingsOpen = true;
                    syncWaParametersFromErp();
                    render();
                  },
                },
                iconSvg("gear", 14)
              )
            ),
            el(
              "div",
              { className: "wa-chat-canvas", "data-testid": "wa-chat-canvas" },
              activeThread.messages.map((m) => {
                const mediaNode = renderWaBubbleMedia(m);
                const cleanBody = cleanWaMessageText(m.body || "");
                const fallbackLabel = !mediaNode && !cleanBody ? t("waMediaDoc") : "";
                const isPendingApp = m.state === "pending_approval";
                return el(
                  "div",
                  { className: m.dir === "out" ? "wa-bubble is-out" : "wa-bubble" },
                  mediaNode,
                  cleanBody ? el("div", null, cleanBody) : fallbackLabel ? el("div", null, fallbackLabel) : null,
                  isPendingApp
                    ? el(
                        "div",
                        { className: "mobile-wa-bubble-gate", "data-testid": `mobile-wa-bubble-pending-${m.erpId || m.id}` },
                        el("small", { className: "mobile-pending-pill" }, state.lang === "fr" ? "En attente d'approbation" : "Pending approval"),
                        state.waCanApproveOutbound && Number(m.erpId) > 0
                          ? el(
                              "div",
                              { className: "mobile-wa-pending-actions" },
                              el(
                                "button",
                                {
                                  type: "button",
                                  className: "wa-btn",
                                  disabled: state.waApprovingId === Number(m.erpId),
                                  onClick: () => handleMobileWaOutboundDecision(m.erpId, true),
                                },
                                state.lang === "fr" ? "✓ Approuver & Envoyer" : "✓ Approve & Send"
                              ),
                              el(
                                "button",
                                {
                                  type: "button",
                                  className: "wa-btn is-outline",
                                  disabled: state.waApprovingId === Number(m.erpId),
                                  onClick: () => handleMobileWaOutboundDecision(m.erpId, false),
                                },
                                state.lang === "fr" ? "✕ Annuler" : "✕ Cancel"
                              )
                            )
                          : null
                      )
                    : null,
                  el("span", { className: "wa-bubble-time" }, m.dir === "out" && !isPendingApp ? `${m.time} ✓✓` : m.time)
                );
              })
            ),
            el(
              "div",
              { className: "wa-actions-bar" },
              !activeThread.linked
                ? el("div", { className: "wa-unlinked-note" }, t("waUnlinkedNote"))
                : [
                    activeQuotes.length
                      ? el(
                          "select",
                          {
                            className: "wa-quote-select",
                            "aria-label": t("waSendQuotePdf"),
                            value: state.waSelectedQuote || (typeof activeQuotes[0] === "object" ? String(activeQuotes[0].id || activeQuotes[0].label) : activeQuotes[0]) || "",
                            onChange: (ev) => { state.waSelectedQuote = ev.target.value; },
                          },
                          activeQuotes.map((q) => {
                            const val = typeof q === "object" ? String(q.id || q.label) : q;
                            const lbl = typeof q === "object" ? q.label : q;
                            return el("option", { value: val }, lbl);
                          })
                        )
                      : null,
                    activeQuotes.length
                      ? el(
                          "button",
                          {
                            type: "button",
                            className: "wa-btn",
                            "data-testid": "wa-send-devis-btn",
                            onClick: async () => {
                              const rawVal = state.waSelectedQuote || (typeof activeQuotes[0] === "object" ? String(activeQuotes[0].id || activeQuotes[0].label) : activeQuotes[0]);
                              const matched = activeQuotes.find((q) => (typeof q === "object" ? String(q.id || q.label) : q) === rawVal) || activeQuotes[0];
                              if (!matched) return;
                              const quoteLbl = typeof matched === "object" ? matched.label : matched;
                              const saleOrderId = typeof matched === "object" ? Number(matched.id || 0) : 0;
                              activeThread.messages.push({
                                id: `pdf-${Date.now()}`,
                                dir: "out",
                                attachmentKind: "pdf_a4",
                                pdf: `${quoteLbl.split(" ")[0]}.pdf`,
                                mediaFilename: `${quoteLbl.split(" ")[0]}.pdf`,
                                body: quoteLbl,
                                time: formatNowClock().slice(0, 5),
                              });
                              if (state.erpConnected && saleOrderId > 0) {
                                const sessErpId = Number(activeThread.sessionErpId || (state.waSessions.find((s) => s.id === activeThread.sessionId) || {}).erpId || 0);
                                await callMobileBridge("send_devis_wa", {
                                  sale_order_id: saleOrderId,
                                  session_id: sessErpId || false,
                                });
                              }
                              showToast(t("toastDevisSent"));
                              render();
                            },
                          },
                          t("waSendQuotePdf")
                        )
                      : null,
                    el(
                      "button",
                      {
                        type: "button",
                        className: "wa-btn is-outline",
                        onClick: () => {
                          state.waDraft = t("waReadyTemplate");
                          render();
                        },
                      },
                      t("waReadyUpdate")
                    ),
                  ]
            ),
            el(
              "form",
              {
                className: "wa-composer",
                onSubmit: async (ev) => {
                  ev.preventDefault();
                  const txt = state.waDraft.trim();
                  if (!txt) return;
                  await submitWaReplyText(activeThread, txt);
                  render();
                },
              },
              mediaFileInput,
              el(
                "button",
                {
                  type: "button",
                  className: "wa-attach-btn",
                  "data-testid": "wa-attach-btn",
                  "aria-label": t("waAttachMedia"),
                  title: t("waAttachMedia"),
                  disabled: state.waMediaSending,
                  onClick: () => { mediaFileInput.click(); },
                },
                iconSvg("paperclip", 17)
              ),
              el("input", {
                type: "text",
                "data-testid": "wa-composer-input",
                "data-focus-key": "wa-composer-input",
                "aria-label": t("waTypePh"),
                placeholder: t("waTypePh"),
                value: state.waDraft,
                onInput: (ev) => { state.waDraft = ev.target.value; },
              }),
              el(
                "button",
                {
                  type: "submit",
                  className: "wa-btn",
                  "data-testid": "wa-send-btn",
                  disabled: state.waMediaSending,
                },
                iconSvg("send", 14),
                el("span", null, t("waSend"))
              )
            ),
          ]
    );

    const voiceBars = [];
    for (let i = 0; i < 10; i++) {
      const h = state.voiceRecording ? 4 + ((i * 5 + state.voiceElapsed * 3) % 12) : 4 + (i % 3) * 3;
      voiceBars.push(el("span", { className: "voice-bar", style: `height:${h}px;` }));
    }

    const voiceLabelSpan = el(
      "span",
      null,
      state.voiceRecording
        ? `${t("voiceStop")} 00:${String(state.voiceElapsed).padStart(2, "0")}`
        : t("voiceIdle")
    );
    const voiceBarsWrap = el("span", { className: "voice-bars" }, voiceBars);

    const teamVoiceCard = el(
      "section",
      { className: "rb-card", "data-testid": "team-voice-card" },
      el(
        "div",
        { className: "rb-card-head" },
        el(
          "div",
          null,
          el("h2", { className: "rb-card-title" }, t("teamVoiceTitle")),
          el("p", { className: "rb-card-sub" }, t("teamVoiceSub"))
        )
      ),
      el(
        "div",
        { className: "voice-pill-row" },
        el(
          "select",
          {
            className: "field-select",
            style: "flex:1 1 150px;",
            "data-testid": "voice-recipient-select",
            value: state.voiceRecipient,
            onChange: (ev) => { state.voiceRecipient = ev.target.value; },
          },
          getActiveTeamRecipients().map((r) => el("option", { value: r.key }, getRecipientLabel(r)))
        ),
        el(
          "button",
          {
            type: "button",
            className: state.voiceRecording ? "voice-pill-btn is-active" : "voice-pill-btn",
            "data-testid": "voice-pill-btn",
            disabled: Boolean(state.memoSending),
            onClick: () => {
              if (state.memoSending) return;
              if (state.voiceRecording) {
                const elapsed = Math.max(1, Number(state.voiceElapsed || 1));
                state.voiceRecording = false;
                state.voiceElapsed = 0;
                if (voiceInterval) {
                  window.clearInterval(voiceInterval);
                  voiceInterval = 0;
                }
                // SEC17-R20-L2 / WEB-APP-SYNC-01: keep voice timer stop as an unsent local draft
                // matching Web ERP onVoiceMemoStop; never auto-post placeholder text to real Discuss.
                const existingDraft = String(state.memoDraft || "").trim();
                const draftText = existingDraft
                  ? `${state.lang === "fr" ? `Mémo vocal atelier (${elapsed}s) : ` : `Workshop voice memo (${elapsed}s): `}${existingDraft}`
                  : (state.lang === "fr"
                    ? `Mémo vocal atelier (${elapsed}s) — vérifier les commandes`
                    : `Workshop voice memo (${elapsed}s) — check active orders`);
                state.memoDraft = draftText;
                render();
                const memoInput = document.querySelector(".memo-input");
                if (memoInput && typeof memoInput.focus === "function") {
                  memoInput.focus();
                }
              } else {
                state.voiceRecording = true;
                state.voiceElapsed = 0;
                if (voiceInterval) window.clearInterval(voiceInterval);
                voiceInterval = window.setInterval(() => {
                  if (!state.voiceRecording) return;
                  state.voiceElapsed += 1;
                  if (voiceLabelSpan.isConnected) {
                    voiceLabelSpan.textContent = `${t("voiceStop")} 00:${String(state.voiceElapsed).padStart(2, "0")}`;
                    Array.from(voiceBarsWrap.children).forEach((bar, i) => {
                      bar.style.height = `${4 + ((i * 5 + state.voiceElapsed * 3) % 12)}px`;
                    });
                  }
                }, 1000);
                render();
              }
            },
          },
          voiceBarsWrap,
          voiceLabelSpan
        )
      ),
      el(
        "div",
        { className: "voice-chips" },
        (INSTRUCTION_CHIPS[state.lang] || INSTRUCTION_CHIPS.en).map((ch) =>
          el(
            "button",
            {
              type: "button",
              className: "chip-btn",
              disabled: Boolean(state.memoSending),
              onClick: () => {
                if (state.memoSending) return;
                state.memoDraft = ch.text;
                render();
              },
            },
            ch.label
          )
        )
      ),
      el(
        "form",
        {
          className: "memo-form",
          onSubmit: async (ev) => {
            ev.preventDefault();
            if (state.memoSending) return;
            await submitTeamMemo(state.memoDraft, 0);
          },
        },
        el("input", {
          type: "text",
          className: "memo-input",
          placeholder: t("memoPlaceholder"),
          value: state.memoDraft,
          disabled: Boolean(state.memoSending),
          onInput: (ev) => { state.memoDraft = ev.target.value; },
        }),
        el(
          "button",
          {
            type: "submit",
            className: "primary-btn",
            "data-testid": "memo-send-btn",
            disabled: Boolean(state.memoSending),
          },
          t("memoSend")
        )
      ),
      el(
        "div",
        { className: "memo-list" },
        state.memos.slice(0, 4).map((m) =>
          el(
            "div",
            { className: "memo-item" },
            el(
              "div",
              { className: "memo-item-meta" },
              el("span", null, m.to || (state.lang === "fr" ? m.toFr : m.toEn)),
              el("span", { className: "mono" }, m.time)
            ),
            el("div", null, m.text || (state.lang === "fr" ? m.textFr : m.textEn)),
            m.proposalId > 0
              ? el(
                  "div",
                  { className: "wa-inline-actions", style: "margin-top:6px;display:flex;gap:8px;align-items:center;" },
                  m.proposalState === "pending"
                    ? [
                        el(
                          "button",
                          {
                            type: "button",
                            className: "primary-btn",
                            "data-testid": `mobile-ai-approve-${m.proposalId}`,
                            onClick: async () => {
                              try {
                                const dRes = await callMobileBridge("decide_ai_proposal", {
                                  proposal_id: m.proposalId,
                                  decision: "approve",
                                });
                                if (dRes && dRes.ok) {
                                  m.proposalState = "approved";
                                  showToast(state.lang === "fr" ? "Proposition approuvée" : "Proposal approved");
                                  render();
                                } else {
                                  showToast(state.lang === "fr" ? "Validation refusée" : "Approval refused");
                                }
                              } catch (_e) {
                                showToast(state.lang === "fr" ? "Erreur validation proposition" : "Proposal approval failed");
                              }
                            },
                          },
                          state.lang === "fr" ? "Approuver" : "Approve"
                        ),
                        el(
                          "button",
                          {
                            type: "button",
                            className: "ghost-btn",
                            "data-testid": `mobile-ai-reject-${m.proposalId}`,
                            onClick: async () => {
                              try {
                                const dRes = await callMobileBridge("decide_ai_proposal", {
                                  proposal_id: m.proposalId,
                                  decision: "reject",
                                });
                                if (dRes && dRes.ok) {
                                  m.proposalState = "rejected";
                                  showToast(state.lang === "fr" ? "Proposition rejetée" : "Proposal rejected");
                                  render();
                                } else {
                                  showToast(state.lang === "fr" ? "Rejet refusé" : "Rejection refused");
                                }
                              } catch (_e) {
                                showToast(state.lang === "fr" ? "Erreur rejet proposition" : "Proposal reject failed");
                              }
                            },
                          },
                          state.lang === "fr" ? "Rejeter" : "Reject"
                        ),
                      ]
                    : el(
                        "span",
                        { className: "mono" },
                        m.proposalState === "approved"
                          ? (state.lang === "fr" ? "Approuvée" : "Approved")
                          : (state.lang === "fr" ? "Rejetée" : "Rejected")
                      )
                )
              : null
          )
        )
      )
    );

    return el("div", { className: "screen-stack" }, waFrame, teamVoiceCard);
  }

  // ---------------------------------------------------------------------------
  // Studio Screen (Clients + Launch Tickets, Molds & Pieces, Sales & Stock, Yalidine)
  // ---------------------------------------------------------------------------
  function ticketStatusLabel(status) {
    const s = String(status || "").toLowerCase();
    if (s === "available" || s === "active") return t("ticketStatusAvailable");
    if (s === "reserved") return t("ticketStatusReserved");
    if (s === "redeemed") return t("ticketStatusRedeemed");
    if (s === "expired") return t("ticketStatusExpired");
    return t("ticketStatusInactive");
  }

  async function triggerMobileBlGate(blId, operation) {
    const idInt = Number(blId || 0);
    if (!idInt || state.blBusyId) return;
    state.blBusyId = idInt;
    render();
    try {
      const res = await callMobileBridge("bl_gate_action", { bl_id: idInt, operation });
      const bridgeData = (res && res.data) || {};
      if (res && res.ok && bridgeData.bundle) {
        applyMobileBundle(bridgeData.bundle);
        showToast(state.lang === "fr" ? "Bon de Livraison mis à jour." : "Delivery note updated.");
      } else {
        showToast((res && res.error) || bridgeData.error || (state.lang === "fr" ? "Condition BL non remplie." : "BL gate requirement not met."));
      }
    } catch (_err) {
      showToast(state.lang === "fr" ? "Erreur réseau." : "Network error.");
    } finally {
      state.blBusyId = 0;
      render();
    }
  }

  async function submitMobileExpense(ev) {
    ev.preventDefault();
    if (state.expSaving || !state.canViewFinancial) return;
    const amt = Number(state.expAmount || 0);
    if (!Number.isFinite(amt) || amt <= 0) {
      showToast(state.lang === "fr" ? "Saisissez un montant valide en DA." : "Enter a valid DZD amount.");
      return;
    }
    state.expSaving = true;
    render();
    try {
      const res = await callMobileBridge("create_expense", {
        category_id: Number(state.expCategoryId || 0),
        journal_id: Number(state.expJournalId || 0),
        amount: amt,
        spread_months: state.expSpreadMonths || "1",
        description: state.expDesc || "",
        receipt_base64: state.expReceiptB64 || "",
        receipt_filename: state.expReceiptName || "",
      });
      const bridgeData = (res && res.data) || {};
      if (res && res.ok && bridgeData.bundle) {
        applyMobileBundle(bridgeData.bundle);
        state.expAmount = "";
        state.expDesc = "";
        state.expReceiptB64 = "";
        state.expReceiptName = "";
        showToast(state.lang === "fr" ? "Dépense enregistrée avec succès." : "Expense recorded.");
      } else {
        showToast((res && res.error) || bridgeData.error || (state.lang === "fr" ? "Échec d'enregistrement." : "Unable to save expense."));
      }
    } catch (_err) {
      showToast(state.lang === "fr" ? "Erreur réseau." : "Network error.");
    } finally {
      state.expSaving = false;
      render();
    }
  }

  function renderWorkshop() {
    const fr = state.lang === "fr";
    const tabDefs = [
      { key: "all", label: t("tabAll") },
      { key: "products", label: t("tabProducts") },
      { key: "clients", label: t("tabClients") },
      { key: "molds", label: t("tabMolds") },
      { key: "sales_stock", label: t("tabSalesStock") },
      { key: "bons_livraison", label: fr ? "Bons BL" : "Delivery Notes" },
    ];
    if (state.canPurchasing || !state.erpConnected) {
      tabDefs.push({ key: "purchases", label: fr ? "Achats" : "Purchases" });
    }
    if (state.canViewFinancial) {
      tabDefs.push({ key: "expenses", label: fr ? "Dépenses" : "Expenses" });
    }
    tabDefs.push({ key: "shipping", label: t("tabShipping") });
    const subtabs = el(
      "div",
      { className: "subtab-bar", role: "tablist", "aria-label": t("navWorkshop") },
      tabDefs.map((tb) =>
        el(
          "button",
          {
            type: "button",
            role: "tab",
            "aria-selected": state.workshopTab === tb.key ? "true" : "false",
            className: state.workshopTab === tb.key ? "subtab-pill is-active" : "subtab-pill",
            "data-testid": `studio-tab-${tb.key}`,
            onClick: () => {
              if (state.workshopTab !== tb.key) {
                pushNavSnapshot();
                state.workshopTab = tb.key;
                render();
              }
            },
          },
          tb.label
        )
      )
    );

    const blocks = [subtabs];

    const useOfflineDemoWorkshop = !state.erpConnected && state.sessionStatus === "ok";

    if (state.workshopTab === "all" || state.workshopTab === "products") {
      const rawProducts = state.erpConnected
        ? (Array.isArray(state.products) ? state.products : [])
        : (Array.isArray(state.products) && state.products.length ? state.products : (useOfflineDemoWorkshop ? PRODUCTS_CATALOG_DEMO : []));
      const productsSrc = isLaylCompany() ? rawProducts : rawProducts.filter((pr) => !isCandleProduct(pr));
      const categories = getProductCategories();
      if (!categories.some((c) => c.key === state.productCategoryFilter)) {
        state.productCategoryFilter = "all";
      }
      const catLabelMap = new Map(categories.map((c) => [c.key, c.label]));
      const prodQuery = String(state.productSearch || "").trim().toLowerCase();
      const queryMatchedProducts = productsSrc.filter((pr) => {
        if (!prodQuery) return true;
        return `${pr.nameFr || ""} ${pr.nameEn || ""} ${pr.sku || ""}`.toLowerCase().includes(prodQuery);
      });
      const pillItems = categories.map((c) => ({
        key: c.key,
        label: c.label,
        count: c.key === "all"
          ? queryMatchedProducts.length
          : queryMatchedProducts.filter((pr) => pr.catalogType === c.key).length,
      }));
      const visibleProducts = state.productCategoryFilter === "all"
        ? queryMatchedProducts
        : queryMatchedProducts.filter((pr) => pr.catalogType === state.productCategoryFilter);

      const renderProductListNodes = (list) => {
        if (!productsSrc.length) {
          return [el("div", { className: "empty-state-box", "data-testid": "products-empty-state" }, emptyErpListText("noProductsState"))];
        }
        if (!list.length) {
          return [
            el(
              "div",
              { className: "empty-state-box", "data-testid": "products-filtered-empty" },
              el("div", null, t("noFilteredProductsState")),
              el(
                "button",
                {
                  type: "button",
                  className: "secondary-btn",
                  style: "margin-top:8px;",
                  onClick: () => {
                    state.productCategoryFilter = "all";
                    state.productSearch = "";
                    render();
                  },
                },
                t("resetFilterBtn")
              )
            ),
          ];
        }
        return list.map((pr) => {
          const isSelected = state.selectedProductId === pr.id;
          const catLbl = catLabelMap.get(pr.catalogType) || (fr ? "Atelier" : "Workshop");
          const titleTxt = cleanWorkshopLabel(fr ? (pr.nameFr || pr.nameEn) : (pr.nameEn || pr.nameFr));
          const stockTxt = pr.qtyAvailable === null || pr.qtyAvailable === undefined
            ? (fr ? "Sur devis" : "Service")
            : `${Math.round(Number(pr.qtyAvailable))} ${t("inStockLbl")}`;
          return el(
            "button",
            {
              type: "button",
              className: isSelected ? "yalidine-row is-selectable is-selected" : "yalidine-row is-selectable",
              "data-testid": `product-row-${pr.id}`,
              "aria-pressed": isSelected ? "true" : "false",
              onClick: () => {
                state.selectedProductId = isSelected ? "" : pr.id;
                render();
              },
            },
            el(
              "div",
              { className: "queue-info" },
              el("div", { className: "queue-title" }, titleTxt),
              el(
                "div",
                { className: "product-meta-row" },
                el("span", { className: "product-cat-chip" }, catLbl),
                pr.sku ? el("span", { className: "queue-sub mono", style: "margin-top:0;" }, pr.sku) : null,
                Number(pr.leadDays) > 0
                  ? el(
                      "span",
                      { className: "unit-badge", "data-testid": `product-days-${pr.id}` },
                      `${Number(pr.leadDays)} ${Number(pr.leadDays) === 1 ? t("dayUnit") : t("daysUnit")}`
                    )
                  : null
              )
            ),
            el(
              "div",
              { className: "shipment-right-col" },
              el("span", { className: "unit-badge", "data-testid": `product-price-${pr.id}` }, formatCleanDzd(pr.priceDzd)),
              el("span", { className: "queue-sub", style: "margin-top:0;" }, stockTxt)
            )
          );
        });
      };

      const productListEl = el("div", { className: "queue-list", "data-testid": "products-list" }, renderProductListNodes(visibleProducts));

      blocks.push(
        el(
          "section",
          { className: "rb-card", "data-testid": "products-catalog-card" },
          el(
            "div",
            { className: "rb-card-head" },
            el(
              "div",
              null,
              el("h2", { className: "rb-card-title" }, t("productsTitle")),
              el("p", { className: "rb-card-sub" }, t("productsSub"))
            ),
            el("span", { className: "unit-badge" }, String(visibleProducts.length))
          ),
          el(
            "div",
            { className: "rb-filter-toolbar" },
            el(
              "div",
              { className: "catalog-search-box" },
              iconSvg("search", 15),
              el("input", {
                type: "search",
                className: "catalog-search-input",
                "data-testid": "products-search-input",
                "data-focus-key": "products-search-input",
                "aria-label": t("productsSearchPh"),
                placeholder: t("productsSearchPh"),
                value: state.productSearch,
                onInput: (ev) => {
                  state.productSearch = ev.target.value;
                  render();
                },
              })
            )
          ),
          renderPillFilterBar({
            testId: "products-category-pill-bar",
            ariaLabel: t("productsTitle"),
            items: pillItems,
            activeKey: state.productCategoryFilter,
            onSelect: (key) => {
              state.productCategoryFilter = key;
              render();
            },
          }),
          productListEl
        )
      );
    }

    if (state.workshopTab === "all" || state.workshopTab === "clients") {
      const clientsSrc = state.erpConnected
        ? (Array.isArray(state.clients) ? state.clients : [])
        : (Array.isArray(state.clients) && state.clients.length ? state.clients : (useOfflineDemoWorkshop ? CLIENTS : []));
      blocks.push(
        el(
          "section",
          { className: "rb-card" },
          el(
            "div",
            { className: "rb-card-head" },
            el(
              "div",
              null,
              el("h2", { className: "rb-card-title" }, t("clientsTitle")),
              el("p", { className: "rb-card-sub" }, t("clientsSub"))
            ),
            el(
              "a",
              {
                className: "launch-link-btn",
                href: getValidatedLaunchUrl(),
                target: "_blank",
                rel: "noopener noreferrer",
                "data-testid": "clients-launch-link",
              },
              t("launchPageBtn")
            )
          ),
          el(
            "div",
            { className: "clients-square-grid", "data-testid": "clients-square-grid" },
            clientsSrc.length
              ? clientsSrc.map((c) => {
                  const tk = c.launchTicket && c.launchTicket.has_ticket !== false ? c.launchTicket : null;
                  const badgeCls = tk
                    ? `ticket-mini-badge ${tk.status === "redeemed" ? "is-redeemed" : (tk.status === "expired" || tk.status === "inactive") ? "is-expired" : ""}`
                    : "";
                  return el(
                    "button",
                    {
                      type: "button",
                      className: "client-square-card",
                      "data-testid": `client-card-${c.id}`,
                      onClick: () => {
                        lastOverlayOpenerTestId = `client-card-${c.id}`;
                        state.activeClientId = c.id;
                        render();
                        syncClientLaunchTicketFromErp(c);
                      },
                    },
                    el(
                      "div",
                      { className: "client-card-top" },
                      el("div", { className: "client-avatar-sq" }, c.initials),
                      tk ? el("span", { className: badgeCls }, `-${tk.percent}% · ${ticketStatusLabel(tk.status)}`) : null
                    ),
                    el(
                      "div",
                      null,
                      el("h3", { className: "client-name" }, c.name),
                      el("div", { className: "client-phone-light" }, c.phone)
                    ),
                    el(
                      "div",
                      { className: "client-foot" },
                      el("span", null, c.wilaya),
                      el("span", { className: "mono" }, `${c.orders} ${t("ordersLbl")}`)
                    )
                  );
                })
              : el(
                  "div",
                  { className: "empty-state-box", "data-testid": "clients-empty-state" },
                  emptyErpListText("noClientsConnectedState", "noClientsState")
                )
          )
        )
      );
    }

    if (state.workshopTab === "all" || state.workshopTab === "molds") {
      const moldsSrc = state.erpConnected
        ? (Array.isArray(state.moldsPieces) ? state.moldsPieces : [])
        : (Array.isArray(state.moldsPieces) && state.moldsPieces.length ? state.moldsPieces : (useOfflineDemoWorkshop ? MOLDS_PIECES : []));
      blocks.push(
        el(
          "section",
          { className: "rb-card" },
          el(
            "div",
            { className: "rb-card-head" },
            el(
              "div",
              null,
              el("h2", { className: "rb-card-title" }, t("moldsTitle")),
              el("p", { className: "rb-card-sub" }, t("moldsSub"))
            )
          ),
          moldsSrc.length
            ? el(
                "div",
                { className: "pieces-grid" },
                moldsSrc.map((mp) => {
                  const card = el(
                    "button",
                    {
                      type: "button",
                      className: "tilted-piece-card",
                      "data-testid": `tilted-piece-${mp.id}`,
                      onPointerMove: (ev) => {
                        if (isReducedMotion()) return;
                        const r = card.getBoundingClientRect();
                        const px = (ev.clientX - r.left) / Math.max(1, r.width);
                        const py = (ev.clientY - r.top) / Math.max(1, r.height);
                        const rx = ((0.5 - py) * 14).toFixed(1);
                        const ry = ((px - 0.5) * 14).toFixed(1);
                        card.style.transform = `perspective(600px) rotateX(${rx}deg) rotateY(${ry}deg) scale(1.02)`;
                      },
                      onPointerLeave: () => {
                        card.style.transform = "";
                      },
                      onClick: () => {
                        lastOverlayOpenerTestId = `tilted-piece-${mp.id}`;
                        state.tiltedModalPiece = mp;
                        render();
                      },
                    },
                    el(
                      "div",
                      { className: "tilted-piece-img-wrap" },
                      el("img", { src: mp.img, alt: state.lang === "fr" ? mp.titleFr : mp.title })
                    ),
                    el("div", { className: "tilted-piece-title" }, state.lang === "fr" ? mp.titleFr : mp.title),
                    el("div", { className: "tilted-piece-sub" }, mp.sub)
                  );
                  return card;
                })
              )
            : el("div", { className: "empty-state-box", "data-testid": "molds-empty-state" }, emptyErpListText("noMoldsState"))
        )
      );
    }

    if (state.workshopTab === "all" || state.workshopTab === "sales_stock") {
      const quotesSrc = state.erpConnected
        ? (Array.isArray(state.quotes) ? state.quotes : [])
        : (Array.isArray(state.quotes) && state.quotes.length ? state.quotes : (useOfflineDemoWorkshop ? SALES_QUOTES : []));
      const spoolsSrc = state.erpConnected
        ? (Array.isArray(state.spools) ? state.spools : [])
        : (Array.isArray(state.spools) && state.spools.length ? state.spools : (useOfflineDemoWorkshop ? OPEN_SPOOLS : []));
      const spoolQuery = String(state.spoolSearch || "").trim().toLowerCase();
      const dryCount = spoolsSrc.filter((sp) => spoolNeedsDrying(sp)).length;
      const baseSpools = spoolsSrc.filter((sp) => {
        if (state.spoolDryOnly && !spoolNeedsDrying(sp)) return false;
        if (!spoolQuery) return true;
        return `${sp.id || ""} ${sp.polymer || ""} ${sp.location || ""} ${sp.filamentBrand || ""}`.toLowerCase().includes(spoolQuery);
      });
      const spoolCats = getSpoolMaterialCategories().map((c) => ({
        key: c.key,
        label: c.label,
        count: c.key === "all"
          ? baseSpools.length
          : baseSpools.filter((sp) => resolveSpoolMaterialBucket(sp) === c.key).length,
      }));
      const visibleSpools = state.spoolMaterialFilter === "all"
        ? baseSpools
        : baseSpools.filter((sp) => resolveSpoolMaterialBucket(sp) === state.spoolMaterialFilter);

      blocks.push(
        el(
          "section",
          { className: "rb-card", "data-testid": "sales-quotes-card" },
          el(
            "div",
            { className: "rb-card-head" },
            el(
              "div",
              null,
              el("h2", { className: "rb-card-title" }, t("salesQuotesTitle")),
              el("p", { className: "rb-card-sub" }, t("salesQuotesSub"))
            )
          ),
          el(
            "div",
            { className: "queue-list" },
            quotesSrc.length
              ? quotesSrc.map((sq) => {
                  const codBadge = sq.codMatchState ? getCodMatchMeta(sq.codMatchState) : null;
                  return el(
                    "div",
                    { className: "yalidine-row" },
                    el(
                      "div",
                      { className: "queue-info" },
                      el("div", { className: "queue-title mono" }, `${sq.id} · ${formatCleanDzd(sq.amountDa)}`),
                      el("div", { className: "queue-sub" }, sq.client)
                    ),
                    el(
                      "div",
                      { className: "shipment-right-col" },
                      el("span", { className: "status-badge" }, state.lang === "fr" ? sq.stateFr : sq.stateEn),
                      codBadge ? el("span", { className: codBadge.cls }, codBadge.label) : null
                    )
                  );
                })
              : el("div", { className: "empty-state-box", "data-testid": "quotes-empty-state" }, emptyErpListText("noQuotesState"))
          )
        ),
        el(
          "section",
          { className: "rb-card", "data-testid": "stock-spools-card" },
          el(
            "div",
            { className: "rb-card-head" },
            el(
              "div",
              null,
              el("h2", { className: "rb-card-title" }, t("stockSpoolsTitle")),
              el("p", { className: "rb-card-sub" }, t("stockSpoolsSub"))
            ),
            el("span", { className: "unit-badge" }, String(visibleSpools.length))
          ),
          el(
            "div",
            { className: "rb-filter-toolbar" },
            el(
              "div",
              { className: "catalog-search-box" },
              iconSvg("search", 15),
              el("input", {
                type: "search",
                className: "catalog-search-input",
                "data-testid": "spools-search-input",
                "data-focus-key": "spools-search-input",
                "aria-label": t("spoolsSearchPh"),
                placeholder: t("spoolsSearchPh"),
                value: state.spoolSearch,
                onInput: (ev) => {
                  state.spoolSearch = ev.target.value;
                  render();
                },
              })
            ),
            el(
              "button",
              {
                type: "button",
                className: state.spoolDryOnly ? "rb-dry-toggle is-active" : "rb-dry-toggle",
                "data-testid": "spools-dry-toggle",
                "aria-pressed": state.spoolDryOnly ? "true" : "false",
                onClick: () => {
                  state.spoolDryOnly = !state.spoolDryOnly;
                  render();
                },
              },
              iconSvg("droplet", 14),
              el("span", null, t("needsDryingToggle")),
              el("span", { className: "rb-pill-count" }, String(dryCount))
            )
          ),
          renderPillFilterBar({
            testId: "spools-material-pill-bar",
            ariaLabel: t("stockSpoolsTitle"),
            items: spoolCats,
            activeKey: state.spoolMaterialFilter,
            onSelect: (key) => {
              state.spoolMaterialFilter = key;
              render();
            },
          }),
          el(
            "div",
            { className: "queue-list" },
            !spoolsSrc.length
              ? el("div", { className: "empty-state-box", "data-testid": "spools-empty-state" }, emptyErpListText("noSpoolsState"))
              : visibleSpools.length
                ? visibleSpools.map((sp) => {
                    const brandLabel = formatFilamentBrand(sp.filamentBrand || sp.filament_brand, sp.filamentBrandLabel || sp.filament_brand_label);
                    const photoUrl = resolveSafeMediaUrl(sp.photoUrl || sp.image_url || sp.spool_photo_url || "");
                    const isDryAlert = spoolNeedsDrying(sp);
                    const isSelected = state.selectedSpoolId === sp.id;
                    const thumbWrap = el("div", { className: "spool-thumb" });
                    if (photoUrl) {
                      thumbWrap.appendChild(
                        el("img", {
                          src: photoUrl,
                          alt: `${sp.polymer} · ${brandLabel}`,
                          loading: "lazy",
                          onError: () => {
                            thumbWrap.replaceChildren(spoolThumbSvg(sp.color));
                          },
                        })
                      );
                    } else {
                      thumbWrap.appendChild(spoolThumbSvg(sp.color));
                    }
                    return el(
                      "button",
                      {
                        type: "button",
                        className: isSelected ? "yalidine-row is-selectable is-selected" : "yalidine-row is-selectable",
                        "data-testid": `spool-row-${sp.id}`,
                        "aria-pressed": isSelected ? "true" : "false",
                        onClick: () => {
                          state.selectedSpoolId = isSelected ? "" : sp.id;
                          render();
                        },
                      },
                      el(
                        "div",
                        { className: "spool-row-main" },
                        thumbWrap,
                        el(
                          "div",
                          { className: "queue-info" },
                          el("div", { className: "queue-title" }, `${sp.id} · ${cleanWorkshopLabel(sp.polymer)}`),
                          el(
                            "div",
                            { className: "spool-meta-tags" },
                            el("span", { className: "spool-brand-pill", "data-testid": `spool-brand-${sp.id}` }, `${t("spoolBrandPrefix")}: ${brandLabel}`),
                            isDryAlert ? el("span", { className: "spool-dry-badge", "data-testid": `spool-dry-${sp.id}` }, t("needsDryingBadge")) : null,
                            el("span", { className: "queue-sub", style: "margin-top:0;" }, cleanWorkshopLabel(sp.location))
                          )
                        )
                      ),
                      el("span", { className: "unit-badge", "data-testid": `spool-grams-${sp.id}` }, formatCleanGrams(sp.weightG))
                    );
                  })
                : el(
                    "div",
                    { className: "empty-state-box", "data-testid": "spools-filtered-empty" },
                    el("div", null, t("noFilteredSpoolsState")),
                    el(
                      "button",
                      {
                        type: "button",
                        className: "secondary-btn",
                        style: "margin-top:8px;",
                        onClick: () => {
                          state.spoolMaterialFilter = "all";
                          state.spoolDryOnly = false;
                          state.spoolSearch = "";
                          render();
                        },
                      },
                      t("resetFilterBtn")
                    )
                  )
          )
        )
      );
    }

    if (state.workshopTab === "all" || state.workshopTab === "bons_livraison" || state.workshopTab === "sales_stock") {
      const blRows = Array.isArray(state.bonsLivraison) ? state.bonsLivraison : [];
      blocks.push(
        el(
          "section",
          { className: "rb-card", "data-testid": "mobile-bl-card" },
          el(
            "div",
            { className: "rb-card-head" },
            el(
              "div",
              null,
              el("h2", { className: "rb-card-title" }, fr ? "Bons de Livraison" : "Delivery Notes"),
              el("p", { className: "rb-card-sub" }, fr ? "Paiement & remise" : "Payment & handover")
            )
          ),
          el(
            "div",
            { className: "queue-list" },
            blRows.length
              ? blRows.map((bl) =>
                  el(
                    "div",
                    { className: "yalidine-row", "data-testid": `mobile-bl-row-${bl.resId}` },
                    el(
                      "div",
                      { className: "queue-info" },
                      el("div", { className: "queue-title mono" }, `${bl.id}${bl.saleOrder ? ` · ${bl.saleOrder}` : ""}`),
                      el("div", { className: "queue-sub" }, `${bl.client || "Client"} · P:${bl.paymentGateState} · R:${bl.handoverGateState}`)
                    ),
                    el(
                      "div",
                      { className: "shipment-right-col" },
                      el("span", { className: "status-badge" }, bl.state),
                      bl.canApprovePayment
                        ? el(
                            "button",
                            {
                              type: "button",
                              className: "wa-btn",
                              "data-testid": `mobile-bl-pay-${bl.resId}`,
                              disabled: state.blBusyId === bl.resId,
                              onClick: () => triggerMobileBlGate(bl.resId, "approve_payment"),
                            },
                            state.lang === "fr" ? "✓ Paiement" : "✓ Payment"
                          )
                        : null,
                      bl.canValidateHandover
                        ? el(
                            "button",
                            {
                              type: "button",
                              className: "wa-btn is-outline btn-with-icon",
                              "data-testid": `mobile-bl-handover-${bl.resId}`,
                              disabled: state.blBusyId === bl.resId,
                              onClick: () => triggerMobileBlGate(bl.resId, "validate_handover"),
                            },
                            iconSvg("package", 14),
                            el("span", null, fr ? "Remise" : "Handover")
                          )
                        : null,
                      bl.canConfirmBl
                        ? el(
                            "button",
                            {
                              type: "button",
                              className: "wa-btn",
                              "data-testid": `mobile-bl-confirm-${bl.resId}`,
                              disabled: state.blBusyId === bl.resId,
                              onClick: () => triggerMobileBlGate(bl.resId, "confirm_bl"),
                            },
                            state.lang === "fr" ? "✓ Confirmer BL" : "✓ Confirm BL"
                          )
                        : null
                    )
                  )
                )
              : el(
                  "div",
                  { className: "empty-state-box", "data-testid": "bl-empty-state" },
                  state.lang === "fr" ? "Aucun Bon de Livraison actif." : "No active delivery notes."
                )
          )
        )
      );
    }

    if ((state.workshopTab === "purchases" || state.workshopTab === "all") && (state.canPurchasing || !state.erpConnected)) {
      const poRows = Array.isArray(state.purchases) ? state.purchases : [];
      blocks.push(
        el(
          "section",
          { className: "rb-card", "data-testid": "mobile-purchases-card" },
          el(
            "div",
            { className: "rb-card-head" },
            el(
              "div",
              null,
              el("h2", { className: "rb-card-title" }, fr ? "Achats" : "Purchases"),
              el("p", { className: "rb-card-sub" }, fr ? "Commandes & réceptions" : "Orders & receipts")
            )
          ),
          el(
            "div",
            { className: "queue-list" },
            poRows.length
              ? poRows.map((po) =>
                  el(
                    "div",
                    { className: "yalidine-row", "data-testid": `mobile-po-row-${po.resId}` },
                    el(
                      "div",
                      { className: "queue-info" },
                      el("div", { className: "queue-title mono" }, `${po.id}${po.amountDa ? ` · ${po.amountDa}` : ""}`),
                      el("div", { className: "queue-sub" }, `${po.supplier || "Fournisseur"} · ${po.receptionCount || 0} BR`)
                    ),
                    el("span", { className: "status-badge" }, state.lang === "fr" ? po.stateFr : po.stateEn)
                  )
                )
              : el(
                  "div",
                  { className: "empty-state-box", "data-testid": "purchases-empty-state" },
                  state.lang === "fr" ? "Aucun bon de commande fournisseur." : "No supplier purchase orders."
                )
          )
        )
      );
    }

    if ((state.workshopTab === "expenses" || state.workshopTab === "all") && state.canViewFinancial) {
      const expRows = Array.isArray(state.expenses) ? state.expenses : [];
      const receiptInput = el("input", {
        type: "file",
        accept: "image/jpeg,image/png,image/webp,application/pdf",
        style: "display:none;",
        "data-testid": "mobile-expense-receipt-input",
        onChange: (ev) => {
          const f = ev.target.files && ev.target.files[0];
          ev.target.value = "";
          if (!f) return;
          if (f.size > 15 * 1024 * 1024) {
            showToast(state.lang === "fr" ? "Reçu limité à 15 Mo." : "Receipt max 15 MB.");
            return;
          }
          const reader = new FileReader();
          reader.onload = () => {
            const raw = String(reader.result || "");
            const comma = raw.indexOf(",");
            state.expReceiptB64 = comma >= 0 ? raw.slice(comma + 1) : raw;
            state.expReceiptName = f.name || "recu.jpg";
            render();
          };
          reader.readAsDataURL(f);
        },
      });
      blocks.push(
        el(
          "section",
          { className: "rb-card", "data-testid": "mobile-expenses-card" },
          el(
            "div",
            { className: "rb-card-head" },
            el(
              "div",
              null,
              el("h2", { className: "rb-card-title" }, fr ? "Dépenses" : "Expenses"),
              el("p", { className: "rb-card-sub" }, fr ? "Charges, lissage & reçus" : "Fixed costs, smoothing & receipts")
            )
          ),
          el(
            "form",
            { className: "mobile-expense-form", "data-testid": "mobile-expense-form", onSubmit: submitMobileExpense },
            receiptInput,
            el(
              "select",
              {
                className: "field-select",
                "data-testid": "mobile-expense-cat-select",
                "aria-label": fr ? "Catégorie de dépense" : "Expense category",
                value: state.expCategoryId,
                onChange: (ev) => {
                  state.expCategoryId = ev.target.value;
                  const hit = state.expenseCategories.find((c) => String(c.id) === String(ev.target.value));
                  if (hit) {
                    state.expSpreadMonths = String(hit.defaultSpreadMonths || "1");
                    if (!state.expDesc) state.expDesc = hit.defaultDescription || "";
                  }
                  render();
                },
              },
              state.expenseCategories.map((c) => el("option", { value: String(c.id) }, cleanWorkshopLabel(c.name)))
            ),
            state.custodyJournals.length
              ? el(
                  "select",
                  {
                    className: "field-select",
                    "data-testid": "mobile-expense-journal-select",
                    "aria-label": fr ? "Caisse / Journal" : "Cash journal",
                    value: state.expJournalId,
                    onChange: (ev) => { state.expJournalId = ev.target.value; },
                  },
                  state.custodyJournals.map((j) => el("option", { value: String(j.id) }, j.name))
                )
              : null,
            el(
              "div",
              { className: "mobile-expense-row" },
              el(
                "div",
                { className: "field-input-group" },
                el("input", {
                  type: "number",
                  min: "1",
                  step: "1",
                  "data-testid": "mobile-expense-amount-input",
                  "aria-label": fr ? "Montant (DA)" : "Amount (DA)",
                  placeholder: fr ? "Montant TTC" : "Amount",
                  value: state.expAmount,
                  onInput: (ev) => { state.expAmount = ev.target.value; },
                }),
                el("span", { className: "field-unit-badge", "data-testid": "mobile-expense-unit-da" }, "DA")
              ),
              el(
                "select",
                {
                  className: "field-select",
                  "data-testid": "mobile-expense-spread-select",
                  "aria-label": fr ? "Lissage" : "Spread",
                  value: state.expSpreadMonths,
                  onChange: (ev) => { state.expSpreadMonths = ev.target.value; },
                },
                el("option", { value: "1" }, fr ? "1 mois" : "1 mo"),
                el("option", { value: "3" }, fr ? "3 mois (Sonelgaz)" : "3 mo"),
                el("option", { value: "12" }, fr ? "12 mois (Kra)" : "12 mo")
              )
            ),
            el("input", {
              type: "text",
              className: "field-input mobile-exp-input",
              "data-testid": "mobile-expense-desc-input",
              "aria-label": fr ? "Libellé" : "Description",
              placeholder: fr ? "Libellé / Réf. facture..." : "Description / Ref...",
              value: state.expDesc,
              onInput: (ev) => { state.expDesc = ev.target.value; },
            }),
            el(
              "div",
              { className: "mobile-expense-actions" },
              el(
                "button",
                {
                  type: "button",
                  className: "secondary-btn btn-with-icon",
                  "data-testid": "mobile-expense-photo-btn",
                  onClick: () => receiptInput.click(),
                },
                iconSvg(state.expReceiptName ? "paperclip" : "camera", 14),
                el("span", null, state.expReceiptName || (fr ? "Joindre reçu" : "Attach receipt"))
              ),
              el(
                "button",
                {
                  type: "submit",
                  className: "primary-btn",
                  "data-testid": "mobile-expense-submit-btn",
                  disabled: state.expSaving,
                },
                state.expSaving
                  ? (fr ? "Enregistrement..." : "Saving...")
                  : (fr ? "Enregistrer" : "Save")
              )
            )
          ),
          el(
            "div",
            { className: "queue-list", style: "margin-top:10px;" },
            expRows.length
              ? expRows.map((ex) =>
                  el(
                    "div",
                    { className: "yalidine-row", "data-testid": `mobile-exp-row-${ex.resId}` },
                    el(
                      "div",
                      { className: "queue-info" },
                      el("div", { className: "queue-title mono" }, `${cleanWorkshopLabel(ex.category)} · ${ex.amountDa}`),
                      el("div", { className: "queue-sub" }, `${cleanWorkshopLabel(ex.description)}${ex.spreadMonths !== "1" ? ` · ${ex.smoothedDa}` : ""}${ex.hasReceipt ? (fr ? " · Reçu" : " · Receipt") : ""}`)
                    ),
                    el("span", { className: "status-badge" }, ex.state)
                  )
                )
              : el(
                  "div",
                  { className: "empty-state-box", "data-testid": "expenses-empty-state" },
                  state.lang === "fr" ? "Aucune dépense enregistrée." : "No expenses recorded."
                )
          )
        )
      );
    }

    if (state.workshopTab === "all" || state.workshopTab === "shipping") {
      const shipSrc = state.erpConnected
        ? (Array.isArray(state.shipments) ? state.shipments : [])
        : (Array.isArray(state.shipments) && state.shipments.length ? state.shipments : (useOfflineDemoWorkshop ? SHIPMENTS : []));
      const visibleShipments = shipSrc.filter(
        (sh) => state.wilayaFilter === "all" || sh.wilaya === state.wilayaFilter
      );
      blocks.push(
        el(
          "section",
          { className: "rb-card", "data-testid": "yalidine-shipments-card" },
          el(
            "div",
            { className: "rb-card-head" },
            el(
              "div",
              null,
              el("h2", { className: "rb-card-title" }, t("shippingTitle")),
              el("p", { className: "rb-card-sub" }, t("shippingSub"))
            )
          ),
          el(
            "select",
            {
              className: "field-select",
              style: "margin-bottom:10px;",
              "data-testid": "wilaya-select",
              "aria-label": t("wilayaFilterAll"),
              value: state.wilayaFilter,
              onChange: (ev) => { state.wilayaFilter = ev.target.value; render(); },
            },
            el("option", { value: "all" }, t("wilayaFilterAll")),
            WILAYAS_58.map((w) => el("option", { value: w }, w))
          ),
          el(
            "div",
            { className: "queue-list" },
            visibleShipments.length
              ? visibleShipments.map((sh) => {
                  const codMeta = getCodMatchMeta(sh.codMatchState || sh.cod_amount_match_state || "pending", sh.codVarianceDzd || sh.cod_variance_dzd || 0);
                  return el(
                    "div",
                    { className: "yalidine-row", "data-testid": `shipment-row-${sh.id}` },
                    el(
                      "div",
                      { className: "queue-info" },
                      el("div", { className: "queue-title mono" }, `${sh.id} · ${sh.wilaya}`),
                      el("div", { className: "queue-sub" }, `${sh.client} · ${formatCleanDzd(sh.cod)}`)
                    ),
                    el(
                      "div",
                      { className: "shipment-right-col" },
                      el(
                        "span",
                        { className: "status-badge" },
                        el("span", { className: "dot" }),
                        state.lang === "fr" ? sh.statusFr : sh.statusEn
                      ),
                      el("span", { className: codMeta.cls, "data-testid": `shipment-cod-match-${sh.id}` }, codMeta.label)
                    )
                  );
                })
              : el("div", { className: "empty-state-box", "data-testid": "shipments-empty-state" }, emptyErpListText("noShipmentsState"))
          )
        )
      );
    }

    return el("div", { className: "screen-stack" }, ...blocks);
  }

  // ---------------------------------------------------------------------------
  // Connect ERP Screen
  // ---------------------------------------------------------------------------
  function renderConnectErp() {
    const urlErr = state.formInvalidFields.erpUrl || "";
    const loginUserErr = state.formInvalidFields.erpLoginUser || "";
    const loginPassErr = state.formInvalidFields.erpLoginPass || "";

    const urlInput = el("input", {
      type: "url",
      id: "erp-url-field",
      className: urlErr ? "field-input mono is-field-invalid" : "field-input mono",
      "data-testid": "erp-url-input",
      "data-focus-key": "erp-url-input",
      required: "required",
      "aria-invalid": urlErr ? "true" : "false",
      "aria-describedby": urlErr ? "erp-url-err" : undefined,
      placeholder: t("erpUrlPh"),
      value: state.erpUrlDraft,
      onInput: (ev) => {
        state.erpUrlDraft = ev.target.value;
        if (state.formInvalidFields.erpUrl) {
          delete state.formInvalidFields.erpUrl;
        }
      },
    });

    const connectCard = el(
      "section",
      { className: "rb-card", "data-testid": "connect-erp-card" },
      el(
        "div",
        { className: "rb-card-head" },
        el(
          "div",
          null,
          el("h2", { className: "rb-card-title" }, t("connectTitle")),
          el("p", { className: "rb-card-sub" }, t("connectSub"))
        )
      ),
      el("label", { for: "erp-url-field", style: "display:block;font-size:12px;font-weight:600;margin-bottom:6px;" }, t("erpUrlLabel")),
      urlInput,
      urlErr ? el("div", { id: "erp-url-err", className: "field-inline-error", role: "alert" }, urlErr) : null,
      el(
        "div",
        { style: "display:flex;gap:8px;flex-wrap:wrap;margin-top:10px;" },
        el(
          "button",
          {
            type: "button",
            className: "primary-btn",
            "data-testid": "erp-validate-btn",
            onClick: (ev) => {
              triggerClickSpark(ev.clientX || 180, ev.clientY || 240);
              const res = validateErpUrl(urlInput.value);
              if (!res.ok) {
                state.erpValidation = { ok: false, text: t("erpUrlBlocked") };
                state.formInvalidFields = { ...state.formInvalidFields, erpUrl: t("erpUrlBlocked") };
                focusFieldByTestId("erp-url-input");
              } else {
                state.erpUrl = res.normalized;
                state.erpUrlDraft = res.normalized;
                enterConnectedErpMode();
                delete state.formInvalidFields.erpUrl;
                saveKey(STORAGE_KEYS.erpUrl, res.normalized);
                state.erpValidation = { ok: true, text: `${t("erpUrlValid")}${res.normalized}` };
                syncProfileFromErp(true, true);
              }
              render();
            },
          },
          t("erpValidateBtn")
        ),
        el(
          "button",
          {
            type: "button",
            className: "secondary-btn",
            "data-testid": "erp-open-btn",
            onClick: () => {
              const res = validateErpUrl(urlInput.value);
              if (!res.ok) {
                state.erpValidation = { ok: false, text: t("erpUrlBlocked") };
                state.formInvalidFields = { ...state.formInvalidFields, erpUrl: t("erpUrlBlocked") };
                render();
                focusFieldByTestId("erp-url-input");
                return;
              }
              state.erpUrl = res.normalized;
              state.erpUrlDraft = res.normalized;
              saveKey(STORAGE_KEYS.erpUrl, res.normalized);
              window.location.assign(`${res.normalized}/odoo`);
            },
          },
          t("erpOpenBtn")
        ),
        el(
          "a",
          {
            className: "secondary-btn",
            style: "text-decoration:none;",
            href: getValidatedLaunchUrl(),
            target: "_blank",
            rel: "noopener noreferrer",
            "data-testid": "erp-open-launch-btn",
          },
          t("erpOpenLaunchBtn")
        ),
        el(
          "button",
          {
            type: "button",
            className: "secondary-btn",
            onClick: async () => {
              const Cap = window.Capacitor;
              if (!Cap || !Cap.Plugins || !Cap.Plugins.PushNotifications) {
                state.pushNotice = t("erpPushBrowser");
                render();
                return;
              }
              try {
                const perm = await Cap.Plugins.PushNotifications.requestPermissions();
                if (perm.receive === "granted") {
                  await Cap.Plugins.PushNotifications.register();
                  state.pushNotice = "FCM/APNs registered.";
                } else {
                  state.pushNotice = t("erpPushBrowser");
                }
              } catch (_err) {
                state.pushNotice = t("erpPushBrowser");
              }
              render();
            },
          },
          t("erpPushBtn")
        ),
        el(
          "button",
          {
            type: "button",
            className: "danger-btn",
            "data-testid": "erp-logout-btn",
            onClick: () => {
              performLogout();
            },
          },
          t("logoutBtn")
        )
      ),
      state.erpValidation
        ? el(
            "div",
            {
              className: state.erpValidation.ok ? "validation-msg is-ok" : "validation-msg is-error",
              "data-testid": "erp-validation-msg",
            },
            state.erpValidation.text
          )
        : null,
      state.pushNotice ? el("div", { className: "validation-msg" }, state.pushNotice) : null,
      el(
        "form",
        {
          className: "connect-login-grid",
          novalidate: "novalidate",
          onSubmit: (ev) => {
            ev.preventDefault();
            const invalid = {};
            if (!(state.erpLoginUser || "").trim()) invalid.erpLoginUser = t("loginUserRequired");
            if (!(state.erpLoginPass || "")) invalid.erpLoginPass = t("loginPassRequired");
            if (Object.keys(invalid).length) {
              state.formInvalidFields = { ...state.formInvalidFields, ...invalid };
              state.erpLoginError = t("loginMissingCreds");
              render();
              showToast(t("requiredFieldsError"));
              focusFieldByTestId(invalid.erpLoginUser ? "erp-login-user-input" : "erp-login-pass-input");
              return;
            }
            delete state.formInvalidFields.erpLoginUser;
            delete state.formInvalidFields.erpLoginPass;
            loginMobileErp(state.erpLoginUser, state.erpLoginPass);
          },
        },
        el("div", { className: "sheet-label" }, t("loginSectionTitle")),
        el("input", {
          type: "text",
          className: loginUserErr ? "field-input is-field-invalid" : "field-input",
          "data-testid": "erp-login-user-input",
          "data-focus-key": "erp-login-user-input",
          required: "required",
          "aria-invalid": loginUserErr ? "true" : "false",
          "aria-describedby": loginUserErr ? "erp-login-user-err" : undefined,
          placeholder: t("loginUserPh"),
          value: state.erpLoginUser,
          onInput: (ev) => {
            state.erpLoginUser = ev.target.value;
            if (state.formInvalidFields.erpLoginUser) delete state.formInvalidFields.erpLoginUser;
          },
        }),
        loginUserErr ? el("div", { id: "erp-login-user-err", className: "field-inline-error", role: "alert" }, loginUserErr) : null,
        el("input", {
          type: "password",
          className: loginPassErr ? "field-input is-field-invalid" : "field-input",
          "data-testid": "erp-login-pass-input",
          "data-focus-key": "erp-login-pass-input",
          required: "required",
          "aria-invalid": loginPassErr ? "true" : "false",
          "aria-describedby": loginPassErr ? "erp-login-pass-err" : undefined,
          placeholder: t("loginPassPh"),
          value: state.erpLoginPass,
          onInput: (ev) => {
            state.erpLoginPass = ev.target.value;
            if (state.formInvalidFields.erpLoginPass) delete state.formInvalidFields.erpLoginPass;
          },
        }),
        loginPassErr ? el("div", { id: "erp-login-pass-err", className: "field-inline-error", role: "alert" }, loginPassErr) : null,
        el(
          "button",
          {
            type: "submit",
            className: "primary-btn",
            disabled: state.erpLoginBusy,
            "data-testid": "erp-login-submit-btn",
          },
          state.erpLoginBusy ? "..." : t("loginSubmitBtn")
        ),
        state.erpLoginError
          ? el("div", { className: "validation-msg is-error", role: "alert", "data-testid": "erp-login-error" }, state.erpLoginError)
          : null
      )
    );

    const checklistCard = el(
      "section",
      { className: "rb-card" },
      el("h2", { className: "rb-card-title", style: "margin-bottom:8px;" }, t("erpChecklistTitle")),
      el(
        "ul",
        { className: "checklist" },
        t("erpChecklist").map((item) => el("li", null, item))
      )
    );

    return el("div", { className: "screen-stack" }, connectCard, checklistCard);
  }

  // ---------------------------------------------------------------------------
  // Modals & Sheets
  // ---------------------------------------------------------------------------
  function renderModals() {
    const modals = [];

    // 1. Customize Dashboard Sheet (Spiritual Mode + Timer + Theme Mode + Social On Hold)
    if (state.customizeModalOpen) {
      const closeCustomize = () => {
        state.customizeModalOpen = false;
        saveMobileLayoutToErp();
        render();
        restoreFocusToOpener();
      };
      modals.push(
        el(
          "div",
          {
            className: "modal-backdrop",
            "data-testid": "customize-modal",
            onClick: (ev) => {
              if (ev.target === ev.currentTarget) {
                closeCustomize();
              }
            },
          },
          el(
            "div",
            { className: "modal-card", role: "dialog", "aria-modal": "true", "aria-labelledby": "customize-modal-title" },
            el(
              "div",
              { className: "modal-head" },
              el("h3", { id: "customize-modal-title" }, t("customizeTitle")),
              createModalCloseBtn(closeCustomize, "customize-close-btn")
            ),
            el(
              "div",
              { className: "sheet-section" },
              el("div", { className: "sheet-label" }, t("themeModeLabel")),
              el(
                "div",
                { className: "mode-pills-row" },
                [
                  { id: "dark", label: t("modeDark") },
                  { id: "light", label: t("modeLight") },
                  { id: "mix", label: t("modeMix") },
                ].map((m) =>
                  el(
                    "button",
                    {
                      type: "button",
                      className: state.mode === m.id ? "mode-pill-btn is-active" : "mode-pill-btn",
                      "data-testid": `customize-mode-${m.id}`,
                      onClick: () => {
                        state.mode = m.id;
                        saveKey(STORAGE_KEYS.mode, m.id);
                        render();
                      },
                    },
                    m.label
                  )
                )
              )
            ),
            el(
              "div",
              { className: "sheet-section" },
              el("div", { className: "sheet-label" }, t("spiritualModeLabel")),
              el(
                "div",
                { className: "mode-pills-row" },
                [
                  { id: "full_ayah", label: t("modeFullAyah") },
                  { id: "full_dhikr", label: t("modeFullDhikr") },
                  { id: "random_single", label: t("modeRandomSingle") },
                ].map((sm) =>
                  el(
                    "button",
                    {
                      type: "button",
                      className: state.spiritualMode === sm.id ? "mode-pill-btn is-active" : "mode-pill-btn",
                      "data-testid": `spiritual-mode-${sm.id}`,
                      onClick: () => {
                        state.spiritualMode = sm.id;
                        saveKey(STORAGE_KEYS.spiritualMode, sm.id);
                        render();
                      },
                    },
                    sm.label
                  )
                )
              )
            ),
            el(
              "div",
              { className: "sheet-section" },
              el("div", { className: "sheet-label" }, t("spiritualTimerLabel")),
              el(
                "div",
                { className: "mode-pills-row" },
                [1, 5, 10, 15, 30].map((mins) =>
                  el(
                    "button",
                    {
                      type: "button",
                      className: state.spiritualTimerMin === mins ? "mode-pill-btn is-active" : "mode-pill-btn",
                      "data-testid": `spiritual-timer-${mins}`,
                      onClick: () => {
                        state.spiritualTimerMin = mins;
                        saveKey(STORAGE_KEYS.spiritualTimer, mins);
                        restartSpiritualTimer();
                        render();
                      },
                    },
                    `${mins}m`
                  )
                )
              )
            ),
            el(
              "div",
              { className: "sheet-section" },
              el("div", { className: "sheet-label" }, t("heroOrbSizeLbl")),
              el(
                "div",
                { className: "element-slider-grid" },
                el(
                  "label",
                  { className: "element-slider-row" },
                  el("span", null, `${t("heroOrbSizeLbl")}: ${state.orbSizePx}px`),
                  el("input", {
                    type: "range",
                    min: "64",
                    max: "240",
                    step: "4",
                    "data-testid": "mobile-orb-size-input",
                    value: String(state.orbSizePx),
                    onInput: (ev) => {
                      state.orbSizePx = Math.max(64, Math.min(240, Number(ev.target.value) || 132));
                      saveKey(STORAGE_KEYS.orbSizePx, state.orbSizePx);
                      render();
                    },
                  })
                ),
                el(
                  "label",
                  { className: "element-slider-row" },
                  el("span", null, `${t("heroMushafSizeLbl")}: ${state.mushafPx}px`),
                  el("input", {
                    type: "range",
                    min: "15",
                    max: "34",
                    step: "1",
                    "data-testid": "mobile-mushaf-size-input",
                    value: String(state.mushafPx),
                    onInput: (ev) => {
                      state.mushafPx = Math.max(15, Math.min(34, Number(ev.target.value) || 20));
                      saveKey(STORAGE_KEYS.mushafPx, state.mushafPx);
                      render();
                    },
                  })
                )
              ),
              el("div", { className: "sheet-label", style: "margin-top:8px;" }, t("heroOrbPosLbl")),
              el(
                "div",
                { className: "mode-pills-row" },
                [
                  { id: "right", label: t("orbPosRight") },
                  { id: "left", label: t("orbPosLeft") },
                  { id: "center", label: t("orbPosCenter") },
                ].map((pos) =>
                  el(
                    "button",
                    {
                      type: "button",
                      className: state.orbPos === pos.id ? "mode-pill-btn is-active" : "mode-pill-btn",
                      "data-testid": `mobile-orb-pos-${pos.id}`,
                      onClick: () => {
                        state.orbPos = pos.id;
                        saveKey(STORAGE_KEYS.orbPos, pos.id);
                        render();
                      },
                    },
                    pos.label
                  )
                )
              ),
              el("div", { className: "sheet-label", style: "margin-top:8px;" }, t("heroOrbColorsLbl")),
              el(
                "div",
                { className: "orb-color-row" },
                [0, 1, 2, 3].map((ci) =>
                  el("input", {
                    type: "color",
                    "data-testid": `mobile-orb-color-${ci}`,
                    value: state.orbColors[ci] || DEFAULT_ORB_COLORS[ci],
                    onInput: (ev) => {
                      const next = [...state.orbColors];
                      next[ci] = String(ev.target.value || DEFAULT_ORB_COLORS[ci]);
                      state.orbColors = next;
                      saveKey(STORAGE_KEYS.orbColors, JSON.stringify(next));
                      render();
                    },
                  })
                ),
                MOBILE_ORB_PRESETS.map((pr) =>
                  el(
                    "button",
                    {
                      type: "button",
                      className: "mode-pill-btn",
                      "data-testid": `mobile-orb-preset-${pr.key}`,
                      onClick: () => {
                        state.orbColors = [...pr.colors];
                        saveKey(STORAGE_KEYS.orbColors, JSON.stringify(state.orbColors));
                        render();
                      },
                    },
                    state.lang === "fr" ? pr.fr : pr.en
                  )
                )
              ),
              el(
                "label",
                { className: "toggle-row", style: "margin-top:8px;" },
                el("span", { style: "font-size:12px;" }, t("heroSubtitleToggle")),
                el("input", {
                  type: "checkbox",
                  checked: state.showHeroSubtitle,
                  onChange: (ev) => {
                    state.showHeroSubtitle = ev.target.checked;
                    render();
                  },
                })
              )
            ),
            el(
              "div",
              { className: "sheet-section" },
              el("div", { className: "sheet-label" }, t("overviewLayoutLabel")),
              state.overviewOrder.map((cKey, idx) => {
                const cardTitles = {
                  hero: state.lang === "fr" ? "Accueil Atelier & Orbe" : "Workshop Home & Orb",
                  kpis: state.lang === "fr" ? "Tuiles KPI (4)" : "KPI Tiles (4)",
                  production: t("productionTitle"),
                };
                const cp = getCardPrefs(cKey);
                const updatePref = (field, val) => {
                  state.overviewPrefs[cKey] = { ...getCardPrefs(cKey), [field]: val };
                  saveKey(STORAGE_KEYS.overviewPrefs, JSON.stringify(state.overviewPrefs));
                  render();
                };
                return el(
                  "div",
                  { className: "customize-card-row", "data-testid": `customize-card-${cKey}` },
                  el(
                    "div",
                    { className: "customize-card-head" },
                    el("span", null, cardTitles[cKey] || cKey),
                    el(
                      "div",
                      { className: "customize-mini-btns" },
                      cKey === "kpis"
                        ? el(
                            "button",
                            {
                              type: "button",
                              className: "mode-pill-btn",
                              onClick: () => updatePref("colSpan", Number(cp.colSpan) === 2 ? 1 : 2),
                            },
                            Number(cp.colSpan) === 2 ? t("elemWidthFull") : t("elemWidthHalf")
                          )
                        : null,
                      el(
                        "button",
                        {
                          type: "button",
                          className: "mode-pill-btn",
                          disabled: idx === 0,
                          onClick: () => {
                            if (idx <= 0) return;
                            const next = [...state.overviewOrder];
                            [next[idx - 1], next[idx]] = [next[idx], next[idx - 1]];
                            state.overviewOrder = next;
                            saveKey(STORAGE_KEYS.overviewOrder, JSON.stringify(next));
                            render();
                          },
                        },
                        "↑"
                      ),
                      el(
                        "button",
                        {
                          type: "button",
                          className: "mode-pill-btn",
                          disabled: idx >= state.overviewOrder.length - 1,
                          onClick: () => {
                            if (idx >= state.overviewOrder.length - 1) return;
                            const next = [...state.overviewOrder];
                            [next[idx + 1], next[idx]] = [next[idx], next[idx + 1]];
                            state.overviewOrder = next;
                            saveKey(STORAGE_KEYS.overviewOrder, JSON.stringify(next));
                            render();
                          },
                        },
                        "↓"
                      )
                    )
                  ),
                  el(
                    "div",
                    { className: "element-slider-grid" },
                    [
                      { f: "titleScale", lbl: t("elemTitleScale"), val: cp.titleScale },
                      { f: "valScale", lbl: t("elemValScale"), val: cp.valScale },
                      { f: "bodyScale", lbl: t("elemBodyScale"), val: cp.bodyScale },
                      { f: "mediaScale", lbl: t("elemMediaScale"), val: cp.mediaScale },
                    ].map((sl) =>
                      el(
                        "label",
                        { className: "element-slider-row" },
                        el("span", null, `${sl.lbl}: ${Math.round(sl.val * 100)}%`),
                        el("input", {
                          type: "range",
                          min: "0.7",
                          max: "1.8",
                          step: "0.05",
                          "data-testid": `mobile-scale-${cKey}-${sl.f}`,
                          value: String(sl.val),
                          onInput: (ev) => updatePref(sl.f, clampScale(ev.target.value)),
                        })
                      )
                    )
                  ),
                  el(
                    "label",
                    { className: "element-slider-row" },
                    el("span", null, `${t("elemHeightLbl")}: ${Number(cp.heightPx) >= 80 ? `${cp.heightPx}px` : "Auto"}`),
                    el("input", {
                      type: "range",
                      min: "0",
                      max: "420",
                      step: "10",
                      value: String(Number(cp.heightPx) || 0),
                      onInput: (ev) => {
                        const rawH = Number(ev.target.value) || 0;
                        updatePref("heightPx", rawH > 0 && rawH < 90 ? 90 : rawH);
                      },
                    })
                  )
                );
              })
            ),
            el(
              "div",
              { className: "sheet-section" },
              el("div", { className: "sheet-label" }, t("socialHoldLabel")),
              el(
                "div",
                { className: "toggle-row", style: "opacity:0.75;" },
                el("span", { style: "font-size:12px;" }, t("socialHoldNote")),
                el("input", { type: "checkbox", checked: false, disabled: true, "aria-label": t("socialHoldLabel") })
              )
            ),
            el(
              "div",
              { style: "display:flex;gap:8px;justify-content:space-between;" },
              el(
                "button",
                {
                  type: "button",
                  className: "secondary-btn",
                  "data-testid": "spiritual-next-btn",
                  onClick: () => {
                    advanceSpiritualItem();
                    render();
                  },
                },
                t("nextVerseNow")
              ),
              el("button", {
                type: "button",
                className: "primary-btn",
                "data-testid": "customize-done-btn",
                onClick: () => {
                  state.customizeModalOpen = false;
                  saveMobileLayoutToErp();
                  render();
                },
              }, t("close"))
            )
          )
        )
      );
    }

    // 2. Notifications Sheet
    if (state.notifModalOpen) {
      const closeNotif = () => {
        state.notifModalOpen = false;
        render();
        restoreFocusToOpener();
      };
      modals.push(
        el(
          "div",
          {
            className: "modal-backdrop",
            "data-testid": "notif-modal",
            onClick: (ev) => {
              if (ev.target === ev.currentTarget) {
                closeNotif();
              }
            },
          },
          el(
            "div",
            { className: "modal-card", role: "dialog", "aria-modal": "true", "aria-labelledby": "notif-modal-title" },
            el(
              "div",
              { className: "modal-head" },
              el("h3", { id: "notif-modal-title" }, t("notifTitle")),
              createModalCloseBtn(closeNotif, "notif-close-btn")
            ),
            state.notifications.length
              ? state.notifications.map((n) =>
                  el(
                    "button",
                    {
                      type: "button",
                      className: n.unread ? "notif-item-row is-unread" : "notif-item-row",
                      onClick: () => {
                        n.unread = false;
                        state.notifModalOpen = false;
                        switchRoute(n.route);
                      },
                    },
                    el("strong", { style: "font-size:12.5px;" }, state.lang === "fr" ? n.titleFr : n.titleEn),
                    el("span", { style: "font-size:11px;color:var(--muted);" }, n.meta)
                  )
                )
              : el("p", { style: "margin:0;font-size:12px;color:var(--muted);" }, t("noNotifs")),
            el(
              "div",
              { style: "display:flex;gap:8px;justify-content:space-between;" },
              el(
                "button",
                {
                  type: "button",
                  className: "secondary-btn",
                  "data-testid": "notif-mark-read-btn",
                  onClick: () => {
                    state.notifications.forEach((n) => { n.unread = false; });
                    render();
                  },
                },
                t("markAllRead")
              ),
              el("button", { type: "button", className: "primary-btn", onClick: closeNotif }, t("close"))
            )
          )
        )
      );
    }

    // 3. User Profile & 1-Tap Photo Upload Sheet (alter3d_get_my_profile / alter3d_update_my_profile)
    if (state.profileModalOpen) {
      const requestCloseProfile = () => {
        requestGuardedAction(() => {
          state.profileModalOpen = false;
          state.formInvalidFields = {};
          state.profileError = "";
          render();
          restoreFocusToOpener();
        });
      };
      const profileNameErr = state.formInvalidFields.profileName || "";
      const fileInput = el("input", {
        type: "file",
        accept: "image/png,image/jpeg,image/webp",
        style: "display:none;",
        "data-testid": "profile-photo-input",
        onChange: (ev) => {
          const file = ev.target.files && ev.target.files[0];
          if (!file) return;
          if (!ALLOWED_PHOTO_MIMES.has(file.type) || file.size > MAX_PHOTO_BYTES) {
            state.profileError = t("profileInvalidPhoto");
            render();
            return;
          }
          const reader = new FileReader();
          reader.onload = async () => {
            const dataUrl = typeof reader.result === "string" ? reader.result : "";
            if (!dataUrl.startsWith("data:image/")) return;
            state.profile.photoUrl = dataUrl;
            state.profileError = "";
            saveKey(STORAGE_KEYS.profilePhoto, dataUrl);
            const synced = await pushProfileToErp(state.profile.name, dataUrl);
            showToast(synced ? t("profileSyncedErp") : t("profileSavedLocal"));
            render();
          };
          reader.readAsDataURL(file);
        },
      });

      const avatarPreview = el(
        "div",
        { className: "profile-avatar-lg" },
        state.profile.photoUrl
          ? el("img", {
              src: state.profile.photoUrl,
              alt: state.profile.name,
              onError: () => {
                state.profile.photoUrl = "";
                try {
                  window.localStorage.removeItem(STORAGE_KEYS.profilePhoto);
                } catch (_e) {}
                render();
              },
            })
          : getInitials(state.profile.name)
      );

      modals.push(
        el(
          "div",
          {
            className: "modal-backdrop",
            "data-testid": "profile-modal",
            onClick: (ev) => {
              if (ev.target === ev.currentTarget) {
                requestCloseProfile();
              }
            },
          },
          el(
            "div",
            { className: "modal-card", role: "dialog", "aria-modal": "true", "aria-labelledby": "profile-modal-title" },
            el(
              "div",
              { className: "modal-head" },
              el("h3", { id: "profile-modal-title" }, t("profileTitle")),
              createModalCloseBtn(requestCloseProfile, "profile-close-btn")
            ),
            el(
              "div",
              { className: "profile-preview-row" },
              avatarPreview,
              el(
                "div",
                { style: "display:flex;flex-direction:column;gap:6px;min-width:0;flex:1;" },
                el("div", { style: "font-weight:700;font-size:14px;" }, state.profile.name),
                el(
                  "div",
                  { style: "font-size:11.5px;color:var(--muted);" },
                  state.lang === "fr"
                    ? state.profile.role.replace("Owner", "Gérant").replace("Partner", "Associé")
                    : state.profile.role
                ),
                el(
                  "div",
                  { style: "display:flex;gap:6px;flex-wrap:wrap;" },
                  fileInput,
                  el(
                    "button",
                    {
                      type: "button",
                      className: "primary-btn",
                      style: "padding:6px 10px;font-size:11.5px;",
                      "data-testid": "profile-upload-btn",
                      onClick: () => { fileInput.click(); },
                    },
                    t("profileUploadBtn")
                  ),
                  state.profile.photoUrl
                    ? el(
                        "button",
                        {
                          type: "button",
                          className: "secondary-btn",
                          style: "padding:6px 10px;font-size:11.5px;",
                          onClick: async () => {
                            state.profile.photoUrl = "";
                            saveKey(STORAGE_KEYS.profilePhoto, "");
                            await pushProfileToErp(state.profile.name, "");
                            render();
                          },
                        },
                        t("profileRemovePhoto")
                      )
                    : null
                )
              )
            ),
            el("div", { style: "font-size:11px;color:var(--muted);" }, t("profilePhotoHint")),
            state.profileError && !profileNameErr ? el("div", { className: "validation-msg is-error", role: "alert" }, state.profileError) : null,
            el(
              "div",
              { className: "sheet-section" },
              el("label", { className: "sheet-label", for: "profile-name-field" }, t("profileDisplayName")),
              el("input", {
                type: "text",
                id: "profile-name-field",
                className: profileNameErr ? "field-input is-field-invalid" : "field-input",
                "data-testid": "profile-name-input",
                "data-focus-key": "profile-name-input",
                required: "required",
                "aria-invalid": profileNameErr ? "true" : "false",
                "aria-describedby": profileNameErr ? "profile-name-err" : undefined,
                value: state.profileDraftName,
                onInput: (ev) => {
                  state.profileDraftName = ev.target.value;
                  if (state.formInvalidFields.profileName) {
                    delete state.formInvalidFields.profileName;
                    state.profileError = "";
                  }
                },
              }),
              profileNameErr ? el("div", { id: "profile-name-err", className: "field-inline-error", role: "alert" }, profileNameErr) : null
            ),
            el(
              "div",
              { className: "sheet-section" },
              el("div", { className: "sheet-label" }, t("profileSwitchQuick")),
              el(
                "div",
                { className: "mode-pills-row" },
                [
                  { name: "Amine", role: "Owner · Alter 3D Print" },
                  { name: "Chahine", role: "Partner · Alter 3D Print" },
                ].map((preset) =>
                  el(
                    "button",
                    {
                      type: "button",
                      className: state.profile.name === preset.name ? "mode-pill-btn is-active" : "mode-pill-btn",
                      onClick: () => {
                        state.profile.name = preset.name;
                        state.profile.role = preset.role;
                        state.profileDraftName = preset.name;
                        delete state.formInvalidFields.profileName;
                        state.profileError = "";
                        saveKey(STORAGE_KEYS.profileName, preset.name);
                        saveKey(STORAGE_KEYS.profileRole, preset.role);
                        render();
                      },
                    },
                    preset.name
                  )
                )
              )
            ),
            el(
              "div",
              { style: "display:flex;gap:8px;justify-content:space-between;flex-wrap:wrap;" },
              el(
                "button",
                {
                  type: "button",
                  className: "secondary-btn",
                  "data-testid": "profile-sync-btn",
                  onClick: async () => {
                    const ok = await syncProfileFromErp(false, true);
                    if (!ok) showToast(t("profileSavedLocal"));
                  },
                },
                t("profileSyncBtn")
              ),
              el(
                "button",
                {
                  type: "button",
                  className: "primary-btn",
                  "data-testid": "profile-save-btn",
                  onClick: async () => {
                    const cleanName = state.profileDraftName.trim();
                    if (!cleanName) {
                      state.formInvalidFields = { ...state.formInvalidFields, profileName: t("profileNameRequired") };
                      state.profileError = t("profileNameRequired");
                      render();
                      showToast(t("requiredFieldsError"));
                      focusFieldByTestId("profile-name-input");
                      return;
                    }
                    state.profile.name = cleanName;
                    delete state.formInvalidFields.profileName;
                    state.profileError = "";
                    saveKey(STORAGE_KEYS.profileName, cleanName);
                    const synced = await pushProfileToErp(state.profile.name, state.profile.photoUrl);
                    state.profileModalOpen = false;
                    showToast(synced ? t("profileSyncedErp") : t("profileSavedLocal"));
                    render();
                    restoreFocusToOpener();
                  },
                },
                t("profileSaveBtn")
              ),
              el(
                "button",
                {
                  type: "button",
                  className: "danger-btn",
                  "data-testid": "mobile-logout-btn",
                  onClick: () => {
                    performLogout();
                  },
                },
                t("logoutBtn")
              )
            )
          )
        )
      );
    }

    // 4. WhatsApp Native Settings Sheet (Line 1 Amine, Line 2 Chahine, Toggles, Purge Demo)
    if (state.waSettingsOpen) {
      const closeWaSettings = () => {
        state.waSettingsOpen = false;
        render();
        restoreFocusToOpener();
      };
      const saveWaSettings = async () => {
        saveKey(STORAGE_KEYS.waSettings, JSON.stringify(state.waSettings));
        let targetId = Number((state.waSessions.find((s) => Number(s.erpId) > 0) || {}).erpId || 0);
        if (!targetId && state.erpConnected) {
          await syncWaParametersFromErp();
          targetId = Number((state.waSessions.find((s) => Number(s.erpId) > 0) || {}).erpId || 0);
        }
        if (targetId > 0) {
          await callOdooKw("alter3d.whatsapp.session", "rpc_update_wa_instance_settings", [
            targetId,
            {
              read_receipts: Boolean(state.waSettings.readReceipts),
              always_online: Boolean(state.waSettings.alwaysOnline),
              reject_calls: Boolean(state.waSettings.rejectCalls),
            },
          ], {});
        }
        showToast(t("waSettingsSaved"));
        render();
      };

      modals.push(
        el(
          "div",
          {
            className: "modal-backdrop",
            "data-testid": "wa-settings-modal",
            onClick: (ev) => {
              if (ev.target === ev.currentTarget) {
                closeWaSettings();
              }
            },
          },
          el(
            "div",
            { className: "modal-card", role: "dialog", "aria-modal": "true", "aria-labelledby": "wa-settings-modal-title" },
            el(
              "div",
              { className: "modal-head" },
              el("h3", { id: "wa-settings-modal-title" }, t("waSettingsTitle")),
              createModalCloseBtn(closeWaSettings, "wa-settings-close-btn")
            ),
            state.waSessions.map((sess, idx) =>
              el(
                "div",
                { className: "wa-settings-line-card", "data-testid": `wa-settings-line-${sess.id}` },
                el(
                  "div",
                  { className: "wa-settings-line-head" },
                  el(
                    "div",
                    null,
                    el("strong", { style: "font-size:13px;" }, `${state.lang === "fr" ? "Ligne" : "Line"} ${idx + 1} · ${sess.label}`),
                    el("div", { className: "mono", style: "font-size:11px;color:var(--muted);" }, `${sess.phone} · ${sess.pushName}`)
                  ),
                  el(
                    "span",
                    { className: sess.state === "connected" ? "status-badge is-ready" : "status-badge" },
                    el("span", { className: "dot", style: sess.state === "connected" ? "background:#22C55E;" : "background:#F59E0B;" }),
                    sess.state === "connected" ? `${t("waConnected")} (${t("waLive")})` : t("waScanQr")
                  )
                ),
                el(
                  "div",
                  { className: "wa-settings-line-actions" },
                  el(
                    "button",
                    {
                      type: "button",
                      className: "secondary-btn",
                      style: "padding:5px 9px;font-size:11px;",
                      "data-testid": `wa-settings-sync-${sess.id}`,
                      disabled: state.waSyncing ? "disabled" : undefined,
                      onClick: async () => {
                        let targetId = Number(sess.erpId || 0);
                        if (!targetId && state.erpConnected) {
                          await syncWaParametersFromErp();
                          targetId = Number(sess.erpId || 0);
                        }
                        await syncMobileWhatsappNow(targetId);
                      },
                    },
                    state.waSyncing ? t("waSyncingBtn") : t("waSyncNow")
                  ),
                  el(
                    "button",
                    {
                      type: "button",
                      className: "secondary-btn",
                      style: "padding:5px 9px;font-size:11px;",
                      onClick: () => {
                        state.waSettingsOpen = false;
                        state.waQrSessionId = sess.id;
                        render();
                      },
                    },
                    t("waScanQr")
                  )
                )
              )
            ),
            el(
              "div",
              { className: "sheet-section" },
              el(
                "label",
                { className: "toggle-row" },
                el("span", null, t("waReadReceipts")),
                el("input", {
                  type: "checkbox",
                  "data-testid": "wa-toggle-read-receipts",
                  checked: state.waSettings.readReceipts,
                  onChange: (ev) => { state.waSettings.readReceipts = ev.target.checked; saveWaSettings(); },
                })
              ),
              el(
                "label",
                { className: "toggle-row" },
                el("span", null, t("waAlwaysOnline")),
                el("input", {
                  type: "checkbox",
                  "data-testid": "wa-toggle-always-online",
                  checked: state.waSettings.alwaysOnline,
                  onChange: (ev) => { state.waSettings.alwaysOnline = ev.target.checked; saveWaSettings(); },
                })
              ),
              el(
                "label",
                { className: "toggle-row" },
                el("span", null, t("waRejectCalls")),
                el("input", {
                  type: "checkbox",
                  checked: state.waSettings.rejectCalls,
                  onChange: (ev) => { state.waSettings.rejectCalls = ev.target.checked; saveWaSettings(); },
                })
              ),
              el(
                "label",
                { className: "toggle-row" },
                el("span", null, t("waNotifSound")),
                el("input", {
                  type: "checkbox",
                  checked: state.waSettings.notifSound,
                  onChange: (ev) => { state.waSettings.notifSound = ev.target.checked; saveWaSettings(); },
                })
              )
            ),
            el(
              "div",
              { style: "display:flex;gap:8px;justify-content:space-between;flex-wrap:wrap;" },
              el(
                "button",
                {
                  type: "button",
                  className: "danger-btn",
                  "data-testid": "wa-purge-demo-btn",
                  onClick: () => {
                    state.waThreads = state.waThreads.filter(
                      (th) => !th.isSynthetic && th.transportMode === "live" && th.messages.length > 0
                    );
                    callOdooKw("alter3d.whatsapp.message", "rpc_purge_non_live_demo_messages", [], {});
                    showToast(t("waPurgeDone"));
                    render();
                  },
                },
                t("waPurgeDemoBtn")
              ),
              el("button", { type: "button", className: "primary-btn", onClick: closeWaSettings }, t("close"))
            )
          )
        )
      );
    }

    // 5. Client Detail + Launch Ticket Sheet
    if (state.activeClientId) {
      const client = state.clients.find((c) => c.id === state.activeClientId);
      if (client) {
        const tk = client.launchTicket;
        const closeClient = () => {
          state.activeClientId = null;
          render();
          restoreFocusToOpener();
        };
        modals.push(
          el(
            "div",
            {
              className: "modal-backdrop",
              "data-testid": "client-detail-modal",
              onClick: (ev) => {
                if (ev.target === ev.currentTarget) {
                  closeClient();
                }
              },
            },
            el(
              "div",
              { className: "modal-card", role: "dialog", "aria-modal": "true", "aria-labelledby": "client-modal-title" },
              el(
                "div",
                { className: "modal-head" },
                el("h3", { id: "client-modal-title" }, client.name),
                createModalCloseBtn(closeClient, "client-close-btn")
              ),
              el(
                "div",
                { style: "display:flex;justify-content:space-between;font-size:12px;color:var(--muted);" },
                el("span", { className: "mono" }, client.phone),
                el("span", null, `${client.wilaya}${client.totalDa ? ` · ${client.totalDa}` : ""}`)
              ),
              tk && tk.has_ticket !== false
                ? el(
                    "div",
                    { className: "launch-ticket-box", "data-testid": "client-launch-ticket" },
                    el(
                      "div",
                      { className: "launch-ticket-top" },
                      el("span", { className: "sheet-label", style: "color:var(--ink);" }, t("ticketCardTitle")),
                      el("span", { className: "launch-ticket-pct" }, `-${tk.percent}%`)
                    ),
                    el("div", { className: "launch-ticket-code" }, tk.code),
                    el(
                      "div",
                      { className: "launch-ticket-meta" },
                      tk.issued_at ? el("span", null, `${t("ticketIssuedLbl")}: ${tk.issued_at}`) : null,
                      el("span", null, `${t("ticketExpiryLbl")}: ${state.lang === "fr" ? tk.expiry_label : (tk.expiry_label_en || tk.expiry_label)}`),
                      el("span", null, ticketStatusLabel(tk.status))
                    )
                  )
                : el("div", { className: "validation-msg", style: "margin-top:0;" }, t("ticketNone")),
              el(
                "a",
                {
                  className: "primary-btn",
                  style: "text-align:center;text-decoration:none;",
                  href: getValidatedLaunchUrl(),
                  target: "_blank",
                  rel: "noopener noreferrer",
                  "data-testid": "client-modal-launch-link",
                },
                t("ticketOpenLaunchPage")
              ),
              el("button", { type: "button", className: "secondary-btn", onClick: closeClient }, t("close"))
            )
          )
        );
      }
    }

    // 6. QC 2-Point Modal (with Dirty Draft Guard + Required Field Highlight)
    if (state.qcModalJobId) {
      const job = state.queue.find((q) => q.id === state.qcModalJobId);
      if (job) {
        const requestCloseQc = () => {
          requestGuardedAction(() => {
            state.qcModalJobId = null;
            state.formInvalidFields = {};
            render();
            restoreFocusToOpener();
          });
        };
        const dimErr = state.formInvalidFields.qcDim || "";
        const surfErr = state.formInvalidFields.qcSurf || "";
        modals.push(
          el(
            "div",
            {
              className: "modal-backdrop",
              "data-testid": "qc-modal",
              onClick: (ev) => {
                if (ev.target === ev.currentTarget) {
                  requestCloseQc();
                }
              },
            },
            el(
              "div",
              { className: "modal-card", role: "dialog", "aria-modal": "true", "aria-labelledby": "qc-modal-title" },
              el(
                "div",
                { className: "modal-head" },
                el("h3", { id: "qc-modal-title" }, `${t("qcModalTitle")} · ${job.id}`),
                createModalCloseBtn(requestCloseQc, "qc-close-btn")
              ),
              el(
                "label",
                { className: dimErr ? "qc-check-row is-field-invalid" : "qc-check-row" },
                el("input", {
                  type: "checkbox",
                  "data-testid": "qc-dim-checkbox",
                  checked: state.qcDim,
                  "aria-invalid": dimErr ? "true" : "false",
                  onChange: (ev) => {
                    state.qcDim = ev.target.checked;
                    if (state.qcDim) delete state.formInvalidFields.qcDim;
                    render();
                  },
                }),
                el("span", null, t("qcDimLabel"))
              ),
              el(
                "label",
                { className: surfErr ? "qc-check-row is-field-invalid" : "qc-check-row" },
                el("input", {
                  type: "checkbox",
                  "data-testid": "qc-surf-checkbox",
                  checked: state.qcSurf,
                  "aria-invalid": surfErr ? "true" : "false",
                  onChange: (ev) => {
                    state.qcSurf = ev.target.checked;
                    if (state.qcSurf) delete state.formInvalidFields.qcSurf;
                    render();
                  },
                }),
                el("span", null, t("qcSurfLabel"))
              ),
              dimErr || surfErr ? el("div", { className: "field-inline-error", role: "alert" }, t("qcChecksRequired")) : null,
              el(
                "div",
                { style: "display:flex;gap:8px;justify-content:flex-end;" },
                el("button", { type: "button", className: "secondary-btn", onClick: requestCloseQc }, t("cancel")),
                el(
                  "button",
                  {
                    type: "button",
                    className: "primary-btn",
                    disabled: !(state.qcDim && state.qcSurf),
                    "data-testid": "qc-accept-confirm-btn",
                    onClick: async () => {
                      await acceptQcJob(job);
                      restoreFocusToOpener();
                    },
                  },
                  t("qcConfirmBtn")
                )
              )
            )
          )
        );
      }
    }

    // 7. WhatsApp Scan QR Modal
    if (state.waQrSessionId) {
      const sess = state.waSessions.find((s) => s.id === state.waQrSessionId) || state.waSessions[1] || state.waSessions[0];
      const closeQr = () => {
        state.waQrSessionId = null;
        render();
        restoreFocusToOpener();
      };
      const qrPaths = [
        { tag: "rect", x: 10, y: 10, width: 34, height: 34, fill: "none", stroke: "#111B21", "stroke-width": 6 },
        { tag: "rect", x: 20, y: 20, width: 14, height: 14, fill: "#111B21" },
        { tag: "rect", x: 96, y: 10, width: 34, height: 34, fill: "none", stroke: "#111B21", "stroke-width": 6 },
        { tag: "rect", x: 106, y: 20, width: 14, height: 14, fill: "#111B21" },
        { tag: "rect", x: 10, y: 96, width: 34, height: 34, fill: "none", stroke: "#111B21", "stroke-width": 6 },
        { tag: "rect", x: 20, y: 106, width: 14, height: 14, fill: "#111B21" },
        { tag: "path", d: "M56 14h12v12H56zm18 12h12v12H74zM56 42h24v12H56zm-42 18h18v12H14zm30 12h16v18H44zm28-6h24v12H72zm34 0h20v12h-20zm-52 30h16v24H54zm28 0h18v12H82zm28 14h20v20h-20z", fill: "#111B21" },
      ];
      modals.push(
        el(
          "div",
          {
            className: "modal-backdrop",
            "data-testid": "wa-qr-modal",
            onClick: (ev) => {
              if (ev.target === ev.currentTarget) {
                closeQr();
              }
            },
          },
          el(
            "div",
            { className: "modal-card", role: "dialog", "aria-modal": "true", "aria-labelledby": "wa-qr-modal-title" },
            el(
              "div",
              { className: "modal-head" },
              el("h3", { id: "wa-qr-modal-title" }, `${t("waQrTitle")} · ${sess ? sess.label : ""}`),
              createModalCloseBtn(closeQr, "wa-qr-close-btn")
            ),
            el("p", { style: "margin:0;font-size:12px;color:var(--muted);" }, t("waQrHint")),
            el("div", { className: "qr-svg-box" }, svgEl("0 0 140 140", qrPaths, { width: 156, height: 156 })),
            sess ? el("div", { className: "mono", style: "text-align:center;font-size:12px;font-weight:600;" }, `${sess.label} · ${sess.phone}`) : null,
            el("div", { className: "mono", style: "text-align:center;font-size:11px;color:var(--muted);" }, t("waQrCodeLbl")),
            el("button", { type: "button", className: "primary-btn", onClick: closeQr }, t("close"))
          )
        )
      );
    }

    // 8. 3D Tilted Photo Lightbox
    if (state.tiltedModalPiece) {
      const mp = state.tiltedModalPiece;
      const closeTilted = () => {
        state.tiltedModalPiece = null;
        render();
        restoreFocusToOpener();
      };
      const glare = el("div", { className: "tilted-lightbox-glare" });
      const box = el(
        "div",
        {
          className: "tilted-lightbox-card",
          onPointerMove: (ev) => {
            if (isReducedMotion()) return;
            const r = box.getBoundingClientRect();
            const px = Math.max(0, Math.min(1, (ev.clientX - r.left) / Math.max(1, r.width)));
            const py = Math.max(0, Math.min(1, (ev.clientY - r.top) / Math.max(1, r.height)));
            const rx = ((0.5 - py) * 18).toFixed(2);
            const ry = ((px - 0.5) * 18).toFixed(2);
            box.style.transform = `perspective(720px) rotateX(${rx}deg) rotateY(${ry}deg) scale(1.02)`;
            glare.style.background = `radial-gradient(circle at ${Math.round(px * 100)}% ${Math.round(py * 100)}%, rgba(255,255,255,0.28), transparent 62%)`;
          },
          onPointerLeave: () => {
            box.style.transform = "";
            glare.style.background = "";
          },
        },
        el("img", { src: mp.img, alt: state.lang === "fr" ? mp.titleFr : mp.title, style: "width:100%;aspect-ratio:4/3;object-fit:cover;" }),
        glare
      );
      modals.push(
        el(
          "div",
          {
            className: "modal-backdrop",
            "data-testid": "tilted-lightbox-modal",
            onClick: (ev) => {
              if (ev.target === ev.currentTarget) {
                closeTilted();
              }
            },
          },
          el(
            "div",
            { className: "modal-card", role: "dialog", "aria-modal": "true", "aria-labelledby": "tilted-modal-title" },
            el(
              "div",
              { className: "modal-head" },
              el("h3", { id: "tilted-modal-title" }, state.lang === "fr" ? mp.titleFr : mp.title),
              createModalCloseBtn(closeTilted, "tilted-close-btn")
            ),
            box,
            el("p", { style: "margin:0;font-size:12px;color:var(--muted);" }, `${mp.sub} · ${t("tiltedHint")}`),
            el("button", { type: "button", className: "primary-btn", onClick: closeTilted }, t("close"))
          )
        )
      );
    }

    // 9. WhatsApp Media Lightbox Modal
    if (state.waMediaLightbox) {
      const lb = state.waMediaLightbox;
      const closeMediaLightbox = () => {
        state.waMediaLightbox = null;
        render();
        restoreFocusToOpener();
      };
      modals.push(
        el(
          "div",
          {
            className: "modal-backdrop",
            "data-testid": "wa-media-lightbox-modal",
            onClick: (ev) => {
              if (ev.target === ev.currentTarget) {
                closeMediaLightbox();
              }
            },
          },
          el(
            "div",
            { className: "modal-card", role: "dialog", "aria-modal": "true", "aria-labelledby": "wa-media-lb-title" },
            el(
              "div",
              { className: "modal-head" },
              el("h3", { id: "wa-media-lb-title" }, lb.title || t("waMediaPreviewTitle")),
              createModalCloseBtn(closeMediaLightbox, "wa-media-lb-close-btn")
            ),
            el("img", { className: "wa-lightbox-img", src: lb.url, alt: lb.title || t("waMediaPhoto") }),
            el(
              "div",
              { style: "display:flex;gap:8px;justify-content:space-between;flex-wrap:wrap;" },
              el(
                "a",
                {
                  className: "secondary-btn",
                  style: "text-decoration:none;display:inline-flex;align-items:center;gap:5px;",
                  href: lb.url,
                  target: "_blank",
                  rel: "noopener noreferrer",
                  download: lb.filename || "media",
                },
                iconSvg("download", 14),
                el("span", null, t("waDownload"))
              ),
              el("button", { type: "button", className: "primary-btn", onClick: closeMediaLightbox }, t("close"))
            )
          )
        )
      );
    }

    // 10. Dirty Draft Confirmation Modal (Save / Discard / Cancel with Strict Validation)
    if (state.dirtyLeavePrompt) {
      const prompt = state.dirtyLeavePrompt;
      const cancelDirty = () => {
        state.dirtyLeavePrompt = null;
        render();
      };
      modals.push(
        el(
          "div",
          {
            className: "modal-backdrop",
            "data-testid": "mobile-dirty-leave-modal",
            onClick: (ev) => {
              if (ev.target === ev.currentTarget) {
                cancelDirty();
              }
            },
          },
          el(
            "div",
            { className: "modal-card", role: "dialog", "aria-modal": "true", "aria-labelledby": "dirty-leave-title" },
            el(
              "div",
              { className: "modal-head" },
              el("h3", { id: "dirty-leave-title" }, t("unsavedTitle")),
              createModalCloseBtn(cancelDirty, "dirty-leave-close-btn")
            ),
            el("p", { style: "margin:0;font-size:13px;color:var(--muted);" }, t("unsavedBody")),
            el(
              "div",
              { className: "dirty-modal-actions" },
              el(
                "button",
                {
                  type: "button",
                  className: "secondary-btn",
                  disabled: Boolean(prompt.busy),
                  "data-testid": "dirty-leave-cancel",
                  onClick: cancelDirty,
                },
                t("cancel")
              ),
              el(
                "button",
                {
                  type: "button",
                  className: "danger-btn",
                  disabled: Boolean(prompt.busy),
                  "data-testid": "dirty-leave-discard",
                  onClick: () => {
                    const nextAction = prompt.onProceed;
                    discardDirtyContext(prompt.ctx);
                    state.dirtyLeavePrompt = null;
                    if (typeof nextAction === "function") {
                      nextAction();
                    } else {
                      render();
                    }
                  },
                },
                t("dirtyDiscardBtn")
              ),
              el(
                "button",
                {
                  type: "button",
                  className: "primary-btn",
                  disabled: Boolean(prompt.busy),
                  "data-testid": "dirty-leave-save",
                  onClick: async () => {
                    if (prompt.busy) return;
                    prompt.busy = true;
                    render();
                    const saved = await attemptSaveDirtyContext(prompt.ctx);
                    prompt.busy = false;
                    if (!saved) {
                      state.dirtyLeavePrompt = null;
                      render();
                      return;
                    }
                    const nextAction = prompt.onProceed;
                    state.dirtyLeavePrompt = null;
                    if (typeof nextAction === "function") {
                      nextAction();
                    } else {
                      render();
                    }
                  },
                },
                t("dirtySaveBtn")
              )
            )
          )
        )
      );
    }

    return modals;
  }

  // ---------------------------------------------------------------------------
  // Navigation & Chrome (Header with Drawer Toggle + React Bits Back Pill)
  // ---------------------------------------------------------------------------
  const NAV_ITEMS = [
    { key: "overview", labelKey: "navOverview", icon: "overview" },
    { key: "printers", labelKey: "navPrinters", icon: "printers" },
    { key: "whatsapp", labelKey: "navComms", icon: "whatsapp" },
    { key: "workshop", labelKey: "navWorkshop", icon: "workshop" },
    { key: "connect", labelKey: "navConnect", icon: "connect" },
  ];

  function getDrawerGroups() {
    const fr = state.lang === "fr";
    const canShowWaSettings = !state.erpConnected || state.canViewWhatsapp || state.waSessions.length > 0;
    const canShowLaunchLink = !state.erpConnected || state.canViewFinancial || state.canPurchasing;
    const dailyGroups = [
      {
        key: "workshop",
        icon: "printers",
        label: fr ? "Atelier" : "Workshop",
        subs: [
          { label: fr ? "File d'impression" : "Print Queue", go: () => switchRoute("printers") },
          { label: fr ? "Imprimantes" : "Printers", go: () => switchRoute("printers") },
          { label: fr ? "Bobines" : "Spools", go: () => switchRoute("workshop", { workshopTab: "sales_stock" }) },
          { label: fr ? "Moules" : "Molds", go: () => switchRoute("workshop", { workshopTab: "molds" }) },
        ],
      },
      {
        key: "discuss",
        icon: "whatsapp",
        label: fr ? "Discussions" : "Chats",
        subs: [
          { label: "WhatsApp", go: () => switchRoute("whatsapp", { waPane: "list" }) },
          { label: fr ? "Discussion équipe" : "Team Chat", go: () => switchRoute("whatsapp") },
        ],
      },
      {
        key: "clients",
        icon: "clients",
        label: fr ? "Clients" : "Clients",
        subs: [
          { label: fr ? "Clients" : "Clients", go: () => switchRoute("workshop", { workshopTab: "clients" }) },
          {
            label: fr ? "Tickets lancement" : "Launch Tickets",
            go: () => {
              switchRoute("workshop", { workshopTab: "clients" });
              state.activeClientId = (state.clients[0] && state.clients[0].id) || null;
              render();
            },
          },
        ],
      },
      {
        key: "sales",
        icon: "sales",
        label: fr ? "Ventes" : "Sales",
        subs: [
          { label: fr ? "Devis" : "Quotes", go: () => switchRoute("workshop", { workshopTab: "sales_stock" }) },
          { label: fr ? "Bons de Livraison" : "Delivery Notes", go: () => switchRoute("workshop", { workshopTab: "bons_livraison" }) },
        ],
      },
      ...(state.canPurchasing || !state.erpConnected
        ? [
            {
              key: "purchases",
              icon: "purchases",
              label: fr ? "Achats" : "Purchases",
              subs: [
                { label: fr ? "Commandes d'achat" : "Purchase Orders", go: () => switchRoute("workshop", { workshopTab: "purchases" }) },
              ],
            },
          ]
        : []),
      ...(state.canViewFinancial
        ? [
            {
              key: "expenses",
              icon: "expenses",
              label: fr ? "Dépenses" : "Expenses",
              subs: [
                { label: fr ? "Charges & Reçus" : "Expenses & Receipts", go: () => switchRoute("workshop", { workshopTab: "expenses" }) },
                { label: "3 Caisses", go: () => switchRoute("overview") },
              ],
            },
          ]
        : []),
      {
        key: "stock",
        icon: "stock",
        label: fr ? "Stock" : "Inventory",
        subs: [
          { label: fr ? "Produits" : "Products", go: () => switchRoute("workshop", { workshopTab: "products" }) },
          { label: fr ? "Bobines" : "Spools", go: () => switchRoute("workshop", { workshopTab: "sales_stock" }) },
        ],
      },
      {
        key: "shipping",
        icon: "shipping",
        label: fr ? "Expéditions" : "Shipping",
        subs: [
          { label: fr ? "Colis Yalidine" : "Yalidine Parcels", go: () => switchRoute("workshop", { workshopTab: "shipping" }) },
          { label: fr ? "Retraits comptoir" : "Counter Pickups", go: () => switchRoute("workshop", { workshopTab: "shipping" }) },
        ],
      },
      {
        key: "pieces",
        icon: "pieces",
        label: fr ? "Pièces clients" : "Client Pieces",
        directGo: () => switchRoute("workshop", { workshopTab: "molds" }),
        subs: [],
      },
    ];

    const settingsSubs = [
      ...(canShowWaSettings
        ? [{
            label: fr ? "Sessions WhatsApp" : "WhatsApp Lines",
            go: () => {
              state.railOpen = false;
              switchRoute("whatsapp");
              state.waSettingsOpen = true;
              syncWaParametersFromErp();
              render();
            },
          }]
        : []),
      {
        label: fr ? "Personnaliser accueil" : "Home Layout",
        go: () => {
          state.railOpen = false;
          state.customizeModalOpen = true;
          render();
        },
      },
      {
        label: fr ? "Mon profil" : "My Profile",
        go: () => {
          state.railOpen = false;
          state.profileDraftName = state.profile.name;
          state.profileError = "";
          state.profileModalOpen = true;
          render();
        },
      },
      { label: fr ? "Connexion ERP" : "ERP Connection", go: () => switchRoute("connect") },
      ...(canShowLaunchLink
        ? [{
            label: fr ? "Page lancement" : "Launch Page",
            go: () => {
              state.railOpen = false;
              window.open(getValidatedLaunchUrl(), "_blank", "noopener,noreferrer");
              render();
            },
          }]
        : []),
      { label: fr ? "Aide-mémoire" : "Shop Checklist", go: () => switchRoute("connect") },
    ];

    return [
      ...dailyGroups,
      {
        key: "parametres",
        icon: "gear",
        sectionDivider: fr ? "Paramètres" : "Settings",
        label: fr ? "Paramètres" : "Settings",
        subs: settingsSubs,
      },
    ];
  }

  function renderHeader() {
    const unreadCount = state.notifications.filter((n) => n.unread).length;
    const modeIcon = state.mode === "dark" ? "moon" : state.mode === "light" ? "sun" : "mix";
    const modeLbl = state.mode === "dark" ? t("modeDark") : state.mode === "light" ? t("modeLight") : t("modeMix");
    const showBack = canGoBack();

    const avatarNode = el(
      "span",
      { className: "profile-avatar-sq" },
      state.profile.photoUrl
        ? el("img", {
            src: state.profile.photoUrl,
            alt: state.profile.name,
            onError: () => {
              state.profile.photoUrl = "";
              try {
                window.localStorage.removeItem(STORAGE_KEYS.profilePhoto);
              } catch (_e) {}
              render();
            },
          })
        : getInitials(state.profile.name)
    );

    return el(
      "header",
      { className: "app-header" },
      el(
        "div",
        { className: "header-row-top" },
        el(
          "div",
          {
            className: "brand-lockup",
            role: "button",
            tabindex: "0",
            "data-testid": "brand-home-btn",
            onClick: () => switchRoute("overview"),
            onKeyDown: (ev) => {
              if (ev.key === "Enter" || ev.key === " ") {
                ev.preventDefault();
                switchRoute("overview");
              }
            },
          },
          brandMarkSvg(22),
          el(
            "span",
            { className: "brand-wordmark" },
            el("span", { className: "w-alter" }, "Alter"),
            el("span", { className: "w-studio" }, "3D PRINT")
          )
        ),
        el(
          "div",
          { className: "header-tools" },
          el(
            "button",
            {
              type: "button",
              className: "tool-pill",
              "data-testid": "tone-toggle-btn",
              onClick: cycleThemeMode,
            },
            iconSvg(modeIcon, 14),
            el("span", null, modeLbl)
          ),
          el(
            "button",
            {
              type: "button",
              className: "tool-pill",
              "data-testid": "lang-toggle-btn",
              onClick: () => {
                state.lang = state.lang === "en" ? "fr" : "en";
                saveKey(STORAGE_KEYS.lang, state.lang);
                render();
              },
            },
            state.lang.toUpperCase()
          ),
          el(
            "button",
            {
              type: "button",
              className: "icon-bell-btn",
              "aria-label": t("notifTitle"),
              "data-testid": "notif-bell-btn",
              onClick: () => {
                lastOverlayOpenerTestId = "notif-bell-btn";
                state.notifModalOpen = true;
                render();
              },
            },
            iconSvg("bell", 15),
            unreadCount > 0
              ? el("span", { className: "notif-badge", "data-testid": "notif-badge" }, String(unreadCount))
              : null
          ),
          el(
            "button",
            {
              type: "button",
              className: "profile-pill-btn",
              "data-testid": "user-profile-pill",
              onClick: () => {
                lastOverlayOpenerTestId = "user-profile-pill";
                state.profileDraftName = state.profile.name;
                state.profileError = "";
                state.formInvalidFields = {};
                state.profileModalOpen = true;
                render();
              },
            },
            avatarNode,
            el("span", { className: "profile-name-lbl", "data-testid": "user-profile-name" }, state.profile.name)
          )
        )
      ),
      el(
        "div",
        { className: "header-row-sub" },
        el(
          "div",
          { className: "header-sub-left" },
          el(
            "button",
            {
              type: "button",
              className: "rail-toggle-under-logo",
              "aria-label": t("railSubtitle"),
              "data-testid": "open-rail-btn",
              onClick: () => {
                lastOverlayOpenerTestId = "open-rail-btn";
                state.railOpen = true;
                render();
              },
            },
            iconSvg("menu", 15),
            el("span", null, t("menuBtn"))
          ),
          showBack
            ? el(
                "button",
                {
                  type: "button",
                  className: "rb-back-pill",
                  "data-testid": "mobile-back-btn",
                  "aria-label": t("backBtn"),
                  onClick: () => performGoBack(),
                },
                el("span", { className: "rb-back-arrow", "aria-hidden": "true" }, iconSvg("back", 14)),
                el("span", null, t("backBtn"))
              )
            : null
        ),
        el(
          "div",
          { className: "header-sub-right" },
          el(
            "button",
            {
              type: "button",
              className: "customize-pill-btn",
              "data-testid": "open-customize-btn",
              onClick: () => {
                lastOverlayOpenerTestId = "open-customize-btn";
                state.customizeModalOpen = true;
                render();
              },
            },
            iconSvg("sliders", 13),
            el("span", null, t("customizeBtn"))
          ),
          (() => {
            const isUnreachable = !state.online || Boolean(state.connectionIssue);
            const hasSyncError = !isUnreachable && state.erpConnected && Boolean(state.liveBundleError);
            const isLiveErpHealthy = !isUnreachable && !hasSyncError && state.erpConnected && state.sessionStatus === "ok";
            const isDemoMode = !isUnreachable && !state.erpConnected && state.sessionStatus === "ok";
            const netChipCls = isUnreachable || hasSyncError || (!state.erpConnected && state.sessionStatus !== "ok")
              ? "net-chip is-offline"
              : isDemoMode
                ? "net-chip is-demo"
                : "net-chip";
            const netChipLbl = isUnreachable
              ? t("offline")
              : hasSyncError
                ? t("syncErrorChip")
                : isLiveErpHealthy
                  ? t("online")
                  : isDemoMode
                    ? t("demoModeChip")
                    : t("disconnectedChip");
            return el(
              "div",
              { className: netChipCls, "data-testid": "net-chip" },
              el("span", { className: "net-dot" }),
              el("span", null, netChipLbl)
            );
          })()
        )
      )
    );
  }

  function renderLateralRailDrawer() {
    if (!state.railOpen) return null;
    const groups = getDrawerGroups();
    const closeRail = () => {
      state.railOpen = false;
      render();
      restoreFocusToOpener();
    };

    return el(
      "div",
      {
        className: "rail-backdrop",
        "data-testid": "lateral-rail-drawer",
        onClick: (ev) => {
          if (ev.target === ev.currentTarget) {
            closeRail();
          }
        },
      },
      el(
        "aside",
        { className: "rail-drawer", role: "dialog", "aria-modal": "true", "aria-label": t("railSubtitle") },
        el(
          "div",
          { className: "rail-head" },
          el(
            "div",
            { className: "brand-lockup" },
            brandMarkSvg(22),
            el(
              "div",
              null,
              el("div", { style: "font-weight:700;font-size:14px;" }, t("railTitle")),
              el("div", { style: "font-size:11px;color:var(--shell-muted);" }, t("railSubtitle"))
            )
          ),
          el(
            "button",
            {
              type: "button",
              className: "rail-close-btn",
              "data-testid": "rail-close-btn",
              "aria-label": t("close"),
              title: t("close"),
              onClick: closeRail,
            },
            "×"
          )
        ),
        el(
          "nav",
          { className: "rail-nav-list" },
          groups.map((grp) => {
            const hasSubs = Array.isArray(grp.subs) && grp.subs.length > 0;
            const isOpen = hasSubs && Boolean(state.railExpandedGroups[grp.key]);
            return el(
              "div",
              { className: "rail-group", "data-testid": `rail-group-${grp.key}` },
              grp.sectionDivider ? el("div", { className: "rail-section-divider" }, grp.sectionDivider) : null,
              el(
                "button",
                {
                  type: "button",
                  className: isOpen ? "rail-nav-item is-active" : "rail-nav-item",
                  "data-testid": `rail-toggle-${grp.key}`,
                  "aria-expanded": hasSubs ? (isOpen ? "true" : "false") : undefined,
                  onClick: () => {
                    if (!hasSubs && typeof grp.directGo === "function") {
                      grp.directGo();
                      return;
                    }
                    state.railExpandedGroups[grp.key] = !isOpen;
                    render();
                  },
                },
                el(
                  "span",
                  { className: "rail-nav-left" },
                  iconSvg(grp.icon, 16),
                  el("span", null, grp.label)
                ),
                hasSubs ? el("span", { className: isOpen ? "rail-chevron is-open" : "rail-chevron" }, "▸") : null
              ),
              isOpen
                ? el(
                    "div",
                    { className: "rail-sublist", "data-testid": `rail-sublist-${grp.key}` },
                    grp.subs.map((sub) =>
                      el(
                        "button",
                        { type: "button", className: "rail-subitem", onClick: sub.go },
                        sub.label
                      )
                    )
                  )
                : null
            );
          })
        ),
        el(
          "div",
          { className: "rail-foot" },
          el(
            "button",
            {
              type: "button",
              className: "danger-btn rail-logout-btn",
              "data-testid": "rail-logout-btn",
              onClick: () => {
                performLogout();
              },
            },
            t("logoutBtn")
          )
        )
      )
    );
  }

  function renderSessionStatusBanner() {
    const isExpired = state.sessionStatus === "session_expired";
    const isLoggedOut = state.sessionStatus === "logged_out";
    const isOffline = !state.online || (state.connectionIssue === "offline" && Boolean(state.erpConnected));
    if (!isExpired && !isLoggedOut && !isOffline) {
      return null;
    }
    const title = isExpired
      ? t("sessionExpiredTitle")
      : isLoggedOut
        ? t("loggedOutBannerTitle")
        : t("offlineBannerTitle");
    const body = isExpired
      ? t("sessionExpiredBody")
      : isLoggedOut
        ? t("loggedOutBannerBody")
        : t("offlineBannerBody");
    return el(
      "div",
      {
        className: isExpired || isLoggedOut ? "session-status-banner is-expired" : "session-status-banner is-offline",
        role: "alert",
        "data-testid": "session-offline-banner",
      },
      el(
        "div",
        { className: "session-status-text" },
        el("strong", null, title),
        el("span", null, body)
      ),
      el(
        "div",
        { className: "session-status-actions" },
        el(
          "button",
          {
            type: "button",
            className: "secondary-btn",
            disabled: state.retryingConnection,
            "data-testid": "banner-retry-btn",
            onClick: async () => {
              if (state.retryingConnection) return;
              state.retryingConnection = true;
              render();
              const ok = await syncProfileFromErp(false, true);
              state.retryingConnection = false;
              if (ok) {
                state.sessionStatus = "ok";
                state.connectionIssue = "";
              }
              render();
            },
          },
          state.retryingConnection ? t("retryingBtn") : t("retryBtn")
        ),
        el(
          "button",
          {
            type: "button",
            className: "primary-btn",
            "data-testid": "banner-reconnect-btn",
            onClick: () => {
              switchRoute("connect");
            },
          },
          t("reconnectBtn")
        )
      )
    );
  }

  function renderBottomDock() {
    return el(
      "nav",
      { className: "bottom-dock", "aria-label": "Dock", "data-testid": "bottom-dock" },
      el(
        "div",
        { className: "dock-inner" },
        NAV_ITEMS.map((item) =>
          el(
            "button",
            {
              type: "button",
              className: state.route === item.key ? "dock-item is-active" : "dock-item",
              "data-testid": `dock-${item.key}`,
              onClick: (ev) => {
                triggerClickSpark(ev.clientX || 180, ev.clientY || 780);
                switchRoute(item.key);
              },
            },
            iconSvg(item.icon, 17),
            el("span", null, t(item.labelKey))
          )
        )
      )
    );
  }

  function renderToastOnly() {
    const existing = document.querySelector(".app-toast");
    if (existing) existing.remove();
    if (state.toast) {
      document.body.appendChild(el("div", { className: "app-toast", role: "status" }, state.toast));
    }
  }

  function render() {
    cancelWakeRafs();
    applyThemeAttrs();
    const root = document.getElementById("app-root");
    if (!root) return;

    const prevScrollY = typeof window !== "undefined" ? window.scrollY : 0;
    const activeEl = typeof document !== "undefined" ? document.activeElement : null;
    let restoreFocus = null;
    if (
      activeEl &&
      root.contains(activeEl) &&
      (activeEl.tagName === "INPUT" || activeEl.tagName === "TEXTAREA" || activeEl.tagName === "SELECT")
    ) {
      const fKey = activeEl.getAttribute("data-focus-key") || activeEl.getAttribute("data-testid") || "";
      if (fKey) {
        restoreFocus = {
          key: fKey,
          attr: activeEl.hasAttribute("data-focus-key") ? "data-focus-key" : "data-testid",
          start: typeof activeEl.selectionStart === "number" ? activeEl.selectionStart : null,
          end: typeof activeEl.selectionEnd === "number" ? activeEl.selectionEnd : null,
        };
      }
    }

    let screenNode;
    if (state.route === "printers") screenNode = renderPrinters();
    else if (state.route === "whatsapp") screenNode = renderWhatsAppAndVoice();
    else if (state.route === "workshop") screenNode = renderWorkshop();
    else if (state.route === "connect") screenNode = renderConnectErp();
    else screenNode = renderOverview();

    const statusBanner = renderSessionStatusBanner();
    const mainNode = el("main", { className: "app-main" }, statusBanner, screenNode);

    mainNode.addEventListener("pointermove", (ev) => {
      if (isReducedMotion()) return;
      const card = ev.target instanceof Element ? ev.target.closest(".rb-card") : null;
      if (card) {
        const r = card.getBoundingClientRect();
        card.style.setProperty("--mx", `${Math.round(ev.clientX - r.left)}px`);
        card.style.setProperty("--my", `${Math.round(ev.clientY - r.top)}px`);
      }
    });

    root.replaceChildren(
      ...[
        renderHeader(),
        mainNode,
        renderBottomDock(),
        renderLateralRailDrawer(),
        ...renderModals(),
      ].filter(Boolean)
    );
    renderToastOnly();
    if (typeof window !== "undefined" && prevScrollY > 0) {
      window.scrollTo(0, prevScrollY);
    }
    if (restoreFocus) {
      const nextEl = root.querySelector(`[${restoreFocus.attr}="${restoreFocus.key}"]`);
      if (nextEl && typeof nextEl.focus === "function") {
        nextEl.focus({ preventScroll: true });
        if (restoreFocus.start !== null && typeof nextEl.setSelectionRange === "function") {
          try {
            nextEl.setSelectionRange(restoreFocus.start, restoreFocus.end ?? restoreFocus.start);
          } catch (_err) {}
        }
      }
    }
  }

  document.addEventListener("keydown", (ev) => {
    if (ev.key === "Escape") {
      if (closeTopOverlay()) {
        ev.preventDefault();
      }
    }
  });

  window.addEventListener("online", () => {
    state.online = true;
    state.connectionIssue = "";
    render();
  });
  window.addEventListener("offline", () => {
    state.online = false;
    state.connectionIssue = "offline";
    render();
  });

  document.addEventListener("DOMContentLoaded", () => {
    purgeLegacySensitiveCache();
    restartSpiritualTimer();
    render();
    syncProfileFromErp(true);
  });
})();
