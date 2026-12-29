# -*- coding: utf-8 -*-
from odoo import Command, models
from odoo.addons.account.models.chart_template import template

OUT_OF_SCOPE_NAME = 'Out of Scope'
OUT_OF_SCOPE_DESCRIPTION = 'Supplies outside the purview of the VAT Law'


class AccountChartTemplate(models.AbstractModel):
    """Adds the UAE 'Out of Scope' sales tax to the l10n_ae chart.

    Odoo 18 l10n_ae does not ship this tax. It is required to issue PINT 480
    (Invoice out of scope for tax) / 81 (Credit note out of scope for tax)
    documents, so it is created whenever the UAE chart is loaded. Companies
    that already have the chart get it when the module is installed (see
    ``account.tax._taxilla_seed_out_of_scope_tax``).
    """
    _inherit = 'account.chart.template'

    @template('ae', 'account.tax.group')
    def _get_ae_out_of_scope_tax_group(self):
        return {
            'ae_tax_group_out_of_scope': {
                'name': OUT_OF_SCOPE_NAME,
                'country_id': 'base.ae',
                'tax_receivable_account_id': 'uae_account_100103',
                'tax_payable_account_id': 'uae_account_202003',
            },
        }

    @template('ae', 'account.tax')
    def _get_ae_out_of_scope_tax(self):
        return {
            'uae_sale_tax_out_of_scope': {
                'name': OUT_OF_SCOPE_NAME,
                'type_tax_use': 'sale',
                'amount_type': 'percent',
                'amount': 0.0,
                'description': OUT_OF_SCOPE_DESCRIPTION,
                'invoice_label': OUT_OF_SCOPE_NAME,
                'tax_group_id': 'ae_tax_group_out_of_scope',
                'repartition_line_ids': [
                    Command.create({
                        'document_type': 'invoice',
                        'repartition_type': 'base',
                    }),
                    Command.create({
                        'document_type': 'invoice',
                        'repartition_type': 'tax',
                    }),
                    Command.create({
                        'document_type': 'refund',
                        'repartition_type': 'base',
                    }),
                    Command.create({
                        'document_type': 'refund',
                        'repartition_type': 'tax',
                    }),
                ],
            },
        }
