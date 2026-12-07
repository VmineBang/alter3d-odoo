#!/usr/bin/env python3
"""Idempotent dev/staging UI cleanup script (Pic 9 & Pic 10).

Safe to run via:
    odoo shell -d alter3d_dev --no-http < scripts/cleanup_dev_ui_issues.py
or standalone inside the Odoo container:
    python3 scripts/cleanup_dev_ui_issues.py --db alter3d_dev

Actions (strictly on alter3d_dev / alter3d_test):
  (a) Resolves S00014 & S00015 stray candle stock moves in A3D/Stock without breaking
      GL balance (cancels pending unpicked candle moves, removes stray candle orderpoints,
      zeroes unposted raw candle quants inside _authorized_stock_cursor, and archives
      Alter 3D Print's stray candle products while GL drift remains 0.00 DA).
  (b) Archives duplicate alter3d.social.account rows (<= 1 active card per platform per
      company) and renames legacy "Alter Studio" labels/handles on Alter 3D Print cards.
  (c) Prints a concise verification summary.
"""

import os
import re
import sys

ALLOWED_DEV_DBS = {'alter3d_dev', 'alter3d_test'}

_STRAY_CANDLE_NAME_TERMS = (
    'bougie',
    'cire de soja',
    'fragrance oud',
    'mèche coton',
    'meche coton',
)

_A3D_SOCIAL_CANONICAL = {
    'instagram': (10, 'Instagram — Alter 3D Print', '@alter3dprint.dz'),
    'facebook': (20, 'Facebook — Alter 3D Print', '@alter3dprint.dz'),
    'messenger': (30, 'Messenger — Alter 3D Print', '@alter3dprint.dz'),
    'tiktok': (40, 'TikTok — Alter 3D Print', '@alter3dprint.dz'),
    'telegram': (50, 'Telegram — Alter 3D Print', '@alter3dprint_dz'),
}


def _gl_imbalance_dzd(cr, company_id):
    cr.execute(
        """
        SELECT COALESCE(SUM(aml.debit - aml.credit), 0.0)
          FROM account_move_line aml
          JOIN account_move am ON am.id = aml.move_id
         WHERE am.state = 'posted'
           AND aml.company_id = %s
        """,
        (company_id,),
    )
    row = cr.fetchone()
    return round(float(row[0] or 0.0), 2) if row else 0.0


def _is_candle_company(company, candle_ref=None):
    if not company:
        return False
    if candle_ref and company.id == candle_ref.id:
        return True
    low = (company.name or '').lower()
    return bool('layl' in low or 'candle' in low or getattr(company, 'alter3d_candles_enabled', False))


def _find_alter3d_company(su):
    a3d = su.ref('alter3d_core.company_alter_3d_print_synthetic', raise_if_not_found=False)
    if a3d and a3d.exists():
        return a3d
    for co in su['res.company'].with_context(active_test=False).search([], order='id asc'):
        low = (co.name or '').lower()
        if ('alter' in low or '3d' in low) and 'layl' not in low and 'candle' not in low:
            return co
    return su['res.company'].search([], order='id asc', limit=1)


def _cleanup_stray_candles(su, a3d_co):
    from odoo.addons.alter3d_inventory.models.stock_warehouse_request import _authorized_stock_cursor

    cid = a3d_co.id
    gl_before = _gl_imbalance_dzd(su.cr, cid)

    TmplAll = su['product.template'].with_context(active_test=False)
    a3d_tmpls = TmplAll.search([('company_id', '=', cid)])
    stray_tmpls = a3d_tmpls.filtered(
        lambda t: getattr(t, 'alter3d_catalog_type', False) == 'candle'
        or any(term in (t.name or '').lower() for term in _STRAY_CANDLE_NAME_TERMS)
    )
    stray_variants = stray_tmpls.with_context(active_test=False).mapped('product_variant_ids')

    cancelled_moves = []
    cancelled_pickings = []
    removed_orderpoints = 0
    zeroed_quants = 0
    archived_tmpls = []

    if stray_variants:
        Move = su['stock.move'].with_company(cid)
        pending_moves = Move.search([
            ('company_id', '=', cid),
            ('product_id', 'in', stray_variants.ids),
            ('state', 'not in', ('done', 'cancel')),
        ])
        affected_pickings = pending_moves.mapped('picking_id')
        if pending_moves:
            cancelled_moves = [
                f"{m.picking_id.origin or m.origin or m.name}:{m.product_id.display_name} ({m.product_uom_qty:g})"
                for m in pending_moves
            ]
            pending_moves._action_cancel()
        for pick in affected_pickings:
            if pick.state not in ('done', 'cancel') and all(m.state == 'cancel' for m in pick.move_ids):
                pick.action_cancel()
                cancelled_pickings.append(f"{pick.name} ({pick.origin or '-'})")

        if 'stock.warehouse.orderpoint' in su:
            ops = su['stock.warehouse.orderpoint'].with_context(active_test=False).search([
                ('company_id', '=', cid),
                ('product_id', 'in', stray_variants.ids),
            ])
            removed_orderpoints = len(ops)
            if ops:
                ops.unlink()

        Quant = su['stock.quant'].with_company(cid)
        internal_quants = Quant.search([
            ('company_id', '=', cid),
            ('product_id', 'in', stray_variants.ids),
            ('location_id.usage', '=', 'internal'),
            ('quantity', '!=', 0.0),
        ])
        if internal_quants:
            with _authorized_stock_cursor(su.cr):
                for q in internal_quants:
                    done_cnt = Move.search_count([
                        ('company_id', '=', cid),
                        ('product_id', '=', q.product_id.id),
                        ('state', '=', 'done'),
                    ])
                    if done_cnt == 0 and float(q.quantity or 0.0) != 0.0:
                        Quant._update_available_quantity(
                            q.product_id,
                            q.location_id,
                            -float(q.quantity),
                            lot_id=q.lot_id or None,
                        )
                        zeroed_quants += 1

    for tmpl in stray_tmpls:
        if tmpl.active or tmpl.sale_ok or tmpl.purchase_ok:
            tmpl.write({'active': False, 'sale_ok': False, 'purchase_ok': False})
            archived_tmpls.append(tmpl.name)

    gl_after = _gl_imbalance_dzd(su.cr, cid)
    gl_drift = round(gl_after - gl_before, 2)
    if abs(gl_drift) > 0.005:
        raise RuntimeError(f'GL drift detected during candle cleanup: {gl_drift:.2f} DA')

    rem_active_candle_tmpls = su['product.template'].search_count([
        ('company_id', '=', cid),
        ('alter3d_catalog_type', '=', 'candle'),
    ])
    rem_pending_candle_moves = su['stock.move'].search_count([
        ('company_id', '=', cid),
        ('product_id', 'in', stray_variants.ids or [0]),
        ('state', 'not in', ('done', 'cancel')),
    ])
    rem_orderpoints = (
        su['stock.warehouse.orderpoint'].search_count([
            ('company_id', '=', cid),
            ('product_id', 'in', stray_variants.ids or [0]),
        ])
        if 'stock.warehouse.orderpoint' in su
        else 0
    )

    return {
        'cancelled_moves': cancelled_moves,
        'cancelled_pickings': cancelled_pickings,
        'removed_orderpoints': removed_orderpoints,
        'zeroed_quants': zeroed_quants,
        'archived_templates': archived_tmpls,
        'remaining_active_candle_templates': rem_active_candle_tmpls,
        'remaining_pending_candle_moves': rem_pending_candle_moves,
        'remaining_candle_orderpoints': rem_orderpoints,
        'gl_imbalance_before_dzd': gl_before,
        'gl_imbalance_after_dzd': gl_after,
        'gl_drift_dzd': gl_drift,
    }


def _cleanup_social_accounts(su, a3d_co):
    if 'alter3d.social.account' not in su:
        return {'skipped': 'alter3d_social_hub not installed'}

    Soc = su['alter3d.social.account']
    SocAll = Soc.with_context(active_test=False)

    archived_dups = []
    renamed_legacy = []

    # Retire any stray active YouTube cards
    yt_active = Soc.search([('platform', '=', 'youtube')])
    for yt in yt_active:
        yt.write({'active': False})
        archived_dups.append(f'{yt.company_id.name} / youtube / {yt.handle}')

    # Deduplicate active accounts to at most 1 per (company, platform)
    for co in su['res.company'].search([], order='id asc'):
        active_accs = Soc.search([('company_id', '=', co.id)], order='id asc')
        by_plat = {}
        for acc in active_accs:
            by_plat.setdefault(acc.platform, []).append(acc)

        for plat, rows in by_plat.items():
            ranked = sorted(
                rows,
                key=lambda a: (
                    int(a.subscribers_count or 0),
                    1 if a.connection_state == 'connected' else 0,
                    0 if (a.handle or '').endswith('.hold') else 1,
                    0 if '(en pause)' in (a.name or '').lower() else 1,
                    -a.id,
                ),
                reverse=True,
            )
            keeper = ranked[0]
            for dup in ranked[1:]:
                dup.write({'active': False})
                archived_dups.append(f'{co.name} / {plat} / {dup.name} ({dup.handle})')

            if co.id == a3d_co.id:
                upd = {}
                old_name = keeper.name or ''
                old_handle = keeper.handle or ''
                if re.search(r'alter\s+studio', old_name, flags=re.IGNORECASE):
                    upd['name'] = re.sub(r'alter\s+studio', 'Alter 3D Print', old_name, flags=re.IGNORECASE)
                if plat in _A3D_SOCIAL_CANONICAL:
                    seq_no, canon_name, canon_handle = _A3D_SOCIAL_CANONICAL[plat]
                    cur_name = upd.get('name', old_name)
                    if (
                        re.search(r'alter[\s._-]*studio', old_name, flags=re.IGNORECASE)
                        or ('(en pause)' in cur_name.lower() and int(keeper.subscribers_count or 0) > 0)
                    ):
                        upd['name'] = canon_name
                    if keeper.sequence != seq_no:
                        upd['sequence'] = seq_no
                    needs_handle_fix = bool(
                        re.search(r'alter[\s._-]*studio', old_handle, flags=re.IGNORECASE)
                        or (old_handle.endswith('.hold') and int(keeper.subscribers_count or 0) > 0)
                    )
                    if needs_handle_fix:
                        collision = SocAll.search_count([
                            ('company_id', '=', co.id),
                            ('platform', '=', plat),
                            ('handle', '=', canon_handle),
                            ('id', '!=', keeper.id),
                        ])
                        if not collision:
                            upd['handle'] = canon_handle
                if upd:
                    keeper.write(upd)
                    if 'name' in upd or 'handle' in upd:
                        renamed_legacy.append(
                            f"{plat}: '{old_name}' ({old_handle}) -> '{keeper.name}' ({keeper.handle})"
                        )

    final_cards = []
    for co in su['res.company'].search([], order='id asc'):
        for acc in Soc.search([('company_id', '=', co.id)], order='sequence asc, id asc'):
            final_cards.append(
                f"{co.name} | {acc.platform} | {acc.name} | {acc.handle} | subs={acc.subscribers_count} | state={acc.connection_state}"
            )

    return {
        'archived_duplicates': archived_dups,
        'renamed_accounts': renamed_legacy,
        'final_active_cards': final_cards,
    }


def run_cleanup_with_env(env):
    from odoo import SUPERUSER_ID

    db_name = env.cr.dbname
    if db_name not in ALLOWED_DEV_DBS:
        raise RuntimeError(
            f'Refused: cleanup_dev_ui_issues.py only runs on {sorted(ALLOWED_DEV_DBS)}, got {db_name!r}'
        )
    su = env(user=SUPERUSER_ID, su=True)
    a3d_co = _find_alter3d_company(su)
    if not a3d_co:
        raise RuntimeError('Alter 3D Print company not found.')

    candle_res = _cleanup_stray_candles(su, a3d_co)
    social_res = _cleanup_social_accounts(su, a3d_co)
    env.cr.commit()

    print('=== CLEANUP_DEV_UI_ISSUES VERIFICATION SUMMARY ===')
    print(f'Database: {db_name} | Alter 3D Print Company: {a3d_co.name} (id={a3d_co.id})')
    print('--- (a) Candle Stock & Catalog Cleanup ---')
    print(f"  Cancelled pending candle moves ({len(candle_res['cancelled_moves'])}): {candle_res['cancelled_moves']}")
    print(f"  Cancelled empty pickings ({len(candle_res['cancelled_pickings'])}): {candle_res['cancelled_pickings']}")
    print(f"  Removed candle orderpoints: {candle_res['removed_orderpoints']}")
    print(f"  Zeroed unposted candle raw quants: {candle_res['zeroed_quants']}")
    print(f"  Archived stray candle templates ({len(candle_res['archived_templates'])}): {candle_res['archived_templates']}")
    print(f"  Remaining active candle templates in Alter 3D Print: {candle_res['remaining_active_candle_templates']}")
    print(f"  Remaining pending candle moves in Alter 3D Print: {candle_res['remaining_pending_candle_moves']}")
    print(f"  Remaining candle orderpoints in Alter 3D Print: {candle_res['remaining_candle_orderpoints']}")
    print(
        f"  GL Imbalance Before: {candle_res['gl_imbalance_before_dzd']:.2f} DA | "
        f"After: {candle_res['gl_imbalance_after_dzd']:.2f} DA | "
        f"Drift: {candle_res['gl_drift_dzd']:.2f} DA"
    )
    print('--- (b) Social Hub Deduplication & Brand Cleanup ---')
    print(f"  Archived duplicate/legacy cards ({len(social_res.get('archived_duplicates', []))}): {social_res.get('archived_duplicates', [])}")
    print(f"  Renamed legacy cards ({len(social_res.get('renamed_accounts', []))}): {social_res.get('renamed_accounts', [])}")
    print(f"  Final active social cards ({len(social_res.get('final_active_cards', []))}):")
    for line in social_res.get('final_active_cards', []):
        print(f'    - {line}')
    return {'candles': candle_res, 'social': social_res}


def run_cleanup_standalone(db_name='alter3d_dev'):
    if db_name not in ALLOWED_DEV_DBS:
        raise RuntimeError(
            f'Refused: cleanup_dev_ui_issues.py only runs on {sorted(ALLOWED_DEV_DBS)}, got {db_name!r}'
        )
    import odoo
    from odoo import SUPERUSER_ID, api

    odoo.tools.config.parse_config(['-c', '/etc/odoo/odoo.conf', '-d', db_name])
    reg = odoo.modules.registry.Registry(db_name)
    with reg.cursor() as cr:
        su = api.Environment(cr, SUPERUSER_ID, {})
        return run_cleanup_with_env(su)


# Support direct piping into `odoo shell -d alter3d_dev < scripts/cleanup_dev_ui_issues.py`
if 'env' in globals() and hasattr(globals()['env'], 'cr'):
    run_cleanup_with_env(globals()['env'])
elif __name__ == '__main__':
    raw_args = sys.argv[1:]
    if len(raw_args) >= 2 and raw_args[0] == '--db':
        target_db = raw_args[1]
    elif raw_args and not raw_args[0].startswith('-'):
        target_db = raw_args[0]
    else:
        target_db = os.environ.get('ODOO_DEV_DB', 'alter3d_dev')
    run_cleanup_standalone(target_db)
