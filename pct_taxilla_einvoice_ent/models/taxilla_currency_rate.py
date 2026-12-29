# -*- coding: utf-8 -*-
from odoo import _, api, fields, models
from odoo.exceptions import ValidationError

# Currencies that are seeded (rate left undefined) for every company, so the
# Cross-Currency Conversion screen is ready to be filled in. The list covers
# the currencies UAE companies invoice / are invoiced in most often.
COMMON_CURRENCY_CODES = (
    'USD', 'EUR', 'GBP', 'SAR', 'INR', 'CNY', 'JPY', 'KWD', 'QAR', 'OMR',
    'BHD', 'EGP', 'JOD', 'PKR', 'BDT', 'LKR', 'PHP', 'AUD', 'CAD', 'CHF',
    'HKD', 'SGD', 'TRY', 'ZAR', 'NZD', 'SEK', 'NOK', 'DKK', 'RUB', 'MYR',
    'IDR', 'THB', 'KES', 'NGN', 'TZS', 'UGX', 'RWF', 'ETB', 'GHS', 'MAD',
    'TND', 'DZD', 'IQD', 'IRR', 'AFN', 'NPR', 'MMK', 'VND', 'KRW', 'BRL',
    'MXN', 'ARS', 'CLP', 'COP', 'PEN',
)


class TaxillaCurrencyRate(models.Model):
    """Conversion rate of one currency into AED.

    The rate is always against AED, whatever the company currency is. The
    table is used when the company enables Cross-Currency Conversion: an
    outbound customer invoice in a foreign currency is then converted to
    AED before it is sent to Taxilla, and a document in a currency whose
    rate is still 0 is refused. The table is also used to fill a missing
    standard Odoo currency rate when a vendor bill in a foreign currency is
    created from a received document, so the bill is booked at the right
    company-currency amount.
    """

    _name = 'taxilla.currency.rate'
    _inherit = ['pct.no.delete.mixin']
    _description = 'Taxilla Cross-Currency Conversion Rate'
    _rec_name = 'display_name'
    _order = 'currency_id'

    display_name = fields.Char(
        string='Name', compute='_compute_display_name')
    active = fields.Boolean(default=True)
    company_id = fields.Many2one(
        'res.company', string='Company', required=True, ondelete='cascade',
        index=True, default=lambda self: self.env.company)
    currency_id = fields.Many2one(
        'res.currency', string='Currency', required=True,
        ondelete='cascade')
    rate = fields.Float(
        string='Rate (1 unit = ? AED)', digits=(16, 6),
        default=0.0,
        help="How many AED one unit of this currency is worth, e.g. "
             "1 USD = 3.6725 AED. With Cross-Currency Conversion enabled, "
             "customer invoices in this currency are converted to AED with "
             "this rate before they are sent. Leave it 0 until the rate is "
             "agreed: documents in this currency are then refused.")

    _sql_constraints = [
        ('company_currency_unique',
         'UNIQUE (company_id, currency_id)',
         'A conversion rate already exists for this currency and company.'),
    ]

    # ------------------------------------------------------------------
    # Compute
    # ------------------------------------------------------------------
    @api.depends('currency_id', 'rate')
    def _compute_display_name(self):
        for record in self:
            record.display_name = '%s -> AED (%s)' % (
                record.currency_id.name or _('Currency'),
                record.rate or 0.0)

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------
    @api.model
    def _seed_common_currencies(self, companies=None):
        """Create an (undefined) rate row for every common currency.

        Existing rows - active or not - are never touched, so a configured
        rate is never overwritten.
        """
        companies = companies or self.env['res.company'].search([])
        if not companies:
            return self.browse()
        currencies = self.env['res.currency'].with_context(
            active_test=False).search(
            [('name', 'in', list(COMMON_CURRENCY_CODES))])
        if not currencies:
            return self.browse()
        existing = self.sudo().with_context(active_test=False).search([
            ('company_id', 'in', companies.ids),
        ])
        defined = {(row.company_id.id, row.currency_id.id) for row in existing}
        vals = [
            {'company_id': company.id, 'currency_id': currency.id}
            for company in companies
            for currency in currencies
            if (company.id, currency.id) not in defined
        ]
        if not vals:
            return self.browse()
        return self.sudo().create(vals)

    @api.model
    def _get_rate(self, company, currency):
        """Return the configured rate for ``currency`` in ``company``.

        ``0.0`` means "not defined" and blocks the document.
        """
        if not company or not currency:
            return 0.0
        row = self.sudo().search([
            ('company_id', '=', company.id),
            ('currency_id', '=', currency.id),
            ('active', '=', True),
        ], limit=1)
        return row.rate or 0.0

    # ------------------------------------------------------------------
    # Constraints
    # ------------------------------------------------------------------
    @api.constrains('rate')
    def _check_rate(self):
        for record in self:
            if record.rate < 0:
                raise ValidationError(_(
                    "The conversion rate must be positive."))
