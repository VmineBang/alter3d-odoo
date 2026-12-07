import base64
import pathlib

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, ValidationError

_SYNTHETIC_ALLOWED_DBS = frozenset({'alter3d_dev', 'alter3d_test'})
_BRAND_LOGO_PNG_PATH = pathlib.Path(__file__).resolve().parent.parent / 'static' / 'brand' / 'company_logo.png'


class ResCompany(models.Model):
    """Extend res.company with ALTER3D fiscal mode (FIN-02) and Alter 3D Print brand header metadata."""

    _inherit = 'res.company'

    alter3d_fiscal_mode = fields.Selection(
        selection=[
            ('standard_private', 'Standard / Off-Books (Bon Simplifié)'),
            ('official_ifu', 'Official — IFU / Auto-Entrepreneur'),
            ('official_reel', 'Official — Régime Réel (TVA)'),
        ],
        string='ALTER3D Fiscal Mode',
        default='standard_private',
        required=True,
        tracking=True,
        help=(
            'FIN-02: Defaults to Standard / Off-Books (Bon Simplifié, 0% TVA default, '
            'zero mandatory RC/NIF/NIS fiscal blockers). Switch to Official IFU or '
            'Régime Réel when ready for statutory fiscal output.'
        ),
    )

    alter3d_is_candle_company = fields.Boolean(
        string='Atelier Bougies (Layl)',
        default=False,
        copy=False,
        help='Only companies flagged here may sell candle catalog items. Set by the Owner or a system administrator, never inferred from the company name.',
    )

    def write(self, vals):
        if 'alter3d_is_candle_company' in vals and self.env.registry.ready and not self.env.su:
            user = self.env.user
            if not (user.has_group('base.group_system') or user.has_group('alter3d_security.group_alter3d_owner')):
                raise AccessError(_('Seul le Propriétaire ou un administrateur système peut désigner l’atelier bougies.'))
        return super().write(vals)

    # Official 02-cobalt-matte Alter 3D Print Brand & Document Header Metadata
    alter3d_brand_slogan = fields.Char(
        string='Brand Slogan (EN)',
        default='A different way to make it.',
    )
    alter3d_brand_slogan_fr = fields.Char(
        string='Brand Slogan (FR)',
        default='Vous l’imaginez. On le fabrique.',
    )
    alter3d_brand_tagline_fr = fields.Char(
        string='Brand Tagline (FR)',
        default='Impression 3D · Pièces mécaniques sur mesure',
    )
    alter3d_contact_phone_1 = fields.Char(
        string='Primary Contact Phone',
        default='07 70 00 00 01',
    )
    alter3d_contact_email_1 = fields.Char(
        string='Primary Contact Email',
        default='contact@alter3dprint.com',
    )
    alter3d_contact_phone_2 = fields.Char(
        string='Workshop / Secondary Phone',
        default='05 40 00 00 02',
    )
    alter3d_contact_email_2 = fields.Char(
        string='Workshop / Secondary Email',
        default='atelier@alter3dprint.com',
    )
    alter3d_cofounder_1_name = fields.Char(
        string='Co-Founder 1',
        default='Chamil AMINE',
    )
    alter3d_cofounder_2_name = fields.Char(
        string='Co-Founder 2',
        default='Cherouat Chahine',
    )

    @api.model
    @api.private
    def _apply_alter3d_brand_defaults(self):
        """Ensure primary & synthetic Alter 3D Print companies carry approved Cobalt Matte brand defaults on install & upgrade."""
        logo_b64 = False
        if _BRAND_LOGO_PNG_PATH.is_file():
            logo_b64 = base64.b64encode(_BRAND_LOGO_PNG_PATH.read_bytes()).decode('ascii')

        main_co = self.env.ref('base.main_company', raise_if_not_found=False)
        synth_co = self.env.ref('alter3d_core.company_alter_3d_print_synthetic', raise_if_not_found=False)
        all_cos = self.sudo().with_context(active_test=False).search([], order='id asc')

        # Prioritize renaming an existing 'Alter Studio' / non-synthetic company (e.g. dev DB id=2)
        # over renaming Odoo's default base.main_company ('My Company'), preventing res_company_name_uniq collisions.
        ordered_cos = []
        if synth_co and synth_co in all_cos:
            ordered_cos.append(synth_co)
        for co in all_cos:
            if co not in ordered_cos:
                ordered_cos.append(co)

        taken_names = {(c.name or '').strip().lower(): c.id for c in all_cos if c.name}
        legacy_company_names = frozenset({
            '',
            'my company',
            'my company (san francisco)',
            'yourcompany',
            'alter studio',
            'alter studio (synthetic)',
        })
        legacy_site_markers = ('alterstudio', 'example.com', 'yourcompany', 'odoo.com', 'localhost')
        legacy_email_exact = frozenset({'info@yourcompany.com', 'info@mycompany.com', 'admin@example.com'})

        for co in ordered_cos:
            name_low = (co.name or '').strip().lower()
            if 'layl' in name_low or 'candle' in name_low:
                layl_vals = {}
                if not co.alter3d_brand_slogan_fr or 'on le fabrique' in (co.alter3d_brand_slogan_fr or '').lower():
                    layl_vals['alter3d_brand_slogan_fr'] = 'Nuit et cire.'
                if 'alterstudio' in (co.alter3d_contact_email_1 or '').lower() or 'alter3dprint' in (co.alter3d_contact_email_1 or '').lower():
                    layl_vals['alter3d_contact_email_1'] = 'contact@layl.dz'
                if 'alterstudio' in (co.alter3d_contact_email_2 or '').lower() or 'alter3dprint' in (co.alter3d_contact_email_2 or '').lower():
                    layl_vals['alter3d_contact_email_2'] = 'atelier@layl.dz'
                if layl_vals:
                    co.write(layl_vals)
                continue
            is_main = bool(main_co and co.id == main_co.id)
            is_synth = bool(synth_co and co.id == synth_co.id)
            is_legacy_studio = 'alter studio' in name_low
            if not (is_main or is_synth or is_legacy_studio):
                continue
            vals = {}
            # SEC13-R16-M1: Only seed/migrate empty or known legacy/placeholder defaults.
            # Never overwrite an owner-entered legal name (e.g. SARL ALTER 3D PRINT), custom logo, domain, email, or slogan.
            wants_brand_name = (
                is_legacy_studio
                or (is_main and name_low in legacy_company_names)
                or (is_synth and name_low in legacy_company_names and '(synthetic)' not in name_low)
            )
            owner_of_brand = taken_names.get('alter 3d print')
            if wants_brand_name and (owner_of_brand is None or owner_of_brand == co.id):
                vals['name'] = 'Alter 3D Print'
                if name_low in taken_names and taken_names[name_low] == co.id:
                    del taken_names[name_low]
                taken_names['alter 3d print'] = co.id
            site_low = (co.website or '').strip().lower()
            if not site_low or any(m in site_low for m in legacy_site_markers):
                vals['website'] = 'https://alter3dprint.com'
            email_low = (co.email or '').strip().lower()
            if not email_low or 'alterstudio' in email_low or email_low in legacy_email_exact:
                local_part = email_low.split('@', 1)[0] if '@' in email_low else ''
                vals['email'] = f'{local_part}@alter3dprint.com' if local_part in ('amine', 'chahine', 'atelier') else 'contact@alter3dprint.com'
            uses_default_logo = bool(getattr(co, 'uses_default_logo', False))
            if logo_b64 and (not co.logo or uses_default_logo or is_legacy_studio):
                vals['logo'] = logo_b64
            slogan_en_low = (co.alter3d_brand_slogan or '').strip().lower()
            if not slogan_en_low or 'layer by layer' in slogan_en_low or 'alter studio' in slogan_en_low:
                vals['alter3d_brand_slogan'] = 'A different way to make it.'
            slogan_fr_low = (co.alter3d_brand_slogan_fr or '').strip().lower()
            if not slogan_fr_low or 'couche' in slogan_fr_low or 'alter studio' in slogan_fr_low:
                vals['alter3d_brand_slogan_fr'] = 'Vous l’imaginez. On le fabrique.'
            for ef, default_email in (
                ('alter3d_contact_email_1', 'contact@alter3dprint.com'),
                ('alter3d_contact_email_2', 'atelier@alter3dprint.com'),
            ):
                cur_e = (getattr(co, ef, '') or '').strip().lower()
                if not cur_e or 'alterstudio' in cur_e or cur_e in legacy_email_exact:
                    lp = cur_e.split('@', 1)[0] if '@' in cur_e else ''
                    vals[ef] = f'{lp}@alter3dprint.com' if lp in ('amine', 'chahine', 'contact', 'atelier') else default_email
            if vals:
                co.write(vals)
        return True

    @api.model
    @api.private
    def _assert_synthetic_db_safe(self, db_name):
        """SEC4-L4: Refuse synthetic fixture seeding unless DB is explicitly synthetic with zero live external lines."""
        if db_name not in _SYNTHETIC_ALLOWED_DBS:
            raise RuntimeError(
                f'SEC4-L4 Refused: synthetic seed scripts may only run on {sorted(_SYNTHETIC_ALLOWED_DBS)}, got {db_name!r}'
            )
        synth_company = self.env.ref('alter3d_core.company_alter_3d_print_synthetic', raise_if_not_found=False)
        marker_flag = self.env['ir.config_parameter'].sudo().get_param('alter3d.synthetic_db_enabled')
        if not synth_company and marker_flag != '1':
            raise RuntimeError(
                'SEC4-L4 Refused: target DB lacks synthetic marker '
                '(alter3d_core.company_alter_3d_print_synthetic or alter3d.synthetic_db_enabled=1).'
            )
        if not synth_company:
            raise RuntimeError('SEC4-L4 Refused: synthetic company alter3d_core.company_alter_3d_print_synthetic is missing.')
        owner = self.env['res.users'].sudo().search(
            [('login', '=', 'owner1.synthetic'), ('active', '=', True)],
            limit=1,
        )
        if not owner:
            raise RuntimeError(
                'SEC4-L4 Refused: synthetic owner user owner1.synthetic is missing (superuser fallback forbidden).'
            )
        for model_name in (
            'alter3d.whatsapp.session',
            'alter3d.courier.account',
            'alter3d.ai.provider',
            'alter3d.ai.voice.engine',
        ):
            if model_name in self.env:
                live_cnt = self.env[model_name].sudo().search_count([
                    ('transport_mode', '=', 'live'),
                    ('live_authorized', '=', True),
                ])
                if live_cnt:
                    raise RuntimeError(
                        f'SEC4-L4 Refused: DB {db_name!r} has {live_cnt} live-authorized {model_name} record(s). '
                        'Never seed synthetic fixtures into a database with live external sessions.'
                    )
        return synth_company, owner

    @api.model
    def rpc_assert_synthetic_capture_safe(self):
        """SEC5-M1 / RC8-N3: Owner/System server-side gate refusing capture on any DB with live sessions or real WA data."""
        if not (
            self.env.su
            or self.env.user.has_group('base.group_system')
            or self.env.user.has_group('alter3d_security.group_alter3d_owner')
        ):
            raise AccessError(self.env._('Only Owners or System Administrators may run the synthetic capture safety check.'))
        db_name = self.env.cr.dbname
        try:
            self._assert_synthetic_db_safe(db_name)
        except RuntimeError as exc:
            raise ValidationError(str(exc)) from exc
        if 'alter3d.whatsapp.message' in self.env:
            real_msg_cnt = self.env['alter3d.whatsapp.message'].sudo().search_count([('is_synthetic', '=', False)])
            if real_msg_cnt:
                raise ValidationError(_(
                    'SEC5-M1 Guard: DB %s contains %d non-synthetic WhatsApp message(s); screenshot capture refused.'
                ) % (db_name, real_msg_cnt))
        if 'alter3d.whatsapp.contact' in self.env:
            real_ct_cnt = self.env['alter3d.whatsapp.contact'].sudo().search_count([('is_synthetic', '=', False)])
            if real_ct_cnt:
                raise ValidationError(_(
                    'SEC5-M1 Guard: DB %s contains %d non-synthetic WhatsApp contact(s); screenshot capture refused.'
                ) % (db_name, real_ct_cnt))
        return {'ok': True, 'db': db_name}
