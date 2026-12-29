# -*- coding: utf-8 -*-
import logging

from odoo import api, fields, models, _
from odoo.exceptions import UserError

from . import pint_codes as pint_builder
from .pct_license import DIRECTION_OUTGOING
from .pint_codes import CORNER_STATUS_SELECTION, NOT_AVAILABLE

_logger = logging.getLogger(__name__)



class AccountMove(models.Model):
    _inherit = 'account.move'

    taxilla_state = fields.Selection([
        ('draft', 'Not Submitted'),
        ('pending', 'Pending'),
        ('sent', 'Sent'),
        ('received', 'Received from Taxilla'),
        ('success', 'Accepted by Taxilla'),
        ('validation_error', 'Validation Error'),
        ('error', 'Submission Error'),
    ], string='Taxilla Status', default='draft', copy=False, readonly=True,
        help="Direction-aware Taxilla status (UAE Peppol PINT). "
             "'Received from Taxilla' marks a vendor bill delivered through "
             "the Taxilla Access Point; the other states track submission of "
             "a document to Taxilla. Reset to 'Not Submitted' on duplicate.")

    taxilla_c3_status = fields.Selection(
        CORNER_STATUS_SELECTION, string='ASP Status (C3)',
        compute='_compute_taxilla_corner_statuses', store=True,
        readonly=True, copy=False, default=NOT_AVAILABLE,
        help="Status of the second party's Access Point (Peppol corner 3), "
             "as returned by the Taxilla status API for the latest "
             "transmission of this document. Read-only.")
    taxilla_c5_status = fields.Selection(
        CORNER_STATUS_SELECTION, string='FTA Status (C5)',
        compute='_compute_taxilla_corner_statuses', store=True,
        readonly=True, copy=False, default=NOT_AVAILABLE,
        help="Status of the tax authority reporting (Peppol corner 5), as "
             "returned by the Taxilla status API for the latest "
             "transmission of this document. Read-only.")

    taxilla_instance_identifier = fields.Char(
        string='Taxilla Instance Identifier',
        copy=False,
        help="Unique identifier for this document on Peppol. Generated from "
             "sender Peppol ID + document number + financial year so it "
             "stays unique across years (see Taxilla duplicate-validation "
             "rules).")

    taxilla_last_log_id = fields.Many2one(
        'taxilla.sync.log', string='Last Taxilla Transmission', copy=False)
    taxilla_log_ids = fields.One2many(
        'taxilla.sync.log', 'move_id', string='Taxilla Transmissions',
        copy=False)
    taxilla_document_type = fields.Selection(
        [('out_invoice', '380 - Commercial Invoice (Outbound)'),
         ('out_invoice_480', '480 - Invoice out of scope for tax (Outbound)'),
         ('out_refund', '381 - Credit Note (Outbound)'),
         ('out_refund_81', '81 - Credit note out of scope for tax (Outbound)'),
         ('in_invoice', '380 - Commercial Invoice (Inbound)'),
         ('in_refund', '381 - Credit Note (Inbound)')],
        string='PINT Document Type', compute='_compute_taxilla_document_type')

    # ------------------------------------------------------------------
    # UAE PINT mandatory/conditional metadata for this document
    # ------------------------------------------------------------------
    taxilla_transaction_type = fields.Selection(
        pint_builder.TRANSACTION_TYPES,
        string='Invoice Transaction Type Code',
        default=pint_builder.TRANSACTION_TYPE_STANDARD,
        required=True,
        help="UAE PINT invoice transaction type code (BTAE-02 / "
             "cbc:ProfileExecutionID) - a fixed 8-position flag string. "
             "'00000000' is a standard tax invoice; pick one of the special "
             "transaction types (free trade zone, deemed supply, profit "
             "margin scheme, summary invoice, continuous supply, disclosed "
             "agent billing, e-commerce, exports) when it applies. The "
             "matching flag is set to 1 and all the others to 0.",
    )
    taxilla_note = fields.Char(
        string='Invoice Note',
        help="Free-text note for this document (IBT-022), emitted as "
             "cbc:Note. Falls back to the company 'Invoice Note' from "
             "Accounting -> Configuration -> Taxilla e-Invoicing -> Configuration. Used to disclose special "
             "schemes (e.g. profit margin scheme) and to describe a "
             "frequency of billing of 'Others' (IBR-160).",
    )
    taxilla_credit_note_reason = fields.Selection(
        pint_builder.CREDIT_NOTE_REASONS,
        string='Credit Note Reason Code',
        help="Reason for the credit note (BTAE-03) from the Reasons for "
             "credit note code list. Mandatory on credit notes (IBR-158) - "
             "the preceding-invoice reference is only exempt when this is 'VD'.",
    )
    taxilla_is_export = fields.Boolean(
        string='PINT Export',
        compute='_compute_taxilla_is_export',
        help="Technical: true when this document is an export (transaction "
             "type 'Exports' or an export-flagged customer). Used to show "
             "the export-only fields (e.g. Incoterms) only when required.",
    )
    taxilla_invoice_period_start = fields.Date(
        string='Invoicing Period Start',
        help="Start of the invoicing period (IBG-14). Mandatory for summary "
             "invoices (transaction type XXX1XXXX).",
    )
    taxilla_invoice_period_end = fields.Date(
        string='Invoicing Period End',
        help="End of the invoicing period (IBG-14). MUST be >= start date "
             "(IBR-029).",
    )
    taxilla_frequency_of_billing = fields.Selection(
        [('DLY', 'Daily'), ('WKY', 'Weekly'), ('Q15', 'Once in 15 days'),
         ('MTH', 'Monthly'), ('Q45', 'Once in 45 days'),
         ('Q60', 'Once in 60 days'), ('QTR', 'Quarterly'),
         ('YRL', 'Yearly'), ('HYR', 'Half-Yearly'), ('OTH', 'Others')],
        string='Frequency of Billing',
        help="Frequency at which billing is done (BTAE-06). When 'OTH' is "
             "selected, describe it in the invoice note (IBR-160).",
    )
    taxilla_buyer_reference = fields.Char(
        string='Buyer Reference',
        help="Who inside the buyer's company this invoice is for - department "
             "or employee ID (cbc:BuyerReference). Falls back to the invoice "
             "ref / partner ref when empty.",
    )
    taxilla_buyer_accounting_reference = fields.Char(
        string='Buyer Accounting Reference',
        help="Buyer's internal finance/cost-centre code for this invoice "
             "(cbc:AccountingCost), e.g. CC-IT-202.",
    )
    taxilla_additional_doc_reference = fields.Char(
        string='Invoiced Object Identifier',
        help="Identifier of the object on which the invoice is based (PO, "
             "contract, subscription), e.g. PO-2025-1145. Emitted as "
             "AdditionalDocumentReference (cbc:ID).",
    )
    taxilla_additional_doc_scheme = fields.Char(
        string='Invoiced Object Scheme ID',
        default='OP',
        help="UNCL 1153 scheme of the invoiced object identifier, e.g. 'OP' "
             "(original purchase order).",
    )
    taxilla_additional_doc_type = fields.Char(
        string='Additional Document Type Code',
        default='130',
        help="'130' MUST be used to indicate an invoice object reference "
             "(cbc:DocumentTypeCode).",
    )
    taxilla_additional_doc_description = fields.Char(
        string='Additional Document Description',
        help="Short description of the additional document, e.g. 'Purchase order'. "
             "Not emitted when an Invoiced Object Identifier is set: IBR-072 "
             "forbids reporting both in the same AdditionalDocumentReference.",
    )

    # ------------------------------------------------------------------
    # Tax point date (IBT-007 / IBR-141)
    # ------------------------------------------------------------------
    taxilla_tax_point_date = fields.Date(
        string='Tax Point Date',
        help="Date on which the VAT becomes chargeable (IBT-007). Emitted as "
             "cbc:TaxPointDate and MUST NOT be later than the invoice issue "
             "date (IBR-141).",
    )

    # ------------------------------------------------------------------
    # Payment terms (BT-20) and payment means override (IBT-081/IBT-082)
    # ------------------------------------------------------------------
    taxilla_payment_terms = fields.Char(
        string='PINT Payment Terms (BT-20)',
        help="Free-text payment terms (BT-20 / IBT-020) emitted as "
             "cac:PaymentTerms/cbc:Note. Falls back to the company default "
             "payment terms from Accounting -> Configuration -> Taxilla e-Invoicing -> Configuration.",
    )
    taxilla_payment_means_code = fields.Char(
        string='Payment Means Code (PINT)',
        help="UN/CEFACT payment means code override for this document "
             "(e.g. 30 = credit transfer, 10 = cash). Falls back to the "
             "company default when empty (IBT-081).",
    )
    taxilla_payment_means_name = fields.Char(
        string='Payment Means Name',
        help="Optional @name of cbc:PaymentMeansCode for this document "
             "(e.g. 'Bank transfer'). Falls back to the company default.",
    )

    # ------------------------------------------------------------------
    # Delivery terms / Incoterms (BTAE-22 / IBR-196-AE)
    # ------------------------------------------------------------------
    taxilla_incoterms = fields.Char(
        string='Incoterms',
        help="Incoterms code (BTAE-22), e.g. FOB, CIF, EXW. Emitted as "
             "cac:DeliveryTerms/cbc:ID. Required for export / cross-border "
             "supplies under the Taxilla rule set (IBR-196-AE).",
    )

    # ------------------------------------------------------------------
    # Receipt Document Reference (cac:ReceiptDocumentReference)
    # ------------------------------------------------------------------
    taxilla_receipt_doc_ref = fields.Char(
        string='Receipt Document Reference',
        help="Receipt / delivery note reference emitted as "
             "cac:ReceiptDocumentReference/cbc:ID (e.g. GRN number, "
             "delivery receipt). Optional - only emitted when populated.",
    )

    # ------------------------------------------------------------------
    # Prepaid Amount (cbc:PrepaidAmount in LegalMonetaryTotal)
    # ------------------------------------------------------------------
    taxilla_prepaid_amount = fields.Monetary(
        string='Prepaid Amount (PINT)',
        currency_field='currency_id',
        default=0.0,
        help="Amount already paid before this invoice (cbc:PrepaidAmount). "
             "When > 0, the PayableAmount is reduced accordingly.",
    )

    # ------------------------------------------------------------------
    # Special scheme identifiers (UAE PINT transaction types)
    # ------------------------------------------------------------------
    taxilla_beneficiary_id = fields.Char(
        string='Beneficiary ID',
        copy=False,
        help="Beneficiary TRN/TIN for free trade zone supplies "
             "(transaction type 10000000). VAL-006/VAL-007 require it and it "
             "must be the beneficiary's TRN (15 digits, starts with 1) or "
             "TIN (10 digits).",
    )
    taxilla_principal_id = fields.Char(
        string='Principal ID',
        copy=False,
        help="Principal TRN/TIN for disclosed agent billing "
             "(transaction type 00000100). VAL-004/VAL-005 require it. When "
             "set, it is also emitted as cac:PayeeParty so the buyer sees "
             "who is paid.",
    )

    # ------------------------------------------------------------------
    # Settlement (paid amount / amount due) - IBR-CO-16
    # ------------------------------------------------------------------
    taxilla_paid_amount = fields.Monetary(
        string='Paid Amount',
        currency_field='currency_id',
        compute='_compute_taxilla_settlement',
        help="Amount already settled by payments/reconciliation "
             "(invoice total - residual). Used for the amount-due check "
             "(IBR-CO-16) and shown on the transmission.",
    )
    taxilla_amount_due = fields.Monetary(
        string='Amount Due (PINT)',
        currency_field='currency_id',
        compute='_compute_taxilla_settlement',
        help="Total - prepaid - paid. Must never be negative (IBR-CO-16).",
    )
    taxilla_payment_state = fields.Selection(
        [('not_paid', 'Not Paid'),
         ('partial', 'Partially Paid'),
         ('paid', 'Paid')],
        string='Settlement',
        compute='_compute_taxilla_settlement',
    )
    taxilla_identifier_history_ids = fields.One2many(
        'taxilla.identifier.history', 'move_id',
        string='Instance Identifier History', copy=False)

    # ------------------------------------------------------------------
    # Document-level Allowance / Charge (cac:AllowanceCharge at doc level)
    # ------------------------------------------------------------------
    taxilla_doc_charge_indicator = fields.Boolean(
        string='Document Charge (not Allowance)',
        default=False,
        help="True = document-level charge (surcharge); False = document-level "
             "allowance (discount). Only ONE document-level allowance or charge "
             "is emitted (the first one).",
    )
    taxilla_doc_charge_reason_code = fields.Char(
        string='Allowance/Charge Reason Code',
        help="UNCL 5189 reason code for the document-level allowance or "
             "charge (e.g. '95' for Discount). Emitted as "
             "cbc:AllowanceChargeReasonCode.",
    )
    taxilla_doc_charge_reason = fields.Char(
        string='Allowance/Charge Reason',
        help="Free-text reason for the document-level allowance or charge. "
             "Emitted as cbc:AllowanceChargeReason.",
    )
    taxilla_doc_charge_amount = fields.Monetary(
        string='Allowance/Charge Amount',
        currency_field='currency_id',
        default=0.0,
        help="Amount of the document-level allowance or charge "
             "(cbc:Amount). When > 0, a cac:AllowanceCharge block is "
             "emitted at document level.",
    )
    taxilla_doc_charge_base_amount = fields.Monetary(
        string='Allowance/Charge Base Amount',
        currency_field='currency_id',
        default=0.0,
        help="Base amount before the allowance/charge (cbc:BaseAmount). "
             "Optional.",
    )
    taxilla_doc_charge_percent = fields.Float(
        string='Allowance/Charge %',
        default=0.0,
        help="Multiplier factor (percentage) of the document-level "
             "allowance or charge (cbc:MultiplierFactorNumeric).",
    )
    taxilla_doc_charge_vat_category = fields.Selection(
        [('', 'Automatic'),
         ('S', 'S - Standard rate'),
         ('Z', 'Z - Zero rated'),
         ('E', 'E - Exempt'),
         ('O', 'O - Outside scope'),
         ('AE', 'AE - VAT Reverse charge'),
         ('N', 'N - Standard rate additional VAT')],
        string='Allowance/Charge VAT Category',
        help="VAT category of the document-level allowance or charge "
             "(cac:TaxCategory/cbc:ID). Leave 'Automatic' to default to 'S'.",
    )
    taxilla_doc_charge_vat_rate = fields.Float(
        string='Allowance/Charge VAT %',
        default=5.0,
        help="VAT rate applied to the document-level allowance or charge "
             "(cac:TaxCategory/cbc:Percent).",
    )

    @api.depends('taxilla_last_log_id.c3_status',
                 'taxilla_last_log_id.c5_status',
                 'taxilla_log_ids.c3_status', 'taxilla_log_ids.c5_status')
    def _compute_taxilla_corner_statuses(self):
        for move in self:
            log = move.taxilla_last_log_id or move.taxilla_log_ids[:1]
            move.taxilla_c3_status = log.c3_status or NOT_AVAILABLE
            move.taxilla_c5_status = log.c5_status or NOT_AVAILABLE

    @api.depends('taxilla_transaction_type', 'partner_id.taxilla_export')
    def _compute_taxilla_is_export(self):
        for move in self:
            move.taxilla_is_export = bool(
                move.partner_id.taxilla_export
                or pint_builder.transaction_type_flag(
                    move.taxilla_transaction_type, 'exports') == '1')

    @api.depends('move_type', 'invoice_line_ids.tax_ids')
    def _compute_taxilla_document_type(self):
        for move in self:
            move.taxilla_document_type = \
                move._taxilla_document_type() or False

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------
    @api.depends('amount_total', 'amount_residual', 'state',
                 'taxilla_prepaid_amount')
    def _compute_taxilla_settlement(self):
        """Paid / amount-due figures used by the IBR-CO-16 check.

        ``amount_residual`` is maintained by Odoo for every posted move, so
        the settlement state is always current - no payment sync is needed.
        """
        for move in self:
            total = abs(move.amount_total or 0.0)
            residual = abs(move.amount_residual or 0.0)
            paid = max(0.0, total - residual) if move.state == 'posted' else 0.0
            prepaid = move.taxilla_prepaid_amount or 0.0
            move.taxilla_paid_amount = min(paid, total)
            move.taxilla_amount_due = max(0.0, total - paid - prepaid)
            if total and residual <= 0.005:
                move.taxilla_payment_state = 'paid'
            elif paid > 0.005:
                move.taxilla_payment_state = 'partial'
            else:
                move.taxilla_payment_state = 'not_paid'

    def _taxilla_is_out_of_scope(self):
        """True when an outbound document contains supplies outside the scope
        of UAE tax.

        UAE rule (l10n_ae): only the dedicated 'Out of Scope' sales
        tax - account.tax named 'Out of Scope' with the description 'Supplies
        outside the purview of the VAT Law' - is treated as outside the scope
        of the VAT law. Such invoices are emitted as PINT 480 (Invoice out of
        scope for tax) and their credit notes as 81 (Credit note out of scope
        for tax) instead of 380/381.

        Every other 0% tax (zero-rated exports, exempt supplies) remains
        WITHIN the scope of the VAT law and stays 380/381. Vendor bills
        (inbound) always stay 380/381.

        The per-tax decision is delegated to account.tax._taxilla_is_out_of_
        scope(), which also honours the manual PINT category 'O' override.
        """
        for line in self._taxilla_invoice_lines():
            for tax in line.tax_ids:
                if tax._taxilla_is_out_of_scope():
                    return True
        return False

    def _taxilla_document_type(self):
        """Map Odoo move_type to the UAE PINT UN TDID 1001 code. Outbound
        invoices/credit notes carrying only out-of-scope ('0% EX') supplies
        become 480 / 81; inbound bills stay 380 / 381.

        An invoice whose lines are ALL 'Exempt from VAT' / 'Not subject to
        VAT' is also emitted as 480 / 81: IBR-151-AE forbids a Commercial
        invoice / Credit note from carrying only those categories, and
        Taxilla rejects it otherwise.
        """
        doc_type = {
            'out_invoice': 'out_invoice',   # 380
            'out_refund': 'out_refund',     # 381
            'in_invoice': 'in_invoice',     # 380 inbound (supplier's invoice)
            'in_refund': 'in_refund',       # 381 inbound (supplier's credit note)
        }.get(self.move_type)
        if doc_type in ('out_invoice', 'out_refund') and (
                self._taxilla_is_out_of_scope()
                or self._taxilla_only_untaxed_lines()):
            return 'out_invoice_480' if doc_type == 'out_invoice' \
                else 'out_refund_81'
        return doc_type

    def _taxilla_only_untaxed_lines(self):
        """True when every line is 'Exempt from VAT' or 'Not subject to VAT'
        (IBR-151-AE): such a document cannot be a 380 / 381."""
        lines = self._taxilla_invoice_lines()
        if not lines:
            return False
        for line in lines:
            tax = line.tax_ids[:1]
            if not tax or self._taxilla_vat_category(tax) not in ('E', 'O'):
                return False
        return True

    def _taxilla_is_supported(self):
        return bool(self._taxilla_document_type())

    def _taxilla_invoice_lines(self):
        """Real invoice product lines used for PINT emission.

        Every product line has display_type='product'; sections and notes
        ('line_section' / 'line_note') are display-only and must not be
        emitted as PINT invoice lines (IBR-016).
        """
        return self.invoice_line_ids.filtered(
            lambda l: l.display_type == 'product')

    def _taxilla_vat_category(self, tax):
        """UNTDID 5305 category: manual override, else derived from amount.

        The UAE 'Out of Scope' tax is emitted as category 'O' even though its
        rate is 0% - otherwise it would be indistinguishable from a zero-rated
        (category 'Z') supply and the 480/81 type code would be inconsistent
        with the reported VAT category.
        """
        if tax.taxilla_vat_category:
            return tax.taxilla_vat_category
        if tax._taxilla_is_out_of_scope():
            return 'O'
        if (tax.amount or 0.0) > 0:
            return 'S'
        if (tax.amount or 0.0) == 0:
            return 'Z'
        return 'O'

    # ------------------------------------------------------------------
    # Data sent to the Perfonec backend service (validation + XML are done
    # server-side; the client only collects the raw record fields)
    # ------------------------------------------------------------------
    def _taxilla_party_snapshot(self, partner, is_move_partner=False):
        if not partner:
            return {}
        return {
            'is_company': partner == self.company_id.partner_id,
            'is_move_partner': is_move_partner,
            'name': partner.name or '',
            'commercial_name': partner.commercial_partner_id.name or '',
            'street': partner.street or '',
            'street2': partner.street2 or '',
            'street3': getattr(partner, 'street3', False) or '',
            'city': partner.city or '',
            'zip': partner.zip or '',
            'state_code': partner.state_id.code or '',
            'country_code': partner.country_id.code or '',
            'phone': partner.phone or '',
            'email': partner.email or '',
            'vat': partner.vat or '',
            'taxilla_tin': partner.taxilla_tin or '',
            'peppol_id': partner.peppol_id or '',
            'taxilla_supplier_peppol_id': (
                partner.taxilla_supplier_peppol_id or ''),
            'taxilla_export': bool(partner.taxilla_export),
            'taxilla_not_subject_to_einvoicing': bool(
                partner.taxilla_not_subject_to_einvoicing),
            'taxilla_legal_registration_type': (
                partner.taxilla_legal_registration_type or ''),
            'taxilla_legal_registration_identifier': (
                partner.taxilla_legal_registration_identifier or ''),
            'taxilla_trade_license': partner.taxilla_trade_license or '',
            'taxilla_emirates_id': partner.taxilla_emirates_id or '',
            'taxilla_passport': partner.taxilla_passport or '',
            'taxilla_passport_country': partner.taxilla_passport_country or '',
            'taxilla_authority_name': partner.taxilla_authority_name or '',
        }

    def _taxilla_line_snapshot(self, line):
        product = line.product_id
        tmpl = product.product_tmpl_id if product else None
        taxes = []
        for tax in line.tax_ids:
            taxes.append({
                'name': tax.name or '',
                'invoice_label': tax.invoice_label or '',
                'description': str(tax.description or ''),
                'tax_group_name': (tax.tax_group_id.name
                                   if tax.tax_group_id else ''),
                'ubl_cii_tax_category_code': getattr(
                    tax, 'ubl_cii_tax_category_code', False) or '',
                'taxilla_vat_category': tax.taxilla_vat_category or '',
                'taxilla_pint_rate': tax.taxilla_pint_rate or 0.0,
                'amount': tax.amount or 0.0,
                'taxilla_exemption_reason_code': (
                    tax.taxilla_exemption_reason_code or ''),
                'taxilla_exemption_reason_text': (
                    tax.taxilla_exemption_reason_text or ''),
            })
        return {
            'name': line.name or '',
            'display_type': line.display_type or 'product',
            'quantity': line.quantity or 0.0,
            'price_unit': line.price_unit or 0.0,
            'discount': line.discount or 0.0,
            'price_subtotal': line.price_subtotal or 0.0,
            'price_total': line.price_total or 0.0,
            'uom_name': (line.product_uom_id.name
                         or (product.uom_id.name if product else 'Units')
                         or ''),
            'product': {
                'name': product.name or '',
                'default_code': product.default_code or '',
                'barcode': product.barcode or '',
                'tmpl': {
                    'taxilla_item_type': tmpl.taxilla_item_type or '',
                    'taxilla_item_classification': (
                        tmpl.taxilla_item_classification or ''),
                    'taxilla_item_classification_scheme': (
                        tmpl.taxilla_item_classification_scheme or ''),
                    'taxilla_service_accounting_code': (
                        tmpl.taxilla_service_accounting_code or ''),
                    'taxilla_service_accounting_scheme': (
                        tmpl.taxilla_service_accounting_scheme or ''),
                    'taxilla_goods_services_type': (
                        tmpl.taxilla_goods_services_type or ''),
                    'taxilla_item_standard_identifier': (
                        tmpl.taxilla_item_standard_identifier or ''),
                    'taxilla_item_attributes': (
                        tmpl.taxilla_item_attributes or ''),
                    'taxilla_country_of_origin_code': (
                        tmpl.taxilla_country_of_origin.code
                        if tmpl.taxilla_country_of_origin else ''),
                } if tmpl else {},
            } if product else {},
            'taxes': taxes,
        }

    def _taxilla_snapshot(self):
        self.ensure_one()
        company = self.company_id
        partner = self.partner_id
        reversed_entry = self.reversed_entry_id
        shipping = self.partner_shipping_id
        shipping_differs = bool(shipping and shipping != partner)
        if not shipping_differs:
            shipping = partner
        rates = {}
        for row in company.taxilla_currency_rate_ids:
            if row.currency_id and row.rate:
                rates[row.currency_id.name] = row.rate
        return {
            'company': {
                'name': company.name or '',
                'partner': self._taxilla_party_snapshot(company.partner_id),
                'currency_name': company.currency_id.name or 'AED',
                'currency_rates': rates,
                'taxilla_cross_currency': bool(
                    company.taxilla_cross_currency),
                'taxilla_emit_line_tax_total': bool(
                    company.taxilla_emit_line_tax_total),
                'taxilla_country_c1': company.taxilla_country_c1 or 'AE',
                'taxilla_mls_to': company.taxilla_mls_to or '0242:000539',
                'taxilla_mls_type': company.taxilla_mls_type or 'ALWAYS_SEND',
                'taxilla_default_payment_means': (
                    company.taxilla_default_payment_means or ''),
                'taxilla_default_payment_means_name': (
                    company.taxilla_default_payment_means_name or ''),
                'taxilla_default_payment_terms': (
                    company.taxilla_default_payment_terms or ''),
                'taxilla_default_bank_iban': (
                    company.taxilla_default_bank_iban or ''),
                'taxilla_default_bank_bic': (
                    company.taxilla_default_bank_bic or ''),
                'taxilla_note': company.taxilla_note or '',
                'taxilla_peppol_id': company.taxilla_peppol_id or '',
                'taxilla_trn': company.taxilla_trn or '',
                'taxilla_tin': company.taxilla_tin or '',
                'taxilla_predefined_endpoint_deemed': (
                    company.taxilla_predefined_endpoint_deemed or ''),
                'taxilla_predefined_endpoint_unregistered': (
                    company.taxilla_predefined_endpoint_unregistered or ''),
                'taxilla_predefined_endpoint_export': (
                    company.taxilla_predefined_endpoint_export or ''),
                'taxilla_fta_receiver_peppol_id': (
                    company.taxilla_fta_receiver_peppol_id or ''),
            },
            'move': {
                'name': self.name or '',
                'move_type': self.move_type,
                'state': self.state,
                'invoice_date': self.invoice_date,
                'invoice_date_due': self.invoice_date_due,
                'amount_untaxed': self.amount_untaxed or 0.0,
                'amount_total': self.amount_total or 0.0,
                'amount_tax': self.amount_tax or 0.0,
                'currency': self.currency_id.name or '',
                'payment_reference': self.payment_reference or '',
                'ref': self.ref or '',
                'partner_ref': getattr(self, 'partner_ref', False) or '',
                'invoice_origin': self.invoice_origin or '',
                'partner': self._taxilla_party_snapshot(
                    partner, is_move_partner=True),
                'shipping': self._taxilla_party_snapshot(shipping),
                'shipping_differs': shipping_differs,
                'reversed_entry_name': reversed_entry.name or '',
                'reversed_entry_date': reversed_entry.invoice_date,
                'lines': [self._taxilla_line_snapshot(l)
                          for l in self.invoice_line_ids],
                'taxilla_instance_identifier': (
                    self.taxilla_instance_identifier or ''),
                'taxilla_transaction_type': (
                    self.taxilla_transaction_type or ''),
                'taxilla_note': self.taxilla_note or '',
                'taxilla_credit_note_reason': (
                    self.taxilla_credit_note_reason or ''),
                'taxilla_invoice_period_start': (
                    self.taxilla_invoice_period_start),
                'taxilla_invoice_period_end': (
                    self.taxilla_invoice_period_end),
                'taxilla_frequency_of_billing': (
                    self.taxilla_frequency_of_billing or ''),
                'taxilla_buyer_reference': (
                    self.taxilla_buyer_reference or ''),
                'taxilla_buyer_accounting_reference': (
                    self.taxilla_buyer_accounting_reference or ''),
                'taxilla_additional_doc_reference': (
                    self.taxilla_additional_doc_reference or ''),
                'taxilla_additional_doc_scheme': (
                    self.taxilla_additional_doc_scheme or 'OP'),
                'taxilla_additional_doc_type': (
                    self.taxilla_additional_doc_type or '130'),
                'taxilla_tax_point_date': self.taxilla_tax_point_date,
                'taxilla_payment_terms': self.taxilla_payment_terms or '',
                'taxilla_payment_means_code': (
                    self.taxilla_payment_means_code or ''),
                'taxilla_payment_means_name': (
                    self.taxilla_payment_means_name or ''),
                'taxilla_incoterms': self.taxilla_incoterms or '',
                'taxilla_receipt_doc_ref': (
                    self.taxilla_receipt_doc_ref or ''),
                'taxilla_prepaid_amount': self.taxilla_prepaid_amount or 0.0,
                'taxilla_beneficiary_id': self.taxilla_beneficiary_id or '',
                'taxilla_principal_id': self.taxilla_principal_id or '',
                'taxilla_paid_amount': self.taxilla_paid_amount or 0.0,
                'taxilla_doc_charge_indicator': bool(
                    self.taxilla_doc_charge_indicator),
                'taxilla_doc_charge_reason_code': (
                    self.taxilla_doc_charge_reason_code or ''),
                'taxilla_doc_charge_reason': (
                    self.taxilla_doc_charge_reason or ''),
                'taxilla_doc_charge_amount': (
                    self.taxilla_doc_charge_amount or 0.0),
                'taxilla_doc_charge_base_amount': (
                    self.taxilla_doc_charge_base_amount or 0.0),
                'taxilla_doc_charge_percent': (
                    self.taxilla_doc_charge_percent or 0.0),
                'taxilla_doc_charge_vat_category': (
                    self.taxilla_doc_charge_vat_category or ''),
                'taxilla_doc_charge_vat_rate': (
                    self.taxilla_doc_charge_vat_rate or 0.0),
            },
        }

    def _taxilla_build_document(self, validate=False):
        """Ask the backend to build the XML (and validate when asked)."""
        self.ensure_one()
        from .pct_remote import PctRemoteClient
        return PctRemoteClient(self.env, self.company_id).build_document(
            self._taxilla_snapshot(), validate=validate)

    def _taxilla_build_xml(self, validate=False):
        self.ensure_one()
        result = self._taxilla_build_document(validate=validate)
        xml = result.get('xml') or ''
        instance = result.get('instance_identifier') or ''
        if instance and not self.taxilla_instance_identifier:
            self.taxilla_instance_identifier = instance
        return xml

    def action_send_to_taxilla(self):
        for move in self:
            move._taxilla_submit()
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'type': 'success',
                'title': _('Submitted'),
                'message': _('%s document(s) submitted to Taxilla.'
                             % len(self)),
                'sticky': False,
                'next': {'type': 'ir.actions.client',
                         'tag': 'soft_reload'},
            },
        }

    #: Taxilla states from which a document may be (re)submitted.
    _TAXILLA_SENDABLE_STATES = ('draft', 'error', 'validation_error')

    def action_send_to_taxilla_selected(self):
        """List-view action: send every selected invoice / credit note that
        has not been sent to Taxilla yet.

        Documents that cannot be sent (draft / cancelled, already sent,
        accepted, in progress or received) are skipped and counted; a failure
        on one document never stops the others - each is submitted in its own
        savepoint and the failures are listed in the final notification.
        """
        to_send = self.filtered(
            lambda m: m.state == 'posted'
            and m._taxilla_is_supported()
            and m.taxilla_state in m._TAXILLA_SENDABLE_STATES)
        skipped = len(self) - len(to_send)
        if not to_send:
            raise UserError(_(
                "None of the selected documents can be sent to Taxilla. Only "
                "posted invoices / credit notes that are not yet sent (or "
                "whose last submission failed) can be submitted."))
        sent, failed = 0, []
        for move in to_send:
            try:
                with self.env.cr.savepoint():
                    move._taxilla_submit()
                sent += 1
            except UserError as exc:
                failed.append('%s: %s' % (move.name, exc.args[0]))
            except Exception as exc:  # keep the batch going
                _logger.exception('Taxilla bulk submission failed for %s',
                                  move.name)
                failed.append('%s: %s' % (move.name, exc))
        message = _("%(sent)s sent to Taxilla, %(skipped)s skipped "
                    "(not eligible), %(failed)s failed.",
                    sent=sent, skipped=skipped, failed=len(failed))
        if failed:
            message += '\n' + '\n'.join(failed[:5])
            if len(failed) > 5:
                message += '\n' + _("... and %s more.", len(failed) - 5)
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'type': 'warning' if failed else 'success',
                'title': _('Send to Taxilla'),
                'message': message,
                'sticky': bool(failed),
                'next': {'type': 'ir.actions.client',
                         'tag': 'soft_reload'},
            },
        }

    def _taxilla_submit(self):
        """Generate XML, obtain token and POST to the Taxilla Access Point.
        Test mode only builds and logs the XML (no live call)."""
        self.ensure_one()
        if self.state != 'posted':
            raise UserError(_("The document must be posted before it can be "
                              "submitted to Taxilla."))
        if not self._taxilla_is_supported():
            raise UserError(_("This document type cannot be submitted to "
                              "Taxilla."))
        company = self.company_id
        if not company.taxilla_enabled:
            raise UserError(_("Taxilla e-Invoicing is not enabled for "
                              "company %s." % company.name))

        # The backend validates the document and builds the XML.
        xml_document = self._taxilla_build_xml(validate=True)

        # PCT OeSync subscription: reserve one outgoing document credit before
        # sending, so an exhausted subscription blocks the submission instead
        # of being discovered afterwards. The credit is given back when the
        # document is not accepted (see the except below), so only successful
        # submissions are charged. Test mode never talks to Taxilla.
        reserved = False
        if not company.taxilla_test_mode:
            company._pct_license_consume(
                DIRECTION_OUTGOING,
                reference=self.taxilla_instance_identifier or self.name)
            reserved = True

        try:
            return self._taxilla_send(company, xml_document)
        except Exception:
            if reserved:
                company._pct_license_release(
                    DIRECTION_OUTGOING,
                    reference=self.taxilla_instance_identifier or self.name)
            raise

    def _taxilla_send(self, company, xml_document):
        """Create the transmission log and POST the XML to Taxilla."""
        self.ensure_one()
        from .pct_remote import PctRemoteClient
        remote = PctRemoteClient(self.env, company)
        # Vendor bills / supplier credit notes (in_invoice / in_refund) are
        # inbound documents - the XML is built as the supplier's own 380/381
        # (supplier = SBDH sender), so they are logged as inbound. Taxilla
        # classifies the direction from the SBDH sender, so the document is
        # submitted through the same submission endpoint as outbound ones.
        is_inbound = self._taxilla_document_type() in ('in_invoice', 'in_refund')

        log_vals = {
            'company_id': company.id,
            'move_id': self.id,
            'direction': 'inbound' if is_inbound else 'outbound',
            'document_type': self.taxilla_document_type,
            'instance_identifier': self.taxilla_instance_identifier,
            'payload_xml': xml_document,
            'sent_by': self.env.user.id,
            'sent_date': fields.Datetime.now(),
            'attempts': 1,
        }
        log = self.env['taxilla.sync.log'].create(log_vals)
        self.env['taxilla.identifier.history'].create({
            'company_id': company.id,
            'move_id': self.id,
            'log_id': log.id,
            'instance_identifier': (
                self.taxilla_instance_identifier or self.name),
            'attempt': 1,
            'state': 'pending',
            'note': 'Initial submission',
        })

        if company.taxilla_test_mode:
            self.taxilla_state = 'pending'
            self.taxilla_last_log_id = log.id
            return log

        try:
            response = remote.submit_xml(xml_document)
        except UserError as exc:
            self.taxilla_state = 'error'
            log.write({
                'state': 'error',
                'last_error': str(exc),
                'response_date': fields.Datetime.now(),
            })
            self.taxilla_last_log_id = log.id
            raise

        resp = response.get('response') or {}
        status = (resp.get('status') or '').upper()
        error_details = resp.get('errorDetails')
        failed_states = {'FAILED', 'FAILURE', 'ERROR', 'REJECTED',
                         'VALIDATION_ERROR', 'INVALID'}
        # Only a real failure (explicit failed status or error details) is a
        # rejection. A 2xx answer such as "Outbound process successfully
        # completed" with an in-progress/accepted status means the document
        # was handed over; Peppol delivery is confirmed later by polling.
        is_failed = bool(error_details) or status in failed_states
        is_success = status == 'SUCCESS'
        log.write({
            'state': ('success' if is_success else
                      'validation_error' if is_failed else 'success'),
            'taxilla_id': resp.get('id'),
            'message_id': resp.get('messageId'),
            'instance_identifier': resp.get('instanceIdentifier')
                                   or self.taxilla_instance_identifier,
            'sender_participant_id': resp.get('senderParticipantID'),
            'receiver_participant_id': resp.get('receiverParticipantID'),
            'document_type_id': resp.get('documentTypeID'),
            'error_details': error_details,
            'response_data': str(response),
            'response_date': fields.Datetime.now(),
        })
        self.taxilla_last_log_id = log.id
        if not is_failed:
            self.taxilla_state = 'success'
            if company.taxilla_auto_fetch_artifact:
                try:
                    log.action_fetch_artifact()
                except Exception as exc:  # never fail a submission for this
                    _logger.info(
                        'Taxilla artifact fetch skipped for %s: %s',
                        self.name, exc)
        else:
            self.taxilla_state = 'validation_error'
            message = error_details or response.get('message') or \
                'Unknown validation error'
            raise UserError(_(
                "Taxilla rejected the document (status: %s).\n%s")
                % (status or 'n/a', message))
        return log

    # ------------------------------------------------------------------
    # Cron retry
    # ------------------------------------------------------------------
    def _cron_taxilla_retry(self):
        """Retry failed submissions (transient errors / pending), preserving
        the Instance Identifier as recommended by Taxilla."""
        candidates = self.env['taxilla.sync.log'].search([
            ('direction', 'in', ('outbound', 'inbound')),
            ('state', 'in', ('pending', 'error')),
            ('move_id', '!=', False),
            ('attempts', '<', 5),
        ])
        for log in candidates:
            move = log.move_id
            if not move._taxilla_is_supported() or not move.company_id.taxilla_enabled:
                continue
            try:
                log._taxilla_retry()
            except Exception as exc:
                _logger.warning('Taxilla retry failed for %s: %s',
                                move.name, exc)

        # Refresh the asynchronous Peppol delivery status of recently
        # accepted documents (submission SUCCESS only means the Access Point
        # accepted the document; delivery is confirmed later).
        pending = self.env['taxilla.sync.log'].search([
            ('direction', 'in', ('outbound', 'inbound')),
            ('state', 'in', ('success', 'pending', 'sent')),
            ('delivery_status', '=', 'processing'),
            ('instance_identifier', '!=', False),
        ], limit=50)
        for log in pending:
            if not log.company_id.taxilla_enabled:
                continue
            try:
                log._taxilla_refresh_status()
            except Exception as exc:
                _logger.info('Taxilla status refresh skipped for %s: %s',
                             log.instance_identifier, exc)

    def action_taxilla_refresh_status(self):
        """Manually poll the delivery status for this document's logs."""
        for move in self:
            for log in move.taxilla_log_ids:
                if not log.instance_identifier:
                    continue
                try:
                    log._taxilla_refresh_status()
                except Exception as exc:
                    _logger.warning('Taxilla status refresh failed for %s: %s',
                                    move.name, exc)
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'type': 'info',
                'title': _('Peppol Delivery Status'),
                'message': _('Delivery status refreshed for %s document(s).'
                             % len(self)),
                'sticky': False,
                'next': {'type': 'ir.actions.client',
                         'tag': 'soft_reload'},
            },
        }

    def action_taxilla_download_artifact(self):
        """Download the Taxilla-rendered PDF/XML for this document."""
        self.ensure_one()
        log = self.taxilla_last_log_id or self.taxilla_log_ids[:1]
        if not log:
            raise UserError(_(
                "There is no Taxilla transmission to download yet."))
        return log.action_fetch_artifact()

    def action_taxilla_view_logs(self):
        self.ensure_one()
        default_direction = ('inbound' if self._taxilla_document_type()
                             in ('in_invoice', 'in_refund') else 'outbound')
        return {
            'type': 'ir.actions.act_window',
            'name': 'Taxilla Transmissions',
            'res_model': 'taxilla.sync.log',
            'view_mode': 'list,form',
            'domain': [('move_id', '=', self.id)],
            'context': {'default_move_id': self.id,
                        'default_direction': default_direction},
        }
