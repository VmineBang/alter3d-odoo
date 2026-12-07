from odoo import Command, SUPERUSER_ID, _, api, fields, models
from odoo.exceptions import AccessError, ValidationError

from odoo.addons.alter3d_security.models.alter3d_security_settings import _WORKFLOW_TOKEN

from .whatsapp_session import normalize_wa_phone, sanitize_whatsapp_text
from .whatsapp_template_message import _INTERNAL_OWNER_ALERT_SEND_TOKEN


_PRO07_ALERT_TOKEN = object()

PRO07_ALERT_TYPES = [
    ('po_high_value', 'Purchase Order >= 100,000 DA TTC Approval Needed'),
    ('print_failed', '3D Print Attempt Failed'),
    ('spool_depleted_0g', 'Filament Spool Depleted (0g) / Material Hold'),
    ('deposit_or_credit_hold', '50% Deposit / Unpaid Credit Hold Escalation'),
]


class Alter3dOwnerAlert(models.Model):
    """PRO-07: Dual-Owner instant Push (web_notify + activity) & Evolution WhatsApp escalation."""

    _name = 'alter3d.owner.alert'
    _description = 'ALTER3D PRO-07 Dual-Owner Push & WhatsApp Escalation'
    _inherit = [
        'alter3d.workshop.company.guard.mixin',
        'alter3d.guarded.workflow.mixin',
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
        'approved_by',
        'notified_owner_ids',
        'message_ids',
        'message_follower_ids',
        'message_partner_ids',
        'message_main_attachment_id',
        'activity_ids',
        'website_message_ids',
        'rating_ids',
    })

    _alter3d_guarded_fields = (
        'state',
        'approved_by',
        'approved_at',
        'push_dispatched',
        'push_owner_count',
        'wa_dispatched_count',
        'notified_owner_ids',
        'whatsapp_message_ids',
    )

    name = fields.Char(string='Alert Ref', required=True, copy=False, default='New', readonly=True)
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
        required=True,
        default=lambda self: self.env.company.currency_id or self.env.ref('base.DZD'),
    )
    alert_type = fields.Selection(
        selection=PRO07_ALERT_TYPES,
        string='Escalation Type (PRO-07)',
        required=True,
        index=True,
    )
    severity = fields.Selection(
        selection=[('warning', 'Warning'), ('critical', 'Critical')],
        string='Severity',
        required=True,
        default='warning',
    )
    idempotency_key = fields.Char(string='Escalation Idempotency Key', required=True, readonly=True, copy=False, index=True)
    res_model = fields.Char(string='Source Model', required=True, readonly=True, index=True)
    res_id = fields.Integer(string='Source Record ID', required=True, readonly=True, index=True)
    record_ref = fields.Char(string='Document / Asset Ref', required=True, readonly=True)
    amount_dzd = fields.Monetary(string='Amount / Exposure (DA)', currency_field='currency_id', default=0.0, readonly=True)
    summary = fields.Char(string='Redacted Escalation Summary', required=True, readonly=True)

    notified_owner_ids = fields.Many2many(
        'res.users',
        'alter3d_owner_alert_users_rel',
        'alert_id',
        'user_id',
        string='Notified Operational Owners (R-01)',
        readonly=True,
    )
    whatsapp_message_ids = fields.Many2many(
        'alter3d.whatsapp.message',
        'alter3d_owner_alert_wa_msg_rel',
        'alert_id',
        'message_id',
        string='Owner WhatsApp Dispatches',
        readonly=True,
        check_company=True,
    )
    push_dispatched = fields.Boolean(string='Push Sent (APP-01)', default=False, readonly=True)
    push_owner_count = fields.Integer(string='Owners Push-Notified', default=0, readonly=True)
    wa_dispatched_count = fields.Integer(string='Owners WhatsApp-Notified', default=0, readonly=True)

    state = fields.Selection(
        selection=[
            ('draft', 'Active / Escalated'),
            ('acknowledged', 'Acknowledged by Owner'),
            ('cancelled', 'Cancelled'),
        ],
        string='State',
        required=True,
        default='draft',
        readonly=True,
        tracking=True,
    )
    approved_by = fields.Many2one('res.users', string='Acknowledged By (Owner)', readonly=True, copy=False)
    approved_at = fields.Datetime(string='Acknowledged At', readonly=True, copy=False)

    _company_idem_uniq = models.Constraint(
        'unique(company_id, idempotency_key)',
        'PRO-07 escalation idempotency key must be unique per company.',
    )

    @api.model
    @api.private
    def _find_company_operational_owners(self, company):
        """R-01 & PRO-07: Locate all active Operational Owners granted company_id (excluding bootstrap admin)."""
        co = company if isinstance(company, models.BaseModel) else self.env['res.company'].sudo().browse(int(company))
        owner_group = self.env.ref('alter3d_security.group_alter3d_owner', raise_if_not_found=False)
        if not owner_group:
            return self.env['res.users'].browse()
        settings = self.env['alter3d.security.settings']
        boot_login = settings.get_settings().bootstrap_admin_login
        candidates = self.env['res.users'].sudo().search([
            ('active', '=', True),
            ('share', '=', False),
            ('company_ids', 'in', [co.id]),
            ('group_ids', 'in', [owner_group.id]),
        ], order='id asc')
        return candidates.filtered(
            lambda u: u.id != SUPERUSER_ID and not settings._is_bootstrap_admin_record(u, bootstrap_login=boot_login)
        )

    @api.model
    @api.private
    def _trigger_pro07_alert(
        self,
        company,
        alert_type,
        res_model,
        res_id,
        record_ref,
        summary,
        idempotency_key,
        amount_dzd=0.0,
        severity='warning',
        _token=None,
    ):
        """Idempotently create PRO-07 escalation and fan out Push + WhatsApp to ALL company Operational Owners."""
        if _token is not _PRO07_ALERT_TOKEN:
            raise AccessError(_('Unauthorized PRO-07 internal escalation call refused.'))
        co = company if isinstance(company, models.BaseModel) else self.env['res.company'].sudo().browse(int(company))
        existing = self.sudo().search([
            ('company_id', '=', co.id),
            ('idempotency_key', '=', idempotency_key),
        ], limit=1)
        if existing:
            return existing

        clean_ref = sanitize_whatsapp_text(str(record_ref or res_model))
        clean_summary = sanitize_whatsapp_text(str(summary or alert_type))
        seq = self.env['ir.sequence'].sudo()
        alert = super(Alter3dOwnerAlert, self.sudo()).create([{
            'name': seq.next_by_code('alter3d.owner.alert') or 'ALT/NEW',
            'company_id': co.id,
            'currency_id': (co.currency_id or self.env.ref('base.DZD')).id,
            'alert_type': alert_type,
            'severity': severity,
            'idempotency_key': idempotency_key,
            'res_model': res_model,
            'res_id': int(res_id or 0),
            'record_ref': clean_ref,
            'amount_dzd': round(float(amount_dzd or 0.0), 2),
            'summary': clean_summary,
        }])[0]

        owners = self._find_company_operational_owners(co)
        push_sent = False
        if owners:
            # Channel 1 (APP-01): Instant real-time bus toast via vendored LGPL-3 web_notify + To-Do activity!
            title = f'PRO-07 [{co.name}] {clean_ref}'
            if severity == 'critical' and hasattr(owners, 'notify_danger'):
                owners.sudo().notify_danger(message=clean_summary, title=title, sticky=True)
                push_sent = True
            elif hasattr(owners, 'notify_warning'):
                owners.sudo().notify_warning(message=clean_summary, title=title, sticky=True)
                push_sent = True

            todo_type = self.env.ref('mail.mail_activity_data_todo', raise_if_not_found=False)
            if todo_type:
                for owner in owners:
                    self.env['mail.activity'].sudo().create({
                        'res_model_id': self.env['ir.model']._get_id(alert._name),
                        'res_id': alert.id,
                        'activity_type_id': todo_type.id,
                        'user_id': owner.id,
                        'summary': f'PRO-07: {clean_ref}',
                        'note': clean_summary,
                    })

        # Channel 2 (P13 / PRO-07): Instant Evolution Dry-Run / WhatsApp owner_approval_alert per Owner!
        wa_msgs = self.env['alter3d.whatsapp.message'].browse()
        Msg = self.env['alter3d.whatsapp.message'].sudo()
        session = self.env['alter3d.whatsapp.session']._get_or_create_company_session(co)
        if session.session_state != 'quarantined_post_restore':
            for idx, owner in enumerate(owners, start=1):
                owner_partner = owner.sudo().partner_id
                raw_owner_phone = owner_partner.alter3d_wa_phone or owner_partner.phone or f'0550000{idx:03d}'
                if owner_partner.alter3d_wa_opt_out or not normalize_wa_phone(raw_owner_phone):
                    continue
                wa_msg = Msg.dispatch_transactional_event(
                    company=co,
                    template_family='owner_approval_alert',
                    recipient_phone=raw_owner_phone,
                    owner_user=owner,
                    context_vars={
                        'customer_name': owner.name,
                        'order_number': clean_ref,
                        'product': clean_summary,
                        'amount': f'{float(amount_dzd or 0.0):.2f}',
                        'date': str(fields.Date.context_today(alert)),
                    },
                    idempotency_key=f'PRO07-WA-{co.id}-{idempotency_key}-U{owner.id}',
                    _owner_alert_token=_INTERNAL_OWNER_ALERT_SEND_TOKEN,
                )
                wa_msgs |= wa_msg

        alert._write_guarded(
            {
                'notified_owner_ids': [Command.set(owners.ids)],
                'whatsapp_message_ids': [Command.set(wa_msgs.ids)],
                'push_dispatched': bool(push_sent),
                'push_owner_count': len(owners),
                'wa_dispatched_count': len(wa_msgs),
            },
            _token=_WORKFLOW_TOKEN,
        )
        self.env['alter3d.audit.log'].log_event(
            company=co,
            event_code='PRO07_OWNER_ALERT_SENT',
            summary=f'PRO-07 escalation {alert.name} ({alert_type}) dispatched',
            res_model=alert._name,
            res_id=alert.id,
            details={
                'alert_type': alert_type,
                'source_model': res_model,
                'source_id': int(res_id or 0),
                'record_ref': clean_ref,
                'push_owner_count': len(owners),
                'wa_dispatched_count': len(wa_msgs),
            },
        )
        return alert

    def action_acknowledge(self):
        """1-click Operational Owner acknowledgement of a PRO-07 escalation."""
        settings = self.env['alter3d.security.settings']
        for rec in self:
            settings._assert_operational_owner(rec.company_id)
            if rec.state != 'draft':
                raise ValidationError(_('Alert %s is already acknowledged or closed.') % rec.name)
            rec._write_guarded(
                {
                    'state': 'acknowledged',
                    'approved_by': self.env.user.id,
                    'approved_at': fields.Datetime.now(),
                },
                _token=_WORKFLOW_TOKEN,
            )
            rec.sudo().activity_ids.action_feedback(feedback='Acknowledged by Operational Owner (PRO-07)')
        return True


# ======================================================================
# PRO-07 Automatic & 1-Click Escalation Hooks
# ======================================================================


class PurchaseOrderPro07(models.Model):
    """PRO-07 Hook #1: >= 100,000 DA TTC Purchase Order instant Dual-Owner escalation."""

    _inherit = 'purchase.order'

    alter3d_pro07_alert_count = fields.Integer(
        string='Owner Alerts (PRO-07)',
        compute='_compute_alter3d_pro07_alert_count',
    )

    def _compute_alter3d_pro07_alert_count(self):
        Alert = self.env['alter3d.owner.alert'].sudo()
        for order in self:
            if not isinstance(order.id, int):
                order.alter3d_pro07_alert_count = 0
            else:
                order.alter3d_pro07_alert_count = Alert.search_count([
                    ('company_id', '=', order.company_id.id),
                    ('res_model', '=', 'purchase.order'),
                    ('res_id', '=', order.id),
                ])

    @api.private
    def _emit_pro07_if_high_value_unapproved(self):
        if not self.env.registry.ready:
            return
        Alert = self.env['alter3d.owner.alert']
        for po in self.sudo():
            if po.state not in ('draft', 'sent', 'to approve'):
                continue
            threshold = float(po.company_id.alter3d_po_owner_threshold or 100000.0)
            total = round(float(po.amount_total_cc or 0.0), 2)
            approved = round(float(po.alter3d_owner_approved_amount or 0.0), 2)
            if total >= threshold and (not po.alter3d_owner_approved_by or approved + 0.005 < total):
                Alert._trigger_pro07_alert(
                    company=po.company_id,
                    alert_type='po_high_value',
                    res_model='purchase.order',
                    res_id=po.id,
                    record_ref=po.name or f'PO#{po.id}',
                    summary=f'PO {po.name} ({total:.2f} DA TTC >= {threshold:.0f} DA) awaits Operational Owner approval',
                    idempotency_key=f'PO-100K-{po.company_id.id}-{po.id}-{int(round(total))}',
                    amount_dzd=total,
                    severity='critical',
                    _token=_PRO07_ALERT_TOKEN,
                )

    @api.model_create_multi
    def create(self, vals_list):
        records = super().create(vals_list)
        records._emit_pro07_if_high_value_unapproved()
        return records

    def write(self, vals):
        res = super().write(vals)
        if any(k in vals for k in ('order_line', 'partner_id', 'state')):
            self._emit_pro07_if_high_value_unapproved()
        return res

    def action_escalate_pro07_owner_approval(self):
        """Explicit 1-click button for Purchasing/Finance/Manager/Owner to ping both Owners on a high-value PO."""
        Msg = self.env['alter3d.whatsapp.message']
        allowed_groups = (
            'alter3d_security.group_alter3d_owner',
            'alter3d_security.group_alter3d_manager',
            'alter3d_security.group_alter3d_purchasing',
            'alter3d_security.group_alter3d_finance',
        )
        for po in self:
            Msg._assert_wa_action_caller(po.company_id, allowed_groups)
            po.check_access('read')
            if not po.alter3d_requires_owner_approval:
                raise ValidationError(_('This purchase order is below the Owner approval threshold.'))
            po._emit_pro07_if_high_value_unapproved()
        return True


class PrintAttemptPro07(models.Model):
    """PRO-07 Hook #2: Failed 3D Print Attempt instant Dual-Owner escalation."""

    _inherit = 'alter3d.print.attempt'

    @api.private
    def _record_failure_with_tag(self, tag, notes=False, actual_grams=None, actual_hours=None):
        res = super()._record_failure_with_tag(tag, notes=notes, actual_grams=actual_grams, actual_hours=actual_hours)
        if self.env.registry.ready:
            Alert = self.env['alter3d.owner.alert']
            for att in self.sudo():
                Alert._trigger_pro07_alert(
                    company=att.company_id,
                    alert_type='print_failed',
                    res_model='alter3d.print.attempt',
                    res_id=att.id,
                    record_ref=f'{att.job_id.name}/{att.name}',
                    summary=f'3D Print failed on {att.job_id.name} ({att.name}, tag={tag}, waste={att.waste_grams:.1f}g)',
                    idempotency_key=f'PRINT-FAIL-{att.company_id.id}-{att.id}',
                    amount_dzd=float(att.material_cost_snapshot_dzd or 0.0),
                    severity='warning',
                    _token=_PRO07_ALERT_TOKEN,
                )
        return res


class FilamentSpoolPro07(models.Model):
    """PRO-07 Hook #3: 0g Filament Spool Depletion & Hold instant Dual-Owner escalation."""

    _inherit = 'alter3d.filament.spool'

    @api.private
    def _consume_grams_atomic(
        self,
        grams,
        job=False,
        attempt=False,
        estimated_grams=None,
        is_waste=False,
        failure_tag=False,
        variance_reason=False,
        idempotency_key=False,
        slot_number=0,
    ):
        cons = super()._consume_grams_atomic(
            grams=grams,
            job=job,
            attempt=attempt,
            estimated_grams=estimated_grams,
            is_waste=is_waste,
            failure_tag=failure_tag,
            variance_reason=variance_reason,
            idempotency_key=idempotency_key,
            slot_number=slot_number,
        )
        if self.env.registry.ready and self.sudo().state == 'depleted':
            self.env['alter3d.owner.alert']._trigger_pro07_alert(
                company=self.company_id,
                alert_type='spool_depleted_0g',
                res_model='alter3d.filament.spool',
                res_id=self.id,
                record_ref=self.name,
                summary=f'Spool {self.name} ({self.material_type}) reached 0g Depleted state; replacement required',
                idempotency_key=f'SPOOL-0G-{self.company_id.id}-{self.id}-CONS-{cons.id}',
                severity='warning',
                _token=_PRO07_ALERT_TOKEN,
            )
        return cons

    def action_escalate_pro07_0g_hold(self):
        """1-click operator escalation when a print job is held by a 0g / quarantined spool."""
        Msg = self.env['alter3d.whatsapp.message']
        allowed_groups = (
            'alter3d_security.group_alter3d_owner',
            'alter3d_security.group_alter3d_manager',
            'alter3d_security.group_alter3d_production',
            'alter3d_security.group_alter3d_printer_operator',
            'alter3d_security.group_alter3d_warehouse',
        )
        for spool in self:
            Msg._assert_wa_action_caller(spool.company_id, allowed_groups)
            spool.check_access('read')
            spool._assert_workshop_spool_actor()
            self.env['alter3d.owner.alert']._trigger_pro07_alert(
                company=spool.company_id,
                alert_type='spool_depleted_0g',
                res_model='alter3d.filament.spool',
                res_id=spool.id,
                record_ref=spool.name,
                summary=f'Workshop hold on spool {spool.name} (state={spool.state}, rem={spool.remaining_grams:.1f}g)',
                idempotency_key=f'SPOOL-HOLD-MANUAL-{spool.company_id.id}-{spool.id}',
                severity='warning',
                _token=_PRO07_ALERT_TOKEN,
            )
        return True


class SaleOrderDepositHoldPro07(models.Model):
    """PRO-07 Hook #4a: Order credit / deposit hold escalation to Dual Operational Owners."""

    _inherit = 'sale.order'

    def action_escalate_pro07_deposit_hold(self):
        Msg = self.env['alter3d.whatsapp.message']
        allowed_groups = (
            'alter3d_security.group_alter3d_owner',
            'alter3d_security.group_alter3d_manager',
            'alter3d_security.group_alter3d_sales',
            'alter3d_security.group_alter3d_finance',
        )
        for order in self:
            Msg._assert_wa_action_caller(order.company_id, allowed_groups)
            order.check_access('read')
            self.env['alter3d.owner.alert']._trigger_pro07_alert(
                company=order.company_id,
                alert_type='deposit_or_credit_hold',
                res_model='sale.order',
                res_id=order.id,
                record_ref=order.name,
                summary=f'Order {order.name} held awaiting deposit/credit release (balance={order.alter3d_balance_due:.2f} DA)',
                idempotency_key=f'SO-HOLD-{order.company_id.id}-{order.id}-{int(round(order.alter3d_balance_due))}',
                amount_dzd=order.alter3d_balance_due,
                severity='warning',
                _token=_PRO07_ALERT_TOKEN,
            )
        return True


class MoldJobDepositHoldPro07(models.Model):
    """PRO-07 Hook #4b: Custom Mold PRO-03 50% Deposit Hold escalation to Dual Operational Owners."""

    _inherit = 'alter3d.mold.job'

    def action_escalate_pro07_deposit_hold(self):
        Msg = self.env['alter3d.whatsapp.message']
        allowed_groups = (
            'alter3d_security.group_alter3d_owner',
            'alter3d_security.group_alter3d_manager',
            'alter3d_security.group_alter3d_production',
            'alter3d_security.group_alter3d_printer_operator',
            'alter3d_security.group_alter3d_sales',
            'alter3d_security.group_alter3d_finance',
        )
        for mjob in self:
            Msg._assert_wa_action_caller(mjob.company_id, allowed_groups)
            mjob.check_access('read')
            so = mjob.sudo().sale_order_id
            bal = float(so.alter3d_balance_due if so else mjob.sudo().selling_price_dzd or 0.0)
            self.env['alter3d.owner.alert']._trigger_pro07_alert(
                company=mjob.company_id,
                alert_type='deposit_or_credit_hold',
                res_model='alter3d.mold.job',
                res_id=mjob.id,
                record_ref=mjob.name,
                summary=f'Mold Job {mjob.name} ({mjob.mold_family}) held awaiting PRO-03 50% verified deposit',
                idempotency_key=f'MOLD-DEP-HOLD-{mjob.company_id.id}-{mjob.id}',
                amount_dzd=bal,
                severity='critical',
                _token=_PRO07_ALERT_TOKEN,
            )
        return True
