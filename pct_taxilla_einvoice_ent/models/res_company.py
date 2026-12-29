# -*- coding: utf-8 -*-
import logging

from odoo import api, _, fields, models
from odoo.exceptions import UserError

from .pct_secret import PctEncryptedChar

from .pct_license import (
    DIRECTION_INCOMING,
    DIRECTION_OUTGOING,
)

# Taxilla Access Point hosts. The environment selector decides which one is
# used; the individual endpoint URLs are derived from it (see
# ``_compute_taxilla_urls``) and are not editable.
TAXILLA_HOSTS = {
    'qa': 'https://uat.entransact.taxilla.com',          # UAT / test
    'production': 'https://ae.entransact.taxilla.com',  # live
}
TAXILLA_API_PATH = '/accesspoint/v1'

_logger = logging.getLogger(__name__)


class ResCompany(models.Model):
    """Company-level Taxilla configuration. Credentials are entered by the
    user in Accounting -> Configuration -> Taxilla e-Invoicing -> Configuration - nothing is hard-coded."""
    _inherit = 'res.company'

    taxilla_enabled = fields.Boolean(
        string='Taxilla e-Invoicing Enabled',
        help="Enable submission of posted invoices/credit notes to the "
             "Taxilla (UAE Peppol PINT) Access Point.",
    )
    taxilla_environment = fields.Selection(
        [('qa', 'UAT (Test)'),
         ('production', 'Production')],
        string='Environment',
        default='qa',
        required=True,
        help="UAT uses https://uat.entransact.taxilla.com (test). "
             "Production uses https://ae.entransact.taxilla.com. Always "
             "start on UAT and switch to 'Production' only after "
             "certification.",
    )
    # Endpoints: computed from the environment, never typed by the user.
    taxilla_token_url = fields.Char(
        string='Token URL', compute='_compute_taxilla_urls',
        help="OAuth 2.0 token endpoint (client_credentials grant).",
    )
    taxilla_outbound_url = fields.Char(
        string='Outbound URL', compute='_compute_taxilla_urls',
        help="Endpoint used to submit PINT XML documents (both outbound "
             "customer invoices / credit notes and inbound vendor bills / "
             "supplier credit notes - Taxilla derives the direction from the "
             "SBDH sender).",
    )
    taxilla_client_id = fields.Char(
        string='Client ID',
        help="Taxilla client id issued during on-boarding.",
    )
    # Secrets are stored encrypted (PctEncryptedChar); the fields are
    # protected by restricting the field to the Taxilla Administrator
    # role (the module's own role, independent from accounting).
    taxilla_client_secret = PctEncryptedChar(
        string='Client Secret',
        groups='pct_taxilla_einvoice_ent.group_taxilla_admin',
        help="Taxilla client secret issued during on-boarding. Restricted "
             "to the Taxilla Administrator role.",
    )
    taxilla_peppol_id = fields.Char(
        string='Sender Peppol ID',
        help="Your company Peppol participant identifier, format "
             "scheme:identifier (iso6523-actorid-upis). The numeric part is "
             "used as EndpointID / TRN in the XML.",
    )
    taxilla_trn = fields.Char(
        string='VAT Registration Number (TRN)',
        help="15-digit FTA Tax Registration Number used in "
             "PartyTaxScheme/CompanyID (IBT-031, tax scheme 'VAT').",
    )
    taxilla_tin = fields.Char(
        string='Tax Identification Number (TIN)',
        related='partner_id.taxilla_tin', readonly=False,
        help="10-digit FTA Tax Identification Number - the first 10 digits "
             "of the Corporate Tax TRN. Mandatory when the company has no "
             "TRN: it is then sent as the seller tax registration "
             "identifier under the '!VAT' tax scheme (IBT-032) and used as "
             "the Peppol electronic address (IBT-034).",
    )
    taxilla_predefined_endpoint_deemed = fields.Char(
        string='Predefined Endpoint - Deemed Supply',
        default='0235:9900000097',
        help="Participant that receives deemed supply invoices "
             "(transaction type 01000000). PINT-AE 1.5.3 defines the "
             "predefined endpoint 0235:9900000097.",
    )
    taxilla_predefined_endpoint_unregistered = fields.Char(
        string='Predefined Endpoint - Buyer not subject to e-Invoicing',
        default='0235:9900000098',
        help="Participant used when the buyer is not subject to the UAE "
             "e-invoicing regulations (partner flag 'Buyer not subject to "
             "UAE e-Invoicing'). PINT-AE 1.5.3 defines 0235:9900000098.",
    )
    taxilla_predefined_endpoint_export = fields.Char(
        string='Predefined Endpoint - Exports',
        default='0235:9900000099',
        help="Participant used for export invoices when the buyer has no "
             "electronic address (transaction type 00000001). PINT-AE 1.5.3 "
             "defines 0235:9900000099.",
    )
    taxilla_mls_to = fields.Char(
        string='MLS_TO',
        default='0242:000539',
        help="Peppol MLS receiving participant (0242:000539 in QA).",
    )
    taxilla_mls_type = fields.Char(
        string='MLS_TYPE',
        default='ALWAYS_SEND',
        help="Always 'ALWAYS_SEND'.",
    )
    taxilla_country_c1 = fields.Char(
        string='Country C1',
        default='AE',
        help="Sender country (AE).",
    )
    taxilla_default_payment_means = fields.Char(
        string='Payment Means Code',
        default='30',
        help="UN/CEFACT payment means code (30 = credit transfer).",
    )
    taxilla_default_bank_iban = fields.Char(
        string='Default IBAN',
        help="Optional: payee IBAN emitted in PayeeFinancialAccount.",
    )
    taxilla_default_bank_bic = fields.Char(
        string='Default Bank BIC / Branch ID',
        help="Optional: bank identifier (BIC) emitted in "
             "FinancialInstitutionBranch/ID.",
    )
    taxilla_default_payment_means_name = fields.Char(
        string='Payment Means Name',
        help="Optional @name attribute of cbc:PaymentMeansCode, e.g. "
             "'Bank transfer'. Defaults to 'Credit transfer' when empty.",
    )
    taxilla_default_payment_terms = fields.Char(
        string='Default Payment Terms',
        help="Free-text payment terms (BT-20) emitted as "
             "cac:PaymentTerms/cbc:Note on every document unless overridden "
             "per invoice (UAE PINT page).",
    )
    taxilla_emit_line_tax_total = fields.Boolean(
        string='Emit Line-Level Tax Total',
        default=False,
        help="Emit a cac:TaxTotal (line VAT amount + TaxSubtotal) inside "
             "every InvoiceLine / CreditNoteLine. OFF by default: the "
             "Taxilla Access Point accepts invoices without it (line VAT is "
             "already carried by cac:ItemPriceExtension/cac:TaxTotal) and "
             "rejects documents that include the extra line TaxTotal.",
    )
    taxilla_transaction_status_url = fields.Char(
        string='Transaction Status URL', compute='_compute_taxilla_urls',
        help="Endpoint used to poll the delivery status of a submitted "
             "document: GET <url>/<transmissionType>/<instanceIdentifier>. "
             "Used by the status refresh to track asynchronous Peppol "
             "delivery (SUCCESS / FAILED / PROCESSING).",
    )
    taxilla_fta_receiver_peppol_id = fields.Char(
        string='FTA Receiver Peppol ID (Export)',
        default='0242:pop000773',
        help="Receiver participant for export invoices (FTA). QA uses "
             "0242:pop000773; production uses a different Peppol ID. Per "
             "Taxilla guidance, drop the POP prefix in production and use "
             "the numeric form (e.g. 0242:000773).",
    )
    taxilla_test_mode = fields.Boolean(
        string='Test Mode (no live submission)',
        default=False,
        help="When enabled, 'Send to Taxilla' only generates and stores the "
             "XML + a pending log without calling the API. Useful for QA.",
    )
    taxilla_webhook_token = PctEncryptedChar(
        string='Taxilla Webhook Token',
        groups='pct_taxilla_einvoice_ent.group_taxilla_admin',
        help="Token Taxilla uses to authenticate inbound webhook calls to "
             "/taxilla/webhook. Restricted to the Taxilla Administrator "
             "role.",
    )
    taxilla_org_id = fields.Char(
        string='Taxilla Org ID',
        help="Organization identifier used to filter inbound document "
             "transactions (orgId query parameter). Auto-fetched from "
             "/client-details on first sync if left empty.",
    )
    taxilla_document_transactions_url = fields.Char(
        string='Document Transactions URL', compute='_compute_taxilla_urls',
        help="Endpoint listing inbound/outbound document transactions "
             "(transmissionType=INBOUND is queried by the inbound sync).",
    )
    taxilla_transaction_stream_url = fields.Char(
        string='Transaction Stream (XML) URL', compute='_compute_taxilla_urls',
        help="Endpoint returning the PINT XML artifact of a transaction "
             "(?transactionId=...).",
    )
    taxilla_inbound_fetch_days = fields.Integer(
        string='Inbound Fetch Window (days)',
        default=30,
        help="How many days back the inbound sync pulls document "
             "transactions (startDate = today - N).",
    )
    taxilla_inbound_fetch_size = fields.Integer(
        string='Inbound Fetch Page Size',
        default=10,
        help="fetchSize parameter of the document-transactions endpoint.",
    )
    taxilla_create_new_product = fields.Boolean(
        string='Create New Product',
        default=True,
        help="When no existing product matches an inbound e-invoice line, "
             "create a new product automatically. When disabled, unmatched "
             "lines use the Global Product below instead and only the line "
             "description (from the invoice XML) changes.",
    )
    taxilla_track_inventory = fields.Boolean(
        string='Track Inventory',
        default=True,
        help="Products created from inbound e-invoice lines are flagged as "
             "inventory-tracked (is_storable). When disabled, created "
             "products are not inventory-tracked.",
    )
    taxilla_inbound_global_product = fields.Many2one(
        'product.product',
        string='Global Product',
        help="Product used for inbound bill lines that match no existing "
             "product, when 'Create New Product' is disabled. Every unmatched "
             "line uses this product, with the description taken from the "
             "invoice XML line.",
    )
    taxilla_inbound_category = fields.Many2one(
        'product.category',
        string='Inbound Product Category',
        help="Category assigned to products created from inbound lines. The "
             "expense account configured on this category is used on the bill "
             "lines (journal items).",
    )
    taxilla_note = fields.Char(
        string='Invoice Note',
        default='This is a Tax Invoice issued under UAE VAT regulations.',
        help="Free-text note emitted as cbc:Note on each document.",
    )
    taxilla_auto_submit = fields.Boolean(
        string='Auto-submit on Post',
        help="Automatically submit the PINT XML to Taxilla when a customer "
             "invoice is posted.",
    )

    taxilla_auto_fetch_artifact = fields.Boolean(
        string='Fetch Taxilla PDF after Acceptance',
        default=False,
        help="After a submission is accepted, download the Taxilla-rendered "
             "PDF/XML artifact and attach it to the invoice or bill. The "
             "artifact can also be fetched manually from the transmission.",
    )
    taxilla_webhook_allow_query_token = fields.Boolean(
        string='Allow Webhook Token in URL',
        default=False,
        help="Legacy compatibility: accept the webhook token as a ?token= "
             "query parameter. Leave OFF so the token is only read from the "
             "X-Webhook-ApiKey / Authorization header and cannot leak into "
             "proxy or web-server access logs.",
    )

    # ------------------------------------------------------------------
    # Cross-currency conversion: optional conversion of foreign-currency
    # documents through the AED rate table. OFF by default: documents keep
    # the currency they are drafted in and Odoo's own currency rates do the
    # conversion into the company currency.
    # ------------------------------------------------------------------
    taxilla_cross_currency = fields.Boolean(
        string='Cross-Currency Conversion',
        default=False,
        help="Convert foreign-currency customer invoices with the AED rate "
             "table below.\n\n"
             "ON: a customer invoice in a currency other than AED is "
             "converted to AED before it is sent to Taxilla.\n"
             "OFF: documents are sent in their own currency.\n"
             "Received vendor documents are never converted: the bill always "
             "keeps the currency of the document (an AED document becomes "
             "an AED bill) and Odoo's standard currency rates (Accounting "
             "-> Configuration -> Currencies) convert it into the company "
             "currency.")
    taxilla_currency_rate_ids = fields.One2many(
        'taxilla.currency.rate', 'company_id',
        string='Cross-Currency Conversion Rates')

    # ------------------------------------------------------------------
    # PCT OeSync subscription (licence gate)
    # ------------------------------------------------------------------
    pct_license_key = fields.Char(
        string='PCT Subscription Key',
        help="Subscription key issued by Perfonec. Every document sent to Taxilla and "
             "every vendor bill created from a received e-invoice consumes "
             "one document credit on the subscription server. Without a "
             "valid, enabled key nothing is sent or received.",
    )
    # Read-only mirror of the last answer from the subscription server.
    pct_license_client_name = fields.Char(
        string='Subscribed Client', readonly=True, copy=False)
    pct_license_state = fields.Selection(
        [('unknown', 'Not Checked'),
         ('valid', 'Valid'),
         ('disabled', 'Subscription Disabled'),
         ('exhausted', 'Document Limit Reached'),
         ('invalid', 'Invalid Key'),
         ('client_mismatch', 'Client ID Not Allowed')],
        string='Subscription Status', default='unknown', readonly=True,
        copy=False)
    pct_license_incoming_limit = fields.Integer(
        string='Incoming Limit', readonly=True, copy=False)
    pct_license_incoming_used = fields.Integer(
        string='Incoming Used', readonly=True, copy=False)
    pct_license_outgoing_limit = fields.Integer(
        string='Outgoing Limit', readonly=True, copy=False)
    pct_license_outgoing_used = fields.Integer(
        string='Outgoing Used', readonly=True, copy=False)
    pct_license_incoming_remaining = fields.Integer(
        string='Incoming Remaining',
        compute='_compute_pct_license_remaining')
    pct_license_outgoing_remaining = fields.Integer(
        string='Outgoing Remaining',
        compute='_compute_pct_license_remaining')
    pct_license_incoming_text = fields.Char(
        string='Incoming Documents', compute='_compute_pct_license_text')
    pct_license_outgoing_text = fields.Char(
        string='Outgoing Documents', compute='_compute_pct_license_text')
    pct_license_last_check = fields.Datetime(
        string='Subscription Checked On', readonly=True, copy=False)
    pct_license_message = fields.Char(
        string='Subscription Message', readonly=True, copy=False)

    @api.depends('pct_license_incoming_limit', 'pct_license_incoming_used',
                 'pct_license_outgoing_limit', 'pct_license_outgoing_used')
    def _compute_pct_license_text(self):
        for company in self:
            for direction in (DIRECTION_INCOMING, DIRECTION_OUTGOING):
                limit = company['pct_license_%s_limit' % direction] or 0
                used = company['pct_license_%s_used' % direction] or 0
                company['pct_license_%s_text' % direction] = (
                    _('%(used)s of %(limit)s used', used=used, limit=limit)
                    if limit else
                    _('%(used)s used (unlimited)', used=used))

    def _compute_pct_license_remaining(self):
        for company in self:
            for direction in (DIRECTION_INCOMING, DIRECTION_OUTGOING):
                limit = company['pct_license_%s_limit' % direction] or 0
                used = company['pct_license_%s_used' % direction] or 0
                company['pct_license_%s_remaining' % direction] = (
                    max(limit - used, 0) if limit else 0)

    # ------------------------------------------------------------------
    # Seller (company) UAE legal registration - forwarded from the company
    # partner record (res.company does not inherit res.partner; it carries a
    # partner_id instead). Follows the same pattern as Odoo's own
    # localizations (e.g. l10n_it_edi: related='partner_id.xxx').
    # ------------------------------------------------------------------
    taxilla_legal_registration_type = fields.Selection(
        related='partner_id.taxilla_legal_registration_type', readonly=False)
    taxilla_legal_registration_identifier = fields.Char(
        related='partner_id.taxilla_legal_registration_identifier', readonly=False)
    taxilla_trade_license = fields.Char(
        related='partner_id.taxilla_trade_license', readonly=False)
    taxilla_emirates_id = fields.Char(
        related='partner_id.taxilla_emirates_id', readonly=False)
    taxilla_passport = fields.Char(
        related='partner_id.taxilla_passport', readonly=False)
    taxilla_passport_country = fields.Char(
        related='partner_id.taxilla_passport_country', readonly=False)
    taxilla_authority_name = fields.Char(
        related='partner_id.taxilla_authority_name', readonly=False)

    # Token cache (runtime only, never persisted in source control)
    taxilla_access_token = fields.Char(string='Access Token', copy=False)
    taxilla_token_expiry = fields.Datetime(string='Token Expiry', copy=False)

    def _taxilla_test_connection(self):
        """Used by the Settings page 'Test Connection' button."""
        from .pct_remote import PctRemoteClient
        try:
            PctRemoteClient(self.env, self).call('test_connection')
        except UserError as exc:
            return {
                'type': 'ir.actions.client',
                'tag': 'display_notification',
                'params': {
                    'type': 'danger',
                    'title': _('Connection Test Failed'),
                    'message': str(exc),
                    'sticky': False,
                },
            }
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'type': 'success',
                'title': _('Connection Successful'),
                'message': _('Taxilla access token retrieved successfully.'),
                'sticky': False,
            },
        }

    # ------------------------------------------------------------------
    # Cross-currency conversion (foreign currency -> company currency)
    # ------------------------------------------------------------------
    def _seed_taxilla_currency_rates(self):
        """Make sure a rate row exists for every common currency."""
        return self.env['taxilla.currency.rate'].sudo().\
            _seed_common_currencies(self)

    def _taxilla_conversion_rate(self, currency):
        """Configured conversion rate for ``currency`` (0.0 when undefined).

        The rate is always expressed in AED: 1 unit of ``currency`` = N AED.
        """
        self.ensure_one()
        return self.env['taxilla.currency.rate'].sudo()._get_rate(
            self, currency)

    def _taxilla_aed_currency(self):
        return self.env['res.currency'].with_context(active_test=False).search(
            [('name', '=', 'AED')], limit=1)

    def _taxilla_require_conversion_rate(self, currency):
        """Return how many AED one unit of ``currency`` is worth.

        Used when Cross-Currency Conversion is enabled: a customer invoice
        in a foreign currency is converted to AED before it is sent to
        Taxilla, whatever the company currency is. AED itself is always 1.0.
        A currency whose rate is not defined refuses the document, so nothing
        is ever sent with an undefined conversion.
        """
        self.ensure_one()
        if not currency or currency.name == 'AED':
            return 1.0
        rate = self._taxilla_conversion_rate(currency)
        if not rate:
            raise UserError(_(
                "No AED conversion rate is defined for %(currency)s.\n\n"
                "Open Accounting -> Configuration -> Taxilla e-Invoicing -> "
                "Configuration -> Cross-Currency and enter the rate "
                "(1 %(currency)s = ? AED) before sending or receiving a "
                "document in %(currency)s.",
                currency=currency.name))
        return rate

    def _taxilla_aed_factor(self, currency):
        """Multiply an amount in ``currency`` by this to get AED.

        Cross-Currency Conversion off: nothing is converted (1.0).
        """
        self.ensure_one()
        if not self.taxilla_cross_currency:
            return 1.0
        return self._taxilla_require_conversion_rate(currency)

    def _taxilla_ensure_odoo_currency_rate(self, currency, date=None):
        """Make sure Odoo can convert ``currency`` into the company currency
        on ``date``.

        Vendor bills keep the currency of the received document, so Odoo
        converts them with the standard currency rates. When the AED table
        defines a rate for both the document currency and the company
        currency, the matching standard rate is created for ``date`` unless a
        rate already covers it.

        Returns the standard rate applied, or 0.0 when it cannot be derived.
        """
        self.ensure_one()
        if not currency or currency == self.currency_id:
            return 0.0
        date = date or fields.Date.today()
        # Odoo looks rates up on the root company: mirror that here.
        root = self.root_id or self
        Rate = self.env['res.currency.rate'].sudo()
        existing = Rate.search([
            ('currency_id', '=', currency.id),
            ('company_id', 'in', (False, root.id)),
            ('name', '<=', date),
        ], limit=1)
        if existing:
            return existing.rate or 0.0
        doc_aed = (1.0 if currency.name == 'AED'
                   else self._taxilla_conversion_rate(currency))
        company_aed = (1.0 if self.currency_id.name == 'AED'
                       else self._taxilla_conversion_rate(self.currency_id))
        if not doc_aed or not company_aed:
            # No AED rate to derive the standard rate from: leave Odoo's own
            # currency configuration in charge.
            _logger.warning(
                'Taxilla: no AED rate for %s or for the company currency %s '
                'of %s - the standard Odoo currency rate was not filled.',
                currency.name, self.currency_id.name, self.name)
            return 0.0
        # Odoo stores one rate per currency: ``rate(currency)`` is the amount
        # of the company currency for one unit of the currency when the
        # company currency row is 1. The company row is used as the base so
        # a non-1 company rate keeps working.
        base_rate = self.currency_id._get_rates(self, date).get(
            self.currency_id.id, 1.0) or 1.0
        rate = base_rate * company_aed / doc_aed
        if rate > 0:
            Rate.create({
                'currency_id': currency.id,
                'company_id': root.id,
                'name': date,
                'rate': rate,
            })
        return rate

    @api.depends('taxilla_environment')
    def _compute_taxilla_urls(self):
        for company in self:
            base = TAXILLA_HOSTS.get(company.taxilla_environment,
                                     TAXILLA_HOSTS['qa']) + TAXILLA_API_PATH
            company.taxilla_token_url = base + '/token'
            company.taxilla_outbound_url = base + '/outbound'
            company.taxilla_transaction_status_url = base + '/transactions'
            company.taxilla_document_transactions_url = (
                base + '/document-transactions')
            company.taxilla_transaction_stream_url = (
                base + '/artifacts/transaction-stream')

    @api.model_create_multi
    def create(self, vals_list):
        companies = super().create(vals_list)
        companies._seed_taxilla_currency_rates()
        return companies

    # ------------------------------------------------------------------
    # PCT OeSync subscription (licence gate)
    # ------------------------------------------------------------------
    def _pct_license_client(self):
        """Return the JSON client for this company's subscription."""
        from .pct_license import PctLicenseClient
        return PctLicenseClient(self.env, self)

    def _pct_is_subscribed(self):
        """Last known subscription answer, without calling the server.

        A used-up document limit still counts as subscribed.
        """
        self.ensure_one()
        company = self.sudo()
        return bool((company.pct_license_key or '').strip()) and \
            company.pct_license_state in ('valid', 'exhausted')

    def _pct_license_check(self):
        """Validate the key + active flag and refresh the counters."""
        self.ensure_one()
        return self._pct_license_client().check()

    def _pct_license_consume(self, direction, reference=None, count=1):
        """Reserve one document credit (or ``count``); raises UserError when
        refused."""
        self.ensure_one()
        return self._pct_license_client().consume(
            direction, count=count, reference=reference)

    def _pct_license_release(self, direction, reference=None, count=1):
        """Give the reserved credit(s) back when the operation failed.

        Called on every failure path (Taxilla rejection, connection error,
        bill that could not be created), so only successful documents are
        charged to the subscription.
        """
        self.ensure_one()
        return self._pct_license_client().release(
            direction, count=count, reference=reference)

    def action_pct_license_check(self):
        """Settings button: 'Check Subscription'."""
        self.ensure_one()
        return self._pct_license_client().check_notification()
