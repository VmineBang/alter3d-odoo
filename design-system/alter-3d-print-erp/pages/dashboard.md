# Dashboard Page Overrides — Alter 3D Print Operations Overview

> **PROJECT:** Alter 3D Print ERP
> **Action Tag:** `alter3d_adjustable_workspace` (`Alter3dAdjustableWorkspace`)
> **Base Master:** `design-system/alter-3d-print-erp/MASTER.md`

---

## Batch 1 Pilot — Matte React Bits Overview (`react_bits_matte`, Default)

### Shell & Navigation Geometry

- **Left Sidebar (`#0E0B13`, `196px` desktop, `160px` `<=980px`, horizontal top bar `<=660px`):**
  - Top wordmark: `alt-horizontal.svg` (`width: 119px`, `95px` mobile), resets/replays Overview.
  - 6 RBAC-filtered primary module routes using `24×24` `stroke-width="1.6"` outline SVG icons:
    1. `Overview` / `Vue d'ensemble` (`grid`)
    2. `Workshop` / `Atelier` (`printer` -> `alter3d_print_engine.action_alter3d_print_job`)
    3. `Orders` / `Commandes` (`doc` -> `sale.action_orders`, hidden for workshop-only roles)
    4. `Inventory` / `Stock` (`spool` -> `alter3d_filament.action_alter3d_filament_spool`)
    5. `Shipping` / `Expéditions` (`truck` -> `alter3d_shipping.action_alter3d_shipments`, hidden for operator-only role)
    6. `Client pieces` / `Pièces clients` (`cube` -> `alter3d_documents.action_alter3d_client_piece`)
  - Subtle collapsed `"More apps"` / `"Plus d'apps"` disclosure exposing all remaining RBAC-allowed ERP actions from `sidebar_groups`.
  - Pinned footer: `alt-symbol.svg` (`26×26`) + `Alter 3D Print` (company tooltip).
- **Top Bar (`min-height: 57px`, `padding: 0 30px`, `1px solid #FFFFFF16` bottom rule):**
  - Left breadcrumb: `Workspace / Overview` (`Espace / Vue d'ensemble` in FR).
  - Right controls: compact `FR | EN` ERP language switcher (`rpc_switch_user_language`), `Layout` drawer button (theme switcher + saved card preferences), `34×34` Bell notification toggle (`aria-pressed`).
- **Page Heading (`margin-bottom: 19px`):**
  - `H1` `Operations` (`Opérations`) at `42px` weight `500`, `line-height: 1.1`, `letter-spacing: -0.036em` (`29px` on phone).
  - Right actions: `Replay` button (replays MagicBento stagger + CountUp + reloads live Odoo RPC) and `ClickSpark`-wrapped `+ New quotation` primary button (or role-safe `Open queue` for workshop-only roles).

### Magic Bento 4-Column Grid (`1A`, `radius: 32px`, `rowHeight: 129px`, `gap: 11px`)

Responsive collapse matches `MagicBento.jsx` (`MIN_CELL = 150px`, `MIN_PAIR = 200px` -> 4 cols at `1440×975`, 2 cols on tablet, 1 col at `390×844`):

1. **`Production` (`2×2`):** `RubberSegment` (`8B`, `7 days | 30 days | 90 days`) + dual vertical bars (`Prints` `#679AFF`, `Molds` `#575064`, 25% gridlines) fed by real company-scoped `alter3d.print.job` and `alter3d.mold.job` counts.
2. **`Confirmed sales` / `Completed jobs` (`1×1`):** `CountUp` (`5B`) `Confirmed sales` (`DZD`) for Owner/Finance/Sales ONLY; non-commercial workshop roles receive `Completed jobs` count with zero currency leakage.
3. **`Active jobs` (`1×1`):** `CountUp` (`5B`) active print + mold jobs.
4. **`Printer fleet` (`2×2`):** Primary owned Bambu printer (`bambu_p1s_matte.png` for P1S/X1, `bambu_a1.png` for A1), mono job ref, `37.5px` `CountUp` `%`, ETA, `ClickSpark` + `LatticeLoader` (`13A`) `Sync` button (`rpc_sync_watchtower_printer`, staff-gated), `Open workshop` `34×34` arrow button, and secondary printer footer row.
5. **`Dispatch` (`1×1`):** `CountUp` (`5B`) pending/active shipments.
6. **`Open filament` (`1×1`):** `CountUp` (`5B`) open filament `kg` (2 decimals).

### Print Queue & Collapsible Saved Cockpit Cards

- **`Print queue` section:** Clean 4-column table (`Job`, `Printer`, `Status` via `StatusMark` `11A`, `ETA` mono) with BD-10b customer PII masking for operators. Clicking a row opens a matte modal (`23px` radius) with `StatusMark`, `Open in Odoo`, and `ClickSpark`-wrapped `Accept QC` (`rpc_accept_print_job_qc` enforcing P5-07 attempt + QC gates and workshop RBAC).
- **`Workspace cards & saved layout` disclosure (collapsed by default):** Expands the user's full customizable 12-column Golden-Ratio widget grid (WhatsApp Web, Local ERP Assistant, Social Media Subscribers, Quality Gauge, Financial Cards for Owner/Finance, drag-reorder, corner drag-resize, save, and reset) without crowding the primary `1440×975` frame.

---

## Preserved Legacy Mode — CoreUI Cobalt Light (`coreui_cobalt_light` / `vision_cornell_light`)

Selecting `Alter 3D Print — CoreUI Cobalt Light` (or `vision_cornell_light` / `vision_cornell_dark`) in the Layout / Customize drawer switches seamlessly back to the collapsible `#111318` Carbon sidebar, white header/breadcrumb bar, 4 colored CoreUI sparkline stat cards, and full 12-column Golden-Ratio widget grid using the exact same persisted `alter3d.dashboard.widget` records.
