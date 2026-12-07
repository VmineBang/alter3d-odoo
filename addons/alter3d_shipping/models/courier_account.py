import os
from pathlib import Path
import re

import odoo
from odoo import Command, SUPERUSER_ID, _, api, fields, models
from odoo.exceptions import AccessError, ValidationError


_SECRET_READ_TOKEN = object()

COURIER_CODE_SELECTION = [
    ('yalidine', 'Yalidine Express'),
    ('zr_express', 'ZR Express'),
    ('ecom_delivery', 'Ecom Delivery'),
]

COURIER_DEFAULT_URLS = {
    'yalidine': 'https://api.yalidine.app/v1',
    'zr_express': 'https://procolis.com/api_v1',
    'ecom_delivery': 'https://api.ecomdelivery.dz/v1',
}

_INLINE_TOKEN_RE = re.compile(
    r'(?i)(?:x-api-token|x-api-id|api[_-]?key|api[_-]?token|bearer|secret|password|token)'
    r'(\s*[:=]\s*|\s+)([^\s,;\"\']+)'
)
_DZ_PHONE_RE = re.compile(r'(?<!\d)(?:\+?213|00213|0)[567]\d{8}(?!\d)')


def mask_secret_value(raw_val):
    """Return non-reversible UI mask never exposing raw API secret bytes (RC-4)."""
    if not raw_val or not isinstance(raw_val, str) or not raw_val.strip():
        return '[NOT CONFIGURED]'
    cleaned = raw_val.strip()
    if len(cleaned) <= 8:
        return '••••••••'
    return f'••••••••{cleaned[-2:]}'


def sanitize_shipping_text(text, extra_sentinels=()):
    """RC-4: Scrub courier credentials, auth headers, and raw phone numbers from errors/logs."""
    if not text or not isinstance(text, str):
        return text or ''
    cleaned = text
    for secret in (extra_sentinels or ()):
        if secret and isinstance(secret, str) and len(secret.strip()) >= 4:
            cleaned = cleaned.replace(secret.strip(), '[REDACTED_SECRET]')
    cleaned = _INLINE_TOKEN_RE.sub(r'\1[REDACTED_SECRET]', cleaned)
    cleaned = _DZ_PHONE_RE.sub('[REDACTED_PHONE]', cleaned)
    return cleaned


def _parse_yalidine_secrets_env_file(env_paths=None):
    """Read YALIDINE_API_ID & YALIDINE_API_TOKEN from mounted or local secrets file without logging values."""
    if env_paths is None:
        repo_secrets = Path(__file__).resolve().parents[3] / 'secrets' / 'yalidine.env'
        candidates = ['/run/alter3d-secrets/yalidine.env', str(repo_secrets)]
    else:
        candidates = [str(p) for p in env_paths if p]

    parsed = {}
    source_found = False
    for cpath in candidates:
        if not cpath or not os.path.isfile(cpath):
            continue
        source_found = True
        with open(cpath, 'r', encoding='utf-8') as fh:
            for raw_line in fh:
                line = raw_line.strip()
                if not line or line.startswith('#'):
                    continue
                if line.startswith('export '):
                    line = line[7:].strip()
                if '=' not in line:
                    continue
                key, val = line.split('=', 1)
                key = key.strip()
                val = val.strip()
                if len(val) >= 2 and val[0] == val[-1] and val[0] in ('"', "'"):
                    val = val[1:-1].strip()
                if val and not val.startswith('CHANGE_ME') and not val.startswith('PASTE_'):
                    parsed[key] = val
        if parsed.get('YALIDINE_API_ID') or parsed.get('X_API_ID'):
            break

    return {
        'found_file': source_found,
        'api_id': parsed.get('YALIDINE_API_ID') or parsed.get('X_API_ID') or '',
        'api_token': parsed.get('YALIDINE_API_TOKEN') or parsed.get('X_API_TOKEN') or '',
        'webhook_secret': parsed.get('YALIDINE_WEBHOOK_SECRET') or '',
        'api_base_url': parsed.get('YALIDINE_API_BASE_URL') or '',
    }


class Alter3dCourierAccount(models.Model):
    """P12-01..P12-04 & INT-01: Company-scoped courier integration account (simulation default)."""

    _name = 'alter3d.courier.account'
    _description = 'ALTER3D Courier Integration Account'
    _inherit = [
        'alter3d.workshop.company.guard.mixin',
        'alter3d.company.validator.mixin',
        'mail.thread',
    ]
    _check_company_auto = True
    _order = 'is_default desc, sequence asc, id asc'

    _SECRET_FIELDS = frozenset({
        'api_id_secret',
        'api_token_secret',
        'webhook_secret',
    })

    sequence = fields.Integer(default=10)
    name = fields.Char(string='Account Label', required=True, tracking=True)
    active = fields.Boolean(default=True, tracking=True)
    is_default = fields.Boolean(string='Default Company Courier', default=False, tracking=True)
    company_id = fields.Many2one(
        'res.company',
        string='Company',
        required=True,
        index=True,
        ondelete='restrict',
        default=lambda self: self.env.company,
    )
    currency_id = fields.Many2one(
        'res.currency',
        string='Currency',
        required=True,
        default=lambda self: self.env.company.currency_id or self.env.ref('base.DZD'),
    )
    courier_code = fields.Selection(
        selection=COURIER_CODE_SELECTION,
        string='Courier Adapter',
        required=True,
        default='yalidine',
        index=True,
        tracking=True,
    )
    transport_mode = fields.Selection(
        selection=[
            ('simulation', 'Dry-Run / Simulation (Offline Safe)'),
            ('live', 'Live Courier API'),
        ],
        string='Transport Mode',
        required=True,
        default='simulation',
        tracking=True,
        help='Defaults strictly to Dry-Run / Simulation so zero external HTTP calls run during tests.',
    )
    live_authorized = fields.Boolean(
        string='Owner Authorized Live API',
        default=False,
        copy=False,
        tracking=True,
        groups='alter3d_security.group_alter3d_owner',
    )
    api_base_url = fields.Char(
        string='API Base URL',
        default=lambda self: COURIER_DEFAULT_URLS['yalidine'],
    )
    origin_wilaya_id = fields.Many2one(
        'alter3d.dz.wilaya',
        string='Origin Dispatch Wilaya',
        default=lambda self: self.env['alter3d.dz.wilaya'].search([('code', '=', '16')], limit=1),
    )

    # Secrets: NEVER tracked in mail.message chatter (tracking=False), Owner-only, masked on read!
    api_id_secret = fields.Char(
        string='API ID / Merchant Key',
        copy=False,
        tracking=False,
        groups='alter3d_security.group_alter3d_owner',
    )
    api_token_secret = fields.Char(
        string='API Secret Token',
        copy=False,
        tracking=False,
        groups='alter3d_security.group_alter3d_owner',
    )
    webhook_secret = fields.Char(
        string='Webhook Signing Secret',
        copy=False,
        tracking=False,
        groups='alter3d_security.group_alter3d_owner',
    )
    api_id_masked = fields.Char(string='API ID Status', compute='_compute_masked_credentials')
    api_token_masked = fields.Char(string='API Token Status', compute='_compute_masked_credentials')
    has_live_credentials = fields.Boolean(string='Credentials Configured', compute='_compute_masked_credentials')

    # Default fee parameters (Master §32.1)
    default_cod_fee_pct = fields.Float(string='Default COD Fee (%)', digits=(6, 2), default=1.0)
    default_cod_fee_flat_dzd = fields.Monetary(string='Minimum / Flat COD Fee (DA)', currency_field='currency_id', default=0.0)
    default_retour_fee_dzd = fields.Monetary(string='Default Retour Fee (DA)', currency_field='currency_id', default=250.0)
    undelivered_reminder_max_days = fields.Integer(string='Max Undelivered Reminder Days (§33)', default=3)

    tariff_ids = fields.One2many('alter3d.courier.tariff', 'courier_account_id', string='Wilaya Tariff Matrix')
    tariff_count = fields.Integer(string='Wilaya Tariffs', compute='_compute_tariff_count')

    _company_courier_name_uniq = models.Constraint(
        'unique(company_id, courier_code, name)',
        'Courier account label must be unique per courier and company.',
    )

    @api.model
    @api.private
    def _can_manage_courier_secrets(self):
        """Strict check: never trust client context flags (F1); allow su or Operational Owner only."""
        if self.env.su or self.env.uid == SUPERUSER_ID:
            return True
        user = self.env.user
        return bool(user and user.active and user.has_group('alter3d_security.group_alter3d_owner'))

    def _compute_masked_credentials(self):
        for rec in self:
            rec_sudo = rec.sudo()
            rec.api_id_masked = mask_secret_value(rec_sudo.api_id_secret)
            rec.api_token_masked = mask_secret_value(rec_sudo.api_token_secret)
            rec.has_live_credentials = bool(
                (rec_sudo.api_id_secret or '').strip() and (rec_sudo.api_token_secret or '').strip()
            )

    @api.depends('tariff_ids')
    def _compute_tariff_count(self):
        for rec in self:
            rec.tariff_count = len(rec.tariff_ids)

    @api.onchange('courier_code')
    def _onchange_courier_code(self):
        if self.courier_code in COURIER_DEFAULT_URLS:
            self.api_base_url = COURIER_DEFAULT_URLS[self.courier_code]

    @api.model
    def _has_field_access(self, field, operation):
        if field.name in self._SECRET_FIELDS and not self._can_manage_courier_secrets():
            return False
        return super()._has_field_access(field, operation)

    @api.model
    def fields_get(self, allfields=None, attributes=None):
        res = super().fields_get(allfields=allfields, attributes=attributes)
        if not self._can_manage_courier_secrets():
            for sfield in self._SECRET_FIELDS:
                res.pop(sfield, None)
        return res

    def _read_format(self, fnames, load='_classic_read'):
        if not self._can_manage_courier_secrets():
            if any(f in self._SECRET_FIELDS for f in (fnames or ())):
                raise AccessError(_('RC-4: Courier API credentials are restricted strictly to Operational Owners.'))
        rows = super()._read_format(fnames, load=load)
        for row in rows:
            for sfield in self._SECRET_FIELDS:
                if sfield in row and row[sfield]:
                    row[sfield] = mask_secret_value(row[sfield])
        return rows

    def read(self, fields=None, load='_classic_read'):
        if not self._can_manage_courier_secrets():
            if fields is not None and any(f in self._SECRET_FIELDS for f in fields):
                raise AccessError(_('RC-4: Courier API credentials are restricted strictly to Operational Owners.'))
            if fields is None:
                fields = [
                    fname for fname, fld in self._fields.items()
                    if fname not in self._SECRET_FIELDS and self._has_field_access(fld, 'read')
                ]
        rows = super().read(fields=fields, load=load)
        # Even for Owner UI reads, mask persisted secret values so raw tokens never echo over RPC!
        for row in rows:
            for sfield in self._SECRET_FIELDS:
                if sfield in row and row[sfield]:
                    row[sfield] = mask_secret_value(row[sfield])
        return rows

    def export_data(self, fields_to_export):
        if not self.env.su:
            for spec in (fields_to_export or ()):
                root = self._extract_courier_secret_root(str(spec).split('/', 1)[0])
                if root in self._SECRET_FIELDS:
                    raise AccessError(_('RC-4: Exporting courier API secret fields is forbidden.'))
        return super().export_data(fields_to_export)

    @api.model
    @api.private
    def _extract_courier_secret_root(self, spec):
        if not spec or not isinstance(spec, str):
            return ''
        return spec.split(':', 1)[0].split('.', 1)[0].strip()

    @api.model
    @api.private
    def _check_courier_domain_no_secrets(self, domain):
        if not domain or self.env.su:
            return
        if hasattr(domain, 'iter_conditions'):
            for cond in domain.iter_conditions():
                if self._extract_courier_secret_root(getattr(cond, 'field_expr', '')) in self._SECRET_FIELDS:
                    raise AccessError(_('RC-4: Searching or filtering on courier secret fields is forbidden.'))
            return
        stack = list(domain) if isinstance(domain, (list, tuple)) else [domain]
        while stack:
            item = stack.pop()
            if hasattr(item, 'iter_conditions'):
                for cond in item.iter_conditions():
                    if self._extract_courier_secret_root(getattr(cond, 'field_expr', '')) in self._SECRET_FIELDS:
                        raise AccessError(_('RC-4: Searching or filtering on courier secret fields is forbidden.'))
            elif isinstance(item, (list, tuple)):
                if len(item) >= 3 and isinstance(item[0], str):
                    if self._extract_courier_secret_root(item[0]) in self._SECRET_FIELDS:
                        raise AccessError(_('RC-4: Searching or filtering on courier secret fields is forbidden.'))
                else:
                    stack.extend(item)

    @api.model
    @api.private
    def _check_courier_order_no_secrets(self, order):
        if not order or self.env.su or not isinstance(order, str):
            return
        for part in order.split(','):
            col = self._extract_courier_secret_root(part.strip().split(' ', 1)[0])
            if col in self._SECRET_FIELDS:
                raise AccessError(_('RC-4: Ordering by courier secret fields is forbidden.'))

    @api.model
    def _search(self, domain, offset=0, limit=None, order=None, *, active_test=True, bypass_access=False):
        if not bypass_access and not self.env.su:
            self._check_courier_domain_no_secrets(domain)
            self._check_courier_order_no_secrets(order)
        return super()._search(
            domain, offset=offset, limit=limit, order=order, active_test=active_test, bypass_access=bypass_access
        )

    @api.model
    @api.private
    def _check_courier_group_specs_no_secrets(self, domain=(), groupby=(), aggregates=(), having=(), order=None):
        if self.env.su:
            return
        self._check_courier_domain_no_secrets(domain)
        self._check_courier_order_no_secrets(order)
        for spec in tuple(groupby or ()) + tuple(aggregates or ()):
            if self._extract_courier_secret_root(spec) in self._SECRET_FIELDS:
                raise AccessError(_('RC-4: Grouping or aggregating courier secret fields is forbidden.'))
        if having:
            if hasattr(having, 'iter_conditions'):
                for cond in having.iter_conditions():
                    if self._extract_courier_secret_root(getattr(cond, 'field_expr', '')) in self._SECRET_FIELDS:
                        raise AccessError(_('RC-4: Filtering aggregates on courier secret fields is forbidden.'))
            else:
                for hv in (having if isinstance(having, (list, tuple)) else [having]):
                    if isinstance(hv, (list, tuple)) and len(hv) >= 1 and isinstance(hv[0], str):
                        if self._extract_courier_secret_root(hv[0]) in self._SECRET_FIELDS:
                            raise AccessError(_('RC-4: Filtering aggregates on courier secret fields is forbidden.'))

    @api.model
    def _read_group(self, domain, groupby=(), aggregates=(), having=(), offset=0, limit=None, order=None):
        self._check_courier_group_specs_no_secrets(
            domain=domain, groupby=groupby, aggregates=aggregates, having=having, order=order
        )
        return super()._read_group(
            domain, groupby=groupby, aggregates=aggregates, having=having, offset=offset, limit=limit, order=order
        )

    @api.model
    def formatted_read_group(self, domain, groupby=(), aggregates=(), having=(), offset=0, limit=None, order=None):
        self._check_courier_group_specs_no_secrets(
            domain=domain, groupby=groupby, aggregates=aggregates, having=having, order=order
        )
        return super().formatted_read_group(
            domain, groupby=groupby, aggregates=aggregates, having=having, offset=offset, limit=limit, order=order
        )

    @api.model
    def formatted_read_grouping_sets(
        self, domain, grouping_sets=(), aggregates=(), *, having=(), offset=0, limit=None, order=None
    ):
        flat_groupby = [spec for gs in (grouping_sets or ()) for spec in gs]
        self._check_courier_group_specs_no_secrets(
            domain=domain, groupby=flat_groupby, aggregates=aggregates, having=having, order=order
        )
        return super().formatted_read_grouping_sets(
            domain, grouping_sets=grouping_sets, aggregates=aggregates, having=having, offset=offset, limit=limit, order=order
        )

    @api.private
    def _get_raw_credentials(self, _token=None):
        """Internal-only secret accessor guarded by module-private _SECRET_READ_TOKEN."""
        self.ensure_one()
        if _token is not _SECRET_READ_TOKEN:
            raise AccessError(_('Unauthorized courier credential access refused.'))
        self.env.cr.execute(
            'SELECT api_id_secret, api_token_secret, webhook_secret FROM alter3d_courier_account WHERE id = %s',
            (self.id,),
        )
        row = self.env.cr.fetchone() or (None, None, None)
        return {
            'api_id': row[0] or '',
            'api_token': row[1] or '',
            'webhook_secret': row[2] or '',
        }

    @api.constrains('transport_mode', 'live_authorized', 'default_cod_fee_pct', 'default_cod_fee_flat_dzd', 'default_retour_fee_dzd')
    def _check_account_configuration(self):
        for rec in self.sudo():
            if rec.default_cod_fee_pct < 0.0 or rec.default_cod_fee_pct > 50.0:
                raise ValidationError(_('Default COD fee percentage must be between 0% and 50%.'))
            if rec.default_cod_fee_flat_dzd < 0.0 or rec.default_retour_fee_dzd < 0.0:
                raise ValidationError(_('Default COD and Retour fees cannot be negative.'))
            if rec.transport_mode == 'live':
                creds = rec._get_raw_credentials(_token=_SECRET_READ_TOKEN)
                if not rec.live_authorized or not creds['api_id'].strip() or not creds['api_token'].strip():
                    raise ValidationError(_(
                        'INT-01: Switching courier transport to Live requires Operational Owner authorization '
                        'and configured API ID + API Token.'
                    ))

    @api.model
    @api.private
    def _assert_account_config_editor(self, company_id, touching_secrets_or_live=False):
        if not self.env.registry.ready or self.env.su or self.env.uid == SUPERUSER_ID:
            return True
        if touching_secrets_or_live:
            self.env['alter3d.security.settings']._assert_operational_owner(company_id)
            return True
        user = self.env.user
        if not user or not user.active or company_id not in user.company_ids.ids or company_id not in self.env.companies.ids:
            raise AccessError(_('User is not granted access to the courier account owning company.'))
        if not (
            user.has_group('alter3d_security.group_alter3d_owner')
            or user.has_group('alter3d_security.group_alter3d_manager')
        ):
            raise AccessError(_('Only Operational Owners or Managers may create or edit courier accounts.'))
        return True

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            cid = vals.get('company_id') or self.env.company.id
            touching_sec = bool(
                (self._SECRET_FIELDS & set(vals))
                or vals.get('transport_mode') == 'live'
                or vals.get('live_authorized')
            )
            self._assert_account_config_editor(cid, touching_secrets_or_live=touching_sec)
            if vals.get('courier_code') and not vals.get('api_base_url'):
                vals['api_base_url'] = COURIER_DEFAULT_URLS.get(vals['courier_code'], '')
        records = super().create(vals_list)
        if self.env.registry.ready:
            for rec, vals in zip(records, vals_list):
                if self._SECRET_FIELDS & set(vals):
                    self.env['alter3d.audit.log'].log_event(
                        company=rec.company_id,
                        event_code='COURIER_CREDENTIALS_CONFIGURED',
                        summary=f'Courier credentials updated on {rec.name}',
                        res_model=rec._name,
                        res_id=rec.id,
                        details={
                            'courier_code': rec.courier_code,
                            'transport_mode': rec.transport_mode,
                            'has_live_credentials': bool(rec.has_live_credentials),
                        },
                    )
        return records

    def write(self, vals):
        wvals = dict(vals)
        # Ignore masked placeholder round-trips from form edits
        for sfield in self._SECRET_FIELDS:
            if sfield in wvals and isinstance(wvals[sfield], str) and wvals[sfield].startswith('••••'):
                wvals.pop(sfield)
        touching_sec = bool(
            (self._SECRET_FIELDS & set(wvals))
            or 'transport_mode' in wvals
            or 'live_authorized' in wvals
        )
        for rec in self:
            cid = wvals.get('company_id') or rec.company_id.id
            self._assert_account_config_editor(cid, touching_secrets_or_live=touching_sec)
        res = super().write(wvals)
        if self.env.registry.ready and (self._SECRET_FIELDS & set(wvals)):
            for rec in self:
                self.env['alter3d.audit.log'].log_event(
                    company=rec.company_id,
                    event_code='COURIER_CREDENTIALS_UPDATED',
                    summary=f'Courier credentials rotated on {rec.name}',
                    res_model=rec._name,
                    res_id=rec.id,
                    details={
                        'courier_code': rec.courier_code,
                        'transport_mode': rec.transport_mode,
                        'has_live_credentials': bool(rec.has_live_credentials),
                    },
                )
        return res

    def action_seed_58_wilaya_tariffs(self):
        """P12-02 & P12-05: Populate or refresh all 58 Algerian Wilaya Home vs Stop-Desk tariffs."""
        Wilaya = self.env['alter3d.dz.wilaya'].sudo()
        Tariff = self.env['alter3d.courier.tariff'].sudo()
        all_wilayas = Wilaya.search([], order='code_num asc')
        for account in self:
            self._assert_account_config_editor(account.company_id.id, touching_secrets_or_live=False)
            existing_by_wilaya = {
                t.wilaya_id.id: t
                for t in Tariff.search([
                    ('courier_account_id', '=', account.id),
                    ('commune_id', '=', False),
                ])
            }
            to_create = []
            # Slight deterministic rate profile per courier while keeping editable rates
            multiplier = 1.0 if account.courier_code == 'yalidine' else (0.95 if account.courier_code == 'zr_express' else 0.90)
            for wilaya in all_wilayas:
                if wilaya.id in existing_by_wilaya:
                    continue
                to_create.append({
                    'courier_account_id': account.id,
                    'wilaya_id': wilaya.id,
                    'home_fee_dzd': round(float(wilaya.default_home_fee_dzd) * multiplier, 2),
                    'stop_desk_fee_dzd': round(float(wilaya.default_stop_desk_fee_dzd) * multiplier, 2),
                    'stop_desk_supported': bool(wilaya.has_stop_desk),
                    'retour_fee_dzd': float(wilaya.default_retour_fee_dzd),
                    'cod_fee_pct': float(account.default_cod_fee_pct),
                    'transit_days_est': int(wilaya.transit_days_est or 2),
                })
            if to_create:
                Tariff.create(to_create)
        return True

    @api.private
    def _sync_yalidine_env_secrets_if_available(self, activate_live=False, env_paths=None):
        """Sync real YALIDINE_API_ID & YALIDINE_API_TOKEN from yalidine.env (strictly skipped under test_enable)."""
        if odoo.tools.config.get('test_enable'):
            return {'synced': False, 'skipped': True, 'reason': 'test_enable', 'updated_count': 0}

        if not self.env.su and self.env.uid != SUPERUSER_ID:
            target_cos = self.mapped('company_id') if self else self.env.company
            for co in target_cos:
                self.env['alter3d.security.settings']._assert_operational_owner(co)
            env_paths = None

        env_creds = _parse_yalidine_secrets_env_file(env_paths=env_paths)
        api_id = (env_creds.get('api_id') or '').strip()
        api_token = (env_creds.get('api_token') or '').strip()
        if not api_id or not api_token:
            return {'synced': False, 'skipped': False, 'reason': 'missing_credentials', 'updated_count': 0}

        targets = (
            self.sudo().filtered(lambda a: a.courier_code == 'yalidine')
            if self
            else self.sudo().search([('courier_code', '=', 'yalidine'), ('active', '=', True)])
        )
        updated = 0
        for acc in targets:
            upd = {
                'api_id_secret': api_id,
                'api_token_secret': api_token,
            }
            if env_creds.get('webhook_secret'):
                upd['webhook_secret'] = env_creds['webhook_secret']
            if env_creds.get('api_base_url'):
                upd['api_base_url'] = env_creds['api_base_url']
            if activate_live:
                upd['live_authorized'] = True
                upd['transport_mode'] = 'live'
            super(Alter3dCourierAccount, acc).write(upd)
            updated += 1
            if self.env.registry.ready:
                self.env['alter3d.audit.log'].log_event(
                    company=acc.company_id,
                    event_code='COURIER_ENV_SECRETS_SYNCED',
                    summary=f'Yalidine credentials loaded from environment file on {acc.name}',
                    res_model=acc._name,
                    res_id=acc.id,
                    details={
                        'courier_code': 'yalidine',
                        'transport_mode': acc.transport_mode,
                        'has_live_credentials': True,
                    },
                )
        return {'synced': updated > 0, 'skipped': False, 'reason': 'ok' if updated else 'no_yalidine_account', 'updated_count': updated}

    def action_load_yalidine_secrets_env(self):
        """Owner 1-click button loading /run/alter3d-secrets/yalidine.env or secrets/yalidine.env.

        Scoped strictly to the selected accounts: an empty selection must never fall back to every company.
        """
        if not self:
            raise ValidationError(_('Veuillez sélectionner un compte transporteur.'))
        for co in self.mapped('company_id'):
            self.env['alter3d.security.settings']._assert_operational_owner(co)
        if odoo.tools.config.get('test_enable'):
            return {'skipped': True, 'reason': 'test_enable', 'updated_count': 0}
        res = self._sync_yalidine_env_secrets_if_available(activate_live=False)
        if not res.get('synced'):
            raise ValidationError(_(
                'Impossible de charger les identifiants Yalidine : vérifiez /run/alter3d-secrets/yalidine.env '
                'ou secrets/yalidine.env (YALIDINE_API_ID et YALIDINE_API_TOKEN requis).'
            ))
        return True

    @api.private
    def _quote_tariff_for_destination(self, wilaya, delivery_type='home', commune=False, cod_amount_dzd=0.0):
        """P12-05: Compute Home vs Stop-Desk shipping fee, COD fee, and retour fee."""
        self.ensure_one()
        if not wilaya:
            return {
                'shipping_fee_dzd': 0.0,
                'cod_fee_dzd': 0.0,
                'retour_fee_dzd': float(self.default_retour_fee_dzd or 0.0),
                'stop_desk_supported': True,
            }
        Tariff = self.env['alter3d.courier.tariff'].sudo()
        rule = False
        if commune:
            rule = Tariff.search([
                ('courier_account_id', '=', self.id),
                ('wilaya_id', '=', wilaya.id),
                ('commune_id', '=', commune.id),
            ], limit=1)
        if not rule:
            rule = Tariff.search([
                ('courier_account_id', '=', self.id),
                ('wilaya_id', '=', wilaya.id),
                ('commune_id', '=', False),
            ], limit=1)

        if rule:
            stop_ok = bool(rule.stop_desk_supported)
            ship_fee = float(rule.stop_desk_fee_dzd if delivery_type == 'stop_desk' else rule.home_fee_dzd)
            retour_fee = float(rule.retour_fee_dzd)
            cod_pct = float(rule.cod_fee_pct)
        else:
            stop_ok = bool(wilaya.has_stop_desk)
            ship_fee = float(wilaya.default_stop_desk_fee_dzd if delivery_type == 'stop_desk' else wilaya.default_home_fee_dzd)
            retour_fee = float(wilaya.default_retour_fee_dzd or self.default_retour_fee_dzd or 0.0)
            cod_pct = float(self.default_cod_fee_pct or 0.0)

        cod_base = max(0.0, float(cod_amount_dzd or 0.0))
        cod_fee = 0.0
        if cod_base > 0.0:
            cod_fee = max(
                float(self.default_cod_fee_flat_dzd or 0.0),
                round(cod_base * (cod_pct / 100.0), 2),
            )
        return {
            'shipping_fee_dzd': round(ship_fee, 2),
            'cod_fee_dzd': round(cod_fee, 2),
            'retour_fee_dzd': round(retour_fee, 2),
            'stop_desk_supported': stop_ok,
        }


class Alter3dCourierTariff(models.Model):
    """P12-05: Company-scoped per-Wilaya / per-Commune Home vs Stop-Desk shipping tariff line."""

    _name = 'alter3d.courier.tariff'
    _description = 'ALTER3D Courier Wilaya Tariff'
    _inherit = ['alter3d.company.validator.mixin']
    _check_company_auto = True
    _order = 'wilaya_code asc, commune_id asc, id asc'

    courier_account_id = fields.Many2one(
        'alter3d.courier.account',
        string='Courier Account',
        required=True,
        index=True,
        ondelete='cascade',
    )
    company_id = fields.Many2one(
        'res.company',
        string='Company',
        related='courier_account_id.company_id',
        store=True,
        readonly=True,
        index=True,
    )
    currency_id = fields.Many2one(
        'res.currency',
        related='courier_account_id.currency_id',
        store=True,
        readonly=True,
    )
    wilaya_id = fields.Many2one(
        'alter3d.dz.wilaya',
        string='Wilaya (01-58)',
        required=True,
        index=True,
        ondelete='restrict',
    )
    wilaya_code = fields.Char(related='wilaya_id.code', store=True, readonly=True, index=True)
    commune_id = fields.Many2one(
        'alter3d.dz.commune',
        string='Specific Commune (Optional)',
        domain="[('wilaya_id', '=', wilaya_id)]",
        ondelete='restrict',
    )
    stop_desk_supported = fields.Boolean(string='Stop-Desk Available', default=True)
    home_fee_dzd = fields.Monetary(string='Home Delivery Fee (DA)', currency_field='currency_id', required=True, default=600.0)
    stop_desk_fee_dzd = fields.Monetary(string='Stop-Desk Fee (DA)', currency_field='currency_id', required=True, default=400.0)
    retour_fee_dzd = fields.Monetary(string='Retour Fee (DA)', currency_field='currency_id', required=True, default=250.0)
    cod_fee_pct = fields.Float(string='COD Fee (%)', digits=(6, 2), default=1.0)
    transit_days_est = fields.Integer(string='Est. Transit Days', default=2)

    _account_wilaya_commune_uniq = models.Constraint(
        'unique(courier_account_id, wilaya_id, commune_id)',
        'Only one tariff rule may exist per Courier Account, Wilaya, and Commune.',
    )

    @api.constrains('home_fee_dzd', 'stop_desk_fee_dzd', 'retour_fee_dzd', 'cod_fee_pct', 'commune_id', 'wilaya_id')
    def _check_tariff_values(self):
        for rec in self:
            if rec.home_fee_dzd < 0 or rec.stop_desk_fee_dzd < 0 or rec.retour_fee_dzd < 0 or rec.cod_fee_pct < 0:
                raise ValidationError(_('Tariff fees and percentages cannot be negative.'))
            if rec.commune_id and rec.commune_id.wilaya_id != rec.wilaya_id:
                raise ValidationError(_('Selected Commune must belong to the selected Wilaya.'))
