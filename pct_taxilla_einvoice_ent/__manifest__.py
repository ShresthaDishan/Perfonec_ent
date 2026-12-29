# -*- coding: utf-8 -*-
# Part of Perfonec. See LICENSE file for full copyright and licensing details.
{
    'name': 'E-Invoice Add on Module - OESYNC - for Enterprise by Perfonec Computers - UAE E Invoicing 2027',
    'version': '19.0.4.1.0',
    'category': 'Accounting/Localizations/Electronic Invoice',
    'summary': 'Submit UAE PINT (Peppol) e-invoices and credit notes to the Taxilla Access Point. '
               'UAE E-Invoice | UAE E Invoice addon | E Invoice add-on | E Invoice UAE | UAE EInvoice |'
               'E-Invoicing in UAE | E-Invoicing UAE | E Invoicing UAE | E Invoicing FTA | '
               'E Invoice FTA | FTA E Invoice | PINT AE',
    'description': """
UAE e-Invoicing (Peppol PINT AE) connector for Taxilla
======================================================

Send customer invoices and credit notes to the Taxilla Access Point, receive
supplier e-invoices as vendor bills and follow their status inside Odoo.

Requires a paid PCT Subscription Key from Perfonec and your own Taxilla
account. Settings (including the Taxilla client secret) and document data are
sent to Perfonec servers, which build the XML and call Taxilla.
    """,
    'author': 'Perfonec Computers LLC',
    'website': 'https://www.perfonec.com',
    'license': 'LGPL-3',
    'depends': [
        'base',
        'account',
        'account_accountant',
        'l10n_ae',
    ],
    'data': [
        'security/taxilla_security.xml',
        'security/ir.model.access.csv',
        'data/ir_cron_data.xml',
        'views/taxilla_config_views.xml',
        'views/taxilla_sync_log_views.xml',
        'views/taxilla_inbound_views.xml',
        'views/account_move_views.xml',
        'views/res_partner_views.xml',
        'views/account_tax_views.xml',
        'views/product_template_views.xml',
        'views/taxilla_menus.xml',
        'wizard/pct_contact_wizard_views.xml',
    ],
    'assets': {
        'web.assets_backend': [
            'pct_taxilla_einvoice_ent/static/src/js/open_config.js',
        ],
    },
    'post_init_hook': 'post_init_hook',
    'images': ['static/description/banner_screenshot.gif'],
    'installable': True,
    'application': False,
    'auto_install': False,
}
