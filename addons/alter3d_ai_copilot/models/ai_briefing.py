from datetime import timedelta
import json

from odoo import SUPERUSER_ID, _, api, fields, models
from odoo.exceptions import AccessError, ValidationError

from odoo.addons.alter3d_print_engine.models.print_cost_profile import COST_GROUPS_CSV
from odoo.addons.alter3d_whatsapp.models.owner_alert import _PRO07_ALERT_TOKEN

from .ai_scrubber import _AI_TOKEN


class Alter3dAiBriefing(models.Model):
    """R-23 & AI-01: Morning/Evening Owner Daily Briefings + Missed-Task Watchdog."""

    _name = 'alter3d.ai.briefing'
    _description = 'ALTER3D Owner Daily Briefing & Missed-Task Watchdog'
    _inherit = [
        'alter3d.workshop.company.guard.mixin',
        'alter3d.company.validator.mixin',
        'alter3d.cost.privacy.mixin',
        'mail.thread',
        'mail.activity.mixin',
    ]
    _check_company_auto = True
    _order = 'briefing_date desc, id desc'

    _alter3d_company_excluded_fields = frozenset({
        'company_id',
        'create_uid',
        'write_uid',
        'generated_by',
        'message_ids',
        'message_follower_ids',
        'message_partner_ids',
        'message_main_attachment_id',
        'activity_ids',
        'website_message_ids',
        'rating_ids',
    })

    _alter3d_cost_fields = frozenset({
        'sales_today_dzd',
        'pending_receivables_dzd',
    })

    _GUARDED_BRIEFING_FIELDS = frozenset({
        'state',
        'generated_by',
        'generated_at',
        'stalled_print_job_count',
        'overdue_repair_count',
        'overdue_client_piece_count',
        'expired_desiccant_spool_count',
        'high_risk_cod_hold_count',
        'unconfirmed_cod_30m_count',
        'pending_ai_proposal_count',
        'total_watchdog_alerts',
        'sales_today_dzd',
        'pending_receivables_dzd',
        'summary_text',
        'watchdog_items_json',
        'owner_alert_id',
    })

    name = fields.Char(string='Briefing Ref', required=True, copy=False, default='New', readonly=True)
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
    briefing_type = fields.Selection(
        selection=[
            ('morning', 'Morning Owner Briefing (Sabah)'),
            ('evening', 'Evening Owner Briefing (Msa)'),
            ('watchdog', 'Missed-Task Watchdog Scan'),
        ],
        string='Briefing Slot',
        required=True,
        default='morning',
        index=True,
    )
    briefing_date = fields.Date(
        string='Briefing Date',
        required=True,
        default=fields.Date.context_today,
        index=True,
    )
    language = fields.Selection(
        selection=[
            ('darja_fr', 'Darja + Français'),
            ('darja_arabic', 'دارجة جزائرية'),
            ('french', 'Français'),
        ],
        string='Briefing Style',
        required=True,
        default='darja_fr',
    )
    stalled_hours_threshold = fields.Integer(string='Stalled Print Job Threshold (hrs)', default=24)
    overdue_repair_hours_threshold = fields.Integer(string='Overdue Repair Threshold (hrs)', default=72)

    # Reconciled Watchdog Counters (live DB scan)
    stalled_print_job_count = fields.Integer(string='Stalled 3D Print Jobs', default=0, readonly=True)
    overdue_repair_count = fields.Integer(string='Overdue Customer Repairs', default=0, readonly=True)
    overdue_client_piece_count = fields.Integer(string='Overdue Client Pieces (INTAKE-01)', default=0, readonly=True)
    expired_desiccant_spool_count = fields.Integer(string='Expired Desiccant / Wet Spools', default=0, readonly=True)
    high_risk_cod_hold_count = fields.Integer(string='PRO-08 High-Risk COD Holds', default=0, readonly=True)
    unconfirmed_cod_30m_count = fields.Integer(string='PRO-12 Unconfirmed COD >=30m', default=0, readonly=True)
    pending_ai_proposal_count = fields.Integer(string='Pending AI Proposals', default=0, readonly=True)
    total_watchdog_alerts = fields.Integer(string='Total Watchdog Issues', default=0, readonly=True)

    # Restricted Financial Snapshot (Owner / Finance / Manager ONLY via cost privacy mixin)
    sales_today_dzd = fields.Monetary(
        string='Confirmed Sales Today (DA)',
        currency_field='currency_id',
        default=0.0,
        readonly=True,
        groups=COST_GROUPS_CSV,
    )
    pending_receivables_dzd = fields.Monetary(
        string='Open Customer Balances (DA)',
        currency_field='currency_id',
        default=0.0,
        readonly=True,
        groups=COST_GROUPS_CSV,
    )

    summary_text = fields.Text(string='Executive Briefing & Watchdog Summary', readonly=True)
    watchdog_items_json = fields.Text(string='Watchdog Details (JSON)', readonly=True)
    owner_alert_id = fields.Many2one(
        'alter3d.owner.alert',
        string='Dispatched Owner Push/WhatsApp Alert',
        check_company=True,
        readonly=True,
        ondelete='set null',
    )
    generated_by = fields.Many2one('res.users', string='Generated By', readonly=True, ondelete='restrict')
    generated_at = fields.Datetime(string='Generated At', readonly=True)
    state = fields.Selection(
        selection=[
            ('draft', 'Draft'),
            ('generated', 'Generated'),
            ('notified', 'Dispatched to Owners'),
        ],
        string='State',
        required=True,
        default='draft',
        readonly=True,
        tracking=True,
    )

    @api.private
    def _write_briefing_guarded(self, vals, _token=None):
        if _token is not _AI_TOKEN:
            raise AccessError(_('Direct modification of AI briefing counters or state is forbidden (RC-2).'))
        return super(Alter3dAiBriefing, self.sudo()).write(vals)

    @api.model
    @api.private
    def _assert_briefing_actor(self, company):
        if self.env.su or self.env.uid == SUPERUSER_ID:
            return True
        user = self.env.user
        allowed = (
            'alter3d_security.group_alter3d_owner',
            'alter3d_security.group_alter3d_manager',
            'alter3d_security.group_alter3d_finance',
        )
        co_id = company.id if isinstance(company, models.BaseModel) else int(company or 0)
        if not user or not user.active or user.share:
            raise AccessError(_('Owner briefings require an active internal management user.'))
        if not co_id or co_id not in user.company_ids.ids or co_id not in self.env.companies.ids:
            raise AccessError(_('Cross-company briefing access refused.'))
        if not any(user.has_group(g) for g in allowed):
            raise AccessError(_('Only Operational Owners, Managers, or Finance may generate AI Owner Briefings.'))
        return True

    @api.model_create_multi
    def create(self, vals_list):
        seq = self.env['ir.sequence'].sudo()
        for vals in vals_list:
            if not self.env.su and (self._GUARDED_BRIEFING_FIELDS & set(vals)):
                raise AccessError(_('AI briefing metrics and states are server-computed only (RC-2).'))
            cid = vals.get('company_id') or self.env.company.id
            self._assert_briefing_actor(cid)
            if not vals.get('name') or vals['name'] == 'New':
                vals['name'] = seq.next_by_code('alter3d.ai.briefing') or 'AIB/NEW'
        return super().create(vals_list)

    def write(self, vals):
        if self._GUARDED_BRIEFING_FIELDS & set(vals):
            raise AccessError(_('Direct modification of AI briefing metrics or state is forbidden (RC-2).'))
        for rec in self:
            self._assert_briefing_actor(rec.company_id)
        return super().write(vals)

    @api.private
    def _scan_company_watchdog(self):
        """Reconcile real live workshop, client-piece, desiccant, repair, and PRO-08/PRO-12 COD queues."""
        self.ensure_one()
        co = self.company_id
        now_dt = fields.Datetime.now()
        today = fields.Date.context_today(self)

        stalled_cutoff = now_dt - timedelta(hours=max(1, int(self.stalled_hours_threshold or 24)))
        repair_cutoff = now_dt - timedelta(hours=max(1, int(self.overdue_repair_hours_threshold or 72)))
        cod30_cutoff = now_dt - timedelta(minutes=30)

        # 1. Stalled 3D print jobs (open workshop states past threshold or failed attempts)
        PrintJob = self.env['alter3d.print.job'].sudo()
        active_jobs = PrintJob.search([
            ('company_id', '=', co.id),
            ('state', 'in', ('queued', 'printing', 'postproc', 'qc')),
        ])
        stalled_jobs = active_jobs.filtered(
            lambda j: (j.write_date and j.write_date <= stalled_cutoff)
            or (j.create_date and j.create_date <= stalled_cutoff)
            or any(a.state == 'failed' for a in j.attempt_ids)
        )

        # 2. Overdue customer printer repair tickets
        Repair = self.env['alter3d.repair.ticket'].sudo()
        open_repairs = Repair.search([
            ('company_id', '=', co.id),
            ('state', 'in', ('draft', 'diagnosed', 'quoted', 'approved', 'in_repair', 'qc', 'ready')),
        ])
        overdue_repairs = open_repairs.filtered(
            lambda r: (r.received_at and r.received_at <= repair_cutoff)
            or (r.create_date and r.create_date <= repair_cutoff)
        )

        # 3. Overdue Phase 14 Client Physical Pieces (INTAKE-01 — alter3d.client.piece)
        overdue_pieces_refs = []
        if 'alter3d.client.piece' in self.env:
            ClientPiece = self.env['alter3d.client.piece'].sudo()
            domain = [
                ('company_id', '=', co.id),
                ('state', 'not in', ('returned', 'cancelled')),
            ]
            if 'expected_return_date' in ClientPiece._fields:
                domain.append(('expected_return_date', '<', today))
                overdue_pieces = ClientPiece.search(domain)
                overdue_pieces_refs = overdue_pieces.mapped('name')

        # 4. Expired filament desiccant / ambient humidity exposure timers (needs_drying)
        Spool = self.env['alter3d.filament.spool'].sudo()
        open_spools = Spool.search([
            ('company_id', '=', co.id),
            ('state', '=', 'active'),
        ])
        wet_spools = open_spools.filtered(lambda s: bool(s.needs_drying))

        # 5. PRO-08 High-Risk COD Holds (non-stored computed alter3d_cod_risk_level + shipment mismatch holds)
        SaleOrder = self.env['sale.order'].sudo()
        high_risk_cod_refs = []
        if 'alter3d_cod_risk_level' in SaleOrder._fields:
            open_cod_orders = SaleOrder.search([
                ('company_id', '=', co.id),
                ('state', 'in', ('draft', 'sent', 'sale')),
                ('alter3d_is_cod_order', '=', True),
            ])
            risky_orders = open_cod_orders.filtered(
                lambda o: o.alter3d_cod_risk_level == 'high_deposit_required'
                and not getattr(o, 'alter3d_cod_risk_override_by', False)
            )
            high_risk_cod_refs.extend(risky_orders.mapped('name'))

        mismatch_shipments = self.env['alter3d.shipment'].sudo().search([
            ('company_id', '=', co.id),
            ('cod_reconciliation_state', '=', 'mismatch_hold'),
        ])
        high_risk_cod_refs.extend(mismatch_shipments.mapped('name'))

        # 6. PRO-12 Unconfirmed COD drafts >= 30 minutes old
        draft_cod = SaleOrder.search([
            ('company_id', '=', co.id),
            ('state', 'in', ('draft', 'sent')),
            ('alter3d_is_cod_order', '=', True),
        ])
        unconfirmed_cod_30m = draft_cod.filtered(
            lambda o: min(ts for ts in (o.date_order, o.create_date) if ts) <= cod30_cutoff
        )

        # 7. Pending AI draft proposals awaiting human approval
        pending_proposals = self.env['alter3d.ai.proposal'].sudo().search([
            ('company_id', '=', co.id),
            ('state', '=', 'draft'),
        ])

        # 8. Financial figures (Owner/Finance/Manager only via cost privacy mixin)
        start_of_day = fields.Datetime.to_datetime(f'{today} 00:00:00')
        confirmed_today = SaleOrder.search([
            ('company_id', '=', co.id),
            ('state', '=', 'sale'),
            ('date_order', '>=', start_of_day),
        ])
        sales_today = round(sum(float(o.amount_total or 0.0) for o in confirmed_today), 2)
        open_sales = SaleOrder.search([('company_id', '=', co.id), ('state', '=', 'sale')])
        pending_receivables = round(sum(float(o.alter3d_balance_due or 0.0) for o in open_sales), 2)

        items = {
            'stalled_print_jobs': stalled_jobs.mapped('name'),
            'overdue_repairs': overdue_repairs.mapped('name'),
            'overdue_client_pieces': overdue_pieces_refs,
            'expired_desiccant_spools': wet_spools.mapped('name'),
            'high_risk_cod_holds': high_risk_cod_refs,
            'unconfirmed_cod_30m': unconfirmed_cod_30m.mapped('name'),
            'pending_ai_proposals': pending_proposals.mapped('name'),
        }
        return {
            'stalled_print_job_count': len(stalled_jobs),
            'overdue_repair_count': len(overdue_repairs),
            'overdue_client_piece_count': len(overdue_pieces_refs),
            'expired_desiccant_spool_count': len(wet_spools),
            'high_risk_cod_hold_count': len(high_risk_cod_refs),
            'unconfirmed_cod_30m_count': len(unconfirmed_cod_30m),
            'pending_ai_proposal_count': len(pending_proposals),
            'total_watchdog_alerts': (
                len(stalled_jobs)
                + len(overdue_repairs)
                + len(overdue_pieces_refs)
                + len(wet_spools)
                + len(high_risk_cod_refs)
                + len(unconfirmed_cod_30m)
            ),
            'sales_today_dzd': sales_today,
            'pending_receivables_dzd': pending_receivables,
            'items': items,
        }

    def action_generate_briefing(self):
        """Compute live reconciled Morning/Evening Owner Briefing + Missed-Task Watchdog."""
        Provider = self.env['alter3d.ai.provider']
        for rec in self:
            self._assert_briefing_actor(rec.company_id)
            metrics = rec._scan_company_watchdog()
            prov = Provider._get_or_create_company_provider(rec.company_id)
            prov._invoke_scrubbed_inference(
                payload={
                    'brain': 'briefing_watchdog',
                    'briefing_type': rec.briefing_type,
                    'counts': {k: v for k, v in metrics.items() if k.endswith('_count') or k == 'total_watchdog_alerts'},
                },
                brain_type='briefing_watchdog',
                purpose=f'Owner {rec.briefing_type} briefing for {rec.company_id.name}',
                estimated_tokens=160,
                actor_user=self.env.user,
                _token=_AI_TOKEN,
            )

            slot_label = dict(self._fields['briefing_type'].selection).get(rec.briefing_type, rec.briefing_type)
            if rec.language == 'darja_arabic':
                summary = (
                    f"[{slot_label} — {rec.company_id.name} — {rec.briefing_date}]\n"
                    f"• طابعات / مهام متوقفة: {metrics['stalled_print_job_count']}\n"
                    f"• تصليحات متأخرة: {metrics['overdue_repair_count']}\n"
                    f"• قطع زبائن متأخرة (INTAKE-01): {metrics['overdue_client_piece_count']}\n"
                    f"• بكرات تحتاج تجفيف (Desiccant): {metrics['expired_desiccant_spool_count']}\n"
                    f"• تنبيهات COD عالية الخطورة (PRO-08): {metrics['high_risk_cod_hold_count']}\n"
                    f"• طلبات COD غير مؤكدة >= 30 د (PRO-12): {metrics['unconfirmed_cod_30m_count']}\n"
                    f"• مقترحات ذكاء اصطناعي بانتظار الموافقة: {metrics['pending_ai_proposal_count']}"
                )
            else:
                summary = (
                    f"[{slot_label} — {rec.company_id.name} — {rec.briefing_date}]\n"
                    f"• Stalled 3D print jobs: {metrics['stalled_print_job_count']}\n"
                    f"• Overdue customer repairs: {metrics['overdue_repair_count']}\n"
                    f"• Overdue client pieces (INTAKE-01): {metrics['overdue_client_piece_count']}\n"
                    f"• Expired desiccant / wet spools: {metrics['expired_desiccant_spool_count']}\n"
                    f"• PRO-08 high-risk COD holds: {metrics['high_risk_cod_hold_count']}\n"
                    f"• PRO-12 unconfirmed COD >=30m: {metrics['unconfirmed_cod_30m_count']}\n"
                    f"• Pending AI draft proposals: {metrics['pending_ai_proposal_count']}"
                )

            rec._write_briefing_guarded(
                {
                    'stalled_print_job_count': metrics['stalled_print_job_count'],
                    'overdue_repair_count': metrics['overdue_repair_count'],
                    'overdue_client_piece_count': metrics['overdue_client_piece_count'],
                    'expired_desiccant_spool_count': metrics['expired_desiccant_spool_count'],
                    'high_risk_cod_hold_count': metrics['high_risk_cod_hold_count'],
                    'unconfirmed_cod_30m_count': metrics['unconfirmed_cod_30m_count'],
                    'pending_ai_proposal_count': metrics['pending_ai_proposal_count'],
                    'total_watchdog_alerts': metrics['total_watchdog_alerts'],
                    'sales_today_dzd': metrics['sales_today_dzd'],
                    'pending_receivables_dzd': metrics['pending_receivables_dzd'],
                    'summary_text': summary,
                    'watchdog_items_json': json.dumps(metrics['items'], sort_keys=True, ensure_ascii=False),
                    'generated_by': self.env.user.id,
                    'generated_at': fields.Datetime.now(),
                    'state': 'generated',
                },
                _token=_AI_TOKEN,
            )
            self.env['alter3d.audit.log'].log_event(
                company=rec.company_id,
                event_code='AI_OWNER_BRIEFING_GENERATED',
                summary=f'Owner {rec.briefing_type} briefing {rec.name} generated ({metrics["total_watchdog_alerts"]} watchdog issues)',
                res_model=rec._name,
                res_id=rec.id,
                details={
                    'briefing_ref': rec.name,
                    'briefing_type': rec.briefing_type,
                    'total_watchdog_alerts': metrics['total_watchdog_alerts'],
                },
            )
        return True

    def action_notify_owners(self):
        """Dispatch Push + Dry-Run WhatsApp briefing/watchdog alert to all active company Operational Owners."""
        for rec in self:
            self._assert_briefing_actor(rec.company_id)
            if rec.state == 'draft':
                rec.action_generate_briefing()
            alert = self.env['alter3d.owner.alert']._trigger_pro07_alert(
                company=rec.company_id,
                alert_type='ai_watchdog_alert',
                res_model=rec._name,
                res_id=rec.id,
                record_ref=rec.name,
                summary=(
                    f'{rec.briefing_type.upper()} Watchdog: {rec.total_watchdog_alerts} alert(s) '
                    f'(stalled={rec.stalled_print_job_count}, repairs={rec.overdue_repair_count}, '
                    f'pieces={rec.overdue_client_piece_count}, wet_spools={rec.expired_desiccant_spool_count}, '
                    f'pro08={rec.high_risk_cod_hold_count}, pro12={rec.unconfirmed_cod_30m_count})'
                ),
                idempotency_key=f'AI-BRIEF-{rec.company_id.id}-{rec.id}',
                severity='critical' if rec.high_risk_cod_hold_count > 0 else 'warning',
                _token=_PRO07_ALERT_TOKEN,
            )
            rec._write_briefing_guarded(
                {
                    'owner_alert_id': alert.id,
                    'state': 'notified',
                },
                _token=_AI_TOKEN,
            )
        return True
