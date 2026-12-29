# -*- coding: utf-8 -*-
from odoo import fields, models


class ResPartner(models.Model):
    _inherit = 'res.partner'

    peppol_id = fields.Char(
        string='Peppol ID',
        help="Peppol participant identifier (scheme:identifier), e.g. "
             "0235:1234567890. Required on customers / suppliers for Taxilla "
             "e-invoicing. When a 15-digit TRN is entered here the first 10 "
             "digits (the TIN) are used as the electronic address.",
    )
    peppol_scheme = fields.Char(
        string='Peppol Scheme',
        default='0235',
        help="ISO 6523 scheme used for the endpoint (0235 for VAT/TRN).",
    )
    taxilla_tin = fields.Char(
        string='Tax Identification Number (TIN)',
        help="10-digit FTA Tax Identification Number (the first 10 digits "
             "of the Corporate Tax TRN). Used as the Peppol electronic "
             "address (IBT-034/IBT-049) and, for a party without a TRN, as "
             "the tax registration identifier under the '!VAT' tax scheme "
             "(IBT-032).",
    )
    taxilla_export = fields.Boolean(
        string='Export Invoice (Receiver = FTA)',
        help="For export invoices the SBDH receiver becomes the FTA "
             "participant (000773 in QA) instead of this partner's Peppol ID. "
             "Leave it off to let the buyer Peppol ID be used, falling back "
             "to the PINT-AE predefined export endpoint when the buyer has "
             "no electronic address.",
    )
    taxilla_not_subject_to_einvoicing = fields.Boolean(
        string='Buyer not subject to UAE e-Invoicing',
        help="Tick when the buyer is not subject to the UAE e-invoicing "
             "regulations. The document is then reported to the predefined "
             "Peppol endpoint 0235:9900000098 instead of the buyer's own "
             "participant identifier (PINT-AE 1.5.3).",
    )
    taxilla_supplier_peppol_id = fields.Char(
        string='Supplier Peppol ID (for Inbound)',
        help="Used for inbound purchase documents (vendor bills / supplier "
             "credit notes): the supplier's Peppol ID is the SBDH sender, "
             "falling back to the regular Peppol ID / TRN when empty.",
    )

    # ------------------------------------------------------------------
    # UAE legal registration (seller / buyer) - UAE PINT PartyLegalEntity
    # ------------------------------------------------------------------
    # The fields live here on res.partner so they can be set on both
    # customers/suppliers and on the company's own partner record (the
    # *seller* side for 380/381). res.company exposes them for the Settings
    # page via related='partner_id.xxx' fields in res_company.py.
    taxilla_legal_registration_type = fields.Selection(
        [('TL', 'TL - Commercial / Trade license'),
         ('EID', 'EID - Emirates ID'),
         ('PAS', 'PAS - Passport'),
         ('CD', 'CD - Cabinet Decision')],
        string='Legal Registration Type',
        help="Nature of the legal registration identifier (BTAE-15 / "
             "BTAE-16). Required when a legal registration identifier is "
             "provided. Emitted as @schemeAgencyID on "
             "PartyLegalEntity/CompanyID.",
    )
    taxilla_trade_license = fields.Char(
        string='Commercial / Trade License No.',
        help="Trade licence number, e.g. CN-1234567. Mandatory when the "
             "legal registration type is 'TL'.",
    )
    taxilla_emirates_id = fields.Char(
        string='Emirates ID',
        help="Emirates ID number, e.g. 784198765432111. Mandatory when the "
             "legal registration type is 'EID'.",
    )
    taxilla_passport = fields.Char(
        string='Passport No.',
        help="Passport number, e.g. N1234567. Mandatory when the legal "
             "registration type is 'PAS'.",
    )
    taxilla_passport_country = fields.Char(
        string='Passport Issuing Country Code',
        help="ISO 3166-1 country code of the passport issuer. Mandatory "
             "when the legal registration type is 'PAS'. Emitted as "
             "@schemeAgencyName when the type is Passport.",
    )
    taxilla_authority_name = fields.Char(
        string='Registration Authority Name',
        help="Name of the authority which issued the commercial/trade "
             "license. Mandatory when the legal registration type is 'TL'. "
             "Emitted as @schemeAgencyName.",
    )
    taxilla_legal_registration_identifier = fields.Char(
        string='Legal Registration Identifier',
        help="Official registrar identifier (trade licence / Emirates ID / "
             "passport / cabinet decision number). Used as "
             "PartyLegalEntity/CompanyID. Falls back to the trade licence, "
             "Emirates ID or passport field when empty.",
    )
