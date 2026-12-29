# -*- coding: utf-8 -*-
"""
'Load Bill Manually' wizard: paste a PINT XML document received from a
supplier (e.g. e-mailed directly) and create the corresponding vendor bill.

The XML goes through the same pipeline as webhook-received documents:
taxilla.inbound.create_from_xml() (dedupe) -> _create_bill() (product
matching + bill generation). Re-loading the same document returns the
existing bill instead of creating a duplicate.
"""
from odoo import fields, models, _
from odoo.exceptions import UserError


class TaxillaInboundImport(models.TransientModel):
    _name = 'taxilla.inbound.import'
    _description = 'Load Bill Manually (paste inbound PINT XML)'

    xml_content = fields.Text(
        string='Inbound PINT XML',
        required=True,
        help="Paste the full StandardBusinessDocument XML received from the "
             "supplier (Invoice 380 or CreditNote 381). The document is "
             "validated, de-duplicated against previously loaded documents "
             "and converted into a vendor bill.",
    )
    company_id = fields.Many2one(
        'res.company', string='Company',
        default=lambda self: self.env.company, required=True)

    def action_load_bill(self):
        """Parse the pasted XML, create the inbound record and its bill."""
        self.ensure_one()
        inbound_model = self.env['taxilla.inbound']
        try:
            inbound = inbound_model.create_from_xml(
                self.xml_content, company=self.company_id)
        except Exception as exc:
            raise UserError(_('Cannot load the document: %s') % exc)

        is_credit = inbound.is_credit_note()
        doc_label = _('Credit Note') if is_credit else _('Bill')

        if inbound.move_id:
            message = _('This document was already loaded - reopening the '
                        'existing %s %s.') % (doc_label, inbound.move_id.name)
        else:
            inbound._create_bill()
            message = _('%s %s created from the pasted document.') % (
                doc_label, inbound.move_id.name)

        return {
            'type': 'ir.actions.act_window',
            'res_model': 'account.move',
            'view_mode': 'form',
            'res_id': inbound.move_id.id,
            'context': self.env.context,
            'name': message,
        }
