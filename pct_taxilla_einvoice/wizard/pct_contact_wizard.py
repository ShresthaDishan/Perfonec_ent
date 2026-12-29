# -*- coding: utf-8 -*-
# Part of Perfonec. See LICENSE file for full copyright and licensing details.
"""'Not subscribed - contact us' popup shown over the Configuration screen."""
from urllib.parse import quote

from odoo import _, fields, models

SALES_WHATSAPP = '971564085594'


class PctContactWizard(models.TransientModel):
    _name = 'pct.taxilla.contact.wizard'
    _description = 'Contact Perfonec for a Subscription'

    show_number = fields.Boolean()

    def action_call(self):
        """Reveal the phone number and keep the popup open."""
        self.ensure_one()
        self.show_number = True
        return {
            'type': 'ir.actions.act_window',
            'name': _('Subscription Required'),
            'res_model': self._name,
            'res_id': self.id,
            'views': [(False, 'form')],
            'target': 'new',
            'context': {'dialog_size': 'medium'},
        }

    def action_whatsapp(self):
        """Open WhatsApp with a ready-made enquiry message. The user still
        presses Send in WhatsApp."""
        self.ensure_one()
        message = _(
            "Hello Perfonec, I would like to subscribe to the UAE e-Invoicing "
            "(OESync) add-on for Odoo.\n"
            "Company: %(company)s\n"
            "Contact person: %(user)s\n"
            "Email: %(email)s\n"
            "Please share the subscription plans and next steps.",
            company=self.env.company.name,
            user=self.env.user.name,
            email=self.env.user.email or '-',
        )
        return {
            'type': 'ir.actions.act_url',
            'url': 'https://wa.me/%s?text=%s' % (SALES_WHATSAPP, quote(message)),
            'target': 'new',
        }
