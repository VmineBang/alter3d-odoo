import hashlib
import json

from odoo import SUPERUSER_ID, _, api, fields, models
from odoo.exceptions import AccessError, ValidationError

from .ai_scrubber import _AI_TOKEN


PROPOSAL_TYPE_SELECTION = [
    ('draft_quotation', 'Draft Customer Quotation (sale.order draft)'),
    ('draft_purchase_request', 'Draft Purchase Request (purchase.order draft)'),
    ('draft_whatsapp_message', 'Draft Transactional WhatsApp Confirmation (R-21)'),
    ('draft_stock_request', 'Draft Internal Stock Request'),
    ('draft_activity_reminder', 'Schedule Staff Follow-Up Activity'),
]

_PROPOSAL_TARGET_MODEL_MAP = {
    'draft_quotation': 'sale.order',
    'draft_purchase_request': 'purchase.order',
    'draft_whatsapp_message': 'alter3d.whatsapp.message',
    'draft_stock_request': 'alter3d.stock.request',
    'draft_activity_reminder': 'mail.activity',
}

_PROPOSAL_APPROVER_GROUPS = {
    'draft_quotation': (
        'alter3d_security.group_alter3d_owner',
        'alter3d_security.group_alter3d_manager',
        'alter3d_security.group_alter3d_sales',
    ),
    'draft_purchase_request': (
        'alter3d_security.group_alter3d_owner',
        'alter3d_security.group_alter3d_manager',
        'alter3d_security.group_alter3d_purchasing',
    ),
    'draft_whatsapp_message': (
        'alter3d_security.group_alter3d_owner',
        'alter3d_security.group_alter3d_manager',
        'alter3d_security.group_alter3d_sales',
        'alter3d_security.group_alter3d_shipping',
    ),
    'draft_stock_request': (
        'alter3d_security.group_alter3d_owner',
        'alter3d_security.group_alter3d_manager',
        'alter3d_security.group_alter3d_warehouse',
    ),
    'draft_activity_reminder': (
        'alter3d_security.group_alter3d_owner',
        'alter3d_security.group_alter3d_manager',
        'alter3d_security.group_alter3d_sales',
        'alter3d_security.group_alter3d_finance',
        'alter3d_security.group_alter3d_warehouse',
        'alter3d_security.group_alter3d_purchasing',
        'alter3d_security.group_alter3d_shipping',
        'alter3d_security.group_alter3d_production',
        'alter3d_security.group_alter3d_printer_operator',
        'alter3d_security.group_alter3d_technician',
    ),
}

# Hard NEVER-ALLOWED models: AI proposals can NEVER mutate posted moves, security, equity, or audit ledgers!
_FORBIDDEN_TARGET_MODELS = frozenset({
    'account.move',
    'account.move.line',
    'account.payment',
    'account.journal',
    'account.account',
    'alter3d.audit.log',
    'alter3d.company.shareholding',
    'alter3d.ownership.event',
    'alter3d.ownership.event.line',
    'alter3d.security.settings',
    'alter3d.ai.provider',
    'alter3d.ai.voice.engine',
    'alter3d.ai.usage.log',
    'res.users',
    'res.groups',
    'ir.rule',
    'ir.model.access',
})

_GUARDED_PROPOSAL_FIELDS = frozenset({
    'state',
    'requested_by',
    'approved_by',
    'approved_at',
    'payload_sha256',
    'executed_model',
    'executed_res_id',
    'execution_result_summary',
    'ai_originated',
})


def _canonical_json_and_sha256(payload_raw):
    if isinstance(payload_raw, str):
        try:
            parsed = json.loads(payload_raw)
        except ValueError:
            raise ValidationError('AI Proposal payload_json must be valid JSON.') from None
    elif isinstance(payload_raw, dict):
        parsed = payload_raw
    else:
        raise ValidationError('AI Proposal payload must be a JSON object.')
    if not isinstance(parsed, dict):
        raise ValidationError('AI Proposal payload JSON root must be an object.')
    canonical = json.dumps(parsed, sort_keys=True, separators=(',', ':'), ensure_ascii=False)
    digest = hashlib.sha256(canonical.encode('utf-8')).hexdigest()
    return parsed, canonical, digest


class Alter3dAiProposal(models.Model):
    """P16-04 & P16-05: Draft-Only AI Mutation Proposal requiring explicit human approval & audit attribution."""

    _name = 'alter3d.ai.proposal'
    _description = 'ALTER3D Draft-Only AI Action Proposal'
    _inherit = [
        'alter3d.workshop.company.guard.mixin',
        'alter3d.company.validator.mixin',
        'mail.thread',
        'mail.activity.mixin',
    ]
    _check_company_auto = True
    _order = 'id desc'

    _alter3d_company_excluded_fields = frozenset({
        'company_id',
        'create_uid',
        'write_uid',
        'requested_by',
        'approved_by',
        'message_ids',
        'message_follower_ids',
        'message_partner_ids',
        'message_main_attachment_id',
        'activity_ids',
        'website_message_ids',
        'rating_ids',
    })

    name = fields.Char(string='Proposal Ref', required=True, copy=False, default='New', readonly=True, tracking=True)
    company_id = fields.Many2one(
        'res.company',
        string='Company',
        required=True,
        index=True,
        ondelete='restrict',
        default=lambda self: self.env.company,
    )
    thread_id = fields.Many2one(
        'alter3d.ai.thread',
        string='Source AI Thread',
        check_company=True,
        index=True,
        ondelete='set null',
    )
    requested_by = fields.Many2one(
        'res.users',
        string='Requested By',
        required=True,
        readonly=True,
        default=lambda self: self.env.user,
        ondelete='restrict',
    )
    ai_originated = fields.Boolean(string='AI Originated', default=True, readonly=True)
    provider_model_ref = fields.Char(
        string='AI Model Attribution',
        required=True,
        default='simulation_local:alter3d-darja-sim-v1',
        readonly=True,
    )
    proposal_type = fields.Selection(
        selection=PROPOSAL_TYPE_SELECTION,
        string='Draft Proposal Type',
        required=True,
        default='draft_quotation',
        index=True,
        tracking=True,
    )
    target_model = fields.Char(string='Target ERP Model', required=True, readonly=True)
    target_res_id = fields.Integer(string='Referenced Record ID', default=0)
    summary = fields.Char(string='Proposed Action Summary', required=True, tracking=True)
    rationale = fields.Text(string='AI Rationale & Context')
    payload_json = fields.Text(string='Canonical Draft Payload (JSON)', required=True)
    payload_sha256 = fields.Char(string='Payload SHA-256 Binding', size=64, readonly=True, copy=False)
    idempotency_key = fields.Char(string='Idempotency Key', required=True, copy=False, index=True)

    state = fields.Selection(
        selection=[
            ('draft', 'Draft — Pending Human Approval'),
            ('approved_executed', 'Approved & Executed'),
            ('rejected', 'Rejected by Human'),
            ('cancelled', 'Cancelled'),
        ],
        string='State',
        required=True,
        default='draft',
        readonly=True,
        index=True,
        tracking=True,
    )
    approved_by = fields.Many2one('res.users', string='Human Approver', readonly=True, copy=False, ondelete='restrict')
    approved_at = fields.Datetime(string='Approved / Decided At', readonly=True, copy=False)
    decision_note = fields.Char(string='Human Decision Note')

    executed_model = fields.Char(string='Executed Target Model', readonly=True, copy=False)
    executed_res_id = fields.Integer(string='Executed Target Record ID', readonly=True, copy=False)
    execution_result_summary = fields.Text(string='Execution Result', readonly=True, copy=False)

    _company_idem_uniq = models.Constraint(
        'unique(company_id, idempotency_key)',
        'AI Proposal idempotency key must be unique per company.',
    )

    @api.private
    def _write_guarded(self, vals, _token=None):
        """Module-private _AI_TOKEN transition writer (RC-2; refuses forged tokens)."""
        if _token is not _AI_TOKEN:
            raise AccessError(_('Unauthorized AI proposal state transition refused (RC-2).'))
        return super(Alter3dAiProposal, self.sudo()).write(vals)

    @api.private
    def _write_ai_guarded(self, vals, _token=None):
        return self._write_guarded(vals, _token=_token)

    @api.model
    @api.private
    def _validate_proposal_safety(self, vals):
        ptype = vals.get('proposal_type') or 'draft_quotation'
        if ptype not in _PROPOSAL_TARGET_MODEL_MAP:
            raise ValidationError(_('Unsupported or forbidden AI proposal type: %s') % ptype)
        expected_model = _PROPOSAL_TARGET_MODEL_MAP[ptype]
        tmodel = (vals.get('target_model') or expected_model).strip()
        if tmodel in _FORBIDDEN_TARGET_MODELS or tmodel != expected_model:
            raise ValidationError(_(
                'P16-05: AI proposals cannot target restricted or posted accounting model "%s".'
            ) % tmodel)
        parsed, canonical, digest = _canonical_json_and_sha256(vals.get('payload_json') or '{}')
        # Block any attempt inside payload_json to touch account.move / posted moves / promo WhatsApp
        for forbidden_key in ('account.move', 'account.payment', 'alter3d.audit.log', 'res.users'):
            if str(parsed.get('res_model') or '').strip() == forbidden_key:
                raise ValidationError(_('P16-05: AI proposals may never target %s.') % forbidden_key)
        if parsed.get('is_promotional') or parsed.get('is_broadcast'):
            raise ValidationError(_('R-21: AI proposals may never propose promotional or broadcast WhatsApp messages.'))
        if str(parsed.get('state') or '').strip().lower() in ('posted', 'sale', 'purchase', 'done', 'approved'):
            raise ValidationError(_('P16-04: AI proposals are strictly Draft-Only and cannot auto-post or auto-confirm records.'))
        return expected_model, canonical, digest

    @api.model_create_multi
    def create(self, vals_list):
        seq = self.env['ir.sequence'].sudo()
        scrubber = self.env['alter3d.ai.scrubber']
        prepared = []
        for vals in vals_list:
            if not self.env.su:
                if vals.get('requested_by') and int(vals['requested_by']) != self.env.uid:
                    raise AccessError(_('P16-04: Forging requested_by on AI proposal creation is forbidden.'))
                if vals.get('state') not in (None, 'draft'):
                    raise AccessError(_('Direct creation of AI proposals in non-draft state is forbidden (RC-2).'))
                if any(vals.get(f) for f in ('approved_by', 'approved_at', 'executed_model', 'executed_res_id')):
                    raise AccessError(_('Direct assignment of AI approval or execution metadata is forbidden (RC-2).'))
            expected_model, canonical, digest = self._validate_proposal_safety(vals)
            row = dict(vals)
            if not self.env.su:
                row['requested_by'] = self.env.uid
            if not row.get('name') or row['name'] == 'New':
                row['name'] = seq.next_by_code('alter3d.ai.proposal') or 'AIP/NEW'
            row['target_model'] = expected_model
            row['payload_json'] = canonical
            row['payload_sha256'] = digest
            row['ai_originated'] = True
            row['summary'] = scrubber._sanitize_for_log(row.get('summary') or row['proposal_type'])
            if not row.get('idempotency_key'):
                row['idempotency_key'] = f"AIP-{row.get('company_id') or self.env.company.id}-{row['name']}-{digest[:10]}"
            prepared.append(row)

        with self.env.cr.savepoint():
            records = super().create(prepared)
            for rec in records:
                self.env['alter3d.audit.log'].log_event(
                    company=rec.company_id,
                    event_code='AI_PROPOSAL_CREATED',
                    summary=f'AI draft proposal {rec.name} ({rec.proposal_type}) created',
                    res_model=rec._name,
                    res_id=rec.id,
                    details={
                        'proposal_ref': rec.name,
                        'proposal_type': rec.proposal_type,
                        'target_model': rec.target_model,
                        'payload_sha256': rec.payload_sha256,
                        'ai_originated': True,
                        'provider_model_ref': rec.provider_model_ref,
                    },
                )
            return records

    def write(self, vals):
        if _GUARDED_PROPOSAL_FIELDS & set(vals):
            raise AccessError(_(
                'Direct modification of AI proposal state, approval, or execution metadata is forbidden (RC-2).'
            ))
        non_chatter = set(vals.keys()) - {'message_follower_ids', 'message_ids', 'activity_ids', 'message_main_attachment_id'}
        if non_chatter and any(rec.state != 'draft' for rec in self.sudo()):
            raise AccessError(_('Decided or executed AI proposals are immutable audit records.'))
        if 'payload_json' in vals or 'proposal_type' in vals or 'target_model' in vals:
            raise AccessError(_('AI proposal payload is immutable after creation; cancel and create a new proposal instead.'))
        return super().write(vals)

    def unlink(self):
        if any(rec.state != 'draft' for rec in self.sudo()):
            raise AccessError(_('Decided or executed AI proposals cannot be deleted.'))
        return super().unlink()

    @api.private
    def _assert_human_approver(self):
        """P16-04 / P16-05: Enforce a real active authorized human approver (AI, sudo, SUPERUSER, bootstrap REFUSED)."""
        self.ensure_one()
        if self.env.su or self.env.uid == SUPERUSER_ID:
            raise AccessError(_('P16-04: AI proposals cannot be approved under sudo() or SUPERUSER_ID; a real human must approve.'))
        if self.env.context.get('ai_auto_approve') or self.env.context.get('from_ai_agent'):
            raise AccessError(_('P16-04: AI agent is strictly forbidden from self-approving proposals.'))
        user = self.env.user
        if not user or not user.active or user.share:
            raise AccessError(_('P16-04: Active internal human user is required to approve AI proposals.'))
        settings = self.env['alter3d.security.settings']
        if settings._is_bootstrap_admin_record(user):
            raise AccessError(_('P16-04: Bootstrap recovery admin cannot approve operational AI proposals.'))
        co_id = self.company_id.id
        if co_id not in user.company_ids.ids or co_id not in self.env.companies.ids:
            raise AccessError(_('Cross-company AI proposal approval refused.'))
        allowed_groups = _PROPOSAL_APPROVER_GROUPS.get(self.proposal_type, ('alter3d_security.group_alter3d_owner',))
        if not any(user.has_group(g) for g in allowed_groups):
            raise AccessError(_(
                'Your role is not authorized to approve "%(ptype)s" AI proposals.'
            ) % {'ptype': self.proposal_type})
        return user

    @api.private
    def _execute_draft_as_human(self, payload):
        """P16-05: Execute approved draft creation strictly under human self.env.user (ZERO .sudo()!)."""
        self.ensure_one()
        cid = self.company_id.id
        ptype = self.proposal_type

        if ptype == 'draft_quotation':
            partner_id = int(payload.get('partner_id') or 0)
            if not partner_id:
                raise ValidationError(_('draft_quotation proposal payload requires partner_id.'))
            partner = self.env['res.partner'].with_company(cid).browse(partner_id)
            partner.check_access('read')
            if not partner.exists() or partner.company_id.id != cid or partner.alter3d_partner_role != 'customer':
                raise ValidationError(_('draft_quotation partner must be an existing Customer of the same company.'))

            order_vals = {
                'company_id': cid,
                'partner_id': partner.id,
                'alter3d_order_channel': payload.get('order_channel') or 'whatsapp',
                'alter3d_is_cod_order': bool(payload.get('is_cod', True)),
            }
            if payload.get('wilaya_id'):
                order_vals['alter3d_wilaya_id'] = int(payload['wilaya_id'])
            lines_vals = []
            for ln in (payload.get('lines') or []):
                pid = int(ln.get('product_id') or 0)
                if pid:
                    prod = self.env['product.product'].with_company(cid).browse(pid)
                    prod.check_access('read')
                    lines_vals.append((0, 0, {
                        'product_id': prod.id,
                        'product_uom_qty': max(1.0, float(ln.get('qty') or 1.0)),
                        'price_unit': max(0.0, float(ln.get('price_unit') or prod.lst_price or 0.0)),
                    }))
            if lines_vals:
                order_vals['order_line'] = lines_vals
            so = self.env['sale.order'].with_company(cid).create(order_vals)
            return 'sale.order', so.id, f'Created draft quotation {so.name} (state={so.state}) under {self.env.user.login}'

        if ptype == 'draft_purchase_request':
            partner_id = int(payload.get('partner_id') or 0)
            if not partner_id:
                raise ValidationError(_('draft_purchase_request proposal payload requires supplier partner_id.'))
            supplier = self.env['res.partner'].with_company(cid).browse(partner_id)
            supplier.check_access('read')
            if not supplier.exists() or supplier.company_id.id != cid or supplier.alter3d_partner_role != 'supplier':
                raise ValidationError(_('draft_purchase_request partner must be a Supplier of the same company.'))
            po_vals = {
                'company_id': cid,
                'partner_id': supplier.id,
            }
            lines_vals = []
            for ln in (payload.get('lines') or []):
                pid = int(ln.get('product_id') or 0)
                if pid:
                    prod = self.env['product.product'].with_company(cid).browse(pid)
                    prod.check_access('read')
                    lines_vals.append((0, 0, {
                        'product_id': prod.id,
                        'name': ln.get('name') or prod.display_name,
                        'product_qty': max(1.0, float(ln.get('qty') or 1.0)),
                        'price_unit': max(0.0, float(ln.get('price_unit') or 0.0)),
                    }))
            if lines_vals:
                po_vals['order_line'] = lines_vals
            po = self.env['purchase.order'].with_company(cid).create(po_vals)
            return 'purchase.order', po.id, f'Created draft purchase order {po.name} (state={po.state}) under {self.env.user.login}'

        if ptype == 'draft_whatsapp_message':
            partner_id = int(payload.get('partner_id') or 0)
            partner = self.env['res.partner'].with_company(cid).browse(partner_id)
            partner.check_access('read')
            session = self.env['alter3d.whatsapp.session']._get_or_create_company_session(self.company_id)
            wa_vals = {
                'company_id': cid,
                'session_id': session.id,
                'template_family': payload.get('template_family') or 'order_received',
                'partner_id': partner.id,
                'recipient_phone': payload.get('recipient_phone') or partner.alter3d_wa_phone or partner.phone or '',
                'language': payload.get('language') or partner.alter3d_wa_language or 'fr',
                'rendered_body': str(payload.get('body') or self.summary),
                'typing_delay_sec': min(12, max(4, int(payload.get('typing_delay_sec') or 6))),
                'idempotency_key': f'AIP-WA-{cid}-{self.id}',
            }
            if payload.get('sale_order_id'):
                wa_vals['sale_order_id'] = int(payload['sale_order_id'])
            # Strictly created under self.env.user -> R-21 consent & STOP opt-out enforced!
            msg = self.env['alter3d.whatsapp.message'].with_company(cid).create(wa_vals)
            return 'alter3d.whatsapp.message', msg.id, f'Queued transactional WhatsApp draft {msg.name} (state={msg.state})'

        if ptype == 'draft_stock_request':
            wh_id = int(payload.get('warehouse_id') or 0)
            if not wh_id:
                wh = self.env['stock.warehouse'].with_company(cid).search([('company_id', '=', cid)], limit=1)
                wh_id = wh.id if wh else 0
            if not wh_id:
                raise ValidationError(_('draft_stock_request requires a company warehouse.'))
            req = self.env['alter3d.stock.request'].with_company(cid).create({
                'company_id': cid,
                'warehouse_id': wh_id,
                'request_type': payload.get('request_type') or 'stocktake',
                'reason': str(payload.get('reason') or self.summary),
            })
            return 'alter3d.stock.request', req.id, f'Created draft stock request {req.name} (state={req.state})'

        if ptype == 'draft_activity_reminder':
            res_model = str(payload.get('res_model') or 'alter3d.ai.proposal').strip()
            if res_model in _FORBIDDEN_TARGET_MODELS:
                raise ValidationError(_('P16-05: Cannot schedule AI activity on restricted model %s.') % res_model)
            res_id = int(payload.get('res_id') or self.id)
            target_rec = self.env[res_model].with_company(cid).browse(res_id)
            target_rec.check_access('read')
            if 'company_id' in target_rec._fields and target_rec.company_id and target_rec.company_id.id != cid:
                raise ValidationError(_('Cross-company activity target refused.'))
            todo_type = self.env.ref('mail.mail_activity_data_todo', raise_if_not_found=False)
            act = self.env['mail.activity'].create({
                'res_model_id': self.env['ir.model']._get_id(res_model),
                'res_id': target_rec.id,
                'activity_type_id': todo_type.id if todo_type else False,
                'user_id': int(payload.get('user_id') or self.env.user.id),
                'summary': str(payload.get('summary') or self.summary)[:120],
                'note': str(payload.get('note') or self.rationale or self.summary),
            })
            return 'mail.activity', act.id, f'Scheduled human-approved follow-up activity #{act.id} on {res_model},{target_rec.id}'

        raise ValidationError(_('Unsupported AI proposal execution type: %s') % ptype)

    def action_approve_and_execute(self, decision_note=None):
        """P16-04 & P16-05: Explicit human approval, SHA-256 verification, row-locked execution, and audit log."""
        results = []
        for rec in self:
            approver = rec._assert_human_approver()

            # Atomic row lock preventing concurrent double execution (RC-7)
            self.env.cr.execute(
                'SELECT state, payload_json, payload_sha256 FROM alter3d_ai_proposal WHERE id = %s FOR UPDATE',
                (rec.id,),
            )
            row = self.env.cr.fetchone()
            if not row or row[0] != 'draft':
                raise ValidationError(_('Proposal %s is no longer pending approval (state=%s).') % (rec.name, row[0] if row else '?'))

            parsed, _canonical, recomputed_sha = _canonical_json_and_sha256(row[1] or '{}')
            if recomputed_sha != row[2]:
                raise ValidationError(_('P16-04: Proposal %s payload SHA-256 integrity mismatch; execution refused.') % rec.name)

            # Re-verify target model safety (never touch posted account.move!)
            rec._validate_proposal_safety({
                'proposal_type': rec.proposal_type,
                'target_model': rec.target_model,
                'payload_json': parsed,
            })

            exec_model, exec_id, exec_summary = rec._execute_draft_as_human(parsed)
            rec._write_guarded(
                {
                    'state': 'approved_executed',
                    'approved_by': approver.id,
                    'approved_at': fields.Datetime.now(),
                    'decision_note': decision_note or rec.decision_note or 'Approved by human operator',
                    'executed_model': exec_model,
                    'executed_res_id': exec_id,
                    'execution_result_summary': exec_summary,
                },
                _token=_AI_TOKEN,
            )

            self.env['alter3d.audit.log'].log_event(
                company=rec.company_id,
                event_code='AI_PROPOSAL_APPROVED_AND_EXECUTED',
                summary=f'Human {approver.login} approved & executed AI proposal {rec.name} -> {exec_model}#{exec_id}',
                res_model=rec._name,
                res_id=rec.id,
                details={
                    'proposal_ref': rec.name,
                    'proposal_type': rec.proposal_type,
                    'ai_originated': True,
                    'provider_model_ref': rec.provider_model_ref,
                    'requested_by_id': rec.requested_by.id,
                    'approved_by_id': approver.id,
                    'approved_by_login': approver.login,
                    'payload_sha256': rec.payload_sha256,
                    'executed_model': exec_model,
                    'executed_res_id': exec_id,
                },
                actor_user=approver,
            )
            results.append({'proposal_id': rec.id, 'executed_model': exec_model, 'executed_res_id': exec_id})
        return results[0] if len(results) == 1 else results

    def action_reject(self, decision_note=None):
        """Explicit human rejection of a draft AI proposal."""
        for rec in self:
            approver = rec._assert_human_approver()
            if rec.state != 'draft':
                raise ValidationError(_('Only draft proposals can be rejected.'))
            rec._write_guarded(
                {
                    'state': 'rejected',
                    'approved_by': approver.id,
                    'approved_at': fields.Datetime.now(),
                    'decision_note': decision_note or rec.decision_note or 'Rejected by human reviewer',
                },
                _token=_AI_TOKEN,
            )
            self.env['alter3d.audit.log'].log_event(
                company=rec.company_id,
                event_code='AI_PROPOSAL_REJECTED',
                summary=f'Human {approver.login} rejected AI proposal {rec.name}',
                res_model=rec._name,
                res_id=rec.id,
                details={
                    'proposal_ref': rec.name,
                    'proposal_type': rec.proposal_type,
                    'ai_originated': True,
                    'decision_note': rec.decision_note or '',
                },
                actor_user=approver,
            )
        return True

    def action_cancel(self, decision_note=None):
        """Cancel a pending draft proposal (requester or authorized approver)."""
        for rec in self:
            if self.env.su or self.env.uid == SUPERUSER_ID:
                raise AccessError(_('Human actor required to cancel AI proposals.'))
            if rec.state != 'draft':
                raise ValidationError(_('Only draft proposals can be cancelled.'))
            if self.env.user.id != rec.requested_by.id:
                rec._assert_human_approver()
            rec._write_guarded(
                {
                    'state': 'cancelled',
                    'approved_by': self.env.user.id,
                    'approved_at': fields.Datetime.now(),
                    'decision_note': decision_note or rec.decision_note or 'Cancelled',
                },
                _token=_AI_TOKEN,
            )
            self.env['alter3d.audit.log'].log_event(
                company=rec.company_id,
                event_code='AI_PROPOSAL_CANCELLED',
                summary=f'AI proposal {rec.name} cancelled by {self.env.user.login}',
                res_model=rec._name,
                res_id=rec.id,
                details={'proposal_ref': rec.name, 'ai_originated': True},
                actor_user=self.env.user,
            )
        return True
