# -*- coding: utf-8 -*-
from odoo import _, api, fields, models


class TaxillaConfig(models.Model):
    """Single e-invoicing configuration screen (one record per company).

    Every field is a proxy for the matching ``res.company`` setting, so the
    connector code (client, builders, inbound pipeline) keeps reading the
    company record while the whole setup - subscription key, credentials,
    Peppol identity, document defaults, inbound mapping, legal registration
    and the partner Peppol identifiers - is maintained from one manager-only
    screen instead of scattered Settings blocks.

    Access is role based: Managers (and Administrators) reach this model at
    all; only Administrators see the secret values.
    """

    _name = 'taxilla.config'
    _inherit = ['pct.no.delete.mixin']
    _description = 'Taxilla e-Invoicing Configuration'
    _rec_name = 'display_name'
    _order = 'company_id'

    display_name = fields.Char(
        string='Name', compute='_compute_display_name')
    company_id = fields.Many2one(
        'res.company', string='Company', required=True, ondelete='cascade',
        default=lambda self: self.env.company)

    # ------------------------------------------------------------------
    # Activation / connection
    # ------------------------------------------------------------------
    taxilla_enabled = fields.Boolean(
        related='company_id.taxilla_enabled', readonly=False,
        string='e-Invoicing Enabled')
    taxilla_environment = fields.Selection(
        related='company_id.taxilla_environment', readonly=False)
    taxilla_auto_submit = fields.Boolean(
        related='company_id.taxilla_auto_submit', readonly=False)
    taxilla_test_mode = fields.Boolean(
        related='company_id.taxilla_test_mode', readonly=False)
    taxilla_client_id = fields.Char(
        related='company_id.taxilla_client_id', readonly=False)
    taxilla_client_secret = fields.Char(
        related='company_id.taxilla_client_secret', readonly=False,
        groups='pct_taxilla_einvoice_ent.group_taxilla_admin')
    taxilla_token_url = fields.Char(
        related='company_id.taxilla_token_url', readonly=True)
    taxilla_outbound_url = fields.Char(
        related='company_id.taxilla_outbound_url', readonly=True)

    # ------------------------------------------------------------------
    # Company (seller) Peppol identity
    # ------------------------------------------------------------------
    taxilla_peppol_id = fields.Char(
        related='company_id.taxilla_peppol_id', readonly=False)
    taxilla_trn = fields.Char(
        related='company_id.taxilla_trn', readonly=False)
    taxilla_tin = fields.Char(
        related='company_id.taxilla_tin', readonly=False)
    taxilla_predefined_endpoint_deemed = fields.Char(
        related='company_id.taxilla_predefined_endpoint_deemed',
        readonly=False)
    taxilla_predefined_endpoint_unregistered = fields.Char(
        related='company_id.taxilla_predefined_endpoint_unregistered',
        readonly=False)
    taxilla_predefined_endpoint_export = fields.Char(
        related='company_id.taxilla_predefined_endpoint_export',
        readonly=False)
    taxilla_fta_receiver_peppol_id = fields.Char(
        related='company_id.taxilla_fta_receiver_peppol_id', readonly=False)
    taxilla_mls_to = fields.Char(
        related='company_id.taxilla_mls_to', readonly=False)
    taxilla_mls_type = fields.Char(
        related='company_id.taxilla_mls_type', readonly=False)
    taxilla_country_c1 = fields.Char(
        related='company_id.taxilla_country_c1', readonly=False)

    # ------------------------------------------------------------------
    # Document defaults
    # ------------------------------------------------------------------
    taxilla_default_payment_means = fields.Char(
        related='company_id.taxilla_default_payment_means', readonly=False)
    taxilla_default_payment_means_name = fields.Char(
        related='company_id.taxilla_default_payment_means_name',
        readonly=False)
    taxilla_default_payment_terms = fields.Char(
        related='company_id.taxilla_default_payment_terms', readonly=False)
    taxilla_default_bank_iban = fields.Char(
        related='company_id.taxilla_default_bank_iban', readonly=False)
    taxilla_default_bank_bic = fields.Char(
        related='company_id.taxilla_default_bank_bic', readonly=False)
    taxilla_emit_line_tax_total = fields.Boolean(
        related='company_id.taxilla_emit_line_tax_total', readonly=False)

    # ------------------------------------------------------------------
    # Cross-currency conversion (foreign currency <-> AED) - optional
    # ------------------------------------------------------------------
    taxilla_cross_currency = fields.Boolean(
        related='company_id.taxilla_cross_currency', readonly=False)
    taxilla_currency_rate_ids = fields.One2many(
        related='company_id.taxilla_currency_rate_ids', readonly=False,
        string='Cross-Currency Conversion Rates')
    taxilla_note = fields.Char(
        related='company_id.taxilla_note', readonly=False)
    taxilla_transaction_status_url = fields.Char(
        related='company_id.taxilla_transaction_status_url', readonly=True)
    taxilla_webhook_token = fields.Char(
        related='company_id.taxilla_webhook_token', readonly=False,
        groups='pct_taxilla_einvoice_ent.group_taxilla_admin')

    # ------------------------------------------------------------------
    # Inbound sync / product mapping
    # ------------------------------------------------------------------
    taxilla_org_id = fields.Char(
        related='company_id.taxilla_org_id', readonly=False)
    taxilla_document_transactions_url = fields.Char(
        related='company_id.taxilla_document_transactions_url',
        readonly=True)
    taxilla_transaction_stream_url = fields.Char(
        related='company_id.taxilla_transaction_stream_url', readonly=True)
    taxilla_inbound_fetch_days = fields.Integer(
        related='company_id.taxilla_inbound_fetch_days', readonly=False)
    taxilla_inbound_fetch_size = fields.Integer(
        related='company_id.taxilla_inbound_fetch_size', readonly=False)
    taxilla_create_new_product = fields.Boolean(
        related='company_id.taxilla_create_new_product', readonly=False)
    taxilla_track_inventory = fields.Boolean(
        related='company_id.taxilla_track_inventory', readonly=False)
    taxilla_inbound_global_product = fields.Many2one(
        'product.product', related='company_id.taxilla_inbound_global_product',
        readonly=False)
    taxilla_inbound_category = fields.Many2one(
        'product.category', related='company_id.taxilla_inbound_category',
        readonly=False)

    # ------------------------------------------------------------------
    # Seller legal registration (UAE PINT PartyLegalEntity)
    # ------------------------------------------------------------------
    taxilla_legal_registration_type = fields.Selection(
        related='company_id.taxilla_legal_registration_type', readonly=False)
    taxilla_legal_registration_identifier = fields.Char(
        related='company_id.taxilla_legal_registration_identifier',
        readonly=False)
    taxilla_trade_license = fields.Char(
        related='company_id.taxilla_trade_license', readonly=False)
    taxilla_emirates_id = fields.Char(
        related='company_id.taxilla_emirates_id', readonly=False)
    taxilla_passport = fields.Char(
        related='company_id.taxilla_passport', readonly=False)
    taxilla_passport_country = fields.Char(
        related='company_id.taxilla_passport_country', readonly=False)
    taxilla_authority_name = fields.Char(
        related='company_id.taxilla_authority_name', readonly=False)

    # ------------------------------------------------------------------
    # PCT OeSync subscription (read-only mirror of the key server answer)
    # ------------------------------------------------------------------
    pct_license_key = fields.Char(
        related='company_id.pct_license_key', readonly=False)
    pct_license_client_name = fields.Char(
        related='company_id.pct_license_client_name', readonly=True)
    pct_license_state = fields.Selection(
        related='company_id.pct_license_state', readonly=True)
    pct_license_incoming_text = fields.Char(
        related='company_id.pct_license_incoming_text', readonly=True)
    pct_license_outgoing_text = fields.Char(
        related='company_id.pct_license_outgoing_text', readonly=True)
    pct_license_last_check = fields.Datetime(
        related='company_id.pct_license_last_check', readonly=True)
    pct_license_message = fields.Char(
        related='company_id.pct_license_message', readonly=True)

    # ------------------------------------------------------------------
    # Automation (artifact retrieval / webhook transport)
    # ------------------------------------------------------------------
    taxilla_auto_fetch_artifact = fields.Boolean(
        related='company_id.taxilla_auto_fetch_artifact', readonly=False,
        string='Auto-fetch Taxilla PDF after acceptance')
    taxilla_webhook_allow_query_token = fields.Boolean(
        related='company_id.taxilla_webhook_allow_query_token',
        readonly=False,
        string='Allow webhook token in URL (legacy)')

    # ------------------------------------------------------------------
    # Overview counters
    # ------------------------------------------------------------------
    transmission_count = fields.Integer(
        string='Transmissions', compute='_compute_overview')
    transmission_error_count = fields.Integer(
        string='Failed Transmissions', compute='_compute_overview')
    inbound_to_bill_count = fields.Integer(
        string='Inbound To Bill', compute='_compute_overview')
    peppol_partner_count = fields.Integer(
        string='Peppol Partners', compute='_compute_overview')
    peppol_partner_ids = fields.One2many(
        'res.partner', compute='_compute_overview', readonly=True,
        string='Partners with Peppol Identifiers')

    _sql_constraints = [
        ('company_unique',
         'UNIQUE (company_id)',
         'A configuration already exists for this company.'),
    ]

    # ------------------------------------------------------------------
    # Compute
    # ------------------------------------------------------------------
    def _compute_display_name(self):
        for config in self:
            config.display_name = _('e-Invoicing Configuration - %s',
                                    config.company_id.name or _('Company'))

    @api.depends('company_id')
    def _compute_overview(self):
        log_model = self.env['taxilla.sync.log']
        inbound_model = self.env['taxilla.inbound']
        partner_model = self.env['res.partner']
        for config in self:
            company = config.company_id
            domain = [('company_id', '=', company.id)]
            config.transmission_count = log_model.search_count(domain)
            config.transmission_error_count = log_model.search_count(
                domain + [('state', 'in', ('error', 'validation_error'))])
            config.inbound_to_bill_count = inbound_model.search_count(
                domain + [('state', '=', 'received'),
                          ('move_id', '=', False)])
            partners = partner_model.search([
                '|', '|',
                ('peppol_id', '!=', False),
                ('taxilla_supplier_peppol_id', '!=', False),
                ('vat', '!=', False),
            ], order='name')
            config.peppol_partner_ids = partners
            config.peppol_partner_count = len(partners)

    # ------------------------------------------------------------------
    # Record handling
    # ------------------------------------------------------------------
    @api.model
    def _get_config(self, company=None):
        """Return (create when needed) the configuration of ``company``."""
        company = company or self.env.company
        config = self.sudo().search([('company_id', '=', company.id)],
                                    limit=1)
        if not config:
            config = self.sudo().create({'company_id': company.id})
        # Make sure the Cross-Currency tab lists every common currency, even
        # before the option is enabled.
        company._seed_taxilla_currency_rates()
        return config

    @api.model
    def action_open_config(self):
        """Menu entry point: open the configuration of the current company."""
        config = self._get_config()
        config_action = {
            'type': 'ir.actions.act_window',
            'name': _('e-Invoicing Configuration'),
            'res_model': 'taxilla.config',
            'res_id': config.id,
            'view_mode': 'form',
            'views': [(False, 'form')],
            'target': 'current',
        }
        if config.company_id._pct_is_subscribed():
            return config_action
        # Not subscribed: same screen, with the contact popup on top.
        return {
            'type': 'ir.actions.client',
            'tag': 'pct_taxilla_einvoice_ent.open_config',
            'params': {
                'config_action': config_action,
                'wizard_action': {
                    'type': 'ir.actions.act_window',
                    'name': _('Subscription Required'),
                    'res_model': 'pct.taxilla.contact.wizard',
                    'views': [(False, 'form')],
                    'target': 'new',
                    'context': {'dialog_size': 'medium'},
                },
            },
        }

    # ------------------------------------------------------------------
    # Buttons
    # ------------------------------------------------------------------
    def action_pct_license_check(self):
        """Check the PCT Subscription Key against the key server."""
        self.ensure_one()
        return self.company_id.action_pct_license_check()

    def action_taxilla_test_connection(self):
        """Validate the Taxilla credentials by requesting a token."""
        self.ensure_one()
        return self.company_id._taxilla_test_connection()

    def action_fetch_inbound(self):
        """Pull the inbound documents from the Access Point right now."""
        self.ensure_one()
        return self.env['taxilla.inbound'].action_fetch_inbound()

    def action_open_transmissions(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _('Transmissions'),
            'res_model': 'taxilla.sync.log',
            'view_mode': 'list,form',
            'domain': [('company_id', '=', self.company_id.id)],
            'context': {'search_default_group_by_direction': 1},
        }

    def action_open_errors(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _('Failed Transmissions'),
            'res_model': 'taxilla.sync.log',
            'view_mode': 'list,form',
            'domain': [('company_id', '=', self.company_id.id),
                       ('state', 'in', ('error', 'validation_error'))],
            'context': {'search_default_filter_errors': 1},
        }

    def action_open_inbound(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _('Inbound Invoices'),
            'res_model': 'taxilla.inbound',
            'view_mode': 'list,form',
            'domain': [('company_id', '=', self.company_id.id)],
            'context': {'search_default_filter_to_create': 1},
        }

    def action_open_peppol_partners(self):
        """Manage the partner Peppol identifiers from the partner list."""
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _('Partner Peppol Identifiers'),
            'res_model': 'res.partner',
            'view_mode': 'list,form',
            'domain': ['|', '|',
                       ('peppol_id', '!=', False),
                       ('taxilla_supplier_peppol_id', '!=', False),
                       ('vat', '!=', False)],
            'context': {'default_is_company': True},
        }

    @api.model
    def _pct_place_menu(self):
        """Put the Taxilla E-Invoicing menu in the Accounting menu bar,
        right after Configuration (a sibling, never a child of it)."""
        conf = self.env.ref('account.menu_finance_configuration',
                            raise_if_not_found=False)
        root = self.env.ref('pct_taxilla_einvoice_ent.menu_taxilla_root',
                            raise_if_not_found=False)
        if not conf or not root or not conf.parent_id:
            return
        root.sudo().write({
            'parent_id': conf.parent_id.id,
            'sequence': (conf.sequence or 100) + 10,
        })
