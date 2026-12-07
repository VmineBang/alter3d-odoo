from html import escape as html_escape
import re
from urllib.parse import quote as url_quote

from odoo import _, api, fields, models
from odoo.exceptions import AccessError

from ..models.brand_svg_renderer import (
    amount_to_french_dinars,
    format_dzd,
    format_qty,
    render_brand_svg_pages,
    render_business_cards_svg,
    render_fabrication_sheet_svg,
    render_part_label_svg,
)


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


def _fmt_time_fr(val):
    if not val:
        return ''
    try:
        dt = fields.Datetime.to_datetime(val)
        return dt.strftime('%H:%M')
    except Exception:
        return ''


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


def _company_address(company):
    if not company:
        return ''
    return _partner_address(company.partner_id) if getattr(company, 'partner_id', None) else (company.street or '')


def _company_contact(company):
    if not company:
        return ''
    phone = getattr(company, 'alter3d_contact_phone_1', None) or getattr(company, 'phone', None) or ''
    email = getattr(company, 'alter3d_contact_email_1', None) or getattr(company, 'email', None) or ''
    parts = [p.strip() for p in (phone, email) if p and str(p).strip()]
    return ' · '.join(parts)


def _hidden_barcode_meta(barcode_type, value):
    safe_val = url_quote(str(value or 'DRAFT'))
    safe_txt = html_escape(str(value or 'DRAFT'))
    return (
        f'<div style="display:none" data-barcode-type="{html_escape(barcode_type)}">'
        f'<span>{html_escape(barcode_type)}:{safe_txt}</span>'
        f'<img src="/report/barcode/?barcode_type={html_escape(barcode_type)}&amp;value={safe_val}&amp;width=360&amp;height=60" alt="barcode"/>'
        f'</div>'
    )


class Alter3dDocumentsReportMixin(models.AbstractModel):
    """P14-01..P14-04: Resolves active company layout config without exposing costs/secrets."""

    _name = 'alter3d.documents.report.mixin'
    _description = 'ALTER3D Phase 14 Document Report Mixin'

    _alter3d_report_model = None
    _alter3d_doc_type = None
    _alter3d_paper_size = 'a4'
    _alter3d_require_piece_commercial = False

    @api.model
    def _get_report_values(self, docids, data=None):
        docs = self.env[self._alter3d_report_model].browse(docids)
        docs.check_access('read')
        if self._alter3d_require_piece_commercial and not docs._has_piece_commercial_access():
            raise AccessError(_('BD-10b / B-04: Commercial customer slips are restricted from shop-floor roles.'))
        Layout = self.env['alter3d.document.layout.config']
        layouts_by_company = {}
        for doc in docs:
            co = doc.company_id
            if not self.env.su and co and (co.id not in self.env.companies.ids or co.id not in self.env.user.company_ids.ids):
                raise AccessError(_('Cross-company document report access is forbidden.'))
            if co.id not in layouts_by_company:
                layouts_by_company[co.id] = Layout._get_active_layout(
                    co, self._alter3d_doc_type, self._alter3d_paper_size
                )
        return {
            'doc_ids': docids,
            'doc_model': self._alter3d_report_model,
            'docs': docs,
            'data': data,
            'layouts_by_company': layouts_by_company,
        }


class ReportClientPieceReceptionA4(models.AbstractModel):
    _name = 'report.alter3d_documents.report_client_piece_reception_a4'
    _inherit = ['alter3d.documents.report.mixin']
    _description = 'Bon de Reception Piece Client A4 (Brand SVG)'
    _alter3d_report_model = 'alter3d.client.piece'
    _alter3d_doc_type = 'client_piece_receipt'
    _alter3d_paper_size = 'a4'
    _alter3d_page_mm = (210, 297)
    _alter3d_require_piece_commercial = True

    @api.model
    def _get_report_values(self, docids, data=None):
        values = super()._get_report_values(docids, data=data)
        svg_by_doc = {}
        for doc in values['docs']:
            purpose_map = dict(doc._fields['intake_purpose'].selection)
            state_map = dict(doc._fields['state'].selection)
            purpose_lbl = purpose_map.get(doc.intake_purpose, doc.intake_purpose or '')
            state_lbl = state_map.get(doc.state, doc.state or '')
            dt_src = doc.intake_date or doc.create_date
            barcode_val = doc.barcode or doc.name or ''
            if doc.state == 'cancelled':
                active_choice = 'Refusé'
            elif doc.is_fragile_disclaimer_accepted:
                active_choice = 'Conforme'
            else:
                active_choice = 'Avec réserves'

            header_fields = {
                'document-numero': doc.name or '',
                'document-date': _fmt_date_fr(dt_src),
                'mouvement-heure': _fmt_time_fr(dt_src),
                'mouvement-reference': barcode_val,
                'origine-identification': doc.partner_id.name or '',
                'origine-adresse': _partner_address(doc.partner_id),
                'origine-contact': _partner_contact(doc.partner_id),
                'origine-document': doc.sale_order_id.name if doc.sale_order_id else purpose_lbl,
                'transporteur': 'Dépôt direct client',
                'destination-identification': doc.company_id.name or '',
                'destination-adresse': _company_address(doc.company_id),
                'destination-contact': _company_contact(doc.company_id),
                'projet': purpose_lbl,
                'colis': f'{format_qty(doc.quantity)} pièce(s)',
            }
            lines = [{
                'reference': barcode_val,
                'designation': doc.piece_name or '',
                'detail': doc.piece_description or purpose_lbl,
                'lot': doc.name or '',
                'unite': 'u',
                'attendue': format_qty(doc.quantity),
                'recue': format_qty(doc.quantity),
                'etat': state_lbl,
            }]
            val_note = (
                f'Valeur déclarée : {format_dzd(doc.declared_value_dzd)} DA'
                if doc.declared_value_dzd else ''
            )
            totals_fields = {
                'observation-1': doc.intake_condition_notes or '',
                'observation-2': f"Clause fragilité acceptée : {'OUI' if doc.is_fragile_disclaimer_accepted else 'NON'}",
                'observation-3': val_note or (f'Retour prévu : {_fmt_date_fr(doc.expected_return_date)}' if doc.expected_return_date else ''),
                'observation-controle': f'Code128 : {barcode_val}',
            }
            svg_by_doc[doc.id] = render_brand_svg_pages(
                'bon-de-reception.svg',
                header_fields=header_fields,
                lines=lines,
                company=doc.company_id,
                active_choice=active_choice,
                totals_fields=totals_fields,
                page_size_mm=self._alter3d_page_mm,
                extra_meta_html=_hidden_barcode_meta('Code128', barcode_val),
                page_id_prefix=f'cpr_{self._alter3d_paper_size}_{doc.id}_',
                doc_family='bon_reception',
                doc_record=doc,
            )
        values['svg_html_by_doc'] = svg_by_doc
        return values


class ReportClientPieceReceptionA6(models.AbstractModel):
    _name = 'report.alter3d_documents.report_client_piece_reception_a6'
    _inherit = ['report.alter3d_documents.report_client_piece_reception_a4']
    _description = 'Bon de Reception Piece Client A6 (Brand SVG)'
    _alter3d_paper_size = 'a6'
    _alter3d_page_mm = (105, 148)


class ReportClientPieceExitA4(models.AbstractModel):
    _name = 'report.alter3d_documents.report_client_piece_exit_a4'
    _inherit = ['alter3d.documents.report.mixin']
    _description = 'Bon / Etat de Sortie Piece Client A4 (Brand SVG)'
    _alter3d_report_model = 'alter3d.client.piece'
    _alter3d_doc_type = 'client_piece_exit'
    _alter3d_paper_size = 'a4'
    _alter3d_page_mm = (210, 297)
    _alter3d_require_piece_commercial = True

    @api.model
    def _get_report_values(self, docids, data=None):
        values = super()._get_report_values(docids, data=data)
        svg_by_doc = {}
        for doc in values['docs']:
            cfg = doc.exit_config_id
            purpose_map = dict(doc._fields['intake_purpose'].selection)
            state_map = dict(doc._fields['state'].selection)
            purpose_lbl = purpose_map.get(doc.intake_purpose, doc.intake_purpose or '')
            state_lbl = state_map.get(doc.state, doc.state or '')
            dt_src = doc.returned_at or doc.write_date or doc.create_date
            barcode_val = doc.barcode or doc.name or ''
            recipient_name = doc.returned_to_name or doc.partner_id.name or ''
            active_choice = 'Remis' if doc.state == 'returned' else 'Préparé'
            scan_status = (
                'Scan Code128 vérifié'
                if doc.return_scan_verified
                else ('Override R-06 validé' if doc.return_override_used else 'En attente de scan Code128')
            )

            header_fields = {
                'document-numero': doc.name or '',
                'document-date': _fmt_date_fr(dt_src),
                'mouvement-heure': _fmt_time_fr(dt_src),
                'mouvement-reference': barcode_val,
                'origine-identification': doc.company_id.name or '',
                'origine-adresse': _company_address(doc.company_id),
                'origine-contact': _company_contact(doc.company_id),
                'origine-document': doc.sale_order_id.name if doc.sale_order_id else doc.name,
                'transporteur': f'Remis à : {recipient_name}' if recipient_name else 'Remise directe',
                'destination-identification': doc.partner_id.name or '',
                'destination-adresse': _partner_address(doc.partner_id),
                'destination-contact': _partner_contact(doc.partner_id),
                'projet': purpose_lbl,
                'colis': f'{format_qty(doc.quantity)} pièce(s)',
            }
            work_detail = (
                doc.exit_work_summary
                if ((not cfg or cfg.show_work_summary_on_exit) and doc.exit_work_summary)
                else (doc.piece_description or purpose_lbl)
            )
            lines = [{
                'reference': barcode_val,
                'designation': doc.piece_name or '',
                'detail': work_detail,
                'lot': doc.name or '',
                'unite': 'u',
                'quantite': format_qty(doc.quantity),
                'etat': state_lbl,
            }]
            val_note = ''
            if (not cfg or cfg.show_declared_value_on_exit) and doc.declared_value_dzd:
                val_note = f'Valeur déclarée : {format_dzd(doc.declared_value_dzd)} DA'
            clause_note = (cfg and cfg.exit_clause_fr) or (
                'Le client reconnaît avoir récupéré sa pièce physique après vérification de son état de sortie.'
            )
            totals_fields = {
                'observation-1': doc.exit_condition_notes or doc.intake_condition_notes or '',
                'observation-2': val_note or work_detail,
                'observation-3': clause_note,
                'observation-controle': f'{scan_status} · {barcode_val}',
            }
            svg_by_doc[doc.id] = render_brand_svg_pages(
                'etat-de-sortie.svg',
                header_fields=header_fields,
                lines=lines,
                company=doc.company_id,
                active_choice=active_choice,
                totals_fields=totals_fields,
                page_size_mm=self._alter3d_page_mm,
                extra_meta_html=_hidden_barcode_meta('Code128', barcode_val),
                page_id_prefix=f'cpe_{self._alter3d_paper_size}_{doc.id}_',
                doc_family='etat_sortie',
                doc_record=doc,
            )
        values['svg_html_by_doc'] = svg_by_doc
        return values


class ReportClientPieceExitA6(models.AbstractModel):
    _name = 'report.alter3d_documents.report_client_piece_exit_a6'
    _inherit = ['report.alter3d_documents.report_client_piece_exit_a4']
    _description = 'Bon / Etat de Sortie Piece Client A6 (Brand SVG)'
    _alter3d_paper_size = 'a6'
    _alter3d_page_mm = (105, 148)


class ReportStockPickingBrandSvgMixin(models.AbstractModel):
    """Shared stock.picking -> official 02-cornell SVG data extractor."""

    _name = 'alter3d.stock.picking.svg.mixin'
    _description = 'ALTER3D Stock Picking Brand SVG Mixin'

    @api.model
    def _extract_picking_moves(self, picking):
        moves = getattr(picking, 'move_ids', False)
        if not moves:
            moves = getattr(picking, 'move_ids_without_package', self.env['stock.move'])
        return moves.filtered(lambda m: m.state != 'cancel')

    @api.model
    def _move_lot_label(self, move):
        lots = move.move_line_ids.mapped('lot_id.name')
        lots = [lot for lot in lots if lot]
        return ', '.join(dict.fromkeys(lots)) if lots else '-'

    @api.model
    def _move_done_qty(self, move):
        if hasattr(move, 'quantity'):
            return float(move.quantity or 0.0)
        return float(getattr(move, 'quantity_done', 0.0) or 0.0)

    @api.model
    def _build_picking_svg(self, picking, is_reception=False, custom_doc_title=None):
        company = picking.company_id or self.env.company
        partner = picking.partner_id
        if partner:
            try:
                partner.check_access('read')
            except AccessError:
                partner = self.env['res.partner']
        moves = self._extract_picking_moves(picking)
        dt_src = picking.date_done or picking.scheduled_date or picking.create_date
        state_map = dict(picking._fields['state'].selection)
        state_lbl = state_map.get(picking.state, picking.state or '')

        if is_reception:
            orig_name = (partner.name if partner else '') or (picking.location_id.complete_name or '')
            orig_addr = _partner_address(partner) if partner else (picking.location_id.complete_name or '')
            orig_contact = _partner_contact(partner) if partner else ''
            dest_name = company.name or ''
            dest_addr = picking.location_dest_id.complete_name or _company_address(company)
            dest_contact = _company_contact(company)
        else:
            orig_name = company.name or ''
            orig_addr = picking.location_id.complete_name or _company_address(company)
            orig_contact = _company_contact(company)
            dest_name = (partner.name if partner else '') or (picking.location_dest_id.complete_name or '')
            dest_addr = _partner_address(partner) if partner else (picking.location_dest_id.complete_name or '')
            dest_contact = _partner_contact(partner) if partner else ''

        header_fields = {
            'document-numero': picking.name or '',
            'document-date': _fmt_date_fr(dt_src),
            'mouvement-heure': _fmt_time_fr(dt_src),
            'mouvement-reference': picking.origin or picking.name or '',
            'origine-identification': orig_name,
            'origine-adresse': orig_addr,
            'origine-contact': orig_contact,
            'origine-document': picking.origin or picking.picking_type_id.name or '',
            'transporteur': getattr(picking, 'carrier_tracking_ref', None) or picking.picking_type_id.name or 'Interne',
            'destination-identification': dest_name,
            'destination-adresse': dest_addr,
            'destination-contact': dest_contact,
            'projet': picking.origin or picking.picking_type_id.name or '',
            'colis': f'{len(moves)} ligne(s)',
        }

        lines = []
        any_partial = False
        for idx, move in enumerate(moves, start=1):
            demand = float(move.product_uom_qty or 0.0)
            done = self._move_done_qty(move)
            if picking.state == 'done' and done < demand:
                any_partial = True
            uom_name = move.product_uom.name if getattr(move, 'product_uom', False) else 'u'
            ref_code = move.product_id.default_code or f'ART-{idx:02d}'
            designation = move.product_id.name or getattr(move, 'description_picking', '') or ''
            detail = (getattr(move, 'description_picking', '') or '').strip()
            if detail == designation:
                detail = ''
            lot_lbl = self._move_lot_label(move)
            move_state = dict(move._fields['state'].selection).get(move.state, move.state or '')
            if is_reception:
                lines.append({
                    'reference': ref_code,
                    'designation': designation,
                    'detail': detail,
                    'lot': lot_lbl,
                    'unite': uom_name,
                    'attendue': format_qty(demand),
                    'recue': format_qty(done if done > 0 or picking.state == 'done' else demand),
                    'etat': move_state,
                })
            else:
                out_qty = done if (done > 0 or picking.state == 'done') else demand
                lines.append({
                    'reference': ref_code,
                    'designation': designation,
                    'detail': detail,
                    'lot': lot_lbl,
                    'unite': uom_name,
                    'quantite': format_qty(out_qty),
                    'etat': move_state,
                })

        if is_reception:
            if picking.state == 'cancel':
                active_choice = 'Refusé'
            elif picking.state == 'done':
                active_choice = 'Avec réserves' if any_partial else 'Conforme'
            else:
                active_choice = 'Avec réserves' if any_partial else None
            template_name = 'bon-de-reception.svg'
            prefix = f'sprec_{picking.id}_'
        else:
            if picking.state == 'done':
                active_choice = 'Partiellement remis' if any_partial else 'Remis'
            elif picking.state != 'cancel':
                active_choice = 'Préparé'
            else:
                active_choice = None
            template_name = 'etat-de-sortie.svg'
            prefix = f'spexit_{picking.id}_'

        note_text = (picking.note or '').strip() if hasattr(picking, 'note') else ''
        if '<' in note_text and '>' in note_text:
            note_text = re.sub(r'<[^>]+>', ' ', note_text).strip()

        totals_fields = {
            'observation-1': note_text or f'Opération : {picking.picking_type_id.name or ""}',
            'observation-2': f'Statut transfert : {state_lbl}',
            'observation-3': f'Source : {picking.location_id.complete_name} -> {picking.location_dest_id.complete_name}',
            'observation-controle': f'Code128 : {picking.name or ""}',
        }
        return render_brand_svg_pages(
            template_name,
            header_fields=header_fields,
            lines=lines,
            company=company,
            active_choice=active_choice,
            totals_fields=totals_fields,
            page_id_prefix=prefix,
            custom_doc_title=custom_doc_title,
        )


class ReportStockPickingEtatSortieA4(models.AbstractModel):
    _name = 'report.alter3d_documents.report_stock_picking_etat_sortie_a4'
    _inherit = ['alter3d.stock.picking.svg.mixin']
    _description = 'Alter 3D Print — Etat de Sortie Stock (A4 Brand SVG)'

    @api.model
    def _get_report_values(self, docids, data=None):
        docs = self.env['stock.picking'].browse(docids)
        docs.check_access('read')
        svg_by_doc = {doc.id: self._build_picking_svg(doc, is_reception=False) for doc in docs}
        return {
            'doc_ids': docids,
            'doc_model': 'stock.picking',
            'docs': docs,
            'data': data,
            'svg_html_by_doc': svg_by_doc,
        }


class ReportStockPickingBonReceptionA4(models.AbstractModel):
    _name = 'report.alter3d_documents.report_stock_picking_bon_reception_a4'
    _inherit = ['alter3d.stock.picking.svg.mixin']
    _description = 'Alter 3D Print — Bon de Reception Stock (A4 Brand SVG)'

    @api.model
    def _get_report_values(self, docids, data=None):
        docs = self.env['stock.picking'].browse(docids)
        docs.check_access('read')
        svg_by_doc = {doc.id: self._build_picking_svg(doc, is_reception=True) for doc in docs}
        return {
            'doc_ids': docids,
            'doc_model': 'stock.picking',
            'docs': docs,
            'data': data,
            'svg_html_by_doc': svg_by_doc,
        }


class ReportNativeStockDeliverySlip(models.AbstractModel):
    """Unify native Odoo Delivery Slip (stock.report_deliveryslip) with Brand SVG."""

    _name = 'report.stock.report_deliveryslip'
    _inherit = ['alter3d.stock.picking.svg.mixin']
    _description = 'Alter 3D Print — Native Delivery Slip Brand SVG'

    @api.model
    def _get_report_values(self, docids, data=None):
        docs = self.env['stock.picking'].browse(docids)
        docs.check_access('read')
        if not self.env.su:
            for doc in docs:
                if doc.company_id and (doc.company_id.id not in self.env.companies.ids or doc.company_id.id not in self.env.user.company_ids.ids):
                    raise AccessError(_('Cross-company stock report access is forbidden.'))
        svg_by_doc = {
            doc.id: self._build_picking_svg(doc, is_reception=(doc.picking_type_code == 'incoming'))
            for doc in docs
        }
        return {
            'doc_ids': docids,
            'doc_model': 'stock.picking',
            'docs': docs,
            'data': data,
            'svg_html_by_doc': svg_by_doc,
        }


class ReportNativeStockPickingOperations(models.AbstractModel):
    """Unify native Odoo Picking Operations (stock.report_picking) with Brand SVG."""

    _name = 'report.stock.report_picking'
    _inherit = ['report.stock.report_deliveryslip']
    _description = 'Alter 3D Print — Native Picking Operations Brand SVG'


class ReportNativeStockReturnSlip(models.AbstractModel):
    """Unify native Odoo Return Slip (stock.report_return_document) with Brand SVG."""

    _name = 'report.stock.report_return_document'
    _inherit = ['alter3d.stock.picking.svg.mixin']
    _description = 'Alter 3D Print — Native Return Slip Brand SVG'

    @api.model
    def _get_report_values(self, docids, data=None):
        docs = self.env['stock.picking'].browse(docids)
        docs.check_access('read')
        if not self.env.su:
            for doc in docs:
                if doc.company_id and (doc.company_id.id not in self.env.companies.ids or doc.company_id.id not in self.env.user.company_ids.ids):
                    raise AccessError(_('Cross-company return slip report access is forbidden.'))
        svg_by_doc = {
            doc.id: self._build_picking_svg(doc, is_reception=True, custom_doc_title='BON DE RETOUR')
            for doc in docs
        }
        return {
            'doc_ids': docids,
            'doc_model': 'stock.picking',
            'docs': docs,
            'data': data,
            'svg_html_by_doc': svg_by_doc,
        }


class ReportPurchaseOrderBrandSvgMixin(models.AbstractModel):
    """Unify Purchase Order & RFQ PDFs with official 02-cornell Brand SVG layout."""

    _name = 'alter3d.purchase.brand.svg.mixin'
    _description = 'ALTER3D Purchase Brand SVG Mixin'
    _alter3d_po_title = 'BON DE COMMANDE'

    @api.model
    def _build_po_svg(self, po):
        company = po.company_id or self.env.company
        partner = po.partner_id
        is_official = (getattr(company, 'alter3d_fiscal_mode', 'standard_private') != 'standard_private')

        header_fields = {
            'document-numero': po.name or 'DRAFT',
            'document-date': _fmt_date_fr(po.date_approve or po.date_order),
            'validite': _fmt_date_fr(po.date_planned) or 'Selon accord',
            'commande': po.partner_ref or po.origin or po.name or '',
            'vendeur-raison-sociale': partner.name or '',
            'vendeur-siege': _partner_address(partner),
            'vendeur-rc': (getattr(partner, 'alter3d_rc', None) or '') if is_official else '',
            'vendeur-nis': (getattr(partner, 'alter3d_nis', None) or '') if is_official else '',
            'vendeur-nif': (getattr(partner, 'alter3d_nif', None) or '') if is_official else '',
            'vendeur-ai': (getattr(partner, 'alter3d_ai', None) or '') if is_official else '',
            'client-raison-sociale': company.name or '',
            'client-adresse': _company_address(company),
            'client-forme-activite': 'Achats & Approvisionnements Atelier',
            'client-rc': (getattr(company, 'alter3d_company_rc', None) or '') if is_official else '',
            'client-nis': (getattr(company, 'alter3d_company_nis', None) or '') if is_official else '',
            'client-nif': (getattr(company, 'alter3d_company_nif', None) or '') if is_official else '',
            'client-ai': (getattr(company, 'alter3d_company_ai', None) or '') if is_official else '',
            'client-contact': _company_contact(company),
        }
        footer_fields = {
            'mode-reglement': po.payment_term_id.name if po.payment_term_id else 'Selon accord fournisseur',
            'delai-livraison': _fmt_date_fr(po.date_planned) or 'Livraison atelier',
            'coordonnees-paiement': f'Réf fournisseur : {po.partner_ref or "-"}',
        }
        lines = []
        product_lines = po.order_line.filtered(lambda ln: not ln.display_type)
        for idx, line in enumerate(product_lines, start=1):
            raw_lines = [s.strip() for s in str(line.name or '').splitlines() if s.strip()]
            desig = raw_lines[0] if raw_lines else (line.product_id.display_name or '')
            detail = ' · '.join(raw_lines[1:]) if len(raw_lines) > 1 else ''
            uom = getattr(line, 'product_uom_id', None) or getattr(line, 'product_uom', None)
            lines.append({
                'reference': (line.product_id.default_code if line.product_id else '') or f'PO{idx:02d}',
                'designation': desig,
                'detail': detail,
                'unite': uom.name if uom else 'u',
                'quantite': format_qty(line.product_qty),
                'prix-ht': format_dzd(line.price_unit),
                'taux': ', '.join(line.taxes_id.mapped('name')) if (is_official and getattr(line, 'taxes_id', False)) else '',
                'montant-ht': format_dzd(line.price_subtotal),
            })
        totals_fields = {
            'montant-total-ht': format_dzd(po.amount_untaxed),
            'montant-remise': format_dzd(0.0),
            'montant-frais': format_dzd(0.0),
            'montant-taxes': format_dzd(po.amount_tax if is_official else 0.0),
            'montant-ttc': format_dzd(po.amount_total),
            'montant-acompte': format_dzd(0.0),
            'taxes-nature': 'Bon de commande fournisseur',
            'ttc-en-lettres': amount_to_french_dinars(po.amount_total),
        }
        return render_brand_svg_pages(
            'devis.svg',
            header_fields=header_fields,
            lines=lines,
            company=company,
            totals_fields=totals_fields,
            footer_fields=footer_fields,
            page_id_prefix=f'po_{po.id}_',
            custom_doc_title=self._alter3d_po_title,
            custom_doc_category='APPROVISIONNEMENT FOURNISSEUR',
        )

    @api.model
    def _get_report_values(self, docids, data=None):
        docs = self.env['purchase.order'].browse(docids)
        docs.check_access('read')
        if not self.env.su:
            for doc in docs:
                if doc.company_id and (doc.company_id.id not in self.env.companies.ids or doc.company_id.id not in self.env.user.company_ids.ids):
                    raise AccessError(_('Cross-company purchase report access is forbidden.'))
        return {
            'doc_ids': docids,
            'doc_model': 'purchase.order',
            'docs': docs,
            'data': data,
            'svg_html_by_doc': {doc.id: self._build_po_svg(doc) for doc in docs},
        }


class ReportNativePurchaseOrder(models.AbstractModel):
    _name = 'report.purchase.report_purchaseorder'
    _inherit = ['alter3d.purchase.brand.svg.mixin']
    _description = 'Alter 3D Print — Bon de Commande Fournisseur Brand SVG'
    _alter3d_po_title = 'BON DE COMMANDE'


class ReportNativePurchaseQuotation(models.AbstractModel):
    _name = 'report.purchase.report_purchasequotation'
    _inherit = ['alter3d.purchase.brand.svg.mixin']
    _description = 'Alter 3D Print — Demande de Prix Fournisseur Brand SVG'
    _alter3d_po_title = 'DEMANDE DE PRIX'


class ReportPrintJobBrandSvgMixin(models.AbstractModel):
    """BD-10b safe workshop extractor: strictly technical fields only — NEVER reads customer PII or prices."""

    _name = 'alter3d.print.job.svg.mixin'
    _description = 'ALTER3D Print Job Brand SVG Mixin (Shop-Floor Blindfolded)'

    @api.model
    def _safe_job_payload(self, job):
        job_type_map = dict(job._fields['job_type'].selection)
        priority_map = dict(job._fields['priority'].selection)
        state_map = dict(job._fields['state'].selection)

        job_type_lbl = job_type_map.get(job.job_type, job.job_type or '')
        priority_lbl = priority_map.get(job.priority, job.priority or '')
        state_lbl = state_map.get(job.state, job.state or '')
        order_ref = (job.order_ref_code or 'INTERNAL').strip()

        parts = job.part_ids
        if parts:
            part_title = parts[0].name or order_ref
            parts_summary = 'Pièces : ' + ', '.join(
                f'{p.name} (x{format_qty(getattr(p, "quantity", 1))})' for p in parts[:4]
            )
        else:
            part_title = f'{job_type_lbl} — {order_ref}'
            parts_summary = f'Type : {job_type_lbl} · Ref atelier : {order_ref}'

        mat_parts = [job.required_material or 'PLA']
        if job.required_color:
            mat_parts.append(job.required_color)
        material_short = ' · '.join(mat_parts)
        material_full = f'{material_short} · Buse {job.required_nozzle_mm} mm'

        hash_tag = (job.approved_design_hash or '')[:10]
        rev_short = f'Q{format_qty(job.requested_qty)} · {job.required_nozzle_mm}mm'
        rev_full = f'Qté {format_qty(job.requested_qty)} · {state_lbl}' + (f' · {hash_tag}' if hash_tag else '')

        food_tag = ' · ALIMENTAIRE' if job.is_food_contact else ''
        spec_line = (
            f'REF {order_ref} · {job.required_nozzle_mm}MM · '
            f'{format_qty(job.estimated_total_grams)}G · {format_qty(job.estimated_print_hours)}H{food_tag}'
        )
        notes_lines = [
            f'Estimation : {format_qty(job.estimated_total_grams)} g filament · '
            f'{format_qty(job.estimated_print_hours)} h impression'
            + (' · Contact alimentaire' if job.is_food_contact else ''),
            parts_summary,
            f'Suivi atelier : {job.name} · Ref : {order_ref} · Priorité : {priority_lbl}',
        ]
        return {
            'part_title': part_title,
            'job_name': job.name or 'NEW',
            'ref_code': f'{job.name} ({order_ref})',
            'material_short': material_short,
            'material_full': material_full,
            'rev_short': rev_short,
            'rev_full': rev_full,
            'spec_line': spec_line,
            'subtitle': f'FICHE ATELIER · {job_type_lbl.upper()} · PRIORITÉ {priority_lbl.upper()}',
            'notes_lines': notes_lines,
        }


class ReportPrintJobFabricationSheetA4(models.AbstractModel):
    _name = 'report.alter3d_documents.report_print_job_fabrication_sheet_a4'
    _inherit = ['alter3d.print.job.svg.mixin']
    _description = 'Alter 3D Print — Fiche de Fabrication (A4 Brand SVG)'

    @api.model
    def _get_report_values(self, docids, data=None):
        docs = self.env['alter3d.print.job'].browse(docids)
        docs.check_access('read')
        svg_by_doc = {}
        for job in docs:
            payload = self._safe_job_payload(job)
            svg_by_doc[job.id] = render_fabrication_sheet_svg(
                part_title=payload['part_title'],
                ref_code=payload['ref_code'],
                material_spec=payload['material_full'],
                revision_state=payload['rev_full'],
                subtitle=payload['subtitle'],
                notes_lines=payload['notes_lines'],
                company=job.company_id,
                page_id_prefix=f'fab_{job.id}_',
                doc_record=job,
            )
        return {
            'doc_ids': docids,
            'doc_model': 'alter3d.print.job',
            'docs': docs,
            'data': data,
            'svg_html_by_doc': svg_by_doc,
        }


class ReportPrintJobPartLabel90x50(models.AbstractModel):
    _name = 'report.alter3d_documents.report_print_job_part_label_90x50'
    _inherit = ['alter3d.print.job.svg.mixin']
    _description = 'Alter 3D Print — Etiquette Piece Calibree Xprinter (Brand SVG)'

    @api.model
    def _get_report_values(self, docids, data=None):
        docs = self.env['alter3d.print.job'].browse(docids)
        docs.check_access('read')
        Calib = self.env['alter3d.printer.calibration']
        svg_by_doc = {}
        for job in docs:
            payload = self._safe_job_payload(job)
            label_mm = Calib._get_company_label_size_mm(job.company_id)
            svg_by_doc[job.id] = render_part_label_svg(
                part_title=payload['part_title'],
                part_ref=payload['job_name'],
                material=payload['material_short'],
                revision=payload['rev_short'],
                spec_line=payload['spec_line'],
                company=job.company_id,
                page_id_prefix=f'lbl_{job.id}_',
                label_size_mm=label_mm,
                doc_record=job,
            )
        return {
            'doc_ids': docids,
            'doc_model': 'alter3d.print.job',
            'docs': docs,
            'data': data,
            'svg_html_by_doc': svg_by_doc,
        }


class ReportMoldJobFabricationSheetA4(models.AbstractModel):
    """BD-10b safe Mold Workshop Fabrication Sheet: strictly technical fields, zero customer PII or prices."""

    _name = 'report.alter3d_documents.report_mold_job_fabrication_sheet_a4'
    _description = 'Alter 3D Print — Fiche de Fabrication Moule (A4 Brand SVG)'

    @api.model
    def _get_report_values(self, docids, data=None):
        docs = self.env['alter3d.mold.job'].browse(docids)
        docs.check_access('read')
        svg_by_doc = {}
        for job in docs:
            fam_map = dict(job._fields['mold_family'].selection)
            st_map = dict(job._fields['state'].selection)
            fam_lbl = fam_map.get(job.mold_family, job.mold_family or '')
            st_lbl = st_map.get(job.state, job.state or '')
            master_name = job.master_id.name if getattr(job, 'master_id', False) else fam_lbl
            notes = [
                f'Matière primaire prévue : {format_qty(getattr(job, "planned_primary_grams", 0.0))} g'
                + (' · Contact alimentaire CACQE' if getattr(job, 'is_food_contact', False) else ''),
                f'Famille moule : {fam_lbl} · Statut : {st_lbl}',
                f'Référence atelier : {job.name}',
            ]
            svg_by_doc[job.id] = render_fabrication_sheet_svg(
                part_title=master_name,
                ref_code=job.name or 'MOLD',
                material_spec=fam_lbl,
                revision_state=st_lbl,
                subtitle='FICHE ATELIER MOULAGE · 5 FAMILLES',
                notes_lines=notes,
                company=job.company_id,
                page_id_prefix=f'mfab_{job.id}_',
            )
        return {
            'doc_ids': docids,
            'doc_model': 'alter3d.mold.job',
            'docs': docs,
            'data': data,
            'svg_html_by_doc': svg_by_doc,
        }


class ReportCompanyBusinessCards55x85(models.AbstractModel):
    _name = 'report.alter3d_documents.report_company_business_cards_55x85'
    _description = 'Alter 3D Print — Cartes de Visite Co-Fondateurs (90x51.43mm Brand SVG)'

    @api.model
    def _get_report_values(self, docids, data=None):
        if not self.env.su and not self.env.user.has_group('alter3d_security.group_alter3d_owner'):
            raise AccessError(_('Co-Founders Business Cards are strictly restricted to Operational Owners.'))
        docs = self.env['res.company'].browse(docids)
        docs.check_access('read')
        if not self.env.su:
            allowed_ids = set(self.env.user.company_ids.ids)
            for co in docs:
                if co.id not in allowed_ids:
                    raise AccessError(_('Cross-company business card printing is forbidden.'))
        svg_by_doc = {
            co.id: render_business_cards_svg(company=co, page_id_prefix=f'bc_{co.id}_')
            for co in docs
        }
        return {
            'doc_ids': docids,
            'doc_model': 'res.company',
            'docs': docs,
            'data': data,
            'svg_html_by_doc': svg_by_doc,
        }


class ReportFoodGradeQrLabel(models.AbstractModel):
    """PRO-11: Fail-closed CACQE Food-Grade QR Certificate Sticker (Brand SVG + QR overlay)."""

    _name = 'report.alter3d_documents.report_food_grade_qr_label'
    _inherit = ['alter3d.documents.report.mixin']
    _description = 'PRO-11 CACQE Food-Grade QR Certificate Label (Brand SVG)'
    _alter3d_report_model = 'alter3d.mold.tooling'
    _alter3d_doc_type = 'food_grade_qr_label'
    _alter3d_paper_size = 'label_60x40'

    @api.model
    def _get_report_values(self, docids, data=None):
        docs = self.env['alter3d.mold.tooling'].browse(docids)
        docs._assert_food_grade_qr_eligible()
        values = super()._get_report_values(docids, data=data)
        svg_by_doc = {}
        for doc in values['docs']:
            qr_payload = url_quote(str(doc.food_grade_qr_payload or doc.food_grade_cert_ref or doc.code or ''))
            cert_ref = str(doc.food_grade_cert_ref or '')
            safe_cert = html_escape(cert_ref)
            overlay = (
                f'<img src="/report/barcode/?barcode_type=QR&amp;value={qr_payload}&amp;width=140&amp;height=140" '
                f'alt="CACQE QR" style="position:absolute;right:3mm;top:2.5mm;width:13mm;height:13mm;'
                f'background:#FFFFFF;padding:0.6mm;border:0.3mm solid #292929;"/>'
                f'<a href="urn:cacqe:{safe_cert}" style="position:absolute;left:0;bottom:0;font-size:1px;color:transparent;">'
                f'{safe_cert}</a>'
            )
            svg_by_doc[doc.id] = render_part_label_svg(
                part_title=doc.name or doc.code or 'Moule Alimentaire',
                part_ref=doc.code or '-',
                material=cert_ref,
                revision=f'{format_qty(doc.shrinkage_pct)}%',
                spec_line=f'ALIMENTAIRE · CACQE {cert_ref} · DÉCRET 16-299',
                company=doc.company_id,
                page_id_prefix=f'fgqr_{doc.id}_',
                label_size_mm=(60, 40),
                extra_overlay_html=overlay,
            )
        values['svg_html_by_doc'] = svg_by_doc
        return values


class ReportMoldToolingLabel(models.AbstractModel):
    _name = 'report.alter3d_documents.report_mold_tooling_label'
    _inherit = ['alter3d.documents.report.mixin']
    _description = 'Mold Tooling Shot-Life & Barcode Label (Brand SVG)'
    _alter3d_report_model = 'alter3d.mold.tooling'
    _alter3d_doc_type = 'production_form'
    _alter3d_paper_size = 'label_60x40'

    @api.model
    def _get_report_values(self, docids, data=None):
        values = super()._get_report_values(docids, data=data)
        svg_by_doc = {}
        for doc in values['docs']:
            code_q = url_quote(str(doc.code or 'MOLD'))
            overlay = (
                f'<img src="/report/barcode/?barcode_type=Code128&amp;value={code_q}&amp;width=320&amp;height=44" '
                f'alt="tooling-barcode" style="position:absolute;right:3mm;top:2.5mm;width:22mm;height:6mm;'
                f'background:#FFFFFF;padding:0.3mm;"/>'
            )
            svg_by_doc[doc.id] = render_part_label_svg(
                part_title=doc.name or doc.code or 'Tooling',
                part_ref=doc.code or '-',
                material=f'{doc.cycle_count}/{doc.max_cycles}',
                revision=f'{format_qty(doc.shot_life_used_pct)}%',
                spec_line=f'SHOTS {doc.cycle_count}/{doc.max_cycles} · ALERTE {doc.shot_life_alert} · RETRAIT {format_qty(doc.shrinkage_pct)}%',
                company=doc.company_id,
                page_id_prefix=f'tlbl_{doc.id}_',
                label_size_mm=(60, 40),
                extra_overlay_html=overlay,
            )
        values['svg_html_by_doc'] = svg_by_doc
        return values
