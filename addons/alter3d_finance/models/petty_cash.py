import base64
import binascii
import os
import re
import zlib

from odoo import Command, SUPERUSER_ID, _, api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError

from odoo.addons.alter3d_security.models.alter3d_security_settings import (
    Alter3dGuardedWorkflowMixin,
    _WORKFLOW_TOKEN,
)

_POSTING_GROUPS = (
    'alter3d_security.group_alter3d_owner',
    'alter3d_security.group_alter3d_finance',
    'alter3d_security.group_alter3d_manager',
)

_ALLOWED_CUSTODY_TYPES_WITH_CATEGORY = (
    'cash_main',
    'petty_cash',
    'ccp',
    'baridimob',
    'bank',
)

SPREAD_MONTHS_SELECTION = [
    ('1', '1 mois (Mensuel)'),
    ('3', '3 mois (Trimestriel)'),
    ('12', '12 mois (Annuel / Kra)'),
]

MAX_RECEIPT_PHOTO_BYTES = 15 * 1024 * 1024  # 15 MB
_FORBIDDEN_RECEIPT_EXTENSIONS = frozenset({
    '.svg', '.svgz', '.html', '.htm', '.xhtml', '.xml', '.js', '.mjs', '.cjs', '.php', '.sh', '.exe', '.bat', '.cmd',
})

MAX_PDF_SCAN_BYTES = 32 * 1024 * 1024  # total decompressed bytes inspected per PDF (zip-bomb cap)
_PDF_ACTIVE_NAME_RE = re.compile(
    rb'/(?:JavaScript|JS|OpenAction|AA|Launch|EmbeddedFiles?|RichMedia)(?![A-Za-z0-9_.+-])', re.IGNORECASE,
)
_PDF_HEX_ESCAPE_RE = re.compile(rb'#([0-9A-Fa-f]{2})')
_PDF_STREAM_START_RE = re.compile(rb'(?<!end)stream(?:\r\n|\n)')
_PDF_UNSCANNABLE_FILTERS = (b'/crypt', b'/lzwdecode', b'/ascii85decode', b'/asciihexdecode', b'/runlengthdecode')


def _pdf_has_active_content(blob):
    """True when a PDF name such as /JavaScript or /OpenAction appears, even when written with #xx escapes."""
    unescaped = _PDF_HEX_ESCAPE_RE.sub(lambda m: bytes([int(m.group(1), 16)]), blob)
    return bool(_PDF_ACTIVE_NAME_RE.search(unescaped))


def _assert_pdf_has_no_active_content(env, raw_bytes):
    """Reject PDFs carrying scripts, launch actions or embedded files, including inside Flate streams (OBJSTM)."""
    active_msg = env._('PDF contenant du script ou une action active refusé pour les reçus de dépenses.')
    if _pdf_has_active_content(raw_bytes):
        raise ValidationError(active_msg)
    budget = MAX_PDF_SCAN_BYTES
    for match in _PDF_STREAM_START_RE.finditer(raw_bytes):
        start = match.end()
        end = raw_bytes.find(b'endstream', start)
        if end == -1:
            raise ValidationError(env._('PDF corrompu : flux non terminé.'))
        header = raw_bytes[max(0, raw_bytes.rfind(b'obj', 0, match.start())):match.start()][-4096:].lower()
        if b'/subtype' in header and b'/image' in header:
            continue
        if any(token in header for token in _PDF_UNSCANNABLE_FILTERS):
            raise ValidationError(env._('PDF refusé : flux chiffré ou encodé de façon non vérifiable.'))
        if b'/flatedecode' not in header and b'/fl' not in header:
            continue
        inflater = zlib.decompressobj()
        try:
            inflated = inflater.decompress(raw_bytes[start:end], budget + 1)
        except zlib.error as exc:
            raise ValidationError(env._('PDF corrompu : flux compressé illisible.')) from exc
        if len(inflated) > budget or inflater.unconsumed_tail:
            raise ValidationError(env._('PDF refusé : contenu décompressé trop volumineux.'))
        budget -= len(inflated)
        if _pdf_has_active_content(inflated):
            raise ValidationError(active_msg)


def _validate_receipt_photo_bytes(env, raw_b64, filename=''):
    """Validate receipt upload strictly as JPEG/PNG/WEBP/PDF <= 15 MB (zero SVG/HTML/JS)."""
    fname = os.path.basename((filename or '').strip())
    if fname:
        _stem, ext = os.path.splitext(fname.lower())
        if ext in _FORBIDDEN_RECEIPT_EXTENSIONS:
            raise ValidationError(env._(
                'Format de reçu interdit (%s). Formats acceptés uniquement : JPEG, PNG, WEBP ou PDF.'
            ) % ext)

    if isinstance(raw_b64, bytes):
        b64_bytes = raw_b64.strip()
    elif isinstance(raw_b64, str):
        b64_bytes = raw_b64.strip().encode('ascii', errors='strict')
    else:
        raise ValidationError(env._('Données de photo/reçu invalides.'))

    if not b64_bytes:
        raise ValidationError(env._('Le fichier photo/reçu est vide.'))

    try:
        raw_bytes = base64.b64decode(b64_bytes, validate=True)
    except (binascii.Error, ValueError):
        try:
            raw_bytes = base64.b64decode(b64_bytes)
        except Exception as exc:
            raise ValidationError(env._('Encodage base64 du reçu invalide.')) from exc

    if not raw_bytes:
        raise ValidationError(env._('Le fichier photo/reçu décodé est vide.'))
    if len(raw_bytes) > MAX_RECEIPT_PHOTO_BYTES:
        raise ValidationError(env._('La taille du reçu dépasse la limite autorisée de 15 Mo.'))

    head_lower = raw_bytes[:4096].lstrip().lower()
    for bad_sig in (b'<svg', b'<!doctype', b'<html', b'<script', b'<?xml'):
        if head_lower.startswith(bad_sig) or bad_sig in head_lower[:512]:
            raise ValidationError(env._(
                'Contenu actif ou vectoriel refusé (SVG/HTML/XML/JS interdit). Chargez une photo JPEG/PNG/WEBP ou un PDF.'
            ))

    if raw_bytes.startswith(b'\xff\xd8\xff'):
        mime, default_ext = 'image/jpeg', '.jpg'
    elif raw_bytes.startswith(b'\x89PNG\r\n\x1a\n'):
        mime, default_ext = 'image/png', '.png'
    elif len(raw_bytes) >= 12 and raw_bytes[:4] == b'RIFF' and raw_bytes[8:12] == b'WEBP':
        mime, default_ext = 'image/webp', '.webp'
    elif raw_bytes.startswith(b'%PDF-'):
        _assert_pdf_has_no_active_content(env, raw_bytes)
        mime, default_ext = 'application/pdf', '.pdf'
    else:
        raise ValidationError(env._(
            'Signature binaire non reconnue. Formats acceptés uniquement : JPEG, PNG, WEBP ou PDF (max 15 Mo).'
        ))

    if not fname:
        fname = f'Recu_Depense{default_ext}'
    elif not os.path.splitext(fname)[1]:
        fname = f'{fname}{default_ext}'

    clean_b64 = base64.b64encode(raw_bytes).decode('ascii')
    return clean_b64, mime, fname


class Alter3dExpenseCategory(models.Model):
    """Pre-seeded Algerian workshop operating expense categories (Kra, Sonelgaz, SEAAL, CNAS/CASNOS, etc.)."""

    _name = 'alter3d.expense.category'
    _description = 'ALTER3D Catégorie de Dépense (Algérie)'
    _order = 'sequence asc, id asc'

    sequence = fields.Integer(default=10)
    code = fields.Char(string='Code', required=True, index=True)
    name = fields.Char(string='Catégorie de dépense', required=True)
    default_spread_months = fields.Selection(
        selection=SPREAD_MONTHS_SELECTION,
        string='Lissage analytique par défaut',
        required=True,
        default='1',
    )
    scf_account_prefix = fields.Char(
        string='Préfixe Compte SCF',
        default='61',
        help='Préfixe du compte de charges SCF suggéré automatiquement (ex. 613 Loyer, 607 Sonelgaz/Eau, 626 Internet).',
    )
    default_description = fields.Char(string='Libellé suggéré')
    active = fields.Boolean(default=True)

    _code_uniq = models.Constraint('unique(code)', 'Le code de catégorie de dépense doit être unique.')

    @api.model
    @api.private
    def _assert_category_editor(self):
        if not self.env.registry.ready or self.env.su or self.env.uid == SUPERUSER_ID:
            return True
        user = self.env.user
        if user and (
            user.has_group('alter3d_security.group_alter3d_owner')
            or user.has_group('alter3d_security.group_alter3d_finance')
        ):
            return True
        raise AccessError(_('Seuls les associés (Owner) ou la Finance peuvent modifier le référentiel des catégories de dépenses.'))

    @api.model_create_multi
    def create(self, vals_list):
        self._assert_category_editor()
        return super().create(vals_list)

    def write(self, vals):
        self._assert_category_editor()
        return super().write(vals)

    def unlink(self):
        self._assert_category_editor()
        return super().unlink()

    @api.private
    def _resolve_default_expense_account(self, company):
        """Return matching Algerian SCF expense account for company, falling back to first expense account."""
        self.ensure_one()
        if not company:
            return self.env['account.account']
        Account = self.env['account.account'].sudo().with_company(company)
        prefix = (self.scf_account_prefix or '').strip()
        if prefix:
            for candidates_prefix in (prefix, prefix[:2]):
                if not candidates_prefix:
                    continue
                acc = Account.search([
                    ('company_ids', 'in', [company.id]),
                    ('account_type', 'in', ('expense', 'expense_depreciation', 'expense_direct_cost')),
                    ('code', '=like', f'{candidates_prefix}%'),
                ], order='code asc, id asc', limit=1)
                if acc:
                    return acc
        return Account.search([
            ('company_ids', 'in', [company.id]),
            ('account_type', 'in', ('expense', 'expense_depreciation', 'expense_direct_cost')),
        ], order='code asc, id asc', limit=1)


class Alter3dPettyCashExpense(models.Model):
    """R-11 & Wave 6: Shop petty cash & categorized company expenses with receipt photo scan & annual smoothing."""

    _name = 'alter3d.petty.cash.expense'
    _description = 'ALTER3D Petty Cash & Workshop Expense'
    _inherit = ['alter3d.guarded.workflow.mixin', 'alter3d.company.validator.mixin', 'mail.thread']
    _check_company_auto = True
    _order = 'date desc, id desc'

    name = fields.Char(string='Reference', required=True, copy=False, default='New', readonly=True)
    company_id = fields.Many2one(
        'res.company', string='Company', required=True, index=True, ondelete='restrict',
        default=lambda self: self.env.company,
    )
    currency_id = fields.Many2one(related='company_id.currency_id', store=True, string='Currency')
    category_id = fields.Many2one(
        'alter3d.expense.category',
        string='Catégorie de charge',
        index=True,
        ondelete='restrict',
    )
    journal_id = fields.Many2one(
        'account.journal', string='Payment / Custody Journal', required=True, check_company=True,
        domain="[('alter3d_custody_type', 'in', ('cash_main', 'petty_cash', 'ccp', 'baridimob', 'bank'))]",
        ondelete='restrict',
    )
    expense_account_id = fields.Many2one(
        'account.account', string='Expense Account', required=True, check_company=True,
        domain="[('account_type', 'in', ('expense', 'expense_direct_cost', 'expense_depreciation'))]",
        ondelete='restrict',
    )
    partner_id = fields.Many2one('res.partner', string='Payee', check_company=True, ondelete='restrict')
    date = fields.Date(string='Date', required=True, default=fields.Date.context_today)
    description = fields.Char(string='Description', required=True)
    receipt_ref = fields.Char(string='Receipt / Ticket Ref')
    amount = fields.Monetary(string='Amount (TTC)', currency_field='currency_id', required=True)
    spread_months = fields.Selection(
        selection=SPREAD_MONTHS_SELECTION,
        string='Lissage analytique',
        required=True,
        default='1',
        help="Permet de lisser une charge trimestrielle (Sonelgaz/Eau) ou annuelle (Kra ta3 l'3am) dans le calcul Fayda Safya.",
    )
    monthly_smoothed_amount_dzd = fields.Monetary(
        string='Montant mensuel lissé (DA)',
        currency_field='currency_id',
        compute='_compute_monthly_smoothed_amount_dzd',
        store=True,
    )
    receipt_photo = fields.Binary(
        string='Photo Facture / Reçu',
        compute='_compute_receipt_photo',
        inverse='_inverse_receipt_photo',
        copy=False,
    )
    receipt_photo_filename = fields.Char(string='Nom du fichier reçu', copy=False)
    receipt_attachment_id = fields.Many2one(
        'ir.attachment',
        string='Pièce jointe Reçu (Privée)',
        readonly=True,
        copy=False,
        check_company=True,
        ondelete='set null',
    )
    state = fields.Selection(
        selection=[('draft', 'Draft'), ('posted', 'Posted'), ('cancelled', 'Cancelled')],
        string='State', required=True, default='draft', readonly=True, tracking=True,
    )
    approved_by = fields.Many2one('res.users', string='Posted By', readonly=True, copy=False, ondelete='restrict')
    approved_at = fields.Datetime(string='Posted At', readonly=True, copy=False)
    move_id = fields.Many2one('account.move', string='Journal Entry', readonly=True, copy=False, ondelete='restrict')
    requires_owner = fields.Boolean(string='Needs Owner', compute='_compute_requires_owner')

    _amount_positive = models.Constraint('CHECK (amount > 0)', 'Petty cash amount must be strictly positive.')

    @api.depends('amount', 'company_id.alter3d_petty_cash_limit')
    def _compute_requires_owner(self):
        for rec in self:
            rec.requires_owner = rec.amount >= rec.company_id.alter3d_petty_cash_limit

    @api.depends('amount', 'spread_months')
    def _compute_monthly_smoothed_amount_dzd(self):
        for rec in self:
            months = max(1, int(rec.spread_months or '1'))
            rec.monthly_smoothed_amount_dzd = round(float(rec.amount or 0.0) / months, 2)

    @api.depends('receipt_attachment_id')
    def _compute_receipt_photo(self):
        bin_size = self.env.context.get('bin_size')
        for rec in self:
            att = rec.receipt_attachment_id
            if not att:
                rec.receipt_photo = False
            else:
                rec.receipt_photo = att.with_context(bin_size=bin_size).sudo().datas

    def _inverse_receipt_photo(self):
        # Handled atomically in create() and write() so magic bytes validate before DB mutation.
        return

    @api.onchange('category_id')
    def _onchange_category_id(self):
        if not self.category_id:
            return
        self.spread_months = self.category_id.default_spread_months or '1'
        if not (self.description or '').strip():
            self.description = self.category_id.default_description or self.category_id.name
        if not self.expense_account_id:
            company = self.company_id or self.env.company
            default_acc = self.category_id._resolve_default_expense_account(company)
            if default_acc:
                self.expense_account_id = default_acc

    @api.onchange('company_id')
    def _onchange_company_id_category_account(self):
        if self.category_id and not self.expense_account_id and self.company_id:
            default_acc = self.category_id._resolve_default_expense_account(self.company_id)
            if default_acc:
                self.expense_account_id = default_acc

    @api.private
    def _save_private_receipt_attachment(self, clean_b64, mime, safe_filename):
        self.ensure_one()
        Attachment = self.env['ir.attachment'].sudo()
        old_att = self.sudo().receipt_attachment_id
        att = Attachment.create({
            'name': safe_filename,
            'type': 'binary',
            'datas': clean_b64,
            'mimetype': mime,
            'res_model': self._name,
            'res_id': self.id,
            'company_id': self.company_id.id,
            'public': False,
            'access_token': False,
        })
        super(Alter3dPettyCashExpense, self.sudo()).write({
            'receipt_attachment_id': att.id,
            'receipt_photo_filename': safe_filename,
        })
        if old_att:
            old_att.unlink()
        return att

    @api.model_create_multi
    def create(self, vals_list):
        seq = self.env['ir.sequence'].sudo()
        prepared = []
        validated_photos = []
        for orig_vals in vals_list:
            vals = dict(orig_vals)
            if 'move_id' in vals or 'receipt_attachment_id' in vals:
                raise AccessError(_('Journal entry and private receipt attachment are set only by server actions.'))
            photo_raw = vals.pop('receipt_photo', None)
            if photo_raw:
                validated_photos.append(
                    _validate_receipt_photo_bytes(self.env, photo_raw, vals.get('receipt_photo_filename') or '')
                )
            else:
                validated_photos.append(None)

            company_id = vals.get('company_id') or self.env.company.id
            company = self.env['res.company'].sudo().browse(company_id)
            if vals.get('category_id'):
                cat = self.env['alter3d.expense.category'].sudo().browse(vals['category_id'])
                if cat.exists():
                    if not (vals.get('description') or '').strip():
                        vals['description'] = cat.default_description or cat.name
                    if not vals.get('spread_months'):
                        vals['spread_months'] = cat.default_spread_months or '1'
                    if not vals.get('expense_account_id'):
                        default_acc = cat._resolve_default_expense_account(company)
                        if default_acc:
                            vals['expense_account_id'] = default_acc.id
            if not vals.get('journal_id'):
                journal = self.env['account.journal'].sudo().search([
                    ('company_id', '=', company.id),
                    ('alter3d_custody_type', '=', 'petty_cash'),
                ], limit=1)
                if journal:
                    vals['journal_id'] = journal.id
            if not vals.get('name') or vals['name'] == 'New':
                vals['name'] = seq.next_by_code('alter3d.petty.cash.expense') or 'PCE/NEW'
            prepared.append(vals)

        records = super().create(prepared)
        for rec, photo_info in zip(records, validated_photos):
            if photo_info:
                rec._save_private_receipt_attachment(*photo_info)
        return records

    def write(self, vals):
        if 'move_id' in vals or 'receipt_attachment_id' in vals:
            raise AccessError(_('Journal entry and private receipt attachment are set only by server actions.'))
        wvals = dict(vals)
        has_photo_key = 'receipt_photo' in wvals
        photo_raw = wvals.pop('receipt_photo', None) if has_photo_key else None
        photo_info = None
        if has_photo_key and photo_raw:
            fname_hint = wvals.get('receipt_photo_filename')
            if not fname_hint and len(self) == 1:
                fname_hint = self.receipt_photo_filename
            photo_info = _validate_receipt_photo_bytes(self.env, photo_raw, fname_hint or '')

        # Run guarded workflow & standard field writes first (enforces draft-only immutability!)
        if has_photo_key and not wvals and any(rec.state != 'draft' for rec in self):
            raise AccessError(_('Approved or cancelled governance records are immutable.'))
        res = super().write(wvals) if wvals else True

        if has_photo_key:
            for rec in self:
                if photo_info:
                    rec._save_private_receipt_attachment(*photo_info)
                else:
                    old_att = rec.sudo().receipt_attachment_id
                    super(Alter3dPettyCashExpense, rec.sudo()).write({
                        'receipt_attachment_id': False,
                        'receipt_photo_filename': False,
                    })
                    if old_att:
                        old_att.unlink()
        return res

    def unlink(self):
        self.check_access('unlink')
        for rec in self:
            rec_sudo = rec.sudo()
            if rec_sudo.name and rec_sudo.name != 'New':
                raise UserError(_(
                    'Suppression interdite : le bon de dépense numéroté (%s) ne peut jamais être supprimé. '
                    'Utilisez « Annuler » pour garder la numérotation sans trou.'
                ) % rec_sudo.name)
        old_atts = self.sudo().mapped('receipt_attachment_id')
        res = super(Alter3dGuardedWorkflowMixin, self).unlink()
        if old_atts:
            old_atts.unlink()
        return res

    @api.model
    def default_get(self, fields_list):
        res = super().default_get(fields_list)
        company = self.env.company
        if 'journal_id' in fields_list and not res.get('journal_id'):
            journal = self.env['account.journal'].sudo().search([
                ('company_id', '=', company.id), ('alter3d_custody_type', '=', 'petty_cash'),
            ], limit=1)
            if journal:
                res['journal_id'] = journal.id
        return res

    @api.private
    def _alter3d_assert_poster(self, rec):
        settings = self.env['alter3d.security.settings']
        if rec.company_id.id not in self.env.companies.ids:
            raise AccessError(_('Company is outside your active companies.'))
        if rec.amount >= rec.company_id.alter3d_petty_cash_limit:
            settings._assert_operational_owner(rec.company_id)
            return
        if self.env.su or not any(self.env.user.has_group(g) for g in _POSTING_GROUPS):
            raise AccessError(_('Only Owner, Finance or Manager can post petty cash expenses.'))

    def action_post(self):
        """Post the expense in one step: Dr expense / Cr custody liquidity account."""
        for rec in self:
            if isinstance(rec.id, int):
                self.env.cr.execute(
                    f'SELECT state FROM {rec._table} WHERE id = %s FOR UPDATE',
                    (rec.id,),
                )
                rec.invalidate_recordset(['state'])
            if rec.state != 'draft':
                raise ValidationError(_('Only draft petty cash expenses can be posted.'))
            self._alter3d_assert_poster(rec)
            if rec.category_id:
                if rec.journal_id.alter3d_custody_type not in _ALLOWED_CUSTODY_TYPES_WITH_CATEGORY:
                    raise ValidationError(_(
                        'Les dépenses de la société doivent utiliser un journal de trésorerie autorisé '
                        '(Caisse principale, Petite caisse, CCP, BaridiMob ou Banque).'
                    ))
            elif rec.journal_id.alter3d_custody_type != 'petty_cash':
                raise ValidationError(_('Petty cash expenses must use the Petty Cash custody journal.'))
            liquidity = rec.journal_id.sudo().default_account_id
            if not liquidity:
                raise ValidationError(_('The selected custody journal has no liquidity account.'))
            partner_id = rec.partner_id.id or False
            move = self.env['account.move'].sudo().with_company(rec.company_id).create({
                'move_type': 'entry',
                'journal_id': rec.journal_id.id,
                'date': rec.date,
                'ref': rec.name,
                'line_ids': [
                    Command.create({
                        'name': rec.description,
                        'account_id': rec.expense_account_id.id,
                        'partner_id': partner_id,
                        'debit': rec.amount,
                        'credit': 0.0,
                    }),
                    Command.create({
                        'name': rec.description,
                        'account_id': liquidity.id,
                        'partner_id': partner_id,
                        'debit': 0.0,
                        'credit': rec.amount,
                    }),
                ],
            })
            move.action_post()
            rec._write_guarded({
                'state': 'posted',
                'approved_by': self.env.user.id,
                'approved_at': fields.Datetime.now(),
                'move_id': move.id,
            }, _token=_WORKFLOW_TOKEN)
            self.env['alter3d.audit.log'].log_event(
                company=rec.company_id,
                event_code='PETTY_CASH_POSTED',
                summary='Petty cash / workshop expense posted',
                res_model=rec._name,
                res_id=rec.id,
                details={
                    'reference': rec.name,
                    'amount': float(rec.amount),
                    'spread_months': rec.spread_months,
                    'monthly_smoothed_amount_dzd': float(rec.monthly_smoothed_amount_dzd),
                    'category': rec.category_id.code or False,
                    'custody_type': rec.journal_id.alter3d_custody_type or False,
                    'owner_required': rec.requires_owner,
                    'move_id': move.id,
                },
            )
        return True

    def action_cancel(self):
        for rec in self:
            if isinstance(rec.id, int):
                self.env.cr.execute(
                    f'SELECT state FROM {rec._table} WHERE id = %s FOR UPDATE',
                    (rec.id,),
                )
                rec.invalidate_recordset(['state'])
            if rec.state != 'draft':
                raise ValidationError(_('Posted petty cash expenses are reversed in accounting, never cancelled here.'))
            rec._write_guarded({'state': 'cancelled'}, _token=_WORKFLOW_TOKEN)
            self.env['alter3d.audit.log'].log_event(
                company=rec.company_id,
                event_code='PETTY_CASH_CANCELLED',
                summary='Petty cash / workshop expense cancelled (numbering kept)',
                res_model=rec._name,
                res_id=rec.id,
                details={'reference': rec.name, 'amount': float(rec.amount)},
            )
        return True
