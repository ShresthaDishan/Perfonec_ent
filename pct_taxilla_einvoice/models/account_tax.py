# -*- coding: utf-8 -*-
import re

from odoo import api, fields, models

from . import pint_codes as pint_builder
from .account_chart_template import (
    OUT_OF_SCOPE_DESCRIPTION, OUT_OF_SCOPE_NAME)


class AccountTax(models.Model):
    _inherit = 'account.tax'

    taxilla_vat_category = fields.Selection(
        [('', 'Automatic'),
         ('S', 'S - Standard rate'),
         ('Z', 'Z - Zero rated'),
         ('E', 'E - Exempt'),
         ('O', 'O - Outside scope'),
         ('AE', 'AE - VAT Reverse charge'),
         ('N', 'N - Standard rate additional VAT')],
        string='UAE PINT VAT Category',
        help="UNTDID 5305 tax category emitted in the PINT XML. Leave "
             "'Automatic' to derive it from the tax amount "
             ">0 -> S, 0 -> Z, negative -> O.",
    )
    taxilla_pint_rate = fields.Float(
        string='PINT VAT Rate (category N)',
        default=5.0,
        help="Margin scheme (category N - Standard rate additional VAT): "
             "PINT requires a VAT rate > 0 on the line (ibr-111-ae) but a "
             "VAT category tax amount of exactly 0 (ibr-108-ae). Keep this "
             "Odoo tax at 0% (no VAT added to the invoice) and set the rate "
             "to report here (5 = 5%). Ignored for other categories.",
    )
    taxilla_exemption_reason_code = fields.Selection(
        pint_builder.TAX_EXEMPTION_REASONS,
        string='UAE PINT VAT Exemption Reason Code',
        help="Coded reason for the VAT exemption (ibt-186/196/198). "
             "Mandatory when this tax maps to category 'E' (Exempt "
             "from VAT - IBR-167/168/169) unless a reason text is given.",
    )
    taxilla_exemption_reason_text = fields.Char(
        string='UAE PINT VAT Exemption Reason Text',
        help="Free-text reason for the VAT exemption (ibt-185).",
    )

    # ------------------------------------------------------------------
    # Out-of-scope detection (PINT category 'O' / UN TDID 1001 480 / 81)
    # ------------------------------------------------------------------
    @staticmethod
    def _taxilla_normalize(value):
        """Fold a label to a comparison key: lowercase, alphanumerics only.
        'Out of Scope', 'out_of_scope' and 'Out-Of Scope' all collapse to
        'outofscope'."""
        return re.sub(r'[^a-z0-9]+', '', str(value or '').lower())

    def _taxilla_is_out_of_scope(self):
        """True when this tax represents a supply OUTSIDE the scope of UAE
        VAT, i.e. the invoice must be emitted as PINT 480 (Invoice out of
        scope for tax) / 81 (Credit note out of scope for tax).

        The UAE localization (l10n_ae) ships the tax as:
            name='Out of Scope', invoice_label='Out of Scope',
            tax_group='Out of Scope', amount=0,
            description='Supplies outside the purview of the VAT Law'.

        Detection is deliberately tolerant because users translate / rename
        taxes. Any of the following marks a tax as out of scope:
          * the manual PINT VAT category override is 'O'; or
          * Odoo's own UBL/CIUS tax category code is 'O'; or
          * the tax name / invoice label normalises to 'outofscope'; or
          * the tax group name normalises to 'outofscope'; or
          * the description contains 'outside the purview' / 'out of scope'.

        Taxes that are merely 0% (zero-rated exports, exempt supplies) are
        NOT out of scope - they remain within the VAT law and stay 380/381.
        """
        self.ensure_one()
        if (self.taxilla_vat_category or '') == 'O':
            return True
        if (getattr(self, 'ubl_cii_tax_category_code', False) or '') == 'O':
            return True
        if self._taxilla_normalize(self.name) == 'outofscope':
            return True
        if self._taxilla_normalize(self.invoice_label) == 'outofscope':
            return True
        if self.tax_group_id and \
                self._taxilla_normalize(self.tax_group_id.name) == 'outofscope':
            return True
        description = re.sub(
            r'<[^>]+>', ' ', str(self.description or '')).lower()
        if 'outside the purview' in description or \
                'out of scope' in description:
            return True
        return False

    @api.model
    def _taxilla_seed_out_of_scope_tax(self):
        """Create the UAE 'Out of Scope' sales tax for every UAE company
        that does not have it yet. Safe to call repeatedly."""
        Group = self.env['account.tax.group'].sudo()
        for company in self.env['res.company'].sudo().search([]):
            if company.account_fiscal_country_id.code != 'AE':
                continue
            tax_model = self.sudo().with_company(company)
            if tax_model.search_count([
                    ('company_id', '=', company.id),
                    ('type_tax_use', '=', 'sale'),
                    ('name', '=', OUT_OF_SCOPE_NAME)]):
                continue
            group = Group.search([
                ('company_id', '=', company.id),
                ('name', '=', OUT_OF_SCOPE_NAME)], limit=1)
            if not group:
                reference = Group.search([
                    ('company_id', '=', company.id),
                    ('country_id.code', '=', 'AE')], limit=1)
                group = Group.create({
                    'name': OUT_OF_SCOPE_NAME,
                    'company_id': company.id,
                    'country_id': company.account_fiscal_country_id.id,
                    'tax_payable_account_id':
                        reference.tax_payable_account_id.id,
                    'tax_receivable_account_id':
                        reference.tax_receivable_account_id.id,
                })
            tax_model.create({
                'name': OUT_OF_SCOPE_NAME,
                'type_tax_use': 'sale',
                'amount_type': 'percent',
                'amount': 0.0,
                'description': OUT_OF_SCOPE_DESCRIPTION,
                'invoice_label': OUT_OF_SCOPE_NAME,
                'tax_group_id': group.id,
                'company_id': company.id,
            })

    def _taxilla_pint_percent(self):
        """VAT rate (in percent) reported in the PINT XML for this tax."""
        self.ensure_one()
        if (self.taxilla_vat_category or '') == 'N':
            return self.taxilla_pint_rate or self.amount or 5.0
        return self.amount or 0.0
