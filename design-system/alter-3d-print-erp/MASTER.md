# Design System Master File — Alter 3D Print ERP

> **LOGIC:** When building a specific page, first check `design-system/alter-3d-print-erp/pages/[page-name].md`.
> If that file exists, its rules **override** this Master file.
> If not, strictly follow the rules below.

---

**Project:** Alter 3D Print ERP
**Canonical Visual Direction (Batch 1 Pilot — Active Default):** Matte React Bits (`react_bits_matte`) anchored to the owner-approved reference `Alter_ERP_React_Bits_Dashboard.html` (`SHA-256: 3b919842d35b8bbdf95e42ce3013bedfb4204bbbe6d07e94ece05163230a6c74`).
**Preserved Legacy Theme:** CoreUI Cobalt Light (`coreui_cobalt_light` / `vision_cornell_light`) and Carbon Night Mode (`vision_cornell_dark`), selectable per user via Dashboard Preferences while preserving all saved `alter3d.dashboard.widget` layouts (`width_mode`, `height_mode`, `sequence`, `is_visible`).
**Scope Notice (Batch 1):** Matte React Bits tokens and component styles are strictly scoped inside `.o_alter3d_workspace_root.o_theme_react_bits_matte` so zero CSS leaks onto adjacent native Odoo list, form, kanban, or settings views prior to Batch 2 rollout.

---

## Canonical Tokens — Matte React Bits (`react_bits_matte`)

### Color Palette

| Role | Hex / Value | CSS Variable | Usage |
|------|-------------|--------------|-------|
| Matte Canvas | `#120F17` | `--rb-canvas` | Primary Overview background |
| Matte Sidebar | `#0E0B13` | `--rb-side` | Left module navigation rail (`196px` desktop, `160px` <=980px, horizontal <=660px) |
| Panel Surface | `#18141F` | `--rb-pane` | Modals, secondary disclosures, collapsible cards |
| Hairline Border | `#FFFFFF16` | `--rb-line` | Dividers, table rules, topbar/sidebar strokes |
| Magic Bento Card Surface | `linear-gradient(180deg, #1A1820 0%, #121116 100%)` | `--mb-surface` | Overview Bento cards exclusively |
| Signature Cobalt | `#166FFF` | `--rb-blue` | Original Alter 3D Print symbol & brand mark |
| Soft Cobalt Accent | `#AFCCFF` | `--rb-accent` | Secondary text links (`Workshop ↗`), subtle focus/accent highlights |
| Production Print Bar | `#679AFF` | `.o_rb_bar_print` | Print jobs series in Production chart |
| Production Mold Bar | `#575064` | `.o_rb_bar_mold` | Mold jobs series in Production chart |
| Primary Ink | `#F4F2F7` | `--rb-ink` | Headings, KPI figures, primary CTA background (`#141118` ink) |
| Muted Ink | `#A8A3AF` | `--rb-muted` | Secondary captions, table headers, sidebar inactive items |
| QC Done / Error | `#22C55E` / `#EF4444` | `--sm-done` / `--sm-error` | `StatusMark` completion check and failure cross |

### Typography (`18B` — Locally Hosted, Zero CDN)

- **Primary UI Font:** `Geist` (`100 900`, `addons/alter3d_workspace_ui/static/src/fonts/geist-latin.woff2`, SIL OFL 1.1)
- **Technical Monospace Font:** `Geist Mono` (`100 900`, `addons/alter3d_workspace_ui/static/src/fonts/geist-mono-latin.woff2`, SIL OFL 1.1) with `font-variant-numeric: tabular-nums`
- **Role-Based Type Scale:**
  - Overview `H1` (`Operations` / `Opérations`): `42px`, weight `500`, line-height `1.1`, tracking `-0.036em` (`29px` at `<=660px`)
  - Body text: `16px`, weight `400`, line-height `1.5`
  - Tile headings (`H2`): `16px`, weight `500`, tracking `-0.017em`
  - Section headings (`Print queue`): `19px`, weight `500`, line-height `1.25`
  - KPI metric values: `clamp(22px, 3vw, 35px)`, weight `500`, `Geist Mono`, tracking `-0.07em`
  - Fleet progress `%`: `37.5px`, weight `500`, `Geist Mono`, tracking `-0.058em`
- **Brand Assets:**
  - Sidebar header: `static/src/img/react_bits/alt-horizontal.svg` (`width: 119px` desktop, `95px` mobile)
  - Sidebar footer: `static/src/img/react_bits/alt-symbol.svg` (`26x26`) + `Alter 3D Print`
  - Matte P1S hardware visual: `static/src/img/printers/bambu_p1s_matte.png` (preserving existing `bambu_p1s.png`, `bambu_a1.png`, `bambu_ams.png`, `bambu_ams_lite.png`)

### Radius & Component Discipline

- **`32px` border radius is reserved strictly for Magic Bento (`1A`) Overview cards.**
- Buttons & nav pills: `8px` radius (`#211B2A` secondary, `#F4F2F7` / `#141118` primary)
- RubberSegment (`8B`): `10px` track (`#27272A`), `7px` thumb (`#FAFAFA` with `#18181B` active ink)
- Modals / dialogs: `23px` radius (`#191421` surface, `#FFFFFF24` border)
- Toast notices: `11px` radius (`#221D2C` surface, `#A2DBBC` check mark)

### Batch 1 Implemented React Bits Components (OWL 2 Native Ports)

All effects live under `addons/alter3d_workspace_ui/static/src/components/react_bits/` with MIT/OFL attribution preserved in `static/src/licenses/`, dynamic `prefers-reduced-motion: reduce` support, and full `onWillUnmount` timer/RAF/listener teardown:

| Choice | Component | Implementation Path | State |
|--------|-----------|---------------------|-------|
| `1A` | Magic Bento (`32px`, 4-col `129px` rows, `11px` gap, pointer glow/rim/tilt/wave/stagger) | `react_bits/magic_bento_engine.esm.js` | Implemented (Batch 1) |
| `2B` | Click Spark (2D canvas burst on New quotation, Fleet Sync, Accept QC) | `react_bits/click_spark.esm.js` | Implemented (Batch 1) |
| `5B` | Count Up (`tabular-nums` animated KPI & fleet `%`) | `react_bits/count_up.esm.js` | Implemented (Batch 1) |
| `8B` | Rubber Segment (`7 days \| 30 days \| 90 days` sliding/draggable clip-path thumb) | `react_bits/rubber_segment.esm.js` | Implemented (Batch 1) |
| `11A` | Status Mark (SVG ring/spin/dashed/green-check/red-cross in Print queue & modal) | `react_bits/status_mark.esm.js` | Implemented (Batch 1) |
| `13A` | Lattice Loader (3×3 orbit grid + tenths timer on Fleet Sync) | `react_bits/lattice_loader.esm.js` | Implemented (Batch 1) |
| `18B` | Geist & Geist Mono local `@font-face` | `static/src/fonts/geist*.woff2` | Implemented (Batch 1) |

Pending selections (`3A` Animated List, `4B` Recharts animated bars, `6B` Line Sidebar, `7` Dock/ChromaGrid, `9A` Animated Content, `10A` Stepper, `12B` Slosh Gauge, `14A+B` Swipe Toast/Bell effect, `15B` Folder Float, `16A` Model Viewer, `17A+B` Squish Switch/Jelly Radio) remain cleanly documented as pending for Batches 2–5.

---

## Preserved Legacy Theme — CoreUI Cobalt Light (`coreui_cobalt_light` / `vision_cornell_light`)

Retained for backward compatibility and user choice via the Layout / Customize drawer:

- **Palette:** Signature Cobalt `#166FFF`, Main Carbon `#111318`, Light Surface `#F3F6FA`, Card Surface `#FFFFFF`, Border `#D8E0EC`, CoreUI semantic accents (`#166FFF`, `#3399FF`, `#F9B115`, `#E55353`, `#2EB85C`).
- **Grid & Persistence:** 12-column CSS Grid (`quarter` 3/12, `small` 4/12, `golden_minor` 5/12, `medium` 6/12, `golden_major` 7/12, `wide` 8/12, `full` 12/12) and height modes (`auto`, `compact`, `golden` 356px, `tall` 520px), persisted per `(user_id, company_id)` in `alter3d.dashboard.widget`.
- **Anti-AI-Slop Rules:** Real hardware PNG photos only, zero decorative KPI pill spam, WCAG AA contrast, zero global CSS overrides from Batch 1 leaking into native Odoo views.
