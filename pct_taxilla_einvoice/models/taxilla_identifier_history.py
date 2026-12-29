# -*- coding: utf-8 -*-
from odoo import fields, models


class TaxillaIdentifierHistory(models.Model):
    """One row per submission attempt of a document.

    ``account.move.taxilla_instance_identifier`` only keeps the *current*
    identifier. Taxilla's duplicate protection is based on the identifier, so
    every resubmission (retry, corrected document) is recorded here: it is the
    audit trail that answers "which identifier did we send, when, and with
    which result" without digging through the transmission payloads.
    """
    _name = 'taxilla.identifier.history'
    _inherit = ['pct.no.delete.mixin']
    _description = 'Taxilla Instance Identifier History'
    _order = 'id desc'
    _rec_name = 'instance_identifier'

    company_id = fields.Many2one(
        'res.company', string='Company', required=True, index=True,
        default=lambda self: self.env.company)
    move_id = fields.Many2one(
        'account.move', string='Document', ondelete='set null', index=True)
    log_id = fields.Many2one(
        'taxilla.sync.log', string='Transmission', ondelete='set null')
    instance_identifier = fields.Char(string='Instance Identifier', required=True)
    attempt = fields.Integer(string='Attempt', default=1)
    state = fields.Selection([
        ('pending', 'Pending'),
        ('success', 'Accepted'),
        ('failed', 'Rejected'),
        ('error', 'Error'),
    ], string='Result', default='pending', required=True)
    sent_date = fields.Datetime(string='Sent On', default=fields.Datetime.now)
    user_id = fields.Many2one(
        'res.users', string='Sent By', default=lambda self: self.env.user)
    note = fields.Char(string='Note')
