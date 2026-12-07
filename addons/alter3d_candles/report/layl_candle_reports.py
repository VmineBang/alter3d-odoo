import pathlib
import xml.etree.ElementTree as ET

from markupsafe import Markup

from odoo import _, api, fields, models
from odoo.exceptions import AccessError


LAYL_BRAND_DIR = pathlib.Path(__file__).resolve().parent.parent / 'static' / 'brand'


class ReportLaylCandleBatchA4(models.AbstractModel):
    """Official Layl (ليل) Night & Wax Make-to-Stock Batch Sheet & Jar Label Report."""

    _name = 'report.alter3d_candles.report_layl_candle_batch_a4'
    _description = 'Layl — Fiche de Lot & Étiquette Bougie (Night & Wax)'

    @api.model
    def _render_layl_label_svg(self, batch):
        svg_path = LAYL_BRAND_DIR / 'layl-candle-label-wax.svg'
        if not svg_path.is_file():
            return Markup('')
        raw = svg_path.read_text(encoding='utf-8')
        try:
            svg_ns = 'http://www.w3.org/2000/svg'
            ET.register_namespace('', svg_ns)
            root = ET.fromstring(raw.encode('utf-8'))
            slot = root.find(f'.//{{{svg_ns}}}g[@id="master-label-product-name"]')
            if slot is not None and batch:
                prod_title = (batch.product_id.display_name or 'Bougie Parfumée')[:34]
                lot_lbl = f'LOT {batch.name or "DRAFT"} · CIRE NATURELLE'
                t1 = ET.SubElement(slot, f'{{{svg_ns}}}text', {
                    'x': '210', 'y': '432', 'text-anchor': 'middle',
                    'font-family': 'Georgia, "Times New Roman", serif',
                    'font-size': '15', 'fill': '#221E1B',
                })
                t1.text = prod_title
                t2 = ET.SubElement(slot, f'{{{svg_ns}}}text', {
                    'x': '210', 'y': '456', 'text-anchor': 'middle',
                    'font-family': 'Arial, sans-serif',
                    'font-size': '10', 'letter-spacing': '1.2', 'fill': '#6A6158',
                })
                t2.text = lot_lbl
            root.attrib['width'] = '420'
            root.attrib['height'] = '260'
            root.attrib['style'] = 'width:420px;height:260px;display:block;margin:0 auto;'
            return Markup(ET.tostring(root, encoding='unicode'))
        except ET.ParseError:
            return Markup('')

    @api.model
    def _get_report_values(self, docids, data=None):
        docs = self.env['alter3d.candle.batch'].browse(docids)
        docs.check_access('read')
        if not self.env.su:
            user = self.env.user
            if not (
                user.has_group('alter3d_candles.group_alter3d_candle_ui_enabled')
                or user.has_group('alter3d_security.group_alter3d_owner')
            ):
                raise AccessError(_('Layl candle batch report is restricted while Layl is on hold.'))
            for doc in docs:
                if doc.company_id.id not in self.env.companies.ids or doc.company_id.id not in user.company_ids.ids:
                    raise AccessError(_('Cross-company Layl candle batch report access refused.'))

        logo_svg = ''
        logo_path = LAYL_BRAND_DIR / 'layl-compact-dark.svg'
        if not logo_path.is_file():
            logo_path = LAYL_BRAND_DIR / 'layl-horizontal.svg'
        if logo_path.is_file():
            raw_logo = logo_path.read_text(encoding='utf-8')
            try:
                lroot = ET.fromstring(raw_logo.encode('utf-8'))
                lroot.attrib['width'] = '180'
                lroot.attrib['height'] = '52'
                lroot.attrib['style'] = 'width:180px;height:52px;display:block;'
                logo_svg = Markup(ET.tostring(lroot, encoding='unicode'))
            except ET.ParseError:
                logo_svg = ''

        labels_by_doc = {doc.id: self._render_layl_label_svg(doc) for doc in docs}
        return {
            'doc_ids': docids,
            'doc_model': 'alter3d.candle.batch',
            'docs': docs,
            'data': data,
            'layl_logo_svg': logo_svg,
            'labels_by_doc': labels_by_doc,
            'printed_date': fields.Date.context_today(self),
        }
