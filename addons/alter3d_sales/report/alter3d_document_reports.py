from html import escape as html_escape
import importlib.util
import pathlib
from urllib.parse import quote as url_quote

from markupsafe import Markup

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError

_BRAND_RENDERER = None


def _get_brand_renderer():
    """Load the pure-Python Brand SVG renderer without creating an Odoo module dependency cycle."""
    global _BRAND_RENDERER
    if _BRAND_RENDERER is None:
        renderer_path = (
            pathlib.Path(__file__).resolve().parents[2]
            / 'alter3d_documents'
            / 'models'
            / 'brand_svg_renderer.py'
        )
        spec = importlib.util.spec_from_file_location('alter3d_brand_svg_renderer', str(renderer_path))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        _BRAND_RENDERER = mod
    return _BRAND_RENDERER


def _fmt_date_fr(val):
    if not val:
        return ''
    try:
        dt = fields.Datetime.to_datetime(val)
        return dt.strftime('%d/%m/%Y')
    except Exception:
        try:
            d = fields.Date.to_date(val)
            return d.strftime('%d/%m/%Y')
        except Exception:
            return str(val)[:10]


def _partner_address(partner):
    if not partner:
        return ''
    parts = [
        getattr(partner, 'street', None),
        getattr(partner, 'street2', None),
        getattr(partner, 'zip', None),
        getattr(partner, 'city', None),
        getattr(getattr(partner, 'country_id', None), 'name', None),
    ]
    return ', '.join(str(p).strip() for p in parts if p and str(p).strip())


def _partner_contact(partner):
    if not partner:
        return ''
    parts = [getattr(partner, 'phone', None), getattr(partner, 'email', None)]
    return ' · '.join(str(p).strip() for p in parts if p and str(p).strip())


def _split_line_desc(raw_name):
    lines = [ln.strip() for ln in str(raw_name or '').splitlines() if ln.strip()]
    if not lines:
        return '', ''
    if len(lines) == 1:
        return lines[0], ''
    return lines[0], ' · '.join(lines[1:])


def _vendor_and_client_fields(company, partner, is_official):
    return {
        'vendeur-raison-sociale': company.name or '',
        'vendeur-siege': _partner_address(company.partner_id) if company.partner_id else (company.street or ''),
        'vendeur-rc': (company.alter3d_company_rc or '') if is_official else '',
        'vendeur-nis': (company.alter3d_company_nis or '') if is_official else '',
        'vendeur-nif': (company.alter3d_company_nif or '') if is_official else '',
        'vendeur-ai': (company.alter3d_company_ai or '') if is_official else '',
        'vendeur-capital': '',
        'vendeur-fax': '',
        'client-raison-sociale': partner.name or '',
        'client-adresse': _partner_address(partner),
        'client-forme-activite': getattr(partner, 'function', None) or (partner.commercial_company_name if partner.is_company else ''),
        'client-rc': (getattr(partner, 'alter3d_rc', None) or '') if is_official else '',
        'client-nis': (getattr(partner, 'alter3d_nis', None) or '') if is_official else '',
        'client-nif': (getattr(partner, 'alter3d_nif', None) or '') if is_official else '',
        'client-ai': (getattr(partner, 'alter3d_ai', None) or '') if is_official else '',
        'client-contact': _partner_contact(partner),
    }


def _hidden_commercial_meta(doc_mode_title, doc_num):
    safe_title = html_escape(str(doc_mode_title or ''))
    safe_num = url_quote(str(doc_num or 'DRAFT'))
    return (
        f'<div style="display:none" data-doc-mode-title="{safe_title}">'
        f'<span>{safe_title}</span>'
        f'<img src="/report/barcode/?barcode_type=Code128&amp;value={safe_num}&amp;width=360&amp;height=60" alt="Code128"/>'
        f'</div>'
    )


# Receipt states that no longer count as money received: the printed copy must say so, not just in a status line.
_VOID_RECEIPT_STAMPS = {'cancelled': 'ANNULÉ', 'rejected': 'REJETÉ'}


def _void_watermark_svg(stamp):
    """Diagonal red stamp drawn over the 1050x1485 brand page (centre 525, 742.5); it never intercepts clicks.

    `stamp` is one of the two fixed words above, never user text, so nothing here needs escaping.
    """
    return (
        '<g class="alter3d-void-watermark" pointer-events="none" aria-hidden="true" '
        'transform="rotate(-35 525 742.5)">'
        '<rect x="125" y="617.5" width="800" height="250" rx="28" ry="28" fill="none" '
        'stroke="#DC2626" stroke-opacity="0.35" stroke-width="12"/>'
        '<text x="525" y="806" text-anchor="middle" font-family="Montserrat, Arial, sans-serif" '
        'font-size="170" font-weight="800" textLength="700" lengthAdjust="spacingAndGlyphs" '
        'fill="#DC2626" fill-opacity="0.20" stroke="#DC2626" stroke-opacity="0.35" stroke-width="2">'
        f'{stamp}</text>'
        '</g>'
    )


def _build_option_1a_payment_info(renderer, total_amount, paid_amount, verified_payments=None):
    """Build Option 1A payment status ('Payé' / 'Partiellement réglé' / 'Non payé'), verified schedule & bold due line."""
    total = max(0.0, float(total_amount or 0.0))
    paid = max(0.0, float(paid_amount or 0.0))
    reste = max(0.0, round(total - paid, 2))
    if total > 0.009 and reste <= 0.009:
        status_fr = 'Payé'
    elif paid > 0.009:
        status_fr = 'Partiellement réglé'
    else:
        status_fr = 'Non payé'

    method_map = {
        'cash': 'Espèces',
        'ccp': 'CCP',
        'baridimob': 'BaridiMob',
        'bank': 'Virement',
        'courier_cod': 'COD',
    }
    pay_items = []
    for pay in (verified_payments or []):
        amt = float(pay.amount or 0.0)
        pct = round((amt / total) * 100.0) if total > 0.009 else 100
        m_lbl = method_map.get(pay.method, pay.method or '')
        pay_items.append(f'{_fmt_date_fr(pay.date)} ({pct}% · {m_lbl} : {renderer.format_dzd(amt)} DA)')

    bold_due_line = f'MONTANT DÛ / RESTE À PAYER : {renderer.format_dzd(reste)} DA · {status_fr}'
    if pay_items:
        schedule_line = f'Statut : {status_fr} · ' + ' + '.join(pay_items)
    else:
        schedule_line = f'Statut : {status_fr} · Reste à payer : {renderer.format_dzd(reste)} DA'
    return status_fr, reste, bold_due_line, schedule_line


class Alter3dDocumentReportMixin(models.AbstractModel):
    """R-22: shared report values + the official-output gate (RC, NIF, NIS, AI and an official fiscal mode)."""

    _name = 'alter3d.document.report.mixin'
    _description = 'ALTER3D Document Report Mixin'

    _alter3d_report_model = None

    @api.model
    def _get_report_values(self, docids, data=None):
        docs = self.env[self._alter3d_report_model].browse(docids)
        docs.check_access('read')
        for doc in docs:
            if not self.env.su:
                co = getattr(doc, 'company_id', False)
                if co and (co.id not in self.env.companies.ids or co.id not in self.env.user.company_ids.ids):
                    raise AccessError(_('Cross-company document report access is forbidden.'))
            mode = getattr(doc, 'alter3d_doc_mode', 'bon_simplifie')
            if mode == 'facture_officielle' and not doc.company_id._alter3d_official_ready():
                raise UserError(_(
                    'Facture Officielle cannot be printed: switch the company to an official fiscal mode and '
                    'fill its RC, NIF, NIS and AI, or use the Bon Simplifié mode.'
                ))
        return {
            'doc_ids': docids,
            'doc_model': self._alter3d_report_model,
            'docs': docs,
            'data': data,
        }


class ReportAlter3dSaleBrandSvgMixin(models.AbstractModel):
    """Shared sale.order -> official 02-cornell Devis / Proforma SVG builder (A4 210x297mm & A6 105x148mm)."""

    _name = 'alter3d.sale.brand.svg.mixin'
    _inherit = ['alter3d.document.report.mixin']
    _description = 'ALTER3D Sale Brand SVG Report Mixin'
    _alter3d_report_model = 'sale.order'
    _alter3d_svg_template = 'devis.svg'
    _alter3d_svg_prefix = 'devis_'
    _alter3d_page_mm = (210, 297)

    @api.model
    def _build_sale_order_svg(self, order):
        renderer = _get_brand_renderer()
        company = order.company_id
        partner = order.partner_id
        is_official = (order.alter3d_doc_mode == 'facture_officielle')
        doc_num = order.name or 'DRAFT'

        header_fields = {
            'document-numero': doc_num,
            'document-date': _fmt_date_fr(order.date_order),
            'validite': _fmt_date_fr(order.validity_date) or '30 jours',
            'commande': order.client_order_ref or order.alter3d_version_label or doc_num,
        }
        header_fields.update(_vendor_and_client_fields(company, partner, is_official))

        ver_pays = order.sudo().alter3d_payment_ids.filtered(lambda p: p.state == 'verified').sorted(
            key=lambda p: (p.date or fields.Date.today(), p.id)
        )
        _status_fr, _reste, bold_due_line, schedule_line = _build_option_1a_payment_info(
            renderer,
            order.amount_total,
            order.alter3d_paid_amount or 0.0,
            ver_pays,
        )
        if getattr(order, 'alter3d_show_delay_on_pdf', False):
            delay_val = (
                getattr(order, 'alter3d_estimated_delay_label', '')
                or _fmt_date_fr(order.commitment_date)
                or 'Selon planning atelier'
            )
        else:
            delay_val = '—'

        footer_fields = {
            'mode-reglement': order.payment_term_id.name if order.payment_term_id else 'Espèces / CCP / Virement',
            'delai-livraison': delay_val,
            'coordonnees-paiement': schedule_line,
        }

        lines = []
        discount_total = 0.0
        product_lines = order.order_line.filtered(lambda ln: not ln.display_type)
        for idx, line in enumerate(product_lines, start=1):
            designation, detail = _split_line_desc(line.name)
            uom = getattr(line, 'product_uom_id', None) or getattr(line, 'product_uom', None)
            qty = float(line.product_uom_qty or 0.0)
            unit_price = float(line.price_unit or 0.0)
            disc_pct = float(getattr(line, 'discount', 0.0) or 0.0)
            if disc_pct > 0:
                discount_total += qty * unit_price * (disc_pct / 100.0)
            tax_label = ', '.join(line.tax_ids.mapped('name')) if is_official else ''
            lines.append({
                'reference': (line.product_id.default_code if line.product_id else '') or f'L{idx:02d}',
                'designation': designation,
                'detail': detail,
                'unite': uom.name if uom else 'u',
                'quantite': renderer.format_qty(qty),
                'prix-ht': renderer.format_dzd(unit_price),
                'taux': tax_label,
                'montant-ht': renderer.format_dzd(line.price_subtotal),
            })

        taxes_note = (
            'Régime fiscal algérien applicable'
            if is_official
            else 'Document non fiscal — Bon simplifié'
        )
        eff_template = self._alter3d_svg_template
        if (
            self._name in ('report.sale.report_saleorder', 'report.sale.report_saleorder_raw')
            and getattr(order, 'alter3d_quote_stage', 'devis') == 'proforma'
        ):
            eff_template = 'facture-proforma.svg'

        obs_note = ''
        if eff_template == 'facture-proforma.svg':
            obs_note = (
                'Facture proforma — Ne vaut pas facture définitive'
                if is_official
                else 'Document non fiscal — Proforma interne'
            )

        totals_fields = {
            'montant-total-ht': renderer.format_dzd(order.amount_untaxed),
            'montant-remise': renderer.format_dzd(discount_total),
            'montant-frais': renderer.format_dzd(0.0),
            'montant-taxes': renderer.format_dzd(order.amount_tax if is_official else 0.0),
            'montant-ttc': renderer.format_dzd(order.amount_total),
            'montant-acompte': renderer.format_dzd(order.alter3d_paid_amount or 0.0),
            'montant-du-reste': bold_due_line,
            'taxes-nature': taxes_note,
            'ttc-en-lettres': renderer.amount_to_french_dinars(order.amount_total),
            'observation-1': obs_note,
        }
        mode_marker = 'DEVIS / PROFORMA' if is_official else 'DEVIS (privé)'
        doc_family = 'proforma' if eff_template == 'facture-proforma.svg' else 'devis'
        return renderer.render_brand_svg_pages(
            eff_template,
            header_fields=header_fields,
            lines=lines,
            company=company,
            totals_fields=totals_fields,
            footer_fields=footer_fields,
            page_size_mm=self._alter3d_page_mm,
            extra_meta_html=_hidden_commercial_meta(mode_marker, doc_num),
            page_id_prefix=f'{self._alter3d_svg_prefix}{order.id}_',
            doc_family=doc_family,
            doc_record=order,
        )

    @api.model
    def _get_report_values(self, docids, data=None):
        values = super()._get_report_values(docids, data=data)
        values['svg_html_by_doc'] = {
            doc.id: self._build_sale_order_svg(doc)
            for doc in values['docs']
        }
        return values


class ReportAlter3dBrandDevisSvgA4(models.AbstractModel):
    _name = 'report.alter3d_sales.report_brand_devis_svg_a4'
    _inherit = ['alter3d.sale.brand.svg.mixin']
    _description = 'Alter 3D Print — Devis Brand SVG (A4)'
    _alter3d_svg_template = 'devis.svg'
    _alter3d_svg_prefix = 'devis_'
    _alter3d_page_mm = (210, 297)


class ReportAlter3dBrandProformaSvgA4(models.AbstractModel):
    _name = 'report.alter3d_sales.report_brand_proforma_svg_a4'
    _inherit = ['alter3d.sale.brand.svg.mixin']
    _description = 'Alter 3D Print — Facture Proforma Brand SVG (A4)'
    _alter3d_svg_template = 'facture-proforma.svg'
    _alter3d_svg_prefix = 'proforma_'
    _alter3d_page_mm = (210, 297)


class ReportAlter3dQuoteA4(models.AbstractModel):
    _name = 'report.alter3d_sales.report_quote_a4'
    _inherit = ['alter3d.sale.brand.svg.mixin']
    _description = 'ALTER3D Quote A4 Report (Brand SVG)'
    _alter3d_svg_template = 'devis.svg'
    _alter3d_svg_prefix = 'qa4_'
    _alter3d_page_mm = (210, 297)


class ReportAlter3dQuoteA6(models.AbstractModel):
    _name = 'report.alter3d_sales.report_quote_a6'
    _inherit = ['alter3d.sale.brand.svg.mixin']
    _description = 'ALTER3D Quote A6 Report (Brand SVG)'
    _alter3d_svg_template = 'devis.svg'
    _alter3d_svg_prefix = 'qa6_'
    _alter3d_page_mm = (105, 148)


class ReportNativeSaleOrder(models.AbstractModel):
    _name = 'report.sale.report_saleorder'
    _inherit = ['alter3d.sale.brand.svg.mixin']
    _description = 'Alter 3D Print — Native Sale Order Brand SVG'
    _alter3d_svg_template = 'devis.svg'
    _alter3d_svg_prefix = 'nso_'


class ReportNativeSaleOrderRaw(models.AbstractModel):
    _name = 'report.sale.report_saleorder_raw'
    _inherit = ['alter3d.sale.brand.svg.mixin']
    _description = 'Alter 3D Print — Native Sale Order Raw Brand SVG'
    _alter3d_svg_template = 'devis.svg'
    _alter3d_svg_prefix = 'nsor_'


class ReportNativeSaleOrderProforma(models.AbstractModel):
    _name = 'report.sale.report_saleorder_pro_forma'
    _inherit = ['alter3d.sale.brand.svg.mixin']
    _description = 'Alter 3D Print — Native Pro-Forma Brand SVG'
    _alter3d_svg_template = 'facture-proforma.svg'
    _alter3d_svg_prefix = 'nsop_'


class ReportAlter3dInvoiceBrandSvgMixin(models.AbstractModel):
    """Shared account.move -> official 02-cornell Facture SVG builder (A4 210x297mm & A6 105x148mm)."""

    _name = 'alter3d.invoice.brand.svg.mixin'
    _inherit = ['alter3d.document.report.mixin']
    _description = 'ALTER3D Invoice Brand SVG Report Mixin'
    _alter3d_report_model = 'account.move'
    _alter3d_svg_prefix = 'fact_'
    _alter3d_page_mm = (210, 297)

    @api.model
    def _build_invoice_svg(self, move):
        renderer = _get_brand_renderer()
        company = move.company_id
        partner = move.partner_id
        is_official = (move.alter3d_doc_mode == 'facture_officielle')
        doc_num = move.name if (move.name and move.name != '/') else 'DRAFT'
        timbre_due = float(move.alter3d_timbre_due or 0.0) if is_official else 0.0

        header_fields = {
            'document-numero': doc_num,
            'document-date': _fmt_date_fr(move.invoice_date or move.date),
            'echeance': _fmt_date_fr(move.invoice_date_due or move.invoice_date or move.date),
            'montant-net': f'{renderer.format_dzd(move.amount_total)} DA',
        }
        header_fields.update(_vendor_and_client_fields(company, partner, is_official))

        pay_mode = (
            'Espèces'
            if getattr(move, 'alter3d_cash_settled', False)
            else (move.invoice_payment_term_id.name if move.invoice_payment_term_id else 'Virement / CCP / Espèces')
        )
        footer_fields = {
            'mode-reglement': pay_mode,
            'date-reglement': _fmt_date_fr(move.invoice_date_due or move.invoice_date),
            'coordonnees-paiement': 'Caisse / CCP / BaridiMob / Virement bancaire',
        }

        lines = []
        discount_total = 0.0
        product_lines = move.invoice_line_ids.filtered(lambda ln: ln.display_type == 'product')
        for idx, line in enumerate(product_lines, start=1):
            designation, detail = _split_line_desc(line.name)
            uom = getattr(line, 'product_uom_id', None)
            qty = float(line.quantity or 0.0)
            unit_price = float(line.price_unit or 0.0)
            disc_pct = float(getattr(line, 'discount', 0.0) or 0.0)
            if disc_pct > 0:
                discount_total += qty * unit_price * (disc_pct / 100.0)
            tax_label = ', '.join(line.tax_ids.mapped('name')) if is_official else ''
            lines.append({
                'reference': (line.product_id.default_code if line.product_id else '') or f'L{idx:02d}',
                'designation': designation,
                'detail': detail,
                'unite': uom.name if uom else 'u',
                'quantite': renderer.format_qty(qty),
                'prix-ht': renderer.format_dzd(unit_price),
                'taux': tax_label,
                'montant-ht': renderer.format_dzd(line.price_subtotal),
            })

        paid_amount = max(float(move.amount_total or 0.0) - float(move.amount_residual or 0.0), 0.0)
        sale_orders = (
            move.sudo().invoice_line_ids.mapped('sale_line_ids.order_id')
            | getattr(move.sudo(), 'alter3d_source_bl_ids', self.env['sale.order'].browse()).mapped('sale_order_id')
        )
        ver_pays = sale_orders.mapped('alter3d_payment_ids').filtered(lambda p: p.state == 'verified').sorted(
            key=lambda p: (p.date or fields.Date.today(), p.id)
        )
        if len(sale_orders) == 1 and ver_pays:
            paid_amount = max(
                paid_amount,
                min(float(move.amount_total or 0.0), sum(float(p.amount or 0.0) for p in ver_pays)),
            )
        _status_fr, _reste, bold_due_line, schedule_line = _build_option_1a_payment_info(
            renderer,
            move.amount_total,
            paid_amount,
            ver_pays,
        )
        footer_fields['coordonnees-paiement'] = schedule_line

        if is_official:
            taxes_note = (
                f'Taxes + Droit de timbre ({renderer.format_dzd(timbre_due)} DA)'
                if timbre_due > 0
                else 'Régime fiscal algérien applicable'
            )
            obs_note = f'Droit de timbre (espèces) : {renderer.format_dzd(timbre_due)} DA' if timbre_due > 0 else ''
            mode_marker = 'FACTURE'
        else:
            taxes_note = 'Document non fiscal — Bon simplifié'
            obs_note = 'BON SIMPLIFIÉ — Document non fiscal'
            mode_marker = 'BON SIMPLIFIÉ'

        totals_fields = {
            'montant-total-ht': renderer.format_dzd(move.amount_untaxed),
            'montant-remise': renderer.format_dzd(discount_total),
            'montant-frais': renderer.format_dzd(timbre_due),
            'montant-taxes': renderer.format_dzd(move.amount_tax if is_official else 0.0),
            'montant-ttc': renderer.format_dzd(move.amount_total),
            'montant-acompte': renderer.format_dzd(paid_amount),
            'montant-du-reste': bold_due_line,
            'taxes-nature': taxes_note,
            'ttc-en-lettres': renderer.amount_to_french_dinars(move.amount_total),
            'observation-1': obs_note,
        }
        inv_family = 'facture' if is_official else 'bon_simplifie'
        return renderer.render_brand_svg_pages(
            'facture.svg',
            header_fields=header_fields,
            lines=lines,
            company=company,
            totals_fields=totals_fields,
            footer_fields=footer_fields,
            page_size_mm=self._alter3d_page_mm,
            custom_doc_title='FACTURE' if is_official else 'BON SIMPLIFIÉ',
            custom_doc_category=None if is_official else 'DOCUMENT NON FISCAL',
            extra_meta_html=_hidden_commercial_meta(mode_marker, doc_num),
            page_id_prefix=f'{self._alter3d_svg_prefix}{move.id}_',
            doc_family=inv_family,
            doc_record=move,
        )

    @api.model
    def _get_report_values(self, docids, data=None):
        values = super()._get_report_values(docids, data=data)
        values['svg_html_by_doc'] = {
            doc.id: self._build_invoice_svg(doc)
            for doc in values['docs']
        }
        return values


class ReportAlter3dBrandFactureSvgA4(models.AbstractModel):
    _name = 'report.alter3d_sales.report_brand_facture_svg_a4'
    _inherit = ['alter3d.invoice.brand.svg.mixin']
    _description = 'Alter 3D Print — Facture Brand SVG (A4)'
    _alter3d_svg_prefix = 'fact_'
    _alter3d_page_mm = (210, 297)


class ReportAlter3dInvoiceA4(models.AbstractModel):
    _name = 'report.alter3d_sales.report_invoice_a4'
    _inherit = ['alter3d.invoice.brand.svg.mixin']
    _description = 'ALTER3D Invoice A4 Report (Brand SVG)'
    _alter3d_svg_prefix = 'inva4_'
    _alter3d_page_mm = (210, 297)


class ReportAlter3dInvoiceA6(models.AbstractModel):
    _name = 'report.alter3d_sales.report_invoice_a6'
    _inherit = ['alter3d.invoice.brand.svg.mixin']
    _description = 'ALTER3D Invoice A6 Report (Brand SVG)'
    _alter3d_svg_prefix = 'inva6_'
    _alter3d_page_mm = (105, 148)


class ReportNativeAccountInvoice(models.AbstractModel):
    _name = 'report.account.report_invoice'
    _inherit = ['alter3d.invoice.brand.svg.mixin']
    _description = 'Alter 3D Print — Native Invoice Brand SVG'
    _alter3d_svg_prefix = 'ninv_'


class ReportNativeAccountInvoiceWithPayments(models.AbstractModel):
    _name = 'report.account.report_invoice_with_payments'
    _inherit = ['alter3d.invoice.brand.svg.mixin']
    _description = 'Alter 3D Print — Native Invoice with Payments Brand SVG'
    _alter3d_svg_prefix = 'ninvp_'


class ReportAlter3dPaymentReceiptMixin(models.AbstractModel):
    """Payment / Deposit Receipt rendered with official 02-cornell Brand SVG."""

    _name = 'alter3d.payment.receipt.svg.mixin'
    _inherit = ['alter3d.document.report.mixin']
    _description = 'ALTER3D Payment Receipt Brand SVG Mixin'
    _alter3d_report_model = 'alter3d.sale.payment'
    _alter3d_page_mm = (105, 148)
    _alter3d_svg_prefix = 'rec_'

    @api.model
    def _build_receipt_svg(self, payment):
        renderer = _get_brand_renderer()
        company = payment.company_id
        partner = payment.partner_id
        order = payment.order_id
        doc_num = payment.name or 'DRAFT'
        kind_lbl = {'deposit': 'Acompte', 'advance': 'Avance', 'balance': 'Solde'}.get(payment.kind, payment.kind or '')
        method_lbl = {
            'cash': 'Espèces',
            'ccp': 'CCP',
            'baridimob': 'BaridiMob',
            'bank': 'Virement',
        }.get(payment.method, payment.method or '')
        status_lbl = {
            'verified': 'Vérifié par le propriétaire',
            'cancelled': 'ANNULÉ',
            'rejected': 'REJETÉ',
        }.get(payment.state, 'En attente de vérification')
        balance_due = float(order.alter3d_balance_due or 0.0) if order else 0.0

        header_fields = {
            'document-numero': doc_num,
            'document-date': _fmt_date_fr(payment.date),
            'echeance': order.name if order else '-',
            'montant-net': f'{renderer.format_dzd(payment.amount)} DA',
        }
        header_fields.update(_vendor_and_client_fields(company, partner, False))
        footer_fields = {
            'mode-reglement': f'{method_lbl} ({kind_lbl})',
            'date-reglement': _fmt_date_fr(payment.date),
            'coordonnees-paiement': f'Statut : {status_lbl}' + (f' · Réf : {payment.reference}' if payment.reference else ''),
        }
        lines = [{
            'reference': doc_num,
            'designation': f'{kind_lbl} sur commande {order.name if order else ""}'.strip(),
            'detail': f'{status_lbl} · Mode : {method_lbl}',
            'unite': 'u',
            'quantite': '1',
            'prix-ht': renderer.format_dzd(payment.amount),
            'taux': '',
            'montant-ht': renderer.format_dzd(payment.amount),
        }]
        totals_fields = {
            'montant-total-ht': renderer.format_dzd(order.amount_total if order else payment.amount),
            'montant-remise': renderer.format_dzd(0.0),
            'montant-frais': renderer.format_dzd(0.0),
            'montant-taxes': renderer.format_dzd(0.0),
            'montant-ttc': renderer.format_dzd(payment.amount),
            'montant-acompte': renderer.format_dzd(balance_due),
            'taxes-nature': f'{status_lbl} — Reste à payer sur commande : {renderer.format_dzd(balance_due)} DA',
            'ttc-en-lettres': renderer.amount_to_french_dinars(payment.amount),
            'observation-1': status_lbl,
        }

        stamp = _VOID_RECEIPT_STAMPS.get(payment.state)
        if stamp:
            # N-1: a void or rejected receipt is not money received. Zero every amount a reader could total up and
            # keep the original figure visible in the text only. The header cell is 230 wide at 26px, so the stamp
            # follows the zero without brackets (with them it measures 233 and prints cut as "ANNUL…").
            orig = renderer.format_dzd(payment.amount)
            zero = renderer.format_dzd(0.0)
            header_fields['montant-net'] = f'{zero} DA {stamp}'
            lines[0]['designation'] = f'[{stamp}] {lines[0]["designation"]} (montant initial : {orig} DA)'
            lines[0]['prix-ht'] = zero
            lines[0]['montant-ht'] = zero
            totals_fields['montant-total-ht'] = zero
            totals_fields['montant-ttc'] = zero
            totals_fields['montant-acompte'] = zero
            totals_fields['ttc-en-lettres'] = f'{stamp} — zéro dinar algérien (reçu initial de {orig} DA invalidé)'
            # A void receipt collected nothing, so it must not print the order's balance as "Reste à payer".
            totals_fields['taxes-nature'] = f'{stamp} — Aucun règlement encaissé sur ce reçu.'
            reason = (payment.void_reason or '').strip()
            if reason:
                # The renderer writes field values as XML text, so the owner's free text is escaped there.
                totals_fields['observation-1'] = f'{stamp} — Motif : {reason}'

        pages = renderer.render_brand_svg_pages(
            'facture.svg',
            header_fields=header_fields,
            lines=lines,
            company=company,
            totals_fields=totals_fields,
            footer_fields=footer_fields,
            page_size_mm=self._alter3d_page_mm,
            extra_meta_html=_hidden_commercial_meta(f'REÇU · {status_lbl}', doc_num),
            page_id_prefix=f'{self._alter3d_svg_prefix}{payment.id}_',
            custom_doc_title='REÇU DE PAIEMENT',
            custom_doc_category='QUITTANCE RÈGLEMENT CLIENT',
            doc_family='payment_receipt',
        )
        if stamp:
            # One </svg> per page (the template has no nested svg): the stamp goes last so it sits on top.
            pages = Markup(str(pages).replace('</svg>', _void_watermark_svg(stamp) + '</svg>'))
        return pages

    @api.model
    def _get_report_values(self, docids, data=None):
        values = super()._get_report_values(docids, data=data)
        values['svg_html_by_doc'] = {
            doc.id: self._build_receipt_svg(doc)
            for doc in values['docs']
        }
        return values


class ReportAlter3dPaymentReceiptA6(models.AbstractModel):
    _name = 'report.alter3d_sales.report_payment_receipt_a6'
    _inherit = ['alter3d.payment.receipt.svg.mixin']
    _description = 'ALTER3D Payment Receipt A6 Report (Brand SVG)'
    _alter3d_page_mm = (105, 148)
    _alter3d_svg_prefix = 'reca6_'


class ReportAlter3dPaymentReceiptA4(models.AbstractModel):
    _name = 'report.alter3d_sales.report_payment_receipt_a4'
    _inherit = ['alter3d.payment.receipt.svg.mixin']
    _description = 'ALTER3D Payment Receipt A4 Report (Brand SVG)'
    _alter3d_page_mm = (210, 297)
    _alter3d_svg_prefix = 'reca4_'


class ReportAlter3dBonLivraisonSvgMixin(models.AbstractModel):
    """Non-fiscal Algerian BON DE LIVRAISON (A4 & A6): ZERO fiscal IDs (RC/NIF/NIS/AI) & ZERO TVA/HT labels."""

    _name = 'alter3d.bon.livraison.svg.mixin'
    _inherit = ['alter3d.document.report.mixin']
    _description = 'Alter 3D Print — Bon de Livraison Brand SVG Mixin'
    _alter3d_report_model = 'alter3d.bon.livraison'
    _alter3d_page_mm = (210, 297)
    _alter3d_svg_prefix = 'bl_'

    @api.model
    def _build_bl_svg(self, bl):
        renderer = _get_brand_renderer()
        company = bl.company_id
        partner = bl.partner_id
        doc_num = bl.name or 'BL'
        so = bl.sudo().sale_order_id
        ver_pays = (
            so.alter3d_payment_ids.filtered(lambda p: p.state == 'verified').sorted(
                key=lambda p: (p.date or fields.Date.today(), p.id)
            )
            if so
            else self.env['alter3d.sale.payment'].browse()
        )
        status_fr, _reste, bold_due_line, schedule_line = _build_option_1a_payment_info(
            renderer,
            bl.amount_total,
            bl.paid_amount,
            ver_pays,
        )

        # Strictly pass is_official=False so RC/NIF/NIS/AI are ALWAYS blank even on official companies!
        header_fields = {
            'document-numero': doc_num,
            'document-date': _fmt_date_fr(bl.date_bl),
            'validite': so.name if so else doc_num,
            'commande': status_fr,
        }
        header_fields.update(_vendor_and_client_fields(company, partner, False))

        gate_labels = {
            'pending': 'En attente de règlement',
            'paid_full': 'Payé intégralement',
            'cod_authorized': 'Contre-Remboursement (COD)',
            'b2b_credit_approved': 'Compte B2B / Accord Atelier',
        }
        footer_fields = {
            'mode-reglement': gate_labels.get(bl.payment_gate_state, 'À la livraison'),
            'delai-livraison': bl.recipient_name or partner.name or 'Remise atelier / transporteur',
            'coordonnees-paiement': schedule_line,
        }

        lines = []
        for idx, ln in enumerate(bl.line_ids, start=1):
            designation, detail = _split_line_desc(ln.description)
            lines.append({
                'reference': (ln.product_id.default_code if ln.product_id else '') or f'P{idx:02d}',
                'designation': designation,
                'detail': detail,
                'unite': ln.uom_id.name if ln.uom_id else 'u',
                'quantite': renderer.format_qty(ln.quantity),
                'prix-ht': renderer.format_dzd(round(ln.price_unit * (1.0 - (ln.discount or 0.0) / 100.0), 2)),
                'taux': '',
                'montant-ht': renderer.format_dzd(ln.subtotal),
            })

        totals_fields = {
            'montant-total-ht': renderer.format_dzd(bl.amount_total),
            'montant-remise': renderer.format_dzd(0.0),
            'montant-frais': renderer.format_dzd(0.0),
            'montant-taxes': renderer.format_dzd(bl.paid_amount),
            'montant-ttc': renderer.format_dzd(bl.balance_due),
            'montant-acompte': renderer.format_dzd(bl.amount_total),
            'montant-du-reste': bold_due_line,
            'taxes-nature': schedule_line,
            'ttc-en-lettres': renderer.amount_to_french_dinars(bl.amount_total),
            'observation-1': bl.notes or "Bon de Livraison — Document d'accompagnement atelier (non fiscal)",
        }
        return renderer.render_brand_svg_pages(
            'devis.svg',
            header_fields=header_fields,
            lines=lines,
            company=company,
            totals_fields=totals_fields,
            footer_fields=footer_fields,
            page_size_mm=self._alter3d_page_mm,
            custom_doc_title='BON DE LIVRAISON',
            custom_doc_category='LIVRAISON & REMISE CLIENT',
            extra_meta_html=_hidden_commercial_meta('BON DE LIVRAISON', doc_num),
            page_id_prefix=f'{self._alter3d_svg_prefix}{bl.id}_',
            doc_family='bon_livraison',
            doc_record=bl,
        )

    @api.model
    def _get_report_values(self, docids, data=None):
        values = super()._get_report_values(docids, data=data)
        values['svg_html_by_doc'] = {
            doc.id: self._build_bl_svg(doc)
            for doc in values['docs']
        }
        return values


class ReportAlter3dBonLivraisonA4(models.AbstractModel):
    _name = 'report.alter3d_sales.report_bon_livraison_a4'
    _inherit = ['alter3d.bon.livraison.svg.mixin']
    _description = 'Alter 3D Print — Bon de Livraison Brand SVG (A4)'
    _alter3d_page_mm = (210, 297)
    _alter3d_svg_prefix = 'bla4_'


class ReportAlter3dBonLivraisonA6(models.AbstractModel):
    _name = 'report.alter3d_sales.report_bon_livraison_a6'
    _inherit = ['alter3d.bon.livraison.svg.mixin']
    _description = 'Alter 3D Print — Bon de Livraison Brand SVG (A6)'
    _alter3d_page_mm = (105, 148)
    _alter3d_svg_prefix = 'bla6_'
