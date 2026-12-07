import re
from collections import Counter
from datetime import datetime, timedelta
from unittest.mock import patch

import odoo.http
from odoo import Command, api, fields
from odoo.exceptions import AccessError, ConcurrencyError, UserError, ValidationError
from odoo.tests.common import HttpCase, TransactionCase, tagged
from odoo.tools import mute_logger

from odoo.addons.alter3d_ecommerce.models.launch_campaign import (
    SANDBOX_PARAM,
    SLOT_DISTRIBUTION,
    add_one_calendar_month_algiers,
    format_algiers_datetime,
)


EXPECTED_COUNTS = {pct: count for pct, count in SLOT_DISTRIBUTION}


class LaunchTicketCommon:
    """Synthetic fixtures shared by the launch ticket model and HTTP tests."""

    @classmethod
    def _setup_launch_fixtures(cls, verification_mode='whatsapp_live'):
        env = cls.env
        cls.company_a = env.ref('alter3d_core.company_alter_3d_print_synthetic')
        cls.company_c = env['res.company'].create({'name': 'Launch Isolated Co (Synthetic)'})
        Users = env['res.users'].with_context(no_reset_password=True)
        groups = {
            'owner': env.ref('alter3d_security.group_alter3d_owner'),
            'manager': env.ref('alter3d_security.group_alter3d_manager'),
            'sales': env.ref('alter3d_security.group_alter3d_sales'),
            'operator': env.ref('alter3d_security.group_alter3d_printer_operator'),
        }

        def _user(key, group, company):
            return Users.create({
                'name': f'Launch {key}',
                'login': f'launch.{key}@synthetic.alter3d.local',
                'email': f'launch.{key}@synthetic.alter3d.local',
                'company_id': company.id,
                'company_ids': [Command.set([company.id])],
                'group_ids': [Command.set([groups[group].id])],
            })

        cls.owner_a = _user('owner.a', 'owner', cls.company_a)
        cls.manager_a = _user('manager.a', 'manager', cls.company_a)
        cls.sales_a = _user('sales.a', 'sales', cls.company_a)
        cls.operator_a = _user('operator.a', 'operator', cls.company_a)
        cls.manager_c = _user('manager.c', 'manager', cls.company_c)

        cls.storefront = env['alter3d.storefront'].sudo().create({
            'name': 'Launch Storefront (Synthetic)',
            'code': 'launch-synthetic',
            'company_id': cls.company_a.id,
            'brand_profile': 'alter_studio',
            'is_default': True,
            'countdown_target_at': datetime(2026, 12, 26, 19, 0, 0),
        })
        now = fields.Datetime.now()
        cls.campaign = env['alter3d.launch.campaign'].sudo().create({
            'name': 'Launch Synthetic',
            'company_id': cls.company_a.id,
            'storefront_id': cls.storefront.id,
            'start_at': now - timedelta(days=1),
            'end_at': now + timedelta(days=500),
            'verification_mode': verification_mode,
            'otp_channel_approved': True,
        })
        cls.campaign.action_activate()
        cls.product_tmpl = env['product.template'].with_company(cls.company_a.id).create({
            'name': 'Support Casque 3D (Launch)',
            'company_id': cls.company_a.id,
            'alter3d_catalog_type': 'print_service',
            'list_price': 2500.0,
            'alter3d_min_sale_price_dzd': 2000.0,
            'sale_ok': True,
        })
        cls.product = cls.product_tmpl.product_variant_id
        cls.product_low_floor = env['product.template'].with_company(cls.company_a.id).create({
            'name': 'Porte-clés 3D (Launch)',
            'company_id': cls.company_a.id,
            'alter3d_catalog_type': 'print_service',
            'list_price': 2500.0,
            'alter3d_min_sale_price_dzd': 1700.0,
            'sale_ok': True,
        }).product_variant_id

    @staticmethod
    def _form(n, **overrides):
        data = {
            'full_name': f'Client Lancement {n}',
            'phone': f'0550 {n:06d}',
            'email': f' Client.{n}@Example.DZ ',
            'street': '12 rue Didouche Mourad',
            'city': 'Alger Centre',
            'wilaya_code': '16',
            'company_name': '',
            'lang': 'fr',
            'accept_terms': '1',
            'marketing_opt_in': '',
            'idempotency_key': f'launch-key-{n:06d}-abcdef',
        }
        data.update(overrides)
        return data

    @staticmethod
    def _norm_phone(n):
        return f'0550{n:06d}'


@tagged('post_install', '-at_install')
class TestP20LaunchTicket(LaunchTicketCommon, TransactionCase):
    """Launch ticket campaign: stock, OTP, identities, coupon binding, release and isolation."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._setup_launch_fixtures()

    def setUp(self):
        super().setUp()
        self.sent_codes = {}
        Campaign = type(self.env['alter3d.launch.campaign'])
        self.original_dispatch = Campaign._dispatch_otp_whatsapp
        sent = self.sent_codes

        def _fake_dispatch(campaign_self, phone_normalized, code, lang):
            sent[phone_normalized] = code
            return True

        self.patch(Campaign, '_dispatch_otp_whatsapp', _fake_dispatch)

    def _as(self, user, company=None):
        co = company or user.company_id
        return api.Environment(self.env.cr, user.id, {'allowed_company_ids': [co.id]})

    def _register(self, n, campaign=None, ip=None, **overrides):
        campaign = campaign or self.campaign
        return campaign._public_register(self._form(n, **overrides), ip_address=ip or f'10.1.{n // 200}.{n % 200}')

    def _claim(self, n, campaign=None, **overrides):
        campaign = campaign or self.campaign
        reg = self._register(n, campaign=campaign, **overrides)
        self.assertEqual(reg['status'], 'otp_sent', reg)
        phone = self.env['res.partner']._normalize_dz_phone(overrides.get('phone') or self._form(n)['phone'])
        key = overrides.get('idempotency_key') or self._form(n)['idempotency_key']
        res = campaign._public_verify(reg['token'], self.sent_codes[phone], key)
        return reg, res

    def _preview_campaign(self, code):
        storefront = self.env['alter3d.storefront'].sudo().create({
            'name': f'Preview {code}',
            'code': code,
            'company_id': self.company_a.id,
        })
        now = fields.Datetime.now()
        campaign = self.env['alter3d.launch.campaign'].sudo().create({
            'name': f'Preview {code}',
            'company_id': self.company_a.id,
            'storefront_id': storefront.id,
            'start_at': now - timedelta(hours=1),
            'end_at': now + timedelta(days=30),
            'verification_mode': 'sandbox_preview',
        })
        campaign.action_activate()
        return campaign

    def _slot_stats(self, campaign):
        slots = self.env['alter3d.launch.stock.slot'].sudo().search([('campaign_id', '=', campaign.id)])
        return slots, slots.filtered('entry_id')

    # ------------------------------------------------------------------
    def test_01_batch_exact_distribution_and_crypto_shuffle(self):
        slots, claimed = self._slot_stats(self.campaign)
        self.assertEqual(len(slots), 100)
        self.assertFalse(claimed)
        self.assertEqual(Counter(slots.mapped('discount_pct')), Counter(EXPECTED_COUNTS))
        self.assertEqual(sorted(slots.mapped('slot_no')), list(range(1, 101)))
        ordered = slots.sorted('slot_no').mapped('discount_pct')
        self.assertNotEqual(ordered, sorted(ordered), 'stock must be shuffled, not sorted by percentage')
        # Draws are immutable and invisible to public/manual edits
        with self.assertRaises(AccessError):
            slots[0].with_user(self.owner_a).write({'discount_pct': 30})
        with self.assertRaises(AccessError):
            self._as(self.owner_a)['alter3d.launch.stock.slot'].create({
                'campaign_id': self.campaign.id, 'batch_number': 9, 'slot_no': 1, 'discount_pct': 30,
            })
        with self.assertRaises(AccessError):
            slots[0].sudo().unlink()
        # Additional batch is Owner-only and capped by the approved batch count
        with self.assertRaises(AccessError):
            self.campaign.with_user(self.manager_a).with_company(self.company_a).action_generate_next_batch()
        with self.assertRaises(UserError):
            self.campaign.with_user(self.owner_a).with_company(self.company_a).action_generate_next_batch()

    def test_02_hundred_claims_exact_distribution_then_closed(self):
        campaign = self._preview_campaign('preview-hundred')
        issued = []
        for n in range(1, 101):
            res = campaign._public_register(self._form(n), ip_address=f'10.2.{n}.1', allow_preview=True)
            self.assertEqual(res['status'], 'issued', res)
            issued.append(res['ticket'])
        self.assertEqual(Counter(t['percent'] for t in issued), Counter(EXPECTED_COUNTS))
        self.assertEqual(len({t['code'] for t in issued}), 100)
        slots, claimed = self._slot_stats(campaign)
        self.assertEqual(len(claimed), 100)
        self.assertEqual(campaign._public_state(), 'closed')
        res_101 = campaign._public_register(self._form(101), ip_address='10.2.101.1', allow_preview=True)
        self.assertEqual(res_101, {'status': 'closed'})
        self.assertEqual(len(self._slot_stats(campaign)[0]), 100, 'no automatic extra batch without owner approval')
        # Preview never works without the local flag (production safety)
        other = self._preview_campaign('preview-blocked')
        self.assertEqual(
            other._public_register(self._form(500), ip_address='10.3.0.1', allow_preview=False),
            {'status': 'channel_unavailable'},
        )
        self.assertFalse(other._sandbox_preview_allowed(True))
        self.env['ir.config_parameter'].sudo().set_param(SANDBOX_PARAM, '1')
        self.assertTrue(other._sandbox_preview_allowed(True))
        self.assertFalse(other._sandbox_preview_allowed(False))

    def test_03_otp_wrong_expired_locked_and_rate_limits(self):
        reg = self._register(11)
        self.assertEqual(reg['status'], 'otp_sent')
        self.assertNotIn(self.sent_codes['0550000011'], str(reg))
        self.assertEqual(reg['phone_masked'], '05•• •• •• 11')
        pending = self.campaign._find_pending(reg['token'])
        self.assertTrue(pending.otp_hmac)
        self.assertNotIn(self.sent_codes['0550000011'], pending.otp_hmac)
        good = self.sent_codes['0550000011']
        wrong = '000000' if good != '000000' else '111111'
        res = self.campaign._public_verify(reg['token'], wrong)
        self.assertEqual(res, {'status': 'wrong_code', 'attempts_left': 4})
        for _i in range(3):
            self.campaign._public_verify(reg['token'], wrong)
        self.assertEqual(self.campaign._public_verify(reg['token'], wrong), {'status': 'locked'})
        self.assertEqual(self.campaign._public_verify(reg['token'], good), {'status': 'locked'})
        self.assertFalse(self.env['alter3d.launch.entry'].sudo().search([('phone_normalized', '=', '0550000011')]))

        # Expired code
        reg2 = self._register(12)
        pend2 = self.campaign._find_pending(reg2['token'])
        pend2.write({'otp_expires_at': fields.Datetime.now() - timedelta(seconds=1)})
        self.assertEqual(self.campaign._public_verify(reg2['token'], self.sent_codes['0550000012']), {'status': 'expired'})

        # Resend cooldown and per-entry send cap (3)
        reg3 = self._register(13)
        pend3 = self.campaign._find_pending(reg3['token'])
        self.assertEqual(self.campaign._public_resend(reg3['token'])['status'], 'rate_limited')
        for _i in range(2):
            pend3.write({'otp_sent_at': fields.Datetime.now() - timedelta(seconds=61)})
            self.assertEqual(self.campaign._public_resend(reg3['token'])['status'], 'otp_sent')
        pend3.write({'otp_sent_at': fields.Datetime.now() - timedelta(seconds=61)})
        self.assertEqual(self.campaign._public_resend(reg3['token'])['status'], 'rate_limited')
        self.assertEqual(pend3.send_count, 3)

        # Per-number hourly cap across entries (5)
        phone_hits = [self._register(14, ip=f'10.9.0.{i}', idempotency_key=f'hourly-cap-{i:04d}-abcdefgh')['status'] for i in range(6)]
        self.assertEqual(phone_hits[:5], ['otp_sent'] * 5)
        self.assertEqual(phone_hits[5], 'rate_limited')

        # Per-network hourly cap
        self.campaign.write({'ip_rate_limit_per_hour': 2})
        self.assertEqual(self._register(15, ip='10.8.8.8')['status'], 'otp_sent')
        self.assertEqual(self._register(16, ip='10.8.8.8')['status'], 'otp_sent')
        self.assertEqual(self._register(17, ip='10.8.8.8'), {'status': 'rate_limited', 'retry_in': 3600})

        # Unapproved channel and unwired dispatch never issue unverified tickets
        with self.assertRaises(UserError):
            self.original_dispatch(self.campaign, '0550000099', '123456', 'fr')
        self.campaign.write({'otp_channel_approved': False})
        self.assertEqual(self._register(18), {'status': 'channel_unavailable'})

        # Form validation (allow-listed, normalized, error codes only)
        bad = self.campaign._public_register(
            self._form(19, phone='12345', email='not-an-email', wilaya_code='99', accept_terms='', full_name='', street='x' * 300),
            ip_address='10.7.0.1',
        )
        self.assertEqual(bad['status'], 'invalid')
        self.assertEqual(bad['errors']['phone'], 'phone_invalid')
        self.assertEqual(bad['errors']['email'], 'email_invalid')
        self.assertEqual(bad['errors']['wilaya_code'], 'wilaya_invalid')
        self.assertEqual(bad['errors']['accept_terms'], 'terms_required')
        self.assertEqual(bad['errors']['full_name'], 'required')
        self.assertEqual(bad['errors']['street'], 'too_long')

    def test_04_double_submit_replay_and_same_number_recovery(self):
        reg, res = self._claim(21, phone='+213 550 000 021')
        self.assertEqual(res['status'], 'issued')
        code = res['ticket']['code']
        self.assertIn(res['ticket']['percent'], EXPECTED_COUNTS)
        key = self._form(21)['idempotency_key']
        # Replay of the same verify, ticket re-fetch and double submit return the same ticket
        self.assertEqual(self.campaign._public_verify(reg['token'], '000000', key)['ticket']['code'], code)
        self.assertEqual(self.campaign._public_ticket(reg['token'], key)['ticket']['code'], code)
        self.assertEqual(self.campaign._public_ticket(reg['token'], 'other-key-123456789'), {'status': 'unknown'})
        _reg2, res2 = self._claim(21, phone='0550000021')
        self.assertEqual(res2['ticket']['code'], code)
        # Same verified number from a new browser recovers the same ticket
        _reg3, res3 = self._claim(21, phone='00213550000021', idempotency_key='new-browser-key-0021-xyz')
        self.assertEqual(res3['ticket']['code'], code)
        entries = self.env['alter3d.launch.entry'].sudo().search([('campaign_id', '=', self.campaign.id)])
        self.assertEqual(len(entries), 1)
        self.assertEqual(len(self._slot_stats(self.campaign)[1]), 1)
        self.assertEqual(self.env['alter3d.promo.coupon'].sudo().search_count([('launch_entry_id', '=', entries.id)]), 1)
        # PII leaves the pending store once the ticket is issued
        pending = self.campaign._find_pending(reg['token'])
        self.assertEqual(pending.state, 'claimed')
        self.assertFalse(pending.full_name or pending.street or pending.email_normalized)

    def test_05_duplicate_email_other_phone_neutral_and_unverified_never_recovers(self):
        _reg, res = self._claim(31)
        code = res['ticket']['code']
        reg_b = self._register(32, email='client.31@example.dz')
        self.assertEqual(self.campaign._public_ticket(reg_b['token'], self._form(32)['idempotency_key']), {'status': 'unknown'})
        res_b = self.campaign._public_verify(reg_b['token'], self.sent_codes['0550000032'], self._form(32)['idempotency_key'])
        self.assertEqual(res_b, {'status': 'support'})
        self.assertNotIn(code, str(res_b))
        self.assertEqual(self.env['alter3d.launch.entry'].sudo().search_count([('campaign_id', '=', self.campaign.id)]), 1)
        # Same browser key reused for another number never returns the first ticket
        reg_c = self._register(33, idempotency_key=self._form(31)['idempotency_key'])
        res_c = self.campaign._public_verify(reg_c['token'], self.sent_codes['0550000033'])
        self.assertEqual(res_c, {'status': 'support'})

    def test_06_identity_conflict_hold_operator_resolution_and_reject(self):
        Partner = self.env['res.partner'].sudo().with_company(self.company_a)
        p_phone = Partner.create({
            'name': 'Existing Phone Client', 'company_id': self.company_a.id,
            'phone': '+213 550 000 041', 'email': 'phone.owner@example.dz',
        })
        p_email = Partner.create({
            'name': 'Existing Email Client', 'company_id': self.company_a.id, 'email': 'shared.inbox@example.dz',
        })
        partners_before = Partner.search_count([('company_id', '=', self.company_a.id)])
        reg, res = self._claim(41, email='Shared.Inbox@example.dz')
        self.assertEqual(res, {'status': 'review'})
        entry = self.env['alter3d.launch.entry'].sudo().search([('phone_normalized', '=', '0550000041')])
        self.assertTrue(entry.identity_conflict_hold)
        self.assertEqual(entry.conflict_reason, 'phone_email_mismatch')
        self.assertFalse(entry.partner_id)
        self.assertFalse(entry.coupon_id)
        self.assertTrue(entry.slot_id)
        self.assertEqual(set(entry.conflict_partner_ids.ids), {p_phone.id, p_email.id})
        self.assertEqual(Partner.search_count([('company_id', '=', self.company_a.id)]), partners_before, 'no auto-merge or creation')
        self.assertEqual(p_phone.email, 'phone.owner@example.dz')
        self.assertEqual(self.campaign._public_ticket(reg['token'], self._form(41)['idempotency_key']), {'status': 'review'})

        # Sales cannot resolve; manager links the confirmed client and the ticket is issued to them
        with self.assertRaises(AccessError):
            self._as(self.sales_a)['alter3d.launch.entry'].browse(entry.id).action_resolve_link_client()
        mgr_entry = self._as(self.manager_a)['alter3d.launch.entry'].browse(entry.id)
        with self.assertRaises(UserError):
            mgr_entry.action_resolve_link_client()
        mgr_entry.write({'resolution_partner_id': p_phone.id})
        with self.assertRaises(AccessError):
            mgr_entry.write({'discount_pct': 30})
        mgr_entry.action_resolve_link_client()
        self.assertFalse(entry.identity_conflict_hold)
        self.assertEqual(entry.partner_id, p_phone)
        self.assertEqual(entry.coupon_id.eligible_partner_id, p_phone)
        self.assertEqual(entry.coupon_id.discount_value, float(entry.slot_id.discount_pct))
        res_after = self.campaign._public_ticket(reg['token'], self._form(41)['idempotency_key'])
        self.assertEqual(res_after['ticket']['code'], entry.coupon_id.code)
        self.assertFalse(self.campaign._find_pending(reg['token']).full_name)

        # Shared/family phone tag also stops auto-matching; rejection returns the slot to stock
        Partner.create({
            'name': 'Family Phone Client', 'company_id': self.company_a.id,
            'phone': '0550000042', 'alter3d_phone_dup_tag': 'shared_phone',
        })
        _reg2, res2 = self._claim(42)
        self.assertEqual(res2, {'status': 'review'})
        held = self.env['alter3d.launch.entry'].sudo().search([('phone_normalized', '=', '0550000042')])
        self.assertEqual(held.conflict_reason, 'shared_phone')
        slot = held.slot_id
        self._as(self.manager_a)['alter3d.launch.entry'].browse(held.id).action_reject_entry()
        self.assertTrue(held.rejected)
        self.assertFalse(slot.entry_id)
        self.assertEqual(held._public_result(), {'status': 'support'})

    def test_07_first_source_new_vs_existing_customer(self):
        _reg, res = self._claim(51, company_name='Atelier Inconnu SARL', lang='en')
        self.assertEqual(res['status'], 'issued')
        entry = self.env['alter3d.launch.entry'].sudo().search([('phone_normalized', '=', '0550000051')])
        partner = entry.partner_id
        self.assertTrue(entry.partner_created)
        self.assertEqual(partner.alter3d_first_source, 'website')
        self.assertEqual(partner.alter3d_partner_role, 'customer')
        self.assertEqual(partner.company_id, self.company_a)
        self.assertEqual(partner.alter3d_phone_normalized, '0550000051')
        self.assertEqual(partner.email, 'client.51@example.dz')
        self.assertTrue(partner.ref.startswith('CUST-'))
        self.assertEqual(entry.lang, 'en')
        self.assertEqual(entry.company_name_raw, 'Atelier Inconnu SARL')
        self.assertFalse(entry.organization_partner_id, 'unconfirmed company names stay on the entry for review')

        existing = self.env['res.partner'].sudo().with_company(self.company_a).create({
            'name': 'Client Instagram Existant', 'company_id': self.company_a.id,
            'phone': '0550 000 052', 'alter3d_first_source': 'instagram',
        })
        org = self.env['res.partner'].sudo().with_company(self.company_a).create({
            'name': 'Studio Confirmé SARL', 'company_id': self.company_a.id, 'is_company': True,
        })
        _reg2, res2 = self._claim(52, company_name='studio confirmé sarl')
        self.assertEqual(res2['status'], 'issued')
        entry2 = self.env['alter3d.launch.entry'].sudo().search([('phone_normalized', '=', '0550000052')])
        self.assertEqual(entry2.partner_id, existing)
        self.assertFalse(entry2.partner_created)
        self.assertEqual(existing.alter3d_first_source, 'instagram')
        self.assertEqual(entry2.organization_partner_id, org)

    def test_08_month_end_expiry_algiers(self):
        # 31 Jan 18:30 Algiers (17:30 UTC) -> 28 Feb 18:30 Algiers in a non-leap year
        self.assertEqual(add_one_calendar_month_algiers(datetime(2027, 1, 31, 17, 30)), datetime(2027, 2, 28, 17, 30))
        self.assertEqual(add_one_calendar_month_algiers(datetime(2028, 1, 31, 17, 30)), datetime(2028, 2, 29, 17, 30))
        self.assertEqual(add_one_calendar_month_algiers(datetime(2026, 12, 31, 23, 15)), datetime(2027, 1, 31, 23, 15))
        self.assertEqual(add_one_calendar_month_algiers(datetime(2027, 3, 31, 9, 0)), datetime(2027, 4, 30, 9, 0))
        # Local midnight crossing: 31 Jan 23:30 UTC is 1 Feb 00:30 in Algiers -> 1 Mar 00:30 Algiers
        self.assertEqual(add_one_calendar_month_algiers(datetime(2027, 1, 31, 23, 30)), datetime(2027, 2, 28, 23, 30))
        self.assertEqual(format_algiers_datetime(datetime(2027, 2, 28, 17, 30), 'fr'), "28 février 2027 à 18:30 (heure d'Alger)")
        self.assertEqual(format_algiers_datetime(datetime(2027, 2, 28, 17, 30), 'en'), '28 February 2027, 18:30 (Algiers time)')

        _reg, res = self._claim(61)
        coupon = self.env['alter3d.launch.entry'].sudo().search([('phone_normalized', '=', '0550000061')]).coupon_id
        self.assertEqual(coupon.date_end, add_one_calendar_month_algiers(coupon.date_start))
        self.assertEqual(res['ticket']['expires_at_iso'], coupon.date_end.strftime('%Y-%m-%dT%H:%M:%SZ'))
        self.assertEqual(coupon.max_uses, 1)
        self.assertEqual(coupon.discount_type, 'percentage')
        self.assertEqual(coupon.storefront_id, self.storefront)
        # Server clock decides expiry
        with self.assertRaises(ValidationError):
            coupon._evaluate_for_subtotal(10000.0, partner_id=coupon.eligible_partner_id.id, check_date=coupon.date_end + timedelta(seconds=1))
        coupon._evaluate_for_subtotal(10000.0, partner_id=coupon.eligible_partner_id.id, check_date=coupon.date_end)

    def _bound_coupon(self, partner, pct=30.0, code='BOUND30'):
        return self._as(self.owner_a)['alter3d.promo.coupon'].with_company(self.company_a.id).create({
            'name': 'Bound coupon',
            'code': code,
            'company_id': self.company_a.id,
            'discount_type': 'percentage',
            'discount_value': pct,
            'max_uses': 1,
            'eligible_partner_id': partner.id,
        })

    def _customer(self, name, phone):
        return self.env['res.partner'].sudo().with_company(self.company_a).create({
            'name': name, 'company_id': self.company_a.id, 'phone': phone,
        })

    def _order(self, partner, product=None, price=2500.0):
        return self._as(self.sales_a)['sale.order'].with_company(self.company_a.id).create({
            'company_id': self.company_a.id,
            'partner_id': partner.id,
            'order_line': [Command.create({
                'product_id': (product or self.product_low_floor).id,
                'product_uom_qty': 1.0,
                'price_unit': price,
            })],
        })

    def test_09_wrong_customer_at_preview_and_redemption(self):
        right = self._customer('Bon Client', '0550000071')
        wrong = self._customer('Autre Client', '0550000072')
        coupon = self._bound_coupon(right, code='BOUNDW30')
        with self.assertRaises(ValidationError):
            coupon._evaluate_for_subtotal(5000.0, partner_id=wrong.id)
        with self.assertRaises(ValidationError):
            coupon._evaluate_for_subtotal(5000.0)
        preview = coupon._evaluate_for_subtotal(5000.0, partner_id=right.id)
        self.assertEqual(preview['promo_discount_dzd'], 1500.0)
        self.assertEqual(coupon.usage_count, 0, 'preview leaves the coupon available')
        self.assertEqual(coupon.redemption_state, 'available')
        sales_coupon = self._as(self.sales_a)['alter3d.promo.coupon'].browse(coupon.id)
        with self.assertRaises(ValidationError):
            sales_coupon.action_apply_to_sale_order(self._order(wrong))
        self.assertEqual(coupon.usage_count, 0)
        # COD checkout preview enforces the same customer binding
        wilaya = self.env.ref('alter3d_shipping.dz_wilaya_16')
        sf_env = self._as(self.sales_a)['alter3d.storefront'].browse(self.storefront.id)
        with self.assertRaises(ValidationError):
            sf_env.compute_cod_checkout_preview(wilaya.id, 'home', [{'product_id': self.product_low_floor.id, 'qty': 1}], coupon_code='BOUNDW30', partner_id=wrong.id)
        ok = sf_env.compute_cod_checkout_preview(wilaya.id, 'home', [{'product_id': self.product_low_floor.id, 'qty': 1}], coupon_code='BOUNDW30', partner_id=right.id)
        self.assertEqual(ok['promo_discount_dzd'], 750.0)
        self.assertEqual(coupon.usage_count, 0)

    def test_10_one_use_draft_cancel_release_and_confirm_consumes(self):
        client = self._customer('Client Usage Unique', '0550000081')
        coupon = self._bound_coupon(client, code='ONEUSE30')
        sales_coupon = self._as(self.sales_a)['alter3d.promo.coupon'].browse(coupon.id)
        order_1 = self._order(client)
        order_2 = self._order(client)
        sales_coupon.action_apply_to_sale_order(order_1)
        self.assertEqual(coupon.usage_count, 1)
        self.assertEqual(coupon.redemption_state, 'reserved')
        self.assertAlmostEqual(order_1.order_line.discount, 30.0, places=2)
        with self.assertRaises(ValidationError):
            sales_coupon.action_apply_to_sale_order(order_2)
        # Tampering with protected promo fields over RPC is refused
        with self.assertRaises(AccessError):
            order_2.write({'alter3d_promo_coupon_id': coupon.id})
        # Cancelling the draft releases the use and restores pre-coupon pricing
        order_1.write({'alter3d_cancel_reason': 'mistake'})
        order_1._action_cancel()
        self.assertEqual(order_1.state, 'cancel')
        self.assertEqual(coupon.usage_count, 0)
        self.assertFalse(order_1.alter3d_promo_coupon_id)
        self.assertAlmostEqual(order_1.order_line.discount, 0.0, places=2)
        self.assertEqual(coupon.redemption_state, 'available')
        # Second order can now use it; deleting a draft also releases
        sales_coupon.action_apply_to_sale_order(order_2)
        self.assertEqual(coupon.usage_count, 1)
        order_2.sudo().unlink()
        self.assertEqual(coupon.usage_count, 0)
        # Confirmed order consumes the single use permanently
        order_3 = self._order(client)
        sales_coupon.action_apply_to_sale_order(order_3)
        order_3.with_user(self.owner_a).with_company(self.company_a).action_confirm()
        self.assertEqual(order_3.state, 'sale')
        self.assertTrue(coupon.redeemed_at)
        self.assertEqual(coupon.redemption_state, 'redeemed')
        with self.assertRaises(ValidationError):
            sales_coupon.action_apply_to_sale_order(self._order(client))

    def test_11_price_floor_up_to_30pct(self):
        client = self._customer('Client Plancher', '0550000091')
        coupon = self._bound_coupon(client, code='FLOOR30')
        sales_coupon = self._as(self.sales_a)['alter3d.promo.coupon'].browse(coupon.id)
        # 2500 - 30% = 1750 < 2000 floor -> refused, nothing consumed
        with self.assertRaises(ValidationError):
            sales_coupon.action_apply_to_sale_order(self._order(client, product=self.product))
        self.assertEqual(coupon.usage_count, 0)
        # 1750 >= 1700 floor -> allowed, taxes recomputed by the native engine
        order_ok = self._order(client, product=self.product_low_floor)
        sales_coupon.action_apply_to_sale_order(order_ok)
        self.assertAlmostEqual(order_ok.amount_untaxed, 1750.0, places=2)
        for pct, code in ((5.0, 'FLOOR05'), (10.0, 'FLOOR10'), (20.0, 'FLOOR20')):
            other = self._customer(f'Client {code}', f'05500001{int(pct):02d}')
            c = self._bound_coupon(other, pct=pct, code=code)
            order = self._order(other, product=self.product)
            self._as(self.sales_a)['alter3d.promo.coupon'].browse(c.id).action_apply_to_sale_order(order)
            self.assertAlmostEqual(order.amount_untaxed, 2500.0 * (1 - pct / 100.0), places=2)

    def test_12_cross_company_isolation_and_field_groups(self):
        _reg, res = self._claim(121)
        entry = self.env['alter3d.launch.entry'].sudo().search([('phone_normalized', '=', '0550000121')])
        partner = entry.partner_id
        env_c = self._as(self.manager_c)
        for model, rec_id in (
            ('alter3d.launch.campaign', self.campaign.id),
            ('alter3d.launch.entry', entry.id),
            ('alter3d.promo.coupon', entry.coupon_id.id),
        ):
            self.assertFalse(env_c[model].search([('id', '=', rec_id)]))
            with self.assertRaises(AccessError):
                env_c[model].browse(rec_id).read(['id'])
        self.assertFalse(env_c['alter3d.launch.stock.slot'].search([('campaign_id', '=', self.campaign.id)]))
        # Cross-company redemption refused
        with self.assertRaises(AccessError):
            env_c['alter3d.promo.coupon'].browse(entry.coupon_id.id).action_apply_to_sale_order(self._order(partner))
        # Ticket de lancement fields: Owner/Manager/Sales only
        sales_partner = self._as(self.sales_a)['res.partner'].browse(partner.id)
        self.assertEqual(sales_partner.alter3d_launch_ticket_code, res['ticket']['code'])
        self.assertEqual(sales_partner.alter3d_launch_ticket_percent, res['ticket']['percent'])
        self.assertEqual(sales_partner.alter3d_launch_ticket_status, 'available')
        self.assertIn("heure d'Alger", sales_partner.alter3d_launch_ticket_expiry_label)
        summary = self._as(self.sales_a)['res.partner'].alter3d_get_launch_ticket_summary(partner.id)
        self.assertEqual(summary['code'], res['ticket']['code'])
        with self.assertRaises(AccessError):
            self._as(self.sales_a)['alter3d.launch.entry'].search([])
        op_partner = self._as(self.operator_a)['res.partner'].browse(partner.id)
        with self.assertRaises(AccessError):
            op_partner.read(['alter3d_launch_ticket_code'])
        form = self._as(self.sales_a)['res.partner'].get_views([(False, 'form')])['views']['form']['arch']
        self.assertIn('alter3d_launch_ticket_code', form)
        op_form = self._as(self.operator_a)['res.partner'].get_views([(False, 'form')])['views']['form']['arch']
        self.assertNotIn('alter3d_launch_ticket_code', op_form)

    def test_13_launch_coupon_terms_locked_and_service_guards(self):
        _reg, _res = self._claim(131)
        entry = self.env['alter3d.launch.entry'].sudo().search([('phone_normalized', '=', '0550000131')])
        owner_coupon = self._as(self.owner_a)['alter3d.promo.coupon'].browse(entry.coupon_id.id)
        for vals in ({'discount_value': 50.0}, {'max_uses': 5}, {'date_end': fields.Datetime.now() + timedelta(days=90)}, {'eligible_partner_id': False}):
            with self.assertRaises(AccessError):
                owner_coupon.write(vals)
        owner_coupon.write({'active': False})
        self.assertEqual(owner_coupon.redemption_state, 'inactive')
        with self.assertRaises(AccessError):
            self._as(self.owner_a)['alter3d.promo.coupon'].create({
                'name': 'Forged', 'code': 'FORGED1', 'company_id': self.company_a.id, 'launch_entry_id': entry.id,
            })
        with self.assertRaises(AccessError):
            self._as(self.owner_a)['alter3d.launch.entry'].create({'campaign_id': self.campaign.id})
        with self.assertRaises(AccessError):
            entry.with_user(self.owner_a).unlink()
        with self.assertRaises(AccessError):
            self.campaign.with_user(self.owner_a).with_company(self.company_a).write({'state': 'closed'})
        public_env = self.env(user=self.env.ref('base.public_user'))
        with self.assertRaises(AccessError):
            public_env['alter3d.launch.entry'].search([])
        with self.assertRaises(AccessError):
            public_env['alter3d.launch.stock.slot'].search([])

    def test_14_concurrent_claim_collision_retries_without_double_spend(self):
        _reg, res = self._claim(141)
        self.assertEqual(res['status'], 'issued')
        claimed_before = len(self._slot_stats(self.campaign)[1])
        coupons_before = self.env['alter3d.promo.coupon'].sudo().search_count([])
        # Second browser verified the same number while the first claim was still uncommitted:
        # its snapshot did not see the first entry, so the unique constraint must stop the insert.
        reg2 = self._register(141, idempotency_key='race-browser-0141-abcdef')
        pending2 = self.campaign._find_pending(reg2['token'])
        pending2.write({'state': 'verified', 'verified_at': fields.Datetime.now(), 'verification_channel': 'whatsapp_otp'})
        Entry = type(self.env['alter3d.launch.entry'])
        original_search = Entry.search

        def _stale_search(entry_self, domain, *args, **kwargs):
            if any(isinstance(t, (list, tuple)) and t[0] in ('idempotency_key', 'phone_normalized', 'email_normalized', 'partner_id') for t in domain):
                return entry_self.browse()
            return original_search(entry_self, domain, *args, **kwargs)

        Entry_search_count = Entry.search_count
        self.patch(Entry, 'search', _stale_search)
        self.patch(Entry, 'search_count', lambda s, domain, *a, **k: 0 if any(isinstance(t, (list, tuple)) and t[0] in ('email_normalized', 'partner_id') for t in domain) else Entry_search_count(s, domain, *a, **k))
        with mute_logger('odoo.sql_db'), self.assertRaises(ConcurrencyError):
            pending2._claim()
        self.assertEqual(len(self._slot_stats(self.campaign)[1]), claimed_before, 'slot reservation rolled back')
        self.assertEqual(self.env['alter3d.promo.coupon'].sudo().search_count([]), coupons_before)

    def test_15_pending_retention_purge(self):
        reg = self._register(151)
        pending = self.campaign._find_pending(reg['token'])
        Partner = self.env['res.partner'].sudo().with_company(self.company_a)
        Partner.create({'name': 'Hold A', 'company_id': self.company_a.id, 'phone': '0550000152'})
        Partner.create({'name': 'Hold B', 'company_id': self.company_a.id, 'email': 'client.152@example.dz'})
        reg_hold, res_hold = self._claim(152)
        self.assertEqual(res_hold, {'status': 'review'})
        hold_pending = self.campaign._find_pending(reg_hold['token'])
        self.env.flush_all()
        self.env.cr.execute(
            "UPDATE alter3d_launch_pending SET create_date = now() - interval '8 days' WHERE id IN %s",
            (tuple([pending.id, hold_pending.id]),),
        )
        self.env.invalidate_all()
        self.env['alter3d.launch.campaign']._cron_purge_launch_pending()
        self.assertFalse(pending.exists())
        self.assertTrue(hold_pending.exists(), 'held entries keep their details until an operator resolves them')
        self.assertTrue(self.env.ref('alter3d_ecommerce.ir_cron_alter3d_launch_pending_purge').active)

    def test_16_countdown_target_never_fabricated(self):
        sf = self.storefront
        self.assertEqual(self.env['alter3d.storefront']._get_public_countdown_target_iso(sf), '2026-12-26T19:00:00Z')
        self.assertEqual(sf._get_public_live_url(), 'https://alter3dprint.com')
        sf.sudo().write({'countdown_target_at': False})
        self.assertEqual(self.env['alter3d.storefront']._get_public_countdown_target_iso(sf), '')
        self.assertEqual(self.env['alter3d.storefront']._get_public_countdown_target_iso(sf), '')
        self.assertEqual(self.campaign._public_state(), 'open')
        self.campaign.action_pause()
        self.assertEqual(self.campaign._public_state(), 'scheduled')
        self.assertEqual(self._register(161), {'status': 'not_open'})
        self.campaign.action_close()
        self.assertEqual(self._register(162), {'status': 'closed'})

    def test_17_sec_m1_order_partner_lock_remove_and_confirm_revalidation(self):
        """SEC-M1: partner/company change blocked while coupon reserved; action_remove_promo_coupon & action_confirm revalidation."""
        owner_env = self._as(self.owner_a)
        sales_env = self._as(self.sales_a)
        client_a = self._customer('Client M1 A', '0550000171')
        contact_a = self.env['res.partner'].sudo().with_company(self.company_a).create({
            'name': 'Contact M1 A',
            'parent_id': client_a.id,
            'company_id': self.company_a.id,
            'alter3d_partner_role': 'contact',
            'phone': '0550000172',
        })
        client_b = self._customer('Client M1 B', '0550000173')
        now = fields.Datetime.now()
        coupon = owner_env['alter3d.promo.coupon'].with_company(self.company_a.id).create({
            'name': 'M1 Bound 20%',
            'code': 'M1BOUND20',
            'company_id': self.company_a.id,
            'discount_type': 'percentage',
            'discount_value': 20.0,
            'min_order_dzd': 4000.0,
            'max_uses': 1,
            'date_start': now - timedelta(hours=1),
            'date_end': now + timedelta(days=2),
            'eligible_partner_id': client_a.id,
        })
        sales_coupon = sales_env['alter3d.promo.coupon'].browse(coupon.id)
        order = sales_env['sale.order'].with_company(self.company_a.id).create({
            'company_id': self.company_a.id,
            'partner_id': client_a.id,
            'order_line': [Command.create({
                'product_id': self.product_low_floor.id,
                'product_uom_qty': 2.0,
                'price_unit': 2500.0,
            })],
        })
        sales_coupon.action_apply_to_sale_order(order)
        self.assertEqual(coupon.usage_count, 1)
        self.assertAlmostEqual(order.alter3d_promo_discount_dzd, 1000.0, places=2)

        # Changing to another commercial partner or company raises ValidationError
        with self.assertRaises(ValidationError):
            order.write({'partner_id': client_b.id})
        with self.assertRaises(ValidationError):
            order.write({'company_id': self.company_c.id})
        # Switching to a contact of the same commercial partner stays allowed
        order.write({'partner_id': contact_a.id})
        self.assertEqual(order.partner_id, contact_a)

        # action_remove_promo_coupon restores pricing and releases usage_count so partner can be changed
        order.action_remove_promo_coupon()
        self.assertFalse(order.alter3d_promo_coupon_id)
        self.assertEqual(coupon.usage_count, 0)
        self.assertAlmostEqual(order.order_line.discount, 0.0, places=2)
        order.write({'partner_id': client_b.id})
        order.write({'partner_id': client_a.id})

        # Re-apply coupon, then test confirm-time checks
        sales_coupon.action_apply_to_sale_order(order)
        # 1. Partner tampered via SQL -> confirm refuses
        self.env.cr.execute('UPDATE sale_order SET partner_id = %s WHERE id = %s', (client_b.id, order.id))
        order.invalidate_recordset(['partner_id'])
        with self.assertRaises(ValidationError):
            order.action_confirm()
        self.env.cr.execute('UPDATE sale_order SET partner_id = %s WHERE id = %s', (client_a.id, order.id))
        order.invalidate_recordset(['partner_id'])

        # 2. Coupon expired -> confirm refuses
        coupon.sudo().write({'date_end': now - timedelta(minutes=1)})
        with self.assertRaises(ValidationError):
            order.action_confirm()
        coupon.sudo().write({'date_end': now + timedelta(days=2)})

        # 3. Coupon deactivated -> confirm refuses
        coupon.sudo().write({'active': False})
        with self.assertRaises(ValidationError):
            order.action_confirm()
        coupon.sudo().write({'active': True})

        # 4. Line qty reduced below min_order_dzd (2500 < 4000) -> confirm refuses
        order.order_line.write({'product_uom_qty': 1.0})
        with self.assertRaises(ValidationError):
            order.action_confirm()

        # 5. Product floor raised above discounted net price (2000 > 1900) -> confirm refuses
        order.order_line.write({'product_uom_qty': 2.0})
        self.product_low_floor.product_tmpl_id.sudo().write({'alter3d_min_sale_price_dzd': 2100.0})
        with self.assertRaises(ValidationError):
            order.action_confirm()
        self.product_low_floor.product_tmpl_id.sudo().write({'alter3d_min_sale_price_dzd': 1700.0})

        # 6. Line qty raised (3 * 2500 = 7500 -> 20% = 1500 DA) -> confirm refreshes alter3d_promo_discount_dzd and redeems
        order.order_line.write({'product_uom_qty': 3.0})
        owner_env['sale.order'].browse(order.id).action_confirm()
        self.assertEqual(order.state, 'sale')
        self.assertAlmostEqual(order.alter3d_promo_discount_dzd, 1500.0, places=2)
        self.assertTrue(coupon.redeemed_at)

    def test_18_sec_m2_random_slot_allocation_and_sealed_unclaimed_discount(self):
        """SEC-M2: claim-time random draw keeps 20/35/30/15 without sequential leak, and unclaimed discount_pct is sealed."""
        campaign = self._preview_campaign('preview-m2')
        Slot = self.env['alter3d.launch.stock.slot']
        owner_slots = self._as(self.owner_a)['alter3d.launch.stock.slot']
        mgr_slots = self._as(self.manager_a)['alter3d.launch.stock.slot']
        unclaimed = Slot.sudo().search([('campaign_id', '=', campaign.id), ('entry_id', '=', False)], limit=1)
        self.assertTrue(unclaimed)

        # Unclaimed slot discount_pct is sealed across read, _read_format, export_data, _search, and grouping
        for user_slots in (owner_slots, mgr_slots):
            rec = user_slots.browse(unclaimed.id)
            with self.assertRaises(AccessError):
                rec.read(['discount_pct'])
            with self.assertRaises(AccessError):
                rec._read_format(['discount_pct'])
            with self.assertRaises(AccessError):
                rec.export_data(['discount_pct'])
            with self.assertRaises(AccessError):
                user_slots.search([('campaign_id', '=', campaign.id), ('discount_pct', '=', 30)])
            with self.assertRaises(AccessError):
                user_slots.search([('campaign_id', '=', campaign.id)], order='discount_pct desc')
            with self.assertRaises(AccessError):
                user_slots.formatted_read_group(
                    [('campaign_id', '=', campaign.id)],
                    groupby=['discount_pct'],
                    aggregates=['__count'],
                )
            with self.assertRaises(AccessError):
                user_slots.formatted_read_grouping_sets(
                    [('campaign_id', '=', campaign.id)],
                    grouping_sets=[('batch_number',)],
                    aggregates=['discount_pct:sum'],
                )
            # Non-discount metadata remains readable without leaking discount_pct
            meta = rec.read(['batch_number', 'slot_no'])[0]
            self.assertEqual(meta['batch_number'], 1)
            all_fields_safe = rec.read()[0]
            self.assertNotIn('discount_pct', all_fields_safe)

        # Claim all 100 slots and verify random non-sequential claim order + exact 20/35/30/15 distribution
        issued = []
        claimed_slot_nos = []
        for n in range(1, 101):
            res = campaign._public_register(self._form(700 + n), ip_address=f'10.22.{n}.1', allow_preview=True)
            self.assertEqual(res['status'], 'issued', res)
            issued.append(res['ticket']['percent'])
            entry = self.env['alter3d.launch.entry'].sudo().search([
                ('campaign_id', '=', campaign.id),
                ('phone_normalized', '=', self._norm_phone(700 + n)),
            ], limit=1)
            claimed_slot_nos.append(entry.slot_id.slot_no)
        self.assertEqual(EXPECTED_COUNTS, {5: 20, 10: 35, 20: 30, 30: 15})
        self.assertEqual(Counter(issued), Counter(EXPECTED_COUNTS))
        self.assertNotEqual(claimed_slot_nos, list(range(1, 101)), 'claim order must not follow sequential slot_no')
        self.assertEqual(campaign.terms_version, '2026-11-29-approved')
        self.assertNotIn('brouillon', (campaign.terms_fr or '').lower())
        self.assertNotIn('draft', (campaign.terms_en or '').lower())
        sf_default = self.env['alter3d.storefront']._default_countdown_target_at()
        expected_month = add_one_calendar_month_algiers(fields.Datetime.now())
        self.assertLess(abs((expected_month - sf_default).total_seconds()), 120)

        # Claimed slots can have discount_pct read by Owner/Manager
        claimed_rec = owner_slots.browse(unclaimed.id)
        self.assertTrue(claimed_rec.sudo().entry_id)
        self.assertIn(claimed_rec.read(['discount_pct'])[0]['discount_pct'], EXPECTED_COUNTS)

    def test_25_post_migrate_upgrades_draft_terms_and_untouched_slot_distribution(self):
        """Low #9: upgrade migration promotes 2026-11-28-draft campaigns and refreshes untouched slot batches."""
        import importlib.util
        import os

        mig_path = os.path.join(
            os.path.dirname(os.path.dirname(__file__)),
            'migrations',
            '19.0.1.0.1',
            'post-migrate.py',
        )
        spec = importlib.util.spec_from_file_location('alter3d_ecom_post_migrate_19_0_1_0_1', mig_path)
        mig_mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mig_mod)

        sf = self.env['alter3d.storefront'].sudo().create({
            'name': 'Upgrade Storefront (Synthetic)',
            'code': 'upgrade-sf-1901',
            'company_id': self.company_a.id,
        })
        now = fields.Datetime.now()
        camp = self.env['alter3d.launch.campaign'].sudo().create({
            'name': 'Legacy Draft Campaign',
            'company_id': self.company_a.id,
            'storefront_id': sf.id,
            'start_at': now - timedelta(hours=1),
            'end_at': now + timedelta(days=30),
            'verification_mode': 'sandbox_preview',
            'terms_version': '2026-11-28-draft',
            'terms_fr': f'Texte test. {mig_mod._OLD_DRAFT_TAIL_FR}',
            'terms_en': f'Test text. {mig_mod._OLD_DRAFT_TAIL_EN}',
        })
        camp.action_activate()
        # Simulate pre-upgrade 40/25/20/15 slot distribution on untouched batch 1
        old_dist = ((5, 40), (10, 25), (20, 20), (30, 15))
        old_pool = [pct for pct, cnt in old_dist for _i in range(cnt)]
        self.env.cr.execute(
            'DELETE FROM alter3d_launch_stock_slot WHERE campaign_id = %s',
            (camp.id,),
        )
        for idx, pct in enumerate(old_pool, start=1):
            self.env.cr.execute(
                """
                INSERT INTO alter3d_launch_stock_slot
                    (campaign_id, company_id, batch_number, slot_no, discount_pct, create_date, write_date)
                VALUES (%s, %s, 1, %s, %s, NOW(), NOW())
                """,
                (camp.id, self.company_a.id, idx, pct),
            )
        camp.flush_recordset()
        upgraded = mig_mod._migrate_draft_launch_campaigns(self.env.cr)
        self.assertGreaterEqual(upgraded, 1)
        camp.invalidate_recordset()
        self.assertEqual(camp.terms_version, '2026-11-29-approved')
        self.assertNotIn('brouillon', camp.terms_fr.lower())
        self.assertNotIn('draft', camp.terms_en.lower())
        slots = self.env['alter3d.launch.stock.slot'].sudo().search([('campaign_id', '=', camp.id)])
        self.assertEqual(Counter(slots.mapped('discount_pct')), Counter(EXPECTED_COUNTS))

    def test_19_sec_m3_evolution_otp_prod_guard_and_24h_throttle(self):
        """SEC-M3: Evolution OTP dispatch, production sandbox safety gate, 24h cross-pending attempt cap, and phone throttling."""
        Campaign = type(self.env['alter3d.launch.campaign'])
        sf = self.env['alter3d.storefront'].sudo().create({
            'name': 'M3 Live Store',
            'code': 'm3-live-store',
            'company_id': self.company_a.id,
        })
        now = fields.Datetime.now()
        camp = self.env['alter3d.launch.campaign'].sudo().create({
            'name': 'M3 Live Campaign',
            'company_id': self.company_a.id,
            'storefront_id': sf.id,
            'start_at': now - timedelta(hours=1),
            'end_at': now + timedelta(days=30),
            'verification_mode': 'whatsapp_live',
            'otp_channel_approved': True,
        })
        camp.action_activate()

        # Without a connected live WhatsApp session, original _dispatch_otp_whatsapp refuses cleanly
        with self.assertRaises(UserError):
            self.original_dispatch(camp, '0550000191', '123456', 'fr')

        # Create a connected live WhatsApp session and verify _dispatch_otp_whatsapp routes via _send_evolution_otp_message
        session = self.env['alter3d.whatsapp.session'].sudo().create({
            'name': 'M3 Live WA',
            'company_id': self.company_a.id,
            'instance_name': 'alter3d_m3_live',
            'transport_mode': 'live',
            'live_authorized': True,
            'session_state': 'connected',
            'api_key_secret': 'SYNTHETIC-EVO-KEY-9876',
            'is_default': False,
        })
        dispatched = []

        def _fake_evo_send(c_self, sess, phone, body):
            dispatched.append((sess.id, phone, body))
            return {'key': {'id': 'EVO-OTP-1'}}

        self.patch(Campaign, '_dispatch_otp_whatsapp', self.original_dispatch)
        self.patch(Campaign, '_send_evolution_otp_message', _fake_evo_send)

        reg = camp._public_register(self._form(191), ip_address='10.30.0.1')
        self.assertEqual(reg['status'], 'otp_sent', reg)
        self.assertEqual(len(dispatched), 1)
        self.assertEqual(dispatched[0][0], session.id)
        self.assertEqual(dispatched[0][1], '0550000191')
        code_match = re.search(r'(\d{6})', dispatched[0][2])
        self.assertTrue(code_match)
        good_code = code_match.group(1)

        # Unapproved channel raises UserError in _dispatch_otp_whatsapp
        camp.sudo().write({'otp_channel_approved': False})
        with self.assertRaises(UserError):
            camp._dispatch_otp_whatsapp('0550000191', '123456', 'fr')
        camp.sudo().write({'otp_channel_approved': True})

        # Resend NEVER resets attempt_count, and 24h failed attempts cap across pending records
        wrong_code = '000000' if good_code != '000000' else '111111'
        p1 = camp._find_pending(reg['token'])
        for _i in range(3):
            res_w = camp._public_verify(reg['token'], wrong_code)
            self.assertEqual(res_w['status'], 'wrong_code')
        p1.write({'otp_sent_at': fields.Datetime.now() - timedelta(seconds=61)})
        self.assertEqual(camp._public_resend(reg['token'])['status'], 'otp_sent')
        self.assertEqual(p1.attempt_count, 3, 'resend must not reset failed attempt count')

        # Register a second pending entry for the same phone: only 2 attempts remain in the 24h window
        reg2 = camp._public_register(self._form(191, idempotency_key='m3-second-pending-191'), ip_address='10.30.0.2')
        self.assertEqual(reg2['status'], 'otp_sent', reg2)
        self.assertEqual(camp._public_verify(reg2['token'], wrong_code), {'status': 'wrong_code', 'attempts_left': 1})
        self.assertEqual(camp._public_verify(reg2['token'], wrong_code), {'status': 'locked'})
        # Subsequent registration within 24h is immediately locked
        self.assertEqual(
            camp._public_register(self._form(191, idempotency_key='m3-third-pending-191'), ip_address='10.30.0.3'),
            {'status': 'locked'},
        )

        # Per-phone registration throttling blocks before creating excess pending rows
        camp.sudo().write({'otp_rate_limit_per_hour': 2})
        self.assertEqual(
            camp._public_register(self._form(192, idempotency_key='m3-thr-1-00000001'), ip_address='10.31.0.1')['status'],
            'otp_sent',
        )
        self.assertEqual(
            camp._public_register(self._form(192, idempotency_key='m3-thr-2-00000002'), ip_address='10.31.0.2')['status'],
            'otp_sent',
        )
        pending_before = self.env['alter3d.launch.pending'].sudo().search_count([('phone_normalized', '=', '0550000192')])
        self.assertEqual(
            camp._public_register(self._form(192, idempotency_key='m3-thr-3-00000003'), ip_address='10.31.0.3'),
            {'status': 'rate_limited', 'retry_in': 3600},
        )
        self.assertEqual(
            self.env['alter3d.launch.pending'].sudo().search_count([('phone_normalized', '=', '0550000192')]),
            pending_before,
        )

        # Production sandbox safety gate (create/activate preview before flipping environment_mode to production)
        preview_camp = self._preview_campaign('preview-prod-block')
        draft_preview_sf = self.env['alter3d.storefront'].sudo().create({
            'name': 'Preview Prod Draft',
            'code': 'preview-prod-draft',
            'company_id': self.company_a.id,
        })
        draft_preview = self.env['alter3d.launch.campaign'].sudo().create({
            'name': 'Preview Prod Draft',
            'company_id': self.company_a.id,
            'storefront_id': draft_preview_sf.id,
            'start_at': now - timedelta(hours=1),
            'end_at': now + timedelta(days=30),
            'verification_mode': 'sandbox_preview',
        })
        self.env['ir.config_parameter'].sudo().set_param(SANDBOX_PARAM, '1')
        self.env['ir.config_parameter'].sudo().set_param('alter3d.environment_mode', 'production')
        try:
            self.assertFalse(camp._sandbox_preview_allowed(True))
            self.assertFalse(preview_camp._sandbox_preview_allowed(True))
            self.assertEqual(
                preview_camp._public_register(
                    self._form(193),
                    ip_address='127.0.0.1',
                    allow_preview=preview_camp._sandbox_preview_allowed(True),
                ),
                {'status': 'channel_unavailable'},
            )
            with self.assertRaises(ValidationError):
                camp.check_production_launch_safety()
            with self.assertRaises(ValidationError):
                preview_camp.check_production_launch_safety()
            with self.assertRaises(ValidationError):
                draft_preview.action_activate()
        finally:
            self.env['ir.config_parameter'].sudo().set_param('alter3d.environment_mode', 'synthetic')
            self.env['ir.config_parameter'].sudo().set_param(SANDBOX_PARAM, '0')

        # DB name == 'alter3d_prod' also disables sandbox preview
        with patch.object(self.env.cr, 'dbname', 'alter3d_prod', create=True):
            self.env['ir.config_parameter'].sudo().set_param(SANDBOX_PARAM, '1')
            try:
                self.assertFalse(camp._sandbox_preview_allowed(True))
                with self.assertRaises(ValidationError):
                    camp.check_production_launch_safety()
            finally:
                self.env['ir.config_parameter'].sudo().set_param(SANDBOX_PARAM, '0')

    def test_20_sec_m4_owner_anonymize_and_retention_cron(self):
        """SEC-M4: Owner-only anonymization scrubs PII while preserving hashes & coupon history; cron cleans holds & expired/rejected."""
        campaign = self._preview_campaign('preview-m4')
        res = campaign._public_register(self._form(195, company_name='M4 SARL'), ip_address='10.40.0.1', allow_preview=True)
        self.assertEqual(res['status'], 'issued')
        entry = self.env['alter3d.launch.entry'].sudo().search([
            ('campaign_id', '=', campaign.id),
            ('phone_normalized', '=', '0550000195'),
        ], limit=1)
        coupon = entry.coupon_id
        partner = entry.partner_id
        expected_ph = entry.phone_hash
        expected_eh = entry.email_hash
        self.assertTrue(expected_ph and expected_eh)

        # Manager and cross-company Owner cannot anonymize
        with self.assertRaises(AccessError):
            self._as(self.manager_a)['alter3d.launch.entry'].browse(entry.id).action_anonymize_personal_data('test')
        with self.assertRaises(AccessError):
            self._as(self.manager_c)['alter3d.launch.entry'].browse(entry.id).action_anonymize_personal_data('test')

        # Same-company Owner anonymizes entry cleanly
        self._as(self.owner_a)['alter3d.launch.entry'].browse(entry.id).action_anonymize_personal_data('Law 18-07 request')
        self.assertTrue(entry.anonymized)
        self.assertFalse(entry.phone_normalized)
        self.assertFalse(entry.email_normalized)
        self.assertFalse(entry.company_name_raw)
        self.assertEqual(entry.phone_hash, expected_ph)
        self.assertEqual(entry.email_hash, expected_eh)
        self.assertEqual(entry.coupon_id, coupon)
        self.assertFalse(partner.phone or partner.email or partner.street or partner.city)
        self.assertIn('Anonymized', partner.name)
        self.assertTrue(self.env['alter3d.audit.log'].sudo().search_count([
            ('company_id', '=', self.company_a.id),
            ('event_code', '=', 'LAUNCH_ENTRY_ANONYMIZED'),
            ('res_id', '=', entry.id),
        ]))

        # Same phone or email cannot re-claim a second ticket after anonymization
        again_same_phone = campaign._public_register(
            self._form(195, idempotency_key='m4-reclaim-phone-0001'),
            ip_address='10.40.0.2',
            allow_preview=True,
        )
        self.assertEqual(again_same_phone, {'status': 'support'})
        again_same_email = campaign._public_register(
            self._form(196, email='client.195@example.dz', idempotency_key='m4-reclaim-email-0002'),
            ip_address='10.40.0.3',
            allow_preview=True,
        )
        self.assertEqual(again_same_email, {'status': 'support'})
        pending_for_camp = self.env['alter3d.launch.pending'].sudo().search([('campaign_id', '=', campaign.id)])
        self.assertFalse(any(
            p.full_name or p.phone_normalized or p.email_normalized or p.street or p.city
            for p in pending_for_camp
        ), 'duplicate/anonymized support claims must wipe pending PII cleanly')

        # Retention cron: held pending > 90d deleted; rejected & expired entries > 365d anonymized
        Partner = self.env['res.partner'].sudo().with_company(self.company_a)
        Partner.create({'name': 'M4 Hold Phone', 'company_id': self.company_a.id, 'phone': '0550000197'})
        Partner.create({'name': 'M4 Hold Email', 'company_id': self.company_a.id, 'email': 'client.197@example.dz'})
        hold_res = campaign._public_register(self._form(197), ip_address='10.40.0.4', allow_preview=True)
        self.assertEqual(hold_res.get('status'), 'review')
        hold_entry = self.env['alter3d.launch.entry'].sudo().search([('campaign_id', '=', campaign.id), ('phone_normalized', '=', '0550000197')])
        hold_pending = hold_entry._pending_record()
        self.assertTrue(hold_pending)

        Partner.create({'name': 'M4 Reject Phone', 'company_id': self.company_a.id, 'phone': '0550000198'})
        Partner.create({'name': 'M4 Reject Email', 'company_id': self.company_a.id, 'email': 'client.198@example.dz'})
        rej_res = campaign._public_register(self._form(198), ip_address='10.40.0.5', allow_preview=True)
        self.assertEqual(rej_res.get('status'), 'review')
        rej_entry = self.env['alter3d.launch.entry'].sudo().search([('campaign_id', '=', campaign.id), ('phone_normalized', '=', '0550000198')])
        self._as(self.manager_a)['alter3d.launch.entry'].browse(rej_entry.id).action_reject_entry()

        exp_res = campaign._public_register(self._form(199), ip_address='10.40.0.6', allow_preview=True)
        self.assertEqual(exp_res['status'], 'issued')
        exp_entry = self.env['alter3d.launch.entry'].sudo().search([('campaign_id', '=', campaign.id), ('phone_normalized', '=', '0550000199')])
        exp_entry.coupon_id.sudo().write({
            'date_start': fields.Datetime.now() - timedelta(days=400),
            'date_end': fields.Datetime.now() - timedelta(days=370),
        })

        self.env.flush_all()
        self.env.cr.execute(
            "UPDATE alter3d_launch_pending SET create_date = now() - interval '95 days' WHERE id = %s",
            (hold_pending.id,),
        )
        self.env.cr.execute(
            "UPDATE alter3d_launch_entry SET create_date = now() - interval '370 days', resolved_at = now() - interval '370 days' WHERE id = %s",
            (rej_entry.id,),
        )
        self.env.invalidate_all()

        self.env['alter3d.launch.campaign']._cron_purge_launch_pending()
        self.assertFalse(hold_pending.exists(), 'held pending > 90d must be purged')
        self.assertTrue(rej_entry.anonymized, 'rejected entry > 365d must be anonymized')
        self.assertFalse(rej_entry.phone_normalized or rej_entry.email_normalized)
        self.assertTrue(exp_entry.anonymized, 'expired entry > 365d must be anonymized')
        self.assertFalse(exp_entry.phone_normalized or exp_entry.email_normalized)
        self.assertTrue(exp_entry.coupon_id)


@tagged('post_install', '-at_install')
class TestP20LaunchTicketHttp(LaunchTicketCommon, HttpCase):
    """Public /coming-soon + launch API: CSP, CSRF, same-origin, FR/EN, XSS and zero ticket leaks."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._setup_launch_fixtures(verification_mode='sandbox_preview')
        cls.env['ir.config_parameter'].sudo().set_param(SANDBOX_PARAM, '1')

    def _page(self, url='/coming-soon'):
        resp = self.url_open(url, allow_redirects=False)
        self.assertEqual(resp.status_code, 200)
        return resp, resp.content.decode('utf-8')

    def test_01_page_routes_csp_lang_and_no_ticket_leak(self):
        issued = self.campaign._public_register(self._form(901), ip_address='127.0.0.1', allow_preview=True)
        self.assertEqual(issued['status'], 'issued')
        secret_code = issued['ticket']['code']
        for route in ('/coming-soon', '/alter-launch'):
            resp, body = self._page(route)
            csp = resp.headers.get('Content-Security-Policy', '')
            for directive in ("default-src 'none'", "script-src 'self'", "style-src 'self'", "connect-src 'self'", "form-action 'self'", "frame-ancestors 'self'"):
                self.assertIn(directive, csp)
            self.assertNotIn('unsafe-inline', csp)
            self.assertNotIn('unsafe-eval', csp)
            self.assertEqual(resp.headers.get('X-Content-Type-Options'), 'nosniff')
            self.assertTrue(body.lstrip().startswith('<!DOCTYPE html>'))
            for marker in ('id="ls-app"', 'data-target-iso="2026-12-26T19:00:00Z"', 'data-campaign-state="open"',
                           'data-verification-mode="preview"', 'data-csrf="', 'ls-logo__facet', 'aria-label="Alter 3D Print"', '#0b0c12',
                           '/alter3d_ecommerce/static/src/launch/', 'ls-antigravity', 'ls-scratch', 'ls-reveal-btn'):
                self.assertIn(marker, body)
            self.assertNotIn(secret_code, body)
            for leaked in ('access_token', 'alter3d_min_sale_price_dzd', 'synthetic.alter3d.local', 'discount_pct', '"percent"'):
                self.assertNotIn(leaked, body)
            self.assertFalse(re.search(r'<script(?![^>]*\bsrc=)[^>]*>', body), 'no inline scripts under the CSP')
            self.assertNotIn(' style="', body)
            for src in set(re.findall(r'src="(/alter3d_ecommerce/static/src/launch/[^"]+\.js)"', body)):
                js = self.url_open(src)
                self.assertEqual(js.status_code, 200, src)
                self.assertNotIn(secret_code, js.text)
        xss = self.url_open('/coming-soon?lang=<script>alert(1)</script>', allow_redirects=False).content.decode('utf-8')
        self.assertIn('data-initial-lang="fr"', xss)
        self.assertNotIn('<script>alert(1)</script>', xss)
        _resp, en_body = self._page('/coming-soon?lang=en')
        self.assertIn('data-initial-lang="en"', en_body)
        # No configured date -> neutral page, no fabricated target
        self.storefront.sudo().write({'countdown_target_at': False})
        _resp, neutral = self._page('/alter-launch')
        self.assertIn('data-target-iso=""', neutral)

    def test_02_api_csrf_same_origin_and_preview_ticket(self):
        _resp, body = self._page('/alter-launch')
        csrf = re.search(r'data-csrf="([^"]+)"', body).group(1)
        form = self._form(902)
        no_csrf = self.url_open('/alter-launch/api/register', data=dict(form), allow_redirects=False)
        self.assertEqual(no_csrf.status_code, 400)
        evil = self.url_open('/alter-launch/api/register', data=dict(form, csrf_token=csrf), headers={'Origin': 'https://evil.example'})
        self.assertEqual(evil.status_code, 403)
        self.assertEqual(self.env['alter3d.launch.entry'].sudo().search_count([('phone_normalized', '=', '0550000902')]), 0)
        resp = self.url_open('/alter-launch/api/register', data=dict(form, csrf_token=csrf))
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.headers.get('Cache-Control'), 'no-store')
        data = resp.json()
        self.assertEqual(data['status'], 'issued', data)
        self.assertIn(data['ticket']['percent'], EXPECTED_COUNTS)
        self.assertRegex(data['ticket']['code'], r'^ALT-[A-Z2-9]{4}-[A-Z2-9]{4}$')
        again = self.url_open('/alter-launch/api/ticket', data={
            'csrf_token': csrf, 'token': data['token'], 'idempotency_key': form['idempotency_key'],
        }).json()
        self.assertEqual(again['ticket']['code'], data['ticket']['code'])
        replay = self.url_open('/alter-launch/api/register', data=dict(form, csrf_token=csrf)).json()
        self.assertEqual(replay['ticket']['code'], data['ticket']['code'])
        invalid = self.url_open('/alter-launch/api/register', data=dict(self._form(903, email='bad'), csrf_token=csrf)).json()
        self.assertEqual(invalid, {'status': 'invalid', 'errors': {'email': 'email_invalid'}})
        # Preview stays off without the local-only flag
        self.env['ir.config_parameter'].sudo().set_param(SANDBOX_PARAM, '0')
        blocked = self.url_open('/alter-launch/api/register', data=dict(self._form(904), csrf_token=csrf)).json()
        self.assertEqual(blocked, {'status': 'channel_unavailable'})

    def test_03_sandbox_preview_loopback_vs_public_ip_verification_mode(self):
        """L1 regression: sandbox_preview renders 'preview' on loopback, but 'whatsapp' on public IP (41.107.12.34)."""
        self.env['ir.config_parameter'].sudo().set_param(SANDBOX_PARAM, '1')
        self.campaign.sudo().write({'verification_mode': 'sandbox_preview'})

        # 1. Loopback visitor (127.0.0.1) receives verification_mode == 'preview'
        _loop_resp, loop_body = self._page('/coming-soon')
        self.assertIn('data-verification-mode="preview"', loop_body)
        self.assertIn('class="ls-badge"', loop_body)
        self.assertIn('sans code WhatsApp', loop_body)
        self.assertNotIn(
            '<span class="ls-steps__n" aria-hidden="true">2</span><span data-l="fr">Code WhatsApp</span>',
            loop_body,
        )

        # 2. Non-private public IP (41.107.12.34) NEVER receives 'preview' badge/copy; sees 'whatsapp'
        orig_http_init = odoo.http.HTTPRequest.__init__

        def _public_ip_http_init(req_self, environ):
            return orig_http_init(req_self, dict(environ, REMOTE_ADDR='41.107.12.34'))

        with patch.object(odoo.http.HTTPRequest, '__init__', _public_ip_http_init):
            for route in ('/coming-soon', '/alter-launch'):
                _pub_resp, pub_body = self._page(route)
                self.assertIn('data-verification-mode="whatsapp"', pub_body)
                self.assertNotIn('data-verification-mode="preview"', pub_body)
                self.assertNotIn('class="ls-badge"', pub_body)
                self.assertNotIn('sans code WhatsApp', pub_body)
                self.assertNotIn('Preview with test data', pub_body)
                self.assertIn(
                    '<span class="ls-steps__n" aria-hidden="true">2</span><span data-l="fr">Code WhatsApp</span>',
                    pub_body,
                )
            pub_csrf = re.search(r'data-csrf="([^"]+)"', pub_body).group(1)
            pub_reg = self.url_open(
                '/alter-launch/api/register',
                data=dict(self._form(905), csrf_token=pub_csrf),
            ).json()
            self.assertEqual(pub_reg, {'status': 'channel_unavailable'})

    def test_04_sec_l3_proxy_headers_and_docker_bridge_private_ip_gate(self):
        """SEC-L3: loopback+XFF without XFH and Docker bridge 172.17.0.1 must NEVER enable sandbox preview."""
        self.env['ir.config_parameter'].sudo().set_param(SANDBOX_PARAM, '1')
        self.campaign.sudo().write({'verification_mode': 'sandbox_preview'})
        orig_http_init = odoo.http.HTTPRequest.__init__

        # 1. Loopback with X-Forwarded-For and NO X-Forwarded-Host -> NOT private (proxy misconfiguration)
        def _loopback_xff_no_xfh(req_self, environ):
            env_copy = dict(environ, REMOTE_ADDR='127.0.0.1', HTTP_X_FORWARDED_FOR='41.107.12.34')
            env_copy.pop('HTTP_X_FORWARDED_HOST', None)
            return orig_http_init(req_self, env_copy)

        with patch.object(odoo.http.HTTPRequest, '__init__', _loopback_xff_no_xfh):
            _r, body = self._page('/coming-soon')
            self.assertIn('data-verification-mode="whatsapp"', body)
            self.assertNotIn('data-verification-mode="preview"', body)
            csrf = re.search(r'data-csrf="([^"]+)"', body).group(1)
            reg = self.url_open('/alter-launch/api/register', data=dict(self._form(906), csrf_token=csrf)).json()
            self.assertEqual(reg, {'status': 'channel_unavailable'})

        # 2. Docker bridge 172.17.0.1 -> NEVER private (even without X-Forwarded-For)
        def _docker_bridge(req_self, environ):
            env_copy = dict(environ, REMOTE_ADDR='172.17.0.1')
            env_copy.pop('HTTP_X_FORWARDED_FOR', None)
            env_copy.pop('HTTP_X_FORWARDED_HOST', None)
            return orig_http_init(req_self, env_copy)

        with patch.object(odoo.http.HTTPRequest, '__init__', _docker_bridge):
            _r, body = self._page('/coming-soon')
            self.assertIn('data-verification-mode="whatsapp"', body)
            self.assertNotIn('data-verification-mode="preview"', body)
            csrf = re.search(r'data-csrf="([^"]+)"', body).group(1)
            reg = self.url_open('/alter-launch/api/register', data=dict(self._form(907), csrf_token=csrf)).json()
            self.assertEqual(reg, {'status': 'channel_unavailable'})

        # 3. Loopback with both X-Forwarded-For=127.0.0.1 and X-Forwarded-Host -> preview allowed
        def _loopback_xff_and_xfh(req_self, environ):
            return orig_http_init(req_self, dict(
                environ,
                REMOTE_ADDR='127.0.0.1',
                HTTP_X_FORWARDED_FOR='127.0.0.1',
                HTTP_X_FORWARDED_HOST='localhost',
            ))

        with patch.object(odoo.http.HTTPRequest, '__init__', _loopback_xff_and_xfh):
            _r, body = self._page('/coming-soon')
            self.assertIn('data-verification-mode="preview"', body)
