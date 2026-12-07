"""Alter 3D Print launch ticket campaign: verified entries, pre-shuffled reward stock and one-use coupons."""

import calendar
from contextlib import contextmanager
import hashlib
import hmac
import logging
import re
import secrets
from datetime import timedelta

import pytz
from psycopg2 import IntegrityError

from odoo import SUPERUSER_ID, _, api, fields, models
from odoo.exceptions import AccessError, ConcurrencyError, UserError, ValidationError
from odoo.tools import mute_logger


_logger = logging.getLogger(__name__)

ALGIERS_TZ = 'Africa/Algiers'
BATCH_SIZE = 100
# Owner-approved launch ticket distribution per 100-ticket batch: 20 x 5 %, 35 x 10 %, 30 x 20 %, 15 x 30 %.
SLOT_DISTRIBUTION = ((5, 20), (10, 35), (20, 30), (30, 15))
ALLOWED_DISCOUNTS = tuple(pct for pct, _count in SLOT_DISTRIBUTION)
OTP_SECRET_PARAM = 'alter3d_ecommerce.launch_otp_secret'
SANDBOX_PARAM = 'alter3d_ecommerce.launch_allow_sandbox_preview'
_CODE_ALPHABET = 'ABCDEFGHJKLMNPQRSTUVWXYZ23456789'
_LAUNCH_CUSTOMER_TOKEN = object()


@contextmanager
def _launch_customer_creation_scope(cr):
    """Unforgeable cursor scope so only verified launch claims/resolutions can create website customers."""
    prev_depth = getattr(cr, '_alter3d_launch_customer_depth', 0)
    prev_token = getattr(cr, '_alter3d_launch_customer_token', None)
    cr._alter3d_launch_customer_depth = prev_depth + 1
    cr._alter3d_launch_customer_token = _LAUNCH_CUSTOMER_TOKEN
    try:
        yield
    finally:
        cr._alter3d_launch_customer_depth = prev_depth
        cr._alter3d_launch_customer_token = prev_token


def _in_launch_customer_creation_scope(env):
    return (
        getattr(env.cr, '_alter3d_launch_customer_depth', 0) > 0
        and getattr(env.cr, '_alter3d_launch_customer_token', None) is _LAUNCH_CUSTOMER_TOKEN
    )
_EMAIL_RE = re.compile(r'^[A-Za-z0-9.!#$%&\'*+/=?^_`{|}~-]+@[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)+$')
_DZ_MOBILE_RE = re.compile(r'^0[567]\d{8}$')
_FIELD_LIMITS = {
    'full_name': 120,
    'phone': 32,
    'email': 254,
    'street': 200,
    'city': 80,
    'company_name': 120,
}
_MONTHS_FR = (
    'janvier', 'février', 'mars', 'avril', 'mai', 'juin',
    'juillet', 'août', 'septembre', 'octobre', 'novembre', 'décembre',
)
_MONTHS_EN = (
    'January', 'February', 'March', 'April', 'May', 'June',
    'July', 'August', 'September', 'October', 'November', 'December',
)
_COMPANY_FIELDS_EXCLUDED = frozenset({
    'company_id',
    'create_uid',
    'write_uid',
    'message_ids',
    'message_follower_ids',
    'message_partner_ids',
    'message_main_attachment_id',
    'activity_ids',
    'website_message_ids',
    'rating_ids',
})

DEFAULT_TERMS_FR = (
    "Participation gratuite. Un seul ticket par personne, par numéro WhatsApp et par adresse e-mail. "
    "Le ticket donne une réduction de 5 %, 10 %, 20 % ou 30 % sur une commande Alter 3D Print, dans la limite "
    "du stock de tickets prévu pour le lancement. Il est attribué au client inscrit, utilisable une seule fois "
    "et valable un mois à partir de son attribution (heure d'Alger). Il ne s'échange pas contre de l'argent. "
    "Les prix planchers des produits restent applicables. Alter 3D Print peut suspendre un ticket en cas de fraude "
    "ou d'inscription en double."
)
DEFAULT_TERMS_EN = (
    "Free to enter. One ticket per person, per WhatsApp number and per email address. "
    "The ticket gives 5%, 10%, 20% or 30% off one Alter 3D Print order, while the launch ticket stock lasts. "
    "It belongs to the registered customer, can be used once and stays valid for one month from issue "
    "(Algiers time). It cannot be exchanged for cash. Product minimum prices still apply. Alter 3D Print may "
    "suspend a ticket in case of fraud or duplicate registration."
)
DEFAULT_PRIVACY_FR = (
    "Alter 3D Print utilise votre nom, votre numéro WhatsApp, votre e-mail et votre adresse pour vérifier votre "
    "inscription, attribuer votre ticket et traiter votre commande, selon la loi n° 18-07 du "
    "10 juin 2018 relative à la protection des personnes physiques dans le traitement des données à caractère "
    "personnel. Les inscriptions non vérifiées sont effacées automatiquement après le délai prévu. Vos données "
    "ne sont ni vendues ni cédées. Pour y accéder, les corriger ou les faire supprimer, écrivez-nous sur "
    "WhatsApp au 07 70 04 31 33. Nous vous envoyons des offres uniquement si vous cochez la case prévue."
)
DEFAULT_PRIVACY_EN = (
    "Alter 3D Print uses your name, WhatsApp number, email and address to verify your entry, issue your ticket "
    "and process your order, under Algerian Law No. 18-07 of 10 June 2018 on the protection of individuals "
    "in the processing of personal data. Unverified entries are deleted automatically after the set period. "
    "Your data is never sold or passed on. To access, correct or delete it, message us on WhatsApp at "
    "+213 770 04 31 33. We only send offers if you tick the marketing box."
)


def add_one_calendar_month_algiers(dt_utc):
    """Return naive UTC one calendar month later at the same Africa/Algiers wall-clock time (month-end clamp)."""
    tz = pytz.timezone(ALGIERS_TZ)
    local = pytz.utc.localize(dt_utc.replace(tzinfo=None)).astimezone(tz)
    year = local.year + (1 if local.month == 12 else 0)
    month = 1 if local.month == 12 else local.month + 1
    day = min(local.day, calendar.monthrange(year, month)[1])
    naive_local = local.replace(tzinfo=None).replace(year=year, month=month, day=day)
    return tz.localize(naive_local).astimezone(pytz.utc).replace(tzinfo=None)


def format_algiers_datetime(dt_utc, lang='fr'):
    """Human label of a naive UTC datetime in Africa/Algiers (locale-independent)."""
    if not dt_utc:
        return ''
    local = pytz.utc.localize(dt_utc.replace(tzinfo=None)).astimezone(pytz.timezone(ALGIERS_TZ))
    if lang == 'en':
        return f"{local.day} {_MONTHS_EN[local.month - 1]} {local.year}, {local:%H:%M} (Algiers time)"
    return f"{local.day} {_MONTHS_FR[local.month - 1]} {local.year} à {local:%H:%M} (heure d'Alger)"


def to_utc_iso(dt_utc):
    if not dt_utc:
        return ''
    return dt_utc.replace(tzinfo=None).strftime('%Y-%m-%dT%H:%M:%SZ')


def _hash_token(token):
    return hashlib.sha256((token or '').encode('utf-8')).hexdigest()


def _escape_like(value):
    return value.replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_')


class Alter3dLaunchCampaign(models.Model):
    _name = 'alter3d.launch.campaign'
    _description = 'ALTER3D Launch Ticket Campaign'
    _inherit = [
        'alter3d.workshop.company.guard.mixin',
        'alter3d.company.validator.mixin',
        'mail.thread',
    ]
    _check_company_auto = True
    _order = 'id desc'
    _alter3d_company_excluded_fields = _COMPANY_FIELDS_EXCLUDED

    name = fields.Char(string='Campaign Name', required=True, default='Alter 3D Print launch tickets', tracking=True)
    company_id = fields.Many2one(
        'res.company',
        string='Company',
        required=True,
        index=True,
        ondelete='restrict',
        default=lambda self: self.env.company,
    )
    storefront_id = fields.Many2one(
        'alter3d.storefront',
        string='Storefront',
        required=True,
        check_company=True,
        index=True,
        ondelete='restrict',
        tracking=True,
    )
    state = fields.Selection(
        selection=[
            ('draft', 'Draft'),
            ('active', 'Active'),
            ('paused', 'Paused'),
            ('closed', 'Closed'),
        ],
        string='Status',
        required=True,
        default='draft',
        index=True,
        tracking=True,
    )
    start_at = fields.Datetime(string='Entries Open (UTC)', required=True, tracking=True)
    end_at = fields.Datetime(string='Entries Close (UTC)', required=True, tracking=True)
    verification_mode = fields.Selection(
        selection=[
            ('whatsapp_live', 'WhatsApp code (published campaign)'),
            ('sandbox_preview', 'Offline preview (no code, local synthetic only)'),
        ],
        string='Verification Mode',
        required=True,
        default='whatsapp_live',
        tracking=True,
    )
    otp_channel_approved = fields.Boolean(
        string='WhatsApp Code Channel Approved',
        default=False,
        tracking=True,
        help='Set only after the owner approves the production WhatsApp channel used to send verification codes.',
    )
    otp_ttl_minutes = fields.Integer(string='Code Validity (Minutes)', required=True, default=10)
    otp_max_attempts = fields.Integer(string='Max Wrong Codes per Entry', required=True, default=5)
    otp_max_sends = fields.Integer(string='Max Codes Sent per Entry', required=True, default=3)
    otp_resend_cooldown_seconds = fields.Integer(string='Resend Cooldown (Seconds)', required=True, default=60)
    otp_rate_limit_per_hour = fields.Integer(string='Max Codes per Number per Hour', required=True, default=5)
    ip_rate_limit_per_hour = fields.Integer(string='Max Registrations per Network per Hour', required=True, default=20)
    pending_retention_days = fields.Integer(string='Unfinished Entry Retention (Days)', required=True, default=7)
    hold_retention_days = fields.Integer(string='Held Entry Pending Retention (Days)', required=True, default=90)
    expired_anonymize_days = fields.Integer(string='Rejected/Expired Entry Anonymization (Days)', required=True, default=365)
    max_batches = fields.Integer(string='Approved Stock Batches (100 tickets each)', required=True, default=1, tracking=True)
    batch_count = fields.Integer(string='Generated Batches', compute='_compute_stock_figures')
    slot_total = fields.Integer(string='Tickets in Stock', compute='_compute_stock_figures')
    slot_claimed = fields.Integer(string='Tickets Reserved or Issued', compute='_compute_stock_figures')
    entry_count = fields.Integer(string='Total Entries', compute='_compute_stock_figures')
    hold_count = fields.Integer(string='Entries on Identity Hold', compute='_compute_stock_figures')
    terms_version = fields.Char(string='Terms Version', required=True, default='2026-11-29-approved', tracking=True)
    terms_fr = fields.Text(string='Participation Terms (FR)', default=DEFAULT_TERMS_FR)
    terms_en = fields.Text(string='Participation Terms (EN)', default=DEFAULT_TERMS_EN)
    privacy_notice_fr = fields.Text(string='Privacy Notice (FR)', default=DEFAULT_PRIVACY_FR)
    privacy_notice_en = fields.Text(string='Privacy Notice (EN)', default=DEFAULT_PRIVACY_EN)
    entry_ids = fields.One2many('alter3d.launch.entry', 'campaign_id', string='Entries', readonly=True)

    @api.depends('entry_ids')
    def _compute_stock_figures(self):
        Slot = self.env['alter3d.launch.stock.slot'].sudo()
        Entry = self.env['alter3d.launch.entry'].sudo()
        for rec in self:
            if not isinstance(rec.id, int):
                rec.batch_count = rec.slot_total = rec.slot_claimed = rec.entry_count = rec.hold_count = 0
                continue
            slots = Slot.search([('campaign_id', '=', rec.id)])
            rec.batch_count = max(slots.mapped('batch_number') or [0])
            rec.slot_total = len(slots)
            rec.slot_claimed = len(slots.filtered('entry_id'))
            rec.entry_count = Entry.search_count([('campaign_id', '=', rec.id)])
            rec.hold_count = Entry.search_count([('campaign_id', '=', rec.id), ('identity_conflict_hold', '=', True)])

    # ------------------------------------------------------------------
    # Access & validation
    # ------------------------------------------------------------------
    @api.model
    @api.private
    def _assert_campaign_editor(self, company_id):
        if not self.env.registry.ready or self.env.su or self.env.uid == SUPERUSER_ID:
            return True
        user = self.env.user
        if not user or not user.active or company_id not in user.company_ids.ids or company_id not in self.env.companies.ids:
            raise AccessError(_('Cross-company launch campaign changes are forbidden.'))
        if not (
            user.has_group('alter3d_security.group_alter3d_owner')
            or user.has_group('alter3d_security.group_alter3d_manager')
        ):
            raise AccessError(_('Only Owners or Managers may change launch campaigns.'))
        return True

    @api.model
    @api.private
    def _assert_stock_owner(self, company_id):
        if self.env.su or self.env.uid == SUPERUSER_ID:
            return True
        user = self.env.user
        if company_id not in user.company_ids.ids or company_id not in self.env.companies.ids:
            raise AccessError(_('Cross-company launch campaign changes are forbidden.'))
        if not user.has_group('alter3d_security.group_alter3d_owner'):
            raise AccessError(_('Only the Owner may approve additional launch ticket stock.'))
        return True

    @api.constrains(
        'start_at', 'end_at', 'otp_ttl_minutes', 'otp_max_attempts', 'otp_max_sends',
        'otp_resend_cooldown_seconds', 'otp_rate_limit_per_hour', 'ip_rate_limit_per_hour',
        'pending_retention_days', 'hold_retention_days', 'expired_anonymize_days',
        'max_batches', 'state', 'storefront_id',
    )
    def _check_campaign_rules(self):
        for rec in self.sudo():
            if rec.start_at and rec.end_at and rec.end_at <= rec.start_at:
                raise ValidationError(_('The campaign must close after it opens.'))
            if not (1 <= rec.otp_ttl_minutes <= 30):
                raise ValidationError(_('Code validity must be between 1 and 30 minutes.'))
            if not (1 <= rec.otp_max_attempts <= 10) or not (1 <= rec.otp_max_sends <= 5):
                raise ValidationError(_('Code attempts must be between 1 and 10 and codes sent between 1 and 5.'))
            if rec.otp_resend_cooldown_seconds < 30 or rec.otp_rate_limit_per_hour < 1 or rec.ip_rate_limit_per_hour < 1:
                raise ValidationError(_('Resend cooldown must be at least 30 seconds and hourly limits at least 1.'))
            if not (1 <= rec.pending_retention_days <= 30):
                raise ValidationError(_('Unfinished entries must be kept between 1 and 30 days.'))
            if not (1 <= rec.hold_retention_days <= 365):
                raise ValidationError(_('Held pending entries must be kept between 1 and 365 days.'))
            if not (1 <= rec.expired_anonymize_days <= 3650):
                raise ValidationError(_('Rejected or expired entry anonymization delay must be between 1 and 3650 days.'))
            if rec.max_batches < 1:
                raise ValidationError(_('At least one stock batch is required.'))
            if rec.state == 'active':
                clash = self.sudo().search_count([
                    ('id', '!=', rec.id),
                    ('storefront_id', '=', rec.storefront_id.id),
                    ('state', '=', 'active'),
                ])
                if clash:
                    raise ValidationError(_('Only one active launch campaign is allowed per storefront.'))

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            self._assert_campaign_editor(int(vals.get('company_id') or self.env.company.id))
            if vals.get('state') not in (None, 'draft') and not self.env.su:
                raise AccessError(_('Launch campaigns start as drafts; use the Activate button.'))
        return super().create(vals_list)

    def write(self, vals):
        for rec in self:
            self._assert_campaign_editor(int(vals.get('company_id') or rec.company_id.id))
        if not self.env.su:
            if 'state' in vals:
                raise AccessError(_('Use the campaign buttons to change its status.'))
            if {'max_batches', 'otp_channel_approved', 'verification_mode'} & set(vals):
                for rec in self:
                    self._assert_stock_owner(rec.company_id.id)
            if any(rec.state != 'draft' for rec in self) and {'company_id', 'storefront_id'} & set(vals):
                raise ValidationError(_('Company and storefront are locked once the campaign has started.'))
        return super().write(vals)

    def unlink(self):
        for rec in self:
            self._assert_campaign_editor(rec.company_id.id)
            if rec.state != 'draft' or rec.sudo().entry_ids:
                raise ValidationError(_('Only draft campaigns without entries can be deleted.'))
        return super().unlink()

    # ------------------------------------------------------------------
    # Buttons
    # ------------------------------------------------------------------
    def action_activate(self):
        for rec in self:
            self._assert_campaign_editor(rec.company_id.id)
            if rec.state not in ('draft', 'paused'):
                raise UserError(_('Only draft or paused campaigns can be activated.'))
            for fname in ('terms_fr', 'terms_en', 'privacy_notice_fr', 'privacy_notice_en'):
                if not (rec[fname] or '').strip():
                    raise UserError(_('Publish the participation terms and privacy notice in French and English first.'))
            if rec._is_production_environment() and rec.verification_mode == 'sandbox_preview':
                raise ValidationError(_('Sandbox preview cannot be activated in production.'))
            rec.sudo().write({'state': 'active'})
            if not rec._generated_batch_count():
                rec._generate_batch(1)
            rec._log_campaign_event('LAUNCH_CAMPAIGN_ACTIVATED', 'Launch campaign activated')
        return True

    def action_pause(self):
        for rec in self:
            self._assert_campaign_editor(rec.company_id.id)
            if rec.state != 'active':
                raise UserError(_('Only active campaigns can be paused.'))
            rec.sudo().write({'state': 'paused'})
            rec._log_campaign_event('LAUNCH_CAMPAIGN_PAUSED', 'Launch campaign paused')
        return True

    def action_close(self):
        for rec in self:
            self._assert_campaign_editor(rec.company_id.id)
            if rec.state == 'closed':
                continue
            rec.sudo().write({'state': 'closed'})
            rec._log_campaign_event('LAUNCH_CAMPAIGN_CLOSED', 'Launch campaign closed')
        return True

    def action_generate_next_batch(self):
        """Owner-approved extra stock: a new, independently shuffled 100-ticket batch."""
        for rec in self:
            self._assert_stock_owner(rec.company_id.id)
            if rec.state not in ('active', 'paused'):
                raise UserError(_('Extra stock can only be added to an active or paused campaign.'))
            self.env.cr.execute('SELECT id FROM alter3d_launch_campaign WHERE id = %s FOR UPDATE', (rec.id,))
            generated = rec._generated_batch_count()
            if generated >= rec.max_batches:
                raise UserError(_('All approved stock batches are already generated. Raise the approved batch count first.'))
            rec._generate_batch(generated + 1)
        return True

    @api.private
    def _log_campaign_event(self, code, summary, details=None):
        self.ensure_one()
        self.env['alter3d.audit.log'].sudo().log_event(
            company=self.company_id,
            event_code=code,
            summary=summary,
            res_model=self._name,
            res_id=self.id,
            details=dict(details or {}, campaign_id=self.id),
        )

    # ------------------------------------------------------------------
    # Stock
    # ------------------------------------------------------------------
    @api.private
    def _generated_batch_count(self):
        self.ensure_one()
        self.env['alter3d.launch.stock.slot'].flush_model(['batch_number', 'campaign_id'])
        self.env.cr.execute(
            'SELECT COALESCE(MAX(batch_number), 0) FROM alter3d_launch_stock_slot WHERE campaign_id = %s',
            (self.id,),
        )
        return int(self.env.cr.fetchone()[0] or 0)

    @api.private
    def _generate_batch(self, batch_number):
        """Create one full 100-slot batch shuffled with the OS cryptographic random generator."""
        self.ensure_one()
        pool = [pct for pct, count in SLOT_DISTRIBUTION for _i in range(count)]
        if len(pool) != BATCH_SIZE:
            raise ValidationError(_('Launch ticket stock must contain exactly 100 tickets per batch.'))
        secrets.SystemRandom().shuffle(pool)
        self.env['alter3d.launch.stock.slot'].sudo().create([
            {
                'campaign_id': self.id,
                'batch_number': batch_number,
                'slot_no': index,
                'discount_pct': pct,
            }
            for index, pct in enumerate(pool, start=1)
        ])
        self.env['alter3d.launch.stock.slot'].flush_model()
        self._log_campaign_event(
            'LAUNCH_STOCK_BATCH_GENERATED',
            'Launch ticket stock batch generated',
            {'batch_number': batch_number, 'size': BATCH_SIZE},
        )
        return True

    @api.private
    def _allocate_slot(self):
        """Draw and lock a random free slot in the earliest available batch (no sequential order leak)."""
        self.ensure_one()
        cr = self.env.cr
        Slot = self.env['alter3d.launch.stock.slot'].sudo()
        Slot.flush_model()
        rng = secrets.SystemRandom()
        for _attempt in range(2):
            cr.execute(
                """
                SELECT id FROM alter3d_launch_stock_slot
                 WHERE campaign_id = %s
                   AND entry_id IS NULL
                   AND batch_number = (
                       SELECT MIN(batch_number) FROM alter3d_launch_stock_slot
                        WHERE campaign_id = %s AND entry_id IS NULL
                   )
                """,
                (self.id, self.id),
            )
            candidate_ids = [row[0] for row in cr.fetchall()]
            if candidate_ids:
                rng.shuffle(candidate_ids)
                for slot_id in candidate_ids:
                    cr.execute(
                        'SELECT id FROM alter3d_launch_stock_slot WHERE id = %s AND entry_id IS NULL FOR UPDATE SKIP LOCKED',
                        (slot_id,),
                    )
                    row = cr.fetchone()
                    if row:
                        return Slot.browse(row[0])
            cr.execute('SELECT id FROM alter3d_launch_campaign WHERE id = %s FOR UPDATE', (self.id,))
            cr.execute(
                'SELECT COUNT(*) FROM alter3d_launch_stock_slot WHERE campaign_id = %s AND entry_id IS NULL',
                (self.id,),
            )
            if int(cr.fetchone()[0] or 0):
                # Free slots exist but are locked by concurrent claims that may still roll back.
                raise ConcurrencyError(_('Launch ticket stock is busy, retrying.'))
            generated = self._generated_batch_count()
            if generated >= self.max_batches:
                return Slot.browse()
            self._generate_batch(generated + 1)
        return Slot.browse()

    @api.private
    def _has_stock_left(self):
        self.ensure_one()
        Slot = self.env['alter3d.launch.stock.slot'].sudo()
        if Slot.search_count([('campaign_id', '=', self.id), ('entry_id', '=', False)], limit=1):
            return True
        return self._generated_batch_count() < self.max_batches

    # ------------------------------------------------------------------
    # Public resolution
    # ------------------------------------------------------------------
    @api.model
    @api.private
    def _resolve_public_campaign(self, storefront):
        if not storefront:
            return self.browse()
        campaigns = self.sudo().search([
            ('storefront_id', '=', storefront.id),
            ('company_id', '=', storefront.company_id.id),
            ('state', 'in', ('active', 'paused', 'closed')),
        ], order='id desc')
        active = campaigns.filtered(lambda c: c.state == 'active')
        return (active or campaigns)[:1]

    @api.private
    def _public_state(self, now=None):
        if not self:
            return 'none'
        self.ensure_one()
        now = now or fields.Datetime.now()
        if self.state == 'closed':
            return 'closed'
        if self.state != 'active':
            return 'scheduled'
        if now < self.start_at:
            return 'scheduled'
        if now >= self.end_at or not self._has_stock_left():
            return 'closed'
        return 'open'

    @api.model
    @api.private
    def _is_production_environment(self):
        if (self.env.cr.dbname or '').strip() == 'alter3d_prod':
            return True
        env_mode = (self.env['ir.config_parameter'].sudo().get_param('alter3d.environment_mode') or '').strip().lower()
        return env_mode == 'production'

    @api.model
    @api.private
    def _sandbox_preview_allowed(self, remote_is_private):
        """Offline preview needs the local-only system flag, non-production DB/mode, and a loopback client."""
        if self._is_production_environment():
            return False
        flag = self.env['ir.config_parameter'].sudo().get_param(SANDBOX_PARAM) == '1'
        return bool(flag and remote_is_private)

    @api.model
    def check_production_launch_safety(self):
        """Verify launch campaign settings are safe for production and raise ValidationError on breach."""
        issues = []
        is_prod = self._is_production_environment()
        sandbox_flag = self.env['ir.config_parameter'].sudo().get_param(SANDBOX_PARAM) == '1'
        if is_prod and sandbox_flag:
            issues.append(_('Sandbox preview parameter must not be enabled in production.'))
        campaigns = self.sudo() if self else self.sudo().search([('state', 'in', ('active', 'paused'))])
        for campaign in campaigns:
            if is_prod and campaign.verification_mode == 'sandbox_preview':
                issues.append(_('Campaign "%s" cannot run in sandbox_preview mode in production.') % campaign.name)
        if issues:
            raise ValidationError('\n'.join(issues))
        return {'safe': True, 'production': is_prod, 'checked_campaigns': len(campaigns)}

    # ------------------------------------------------------------------
    # Secrets
    # ------------------------------------------------------------------
    @api.model
    @api.private
    def _get_otp_secret(self):
        params = self.env['ir.config_parameter'].sudo()
        secret = params.get_param(OTP_SECRET_PARAM)
        if not secret:
            secret = secrets.token_hex(32)
            params.set_param(OTP_SECRET_PARAM, secret)
        return secret

    @api.model
    @api.private
    def _hmac(self, message):
        return hmac.new(self._get_otp_secret().encode('ascii'), message.encode('utf-8'), hashlib.sha256).hexdigest()

    # ------------------------------------------------------------------
    # Public entry service (called by the controller with sudo, never exposed over RPC)
    # ------------------------------------------------------------------
    @api.model
    @api.private
    def _normalize_public_form(self, data):
        """Allow-listed, trimmed and normalized public form values plus field error codes."""
        Partner = self.env['res.partner'].sudo()
        errors = {}
        clean = {}
        for key, limit in _FIELD_LIMITS.items():
            value = data.get(key)
            value = ' '.join(str(value).split()) if value is not None else ''
            if len(value) > limit:
                errors[key] = 'too_long'
            clean[key] = value[:limit]
        for key in ('full_name', 'phone', 'email', 'street', 'city'):
            if not clean[key] and key not in errors:
                errors[key] = 'required'
        if clean['full_name'] and len(clean['full_name']) < 3 and 'full_name' not in errors:
            errors['full_name'] = 'required'
        phone = Partner._normalize_dz_phone(clean['phone']) if clean['phone'] else False
        if clean['phone'] and 'phone' not in errors and not (phone and _DZ_MOBILE_RE.match(phone)):
            errors['phone'] = 'phone_invalid'
        clean['phone_normalized'] = phone if phone and _DZ_MOBILE_RE.match(phone) else False
        email = clean['email'].strip().lower()
        if email and 'email' not in errors and not _EMAIL_RE.match(email):
            errors['email'] = 'email_invalid'
        clean['email_normalized'] = email
        wilaya = self.env['alter3d.dz.wilaya'].sudo().browse()
        code = str(data.get('wilaya_code') or '').strip()
        if not code:
            errors['wilaya_code'] = 'required'
        else:
            wilaya = self.env['alter3d.dz.wilaya'].sudo().search([('code', '=', code.zfill(2)[:2]), ('active', '=', True)], limit=1)
            if not wilaya:
                errors['wilaya_code'] = 'wilaya_invalid'
        clean['wilaya_id'] = wilaya.id or False
        if str(data.get('accept_terms') or '') != '1':
            errors['accept_terms'] = 'terms_required'
        clean['marketing_opt_in'] = str(data.get('marketing_opt_in') or '') == '1'
        clean['lang'] = 'en' if data.get('lang') == 'en' else 'fr'
        key = re.sub(r'[^A-Za-z0-9-]', '', str(data.get('idempotency_key') or ''))[:64]
        if len(key) < 16:
            errors['idempotency_key'] = 'required'
        clean['idempotency_key'] = key
        return clean, errors

    @api.private
    def _public_register(self, data, ip_address='', allow_preview=False):
        self.ensure_one()
        now = fields.Datetime.now()
        public_state = self._public_state(now)
        if public_state == 'scheduled':
            return {'status': 'not_open'}
        if public_state != 'open':
            return {'status': 'closed'}
        clean, errors = self._normalize_public_form(data)
        if errors:
            return {'status': 'invalid', 'errors': errors}
        if self.verification_mode == 'sandbox_preview':
            if not allow_preview:
                return {'status': 'channel_unavailable'}
        elif not self.otp_channel_approved:
            return {'status': 'channel_unavailable'}

        Pending = self.env['alter3d.launch.pending'].sudo()
        ip_hash = self._hmac(f'ip:{ip_address or ""}')
        hour_ago = now - timedelta(hours=1)
        if Pending.search_count([
            ('campaign_id', '=', self.id),
            ('ip_hash', '=', ip_hash),
            ('create_date', '>=', hour_ago),
        ]) >= self.ip_rate_limit_per_hour:
            return {'status': 'rate_limited', 'retry_in': 3600}

        if self._phone_failed_attempts_24h(clean['phone_normalized'], now=now) >= self.otp_max_attempts:
            return {'status': 'locked'}

        phone_recent = Pending.search([
            ('campaign_id', '=', self.id),
            ('phone_normalized', '=', clean['phone_normalized']),
            ('create_date', '>=', hour_ago),
        ])
        if (
            len(phone_recent) >= self.otp_rate_limit_per_hour
            or sum(phone_recent.mapped('send_count')) >= self.otp_rate_limit_per_hour
        ):
            return {'status': 'rate_limited', 'retry_in': 3600}

        token = secrets.token_urlsafe(32)
        vals = {
            'campaign_id': self.id,
            'token_hash': _hash_token(token),
            'idempotency_key': clean['idempotency_key'],
            'full_name': clean['full_name'],
            'phone_normalized': clean['phone_normalized'],
            'email_normalized': clean['email_normalized'],
            'street': clean['street'],
            'city': clean['city'],
            'wilaya_id': clean['wilaya_id'],
            'company_name': clean['company_name'] or False,
            'lang': clean['lang'],
            'marketing_opt_in': clean['marketing_opt_in'],
            'terms_version': self.terms_version,
            'terms_accepted_at': now,
            'ip_hash': ip_hash,
        }
        pending = Pending.create(vals)
        if self.verification_mode == 'sandbox_preview':
            pending.write({'state': 'verified', 'verified_at': now, 'verification_channel': 'sandbox_preview'})
            result = pending._claim()
            if result.get('status') != 'support':
                result.setdefault('token', token)
            return result
        result = pending._send_code()
        if result.get('status') == 'otp_sent':
            result['token'] = token
        return result

    @api.private
    def _find_pending(self, token):
        self.ensure_one()
        if not token or len(token) > 128:
            return self.env['alter3d.launch.pending'].sudo().browse()
        return self.env['alter3d.launch.pending'].sudo().search([
            ('campaign_id', '=', self.id),
            ('token_hash', '=', _hash_token(token)),
        ], limit=1)

    @api.private
    def _public_verify(self, token, code, idempotency_key=''):
        self.ensure_one()
        pending = self._find_pending(token)
        if not pending or (idempotency_key and pending.idempotency_key != idempotency_key):
            return {'status': 'unknown'}
        return pending._verify_code(code)

    @api.private
    def _public_resend(self, token):
        self.ensure_one()
        pending = self._find_pending(token)
        if not pending:
            return {'status': 'unknown'}
        if self._public_state() != 'open':
            return {'status': 'closed'}
        return pending._send_code()

    @api.private
    def _public_ticket(self, token, idempotency_key=''):
        self.ensure_one()
        pending = self._find_pending(token)
        if not pending or (idempotency_key and pending.idempotency_key != idempotency_key):
            return {'status': 'unknown'}
        if pending.entry_id:
            return pending.entry_id._public_result()
        if pending.state == 'verified':
            return pending._claim()
        return {'status': 'unknown'}

    @api.private
    def _phone_failed_attempts_24h(self, phone_normalized, now=None):
        """Return total failed OTP attempts across all pending records for this phone in the last 24h."""
        self.ensure_one()
        if not phone_normalized:
            return 0
        now_dt = now or fields.Datetime.now()
        day_ago = now_dt - timedelta(hours=24)
        pendings = self.env['alter3d.launch.pending'].sudo().search([
            ('campaign_id', '=', self.id),
            ('phone_normalized', '=', phone_normalized),
            ('create_date', '>=', day_ago),
        ])
        return sum(pendings.mapped('attempt_count'))

    @api.private
    def _send_evolution_otp_message(self, session, phone_normalized, body):
        """Mockable Evolution /message/sendText/<instance> helper for OTP delivery."""
        self.ensure_one()
        sess = session.sudo()
        api_key, secrets_map = sess._resolve_evolution_api_key()
        if (
            not sess.live_authorized
            or sess.transport_mode != 'live'
            or sess.session_state != 'connected'
            or not api_key
            or not sess.instance_name
        ):
            raise UserError(_('The live WhatsApp session is not configured for OTP delivery.'))
        digits = re.sub(r'\D', '', str(phone_normalized or ''))
        evo_num = ('213' + digits[1:]) if (digits.startswith('0') and len(digits) == 10) else digits
        sentinels = (api_key, secrets_map.get('webhook_secret') or '', phone_normalized or '', evo_num)
        try:
            return sess._evolution_http_json(
                'POST',
                f'/message/sendText/{sess.instance_name}',
                payload={
                    'number': evo_num,
                    'text': body,
                    'delay': 1200,
                },
                api_key=api_key,
                extra_sentinels=sentinels,
                timeout=15,
            )
        except Exception as exc:
            _logger.warning('Launch OTP WhatsApp dispatch failed for campaign %s: %s', self.id, type(exc).__name__)
            raise UserError(_('WhatsApp verification delivery failed.')) from None

    @api.private
    def _dispatch_otp_whatsapp(self, phone_normalized, code, lang):
        """Send the verification code through the owner-approved connected live WhatsApp session."""
        self.ensure_one()
        if not self.otp_channel_approved:
            raise UserError(_('The WhatsApp verification channel is not approved yet.'))
        session = self.env['alter3d.whatsapp.session'].sudo().search([
            ('company_id', '=', self.company_id.id),
            ('active', '=', True),
            ('transport_mode', '=', 'live'),
            ('live_authorized', '=', True),
            ('session_state', '=', 'connected'),
        ], order='is_default desc, id asc', limit=1)
        if not session:
            raise UserError(_('No connected live WhatsApp session is available for this company.'))
        if lang == 'en':
            body = (
                f'Alter 3D Print: your launch ticket verification code is {code}. '
                f'Valid for {self.otp_ttl_minutes} minutes. Do not share this code.'
            )
        else:
            body = (
                f'Alter 3D Print : votre code de vérification pour le ticket de lancement est {code}. '
                f'Valable {self.otp_ttl_minutes} minutes. Ne le partagez pas.'
            )
        return self._send_evolution_otp_message(session, phone_normalized, body)

    # ------------------------------------------------------------------
    # Retention
    # ------------------------------------------------------------------
    @api.model
    def _cron_purge_launch_pending(self):
        """Delete stale pending verifications and anonymize old rejected or expired entries."""
        Pending = self.env['alter3d.launch.pending'].sudo()
        Entry = self.env['alter3d.launch.entry'].sudo()
        now = fields.Datetime.now()
        purged = 0
        for campaign in self.sudo().search([]):
            limit_dt = now - timedelta(days=campaign.pending_retention_days)
            stale = Pending.search([
                ('campaign_id', '=', campaign.id),
                ('create_date', '<', limit_dt),
                '|', ('entry_id', '=', False), ('entry_id.identity_conflict_hold', '=', False),
            ])
            purged += len(stale)
            stale.unlink()

            hold_limit_dt = now - timedelta(days=campaign.hold_retention_days)
            stale_holds = Pending.search([
                ('campaign_id', '=', campaign.id),
                ('create_date', '<', hold_limit_dt),
                ('entry_id', '!=', False),
                ('entry_id.identity_conflict_hold', '=', True),
            ])
            purged += len(stale_holds)
            stale_holds.unlink()

            expire_limit_dt = now - timedelta(days=campaign.expired_anonymize_days)
            rejected_entries = Entry.search([
                ('campaign_id', '=', campaign.id),
                ('anonymized', '=', False),
                ('rejected', '=', True),
                '|', ('resolved_at', '<', expire_limit_dt), ('create_date', '<', expire_limit_dt),
            ])
            if rejected_entries:
                rejected_entries.action_anonymize_personal_data(reason='retention_rejected')

            expired_candidates = Entry.search([
                ('campaign_id', '=', campaign.id),
                ('anonymized', '=', False),
                ('rejected', '=', False),
                ('identity_conflict_hold', '=', False),
                ('coupon_id', '!=', False),
                ('coupon_id.redeemed_at', '=', False),
                ('coupon_id.date_end', '<', expire_limit_dt),
            ])
            expired_to_scrub = expired_candidates.filtered(
                lambda e: e.coupon_id.redemption_state == 'expired'
            )
            if expired_to_scrub:
                expired_to_scrub.action_anonymize_personal_data(reason='retention_expired')
        return purged


class Alter3dLaunchStockSlot(models.Model):
    _name = 'alter3d.launch.stock.slot'
    _description = 'ALTER3D Launch Ticket Stock Slot'
    _inherit = ['alter3d.company.validator.mixin']
    _check_company_auto = True
    _order = 'campaign_id, batch_number, slot_no'
    _alter3d_company_excluded_fields = _COMPANY_FIELDS_EXCLUDED

    campaign_id = fields.Many2one('alter3d.launch.campaign', string='Campaign', required=True, index=True, ondelete='restrict')
    company_id = fields.Many2one(
        'res.company', string='Company', related='campaign_id.company_id', store=True, index=True, readonly=True,
    )
    batch_number = fields.Integer(string='Batch', required=True, readonly=True)
    slot_no = fields.Integer(string='Draw Position', required=True, readonly=True)
    discount_pct = fields.Integer(string='Discount (%)', required=True, readonly=True)
    entry_id = fields.Many2one('alter3d.launch.entry', string='Entry', index=True, readonly=True, copy=False, ondelete='restrict')
    claimed_at = fields.Datetime(string='Reserved At', readonly=True, copy=False)

    _campaign_batch_slot_uniq = models.Constraint(
        'unique(campaign_id, batch_number, slot_no)',
        'Each launch ticket draw position is unique per batch.',
    )
    _entry_uniq = models.Constraint('unique(entry_id)', 'A launch entry can hold only one ticket.')
    _discount_check = models.Constraint(
        'CHECK(discount_pct IN (5, 10, 20, 30))',
        'Launch ticket discount must be 5, 10, 20 or 30 percent.',
    )
    _slot_bounds_check = models.Constraint(
        'CHECK(slot_no BETWEEN 1 AND 100 AND batch_number >= 1)',
        'Launch ticket draw position must be between 1 and 100.',
    )

    @api.model
    @api.private
    def _extract_slot_field_root(self, spec):
        if not spec or not isinstance(spec, str):
            return ''
        return spec.split(':', 1)[0].split('.', 1)[0].strip()

    @api.model
    @api.private
    def _check_domain_no_slot_discount(self, domain):
        if not domain or self.env.su:
            return
        if hasattr(domain, 'iter_conditions'):
            for cond in domain.iter_conditions():
                if self._extract_slot_field_root(getattr(cond, 'field_expr', '')) == 'discount_pct':
                    raise AccessError(_('Searching or filtering on launch ticket slot discounts is forbidden.'))
            return
        stack = list(domain) if isinstance(domain, (list, tuple)) else [domain]
        while stack:
            item = stack.pop()
            if hasattr(item, 'iter_conditions'):
                for cond in item.iter_conditions():
                    if self._extract_slot_field_root(getattr(cond, 'field_expr', '')) == 'discount_pct':
                        raise AccessError(_('Searching or filtering on launch ticket slot discounts is forbidden.'))
            elif isinstance(item, (list, tuple)):
                if len(item) >= 3 and isinstance(item[0], str):
                    if self._extract_slot_field_root(item[0]) == 'discount_pct':
                        raise AccessError(_('Searching or filtering on launch ticket slot discounts is forbidden.'))
                else:
                    stack.extend(item)

    @api.model
    @api.private
    def _check_order_no_slot_discount(self, order):
        if not order or self.env.su or not isinstance(order, str):
            return
        for part in order.split(','):
            col = self._extract_slot_field_root(part.strip().split(' ', 1)[0])
            if col == 'discount_pct':
                raise AccessError(_('Ordering by launch ticket slot discounts is forbidden.'))

    @api.model
    @api.private
    def _check_group_specs_no_slot_discount(self, domain=(), groupby=(), aggregates=(), having=(), order=None):
        if self.env.su:
            return
        self._check_domain_no_slot_discount(domain)
        self._check_order_no_slot_discount(order)
        for spec in tuple(groupby or ()) + tuple(aggregates or ()):
            if self._extract_slot_field_root(spec) == 'discount_pct':
                raise AccessError(_('Grouping or aggregating launch ticket slot discounts is forbidden.'))
        if having:
            if hasattr(having, 'iter_conditions'):
                for cond in having.iter_conditions():
                    if self._extract_slot_field_root(getattr(cond, 'field_expr', '')) == 'discount_pct':
                        raise AccessError(_('Filtering aggregates on launch ticket slot discounts is forbidden.'))
            else:
                for hv in (having if isinstance(having, (list, tuple)) else [having]):
                    if isinstance(hv, (list, tuple)) and len(hv) >= 1 and isinstance(hv[0], str):
                        if self._extract_slot_field_root(hv[0]) == 'discount_pct':
                            raise AccessError(_('Filtering aggregates on launch ticket slot discounts is forbidden.'))

    def _has_unclaimed_slots(self):
        return any(not rec.sudo().entry_id for rec in self)

    def _read_format(self, fnames, load='_classic_read'):
        if not self.env.su and 'discount_pct' in (fnames or ()) and self._has_unclaimed_slots():
            raise AccessError(_('Unclaimed launch ticket slot discounts are sealed.'))
        return super()._read_format(fnames, load=load)

    def read(self, fields=None, load='_classic_read'):
        if not self.env.su and self._has_unclaimed_slots():
            if fields is not None and 'discount_pct' in fields:
                raise AccessError(_('Unclaimed launch ticket slot discounts are sealed.'))
            if fields is None:
                fields = [
                    fname for fname, fld in self._fields.items()
                    if fname != 'discount_pct' and self._has_field_access(fld, 'read')
                ]
        return super().read(fields=fields, load=load)

    def export_data(self, fields_to_export):
        if not self.env.su and self._has_unclaimed_slots():
            for spec in (fields_to_export or ()):
                if self._extract_slot_field_root(str(spec).split('/', 1)[0]) == 'discount_pct':
                    raise AccessError(_('Exporting unclaimed launch ticket slot discounts is forbidden.'))
        return super().export_data(fields_to_export)

    @api.model
    def _search(self, domain, offset=0, limit=None, order=None, *, active_test=True, bypass_access=False):
        if not bypass_access and not self.env.su:
            self._check_domain_no_slot_discount(domain)
            self._check_order_no_slot_discount(order)
        return super()._search(
            domain, offset=offset, limit=limit, order=order, active_test=active_test, bypass_access=bypass_access
        )

    @api.model
    def _read_group(self, domain, groupby=(), aggregates=(), having=(), offset=0, limit=None, order=None):
        self._check_group_specs_no_slot_discount(
            domain=domain, groupby=groupby, aggregates=aggregates, having=having, order=order
        )
        return super()._read_group(
            domain, groupby=groupby, aggregates=aggregates, having=having, offset=offset, limit=limit, order=order
        )

    @api.model
    def formatted_read_group(self, domain, groupby=(), aggregates=(), having=(), offset=0, limit=None, order=None):
        self._check_group_specs_no_slot_discount(
            domain=domain, groupby=groupby, aggregates=aggregates, having=having, order=order
        )
        return super().formatted_read_group(
            domain, groupby=groupby, aggregates=aggregates, having=having, offset=offset, limit=limit, order=order
        )

    @api.model
    def formatted_read_grouping_sets(
        self, domain, grouping_sets=(), aggregates=(), *, having=(), offset=0, limit=None, order=None
    ):
        flat_gb = [spec for gs in (grouping_sets or ()) for spec in gs]
        self._check_group_specs_no_slot_discount(
            domain=domain, groupby=flat_gb, aggregates=aggregates, having=having, order=order
        )
        return super().formatted_read_grouping_sets(
            domain, grouping_sets=grouping_sets, aggregates=aggregates, having=having, offset=offset, limit=limit, order=order
        )

    @api.model_create_multi
    def create(self, vals_list):
        if not self.env.su:
            raise AccessError(_('Launch ticket stock is generated by the campaign only.'))
        return super().create(vals_list)

    def write(self, vals):
        if not self.env.su:
            raise AccessError(_('Launch ticket stock cannot be edited by hand.'))
        if {'discount_pct', 'batch_number', 'slot_no', 'campaign_id'} & set(vals):
            raise AccessError(_('Launch ticket stock draws are immutable.'))
        return super().write(vals)

    def unlink(self):
        raise AccessError(_('Launch ticket stock cannot be deleted.'))


class Alter3dLaunchPending(models.Model):
    _name = 'alter3d.launch.pending'
    _description = 'ALTER3D Launch Ticket Pending Verification'
    _inherit = ['alter3d.company.validator.mixin']
    _check_company_auto = True
    _order = 'id desc'
    _alter3d_company_excluded_fields = _COMPANY_FIELDS_EXCLUDED

    campaign_id = fields.Many2one('alter3d.launch.campaign', string='Campaign', required=True, index=True, ondelete='cascade')
    company_id = fields.Many2one(
        'res.company', string='Company', related='campaign_id.company_id', store=True, index=True, readonly=True,
    )
    state = fields.Selection(
        selection=[
            ('pending', 'Waiting for Code'),
            ('verified', 'Verified'),
            ('claimed', 'Ticket Processed'),
            ('locked', 'Locked'),
        ],
        string='Status',
        required=True,
        default='pending',
        index=True,
    )
    token_hash = fields.Char(string='Browser Token Hash', required=True, index=True, copy=False, groups='base.group_system')
    idempotency_key = fields.Char(string='Browser Retry Key', required=True, index=True, copy=False, groups='base.group_system')
    full_name = fields.Char(string='Full Name')
    phone_normalized = fields.Char(string='WhatsApp (Normalized)', index=True)
    email_normalized = fields.Char(string='Email (Normalized)', index=True)
    street = fields.Char(string='Address')
    city = fields.Char(string='City')
    wilaya_id = fields.Many2one('alter3d.dz.wilaya', string='Wilaya', ondelete='set null')
    company_name = fields.Char(string='Company Name (Optional)')
    lang = fields.Selection([('fr', 'Français'), ('en', 'English')], string='Selected Language', default='fr')
    marketing_opt_in = fields.Boolean(string='Marketing Opt-In')
    terms_version = fields.Char(string='Terms Version')
    terms_accepted_at = fields.Datetime(string='Terms Accepted At')
    otp_hmac = fields.Char(string='Code HMAC', copy=False, groups='base.group_system')
    otp_expires_at = fields.Datetime(string='Code Expires At', copy=False)
    otp_sent_at = fields.Datetime(string='Last Code Sent At', copy=False)
    send_count = fields.Integer(string='Codes Sent', default=0, copy=False)
    attempt_count = fields.Integer(string='Wrong Codes', default=0, copy=False)
    verified_at = fields.Datetime(string='Verified At', copy=False)
    verification_channel = fields.Selection(
        [('whatsapp_otp', 'WhatsApp code'), ('sandbox_preview', 'Offline preview')],
        string='Verification Channel',
        copy=False,
    )
    ip_hash = fields.Char(string='Network Hash', index=True, copy=False, groups='base.group_system')
    entry_id = fields.Many2one('alter3d.launch.entry', string='Entry', index=True, copy=False, ondelete='set null')

    _token_hash_uniq = models.Constraint('unique(token_hash)', 'Browser token must be unique.')

    @api.model_create_multi
    def create(self, vals_list):
        if not self.env.su:
            raise AccessError(_('Launch entries are created by the public launch page only.'))
        return super().create(vals_list)

    def write(self, vals):
        if not self.env.su:
            raise AccessError(_('Pending launch entries cannot be edited by hand.'))
        return super().write(vals)

    def unlink(self):
        if not self.env.su:
            raise AccessError(_('Pending launch entries are deleted by the retention schedule.'))
        return super().unlink()

    @api.private
    def _lock_row(self):
        self.ensure_one()
        self.flush_recordset()
        self.env.cr.execute('SELECT id FROM alter3d_launch_pending WHERE id = %s FOR UPDATE', (self.id,))
        self.invalidate_recordset()

    @api.private
    def _mask_phone(self):
        phone = self.phone_normalized or ''
        return f'{phone[:2]}•• •• •• {phone[-2:]}' if len(phone) == 10 else ''

    @api.private
    def _send_code(self):
        self.ensure_one()
        self._lock_row()
        campaign = self.campaign_id
        now = fields.Datetime.now()
        if self.state == 'locked':
            return {'status': 'locked'}
        if self.state != 'pending':
            return {'status': 'unknown'}
        if campaign._phone_failed_attempts_24h(self.phone_normalized, now=now) >= campaign.otp_max_attempts:
            self.write({'state': 'locked', 'otp_hmac': False})
            return {'status': 'locked'}
        if self.otp_sent_at:
            wait = int(campaign.otp_resend_cooldown_seconds - (now - self.otp_sent_at).total_seconds())
            if wait > 0:
                return {'status': 'rate_limited', 'retry_in': wait}
        if self.send_count >= campaign.otp_max_sends:
            return {'status': 'rate_limited', 'retry_in': 3600}
        recent = self.sudo().search([
            ('campaign_id', '=', campaign.id),
            ('phone_normalized', '=', self.phone_normalized),
            ('otp_sent_at', '>=', now - timedelta(hours=1)),
        ])
        if sum(recent.mapped('send_count')) >= campaign.otp_rate_limit_per_hour:
            return {'status': 'rate_limited', 'retry_in': 3600}
        code = f'{secrets.randbelow(1000000):06d}'
        try:
            with self.env.cr.savepoint():
                campaign._dispatch_otp_whatsapp(self.phone_normalized, code, self.lang)
        except UserError:
            return {'status': 'channel_unavailable'}
        self.write({
            'otp_hmac': campaign._hmac(f'otp:{self.token_hash}:{code}'),
            'otp_expires_at': now + timedelta(minutes=campaign.otp_ttl_minutes),
            'otp_sent_at': now,
            'send_count': self.send_count + 1,
        })
        return {
            'status': 'otp_sent',
            'resend_in': campaign.otp_resend_cooldown_seconds,
            'ttl': campaign.otp_ttl_minutes * 60,
            'phone_masked': self._mask_phone(),
        }

    @api.private
    def _verify_code(self, code):
        self.ensure_one()
        self._lock_row()
        campaign = self.campaign_id
        if self.entry_id:
            return self.entry_id._public_result()
        if self.state == 'verified':
            return self._claim()
        if self.state == 'locked':
            return {'status': 'locked'}
        if self.state != 'pending' or not self.otp_hmac:
            return {'status': 'unknown'}
        now = fields.Datetime.now()
        total_24h = campaign._phone_failed_attempts_24h(self.phone_normalized, now=now)
        if total_24h >= campaign.otp_max_attempts:
            self.write({'state': 'locked', 'otp_hmac': False})
            return {'status': 'locked'}
        if not self.otp_expires_at or now > self.otp_expires_at:
            return {'status': 'expired'}
        code = re.sub(r'\D', '', str(code or ''))[:6]
        expected = campaign._hmac(f'otp:{self.token_hash}:{code}')
        if len(code) != 6 or not hmac.compare_digest(expected, self.otp_hmac):
            attempts = self.attempt_count + 1
            new_total_24h = total_24h + 1
            locked_now = (attempts >= campaign.otp_max_attempts or new_total_24h >= campaign.otp_max_attempts)
            vals = {'attempt_count': attempts}
            if locked_now:
                vals.update({'state': 'locked', 'otp_hmac': False})
            self.write(vals)
            if locked_now:
                return {'status': 'locked'}
            attempts_left = min(
                campaign.otp_max_attempts - attempts,
                campaign.otp_max_attempts - new_total_24h,
            )
            return {'status': 'wrong_code', 'attempts_left': attempts_left}
        self.write({
            'state': 'verified',
            'verified_at': now,
            'verification_channel': 'whatsapp_otp',
            'otp_hmac': False,
        })
        return self._claim()

    @api.private
    def _claim(self):
        """Issue (or return) the ticket for a verified pending entry inside the current transaction."""
        self.ensure_one()
        self._lock_row()
        if self.entry_id:
            return self.entry_id._public_result()
        if self.state != 'verified':
            return {'status': 'unknown'}
        result, entry = self.env['alter3d.launch.entry']._issue_for_pending(self)
        if entry or result.get('status') == 'support':
            vals = {'state': 'claimed'}
            if entry:
                vals['entry_id'] = entry.id
            if not entry or not entry.identity_conflict_hold:
                vals.update(self._pii_wipe_vals())
            self.write(vals)
        return result

    @api.model
    @api.private
    def _pii_wipe_vals(self):
        return {
            'full_name': False,
            'street': False,
            'city': False,
            'wilaya_id': False,
            'company_name': False,
            'email_normalized': False,
            'phone_normalized': False,
        }


class Alter3dLaunchEntry(models.Model):
    _name = 'alter3d.launch.entry'
    _description = 'ALTER3D Launch Ticket Entry'
    _inherit = [
        'alter3d.workshop.company.guard.mixin',
        'alter3d.company.validator.mixin',
        'mail.thread',
    ]
    _check_company_auto = True
    _order = 'id desc'
    _alter3d_company_excluded_fields = _COMPANY_FIELDS_EXCLUDED

    display_label = fields.Char(string='Entry', compute='_compute_display_label')
    campaign_id = fields.Many2one('alter3d.launch.campaign', string='Campaign', required=True, index=True, ondelete='restrict', readonly=True)
    company_id = fields.Many2one(
        'res.company', string='Company', related='campaign_id.company_id', store=True, index=True, readonly=True,
    )
    storefront_id = fields.Many2one(
        'alter3d.storefront', string='Storefront', related='campaign_id.storefront_id', store=True, readonly=True,
    )
    partner_id = fields.Many2one('res.partner', string='Customer', check_company=True, index=True, readonly=True, ondelete='restrict', tracking=True)
    organization_partner_id = fields.Many2one(
        'res.partner', string='Confirmed Organization', check_company=True, readonly=True, ondelete='set null',
    )
    company_name_raw = fields.Char(string='Company Name Entered', readonly=True)
    phone_normalized = fields.Char(string='Verified WhatsApp', index=True, readonly=True)
    email_normalized = fields.Char(string='Email', index=True, readonly=True)
    phone_hash = fields.Char(string='Phone Hash', index=True, readonly=True, copy=False, groups='base.group_system')
    email_hash = fields.Char(string='Email Hash', index=True, readonly=True, copy=False, groups='base.group_system')
    anonymized = fields.Boolean(string='Personal Data Anonymized', default=False, readonly=True, copy=False, index=True, tracking=True)
    anonymized_at = fields.Datetime(string='Anonymized At', readonly=True, copy=False)
    anonymized_by_id = fields.Many2one('res.users', string='Anonymized By', readonly=True, copy=False)
    anonymization_reason = fields.Char(string='Anonymization Reason', readonly=True, copy=False)
    idempotency_key = fields.Char(string='Browser Retry Key', required=True, readonly=True, copy=False)
    slot_id = fields.Many2one('alter3d.launch.stock.slot', string='Stock Slot', readonly=True, copy=False, ondelete='restrict')
    discount_pct = fields.Integer(string='Discount (%)', readonly=True)
    coupon_id = fields.Many2one('alter3d.promo.coupon', string='Ticket Coupon', readonly=True, copy=False, ondelete='restrict')
    coupon_code = fields.Char(string='Ticket Code', related='coupon_id.code', readonly=True)
    issued_at = fields.Datetime(string='Issued At', readonly=True)
    expires_at = fields.Datetime(string='Expires At', related='coupon_id.date_end', readonly=True)
    expires_label = fields.Char(string='Expires (Algiers)', compute='_compute_expires_label')
    verified_at = fields.Datetime(string='Verified At', readonly=True)
    verification_channel = fields.Selection(
        [('whatsapp_otp', 'WhatsApp code'), ('sandbox_preview', 'Offline preview')],
        string='Verification Channel',
        readonly=True,
    )
    lang = fields.Selection([('fr', 'Français'), ('en', 'English')], string='Selected Language', readonly=True)
    marketing_opt_in = fields.Boolean(string='Marketing Opt-In', readonly=True)
    terms_version = fields.Char(string='Terms Version', readonly=True)
    terms_accepted_at = fields.Datetime(string='Terms Accepted At', readonly=True)
    source = fields.Selection([('website', 'Website')], string='Campaign Source', default='website', readonly=True)
    partner_created = fields.Boolean(string='New Customer Created', readonly=True)
    identity_conflict_hold = fields.Boolean(string='Identity Check Needed', readonly=True, index=True, tracking=True)
    conflict_reason = fields.Selection(
        [
            ('phone_email_mismatch', 'Phone and email belong to different clients'),
            ('shared_phone', 'Shared or family phone'),
            ('multiple_phone_matches', 'Several clients use this phone'),
            ('email_other_client', 'Email belongs to a client with another number'),
            ('partner_has_entry', 'Client already has a ticket'),
        ],
        string='Conflict Reason',
        readonly=True,
    )
    conflict_partner_ids = fields.Many2many(
        'res.partner',
        'alter3d_launch_entry_conflict_partner_rel',
        'entry_id',
        'partner_id',
        string='Matching Clients',
        readonly=True,
    )
    resolution_partner_id = fields.Many2one(
        'res.partner',
        string='Confirm Client',
        check_company=True,
        domain="[('company_id', '=', company_id), ('alter3d_partner_role', '=', 'customer')]",
    )
    resolved_by_id = fields.Many2one('res.users', string='Resolved By', readonly=True)
    resolved_at = fields.Datetime(string='Resolved At', readonly=True)
    rejected = fields.Boolean(string='Rejected', readonly=True, tracking=True)
    status = fields.Selection(
        [
            ('hold', 'Identity check'),
            ('rejected', 'Rejected'),
            ('available', 'Available'),
            ('reserved', 'Reserved on quotation'),
            ('redeemed', 'Redeemed'),
            ('expired', 'Expired'),
        ],
        string='Ticket Status',
        compute='_compute_status',
    )

    _campaign_phone_uniq = models.Constraint('unique(campaign_id, phone_normalized)', 'One launch ticket per WhatsApp number.')
    _campaign_email_uniq = models.Constraint('unique(campaign_id, email_normalized)', 'One launch ticket per email address.')
    _campaign_phone_hash_uniq = models.Constraint('unique(campaign_id, phone_hash)', 'One launch ticket per WhatsApp number.')
    _campaign_email_hash_uniq = models.Constraint('unique(campaign_id, email_hash)', 'One launch ticket per email address.')
    _campaign_partner_uniq = models.Constraint('unique(campaign_id, partner_id)', 'One launch ticket per customer.')
    _campaign_idem_uniq = models.Constraint('unique(campaign_id, idempotency_key)', 'Launch ticket retry key already used.')
    _slot_uniq = models.Constraint('unique(slot_id)', 'A stock slot can be used once.')
    _coupon_uniq = models.Constraint('unique(coupon_id)', 'A coupon can belong to one launch entry only.')

    @api.constrains('phone_normalized', 'email_normalized', 'anonymized')
    def _check_entry_identity_fields(self):
        for rec in self.sudo():
            if not rec.anonymized and (not rec.phone_normalized or not rec.email_normalized):
                raise ValidationError(_('Non-anonymized launch entries require phone and email.'))

    def _compute_display_label(self):
        for rec in self:
            rec.display_label = _('Launch ticket #%s') % rec.id if isinstance(rec.id, int) else _('Launch ticket')

    def _compute_display_name(self):
        self._compute_display_label()
        for rec in self:
            rec.display_name = rec.display_label

    @api.depends('coupon_id.date_end')
    def _compute_expires_label(self):
        for rec in self:
            rec.expires_label = format_algiers_datetime(rec.sudo().coupon_id.date_end, rec.lang or 'fr')

    def _compute_status(self):
        for rec in self:
            if rec.rejected:
                rec.status = 'rejected'
            elif rec.identity_conflict_hold or not rec.sudo().coupon_id:
                rec.status = 'hold'
            else:
                state = rec.sudo().coupon_id.redemption_state
                rec.status = state if state in ('available', 'reserved', 'redeemed', 'expired') else 'expired'

    @api.model_create_multi
    def create(self, vals_list):
        if not self.env.su:
            raise AccessError(_('Launch entries are created by the verified claim service only.'))
        return super().create(vals_list)

    def write(self, vals):
        if not self.env.su:
            if set(vals) - {'resolution_partner_id'}:
                raise AccessError(_('Launch entries are read-only; use the review buttons.'))
            for rec in self:
                rec._assert_entry_reviewer()
        return super().write(vals)

    def unlink(self):
        raise AccessError(_('Launch entries are kept for audit and cannot be deleted.'))

    @api.private
    def _assert_entry_reviewer(self):
        self.ensure_one()
        if self.env.su:
            return True
        user = self.env.user
        if self.company_id.id not in user.company_ids.ids or self.company_id.id not in self.env.companies.ids:
            raise AccessError(_('Cross-company launch entry review is forbidden.'))
        if not (
            user.has_group('alter3d_security.group_alter3d_owner')
            or user.has_group('alter3d_security.group_alter3d_manager')
        ):
            raise AccessError(_('Only Owners or Managers may resolve launch ticket identity checks.'))
        return True

    # ------------------------------------------------------------------
    # Issuing
    # ------------------------------------------------------------------
    @api.model
    @api.private
    def _match_identity(self, campaign, phone, email):
        """Return (partner, hold_reason, conflict_partners) using company-scoped customer records only."""
        Partner = self.env['res.partner'].sudo()
        company = campaign.company_id
        base = [
            ('company_id', '=', company.id),
            ('alter3d_partner_role', 'in', ('customer', 'contact')),
            ('active', '=', True),
        ]
        phone_partners = Partner.search(base + [('alter3d_phone_normalized', '=', phone)])
        phone_partners = phone_partners.filtered(lambda p: p._get_effective_commercial_role() == 'customer')
        email_partners = Partner.search(base + [('email', '=ilike', _escape_like(email))])
        email_partners = email_partners.filtered(lambda p: p._get_effective_commercial_role() == 'customer')
        involved = phone_partners | email_partners
        if len(phone_partners) > 1:
            return Partner.browse(), 'multiple_phone_matches', involved
        if phone_partners and phone_partners.alter3d_phone_dup_tag:
            return Partner.browse(), 'shared_phone', involved
        if phone_partners and (email_partners - phone_partners):
            return Partner.browse(), 'phone_email_mismatch', involved
        if not phone_partners and email_partners:
            return Partner.browse(), 'email_other_client', involved
        return phone_partners, False, involved

    @api.model
    @api.private
    def _match_organization(self, campaign, company_name):
        if not company_name:
            return self.env['res.partner'].sudo().browse()
        orgs = self.env['res.partner'].sudo().search([
            ('company_id', '=', campaign.company_id.id),
            ('is_company', '=', True),
            ('alter3d_partner_role', '=', 'customer'),
            ('active', '=', True),
            ('name', '=ilike', _escape_like(company_name)),
        ], limit=2)
        return orgs if len(orgs) == 1 else orgs.browse()

    @api.model
    @api.private
    def _create_website_customer(self, campaign, pending):
        """Narrow campaign-only customer creation; first source is set on new records only."""
        if not _in_launch_customer_creation_scope(self.env):
            raise AccessError(_('Launch website customers can only be created inside a verified ticket claim.'))
        company = campaign.company_id
        country = self.env.ref('base.dz', raise_if_not_found=False)
        lang_code = 'en_US' if pending.lang == 'en' else 'fr_FR'
        active_langs = dict(self.env['res.lang'].sudo().get_installed())
        vals = {
            'name': pending.full_name,
            'company_id': company.id,
            'alter3d_partner_role': 'customer',
            'customer_rank': 1,
            'phone': '+213' + pending.phone_normalized[1:],
            'email': pending.email_normalized,
            'street': pending.street,
            'city': pending.city,
            'alter3d_first_source': 'website',
        }
        if pending.wilaya_id:
            vals['street2'] = pending.wilaya_id.display_name
        if country:
            vals['country_id'] = country.id
        if lang_code in active_langs:
            vals['lang'] = lang_code
        return self.env['res.partner'].sudo().with_company(company).create(vals)

    @api.model
    @api.private
    def _generate_coupon_code(self, company):
        Coupon = self.env['alter3d.promo.coupon'].sudo().with_context(active_test=False)
        rng = secrets.SystemRandom()
        for _attempt in range(20):
            raw = ''.join(rng.choice(_CODE_ALPHABET) for _i in range(8))
            code = f'ALT-{raw[:4]}-{raw[4:]}'
            if not Coupon.search_count([('company_id', '=', company.id), ('code', '=', code)], limit=1):
                return code
        raise ConcurrencyError(_('Could not generate a unique ticket code, retrying.'))

    @api.private
    def _issue_coupon(self, now=None):
        self.ensure_one()
        entry = self.sudo()
        now = now or fields.Datetime.now()
        campaign = entry.campaign_id
        coupon = self.env['alter3d.promo.coupon'].sudo().with_company(entry.company_id).create({
            'name': _('Launch ticket %(pct)s%% · %(campaign)s') % {'pct': entry.discount_pct, 'campaign': campaign.name},
            'code': self._generate_coupon_code(entry.company_id),
            'company_id': entry.company_id.id,
            'currency_id': entry.company_id.currency_id.id,
            'storefront_id': campaign.storefront_id.id,
            'discount_type': 'percentage',
            'discount_value': float(entry.discount_pct),
            'max_uses': 1,
            'date_start': now,
            'date_end': add_one_calendar_month_algiers(now),
            'eligible_partner_id': entry.partner_id.id,
            'launch_entry_id': entry.id,
        })
        entry.write({'coupon_id': coupon.id, 'issued_at': now})
        self.env['alter3d.audit.log'].sudo().log_event(
            company=entry.company_id,
            event_code='LAUNCH_TICKET_ISSUED',
            summary='Launch ticket issued after verified registration',
            res_model=self._name,
            res_id=entry.id,
            details={
                'campaign_id': campaign.id,
                'entry_id': entry.id,
                'partner_id': entry.partner_id.id,
                'coupon_id': coupon.id,
                'discount_pct': entry.discount_pct,
            },
        )
        return coupon

    @api.model
    @api.private
    def _issue_for_pending(self, pending):
        """Commit identity, customer link, consumed slot and coupon together. Returns (public result, entry)."""
        campaign = pending.campaign_id
        Entry = self.sudo()
        phone = pending.phone_normalized
        email = pending.email_normalized
        phone_hash = campaign._hmac(f'phone:{phone}')
        email_hash = campaign._hmac(f'email:{email}')
        same_key = Entry.search([('campaign_id', '=', campaign.id), ('idempotency_key', '=', pending.idempotency_key)], limit=1)
        if same_key:
            if same_key.phone_normalized == phone or same_key.phone_hash == phone_hash:
                return same_key._public_result(), same_key
            return {'status': 'support'}, Entry.browse()
        same_phone = Entry.search([
            ('campaign_id', '=', campaign.id),
            '|', ('phone_normalized', '=', phone), ('phone_hash', '=', phone_hash),
        ], limit=1)
        if same_phone:
            # Recovery is allowed only to the same verified number.
            return same_phone._public_result(), same_phone
        if Entry.search_count([
            ('campaign_id', '=', campaign.id),
            '|', ('email_normalized', '=', email), ('email_hash', '=', email_hash),
        ], limit=1):
            return {'status': 'support'}, Entry.browse()

        now = fields.Datetime.now()
        if campaign.state != 'active' or now < campaign.start_at or now >= campaign.end_at:
            return {'status': 'closed'}, Entry.browse()

        partner, hold_reason, involved = self._match_identity(campaign, phone, email)
        if partner and Entry.search_count([('campaign_id', '=', campaign.id), ('partner_id', '=', partner.id)], limit=1):
            hold_reason, partner = 'partner_has_entry', partner.browse()

        try:
            with self.env.cr.savepoint(), mute_logger('odoo.sql_db'):
                slot = campaign._allocate_slot()
                if not slot:
                    return {'status': 'closed'}, Entry.browse()
                partner_created = False
                if not hold_reason and not partner:
                    with _launch_customer_creation_scope(self.env.cr):
                        partner = self._create_website_customer(campaign, pending)
                    partner_created = True
                organization = self._match_organization(campaign, pending.company_name)
                entry = Entry.create({
                    'campaign_id': campaign.id,
                    'partner_id': partner.id or False,
                    'organization_partner_id': organization.id or False,
                    'company_name_raw': pending.company_name or False,
                    'phone_normalized': phone,
                    'email_normalized': email,
                    'phone_hash': phone_hash,
                    'email_hash': email_hash,
                    'idempotency_key': pending.idempotency_key,
                    'slot_id': slot.id,
                    'discount_pct': slot.discount_pct,
                    'verified_at': pending.verified_at or now,
                    'verification_channel': pending.verification_channel,
                    'lang': pending.lang,
                    'marketing_opt_in': pending.marketing_opt_in,
                    'terms_version': pending.terms_version,
                    'terms_accepted_at': pending.terms_accepted_at,
                    'partner_created': partner_created,
                    'identity_conflict_hold': bool(hold_reason),
                    'conflict_reason': hold_reason or False,
                    'conflict_partner_ids': [(6, 0, involved.ids)] if hold_reason else False,
                })
                slot.write({'entry_id': entry.id, 'claimed_at': now})
                if not hold_reason:
                    entry._issue_coupon(now)
                self.env.flush_all()
        except IntegrityError as exc:
            # A concurrent claim committed the same identity/slot first: retry the request on a fresh snapshot.
            raise ConcurrencyError(_('Launch ticket claim collided with another request, retrying.')) from exc
        if hold_reason:
            self.env['alter3d.audit.log'].sudo().log_event(
                company=campaign.company_id,
                event_code='LAUNCH_TICKET_IDENTITY_HOLD',
                summary='Launch ticket held for identity review',
                res_model=self._name,
                res_id=entry.id,
                details={'campaign_id': campaign.id, 'entry_id': entry.id, 'reason': hold_reason},
            )
        return entry._public_result(), entry

    @api.private
    def _public_result(self):
        self.ensure_one()
        entry = self.sudo()
        if entry.rejected or entry.anonymized:
            return {'status': 'support'}
        if entry.identity_conflict_hold or not entry.coupon_id:
            return {'status': 'review'}
        coupon = entry.coupon_id
        return {
            'status': 'issued',
            'ticket': {
                'code': coupon.code,
                'percent': int(entry.discount_pct),
                'expires_at_iso': to_utc_iso(coupon.date_end),
                'expires_label_fr': format_algiers_datetime(coupon.date_end, 'fr'),
                'expires_label_en': format_algiers_datetime(coupon.date_end, 'en'),
            },
        }

    # ------------------------------------------------------------------
    # Operator review
    # ------------------------------------------------------------------
    @api.private
    def _assert_reviewable(self):
        self.ensure_one()
        self._assert_entry_reviewer()
        if not self.identity_conflict_hold or self.rejected:
            raise UserError(_('This entry does not need an identity check.'))

    @api.private
    def _pending_record(self):
        self.ensure_one()
        return self.env['alter3d.launch.pending'].sudo().search([('entry_id', '=', self.id)], limit=1)

    @api.private
    def _finish_resolution(self, partner, created):
        entry = self.sudo()
        if self.env['alter3d.launch.entry'].sudo().search_count([
            ('campaign_id', '=', entry.campaign_id.id),
            ('partner_id', '=', partner.id),
            ('id', '!=', entry.id),
        ]):
            raise UserError(_('This client already has a launch ticket for this campaign.'))
        entry.write({
            'partner_id': partner.id,
            'partner_created': created,
            'identity_conflict_hold': False,
            'resolution_partner_id': False,
            'resolved_by_id': self.env.uid,
            'resolved_at': fields.Datetime.now(),
        })
        entry._issue_coupon()
        pending = entry._pending_record()
        if pending:
            pending.write(pending._pii_wipe_vals())
        return True

    def action_resolve_link_client(self):
        for rec in self:
            rec._assert_reviewable()
            partner = rec.resolution_partner_id.sudo()
            if not partner or partner.company_id != rec.company_id or partner._get_effective_commercial_role() != 'customer':
                raise UserError(_('Pick an existing client of this company first.'))
            rec._finish_resolution(partner, created=False)
        return True

    def action_resolve_create_client(self):
        for rec in self:
            rec._assert_reviewable()
            pending = rec._pending_record()
            if not pending or not pending.full_name:
                raise UserError(_('The registration details are no longer available; link an existing client instead.'))
            with _launch_customer_creation_scope(self.env.cr):
                partner = self._create_website_customer(rec.campaign_id, pending)
            rec._finish_resolution(partner, created=True)
        return True

    def action_reject_entry(self):
        """Reject a held entry: its reserved slot returns to stock and the person gets a support answer."""
        for rec in self:
            rec._assert_reviewable()
            slot = rec.sudo().slot_id
            rec.sudo().write({
                'rejected': True,
                'identity_conflict_hold': False,
                'slot_id': False,
                'resolved_by_id': self.env.uid,
                'resolved_at': fields.Datetime.now(),
            })
            if slot:
                slot.sudo().write({'entry_id': False, 'claimed_at': False})
            rec.campaign_id._log_campaign_event(
                'LAUNCH_TICKET_HOLD_REJECTED',
                'Held launch entry rejected; stock slot released',
                {'entry_id': rec.id},
            )
            pending = rec._pending_record()
            if pending:
                pending.write(pending._pii_wipe_vals())
        return True

    @api.private
    def _assert_entry_anonymizer(self):
        self.ensure_one()
        if self.env.su:
            return True
        user = self.env.user
        if (
            not user
            or not user.active
            or self.company_id.id not in user.company_ids.ids
            or self.company_id.id not in self.env.companies.ids
        ):
            raise AccessError(_('Cross-company launch entry anonymization is forbidden.'))
        if not user.has_group('alter3d_security.group_alter3d_owner'):
            raise AccessError(_('Only the Operational Owner may anonymize launch entry personal data.'))
        return True

    def action_anonymize_personal_data(self, reason=''):
        """Owner-only Law 18-07 PII scrub preserving phone_hash/email_hash uniqueness and coupon_id history."""
        now = fields.Datetime.now()
        clean_reason = ' '.join(str(reason or '').split())[:255]
        for rec in self:
            rec._assert_entry_anonymizer()
            entry = rec.sudo()
            if entry.anonymized:
                continue
            phone_hash = entry.phone_hash or (
                entry.campaign_id._hmac(f'phone:{entry.phone_normalized}') if entry.phone_normalized else False
            )
            email_hash = entry.email_hash or (
                entry.campaign_id._hmac(f'email:{entry.email_normalized}') if entry.email_normalized else False
            )
            vals = {
                'phone_hash': phone_hash,
                'email_hash': email_hash,
                'phone_normalized': False,
                'email_normalized': False,
                'company_name_raw': False,
                'conflict_partner_ids': [(5, 0, 0)],
                'resolution_partner_id': False,
                'anonymized': True,
                'anonymized_at': now,
                'anonymized_by_id': self.env.uid or False,
                'anonymization_reason': clean_reason or False,
            }
            slot = entry.slot_id
            release_slot = bool(entry.identity_conflict_hold and not entry.coupon_id)
            if release_slot:
                vals.update({'identity_conflict_hold': False, 'rejected': True, 'slot_id': False})
            entry.write(vals)
            if release_slot and slot:
                slot.sudo().write({'entry_id': False, 'claimed_at': False})
            pending = entry._pending_record()
            if pending:
                pending.write(pending._pii_wipe_vals())
            partner = entry.partner_id.sudo()
            if (
                partner
                and entry.partner_created
                and not partner._has_business_transactions()
                and not self.sudo().search_count([('partner_id', '=', partner.id), ('id', '!=', entry.id)])
            ):
                partner.write({
                    'name': f'Anonymized Launch Contact #{entry.id}',
                    'street': False,
                    'street2': False,
                    'city': False,
                    'phone': False,
                    'email': False,
                    'active': False,
                })
            self.env['alter3d.audit.log'].sudo().log_event(
                company=entry.company_id,
                event_code='LAUNCH_ENTRY_ANONYMIZED',
                summary='Launch entry personal data anonymized',
                res_model=self._name,
                res_id=entry.id,
                details={
                    'campaign_id': entry.campaign_id.id,
                    'entry_id': entry.id,
                    'coupon_id': entry.coupon_id.id or False,
                    'reason': clean_reason or 'manual',
                },
            )
            entry.campaign_id._log_campaign_event(
                'LAUNCH_ENTRY_ANONYMIZED',
                'Launch entry personal data anonymized',
                {'entry_id': entry.id, 'reason': clean_reason or 'manual'},
            )
        return True
