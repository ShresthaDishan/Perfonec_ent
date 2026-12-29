# -*- coding: utf-8 -*-
"""
UAE PINT item-level fields (product.template).

These feed the InvoiceLine / Item block of the PINT XML:
  * Item type (Goods / Services / Both)          -> cbc:CommodityCode
  * Item classification (HS code)                -> cbc:ItemClassificationCode @listID="HS"
  * Type of goods or services (RCM code list)    -> cbc:NatureCode
  * Service accounting code (SAC)                -> cac:AdditionalItemIdentification @schemeID="SAC"
  * Item standard identifier (GTIN)              -> cac:StandardItemIdentification @schemeID="0160"
  * Item country of origin                       -> cac:OriginCountry/cbc:IdentificationCode
  * Item attributes                              -> cac:AdditionalItemProperty (Name/Value)

Per the UAE PINT business rules:
  * Item type = 'Goods'  -> Item classification identifier MUST be provided (IBR-184)
  * Item type = 'Services' -> Service accounting code MUST be provided (IBR-185)
  * Item type = 'Both'   -> both MUST be provided (IBR-186)
  * When VAT category is 'Reverse charge' (AE), the Type of goods or
    services (RCM) MUST be selected (IBR-006/166) and the item standard
    identifier scheme MUST be 0160 (IBR-174).
"""
from odoo import api, fields, models

from . import pint_codes as pint_builder


class ProductTemplate(models.Model):
    _inherit = 'product.template'

    taxilla_item_type = fields.Selection(
        [('G', 'Goods'),
         ('S', 'Services'),
         ('B', 'Both (Goods & Services)')],
        string='UAE PINT Item Type',
        help="Type of commodity (BTAE-13). Goods -> HS classification code "
             "required; Services -> Service Accounting Code required; Both -> "
             "both required.",
    )
    taxilla_item_classification = fields.Char(
        string='Item Classification (HS Code)',
        help="HS / item classification identifier (ibt-158), e.g. 85183000. "
             "Emitted as ItemClassificationCode with @listID='HS'.",
    )
    taxilla_goods_services_type = fields.Selection(
        pint_builder.GOODS_SERVICES_TYPES,
        string='Type of Goods / Services (RCM)',
        help="Type of goods or services from the PINT code list "
             "(BTAE-09). Mandatory when the line VAT category is 'AE' "
             "(reverse charge). Emitted as cbc:NatureCode.",
    )
    taxilla_rcm_applicable = fields.Boolean(
        string='Reverse Charge Applies',
        compute='_compute_taxilla_rcm_applicable',
        help="Technical: true when one of the product's sales or purchase "
             "taxes is mapped to the PINT category 'AE' (reverse charge). "
             "Used to show the Type of Goods / Services only when needed.",
    )
    taxilla_item_classification_scheme = fields.Char(
        string='Item Classification Scheme',
        default='HS',
        help="Scheme/list identifier of the item classification code "
             "(cac:ItemClassificationCode/@listID). Defaults to 'HS'. "
             "VAL-020 requires a scheme whenever a classification is given.",
    )
    taxilla_service_accounting_scheme = fields.Char(
        string='Service Accounting Scheme',
        default='SAC',
        help="Scheme identifier of the Service Accounting Code "
             "(cac:AdditionalItemIdentification/@schemeID). Defaults to "
             "'SAC'. VAL-022 requires a scheme whenever a SAC is given.",
    )
    taxilla_service_accounting_code = fields.Char(
        string='Service Accounting Code (SAC)',
        help="SAC classifying the service, e.g. 86132100. Emitted as "
             "AdditionalItemIdentification with @schemeID='SAC'.",
    )
    taxilla_item_standard_identifier = fields.Char(
        string='Item Standard Identifier (GTIN)',
        help="Standard product identifier, e.g. 01234567890123. Emitted as "
             "StandardItemIdentification with @schemeID='0160'.",
    )
    taxilla_country_of_origin = fields.Many2one(
        'res.country', string='Country of Origin',
        help="ISO 3166-1 country from which the item originates "
             "(ibt-159). Emitted as OriginCountry/IdentificationCode.",
    )
    taxilla_item_attributes = fields.Char(
        string='Item Attributes (name:value; name2:value2)',
        help="Optional free-form attributes (ibt-160/161), e.g. "
             "'Color:Blue; Material:Aluminium'. Each pair becomes an "
             "AdditionalItemProperty element.",
    )

    @api.depends('taxes_id.taxilla_vat_category',
                 'supplier_taxes_id.taxilla_vat_category')
    def _compute_taxilla_rcm_applicable(self):
        for tmpl in self:
            taxes = tmpl.taxes_id | tmpl.supplier_taxes_id
            tmpl.taxilla_rcm_applicable = any(
                t.taxilla_vat_category == 'AE' for t in taxes)
