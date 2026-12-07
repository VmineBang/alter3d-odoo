import math

from odoo import SUPERUSER_ID, _, api, fields, models
from odoo.exceptions import ValidationError

from .print_cost_profile import COST_GROUPS_CSV


class SaleOrderLinePrintEngine(models.Model):
    """P5-04 transparent 3D print quoting on sale.order.line with strict internal cost hiding."""

    _inherit = ['sale.order.line', 'alter3d.cost.privacy.mixin']
    _name = 'sale.order.line'

    _alter3d_cost_fields = frozenset({
        'alter3d_unit_cost',
        'alter3d_margin_dzd',
        'alter3d_pe_material_cost_dzd',
        'alter3d_pe_machine_cost_dzd',
        'alter3d_pe_energy_cost_dzd',
        'alter3d_pe_labor_cost_dzd',
        'alter3d_pe_postproc_cost_dzd',
        'alter3d_pe_wear_cost_dzd',
        'alter3d_pe_risk_cost_dzd',
        'alter3d_pe_internal_cost_dzd',
        'alter3d_pe_expected_margin_dzd',
        'alter3d_pe_expected_margin_pct',
    })

    alter3d_pe_is_print_line = fields.Boolean(string='3D Print Line', default=False)
    alter3d_pe_cost_profile_id = fields.Many2one(
        'alter3d.print.cost.profile',
        string='Print Cost Profile',
        check_company=True,
    )
    alter3d_pe_design_asset_id = fields.Many2one(
        'alter3d.file.asset',
        string='Design / Slicer Asset',
        check_company=True,
    )
    alter3d_pe_filament_grams = fields.Float(string='Model Filament (g)', digits=(12, 2), default=0.0)
    alter3d_pe_purge_grams = fields.Float(string='AMS / Purge / Support (g)', digits=(12, 2), default=0.0)
    alter3d_pe_total_grams = fields.Float(
        string='Total Estimated (g)',
        digits=(12, 2),
        compute='_compute_alter3d_pe_quote',
        store=True,
    )
    alter3d_pe_print_hours = fields.Float(string='Print Time (hrs)', digits=(10, 2), default=0.0)
    alter3d_pe_labor_hours = fields.Float(string='Operator Setup (hrs)', digits=(10, 2), default=0.0)
    alter3d_pe_postproc_hours = fields.Float(string='Post-Processing (hrs)', digits=(10, 2), default=0.0)
    alter3d_pe_setup_fee_dzd = fields.Monetary(
        string='Commercial Setup Fee (DA)',
        currency_field='currency_id',
        default=0.0,
    )
    alter3d_pe_design_fee_dzd = fields.Monetary(
        string='Commercial Design Fee (DA)',
        currency_field='currency_id',
        default=0.0,
    )
    alter3d_price_per_gram_dzd = fields.Float(
        string='Prix / gramme (DA)',
        digits=(12, 2),
        default=0.0,
    )
    alter3d_assigned_printers_count = fields.Integer(
        string='Imprimantes assignées',
        default=1,
    )
    alter3d_plate_count = fields.Integer(
        string='Nombre de plateaux',
        default=1,
    )
    alter3d_longest_plate_hours = fields.Float(
        string='Plateau le plus long (h)',
        digits=(10, 2),
        default=0.0,
    )
    alter3d_delay_safety_buffer_pct = fields.Float(
        string='Marge Sécurité Délai (%)',
        digits=(6, 2),
        default=30.0,
    )
    alter3d_parallel_print_hours = fields.Float(
        string='Temps parallèle estimé (h)',
        digits=(10, 2),
        compute='_compute_alter3d_pe_delay',
        store=True,
    )
    alter3d_buffered_print_hours = fields.Float(
        string='Temps avec sécurité (h)',
        digits=(10, 2),
        compute='_compute_alter3d_pe_delay',
        store=True,
    )
    alter3d_estimated_workshop_days = fields.Integer(
        string='Délai atelier estimé (jours)',
        compute='_compute_alter3d_pe_delay',
        store=True,
    )
    alter3d_pe_suggested_price_dzd = fields.Monetary(
        string='Suggested Unit Price / Floor (DA)',
        currency_field='currency_id',
        compute='_compute_alter3d_pe_quote',
        store=True,
    )
    alter3d_pe_print_job_ids = fields.One2many(
        'alter3d.print.job',
        'sale_line_id',
        string='Print Jobs',
    )

    # Strictly hidden internal cost & margin breakdown (Owner / Finance / Manager only)
    alter3d_pe_material_cost_dzd = fields.Monetary(
        string='Internal Material Cost (DA)',
        currency_field='currency_id',
        compute='_compute_alter3d_pe_quote',
        store=True,
        groups=COST_GROUPS_CSV,
    )
    alter3d_pe_machine_cost_dzd = fields.Monetary(
        string='Internal Machine Cost (DA)',
        currency_field='currency_id',
        compute='_compute_alter3d_pe_quote',
        store=True,
        groups=COST_GROUPS_CSV,
    )
    alter3d_pe_energy_cost_dzd = fields.Monetary(
        string='Internal Energy Cost (DA)',
        currency_field='currency_id',
        compute='_compute_alter3d_pe_quote',
        store=True,
        groups=COST_GROUPS_CSV,
    )
    alter3d_pe_labor_cost_dzd = fields.Monetary(
        string='Internal Labor Cost (DA)',
        currency_field='currency_id',
        compute='_compute_alter3d_pe_quote',
        store=True,
        groups=COST_GROUPS_CSV,
    )
    alter3d_pe_postproc_cost_dzd = fields.Monetary(
        string='Internal Post-Proc Cost (DA)',
        currency_field='currency_id',
        compute='_compute_alter3d_pe_quote',
        store=True,
        groups=COST_GROUPS_CSV,
    )
    alter3d_pe_wear_cost_dzd = fields.Monetary(
        string='Internal Nozzle/Plate Wear (DA)',
        currency_field='currency_id',
        compute='_compute_alter3d_pe_quote',
        store=True,
        groups=COST_GROUPS_CSV,
    )
    alter3d_pe_risk_cost_dzd = fields.Monetary(
        string='Internal Failure Risk Buffer (DA)',
        currency_field='currency_id',
        compute='_compute_alter3d_pe_quote',
        store=True,
        groups=COST_GROUPS_CSV,
    )
    alter3d_pe_internal_cost_dzd = fields.Monetary(
        string='Expected Unit Internal Cost (DA)',
        currency_field='currency_id',
        compute='_compute_alter3d_pe_quote',
        store=True,
        groups=COST_GROUPS_CSV,
    )
    alter3d_pe_expected_margin_dzd = fields.Monetary(
        string='Expected Line Margin (DA)',
        currency_field='currency_id',
        compute='_compute_alter3d_pe_quote',
        store=True,
        groups=COST_GROUPS_CSV,
    )
    alter3d_pe_expected_margin_pct = fields.Float(
        string='Expected Margin (%)',
        digits=(6, 2),
        compute='_compute_alter3d_pe_quote',
        store=True,
        groups=COST_GROUPS_CSV,
    )

    @api.onchange('alter3d_pe_design_asset_id')
    def _onchange_alter3d_pe_design_asset_id(self):
        if self.alter3d_pe_design_asset_id:
            asset = self.alter3d_pe_design_asset_id
            if asset.estimated_grams and not self.alter3d_pe_filament_grams:
                self.alter3d_pe_filament_grams = asset.estimated_grams
            if asset.estimated_hours and not self.alter3d_pe_print_hours:
                self.alter3d_pe_print_hours = asset.estimated_hours
            if getattr(asset, 'pro04_plate_count', 0):
                self.alter3d_plate_count = max(1, int(asset.pro04_plate_count))
            if getattr(asset, 'pro04_longest_plate_hours', 0.0):
                self.alter3d_longest_plate_hours = float(asset.pro04_longest_plate_hours)
            self.alter3d_pe_is_print_line = True
            if float(self.alter3d_price_per_gram_dzd or 0.0) > 0.0:
                self.price_unit = self._compute_gram_unit_price_dzd()

    @api.private
    def _compute_gram_unit_price_dzd(self):
        self.ensure_one()
        line_sudo = self.sudo()
        total_g = max(0.0, float(line_sudo.alter3d_pe_filament_grams or 0.0)) + max(
            0.0, float(line_sudo.alter3d_pe_purge_grams or 0.0)
        )
        rate = float(line_sudo.alter3d_price_per_gram_dzd or 0.0)
        setup = float(line_sudo.alter3d_pe_setup_fee_dzd or 0.0)
        design = float(line_sudo.alter3d_pe_design_fee_dzd or 0.0)
        return round(total_g * rate + setup + design, 2)

    @api.onchange(
        'alter3d_pe_is_print_line',
        'alter3d_price_per_gram_dzd',
        'alter3d_pe_filament_grams',
        'alter3d_pe_purge_grams',
        'alter3d_pe_setup_fee_dzd',
        'alter3d_pe_design_fee_dzd',
    )
    def _onchange_alter3d_price_per_gram_dzd(self):
        for line in self:
            if line.alter3d_pe_is_print_line and float(line.alter3d_price_per_gram_dzd or 0.0) > 0.0:
                line.price_unit = line._compute_gram_unit_price_dzd()

    @api.depends(
        'alter3d_pe_is_print_line',
        'alter3d_pe_print_hours',
        'alter3d_plate_count',
        'alter3d_longest_plate_hours',
        'alter3d_assigned_printers_count',
        'alter3d_delay_safety_buffer_pct',
    )
    def _compute_alter3d_pe_delay(self):
        for line in self:
            line_sudo = line.sudo()
            printers = max(1, int(line_sudo.alter3d_assigned_printers_count or 1))
            plate_count = max(1, int(line_sudo.alter3d_plate_count or 1))
            longest_plate_h = max(0.0, float(line_sudo.alter3d_longest_plate_hours or 0.0))
            print_hours = max(0.0, float(line_sudo.alter3d_pe_print_hours or 0.0))
            raw_buf = line_sudo.alter3d_delay_safety_buffer_pct
            buffer_pct = max(0.0, float(30.0 if raw_buf is False or raw_buf is None else raw_buf))
            if print_hours <= 0.0 and longest_plate_h <= 0.0:
                line_sudo.alter3d_parallel_print_hours = 0.0
                line_sudo.alter3d_buffered_print_hours = 0.0
                line_sudo.alter3d_estimated_workshop_days = 0
                continue
            changeover_hours = plate_count * 0.25 if print_hours > 0.0 else 0.0
            parallel = round(
                max(longest_plate_h, (print_hours + changeover_hours) / printers),
                2,
            )
            buffered = round(parallel * (1.0 + buffer_pct / 100.0), 2)
            days = int(math.ceil(buffered / 16.0)) if buffered > 0.0 else 0
            line_sudo.alter3d_parallel_print_hours = parallel
            line_sudo.alter3d_buffered_print_hours = buffered
            line_sudo.alter3d_estimated_workshop_days = days

    @api.depends(
        'alter3d_pe_is_print_line',
        'alter3d_pe_cost_profile_id',
        'alter3d_pe_filament_grams',
        'alter3d_pe_purge_grams',
        'alter3d_pe_print_hours',
        'alter3d_pe_labor_hours',
        'alter3d_pe_postproc_hours',
        'alter3d_pe_setup_fee_dzd',
        'alter3d_pe_design_fee_dzd',
        'price_unit',
        'product_uom_qty',
        'price_subtotal',
        'company_id',
    )
    def _compute_alter3d_pe_quote(self):
        Profile = self.env['alter3d.print.cost.profile'].sudo()
        for line in self:
            line_sudo = line.sudo()
            if not line_sudo.alter3d_pe_is_print_line:
                line_sudo.alter3d_pe_total_grams = 0.0
                line_sudo.alter3d_pe_suggested_price_dzd = 0.0
                line_sudo.alter3d_pe_material_cost_dzd = 0.0
                line_sudo.alter3d_pe_machine_cost_dzd = 0.0
                line_sudo.alter3d_pe_energy_cost_dzd = 0.0
                line_sudo.alter3d_pe_labor_cost_dzd = 0.0
                line_sudo.alter3d_pe_postproc_cost_dzd = 0.0
                line_sudo.alter3d_pe_wear_cost_dzd = 0.0
                line_sudo.alter3d_pe_risk_cost_dzd = 0.0
                line_sudo.alter3d_pe_internal_cost_dzd = 0.0
                line_sudo.alter3d_pe_expected_margin_dzd = 0.0
                line_sudo.alter3d_pe_expected_margin_pct = 0.0
                continue

            company = line_sudo.company_id or line_sudo.order_id.company_id or self.env.company
            prof = line_sudo.alter3d_pe_cost_profile_id or Profile._get_or_create_company_default(company)
            breakdown = prof._compute_quote_breakdown(
                filament_grams=line_sudo.alter3d_pe_filament_grams,
                purge_grams=line_sudo.alter3d_pe_purge_grams,
                print_hours=line_sudo.alter3d_pe_print_hours,
                labor_hours=line_sudo.alter3d_pe_labor_hours,
                postproc_hours=line_sudo.alter3d_pe_postproc_hours,
                commercial_setup_fee_dzd=line_sudo.alter3d_pe_setup_fee_dzd,
                design_fee_dzd=line_sudo.alter3d_pe_design_fee_dzd,
            )
            qty = max(0.0, float(line_sudo.product_uom_qty or 0.0))
            total_expected_cost = round(breakdown['internal_total_cost_dzd'] * qty, 2)
            revenue = float(line_sudo.price_subtotal or (float(line_sudo.price_unit or 0.0) * qty))
            margin_dzd = round(revenue - total_expected_cost, 2)
            margin_pct = round((margin_dzd / revenue) * 100.0, 2) if revenue > 0 else 0.0

            line_sudo.alter3d_pe_total_grams = breakdown['total_grams']
            line_sudo.alter3d_pe_suggested_price_dzd = breakdown['suggested_unit_price_dzd']
            line_sudo.alter3d_pe_material_cost_dzd = breakdown['material_cost_dzd']
            line_sudo.alter3d_pe_machine_cost_dzd = breakdown['machine_cost_dzd']
            line_sudo.alter3d_pe_energy_cost_dzd = breakdown['energy_cost_dzd']
            line_sudo.alter3d_pe_labor_cost_dzd = breakdown['labor_cost_dzd']
            line_sudo.alter3d_pe_postproc_cost_dzd = breakdown['postproc_cost_dzd']
            line_sudo.alter3d_pe_wear_cost_dzd = breakdown['wear_cost_dzd']
            line_sudo.alter3d_pe_risk_cost_dzd = breakdown['risk_cost_dzd']
            line_sudo.alter3d_pe_internal_cost_dzd = breakdown['internal_total_cost_dzd']
            line_sudo.alter3d_pe_expected_margin_dzd = margin_dzd
            line_sudo.alter3d_pe_expected_margin_pct = margin_pct

    @api.private
    def _alter3d_get_unit_cost(self):
        self.ensure_one()
        if self.sudo().alter3d_pe_is_print_line:
            return float(self.sudo().alter3d_pe_internal_cost_dzd or 0.0)
        return super()._alter3d_get_unit_cost()

    @api.depends('alter3d_pe_is_print_line', 'alter3d_pe_internal_cost_dzd')
    def _compute_alter3d_unit_cost(self):
        return super()._compute_alter3d_unit_cost()

    @api.constrains(
        'alter3d_pe_is_print_line',
        'price_unit',
        'discount',
        'alter3d_pe_suggested_price_dzd',
    )
    def _check_alter3d_pe_price_floor(self):
        user = self.env.user
        can_override = (
            self.env.uid == SUPERUSER_ID
            or user.has_group('alter3d_security.group_alter3d_owner')
            or user.has_group('alter3d_security.group_alter3d_manager')
        )
        for line in self:
            if not line.alter3d_pe_is_print_line:
                continue
            floor = float(line.sudo().alter3d_pe_suggested_price_dzd or 0.0)
            net_unit = float(line.price_unit or 0.0) * (1.0 - float(line.discount or 0.0) / 100.0)
            if floor > 0.0 and net_unit + 0.009 < floor and not can_override:
                raise ValidationError(_(
                    'Unit price (%(unit).2f DA) cannot be set below the calculated 3D print floor '
                    '(%(floor).2f DA) without Operational Owner or Manager approval.'
                ) % {'unit': net_unit, 'floor': floor})

    @api.private
    def _assert_pe_floor_for_caller(self):
        if self.env.uid == SUPERUSER_ID:
            return
        user = self.env['res.users'].sudo().browse(self.env.uid)
        if (
            user.has_group('alter3d_security.group_alter3d_owner')
            or user.has_group('alter3d_security.group_alter3d_manager')
        ):
            return
        for line in self:
            line_sudo = line.sudo()
            if not line_sudo.alter3d_pe_is_print_line:
                continue
            floor = float(line_sudo.alter3d_pe_suggested_price_dzd or 0.0)
            net_unit = float(line_sudo.price_unit or 0.0) * (1.0 - float(line_sudo.discount or 0.0) / 100.0)
            if floor > 0.0 and net_unit + 0.009 < floor:
                raise ValidationError(_(
                    'Unit price (%(unit).2f DA) cannot be set below the calculated 3D print floor '
                    '(%(floor).2f DA) without Operational Owner or Manager approval.'
                ) % {'unit': net_unit, 'floor': floor})

    @api.model_create_multi
    def create(self, vals_list):
        prepared_vals = []
        for vals in vals_list:
            row = dict(vals)
            if row.get('alter3d_pe_design_asset_id'):
                asset = self.env['alter3d.file.asset'].sudo().browse(row['alter3d_pe_design_asset_id'])
                if asset.exists():
                    if not row.get('alter3d_plate_count') and getattr(asset, 'pro04_plate_count', 0):
                        row['alter3d_plate_count'] = max(1, int(asset.pro04_plate_count))
                    if not row.get('alter3d_longest_plate_hours') and getattr(asset, 'pro04_longest_plate_hours', 0.0):
                        row['alter3d_longest_plate_hours'] = float(asset.pro04_longest_plate_hours)
            is_print = bool(row.get('alter3d_pe_is_print_line'))
            rate = float(row.get('alter3d_price_per_gram_dzd') or 0.0)
            explicit_price = float(row.get('price_unit') or 0.0) if 'price_unit' in row else 0.0
            if is_print and rate > 0.0 and explicit_price <= 0.0:
                f_g = max(0.0, float(row.get('alter3d_pe_filament_grams') or 0.0))
                p_g = max(0.0, float(row.get('alter3d_pe_purge_grams') or 0.0))
                setup = float(row.get('alter3d_pe_setup_fee_dzd') or 0.0)
                design = float(row.get('alter3d_pe_design_fee_dzd') or 0.0)
                row['price_unit'] = round((f_g + p_g) * rate + setup + design, 2)
            prepared_vals.append(row)
        lines = super().create(prepared_vals)
        lines._assert_pe_floor_for_caller()
        return lines

    def write(self, vals):
        explicit_positive_price = ('price_unit' in vals) and float(vals.get('price_unit') or 0.0) > 0.0
        gram_drivers = (
            'alter3d_price_per_gram_dzd',
            'alter3d_pe_filament_grams',
            'alter3d_pe_purge_grams',
            'alter3d_pe_setup_fee_dzd',
            'alter3d_pe_design_fee_dzd',
            'alter3d_pe_is_print_line',
        )
        res = super().write(vals)
        if not explicit_positive_price and not self.env.context.get('_skip_gram_price_sync'):
            if any(k in vals for k in gram_drivers) or (
                'price_unit' in vals and float(vals.get('price_unit') or 0.0) <= 0.0
            ):
                for line in self:
                    line_sudo = line.sudo()
                    if line_sudo.alter3d_pe_is_print_line and float(line_sudo.alter3d_price_per_gram_dzd or 0.0) > 0.0:
                        if any(k in vals for k in gram_drivers) or float(line_sudo.price_unit or 0.0) <= 0.0:
                            gram_price = line._compute_gram_unit_price_dzd()
                            line.with_context(_skip_gram_price_sync=True).write({'price_unit': gram_price})
        if any(
            k in vals
            for k in (
                'price_unit',
                'discount',
                'alter3d_pe_is_print_line',
                'alter3d_pe_filament_grams',
                'alter3d_pe_purge_grams',
                'alter3d_pe_print_hours',
                'alter3d_price_per_gram_dzd',
            )
        ):
            self._assert_pe_floor_for_caller()
        return res

    def action_pe_apply_suggested_price(self):
        """Apply transparent suggested unit price to the sale order line without exposing cost Breakdown."""
        for line in self:
            if not line.alter3d_pe_is_print_line:
                line.write({'alter3d_pe_is_print_line': True})
            suggested = float(line.sudo().alter3d_pe_suggested_price_dzd or 0.0)
            line.write({'price_unit': suggested})
        return True

    def action_pe_apply_gram_price(self):
        """Apply per-gram unit price (total_grams * rate + commercial setup + design fee) to the line."""
        for line in self:
            if not line.alter3d_pe_is_print_line:
                line.write({'alter3d_pe_is_print_line': True})
            if float(line.alter3d_price_per_gram_dzd or 0.0) <= 0.0:
                raise ValidationError(_('Veuillez renseigner un Prix / gramme (DA) strictement positif.'))
            gram_price = line._compute_gram_unit_price_dzd()
            line.write({'price_unit': gram_price})
        return True


class SaleOrderPrintEngine(models.Model):
    _inherit = 'sale.order'

    alter3d_print_job_ids = fields.One2many(
        'alter3d.print.job',
        'sale_order_id',
        string='3D Print Jobs',
    )
    alter3d_print_job_count = fields.Integer(
        string='Print Jobs',
        compute='_compute_alter3d_print_job_count',
    )
    alter3d_unpaid_disposition_ids = fields.One2many(
        'alter3d.print.unpaid.disposition',
        'sale_order_id',
        string='Unpaid Hold Dispositions',
    )
    alter3d_show_delay_on_pdf = fields.Boolean(
        string='Afficher le délai sur Devis / Proforma',
        default=False,
    )
    alter3d_estimated_delay_label = fields.Char(
        string='Délai atelier estimé',
        compute='_compute_alter3d_estimated_delay_label',
        store=True,
    )

    def _compute_alter3d_print_job_count(self):
        for order in self:
            order.alter3d_print_job_count = len(order.alter3d_print_job_ids)

    @api.depends(
        'order_line.alter3d_pe_is_print_line',
        'order_line.alter3d_estimated_workshop_days',
        'order_line.alter3d_buffered_print_hours',
        'commitment_date',
    )
    def _compute_alter3d_estimated_delay_label(self):
        for order in self:
            order_sudo = order.sudo()
            print_lines = order_sudo.order_line.filtered(
                lambda l: not l.display_type
                and (l.alter3d_pe_is_print_line or (l.alter3d_estimated_workshop_days or 0) > 0)
            )
            max_line_days = max((int(l.alter3d_estimated_workshop_days or 0) for l in print_lines), default=0)
            total_buffered_h = sum(float(l.alter3d_buffered_print_hours or 0.0) for l in print_lines)
            combined_days = int(math.ceil(total_buffered_h / 16.0)) if total_buffered_h > 0.0 else 0
            days = max(max_line_days, combined_days)
            if days == 1:
                order.alter3d_estimated_delay_label = '1 jour ouvré'
            elif days > 1:
                order.alter3d_estimated_delay_label = f'{days} jours ouvrés'
            elif order_sudo.commitment_date:
                order.alter3d_estimated_delay_label = order_sudo.commitment_date.strftime('%Y-%m-%d')
            else:
                order.alter3d_estimated_delay_label = ''

    @api.private
    def _alter3d_pe_has_unpaid_printed_hold(self):
        """Return True if a pay-later order has printed work and positive unpaid balance without Owner release."""
        self.ensure_one()
        order_sudo = self.sudo()
        printed_states = ('post_processing', 'qc_pending', 'ready', 'delivered')
        has_printed_work = any(
            j.state in printed_states
            or any(att.state == 'succeeded' for att in j.attempt_ids)
            for j in order_sudo.alter3d_print_job_ids
        )
        if not has_printed_work:
            return False

        # Compute unpaid balance from verified alter3d.sale.payment rows and posted invoices if present
        total_due = float(order_sudo.amount_total or 0.0)
        if total_due <= 0.009:
            return False

        verified_paid = 0.0
        if 'alter3d.sale.payment' in self.env:
            payments = self.env['alter3d.sale.payment'].sudo().search([
                ('sale_order_id', '=', order_sudo.id),
                ('state', '=', 'verified'),
            ]) if 'sale_order_id' in self.env['alter3d.sale.payment']._fields else self.env['alter3d.sale.payment'].sudo().search([
                ('order_id', '=', order_sudo.id),
                ('state', '=', 'verified'),
            ])
            verified_paid = sum(float(p.amount or 0.0) for p in payments)

        posted_invoices = order_sudo.invoice_ids.filtered(lambda m: m.state == 'posted' and m.move_type == 'out_invoice')
        if posted_invoices and all(float(inv.amount_residual or 0.0) <= 0.009 for inv in posted_invoices):
            return False

        outstanding = round(total_due - verified_paid, 2)
        if outstanding <= 0.009:
            return False

        latest_disp = self.env['alter3d.print.unpaid.disposition'].sudo().search(
            [('sale_order_id', '=', order_sudo.id)],
            order='id desc',
            limit=1,
        )
        if latest_disp and latest_disp.decision == 'release_handover':
            return False
        if getattr(order_sudo, 'alter3d_credit_released_by', False) and not latest_disp:
            return False
        return True

    def action_create_print_jobs(self):
        """Spawn Print Jobs for 3D Print lines on a confirmed Sales Order."""
        Job = self.env['alter3d.print.job']
        created = Job.browse()
        for order in self:
            if order.state not in ('sale', 'done'):
                raise ValidationError(_('Sales Order %s must be confirmed before generating Print Jobs.') % order.name)
            for line in order.order_line.filtered(lambda l: l.alter3d_pe_is_print_line and not l.display_type):
                existing = Job.search([('sale_line_id', '=', line.id), ('state', '!=', 'cancelled')], limit=1)
                if existing:
                    continue
                part_vals = []
                if line.alter3d_pe_design_asset_id:
                    asset = line.alter3d_pe_design_asset_id
                    ver = asset.current_version_id
                    part_vals.append((0, 0, {
                        'name': line.name or asset.name,
                        'design_asset_id': asset.id,
                        'design_version_id': ver.id if ver else False,
                        'quantity': max(1.0, float(line.product_uom_qty or 1.0)),
                        'estimated_grams': float(line.alter3d_pe_filament_grams or asset.estimated_grams or 0.0),
                        'estimated_purge_grams': float(line.alter3d_pe_purge_grams or 0.0),
                        'estimated_hours': float(line.alter3d_pe_print_hours or asset.estimated_hours or 0.0),
                        'nozzle_mm': (ver.nozzle_hint if ver and ver.nozzle_hint in ('0.2', '0.4', '0.6', '0.8') else '0.4'),
                    }))
                else:
                    part_vals.append((0, 0, {
                        'name': line.name or line.product_id.display_name or 'Printed Part',
                        'quantity': max(1.0, float(line.product_uom_qty or 1.0)),
                        'estimated_grams': float(line.alter3d_pe_filament_grams or 10.0),
                        'estimated_purge_grams': float(line.alter3d_pe_purge_grams or 0.0),
                        'estimated_hours': float(line.alter3d_pe_print_hours or 1.0),
                    }))
                job = Job.create({
                    'company_id': order.company_id.id,
                    'job_type': 'customer',
                    'partner_id': order.partner_id.id,
                    'sale_order_id': order.id,
                    'sale_line_id': line.id,
                    'order_ref_code': order.name,
                    'cost_profile_id': line.alter3d_pe_cost_profile_id.id or False,
                    'requested_qty': max(1.0, float(line.product_uom_qty or 1.0)),
                    'estimated_labor_hours': float(line.alter3d_pe_labor_hours or 0.0),
                    'estimated_postproc_hours': float(line.alter3d_pe_postproc_hours or 0.0),
                    'commercial_setup_fee_dzd': float(line.alter3d_pe_setup_fee_dzd or 0.0),
                    'commercial_design_fee_dzd': float(line.alter3d_pe_design_fee_dzd or 0.0),
                    'selling_price_dzd': float(line.price_subtotal or 0.0),
                    'part_ids': part_vals,
                })
                created |= job
        return created
