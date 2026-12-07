import json
import re
import xml.etree.ElementTree as ET

from odoo import Command, fields
from odoo.service.model import call_kw
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests.common import tagged

from odoo.addons.alter3d_finance.models.timbre import compute_timbre
from odoo.addons.alter3d_finance.tests.common import Alter3dFinanceCommon
from odoo.addons.alter3d_security.models.alter3d_security_settings import _WORKFLOW_TOKEN
from odoo.addons.alter3d_security.tests.common_rc import (
    assert_all_write_routes_refused,
    assert_no_sentinel_leak,
    assert_refused,
    assert_state_forge_refused,
    assert_state_unchanged,
    assert_two_company_isolation,
)


class Alter3dSalesCommon(Alter3dFinanceCommon):

    def _order(self, user, lines, partner=None, company=None, **extra):
        """lines: iterable of (product, qty, price_unit[, discount])."""
        company = company or self.company_a
        partner = partner or self._customer(company, name='P34 Walk-in %s' % fields.Datetime.now())
        env = self._env_for(user, company)
        vals = {
            'partner_id': partner.id,
            'company_id': company.id,
            'order_line': [
                Command.create({
                    'product_id': ln[0].id,
                    'product_uom_qty': ln[1],
                    'price_unit': ln[2],
                    'discount': ln[3] if len(ln) > 3 else 0.0,
                    'tax_ids': [Command.clear()],
                })
                for ln in lines
            ],
        }
        vals.update(extra)
        return env['sale.order'].with_company(company).create(vals)

    def _payment(self, user, order, amount, kind='deposit', method='cash'):
        env = self._env_for(user, order.company_id)
        return env['alter3d.sale.payment'].create({
            'order_id': order.id,
            'amount': amount,
            'kind': kind,
            'method': method,
            'reference': 'SLIP-SYNTH',
        })

    def _owner(self, rec):
        return self._env_for(self.owner_a)[rec._name].browse(rec.id)

    def _as(self, user, rec, company=None):
        return self._env_for(user, company or rec.company_id)[rec._name].browse(rec.id)


@tagged('post_install', '-at_install')
class TestPhase4Quotes(Alter3dSalesCommon):
    """R-13: free draft edits, automatic V1/V2/V3 snapshots, 1-click cancel with a reason tag."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.product = cls._service(cls, cls.company_a, name='P34 Print Job', price=5000.0, floor=0.0, cost=1200.0)

    def test_01_versions_v1_v2_v3_and_immutability(self):
        order = self._order(self.sales_a, [(self.product, 1, 5200.0)])
        self.assertFalse(order.sudo().alter3d_version_ids)
        order.write({'order_line': [Command.update(order.order_line.id, {'price_unit': 5300.0})]})  # free draft edit
        self.assertFalse(order.sudo().alter3d_version_ids)

        order.write({'state': 'sent'})
        versions = order.sudo().alter3d_version_ids
        self.assertEqual([(v.version_no, v.event) for v in versions], [(1, 'sent')])
        order.write({'state': 'draft'})
        order.write({'order_line': [Command.update(order.order_line.id, {'price_unit': 5400.0})]})
        order.write({'state': 'sent'})
        order.write({'order_line': [Command.update(order.order_line.id, {'price_unit': 5500.0})]})
        order.action_confirm()
        versions = order.sudo().alter3d_version_ids.sorted('id')
        self.assertEqual(
            [(v.version_label, v.event) for v in versions],
            [('V1', 'sent'), ('V2', 'sent'), ('V3', 'approved')],
        )
        self.assertEqual(order.alter3d_version_label, 'V3')
        snapshot = json.loads(versions[-1].snapshot_json)
        self.assertEqual(snapshot['total'], 5500.0)
        self.assertEqual(snapshot['lines'][0]['price_unit'], 5500.0)
        self.assertNotIn('cost', versions[-1].snapshot_json.lower())  # cost never enters a snapshot

        # Sent then approved without edits keeps the same version number.
        same = self._order(self.sales_a, [(self.product, 2, 5000.0)])
        same.write({'state': 'sent'})
        same.action_confirm()
        self.assertEqual(
            [(v.version_no, v.event) for v in same.sudo().alter3d_version_ids.sorted('id')],
            [(1, 'sent'), (1, 'approved')],
        )

        with self.assertRaises(AccessError):
            versions[0].sudo().write({'version_no': 9})
        with self.assertRaises(AccessError):
            versions[0].sudo().unlink()
        assert_all_write_routes_refused(
            self, self._env_for(self.sales_a), 'alter3d.quote.version',
            create_vals={
                'order_id': order.id, 'version_no': 7, 'event': 'sent',
                'content_hash': 'a' * 64, 'snapshot_json': '{}',
            },
            target_rec=versions[0], write_vals={'version_no': 8},
            import_fields=['order_id/.id', 'version_no', 'event', 'content_hash', 'snapshot_json'],
            import_rows=[[str(order.id), '7', 'sent', 'a' * 64, '{}']],
        )

    def test_02_draft_deletable_but_history_never_deleted(self):
        draft = self._order(self.sales_a, [(self.product, 1, 5000.0)])
        draft.unlink()
        self.assertFalse(draft.exists())
        order = self._order(self.sales_a, [(self.product, 1, 5000.0)])
        order.write({'state': 'sent'})
        order.write({'alter3d_cancel_reason': 'no_reply'})
        order.action_alter3d_quick_cancel()
        self.assertEqual(order.state, 'cancel')
        with self.assertRaises(UserError):
            order.unlink()
        self.assertTrue(order.exists())

    def test_03_cancel_needs_reason_and_blocks_paid_or_printed(self):
        order = self._order(self.sales_a, [(self.product, 1, 5000.0)])
        with self.assertRaises(ValidationError):
            order.action_alter3d_quick_cancel()
        with self.assertRaises(ValidationError):
            order.action_cancel()  # native route is gated as well
        order.write({'alter3d_cancel_reason': 'price'})
        order.action_alter3d_quick_cancel()
        self.assertEqual(order.state, 'cancel')
        events = self.env['alter3d.audit.log'].sudo().search([
            ('event_code', '=', 'QUOTE_CANCELLED'), ('res_id', '=', order.id),
        ])
        self.assertEqual(len(events), 1)

        paid = self._order(self.sales_a, [(self.product, 1, 5000.0)])
        paid.write({'alter3d_cancel_reason': 'mistake'})
        payment = self._payment(self.sales_a, paid, 1000.0)
        watched = ['sale.order', 'alter3d.sale.payment']
        assert_state_unchanged(self, self.env, watched, paid.action_alter3d_quick_cancel)
        self.assertNotEqual(paid.state, 'cancel')
        self._owner(payment).action_owner_reject()
        with self.assertRaises(ValidationError):
            self._owner(payment).action_owner_reject()
        paid.action_alter3d_quick_cancel()
        self.assertEqual(paid.state, 'cancel')

        printed = self._order(self.sales_a, [(self.product, 1, 5000.0)])
        printed.write({'alter3d_cancel_reason': 'mistake'})
        with self.assertRaises(AccessError):
            printed.write({'alter3d_work_started': True})
        printed.sudo()._alter3d_mark_work_started()
        self.assertTrue(printed.alter3d_work_started)
        with self.assertRaises(ValidationError):
            printed.action_alter3d_quick_cancel()

    def test_04_pricing_floor_and_quote_floor(self):
        floor_product = self._service(self.company_a, name='P34 Floor Job', price=5000.0, floor=4000.0, cost=1500.0)
        with self.assertRaises(ValidationError):
            self._order(self.sales_a, [(floor_product, 1, 3999.0)])
        ok = self._order(self.sales_a, [(floor_product, 1, 4000.0)])
        self.assertEqual(ok.amount_total, 4000.0)
        with self.assertRaises(ValidationError):
            self._order(self.sales_a, [(floor_product, 1, 5000.0, 25.0)])  # 3,750 net after discount
        with self.assertRaises(ValidationError):
            ok.order_line.write({'price_unit': 100.0})
        # Owner (and Manager) may go below the floor; the override is audited.
        owner_order = self._order(self.owner_a, [(floor_product, 1, 3000.0)])
        self.assertEqual(owner_order.amount_total, 3000.0)
        self.assertTrue(self.env['alter3d.audit.log'].sudo().search([
            ('event_code', '=', 'PRICE_BELOW_FLOOR_OVERRIDE'), ('company_id', '=', self.company_a.id),
        ]))

        quote = self._order(self.sales_a, [(floor_product, 1, 8000.0)])
        with self.assertRaises(AccessError):
            quote.write({'alter3d_quote_floor': 1.0})
        self._owner(quote).write({'alter3d_quote_floor': 10000.0})
        watched = ['sale.order', 'alter3d.quote.version']
        assert_state_unchanged(self, self.env, watched, lambda: quote.write({'state': 'sent'}))
        assert_state_unchanged(self, self.env, watched, quote.action_confirm)
        self.assertEqual(quote.state, 'draft')
        quote.order_line.write({'price_unit': 10000.0})
        quote.write({'state': 'sent'})
        self.assertEqual(quote.state, 'sent')

    def test_05_floor_refusal_does_not_leak_floor_value(self):
        floor_product = self._service(self.company_a, name='P34 Secret Floor', price=99999.0, floor=98765.43)
        assert_no_sentinel_leak(
            self, self.env, ['98765.43', '98765,43'],
            lambda: self._order(self.sales_a, [(floor_product, 1, 100.0)]),
        )

    def test_06_cost_and_margin_hidden_from_sales(self):
        order = self._order(self.sales_a, [(self.product, 2, 5000.0)])
        sales_line = order.order_line
        restricted = ['alter3d_unit_cost', 'alter3d_margin_dzd']
        fields_info = sales_line.fields_get()
        for name in restricted:
            self.assertNotIn(name, fields_info)
            with self.assertRaises(AccessError):
                sales_line.read([name])
        with self.assertRaises(AccessError):
            sales_line._read_group([], aggregates=['alter3d_margin_dzd:sum'])
        with self.assertRaises(AccessError):
            sales_line.formatted_read_group([], aggregates=['alter3d_unit_cost:sum'])
        with self.assertRaises(AccessError):
            sales_line.search([('alter3d_unit_cost', '>', 0)])
        order_info = order.fields_get()
        self.assertNotIn('alter3d_quote_floor', order_info)
        self.assertNotIn('alter3d_margin_dzd', order_info)
        with self.assertRaises(AccessError):
            order.read(['alter3d_margin_dzd'])
        with self.assertRaises(AccessError):
            order._read_group([], aggregates=['alter3d_margin_dzd:sum'])

        owner_line = self._env_for(self.owner_a, self.company_a)['sale.order.line'].browse(sales_line.id)
        row = owner_line.read(restricted)[0]
        self.assertEqual(row['alter3d_unit_cost'], 1200.0)
        self.assertEqual(row['alter3d_margin_dzd'], 10000.0 - 2400.0)
        self.assertEqual(self._owner(order).read(['alter3d_margin_dzd'])[0]['alter3d_margin_dzd'], 7600.0)

    def test_07_partner_balances_and_supplier_documents_hidden(self):
        customer = self._customer(self.company_a, name='P34 Balance Customer')
        sales_partner = self._env_for(self.sales_a)['res.partner'].browse(customer.id)
        for name in ('credit', 'debit', 'total_invoiced'):
            with self.assertRaises(AccessError):
                sales_partner.read([name])
        with self.assertRaises(AccessError):
            sales_partner._read_group([], aggregates=['credit:sum'])
        finance_partner = self._env_for(self.finance_a)['res.partner'].browse(customer.id)
        self.assertEqual(finance_partner.read(['credit'])[0]['credit'], 0.0)

        supplier = self._supplier(self.company_a, name='P34 Hidden Supplier')
        bill = self.env['account.move'].with_company(self.company_a).create({
            'move_type': 'in_invoice', 'partner_id': supplier.id, 'invoice_date': fields.Date.today(),
            'invoice_line_ids': [Command.create({
                'name': 'Filament', 'quantity': 1.0, 'price_unit': 8000.0, 'tax_ids': [Command.clear()],
            })],
        })
        sales_moves = self._env_for(self.sales_a)['account.move']
        self.assertFalse(sales_moves.search([('id', '=', bill.id)]))
        with self.assertRaises(AccessError):
            sales_moves.browse(bill.id).read(['amount_total'])
        with self.assertRaises(AccessError):
            sales_moves.browse(bill.id).line_ids.read(['balance'])
        purchasing_moves = self._env_for(self.purchasing_a)['account.move']
        self.assertTrue(purchasing_moves.search([('id', '=', bill.id)]))


    def test_08_views_render_for_each_role(self):
        for user, model, view_types in (
            (self.sales_a, 'sale.order', ['form', 'list']),
            (self.owner_a, 'sale.order', ['form']),
            (self.finance_a, 'sale.order', ['form']),
            (self.sales_a, 'alter3d.sale.payment', ['list', 'form']),
            (self.owner_a, 'alter3d.sale.payment', ['list', 'form']),
            (self.sales_a, 'alter3d.quote.version', ['list']),
        ):
            views = self._env_for(user)[model].get_views([(False, vt) for vt in view_types])
            self.assertEqual(set(views['views']), set(view_types), '%s / %s' % (user.login, model))
        # Restricted fields never reach a Sales form view.
        sales_form = self._env_for(self.sales_a)['sale.order'].get_views([(False, 'form')])
        arch = sales_form['views']['form']['arch']
        self.assertNotIn('alter3d_quote_floor', arch)
        self.assertNotIn('alter3d_margin_dzd', arch)
        self.assertNotIn('alter3d_margin_preview_offbooks', arch)
        self.assertNotIn('alter3d_margin_preview_official_tva', arch)

    def test_09_pro05_dual_margin_preview_and_privacy(self):
        """PRO-05: Off-books vs Official 19% TVA + Timbre margin preview hidden behind group_alter3d_cost_viewer."""
        order = self._order(self.sales_a, [(self.product, 2, 5000.0)])
        owner_order = self._owner(order)
        # Cost = 2 * 1200 = 2400; untaxed/TTC = 10000; Timbre(10000) = 100.0; 10000/1.19 - 100 - 2400 = 5903.36
        row = owner_order.read(['alter3d_margin_preview_offbooks', 'alter3d_margin_preview_official_tva'])[0]
        self.assertAlmostEqual(row['alter3d_margin_preview_offbooks'], 7600.0, places=2)
        self.assertAlmostEqual(row['alter3d_margin_preview_official_tva'], 5903.36, places=2)
        self.assertGreater(row['alter3d_margin_preview_offbooks'], row['alter3d_margin_preview_official_tva'])

        sales_so = self._env_for(self.sales_a)['sale.order']
        fg = sales_so.fields_get()
        for fname in ('alter3d_margin_preview_offbooks', 'alter3d_margin_preview_official_tva'):
            self.assertNotIn(fname, fg)
            with self.assertRaises(AccessError):
                sales_so.browse(order.id).read([fname])
            with self.assertRaises(AccessError):
                sales_so._read_group([], aggregates=[f'{fname}:sum'])
            with self.assertRaises(AccessError):
                sales_so.formatted_read_group([], aggregates=[f'{fname}:sum'])
            with self.assertRaises(AccessError):
                sales_so.search([(fname, '>', 0)])
            with self.assertRaises(AccessError):
                call_kw(sales_so, 'read', [[order.id], [fname]], {'context': {'install_mode': True}})


@tagged('post_install', '-at_install')
class TestPhase4PaymentsCredit(Alter3dSalesCommon):
    """R-14: Owner-verified payments, walk-in prepay, trusted B2B credit limit and 1-click hold release."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.product = cls._service(cls, cls.company_a, name='P34 Print Job 2', price=10000.0)

    def test_01_owner_verifies_payment_and_posts_balanced_entry(self):
        order = self._order(self.sales_a, [(self.product, 1, 10000.0)])
        payment = self._payment(self.sales_a, order, 2000.0, kind='deposit', method='cash')
        self.assertEqual(payment.state, 'draft')
        self.assertEqual(order.alter3d_paid_amount, 0.0)
        with self.assertRaises(AccessError):
            payment.action_owner_verify()  # Sales cannot verify
        assert_state_forge_refused(self, self._env_for(self.sales_a), 'alter3d.sale.payment', payment)

        self._owner(payment).action_owner_verify()
        self.assertEqual(payment.state, 'verified')
        move = payment.move_id
        self.assertEqual(move.state, 'posted')
        self.assertEqual(sum(move.line_ids.mapped('debit')), 2000.0)
        self.assertEqual(sum(move.line_ids.mapped('credit')), 2000.0)
        advance = self.company_a._alter3d_advance_account(create=False)
        self.assertTrue(move.line_ids.filtered(lambda ln: ln.account_id == advance and ln.credit == 2000.0))
        cash = self.company_a._alter3d_custody_journal('cash_main')
        self.assertTrue(move.line_ids.filtered(lambda ln: ln.account_id == cash.default_account_id and ln.debit == 2000.0))
        self.assertEqual(order.alter3d_paid_amount, 2000.0)
        self.assertEqual(order.alter3d_balance_due, 8000.0)

        watched = ['account.move', 'alter3d.sale.payment']
        assert_state_unchanged(self, self.env, watched, self._owner(payment).action_owner_verify)
        assert_refused(self, payment.write, {'amount': 1.0})

        balance = self._payment(self.sales_a, order, 8000.0, kind='balance', method='ccp')
        self._owner(balance).action_owner_verify()
        receivable = order.partner_id.with_company(self.company_a).property_account_receivable_id
        self.assertTrue(balance.move_id.line_ids.filtered(lambda ln: ln.account_id == receivable and ln.credit == 8000.0))
        self.assertEqual(order.alter3d_balance_due, 0.0)
        over = self._payment(self.sales_a, order, 1.0, kind='balance', method='baridimob')
        assert_state_unchanged(self, self.env, watched, self._owner(over).action_owner_verify)
        events = self.env['alter3d.audit.log'].sudo().search([
            ('event_code', '=', 'SALE_PAYMENT_VERIFIED'), ('company_id', '=', self.company_a.id),
        ])
        self.assertGreaterEqual(len(events), 2)

    def test_02_walk_in_must_prepay_before_pickup(self):
        order = self._order(self.sales_a, [(self.product, 1, 10000.0)])
        order.action_confirm()
        self.assertEqual(order.state, 'sale')
        with self.assertRaises(ValidationError):
            order._alter3d_assert_pickup_allowed()
        self._owner(self._payment(self.sales_a, order, 10000.0, kind='balance')).action_owner_verify()
        self.assertTrue(order._alter3d_assert_pickup_allowed())

        released = self._order(self.sales_a, [(self.product, 1, 4000.0)])
        released.action_confirm()
        with self.assertRaises(ValidationError):
            released._alter3d_assert_pickup_allowed()
        with self.assertRaises(AccessError):
            released.action_alter3d_release_credit_hold()
        self._owner(released).action_alter3d_release_credit_hold()
        self.assertTrue(released._alter3d_assert_pickup_allowed())
        self.assertTrue(released.alter3d_credit_released_by)
        with self.assertRaises(ValidationError):
            self._owner(released).action_alter3d_release_credit_hold()
        with self.assertRaises(AccessError):
            released.write({'alter3d_credit_released_by': self.sales_a.id})

    def test_03_trusted_b2b_credit_limit_and_hold_release(self):
        client = self._customer(
            self.company_a, name='P34 Trusted B2B', alter3d_is_trusted_b2b=True, alter3d_credit_limit_dzd=30000.0,
        )
        first = self._order(self.sales_a, [(self.product, 1, 25000.0)], partner=client)
        first.action_confirm()
        self.assertEqual(first.state, 'sale')
        self.assertTrue(first._alter3d_assert_pickup_allowed())  # within limit: no prepay needed

        second = self._order(self.sales_a, [(self.product, 1, 10000.0)], partner=client)
        watched = ['sale.order', 'alter3d.quote.version']
        assert_state_unchanged(self, self.env, watched, second.action_confirm)
        self.assertEqual(second.state, 'draft')
        # A verified payment frees credit exposure.
        self._owner(self._payment(self.sales_a, first, 15000.0, kind='balance')).action_owner_verify()
        second.action_confirm()
        self.assertEqual(second.state, 'sale')

        third = self._order(self.sales_a, [(self.product, 1, 20000.0)], partner=client)
        with self.assertRaises(ValidationError):
            third.action_confirm()
        self._owner(third).action_alter3d_release_credit_hold()
        third.action_confirm()
        self.assertEqual(third.state, 'sale')

        client.sudo().write({'alter3d_credit_hold': True})
        fourth = self._order(self.sales_a, [(self.product, 1, 100.0)], partner=client)
        with self.assertRaises(ValidationError):
            fourth.action_confirm()
        self._owner(fourth).action_alter3d_release_credit_hold()
        self.assertFalse(client.sudo().alter3d_credit_hold)
        fourth.action_confirm()
        self.assertEqual(fourth.state, 'sale')
        self.assertTrue(self.env['alter3d.audit.log'].sudo().search([
            ('event_code', '=', 'SALE_CREDIT_HOLD_RELEASED'), ('company_id', '=', self.company_a.id),
        ]))

    def test_04_payment_and_version_company_isolation(self):
        order_a = self._order(self.sales_a, [(self.product, 1, 10000.0)])
        product_b = self._service(self.company_b, name='P34 Print Job B', price=10000.0)
        order_b = self._order(self.sales_b, [(product_b, 1, 10000.0)], company=self.company_b)
        pay_a = self._payment(self.sales_a, order_a, 100.0)
        pay_b = self._payment(self.sales_b, order_b, 100.0)
        users = {
            'only_a': self.sales_a, 'only_b': self.sales_b,
            'dual': self.sales_dual, 'no_grant': self.sales_c,
        }
        assert_two_company_isolation(
            self, 'alter3d.sale.payment', pay_a, pay_b, users, self.company_a, self.company_b,
        )
        order_a.write({'state': 'sent'})
        order_b.write({'state': 'sent'})
        assert_two_company_isolation(
            self, 'alter3d.quote.version',
            order_a.sudo().alter3d_version_ids, order_b.sudo().alter3d_version_ids,
            users, self.company_a, self.company_b,
        )
        # Cross-company payment on someone else's order is refused.
        assert_refused(self, lambda: self._payment(self.sales_a, order_b, 10.0))

    def test_05_write_routes_refused_on_verified_payment(self):
        order = self._order(self.sales_a, [(self.product, 1, 10000.0)])
        payment = self._payment(self.sales_a, order, 500.0)
        self._owner(payment).action_owner_verify()
        assert_all_write_routes_refused(
            self, self._env_for(self.warehouse_a), 'alter3d.sale.payment',
            create_vals={'order_id': order.id, 'amount': 1.0, 'kind': 'deposit', 'method': 'cash'},
            target_rec=payment, write_vals={'amount': 1.0}, test_copy=False,
        )
        assert_refused(self, self._as(self.sales_a, payment).write, {'state': 'verified'})

    def test_06_foreign_currency_eur_to_dzd_payment_conversion(self):
        """Bug 4: EUR payment converts deterministically to company DZD debit/credit with EUR amount_currency."""
        eur = self.env.ref('base.EUR').sudo()
        eur.write({'active': True})
        dzd = self.company_a.currency_id
        pay_date = fields.Date.from_string('2026-11-15')

        Rate = self.env['res.currency.rate'].sudo()
        Rate.search([
            ('company_id', '=', self.company_a.id),
            ('currency_id', 'in', [dzd.id, eur.id]),
            ('name', '>=', pay_date),
        ]).unlink()
        Rate.create({
            'currency_id': dzd.id,
            'company_id': self.company_a.id,
            'name': pay_date,
            'rate': 1.0,
        })
        Rate.create({
            'currency_id': eur.id,
            'company_id': self.company_a.id,
            'name': pay_date,
            'rate': 0.005,  # 1 EUR = 200.00 DZD exact
        })
        self.assertAlmostEqual(eur._convert(100.0, dzd, self.company_a, pay_date), 20000.0, places=2)

        extra = {'currency_id': eur.id}
        if 'product.pricelist' in self.env and 'pricelist_id' in self.env['sale.order']._fields:
            eur_pl = self.env['product.pricelist'].sudo().create({
                'name': 'P4 EUR Export Pricelist',
                'currency_id': eur.id,
                'company_id': self.company_a.id,
            })
            extra['pricelist_id'] = eur_pl.id

        order = self._order(self.sales_a, [(self.product, 1, 250.0)], **extra)
        self.assertEqual(order.currency_id, eur)
        self.assertAlmostEqual(order.amount_total, 250.0, places=2)

        sales_env = self._env_for(self.sales_a, self.company_a)
        dep_pay = sales_env['alter3d.sale.payment'].create({
            'order_id': order.id,
            'amount': 100.0,
            'date': pay_date,
            'kind': 'deposit',
            'method': 'bank',
            'reference': 'SEPA-EUR-100',
        })
        self.assertEqual(dep_pay.currency_id, eur)
        self._owner(dep_pay).action_owner_verify()
        self.assertEqual(dep_pay.state, 'verified')

        move = dep_pay.move_id
        self.assertEqual(move.state, 'posted')
        bank_journal = self.company_a._alter3d_custody_journal('bank')
        advance_acc = self.company_a._alter3d_advance_account(create=False)
        dr_line = move.line_ids.filtered(lambda ln: ln.account_id == bank_journal.default_account_id)
        cr_line = move.line_ids.filtered(lambda ln: ln.account_id == advance_acc)
        self.assertEqual(len(dr_line), 1)
        self.assertEqual(len(cr_line), 1)
        self.assertAlmostEqual(dr_line.debit, 20000.0, places=2)
        self.assertAlmostEqual(dr_line.credit, 0.0, places=2)
        self.assertEqual(dr_line.currency_id, eur)
        self.assertAlmostEqual(dr_line.amount_currency, 100.0, places=2)
        self.assertAlmostEqual(cr_line.credit, 20000.0, places=2)
        self.assertAlmostEqual(cr_line.debit, 0.0, places=2)
        self.assertEqual(cr_line.currency_id, eur)
        self.assertAlmostEqual(cr_line.amount_currency, -100.0, places=2)

        bal_pay = sales_env['alter3d.sale.payment'].create({
            'order_id': order.id,
            'amount': 150.0,
            'date': pay_date,
            'kind': 'balance',
            'method': 'bank',
            'reference': 'SEPA-EUR-150',
        })
        self._owner(bal_pay).action_owner_verify()
        self.assertAlmostEqual(sum(bal_pay.move_id.line_ids.mapped('debit')), 30000.0, places=2)
        self.assertAlmostEqual(sum(bal_pay.move_id.line_ids.mapped('credit')), 30000.0, places=2)
        self.assertAlmostEqual(order.alter3d_paid_amount, 250.0, places=2)
        self.assertAlmostEqual(order.alter3d_balance_due, 0.0, places=2)

        over_eur = sales_env['alter3d.sale.payment'].create({
            'order_id': order.id,
            'amount': 1.0,
            'date': pay_date,
            'kind': 'balance',
            'method': 'bank',
        })
        assert_state_unchanged(self, self.env, ['account.move', 'alter3d.sale.payment'], self._owner(over_eur).action_owner_verify)


@tagged('post_install', '-at_install')
class TestPhase4Documents(Alter3dSalesCommon):
    """R-22 / R-06: A4 + A6 templates, Bon Simplifie vs Facture Officielle and Code128 barcode."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.product = cls._service(cls, cls.company_a, name='P34 Doc Job', price=2000.0)

    def _html(self, report, records, user=None):
        env = self._env_for(user or self.finance_a, self.company_a)
        html, _kind = env['ir.actions.report']._render_qweb_html(report, records.ids)
        return html.decode('utf-8')

    def _make_official(self):
        self.company_a.sudo().write({
            'alter3d_fiscal_mode': 'official_ifu',
            'alter3d_company_rc': 'RC-SYNTH-1',
            'alter3d_company_nif': 'NIF-SYNTH-1',
            'alter3d_company_nis': 'NIS-SYNTH-1',
            'alter3d_company_ai': 'AI-SYNTH-1',
        })

    def test_01_quote_documents_bon_vs_official(self):
        order = self._order(self.sales_a, [(self.product, 2, 2000.0)])
        self.assertEqual(order.alter3d_doc_mode, 'bon_simplifie')
        for report in ('alter3d_sales.report_quote_a4', 'alter3d_sales.report_quote_a6'):
            html = self._html(report, order, user=self.sales_a)
            self.assertIn('DEVIS (priv', html)
            self.assertIn('Document non fiscal', html)
            self.assertNotIn('RC-SYNTH-1', html)
            self.assertIn('/report/barcode/', html)
            self.assertIn('Code128', html)
            self.assertIn(order.name, html)
        with self.assertRaises(ValidationError):
            order.action_alter3d_set_facture_officielle()
        self._make_official()
        order.action_alter3d_set_facture_officielle()
        for report in ('alter3d_sales.report_quote_a4', 'alter3d_sales.report_quote_a6'):
            html = self._html(report, order, user=self.sales_a)
            self.assertIn('DEVIS / PROFORMA', html)
            self.assertIn('RC-SYNTH-1', html)
            self.assertIn('NIF-SYNTH-1', html)
            self.assertIn('NIS-SYNTH-1', html)
            self.assertIn('AI-SYNTH-1', html)
            self.assertNotIn('Document non fiscal', html)
        order.action_alter3d_set_bon_simplifie()
        self.assertEqual(order.alter3d_doc_mode, 'bon_simplifie')
        # Printing an official document after the IDs disappear is refused with a clear message.
        order.action_alter3d_set_facture_officielle()
        self.company_a.sudo().alter3d_company_ai = False
        with self.assertRaises(UserError):
            self._html('alter3d_sales.report_quote_a4', order, user=self.sales_a)

    def test_02_invoice_documents_and_timbre(self):
        customer = self._customer(self.company_a, name='P34 Doc Customer')
        invoice = self.env['account.move'].with_company(self.company_a).create({
            'move_type': 'out_invoice', 'partner_id': customer.id, 'invoice_date': fields.Date.today(),
            'invoice_line_ids': [Command.create({
                'name': 'Print service', 'quantity': 1.0, 'price_unit': 1000.0, 'tax_ids': [Command.clear()],
            })],
        })
        invoice.action_post()
        for report in ('alter3d_sales.report_invoice_a4', 'alter3d_sales.report_invoice_a6'):
            html = self._html(report, invoice)
            self.assertIn('BON SIMPLIFI', html)
            self.assertNotIn('Droit de timbre', html)
            self.assertIn('Code128', html)
        self._make_official()
        self.company_a.sudo().alter3d_timbre_enabled = True
        official = self.env['account.move'].with_company(self.company_a).create({
            'move_type': 'out_invoice', 'partner_id': customer.id, 'invoice_date': fields.Date.today(),
            'alter3d_doc_mode': 'facture_officielle', 'alter3d_cash_settled': True,
            'invoice_line_ids': [Command.create({
                'name': 'Print service', 'quantity': 1.0, 'price_unit': 1000.0, 'tax_ids': [Command.clear()],
            })],
        })
        for report in ('alter3d_sales.report_invoice_a4', 'alter3d_sales.report_invoice_a6'):
            html = self._html(report, official)
            self.assertIn('FACTURE', html)
            self.assertIn('RC-SYNTH-1', html)
            self.assertIn('Droit de timbre', html)

    def test_03_receipt_a6_and_invoice_mode_inheritance(self):
        order = self._order(self.sales_a, [(self.product, 1, 2000.0)])
        payment = self._payment(self.sales_a, order, 500.0)
        html = self._html('alter3d_sales.report_payment_receipt_a6', payment, user=self.sales_a)
        self.assertIn(payment.name, html)
        self.assertIn('Code128', html)
        self.assertIn('En attente', html)
        self._owner(payment).action_owner_verify()
        html = self._html('alter3d_sales.report_payment_receipt_a6', payment, user=self.sales_a)
        self.assertIn('Vérifié', html)
        self.assertEqual(order._prepare_invoice()['alter3d_doc_mode'], 'bon_simplifie')
        for xmlid in (
            'alter3d_sales.action_report_alter3d_quote_a4', 'alter3d_sales.action_report_alter3d_quote_a6',
            'alter3d_sales.action_report_alter3d_invoice_a4', 'alter3d_sales.action_report_alter3d_invoice_a6',
            'alter3d_sales.action_report_alter3d_payment_receipt_a6',
        ):
            self.assertTrue(self.env.ref(xmlid).exists())
        self.assertEqual(self.env.ref('alter3d_sales.action_report_alter3d_quote_a6').paperformat_id.format, 'A6')


@tagged('post_install', '-at_install')
class TestPhase4FiscalModeTva(Alter3dSalesCommon):
    """FIN-02: private / IFU quotes never carry TVA; only Regime Reel may charge 9 % / 19 %."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.tax19 = cls.env['account.chart.template'].with_company(cls.company_a).ref('l10n_dz_vat_sale_19_prod')
        cls.taxed_product = cls.env['product.product'].with_company(cls.company_a).create({
            'name': 'P34 Taxed Product',
            'type': 'service',
            'company_id': cls.company_a.id,
            'list_price': 1000.0,
            'taxes_id': [Command.set(cls.tax19.ids)],
        })

    def _line_order(self, user, tax_command=None):
        company = self.company_a
        line = {'product_id': self.taxed_product.id, 'product_uom_qty': 1.0, 'price_unit': 1000.0}
        if tax_command is not None:
            line['tax_ids'] = tax_command
        return self._env_for(user, company)['sale.order'].with_company(company).create({
            'partner_id': self._customer(company, name='P34 Tax Customer').id,
            'company_id': company.id,
            'order_line': [Command.create(line)],
        })

    def test_01_default_product_tax_is_stripped_in_private_mode(self):
        self.assertEqual(self.company_a.alter3d_fiscal_mode, 'standard_private')
        order = self._line_order(self.sales_a)
        self.assertFalse(order.order_line.tax_ids)
        self.assertEqual(order.amount_total, 1000.0)
        self.assertEqual(order.amount_tax, 0.0)
        html = self._env_for(self.sales_a, self.company_a)['ir.actions.report']._render_qweb_html(
            'alter3d_sales.report_quote_a4', order.ids)[0].decode('utf-8')
        self.assertIn('Document non fiscal', html)
        self.assertNotIn('TVA', html)

    def test_02_explicit_tva_refused_through_orm_and_call_kw(self):
        with self.assertRaises(ValidationError):
            self._line_order(self.sales_a, tax_command=[Command.set(self.tax19.ids)])
        order = self._line_order(self.sales_a)
        sales_env = self._env_for(self.sales_a, self.company_a)
        with self.assertRaises(ValidationError):
            order.order_line.write({'tax_ids': [Command.set(self.tax19.ids)]})
        with self.assertRaises(ValidationError):
            call_kw(sales_env['sale.order.line'], 'write', [order.order_line.ids, {'tax_ids': [[6, 0, self.tax19.ids]]}], {})
        self.assertFalse(order.order_line.tax_ids)
        # IFU also forbids TVA.
        self.company_a.sudo().write({'alter3d_fiscal_mode': 'official_ifu'})
        with self.assertRaises(ValidationError):
            self._line_order(self.sales_a, tax_command=[Command.set(self.tax19.ids)])
        self.assertFalse(self._line_order(self.sales_a).order_line.tax_ids)

    def test_03_regime_reel_charges_tva(self):
        self.company_a.with_user(self.owner_a).write({'alter3d_fiscal_mode': 'official_reel'})
        order = self._line_order(self.sales_a)
        self.assertEqual(order.order_line.tax_ids, self.tax19)
        self.assertAlmostEqual(order.amount_total, 1190.0)
        explicit = self._line_order(self.sales_a, tax_command=[Command.set(self.tax19.ids)])
        self.assertAlmostEqual(explicit.amount_tax, 190.0)

    def test_04_courier_cod_payment_method(self):
        """Pic 9 & SEC3-L4: Yalidine / Livraison COD requires reconciled shipment remittance before Bank custody."""
        order = self._order(self.sales_a, [(self.taxed_product, 1, 5000.0)])
        pay = self._env_for(self.sales_a, self.company_a)['alter3d.sale.payment'].with_company(self.company_a).create({
            'order_id': order.id,
            'kind': 'balance',
            'method': 'courier_cod',
            'amount': 5000.0,
            'reference': 'YAL-COD-TEST-1',
            'courier_expected_dzd': 5450.0,
            'courier_collected_dzd': 5450.0,
        })
        if 'alter3d.shipment' in self.env:
            with self.assertRaises(ValidationError):
                self._owner(pay).action_owner_verify()
            owner_env = self._env_for(self.owner_a, self.company_a)
            courier_acc = owner_env['alter3d.courier.account'].with_company(self.company_a).search(
                [('company_id', '=', self.company_a.id), ('courier_code', '=', 'yalidine')],
                limit=1,
            )
            if not courier_acc:
                courier_acc = owner_env['alter3d.courier.account'].with_company(self.company_a).create({
                    'name': 'P4 Yalidine Sim',
                    'company_id': self.company_a.id,
                    'courier_code': 'yalidine',
                    'is_default': True,
                })
                courier_acc.action_seed_58_wilaya_tariffs()
            w16 = self.env.ref('alter3d_shipping.dz_wilaya_16')
            shp = owner_env['alter3d.shipment'].with_company(self.company_a).create({
                'company_id': self.company_a.id,
                'courier_account_id': courier_acc.id,
                'sale_order_id': order.id,
                'partner_id': order.partner_id.id,
                'recipient_name': order.partner_id.name,
                'recipient_phone': order.partner_id.phone or '0550112233',
                'delivery_type': 'home',
                'wilaya_id': w16.id,
                'street_address': 'Alger Centre',
                'order_product_amount_dzd': order.amount_total,
                'is_cod': True,
            })
            pay.sudo().write({'shipment_id': shp.id})
            shp.action_book_shipment()
            shp.action_set_simulated_tracking_stage('delivered')
            shp.action_sync_tracking()
            shp.action_record_cod_remittance(
                collected_dzd=shp.cod_expected_dzd,
                courier_fee_dzd=shp.shipping_fee_dzd,
                payout_ref='YAL-P4-REMIT-1',
                verify_devis_payment=False,
            )
        self._owner(pay).action_owner_verify()
        self.assertEqual(pay.state, 'verified')
        self.assertTrue(pay.move_id)
        self.assertAlmostEqual(order.alter3d_balance_due, 0.0)


@tagged('post_install', '-at_install')
class TestWave6CommercialBlAndOutbound(Alter3dSalesCommon):
    """Wave 6C: 2-track Devis/Proforma, strict 2-lock BL gate, BL->Facture timbre, zero-fiscal BL SVG & Option 4A."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.print_item = cls._service(cls, cls.company_a, name='W6 Pièce Impression 3D', price=4000.0, floor=0.0, cost=900.0)

    def _enable_official_company(self, mode='official_reel'):
        self.company_a.sudo().write({
            'alter3d_fiscal_mode': mode,
            'alter3d_company_rc': 'RC-SYNTH-W6',
            'alter3d_company_nif': 'NIF-SYNTH-W6',
            'alter3d_company_nis': 'NIS-SYNTH-W6',
            'alter3d_company_ai': 'AI-SYNTH-W6',
            'alter3d_timbre_enabled': True,
        })

    def test_01_two_track_devis_vs_proforma_and_strict_2_lock_bl_gate(self):
        # Track 1: Devis -> waiting_gates BL, zero auto-invoice
        order = self._order(self.sales_a, [(self.print_item, 2, 4000.0)])
        self.assertEqual(order.alter3d_quote_stage, 'devis')
        self.assertEqual(order.alter3d_payment_status_badge, 'unpaid')
        order.action_confirm()
        self.assertEqual(len(order.alter3d_bl_ids), 1)
        self.assertFalse(order.invoice_ids)

        bl = order.alter3d_bl_ids[0]
        self.assertTrue(bl.name.startswith('BL/'))
        self.assertEqual(bl.state, 'waiting_gates')
        self.assertEqual(bl.payment_gate_state, 'pending')
        self.assertEqual(bl.handover_gate_state, 'pending')

        # Idempotent re-call never duplicates BL
        self.env['alter3d.bon.livraison']._ensure_from_sale_order(order)
        self.assertEqual(len(order.alter3d_bl_ids), 1)

        # RC-2 (i): Operational edits (notes / recipient_name) succeed while BL is in waiting_gates
        sales_bl = self._as(self.sales_a, bl)
        sales_bl.write({
            'notes': 'Livraison atelier vérifiée — emballage anti-choc',
            'recipient_name': 'Karim Transporteur',
        })
        self.assertEqual(bl.notes, 'Livraison atelier vérifiée — emballage anti-choc')
        self.assertEqual(bl.recipient_name, 'Karim Transporteur')

        # RC-2 (iii): Forging guarded fields or _write_guarded token is refused in waiting_gates & create()
        sales_env = self._env_for(self.sales_a, self.company_a)
        for forged_vals in (
            {'state': 'confirmed'},
            {'payment_gate_state': 'paid_full'},
            {'handover_gate_state': 'validated'},
            {'invoice_id': False},
            {'destock_picking_id': False},
            {'confirmed_by': self.sales_a.id},
        ):
            with self.assertRaises(AccessError):
                sales_bl.write(forged_vals)
            with self.assertRaises(AccessError):
                self._owner(bl).write(forged_vals)
        with self.assertRaises(AccessError):
            sales_bl._write_guarded({'state': 'confirmed'}, _token='forged')
        with self.assertRaises(AccessError):
            self._owner(bl)._write_guarded({'state': 'confirmed'}, _token='forged')
        with self.assertRaises(AccessError):
            sales_env['alter3d.bon.livraison'].with_context(_alter3d_auto_create_bl=True).create({
                'partner_id': order.partner_id.id,
                'company_id': self.company_a.id,
                'state': 'confirmed',
            })
        for forged_create_vals in (
            {'state': 'confirmed'},
            {'payment_gate_state': 'paid_full'},
            {'handover_gate_state': 'validated'},
            {'invoice_id': 1},
            {'destock_picking_id': 1},
        ):
            vals_bad = {'partner_id': order.partner_id.id, 'company_id': self.company_a.id}
            vals_bad.update(forged_create_vals)
            with self.assertRaises(AccessError):
                sales_env['alter3d.bon.livraison'].create(vals_bad)

        # Non-draft BL cannot be unlinked
        with self.assertRaises(UserError) as ctx_bl_wait:
            self._owner(bl).unlink()
        self.assertIn('Suppression refusée', str(ctx_bl_wait.exception))

        # Cannot confirm BL while either Lock 1 or Lock 2 is pending
        with self.assertRaises(ValidationError):
            self._owner(bl).action_confirm_bl()

        # Sales cannot approve Lock 1 (Finance/Owner only)
        with self.assertRaises(AccessError):
            self._as(self.sales_a, bl).action_approve_payment_gate()

        # HIGH-1: Lock 2 is refused while Lock 1 is pending, for Sales and for the Owner alike
        for actor in (self.sales_a, self.owner_a):
            with self.assertRaises(ValidationError) as ctx_lock2:
                self._as(actor, bl).action_validate_handover_and_destock()
            self.assertIn('Verrou 1', str(ctx_lock2.exception))
        bl.invalidate_recordset()
        self.assertEqual(bl.handover_gate_state, 'pending')
        self.assertFalse(bl.destock_picking_id)
        with self.assertRaises(ValidationError):
            self._owner(bl).action_confirm_bl()

        # Partial deposit verified -> payment badge becomes 'partial'
        dep = self._payment(self.sales_a, order, 3000.0, kind='deposit', method='ccp')
        self._owner(dep).action_owner_verify()
        self.assertEqual(order.alter3d_payment_status_badge, 'partial')

        # Owner approves B2B/Owner release on Lock 1, Sales then hands over (Lock 2) -> confirm succeeds!
        self._owner(bl).action_approve_payment_gate(mode='b2b')
        self.assertEqual(bl.payment_gate_state, 'b2b_credit_approved')
        self._as(self.sales_a, bl).action_validate_handover_and_destock()
        self.assertEqual(bl.handover_gate_state, 'validated')
        self._owner(bl).action_confirm_bl()
        self.assertEqual(bl.state, 'confirmed')

        # RC-2 (ii): Once confirmed, editing BL fields or adding/editing/deleting line_ids raises AccessError
        with self.assertRaises(AccessError):
            sales_bl.write({'notes': 'Tentative modification après confirmation'})
        with self.assertRaises(AccessError):
            self._owner(bl).write({'recipient_name': 'Autre'})
        with self.assertRaises(AccessError):
            sales_bl.write({'line_ids': [Command.create({'description': 'Ligne pirate', 'quantity': 1.0})]})
        with self.assertRaises(AccessError):
            sales_env['alter3d.bon.livraison.line'].create({
                'bl_id': bl.id,
                'description': 'Ligne pirate directe',
                'quantity': 1.0,
            })
        with self.assertRaises(AccessError):
            sales_bl.line_ids[0].write({'quantity': 99.0})
        with self.assertRaises(AccessError):
            self._owner(bl.line_ids[0]).unlink()
        with self.assertRaises(UserError) as ctx_bl_conf:
            self._owner(bl).unlink()
        self.assertIn('Suppression refusée', str(ctx_bl_conf.exception))

        # Remaining balance verified -> auto-syncs BL payment_gate_state to 'paid_full' & order badge to 'paid'
        bal = self._payment(self.sales_a, order, 5000.0, kind='balance', method='ccp')
        self._owner(bal).action_owner_verify()
        self.assertEqual(order.alter3d_payment_status_badge, 'paid')
        self.assertEqual(bl.payment_gate_state, 'paid_full')

        # Track 2: Proforma on official company auto-creates waiting_gates BL + draft Facture
        self._enable_official_company(mode='official_ifu')
        proforma_so = self._order(self.sales_a, [(self.print_item, 1, 6000.0)])
        proforma_so.action_set_quote_proforma()
        self.assertEqual(proforma_so.alter3d_quote_stage, 'proforma')
        proforma_so.action_confirm()
        self.assertEqual(len(proforma_so.alter3d_bl_ids), 1)
        self.assertEqual(len(proforma_so.invoice_ids), 1)
        self.assertEqual(proforma_so.invoice_ids[0].state, 'draft')
        self.assertEqual(proforma_so.invoice_ids[0].alter3d_doc_mode, 'facture_officielle')

    def test_02_bl_to_facture_recapitulative_timbre_and_zero_fiscal_bl_svg(self):
        self._enable_official_company(mode='official_ifu')
        b2b_client = self._customer(self.company_a, name='W6 Atelier Client B2B')
        b2b_client.sudo().write({
            'alter3d_rc': 'CLI-RC-99',
            'alter3d_nif': 'CLI-NIF-99',
            'alter3d_nis': 'CLI-NIS-99',
            'alter3d_ai': 'CLI-AI-99',
        })

        so1 = self._order(self.sales_a, [(self.print_item, 1, 5000.0)], partner=b2b_client)
        dep1 = self._payment(self.sales_a, so1, 2000.0, kind='deposit', method='ccp')
        self._owner(dep1).action_owner_verify()
        so1.action_confirm()
        bl1 = so1.alter3d_bl_ids[0]

        # Render BL A4 & A6 on an official company: ZERO fiscal IDs, ZERO TVA/HT, Option 1A payment breakdown present
        for rep_name in ('alter3d_sales.report_bon_livraison_a4', 'alter3d_sales.report_bon_livraison_a6'):
            bl_html = self._env_for(self.sales_a, self.company_a)['ir.actions.report']._render_qweb_html(
                rep_name, bl1.ids
            )[0].decode('utf-8')
            self.assertIn('BON DE LIVRAISON', bl_html)
            self.assertIn('PRIX UNIT. (DA)', bl_html)
            self.assertIn('MONTANT (DA)', bl_html)
            self.assertIn('TOTAL (DA)', bl_html)
            self.assertIn('DÉJÀ RÉGLÉ', bl_html)
            self.assertIn('RESTE À PAYER (DA)', bl_html)
            self.assertIn('MONTANT DÛ / RESTE À PAYER', bl_html)
            self.assertIn('Partiellement réglé', bl_html)
            self.assertIn('Cachet &amp; Signature Atelier', bl_html)
            for forbidden_tok in (
                'RC-SYNTH-W6', 'NIF-SYNTH-W6', 'NIS-SYNTH-W6', 'AI-SYNTH-W6',
                'CLI-RC-99', 'CLI-NIF-99', 'CLI-NIS-99', 'CLI-AI-99',
                'TVA', 'P.U. HT', 'MONTANT HT', 'Sous-total HT', 'TOTAL TTC',
            ):
                self.assertNotIn(forbidden_tok, bl_html)

        sortie_rep = self.env.ref(
            'alter3d_documents.action_report_stock_picking_etat_sortie_a4',
            raise_if_not_found=False,
        )
        if sortie_rep:
            self.assertEqual(sortie_rep.name, 'Bon de Sortie Magasin (A4)')

        # Single BL -> Facture settled via CCP carries 0 DA Droit de Timbre
        from odoo.addons.alter3d_sales.models.bon_livraison import _render_brand_pdf_bytes_for_record
        _bl_pdf_bytes, bl_pdf_fname, _bl_xmlid = _render_brand_pdf_bytes_for_record(self.env, bl1)
        self.assertTrue(bl_pdf_fname.startswith('BL_'))
        self.assertFalse(bl_pdf_fname.startswith('BL_BL_'))

        self._owner(bl1).action_approve_payment_gate(mode='b2b')
        self._owner(bl1).action_validate_handover_and_destock()
        self._owner(bl1).action_confirm_bl()

        # Non-commercial roles (Shipping / Warehouse) cannot convert a BL into a Facture
        Users = self.env['res.users'].sudo()
        for grp_xmlid, login_code in (
            ('alter3d_security.group_alter3d_shipping', 'w6_bl_ship_refuse'),
            ('alter3d_security.group_alter3d_warehouse', 'w6_bl_wh_refuse'),
        ):
            non_comm_user = Users.create({
                'name': f'Non-Commercial {login_code}',
                'login': login_code,
                'email': f'{login_code}@synthetic.alter3d.local',
                'company_id': self.company_a.id,
                'company_ids': [Command.set([self.company_a.id])],
                'group_ids': [Command.set([self.env.ref(grp_xmlid).id])],
            })
            with self.assertRaises(AccessError):
                self._env_for(non_comm_user, self.company_a)['alter3d.bon.livraison'].browse(
                    bl1.id
                ).action_create_facture_from_bl(payment_mode='ccp')

        inv_ccp = self._owner(bl1).action_create_facture_from_bl(payment_mode='ccp')
        self.assertFalse(inv_ccp.alter3d_cash_settled)
        self.assertAlmostEqual(inv_ccp.alter3d_timbre_due, 0.0, places=2)
        self.assertEqual(bl1.state, 'invoiced')

        # Multi-BL batch (Facture Récapitulative) settled in cash carries Art. 100 Droit de Timbre > 0 DA
        so2 = self._order(self.sales_a, [(self.print_item, 1, 4000.0)], partner=b2b_client)
        so3 = self._order(self.sales_a, [(self.print_item, 2, 3000.0)], partner=b2b_client)
        so2.action_confirm()
        so3.action_confirm()
        batch_bls = so2.alter3d_bl_ids | so3.alter3d_bl_ids
        self._env_for(self.owner_a, self.company_a)['alter3d.bon.livraison'].browse(batch_bls.ids).action_approve_payment_gate(mode='b2b')
        self._env_for(self.owner_a, self.company_a)['alter3d.bon.livraison'].browse(batch_bls.ids).action_validate_handover_and_destock()
        self._env_for(self.owner_a, self.company_a)['alter3d.bon.livraison'].browse(batch_bls.ids).action_confirm_bl()
        inv_recap_cash = self._env_for(self.owner_a, self.company_a)['alter3d.bon.livraison'].browse(batch_bls.ids).action_create_facture_from_bl(payment_mode='cash')
        self.assertTrue(inv_recap_cash.alter3d_cash_settled)
        self.assertGreater(inv_recap_cash.alter3d_timbre_due, 0.0)
        self.assertEqual(len(inv_recap_cash.invoice_line_ids), 2)
        self.assertTrue(all(b.state == 'invoiced' and b.invoice_id == inv_recap_cash for b in batch_bls))

    def test_03_option_4a_email_draft_wizard_never_autosends_and_founder_3d_signatures(self):
        Users = self.env['res.users'].sudo()
        amine = Users.create({
            'name': 'Chamil AMINE',
            'login': 'w6_chamil_amine',
            'email': 'amine@synthetic.alter3d.local',
            'company_id': self.company_a.id,
            'company_ids': [Command.set([self.company_a.id])],
            'group_ids': [Command.set([self.env.ref('alter3d_security.group_alter3d_owner').id])],
        })
        chahine = Users.create({
            'name': 'Cherouat Chahine',
            'login': 'w6_cherouat_chahine',
            'email': 'chahine@synthetic.alter3d.local',
            'company_id': self.company_a.id,
            'company_ids': [Command.set([self.company_a.id])],
            'group_ids': [Command.set([self.env.ref('alter3d_security.group_alter3d_owner').id])],
        })
        self.assertIn('Chamil AMINE', amine.alter3d_email_signature_html or '')
        self.assertIn('#166FFF', amine.alter3d_email_signature_html or '')
        self.assertIn('Cherouat Chahine', chahine.alter3d_email_signature_html or '')

        # Self-editable signature via SELF_WRITEABLE_FIELDS
        amine_env = self._env_for(amine, self.company_a)
        amine_env['res.users'].browse(amine.id).write({
            'alter3d_email_signature_html': '<div>Custom 3D Signature — Chamil AMINE</div>',
        })
        self.assertIn('Custom 3D Signature', amine.alter3d_email_signature_html)

        client = self._customer(self.company_a, name='W6 Email Client')
        client.sudo().write({'email': 'client.w6@synthetic.alter3d.local'})
        so = self._order(amine, [(self.print_item, 1, 4500.0)], partner=client)

        mail_before = self.env['mail.mail'].sudo().search_count([])
        act = amine_env['sale.order'].browse(so.id).action_open_email_draft_wizard()
        self.assertEqual(act['res_model'], 'alter3d.document.email.draft.wizard')
        self.assertEqual(act['target'], 'new')
        # NEVER auto-sends or queues mail.mail on modal open!
        self.assertEqual(self.env['mail.mail'].sudo().search_count([]), mail_before)

        wiz = amine_env['alter3d.document.email.draft.wizard'].browse(act['res_id'])
        self.assertEqual(wiz.state, 'draft')
        self.assertEqual(wiz.recipient_email, 'client.w6@synthetic.alter3d.local')
        self.assertIn('Custom 3D Signature', wiz.body_html)
        self.assertEqual(len(wiz.attachment_ids), 1)
        self.assertFalse(wiz.attachment_ids[0].public)
        self.assertEqual(wiz.attachment_ids[0].company_id, self.company_a)

        # Saving draft keeps mail.mail in 'cancel' so MailMail.process_email_queue() NEVER auto-sends (OUTBOUND-APPROVAL-4A)
        wiz.action_save_outgoing_draft()
        self.assertEqual(wiz.state, 'queued')
        self.assertTrue(wiz.mail_id)
        self.assertEqual(wiz.mail_id.sudo().state, 'cancel')
        self.env['mail.mail'].sudo().process_email_queue()
        wiz.mail_id.invalidate_recordset()
        self.assertEqual(wiz.mail_id.sudo().state, 'cancel')

        # Private attachment exfiltration guard: sales_a cannot attach Owner/Finance petty cash receipt scan
        import base64 as _b64
        sample_png_b64 = _b64.b64encode(
            b'\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x02\x00\x00\x00\x90wS\xde'
            b'\x00\x00\x00\x0cIDATx\x9cc\xf8\xcf\xc0\x00\x00\x03\x01\x01\x00\x18\xdd\x8d\xb0\x00\x00\x00\x00IEND\xaeB`\x82'
        ).decode('ascii')
        self.company_a.sudo()._alter3d_ensure_custody_journals()
        cat_kra = self.env.ref('alter3d_finance.expense_cat_01_loyer_kra')
        priv_exp = amine_env['alter3d.petty.cash.expense'].with_company(self.company_a).create({
            'company_id': self.company_a.id,
            'category_id': cat_kra.id,
            'amount': 15000.0,
            'receipt_photo': sample_png_b64,
            'receipt_photo_filename': 'secret_receipt.png',
        })
        priv_att_id = priv_exp.sudo().receipt_attachment_id.id
        self.assertTrue(priv_att_id)

        sales_env = self._env_for(self.sales_a, self.company_a)
        with self.assertRaises(AccessError):
            sales_env['sale.order'].browse(so.id).action_open_email_draft_wizard()

        so_sales = self._order(self.sales_a, [(self.print_item, 1, 4500.0)], partner=client)
        act_sales = sales_env['sale.order'].browse(so_sales.id).action_open_email_draft_wizard()
        wiz_sales = sales_env['alter3d.document.email.draft.wizard'].browse(act_sales['res_id'])
        with self.assertRaises(AccessError):
            wiz_sales.write({'attachment_ids': [Command.set([priv_att_id])]})
        with self.assertRaises(AccessError):
            sales_env['alter3d.document.email.draft.wizard'].create({
                'company_id': self.company_a.id,
                'res_model': 'sale.order',
                'res_id': so_sales.id,
                'recipient_email': 'exfil@synthetic.alter3d.local',
                'subject': 'Exfil attempt',
                'attachment_ids': [Command.set([priv_att_id])],
            })


@tagged('post_install', '-at_install')
class TestSecAuditBlHardening(Alter3dSalesCommon):
    """SEC-H2/H3/M1/M2/M5/L9/N3: BL lock integrity, discount-faithful invoicing, COD gate, fail-closed destock, cancel."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.print_item = cls._service(cls, cls.company_a, name='SEC Pièce Impression 3D', price=4000.0, floor=0.0, cost=900.0)
        cls.storable = cls.env['product.product'].with_company(cls.company_a).create({
            'name': 'SEC Pièce Stockée',
            'type': 'consu',
            'is_storable': True,
            'company_id': cls.company_a.id,
            'list_price': 1500.0,
            'standard_price': 600.0,
            'alter3d_min_sale_price_dzd': 0.0,
            'taxes_id': [Command.clear()],
            'supplier_taxes_id': [Command.clear()],
        })
        cls.warehouse = cls.env['stock.warehouse'].search(
            [('company_id', '=', cls.company_a.id)], order='is_alter3d_main_warehouse desc, id asc', limit=1,
        )

    def _confirmed_order(self, lines, partner=None, user=None):
        order = self._order(user or self.sales_a, lines, partner=partner)
        order.action_confirm()
        return order, order.alter3d_bl_ids[0]

    def _confirm_bl(self, bl):
        owner_bl = self._owner(bl)
        owner_bl.action_approve_payment_gate(mode='b2b')
        owner_bl.action_validate_handover_and_destock()
        owner_bl.action_confirm_bl()
        return owner_bl

    def _on_hand(self, product):
        return self.env['stock.quant'].sudo()._get_available_quantity(product.sudo(), self.warehouse.lot_stock_id)

    def _receive(self, product, qty):
        self.env['stock.quant'].sudo()._update_available_quantity(product.sudo(), self.warehouse.lot_stock_id, qty)

    def _enable_official_company(self, mode='official_reel'):
        self.company_a.sudo().write({
            'alter3d_fiscal_mode': mode,
            'alter3d_company_rc': 'RC-SYNTH-SEC',
            'alter3d_company_nif': 'NIF-SYNTH-SEC',
            'alter3d_company_nis': 'NIS-SYNTH-SEC',
            'alter3d_company_ai': 'AI-SYNTH-SEC',
            'alter3d_timbre_enabled': True,
        })

    # ---- SEC-H2 -------------------------------------------------------------------------------
    def test_h2_lock1_freezes_header_and_lines_and_one_active_bl_per_order(self):
        order, bl = self._confirmed_order([(self.print_item, 1, 4000.0)])
        sales_bl = self._as(self.sales_a, bl)
        other_order = self._order(self.sales_a, [(self.print_item, 1, 1000.0)])
        other_partner = self._customer(self.company_a, name='SEC Autre Client')

        with self.assertRaises(AccessError):
            sales_bl.write({'sale_order_id': other_order.id})
        sales_bl.line_ids[0].write({'description': 'Pièce ajustée avant Verrou 1'})
        self.assertEqual(bl.line_ids[0].description, 'Pièce ajustée avant Verrou 1')

        BL = self._env_for(self.owner_a, self.company_a)['alter3d.bon.livraison']
        dup_vals = {'sale_order_id': order.id, 'partner_id': order.partner_id.id, 'company_id': self.company_a.id}
        with self.assertRaises(ValidationError):
            BL.create(dup_vals)

        self._owner(bl).action_approve_payment_gate(mode='b2b')
        for frozen_vals in (
            {'partner_id': other_partner.id},
            {'currency_id': self.env.ref('base.EUR').id},
            {'line_ids': [Command.create({'description': 'Ligne pirate', 'quantity': 1.0})]},
            {'sale_order_id': other_order.id},
        ):
            with self.assertRaises(AccessError):
                sales_bl.write(frozen_vals)
        with self.assertRaises(AccessError):
            sales_bl.line_ids[0].write({'quantity': 9.0})
        with self.assertRaises(AccessError):
            self._owner(bl.line_ids[0]).unlink()
        with self.assertRaises(AccessError):
            self._env_for(self.sales_a, self.company_a)['alter3d.bon.livraison.line'].create({
                'bl_id': bl.id, 'description': 'Ligne pirate directe', 'quantity': 1.0,
            })

        self._owner(bl).action_cancel_bl('Doublon test')
        self.assertEqual(bl.state, 'cancelled')
        self.assertTrue(BL.create(dup_vals))

    def test_h2_payment_state_never_inflated_by_the_gate_flag(self):
        order, bl = self._confirmed_order([(self.print_item, 1, 3000.0)])
        bl.sudo()._write_guarded({'payment_gate_state': 'paid_full'}, _token=_WORKFLOW_TOKEN)
        bl.invalidate_recordset()
        self.assertEqual(bl.paid_amount, 0.0)
        self.assertEqual(bl.balance_due, 3000.0)
        self.assertEqual(bl.alter3d_payment_status_badge, 'unpaid')
        pay = self._payment(self.sales_a, order, 3000.0, kind='balance', method='ccp')
        self._owner(pay).action_owner_verify()
        bl.invalidate_recordset()
        self.assertEqual(bl.paid_amount, 3000.0)
        self.assertEqual(bl.balance_due, 0.0)
        self.assertEqual(bl.alter3d_payment_status_badge, 'paid')

    # ---- SEC-H3 + SEC-N3 ---------------------------------------------------------------------
    def _discounted_bl(self, client, taxed):
        order = self._env_for(self.sales_a, self.company_a)['sale.order'].with_company(self.company_a).create({
            'partner_id': client.id,
            'company_id': self.company_a.id,
            'order_line': [Command.create({
                'product_id': taxed.id, 'product_uom_qty': 10.0, 'price_unit': 1000.0, 'discount': 10.0,
            })],
        })
        order.action_confirm()
        bl = order.alter3d_bl_ids[0]
        self._confirm_bl(bl)
        return order, bl

    def test_h3_official_facture_from_bl_keeps_line_discount(self):
        self._enable_official_company(mode='official_reel')
        tax19 = self.env['account.chart.template'].with_company(self.company_a).ref('l10n_dz_vat_sale_19_prod')
        taxed = self.env['product.product'].with_company(self.company_a).create({
            'name': 'SEC Pièce TVA', 'type': 'service', 'company_id': self.company_a.id,
            'list_price': 1000.0, 'taxes_id': [Command.set(tax19.ids)],
        })
        client = self._customer(self.company_a, name='SEC Client TVA')

        order, bl = self._discounted_bl(client, taxed)
        self.assertAlmostEqual(order.amount_total, 10710.0, places=2)
        self.assertAlmostEqual(bl.amount_total, 10710.0, places=2)
        single = self._owner(bl).action_create_facture_from_bl('cash')
        self.assertAlmostEqual(single.amount_total, 10710.0, places=2)
        self.assertEqual(single.invoice_line_ids.mapped('discount'), [10.0])
        self.assertAlmostEqual(single.alter3d_timbre_due, compute_timbre(10710.0), places=2)
        self.assertNotEqual(single.alter3d_timbre_due, compute_timbre(11900.0))

        _o1, bl1 = self._discounted_bl(client, taxed)
        _o2, bl2 = self._discounted_bl(client, taxed)
        recap = self._env_for(self.owner_a)['alter3d.bon.livraison'].browse((bl1 | bl2).ids).action_create_facture_from_bl('bank')
        self.assertAlmostEqual(recap.amount_total, 21420.0, places=2)

    def _vat_bl(self, client, taxed, qty, unit, discount=0.0):
        order = self._env_for(self.sales_a, self.company_a)['sale.order'].with_company(self.company_a).create({
            'partner_id': client.id,
            'company_id': self.company_a.id,
            'order_line': [Command.create({
                'product_id': taxed.id, 'product_uom_qty': qty, 'price_unit': unit, 'discount': discount,
            })],
        })
        order.action_confirm()
        bl = order.alter3d_bl_ids[0]
        self._confirm_bl(bl)
        return order, bl

    def test_n3_bon_simplifie_facture_total_never_drifts_from_the_tax_included_total(self):
        """N-3: the tax-stripped Facture of a Bon Simplifié keeps the tax-included order total to the centime."""
        tax19 = self.env['account.chart.template'].with_company(self.company_a).ref('l10n_dz_vat_sale_19_prod')
        taxed = self.env['product.product'].with_company(self.company_a).create({
            'name': 'SEC Pièce TVA arrondi', 'type': 'service', 'company_id': self.company_a.id,
            'list_price': 1000.0, 'taxes_id': [Command.set(tax19.ids)],
        })
        # Réel puts 19 % on the order; without RC/NIF/NIS/AI the company can only print a Bon Simplifié, so the
        # Facture drops the VAT and the unit price becomes "tax-included total / quantity".
        self.company_a.sudo().write({
            'alter3d_fiscal_mode': 'official_reel',
            'alter3d_company_rc': False, 'alter3d_company_nif': False,
            'alter3d_company_nis': False, 'alter3d_company_ai': False,
        })
        self.assertFalse(self.company_a._alter3d_official_ready())
        client = self._customer(self.company_a, name='SEC Client Arrondi')

        scenarios = (
            # label, qty, unit price before VAT, discount %, expected shape
            ('whole qty: 3 x 333.34 would give 1000.02 for a 1000.03 order', 3.0, 280.12, 0.0, 'split'),
            ('discount: gross price cannot reproduce the discounted total', 3.0, 480.5, 10.0, 'adjust'),
            ('fractional qty cannot be split in whole units', 2.5, 280.12, 0.0, 'adjust'),
        )
        for label, qty, unit, discount, shape in scenarios:
            with self.subTest(label):
                order, bl = self._vat_bl(client, taxed, qty, unit, discount)
                sol = order.order_line
                target = sol.price_total
                kept = 1.0 - discount / 100.0
                gross = round(target / (qty * kept), 2)
                self.assertNotAlmostEqual(
                    round(qty * gross * kept, 2), target, places=2,
                    msg='scenario must be one where unit price x quantity cannot land on the order total',
                )
                self.assertAlmostEqual(bl.amount_total, target, places=2)

                inv = self._owner(bl).action_create_facture_from_bl('bank')
                self.assertEqual(inv.alter3d_doc_mode, 'bon_simplifie')
                self.assertFalse(inv.invoice_line_ids.tax_ids, 'a Bon Simplifié never shows VAT')
                self.assertAlmostEqual(inv.amount_total, target, places=2)

                lines = inv.invoice_line_ids
                self.assertEqual(len(lines), 2)
                if shape == 'split':
                    self.assertEqual(lines.mapped('sale_line_ids'), sol, 'both pieces stay tied to the order line')
                    self.assertAlmostEqual(sum(lines.mapped('quantity')), qty)
                else:
                    adjust = lines.filtered(lambda ln: not ln.sale_line_ids)
                    main = lines - adjust
                    self.assertEqual(len(adjust), 1)
                    self.assertEqual(main.sale_line_ids, sol)
                    self.assertTrue(adjust.name.startswith('Ajustement arrondi TTC'))
                    self.assertFalse(adjust.product_id)
                    self.assertFalse(adjust.tax_ids)
                    self.assertAlmostEqual(abs(adjust.price_subtotal), 0.01, places=2)
                    self.assertEqual(adjust.account_id, main.account_id, 'the centime lands on the same income account')
                    self.assertAlmostEqual(main.quantity, qty)

                inv.sudo().action_post()
                sol.invalidate_recordset()
                self.assertAlmostEqual(sol.qty_invoiced, qty, places=2)

        # Control: an order line without tax already carries the exact unit price, so nothing is adjusted.
        _order, plain_bl = self._confirmed_order([(self.print_item, 3, 333.33)], partner=client)
        plain_sol = plain_bl.sudo().line_ids.sale_line_id
        self.assertEqual(
            self.env['alter3d.bon.livraison.line']._pricing_from_sale_line(plain_sol), (333.33, 0.0),
        )
        plain_inv = self._owner(self._confirm_bl(plain_bl)).action_create_facture_from_bl('bank')
        self.assertEqual(len(plain_inv.invoice_line_ids), 1)
        self.assertAlmostEqual(plain_inv.amount_total, 999.99, places=2)

    def test_n3_recap_refuses_mixed_currency_and_unspecified_cash_mix(self):
        client = self._customer(self.company_a, name='SEC Client Récap')

        def _bl(mode):
            _o, bl = self._confirmed_order([(self.print_item, 1, 2000.0)], partner=client)
            self._as(self.sales_a, bl).write({'settlement_mode': mode})
            return self._confirm_bl(bl)

        bl_a, bl_b = _bl('bank'), _bl('bank')
        self.env.cr.execute(
            'UPDATE alter3d_bon_livraison SET currency_id = %s WHERE id = %s', (self.env.ref('base.EUR').id, bl_b.id),
        )
        (bl_a | bl_b).invalidate_recordset()
        owner_env = self._env_for(self.owner_a)['alter3d.bon.livraison']
        with self.assertRaises(ValidationError):
            owner_env.browse((bl_a | bl_b).ids).action_create_facture_from_bl('bank')

        cash_bl, bank_bl = _bl('cash'), _bl('bank')
        pair = owner_env.browse((cash_bl | bank_bl).ids)
        with self.assertRaises(ValidationError):
            pair.action_create_facture_from_bl()
        recap = pair.action_create_facture_from_bl('bank')
        self.assertFalse(recap.alter3d_cash_settled)

    # ---- SEC-M1 -------------------------------------------------------------------------------
    def test_m1_cod_gate_requires_a_cod_order(self):
        order, bl = self._confirmed_order([(self.print_item, 1, 4000.0)])
        fin_bl = self._as(self.finance_a, bl)
        self.assertFalse(fin_bl.has_cod_order)
        with self.assertRaises(ValidationError):
            fin_bl.action_approve_payment_gate(mode='cod')
        self.assertEqual(bl.payment_gate_state, 'pending')

        # LOW-2: a draft courier_cod payment typed by Sales is not a COD shipment and never opens Lock 1
        self._env_for(self.sales_a, self.company_a)['alter3d.sale.payment'].with_company(self.company_a).create({
            'order_id': order.id,
            'kind': 'balance',
            'method': 'courier_cod',
            'amount': 1.0,
            'reference': 'YAL-COD-SEC-1',
        })
        bl.invalidate_recordset()
        self.assertFalse(bl.has_cod_order)
        for mode in ('cod', 'auto'):
            with self.assertRaises(ValidationError):
                fin_bl.action_approve_payment_gate(mode=mode)
        self.assertEqual(bl.payment_gate_state, 'pending')

    # ---- SEC-M2 + SEC-M5 ---------------------------------------------------------------------
    def test_m2_lock2_refuses_short_storable_stock_but_services_pass(self):
        self.assertEqual(self._on_hand(self.storable), 0.0)
        order, bl = self._confirmed_order([(self.storable, 3, 1500.0)], user=self.owner_a)
        self._owner(bl).action_approve_payment_gate(mode='b2b')
        with self.assertRaises(ValidationError) as ctx:
            self._owner(bl).action_validate_handover_and_destock()
        self.assertIn(self.storable.display_name, str(ctx.exception))
        self.assertIn('3.00', str(ctx.exception))
        bl.invalidate_recordset()
        self.assertEqual(bl.handover_gate_state, 'pending')
        self.assertFalse(bl.destock_picking_id)

        self._receive(self.storable, 5.0)
        self._owner(bl).action_validate_handover_and_destock()
        bl.invalidate_recordset()
        self.assertEqual(bl.handover_gate_state, 'validated')
        self.assertEqual(bl.destock_picking_id.state, 'done')
        self.assertEqual(self._on_hand(self.storable), 2.0)

        _svc_order, svc_bl = self._confirmed_order([(self.print_item, 1, 4000.0)])
        self._owner(svc_bl).action_approve_payment_gate(mode='b2b')
        self._owner(svc_bl).action_validate_handover_and_destock()
        self.assertEqual(svc_bl.handover_gate_state, 'validated')
        self.assertFalse(svc_bl.destock_picking_id)

    def test_m5_cancel_is_owner_manager_finance_only_and_returns_stock(self):
        self._receive(self.storable, 5.0)
        _order, bl = self._confirmed_order([(self.storable, 3, 1500.0)], user=self.owner_a)
        self._owner(bl).action_approve_payment_gate(mode='b2b')
        self._owner(bl).action_validate_handover_and_destock()
        self.assertEqual(self._on_hand(self.storable), 2.0)

        for user in (self.sales_a, self.warehouse_a):
            with self.assertRaises(AccessError):
                self._as(user, bl).action_cancel_bl('Tentative non autorisée')
        bl.invalidate_recordset()
        self.assertNotEqual(bl.state, 'cancelled')
        self.assertEqual(self._on_hand(self.storable), 2.0)

        self._owner(bl).action_cancel_bl('Client a annulé la commande')
        bl.invalidate_recordset()
        self.assertEqual(bl.state, 'cancelled')
        self.assertEqual(self._on_hand(self.storable), 5.0)
        audit = self.env['alter3d.audit.log'].sudo().search([
            ('event_code', '=', 'BL_CANCELLED'), ('res_id', '=', bl.id),
        ])
        self.assertTrue(audit)
        details = json.loads(audit[0].details_json)
        self.assertEqual(details['reason'], 'Client a annulé la commande')
        self.assertTrue(details['return_picking_id'])

    # ---- SEC-L9 -------------------------------------------------------------------------------
    def test_l9_gate_actions_refuse_validated_or_confirmed_bl(self):
        _order, bl = self._confirmed_order([(self.print_item, 1, 4000.0)])
        owner_bl = self._owner(bl)
        owner_bl.action_approve_payment_gate(mode='b2b')
        owner_bl.action_validate_handover_and_destock()
        with self.assertRaises(ValidationError):
            owner_bl.action_validate_handover_and_destock()
        owner_bl.action_confirm_bl()
        self.assertEqual(bl.state, 'confirmed')
        with self.assertRaises(ValidationError):
            owner_bl.action_approve_payment_gate(mode='b2b')
        with self.assertRaises(ValidationError):
            owner_bl.action_validate_handover_and_destock()
        self.assertEqual(bl.payment_gate_state, 'b2b_credit_approved')


@tagged('post_install', '-at_install')
class TestWave6BackendHardeningAndDeletionRulebook(Alter3dSalesCommon):
    """Sales storable seller_ids fix, ERP Deletion Rulebook, quick client piece action & candle catalog guard."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.print_svc = cls._service(cls, cls.company_a, name='W6H Service 3D', price=5000.0, floor=0.0, cost=1200.0)
        cls.storable_a = cls.env['product.product'].with_company(cls.company_a).create({
            'name': 'W6H Pièce Stockée PETG',
            'type': 'consu',
            'is_storable': True,
            'company_id': cls.company_a.id,
            'alter3d_catalog_type': 'print_service',
            'list_price': 2500.0,
            'standard_price': 900.0,
            'alter3d_min_sale_price_dzd': 0.0,
            'taxes_id': [Command.clear()],
            'supplier_taxes_id': [Command.clear()],
        })
        supplier_a = cls._supplier(cls, cls.company_a, name='W6H Fournisseur Filament')
        cls.env['product.supplierinfo'].sudo().with_company(cls.company_a).create({
            'partner_id': supplier_a.id,
            'product_tmpl_id': cls.storable_a.product_tmpl_id.id,
            'company_id': cls.company_a.id,
            'price': 850.0,
        })

    def test_01_sales_storable_confirm_without_cost_viewer_and_seller_ids_still_hidden(self):
        """Task 1: group_alter3d_sales confirms storable SO while seller_ids & standard_price stay AccessError."""
        self.assertTrue(self.sales_a.has_group('alter3d_security.group_alter3d_sales'))
        self.assertFalse(self.sales_a.has_group('alter3d_inventory.group_alter3d_cost_viewer'))

        order = self._order(self.sales_a, [(self.storable_a, 2, 2500.0)])
        order.action_confirm()
        self.assertEqual(order.state, 'sale')
        self.assertEqual(len(order.alter3d_bl_ids), 1)
        if 'picking_ids' in order._fields:
            self.assertTrue(order.sudo().picking_ids)

        sales_env = self._env_for(self.sales_a, self.company_a)
        sales_prod = sales_env['product.product'].browse(self.storable_a.id)
        sales_tmpl = sales_env['product.template'].browse(self.storable_a.product_tmpl_id.id)

        with self.assertRaises(AccessError):
            sales_prod.read(['seller_ids'])
        with self.assertRaises(AccessError):
            sales_prod.read(['standard_price'])
        with self.assertRaises(AccessError):
            sales_tmpl.read(['seller_ids'])
        with self.assertRaises(AccessError):
            sales_tmpl.read(['standard_price'])
        # Forged context flag cannot bypass identity-token check
        with self.assertRaises(AccessError):
            sales_prod.with_context(_alter3d_procurement_token=True).read(['seller_ids'])
        with self.assertRaises(AccessError):
            sales_prod.with_context(_alter3d_procurement_token='forged').read(['standard_price'])

    def test_02_deletion_rulebook_draft_allowed_and_engaged_refused(self):
        """Task 2: Owner/Manager/Finance can delete empty drafts/cancelled; engaged records raise French UserError."""
        # 1. Sale Order: draft & empty cancelled deletable; confirmed or paid refused
        draft_so = self._order(self.sales_a, [(self.print_svc, 1, 5000.0)])
        self._as(self.manager_a, draft_so).unlink()
        self.assertFalse(draft_so.exists())

        cancel_empty_so = self._order(self.sales_a, [(self.print_svc, 1, 5000.0)])
        cancel_empty_so.write({'alter3d_cancel_reason': 'mistake'})
        cancel_empty_so.action_alter3d_quick_cancel()
        self._owner(cancel_empty_so).unlink()
        self.assertFalse(cancel_empty_so.exists())

        confirmed_so = self._order(self.sales_a, [(self.print_svc, 1, 5000.0)])
        confirmed_so.action_confirm()
        with self.assertRaises(UserError) as ctx_so:
            self._owner(confirmed_so).unlink()
        self.assertIn('Suppression refusée', str(ctx_so.exception))

        # 2. Sale Payment: a numbered receipt is never deleted by anyone; the Owner voids it instead (HIGH-3)
        pay_draft_owner = self._payment(self.sales_a, confirmed_so, 500.0)
        for user in (self.sales_a, self.manager_a, self.finance_a, self.owner_a):
            with self.assertRaises(UserError):
                self._as(user, pay_draft_owner).unlink()
        self.assertTrue(pay_draft_owner.exists())
        with self.assertRaises(UserError) as ctx_pay_num:
            pay_draft_owner.sudo().unlink()
        self.assertIn('Suppression interdite', str(ctx_pay_num.exception))
        self._owner(pay_draft_owner).action_owner_void(reason='Erreur saisie guichet')
        self.assertEqual(pay_draft_owner.state, 'cancelled')

        pay_verified = self._payment(self.sales_a, confirmed_so, 1000.0)
        self._owner(pay_verified).action_owner_verify()
        with self.assertRaises(UserError):
            self._owner(pay_verified).unlink()
        with self.assertRaises(ValidationError):
            self._owner(pay_verified).action_owner_void(reason='Tentative sur paiement vérifié')

        # 3. Bon de Livraison: draft & empty cancelled deletable; active waiting_gates refused
        owner_bl_model = self._env_for(self.owner_a, self.company_a)['alter3d.bon.livraison']
        cust = self._customer(self.company_a, name='W6H BL Delete Client')
        draft_bl = owner_bl_model.create({
            'company_id': self.company_a.id,
            'partner_id': cust.id,
            'state': 'draft',
        })
        self._as(self.manager_a, draft_bl).unlink()
        self.assertFalse(draft_bl.exists())

        empty_cancel_bl = owner_bl_model.create({
            'company_id': self.company_a.id,
            'partner_id': cust.id,
        })
        with self.assertRaises(UserError) as ctx_bl_active:
            self._as(self.manager_a, empty_cancel_bl).unlink()
        self.assertIn('Suppression refusée', str(ctx_bl_active.exception))
        self._owner(empty_cancel_bl).action_cancel_bl('Erreur saisie')
        self._as(self.manager_a, empty_cancel_bl).unlink()
        self.assertFalse(empty_cancel_bl.exists())

        # 4. Petty Cash Expense: a numbered voucher is never deleted; cancel keeps the number and logs an audit line
        exp_acc = self._account(self.company_a, 'l10n_dz_600')
        fin_exp_model = self._env_for(self.finance_a, self.company_a)['alter3d.petty.cash.expense']
        exp_draft_fin = fin_exp_model.create({
            'company_id': self.company_a.id,
            'expense_account_id': exp_acc.id,
            'description': 'W6H Draft Expense Fin',
            'amount': 300.0,
        })
        for user in (self.finance_a, self.manager_a, self.owner_a):
            with self.assertRaises(UserError):
                self._as(user, exp_draft_fin).unlink()
        with self.assertRaises(UserError) as ctx_exp_num:
            exp_draft_fin.sudo().unlink()
        self.assertIn('Suppression interdite', str(ctx_exp_num.exception))
        exp_draft_fin.action_cancel()
        self.assertEqual(exp_draft_fin.state, 'cancelled')
        self.assertTrue(self.env['alter3d.audit.log'].sudo().search_count([
            ('event_code', '=', 'PETTY_CASH_CANCELLED'), ('res_id', '=', exp_draft_fin.id),
        ]))

        exp_posted = fin_exp_model.create({
            'company_id': self.company_a.id,
            'expense_account_id': exp_acc.id,
            'description': 'W6H Posted Expense',
            'amount': 400.0,
        })
        exp_posted.action_post()
        with self.assertRaises(UserError):
            self._owner(exp_posted).unlink()

        # 5. Client Piece (if alter3d_documents installed): draft deletable; received refused
        if 'alter3d.client.piece' in self.env:
            cp_model = self._env_for(self.owner_a, self.company_a)['alter3d.client.piece']
            cp_draft = cp_model.create({
                'company_id': self.company_a.id,
                'partner_id': cust.id,
                'piece_name': 'W6H Draft Piece',
                'intake_condition_notes': 'RAS',
            })
            self._as(self.manager_a, cp_draft).unlink()
            self.assertFalse(cp_draft.exists())

            cp_recv = cp_model.create({
                'company_id': self.company_a.id,
                'partner_id': cust.id,
                'piece_name': 'W6H Received Piece',
                'intake_condition_notes': 'Reçue intacte',
            })
            cp_recv.action_mark_received()
            with self.assertRaises(UserError) as ctx_cp:
                self._owner(cp_recv).unlink()
            self.assertIn('Suppression refusée', str(ctx_cp.exception))

        # 6. Audit logs remain permanently undeletable
        audit_row = self.env['alter3d.audit.log'].sudo().search([('company_id', '=', self.company_a.id)], limit=1)
        if audit_row:
            with self.assertRaises(AccessError):
                self._owner(audit_row).unlink()

    def test_03_quick_client_piece_action_on_sale_order(self):
        """Task 3: action_open_create_client_piece opens alter3d.client.piece form with exact defaults."""
        order = self._order(self.sales_a, [(self.print_svc, 1, 5000.0)])
        if 'alter3d.client.piece' not in self.env:
            with self.assertRaises(UserError):
                order.action_open_create_client_piece()
            return
        act = order.action_open_create_client_piece()
        self.assertEqual(act['type'], 'ir.actions.act_window')
        self.assertEqual(act['res_model'], 'alter3d.client.piece')
        self.assertEqual(act['view_mode'], 'form')
        ctx = act['context']
        self.assertEqual(ctx['default_partner_id'], order.partner_id.id)
        self.assertEqual(ctx['default_company_id'], order.company_id.id)
        self.assertEqual(ctx['default_sale_order_id'], order.id)
        self.assertEqual(ctx['default_piece_description'], order.name)

    def test_04_company_and_candle_catalog_guard_on_sale_order_line(self):
        """Task 6: Block cross-company products & block candle products on non-Layl/non-Candle companies."""
        candle_in_a = self.env['product.product'].sudo().with_company(self.company_a).create({
            'name': 'W6H Stray Candle In A3D',
            'type': 'consu',
            'is_storable': True,
            'company_id': self.company_a.id,
            'alter3d_catalog_type': 'candle',
            'list_price': 1850.0,
            'taxes_id': [Command.clear()],
        })
        candle_in_b = self.env['product.product'].sudo().with_company(self.company_b).create({
            'name': 'W6H Layl Candle B',
            'type': 'consu',
            'is_storable': True,
            'company_id': self.company_b.id,
            'alter3d_catalog_type': 'candle',
            'list_price': 1850.0,
            'taxes_id': [Command.clear()],
        })

        # Candle catalog item refused on Alter 3D Print (company_a)
        with self.assertRaises(ValidationError):
            self._order(self.sales_a, [(candle_in_a, 1, 1850.0)], company=self.company_a)

        # Cross-company product (company_b item on company_a order) refused
        non_candle_in_b = self.env['product.product'].sudo().with_company(self.company_b).create({
            'name': 'W6H Non-Candle In B',
            'type': 'consu',
            'is_storable': True,
            'company_id': self.company_b.id,
            'alter3d_catalog_type': 'resale',
            'list_price': 1200.0,
            'taxes_id': [Command.clear()],
        })
        with self.assertRaises(UserError):
            self._order(self.owner_dual, [(non_candle_in_b, 1, 1200.0)], company=self.company_a)
        with self.assertRaises(UserError):
            self._order(self.owner_dual, [(candle_in_b, 1, 1850.0)], company=self.company_a)

        # Candle catalog item ALLOWED on Layl / Candle company (company_b)
        layl_order = self._order(self.sales_b, [(candle_in_b, 2, 1850.0)], company=self.company_b)
        self.assertEqual(layl_order.amount_total, 3700.0)


@tagged('post_install', '-at_install')
class TestSecRound2BlAndPaymentHardening(Alter3dSalesCommon):
    """Round 2: Lock order (HIGH-1), BL lines follow the quote (HIGH-2), numbered receipts (HIGH-3), candle flag (LOW-4)."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.print_item = cls._service(cls, cls.company_a, name='R2 Pièce Impression 3D', price=4000.0, floor=0.0, cost=900.0)
        cls.storable = cls.env['product.product'].with_company(cls.company_a).create({
            'name': 'R2 Pièce Stockée',
            'type': 'consu',
            'is_storable': True,
            'company_id': cls.company_a.id,
            'list_price': 1500.0,
            'standard_price': 600.0,
            'alter3d_min_sale_price_dzd': 0.0,
            'taxes_id': [Command.clear()],
            'supplier_taxes_id': [Command.clear()],
        })
        cls.warehouse = cls.env['stock.warehouse'].search(
            [('company_id', '=', cls.company_a.id)], order='is_alter3d_main_warehouse desc, id asc', limit=1,
        )

    def _confirmed_order(self, lines, user=None):
        order = self._order(user or self.sales_a, lines)
        order.action_confirm()
        return order, order.alter3d_bl_ids[0]

    def _on_hand(self, product):
        quants = self.env['stock.quant'].sudo().search([
            ('product_id', '=', product.id), ('location_id', '=', self.warehouse.lot_stock_id.id),
        ])
        return sum(quants.mapped('quantity'))

    # ---- HIGH-1 --------------------------------------------------------------------------------
    def test_high1_lock2_refused_until_lock1_and_stock_untouched(self):
        self.env['stock.quant'].sudo()._update_available_quantity(self.storable.sudo(), self.warehouse.lot_stock_id, 5.0)
        order, bl = self._confirmed_order([(self.storable, 3, 1500.0)], user=self.owner_a)
        states_before = order.sudo().picking_ids.mapped('state')
        for actor in (self.sales_a, self.owner_a):
            with self.assertRaises(ValidationError) as ctx:
                self._as(actor, bl).action_validate_handover_and_destock()
            self.assertIn('Verrou 1', str(ctx.exception))
        bl.invalidate_recordset()
        self.assertEqual(self._on_hand(self.storable), 5.0)
        self.assertEqual(order.sudo().picking_ids.mapped('state'), states_before)
        self.assertEqual(bl.handover_gate_state, 'pending')
        self.assertFalse(bl.destock_picking_id)

        self._owner(bl).action_approve_payment_gate(mode='b2b')
        self._owner(bl).action_validate_handover_and_destock()
        self.assertEqual(self._on_hand(self.storable), 2.0)
        self._owner(bl).action_confirm_bl()
        self.assertEqual(bl.state, 'confirmed')

    # ---- HIGH-2 --------------------------------------------------------------------------------
    def test_high2_bl_lines_follow_the_quote_and_cannot_diverge(self):
        order, bl = self._confirmed_order([(self.print_item, 2, 4000.0, 10.0)])
        line = bl.line_ids
        self.assertEqual(line.sale_line_id, order.order_line)
        self.assertEqual(line.discount, 10.0)
        self.assertAlmostEqual(bl.amount_total, order.amount_total, places=2)
        self.assertAlmostEqual(order.amount_total, 7200.0, places=2)
        from lxml import etree

        def _bl_lines_list_attrs(actor):
            arch = self._env_for(actor, self.company_a)['alter3d.bon.livraison'].get_view(view_type='form')['arch']
            nodes = etree.fromstring(arch).xpath("//field[@name='line_ids']/list")
            self.assertEqual(len(nodes), 1)
            return nodes[0].get('create'), nodes[0].get('delete')

        self.assertEqual(_bl_lines_list_attrs(self.owner_a), (None, None))
        self.assertEqual(_bl_lines_list_attrs(self.manager_a), (None, None))
        self.assertEqual(_bl_lines_list_attrs(self.sales_a), ('False', 'False'))
        self.assertEqual(_bl_lines_list_attrs(self.finance_a), ('False', 'False'))

        sales_line_model = self._env_for(self.sales_a, self.company_a)['alter3d.bon.livraison.line']
        free_item = {'bl_id': bl.id, 'product_id': self.storable.id, 'description': 'Bobine offerte', 'quantity': 1.0}
        with self.assertRaises(AccessError):
            sales_line_model.create(free_item)
        with self.assertRaises(AccessError):
            self._as(self.sales_a, bl).write({'line_ids': [Command.create(free_item)]})

        for vals in (
            {'price_unit': 1.0},
            {'discount': 100.0},
            {'product_id': self.storable.id},
            {'quantity': 1.0, 'price_unit': 10.0},
        ):
            with self.assertRaises(AccessError):
                self._as(self.sales_a, line).write(vals)
        with self.assertRaises(AccessError):
            self._owner(line).write({'price_unit': 1.0})
        with self.assertRaises(AccessError):
            self._owner(line).write({'discount': 0.0})
        with self.assertRaises(AccessError):
            self._as(self.sales_a, line).unlink()

        self._as(self.sales_a, line).write({'description': 'Pièce ajustée avant Verrou 1'})
        self.assertEqual(line.description, 'Pièce ajustée avant Verrou 1')

        with self.assertRaises(ValidationError):
            self._owner(line).write({'quantity': 3.0})
        with self.assertRaises(ValidationError):
            self._owner(line).write({'quantity': 0.0})
        bl.invalidate_recordset()
        self.assertAlmostEqual(bl.amount_total, 7200.0, places=2)

    def test_l1_bl_line_links_freeze_after_creation(self):
        """L-1: a BL line keeps its BL and its order line for good; moving it would inject or steal quantity."""
        order, bl = self._confirmed_order([(self.print_item, 1, 4000.0)])
        other_order, other_bl = self._confirmed_order([(self.print_item, 1, 4000.0)])
        standalone = self._env_for(self.owner_a, self.company_a)['alter3d.bon.livraison'].create({
            'partner_id': order.partner_id.id,
            'company_id': self.company_a.id,
        })
        free = self._env_for(self.owner_a, self.company_a)['alter3d.bon.livraison.line'].create({
            'bl_id': standalone.id, 'description': 'Pièce libre', 'quantity': 1.0,
        })

        for actor in (self.sales_a, self.owner_a):
            with self.assertRaisesRegex(AccessError, 'déplacée'):
                self._as(actor, free).write({'bl_id': bl.id})
            with self.assertRaisesRegex(AccessError, 'création'):
                self._as(actor, free).write({'sale_line_id': order.order_line.id})
        free.invalidate_recordset()
        self.assertEqual(free.bl_id, standalone)
        self.assertFalse(free.sale_line_id)
        self.assertEqual(bl.line_ids.ids, bl.line_ids.filtered('sale_line_id').ids)

        line = bl.line_ids
        for actor in (self.sales_a, self.owner_a):
            with self.assertRaisesRegex(AccessError, 'déplacée'):
                self._as(actor, line).write({'bl_id': other_bl.id})
            with self.assertRaisesRegex(AccessError, 'création'):
                self._as(actor, line).write({'sale_line_id': other_order.order_line.id})
        line.invalidate_recordset()
        self.assertEqual(line.bl_id, bl)
        self.assertEqual(line.sale_line_id, order.order_line)

        self._as(self.sales_a, free).write({'description': 'Pièce libre renommée'})
        self.assertEqual(free.description, 'Pièce libre renommée')

    def test_high2_lock1_auto_refuses_a_partial_delivery_total(self):
        order, bl = self._confirmed_order([(self.print_item, 2, 4000.0)])
        self._owner(bl.line_ids).write({'quantity': 1.0})
        bl.invalidate_recordset()
        self.assertAlmostEqual(bl.amount_total, 4000.0, places=2)
        self.assertAlmostEqual(order.amount_total, 8000.0, places=2)

        half = self._payment(self.sales_a, order, 4000.0, kind='deposit', method='ccp')
        self._owner(half).action_owner_verify()
        bl.invalidate_recordset()
        fin_bl = self._as(self.finance_a, bl)
        self.assertAlmostEqual(bl.balance_due, 4000.0, places=2)
        with self.assertRaises(ValidationError):
            fin_bl.action_approve_payment_gate(mode='paid_full')

        rest = self._payment(self.sales_a, order, 4000.0, kind='balance', method='ccp')
        self._owner(rest).action_owner_verify()
        bl.sudo()._write_guarded({
            'payment_gate_state': 'pending', 'payment_gate_approved_by': False, 'payment_gate_approved_at': False,
        }, _token=_WORKFLOW_TOKEN)
        bl.invalidate_recordset()
        with self.assertRaises(ValidationError) as ctx:
            fin_bl.action_approve_payment_gate(mode='auto')
        self.assertIn('diffère', str(ctx.exception))
        fin_bl.action_approve_payment_gate(mode='paid_full')
        self.assertEqual(bl.payment_gate_state, 'paid_full')

    # ---- HIGH-3 --------------------------------------------------------------------------------
    def test_high3_numbered_receipts_are_never_deleted_and_owner_void_keeps_the_row(self):
        order, _bl = self._confirmed_order([(self.print_item, 1, 5000.0)])
        pay = self._payment(self.sales_a, order, 500.0)
        for user in (self.sales_a, self.manager_a, self.finance_a, self.owner_a):
            with self.assertRaises(UserError):
                self._as(user, pay).unlink()
        with self.assertRaises(UserError) as ctx:
            pay.sudo().unlink()
        self.assertIn('Suppression interdite', str(ctx.exception))
        self.assertTrue(pay.exists())

        with self.assertRaises(AccessError):
            self._as(self.sales_a, pay).action_owner_void(reason='Erreur saisie guichet')
        with self.assertRaises(ValidationError):
            self._owner(pay).action_owner_void(reason=' ab ')
        self._owner(pay).action_owner_void(reason='Erreur saisie guichet')
        pay.invalidate_recordset()
        self.assertEqual(pay.state, 'cancelled')
        self.assertEqual(pay.void_reason, 'Erreur saisie guichet')
        self.assertEqual(pay.voided_by, self.owner_a)
        self.assertTrue(pay.voided_at)
        self.assertNotEqual(pay.name, 'New')
        self.assertTrue(self.env['alter3d.audit.log'].sudo().search_count([
            ('event_code', '=', 'SALE_PAYMENT_VOIDED'), ('res_id', '=', pay.id),
        ]))
        order.invalidate_recordset()
        self.assertEqual(order.alter3d_paid_amount, 0.0)
        html = self._env_for(self.owner_a, self.company_a)['ir.actions.report']._render_qweb_html(
            'alter3d_sales.report_payment_receipt_a6', pay.ids,
        )[0].decode('utf-8')
        self.assertIn('ANNULÉ', html)
        with self.assertRaises(ValidationError):
            self._owner(pay).action_owner_void(reason='Deuxième annulation')

    def test_n1_void_or_rejected_receipt_prints_zero_amount_and_diagonal_red_stamp(self):
        """N-1: a cancelled or rejected receipt must not read as money received on paper."""
        order, _bl = self._confirmed_order([(self.print_item, 1, 5000.0)])
        owner_env = self._env_for(self.owner_a, self.company_a)

        def svg_fields(payment, report='report.alter3d_sales.report_payment_receipt_a6'):
            """Render the receipt page and return (raw markup, {data-field: text}) for the first page."""
            raw = str(owner_env[report]._build_receipt_svg(self._as(self.owner_a, payment)))
            page = re.search(r'<svg\b.*?</svg>', raw, re.S).group(0)
            root = ET.fromstring(page)
            texts = {
                el.attrib['data-field']: ''.join(el.itertext())
                for el in root.iter() if el.attrib.get('data-field')
            }
            return raw, texts

        # A receipt that still counts: no stamp, the real amount.
        live = self._payment(self.sales_a, order, 700.0)
        raw_live, live_fields = svg_fields(live)
        self.assertNotIn('alter3d-void-watermark', raw_live)
        self.assertEqual(live_fields['montant-net'], '700,00 DA')
        self.assertEqual(live_fields['montant-ttc'], '700,00')
        self.assertIn('Reste à payer', live_fields['taxes-nature'])

        # Cancelled with a reason that tries to inject markup.
        voided = self._payment(self.sales_a, order, 1500.0)
        self._owner(voided).action_owner_void(reason='Erreur <a> & doublon')
        voided.invalidate_recordset()
        raw, fields_ = svg_fields(voided)
        self.assertEqual(raw.count('alter3d-void-watermark'), raw.count('</svg>'), 'one stamp per page')
        self.assertIn('rotate(-35 525 742.5)', raw)
        self.assertIn('#DC2626', raw)
        self.assertEqual(fields_['montant-net'], '0,00 DA ANNULÉ')
        self.assertEqual(fields_['ligne-1-prix-ht'], '0,00')
        self.assertEqual(fields_['ligne-1-montant-ht'], '0,00')
        self.assertEqual(fields_['montant-total-ht'], '0,00')
        self.assertEqual(fields_['montant-ttc'], '0,00')
        self.assertEqual(fields_['montant-acompte'], '0,00')
        self.assertTrue(fields_['ligne-1-designation'].startswith('[ANNULÉ]'))
        self.assertEqual(
            fields_['ttc-en-lettres'],
            'ANNULÉ — zéro dinar algérien (reçu initial de 1 500,00 DA invalidé)',
        )
        self.assertEqual(fields_['observation-1'], 'ANNULÉ — Motif : Erreur <a> & doublon')
        # NIT-3: a void receipt collected nothing, so it never prints the order's balance as "Reste à payer".
        self.assertEqual(fields_['taxes-nature'], 'ANNULÉ — Aucun règlement encaissé sur ce reçu.')
        self.assertNotIn('Reste à payer', raw)
        self.assertIn('&lt;a&gt; &amp; doublon', raw)
        self.assertNotIn('<a>', raw, 'the owner’s reason is escaped, never markup')

        # Rejected: same treatment, own word, no reason line.
        rejected = self._payment(self.sales_a, order, 900.0)
        self._owner(rejected).action_owner_reject()
        rejected.invalidate_recordset()
        raw_rej, rej_fields = svg_fields(rejected, report='report.alter3d_sales.report_payment_receipt_a4')
        self.assertIn('alter3d-void-watermark', raw_rej)
        self.assertEqual(rej_fields['montant-net'], '0,00 DA REJETÉ')
        self.assertEqual(rej_fields['montant-total-ht'], '0,00')
        self.assertEqual(rej_fields['montant-ttc'], '0,00')
        self.assertEqual(rej_fields['montant-acompte'], '0,00')
        self.assertTrue(rej_fields['ttc-en-lettres'].startswith('REJETÉ — zéro dinar algérien'))
        self.assertNotIn('Motif', rej_fields['observation-1'])
        self.assertEqual(rej_fields['taxes-nature'], 'REJETÉ — Aucun règlement encaissé sur ce reçu.')
        self.assertNotIn('Reste à payer', raw_rej)

        # The real report path (QWeb HTML, A6 and A4) carries the same stamp and zero.
        for report_name in ('alter3d_sales.report_payment_receipt_a6', 'alter3d_sales.report_payment_receipt_a4'):
            html = owner_env['ir.actions.report']._render_qweb_html(report_name, voided.ids)[0].decode('utf-8')
            self.assertIn('alter3d-void-watermark', html)
            self.assertIn('ANNULÉ', html)
            self.assertIn('0,00 DA', html)
            self.assertNotIn('1 500,00 DA</text>', html, 'the original amount no longer prints as a total')

    def test_high3_order_with_any_payment_row_cannot_be_deleted(self):
        draft_order = self._order(self.sales_a, [(self.print_item, 1, 5000.0)])
        pay = self._payment(self.sales_a, draft_order, 500.0)
        self._owner(pay).action_owner_void(reason='Erreur saisie guichet')
        with self.assertRaises(UserError):
            self._owner(draft_order).unlink()
        self.assertTrue(draft_order.exists())
        self.assertTrue(pay.exists())

        rejected_order = self._order(self.sales_a, [(self.print_item, 1, 5000.0)])
        rejected = self._payment(self.sales_a, rejected_order, 500.0)
        self._owner(rejected).action_owner_reject()
        with self.assertRaises(UserError):
            self._owner(rejected_order).unlink()
        self.assertTrue(rejected.exists())

    # ---- LOW-4 ---------------------------------------------------------------------------------
    def test_low4_candle_flag_not_name_decides_and_edits_cannot_bypass_it(self):
        self.assertTrue(self.company_b.alter3d_is_candle_company)
        self.assertFalse(self.company_a.alter3d_is_candle_company)
        with self.assertRaises(AccessError):
            self.company_b.with_user(self.sales_b).write({'alter3d_is_candle_company': False})
        self.company_b.with_user(self.env.ref('base.user_admin')).write({'alter3d_is_candle_company': True})

        candle_b = self.env['product.product'].sudo().with_company(self.company_b).create({
            'name': 'R2 Bougie Layl', 'type': 'consu', 'is_storable': True, 'company_id': self.company_b.id,
            'alter3d_catalog_type': 'candle', 'list_price': 1850.0, 'taxes_id': [Command.clear()],
        })
        layl_order = self._order(self.sales_b, [(candle_b, 1, 1850.0)], company=self.company_b)
        with self.assertRaises(UserError):
            layl_order.sudo().write({'company_id': self.company_a.id})
        layl_order.invalidate_recordset()
        self.assertEqual(layl_order.company_id, self.company_b)

        plain = self.env['product.product'].sudo().with_company(self.company_a).create({
            'name': 'R2 Article Atelier', 'type': 'service', 'company_id': self.company_a.id,
            'alter3d_catalog_type': 'print_service', 'list_price': 900.0, 'taxes_id': [Command.clear()],
        })
        a3d_order = self._order(self.sales_a, [(plain, 1, 900.0)], company=self.company_a)
        with self.assertRaises(ValidationError):
            plain.sudo().write({'alter3d_catalog_type': 'candle'})
        with self.assertRaises(ValidationError):
            plain.product_tmpl_id.sudo().write({'alter3d_catalog_type': 'candle'})
        with self.assertRaises(ValidationError):
            plain.sudo().write({'company_id': self.company_b.id})
        plain.invalidate_recordset()
        self.assertEqual(plain.alter3d_catalog_type, 'print_service')
        self.assertEqual(plain.company_id, self.company_a)
        self.assertTrue(a3d_order.exists())
