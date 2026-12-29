# -*- coding: utf-8 -*-
"""
Inbound e-invoices received from suppliers over Peppol (via the Taxilla
Access Point or the manual "Load Bill Manually" wizard).

Each received document (380 Commercial Invoice / 381 Credit Note) becomes one
taxilla.inbound record and is turned into exactly one Odoo vendor bill
(in_invoice / in_refund). Duplicates are prevented by the payload hash and the
SBDH InstanceIdentifier, so a re-delivered document never creates a second
bill.

Each line is matched against existing Odoo products in priority order -
exact product name, then barcode (GTIN from StandardItemIdentification),
then internal reference (seller / buyer item identifiers), then HS
classification - taking the FIRST product found per criterion. When no match
exists, the company's 'Create New Product' setting decides the outcome (both
booleans default to ticked):
  * ticked - a new product is created with the PINT fields populated (and,
    when the 'Track Inventory' setting is ticked, flagged is_storable);
  * unticked - the configured Global Product is reused instead, with only
    the line description (from the invoice XML) changing.

An 'Inbound Product Category' setting can also be configured: created
products get that category, and its expense account is used on the bill
lines (journal items).
"""
import json
import logging

from odoo import api, fields, models, _
from odoo.exceptions import UserError, ValidationError

from . import pint_codes as pint_builder
from .pct_license import DIRECTION_INCOMING

_logger = logging.getLogger(__name__)

def _parse_iso_datetime(value):
    """Parse Taxilla timestamps ('2026-07-21T05:33:41' or the space-separated
    Odoo form) into a naive datetime; False when unparseable."""
    if not value:
        return False
    try:
        return fields.Datetime.to_datetime(str(value).replace('T', ' '))
    except (ValueError, TypeError):
        return False


# PINT emirate code -> ISO 3166-2 state code (inverse of the
# _UAE_STATE_MAP used by the outbound builder).
_PINT_TO_ISO_STATE = {
    'AUH': 'AZ',   # Abu Dhabi
    'AJM': 'AJ',   # Ajman
    'DXB': 'DU',   # Dubai
    'FUJ': 'FU',   # Fujairah
    'RAK': 'RK',   # Ras al-Khaimah
    'SHJ': 'SH',   # Sharjah
    'UAQ': 'UQ',   # Umm al-Quwain
}


class TaxillaInbound(models.Model):
    _name = 'taxilla.inbound'
    _inherit = ['pct.no.delete.mixin']
    _description = 'Taxilla Inbound Invoice'
    _order = 'id desc'
    _rec_name = 'display_name'

    display_name = fields.Char(string='Reference', compute='_compute_display_name')
    company_id = fields.Many2one(
        'res.company', string='Company', required=True,
        default=lambda self: self.env.company)
    state = fields.Selection([
        ('received', 'Received'),
        ('bill_created', 'Bill Created'),
        ('error', 'Error'),
    ], string='Status', default='received', required=True)
    direction = fields.Selection([
        ('inbound', 'Inbound (purchase document)'),
    ], string='Direction', default='inbound', required=True)

    # Identity / deduplication
    instance_identifier = fields.Char(string='Instance Identifier', copy=False)
    xml_hash = fields.Char(string='Payload Hash', copy=False)
    document_type = fields.Selection([
        ('in_invoice', '380 - Commercial Invoice (Inbound)'),
        ('in_refund', '381 - Credit Note (Inbound)'),
    ], string='Document Type', compute='_compute_document_type')
    supplier_ref = fields.Char(string='Supplier Invoice Ref')
    purchase_order_ref = fields.Char(
        string='Purchase Order Ref',
        help="cac:OrderReference/cbc:ID of the received e-invoice (BT-13). When the 'purchase' app is installed the bill lines are matched to the referenced purchase order.")
    invoice_date = fields.Date(string='Invoice Date')
    due_date = fields.Date(string='Due Date')
    currency_id = fields.Many2one('res.currency', string='Currency')

    # Parties
    supplier_id = fields.Many2one('res.partner', string='Supplier')
    supplier_peppol_id = fields.Char(string='Supplier Peppol ID')
    supplier_trn = fields.Char(string='Supplier TRN')
    supplier_name = fields.Char(string='Supplier Name')
    receiver_peppol_id = fields.Char(string='Receiver Peppol ID')

    # Totals
    amount_untaxed = fields.Monetary(string='Untaxed Amount',
                                     currency_field='currency_id')
    amount_tax = fields.Monetary(string='Tax Amount', currency_field='currency_id')
    amount_total = fields.Monetary(string='Total Amount',
                                   currency_field='currency_id')

    # Taxilla document-transaction metadata (from the pull-based sync)
    taxilla_transaction_id = fields.Char(string='Taxilla Transaction ID', copy=False)
    taxilla_status = fields.Char(string='Taxilla Status')
    message_id = fields.Char(string='Message ID')
    received_date = fields.Datetime(string='Received Date')
    error_details = fields.Text(string='Error Details', readonly=True)

    # Result
    move_id = fields.Many2one('account.move', string='Bill',
                              ondelete='set null')
    log_id = fields.Many2one('taxilla.sync.log', string='Transmission Log',
                             ondelete='set null')
    payload_xml = fields.Text(string='Received XML', readonly=True)
    parsed_data = fields.Text(string='Parsed Data', readonly=True)
    error_message = fields.Text(string='Error Message', readonly=True)

    _sql_constraints = [
        ('xml_hash_unique',
         'UNIQUE (company_id, xml_hash)',
         'This document was already received. Each inbound document can '
         'only be loaded once.'),
    ]

    # ------------------------------------------------------------------
    # Display
    # ------------------------------------------------------------------
    def _compute_display_name(self):
        for rec in self:
            ref = rec.supplier_ref or rec.instance_identifier or str(rec.id)
            rec.display_name = '%s [%s]' % (ref, rec.state)

    @api.depends('payload_xml')
    def _compute_document_type(self):
        for rec in self:
            rec.document_type = 'in_refund' if rec.is_credit_note() \
                else 'in_invoice'

    def is_credit_note(self):
        """True when the payload is a supplier credit note (381)."""
        self.ensure_one()
        if not self.payload_xml:
            return False
        return 'CreditNote' in (self.payload_xml or '')

    # ------------------------------------------------------------------
    # Creation from XML (dedupe + parse)
    # ------------------------------------------------------------------
    @api.model
    def create_from_xml(self, xml_str, company=None, check_subscription=True,
                        precomputed=None):
        """Parse a received PINT payload, deduplicate and create the
        taxilla.inbound record. Returns the (possibly pre-existing) record -
        never creates a second record for the same document.

        ``precomputed`` is an optional ``(xml_hash, parsed_data)`` pair already
        returned by the backend (used by the pull-based sync so a batch of
        documents does not call the parse endpoint once per document).

        A received document is refused when the PCT subscription is invalid,
        disabled or out of incoming credits. The pull-based sync validates the
        subscription once per company and then passes
        ``check_subscription=False`` so a batch of documents does not call the
        key server once per document.
        """
        company = company or self.env.company
        payload = (xml_str or '').strip()
        if not payload:
            raise ValidationError(_('Empty XML payload.'))
        if check_subscription:
            company._pct_license_check()

        if precomputed:
            xml_hash, data = precomputed
        else:
            from .pct_remote import PctRemoteClient
            xml_hash, data = PctRemoteClient(
                self.env, company).parse_xml(payload)
        existing = self.search([
            ('company_id', '=', company.id),
            ('xml_hash', '=', xml_hash),
        ], limit=1)
        if existing:
            return existing
        if not data.get('instance_identifier'):
            # Instance identifier is the SBDH dedupe key; fall back to the
            # invoice number + supplier when absent.
            instance = '%s-%s' % (data.get('document_id') or 'INV',
                                  data.get('supplier', {}).get('peppol_number')
                                  or data.get('supplier', {}).get('vat') or 'X')
        else:
            instance = data['instance_identifier']
        existing = self.search([
            ('company_id', '=', company.id),
            ('instance_identifier', '=', instance),
        ], limit=1)
        if existing:
            return existing

        currency = self.env['res.currency'].search(
            [('name', '=', data.get('currency') or 'AED')], limit=1)
        supplier = data.get('supplier') or {}
        totals = data.get('totals') or {}
        return self.with_company(company.id).create({
            'company_id': company.id,
            'state': 'received',
            'instance_identifier': instance,
            'xml_hash': xml_hash,
            'supplier_ref': data.get('document_id') or '',
            'invoice_date': data.get('issue_date'),
            'due_date': data.get('due_date'),
            'currency_id': currency.id or self.env.ref('base.AED').id,
            'supplier_peppol_id': supplier.get('peppol_number') or '',
            'supplier_trn': supplier.get('vat') or '',
            'supplier_name': supplier.get('name') or '',
            'receiver_peppol_id': data.get('receiver_peppol') or '',
            'amount_untaxed': totals.get('tax_exclusive') or 0.0,
            'amount_tax': data.get('tax_total') or 0.0,
            'amount_total': totals.get('tax_inclusive') or 0.0,
            'payload_xml': payload,
            'parsed_data': json.dumps(data, default=str),
        })

    # ------------------------------------------------------------------
    # Bill generation
    # ------------------------------------------------------------------
    def action_create_bill(self):
        """Button: create the vendor bill from this inbound document."""
        if len(self) > 1:
            self._create_bills_batch()
            return True
        for rec in self:
            rec._create_bill()
        if len(self) == 1 and self.move_id:
            return {
                'type': 'ir.actions.act_window',
                'res_model': 'account.move',
                'view_mode': 'form',
                'res_id': self.move_id.id,
            }
        return True

    def _create_bills_batch(self):
        """Create bills for several inbound documents, reserving all
        incoming credits with one subscription call instead of one slow
        round trip per document. Credits for documents that could not
        become a bill are released again. Single-document records keep
        using ``_create_bill()`` unchanged.
        """
        pending = self.filtered(lambda rec: not rec.move_id)
        if not pending:
            return
        for company in pending.mapped('company_id'):
            recs = pending.filtered(
                lambda rec: rec.company_id == company and not rec.move_id)
            if not recs:
                continue
            try:
                company._pct_license_consume(
                    DIRECTION_INCOMING, reference=recs[0].instance_identifier,
                    count=len(recs))
            except Exception:
                # Fall back to the single-document reservation so available
                # credits are still used one by one (and the real refusal
                # message is shown when nothing is left).
                for rec in recs:
                    try:
                        rec._create_bill()
                    except Exception as exc:
                        _logger.warning(
                            'Taxilla inbound: failed to create bill for %s: %s',
                            rec.instance_identifier, exc)
                        if not rec.move_id:
                            rec.write({'state': 'error',
                                       'error_message': str(exc)})
                continue
            failed = 0
            for rec in recs:
                try:
                    rec._do_create_bill()
                except Exception as exc:
                    failed += 1
                    _logger.warning(
                        'Taxilla inbound: failed to create bill for %s: %s',
                        rec.instance_identifier, exc)
                    if not rec.move_id:
                        rec.write({'state': 'error',
                                   'error_message': str(exc)})
            if failed:
                company._pct_license_release(
                    DIRECTION_INCOMING, reference=recs[0].instance_identifier,
                    count=failed)

    def action_view_bill(self):
        self.ensure_one()
        if not self.move_id:
            return self.action_create_bill()
        return {
            'type': 'ir.actions.act_window',
            'res_model': 'account.move',
            'view_mode': 'form',
            'res_id': self.move_id.id,
        }

    def _create_bill(self):
        """Turn this inbound document into exactly one vendor bill.

        Reserves one INCOMING document credit before the work starts (so an
        exhausted subscription blocks the bill), and gives it back when the
        bill could not be created: only documents that really became a bill
        are charged.
        """
        self.ensure_one()
        company = self.company_id
        reserved = False
        if not self.move_id:
            company._pct_license_consume(
                DIRECTION_INCOMING,
                reference=self.instance_identifier or self.supplier_ref)
            reserved = True
        try:
            return self._do_create_bill()
        except Exception:
            if reserved:
                company._pct_license_release(
                    DIRECTION_INCOMING,
                    reference=self.instance_identifier or self.supplier_ref)
            raise

    def _do_create_bill(self):
        """Build the vendor bill (the caller has reserved the credit).

        The document is parsed, the supplier partner is found/created, each
        line is matched to a product (or a product is created), and a draft
        vendor bill (in_invoice) / supplier credit note (in_refund) is
        created. A taxilla.sync.log 'inbound' entry is recorded and the move
        is linked so the one-document -> one-bill rule is enforced.
        """
        self.ensure_one()
        if self.move_id:
            raise UserError(_(
                "Bill %s already exists for this inbound document."
                % self.move_id.name))
        if self.state == 'error':
            self.state = 'received'

        company = self.company_id

        data = {}
        if self.parsed_data:
            try:
                data = json.loads(self.parsed_data)
            except ValueError:
                data = {}
        if not data:
            from .pct_remote import PctRemoteClient
            try:
                _xml_hash, data = PctRemoteClient(
                    self.env, company).parse_xml(self.payload_xml)
            except Exception as exc:
                self.write({'state': 'error', 'error_message': str(exc)})
                raise UserError(
                    _('Cannot parse the inbound document: %s') % exc)
            self.parsed_data = json.dumps(data, default=str)

        is_credit = data.get('is_credit', False)
        env = self.env
        partner = self._find_or_create_supplier(data.get('supplier') or {})
        doc_currency = self.env['res.currency'].with_context(
            active_test=False).search(
            [('name', '=', data.get('currency') or 'AED')], limit=1)
        if not doc_currency:
            doc_currency = self.env['res.currency'].with_context(
                active_test=False).search([('name', '=', 'AED')], limit=1)

        # The vendor bill always keeps the currency of the received document
        # (an AED document becomes an AED bill, even when the company currency
        # is USD and Cross-Currency Conversion is on). Amounts are copied as
        # they are; Odoo converts the bill into the company currency with its
        # standard currency rates, which are filled from the AED table when
        # they are missing so the company-currency amount is correct.
        currency = doc_currency
        factor = 1.0
        company._taxilla_ensure_odoo_currency_rate(
            doc_currency, data.get('issue_date') or self.invoice_date)

        default_account = env['ir.model.data']._xmlid_to_res_id(
            'account.data_account_expense', raise_if_not_found=False)
        if not default_account:
            default_account = env['account.account'].with_company(
                company.id).search(
                [('account_type', '=', 'expense')], limit=1).id

        # When an inbound category is configured its expense account drives
        # the account of every line (journal item), regardless of the
        # product matched/created on the line.
        config_category = company.taxilla_inbound_category
        bill_lines = []
        for line_data in data.get('lines') or []:
            product = self._match_or_create_product(line_data)
            # Matching / creation works on product.template (or on the
            # configured global product.product): the bill line needs the
            # variant id, which differs from the template id in a populated
            # database.
            product_variant = (product.product_variant_id
                               if product and product._name == 'product.template'
                               else product)
            account_id = default_account
            if config_category:
                account_id = (config_category.property_account_expense_categ_id.id
                              or default_account)
            elif product:
                account_id = (product.property_account_expense_id.id
                              or default_account)
            tax = self._get_or_create_tax(
                company, line_data.get('category') or 'S',
                line_data.get('tax_percent') or 0.0,
                exemption_code=line_data.get('exemption_code'))
            tax_ids = [(6, 0, tax.ids)] if tax else False

            # Main product line at the PINT item net price. The UAE PINT item
            # may carry discounts as allowances (price-level in cac:Price,
            # already reflected in the net price, and line-level
            # cac:AllowanceCharge with ChargeIndicator=false). All line-level
            # discount allowances are combined into one discount line (like a
            # manual discount line in Odoo) so the discount is visible on the
            # invoice and the totals stay exact. The discount line carries no
            # tax - a discount is not a taxable supply.
            #
            # Prices are always positive: Odoo handles the credit-note sign
            # internally via direction_sign=-1 on in_refund moves.
            price_unit = (line_data.get('price_amount') or 0.0) * factor
            bill_lines.append((0, 0, {
                'product_id': product_variant.id if product_variant else False,
                'name': line_data.get('name') or line_data.get('description')
                        or 'Line %s' % line_data.get('id'),
                'quantity': line_data.get('quantity') or 1.0,
                'price_unit': price_unit,
                'account_id': account_id,
                'tax_ids': tax_ids,
            }))

            discounts = [ac for ac in line_data.get('allowance_charges') or []
                         if not ac.get('indicator') and ac.get('amount')]
            if discounts:
                discount_amount = sum(
                    ac['amount'] for ac in discounts) * factor
                discount_name = 'Discount'
                for ac in discounts:
                    if ac.get('reason'):
                        discount_name = ac['reason']
                        break
                # Always negative on both bills and credit notes (reduces
                # the total).  Prices are positive; Odoo handles the sign
                # via direction_sign.
                bill_lines.append((0, 0, {
                    'product_id': False,
                    'name': discount_name,
                    'quantity': 1.0,
                    'price_unit': -abs(discount_amount),
                    'account_id': account_id,
                    'tax_ids': tax_ids,
                }))

        move_vals = {
            'move_type': 'in_refund' if is_credit else 'in_invoice',
            'partner_id': partner.id,
            'ref': data.get('document_id') or self.supplier_ref,
            'invoice_date': data.get('issue_date') or self.invoice_date
                            or fields.Date.today(),
            'invoice_date_due': data.get('due_date') or self.due_date,
            'currency_id': currency.id,
            'invoice_line_ids': bill_lines,
            'payment_reference': data.get('payment_id') or False,
            'invoice_origin': data.get('order_reference') or False,
            'taxilla_state': 'received',  # received from Taxilla / Peppol
        }
        if is_credit:
            # Reason for credit note (BTAE-03); unknown codes are dropped so
            # they never reach the Selection field.
            move_vals['taxilla_credit_note_reason'] = pint_builder.valid_code(
                pint_builder.CREDIT_NOTE_REASONS,
                data.get('credit_note_reason'))
        try:
            bill = env['account.move'].with_company(company.id).sudo().create(
                move_vals)
        except Exception as exc:
            self.write({'state': 'error', 'error_message': str(exc)})
            raise UserError(_(
                "Failed to create the vendor bill for %s.\n%s")
                % (self.supplier_ref or self.display_name, exc))

        self._link_purchase_order(
            bill, data.get('order_reference') or False)

        # Record the inbound transmission log entry
        log = env['taxilla.sync.log'].with_company(company.id).sudo().create({
            'company_id': company.id,
            'move_id': bill.id,
            'direction': 'inbound',
            'document_type': 'in_refund' if is_credit else 'in_invoice',
            'state': 'success',
            'instance_identifier': self.instance_identifier,
            'sender_participant_id': data.get('sender_peppol') or '',
            'receiver_participant_id': data.get('receiver_peppol') or '',
            'payload_xml': self.payload_xml,
            'response_data': 'Inbound %s %s created from document %s' % (
                'credit note' if is_credit else 'bill',
                bill.name, data.get('document_id') or ''),
            'response_date': fields.Datetime.now(),
        })
        self.write({
            'state': 'bill_created',
            'move_id': bill.id,
            'log_id': log.id,
            'supplier_id': partner.id,
            'error_message': False,
        })
        _logger.info('Created bill %s from inbound document %s',
                     bill.name, self.instance_identifier)
        return bill

    def _link_purchase_order(self, bill, reference):
        """Match the new bill to the referenced purchase order (soft link).

        ``purchase`` is not a dependency of this connector, so the link is
        only created when the app is installed; the reference is always kept
        on the bill (``invoice_origin``) and on this record.
        """
        if not reference:
            return
        env = self.env
        if 'purchase.order' not in env:
            return
        if 'purchase_line_id' not in env['account.move.line']._fields:
            return
        po = env['purchase.order'].sudo().search([
            ('name', '=', reference),
            ('company_id', '=', bill.company_id.id),
        ], limit=1)
        if not po:
            # The PO may live in another database / not be imported yet.
            # The reference is still kept on bill.invoice_origin.
            _logger.info(
                'Taxilla inbound: purchase order %s not found for %s',
                reference, bill.company_id.name)
            return
        for line in bill.invoice_line_ids:
            if not line.product_id:
                continue
            match = po.order_line.filtered(
                lambda order_line: order_line.product_id == line.product_id)[:1]
            if match:
                line.purchase_line_id = match
        bill.invoice_origin = po.name

    # ------------------------------------------------------------------
    # Supplier partner
    # ------------------------------------------------------------------
    def _find_or_create_supplier(self, party):
        """Locate the supplier partner by Peppol ID, TRN or name; create a
        new partner with the received address details when unknown."""
        env = self.env
        peppol = party.get('peppol_number') or ''
        vat = party.get('vat') or ''
        name = party.get('name') or party.get('registration_name') or ''

        if peppol:
            partner = env['res.partner'].search(
                [('peppol_id', 'ilike', peppol)], limit=1)
            if partner:
                return partner
        if vat:
            partner = env['res.partner'].search(
                [('vat', '=', vat)], limit=1)
            if partner:
                return self._remember_peppol_id(partner, peppol)
        if name:
            partner = env['res.partner'].search(
                [('name', '=ilike', name)], limit=1)
            if partner:
                return self._remember_peppol_id(partner, peppol)

        country = env['res.country'].search(
            [('code', '=', party.get('country_code') or 'AE')], limit=1)
        state = False
        if party.get('state_code'):
            state = env['res.country.state'].search([
                ('country_id', '=', country.id or env.ref('base.ae').id),
                ('code', 'in', [party['state_code'],
                                _PINT_TO_ISO_STATE.get(party['state_code'])]),
            ], limit=1)

        vals = {
            'name': name or 'Peppol Supplier',
            'is_company': True,
            'peppol_id': party.get('peppol_number') or False,
            'vat': vat or False,
            'street': party.get('street') or False,
            'street2': party.get('street2') or False,
            'city': party.get('city') or False,
            'zip': party.get('zip') or False,
            'country_id': country.id or env.ref('base.ae').id,
            'state_id': state.id if state else False,
            'phone': party.get('phone') or False,
            'email': party.get('email') or False,
        }
        return env['res.partner'].with_company(self.company_id.id).create(vals)

    def _remember_peppol_id(self, partner, peppol):
        """Store the participant identifier carried by the received document
        on a supplier matched by VAT / name but not identified by a Peppol ID
        yet, so replies and status checks reach the right endpoint."""
        if peppol and not partner.peppol_id:
            partner.sudo().write({'peppol_id': peppol})
        return partner

    # ------------------------------------------------------------------
    # Product matching / creation (UAE PINT item sections)
    # ------------------------------------------------------------------
    def _match_product(self, line_data):
        """Find the product that matches the UAE PINT item sections.

        Priority: exact item name > barcode (GTIN from
        StandardItemIdentification) > internal reference (seller item code,
        then buyer item code, against default_code) > HS classification.
        Each criterion is an exact whole-string match and the FIRST product
        found wins; a step is skipped when the XML carries no value for it.
        Returns an empty recordset when nothing matches so the caller can
        create a new product / use the global product.
        """
        tmpl_model = self.env['product.template']

        def _first(domain):
            return tmpl_model.search(domain, limit=1)

        # 1) Exact product name (case-insensitive whole-string match)
        name = (line_data.get('name') or '').strip()
        if name:
            hit = _first([('name', '=ilike', name)])
            if hit:
                return hit

        # 2) Barcode / GTIN (StandardItemIdentification)
        standard = (line_data.get('standard_item_id') or '').strip()
        if standard:
            hit = _first([
                '|',
                ('barcode', '=', standard),
                ('taxilla_item_standard_identifier', '=', standard),
            ])
            if hit:
                return hit

        # 3) Internal reference: the seller item code is the reference we
        #    send on our own (outbound) invoices; the buyer item code is the
        #    customer's reference and is tried next.
        seller_id = (line_data.get('seller_item_id') or '').strip()
        if seller_id:
            hit = _first([('default_code', '=', seller_id)])
            if hit:
                return hit
        buyer_id = (line_data.get('buyer_item_id') or '').strip()
        if buyer_id:
            hit = _first([('default_code', '=', buyer_id)])
            if hit:
                return hit

        # 4) HS classification (normalised: '9403.60' and '940360' are the
        #    same code, so a formatted sender value still matches).
        hs = pint_builder.clean_hs_code(line_data.get('item_classification'))
        if hs:
            hit = _first([('taxilla_item_classification', '=', hs)])
            if hit:
                return hit
        return tmpl_model

    def _create_product(self, line_data):
        """Create a product (and its first variant) from the received line,
        populating every UAE PINT item section present in the XML."""
        name = line_data.get('name') or line_data.get('description') or \
            'Inbound Item %s' % line_data.get('id')
        seller_id = (line_data.get('seller_item_id') or '').strip()
        standard = (line_data.get('standard_item_id') or '').strip()

        item_attributes = []
        for attr in line_data.get('item_attributes') or []:
            if attr.get('name'):
                item_attributes.append('%s:%s' % (attr['name'], attr.get('value') or ''))

        country = False
        origin = (line_data.get('origin_country') or '').strip()
        if origin:
            country = self.env['res.country'].search(
                [('code', '=', origin)], limit=1)

        item_type = line_data.get('item_type') or (
            'G' if line_data.get('item_classification')
            else 'S' if line_data.get('service_accounting_code') else '')

        company = self.company_id
        vals = {
            'name': name,
            'type': 'consu',
            'default_code': seller_id or False,
            'barcode': standard or False,
            'taxilla_item_standard_identifier': standard or False,
            'taxilla_item_classification':
                pint_builder.clean_hs_code(
                    line_data.get('item_classification')) or False,
            'taxilla_service_accounting_code':
                (line_data.get('service_accounting_code') or '').strip() or False,
            'taxilla_item_type': item_type or False,
            'taxilla_goods_services_type': pint_builder.valid_code(
                pint_builder.GOODS_SERVICES_TYPES,
                line_data.get('nature_code')),
            'taxilla_country_of_origin': country.id if country else False,
            'taxilla_item_attributes': '; '.join(item_attributes) or False,
        }
        # 'Track Inventory' config -> the created product is flagged as
        # inventory-tracked (is_storable) when the field exists.
        if 'is_storable' in self.env['product.template']._fields:
            vals['is_storable'] = company.taxilla_track_inventory
        # Inbound product category config -> assigned to the created product.
        if company.taxilla_inbound_category:
            vals['categ_id'] = company.taxilla_inbound_category.id
        tmpl = self.env['product.template'].with_company(
            company.id).create(vals)
        return tmpl

    def _match_or_create_product(self, line_data):
        """Match against existing products or create a new one. Returns the
        product.template (or the configured global product) - never empty
        for lines that carry item information.

        'Create New Product' config on:
          * ticked (default) - a new product is created when no match exists;
          * unticked - the configured Global Product is used instead, with
            only the line description (from the invoice XML) changing.
        """
        matched = self._match_product(line_data)
        if matched:
            return matched
        company = self.company_id
        if company.taxilla_create_new_product:
            return self._create_product(line_data)
        global_product = company.taxilla_inbound_global_product
        if not global_product:
            raise UserError(_(
                "'Create New Product' is disabled for inbound e-invoices but "
                "no Global Product is configured. Set the Global Product in "
                "Accounting -> Configuration -> Taxilla e-Invoicing -> Configuration -> Inbound Product Mapping."))
        return global_product

    # ------------------------------------------------------------------
    # Tax
    # ------------------------------------------------------------------
    def _get_or_create_tax(self, company, category, percent,
                           exemption_code=False):
        """Locate the purchase tax matching (category, percent) or create a
        minimal one. Standard-rated UAE VAT is 5% - existing 5% purchase
        taxes are reused when present. For an exempt line ('E') carrying a
        known exemption reason code, a purchase tax with the same category
        and code is preferred (and created when missing) so the reason is
        kept on the bill."""
        env = self.env
        tax_model = env['account.tax']
        exemption_code = pint_builder.valid_code(
            pint_builder.TAX_EXEMPTION_REASONS, exemption_code) \
            if category == 'E' else False
        if exemption_code:
            exempt_domain = [
                ('type_tax_use', '=', 'purchase'),
                ('company_id', 'in', [company.id, False]),
                ('taxilla_vat_category', '=', 'E'),
                ('taxilla_exemption_reason_code', '=', exemption_code),
            ]
            exempt_tax = tax_model.search(exempt_domain, limit=1)
            if exempt_tax:
                return exempt_tax
            return tax_model.with_company(company.id).sudo().create({
                'name': 'Exempt %s (PINT inbound)' % exemption_code,
                'amount': 0.0,
                'amount_type': 'percent',
                'type_tax_use': 'purchase',
                'taxilla_vat_category': 'E',
                'taxilla_exemption_reason_code': exemption_code,
            })
        domain = [
            ('amount', '=', percent or 0.0),
            ('type_tax_use', '=', 'purchase'),
            ('company_id', 'in', [company.id, False]),
        ]
        # 0% inbound lines: prefer the plain '0%' (zero-rated) purchase tax
        # over the '0% Exempt' purchase tax, so inbound sync bills book on a
        # simple 0% instead of an exempt line. '=' is used so the
        # '%' in the name is a literal character (not a LIKE wildcard).
        if (percent or 0.0) == 0.0:
            plain = tax_model.search(
                domain + [('name', '=', '0%')], limit=1)
            if plain:
                return plain
        tax = tax_model.search(domain, limit=1)
        if tax:
            return tax
        if category:
            tax = tax_model.search(
                domain + [('taxilla_vat_category', '=', category)], limit=1)
            if tax:
                return tax
        name = 'VAT %s%%' % (str(percent).rstrip('0').rstrip('.') or '0')
        return tax_model.with_company(company.id).sudo().create({
            'name': '%s (PINT inbound)' % name,
            'amount': percent or 0.0,
            'amount_type': 'percent',
            'type_tax_use': 'purchase',
            'taxilla_vat_category': category or False,
        })

    # ------------------------------------------------------------------
    # Pull-based sync from the Taxilla Access Point
    # ------------------------------------------------------------------
    def _log_inbound_fetch_error(self, company, message):
        """Store a visible error entry when the inbound fetch fails."""
        try:
            self.env['taxilla.sync.log'].with_company(company.id).sudo().create({
                'company_id': company.id,
                'direction': 'inbound',
                'state': 'error',
                'error_details': message,
            })
        except Exception:
            _logger.exception('Taxilla inbound: cannot store fetch error log')

    def _sync_inbound_from_taxilla(self, errors=None):
        """Fetch INBOUND document transactions from the Taxilla Access Point
        and add them as inbound records (de-duplicated by Instance Identifier
        and payload hash). The auto-sync cron then turns the new records into
        bills. Returns the number of newly fetched documents.

        When a list is passed in ``errors``, the reason of every failure is
        appended to it so the caller (the manual button) can show it.
        """
        from .pct_remote import PctRemoteClient

        def _note_error(company, message):
            _logger.warning('Taxilla inbound fetch failed for %s: %s',
                            company.name, message)
            if company:
                self._log_inbound_fetch_error(company, message)
            if errors is not None:
                errors.append(message)

        companies = self.env['res.company'].search(
            [('taxilla_enabled', '=', True)])
        if not companies:
            message = _('No company has Taxilla e-Invoicing enabled. '
                        'Enable it in the Taxilla configuration first.')
            _logger.warning('Taxilla inbound fetch: %s', message)
            if errors is not None:
                errors.append(message)
            return 0
        added = 0
        for company in companies:
            # A disabled or exhausted subscription may not pull documents
            # either, so validate it once per company (the per-document call
            # is disabled below).
            try:
                company._pct_license_check()
            except Exception as exc:
                _note_error(company, str(exc))
                continue
            remote = PctRemoteClient(self.env, company)
            existing_records = self.with_company(company.id).search([
                ('company_id', '=', company.id)])
            known_instances = [
                rec.instance_identifier for rec in existing_records
                if rec.instance_identifier]
            known_ids = [
                rec.taxilla_transaction_id for rec in existing_records
                if rec.taxilla_transaction_id]
            try:
                # One backend call lists the transactions, downloads each
                # XML and parses it. Doing this per document made a sync of
                # 30 documents take several minutes and left the dashboard
                # empty until it finished.
                documents = remote.fetch_inbound_documents(
                    known_instances=known_instances, known_ids=known_ids)
            except Exception as exc:
                _note_error(company, str(exc))
                continue
            for item in documents:
                tx = item.get('transaction') or {}
                tx_id = tx.get('id')
                if not tx_id:
                    continue
                instance = tx.get('instanceIdentifier') or ''
                meta = {
                    'taxilla_transaction_id': tx_id,
                    'taxilla_status': tx.get('status') or '',
                    'message_id': tx.get('messageId') or '',
                    'received_date': _parse_iso_datetime(tx.get('createdDate')),
                    'error_details': tx.get('errorDetails') or False,
                }
                existing = self.browse()
                if instance:
                    existing = self.search([
                        ('company_id', '=', company.id),
                        ('instance_identifier', '=', instance),
                    ], limit=1)
                if not existing:
                    existing = self.search([
                        ('company_id', '=', company.id),
                        ('taxilla_transaction_id', '=', tx_id),
                    ], limit=1)
                if existing:
                    existing.write(meta)
                    continue
                xml = item.get('xml') or ''
                error = item.get('error')
                if not error and not xml:
                    error = 'Empty XML payload.'
                if error:
                    # No usable artifact - keep a record so the transaction
                    # is visible, can be retried, and does not stop the rest
                    # of the batch.
                    self.with_company(company.id).create({
                        'company_id': company.id,
                        'state': 'error',
                        'instance_identifier': instance or tx_id,
                        'taxilla_transaction_id': tx_id,
                        'taxilla_status': tx.get('status') or '',
                        'message_id': tx.get('messageId') or '',
                        'receiver_peppol_id': (
                            tx.get('receiverParticipantID') or '').split('::')[-1],
                        'payload_xml': xml or False,
                        'error_message': error,
                        'received_date': _parse_iso_datetime(tx.get('createdDate')),
                        'error_details': tx.get('errorDetails') or False,
                    })
                    continue
                try:
                    record = self.create_from_xml(
                        xml, company=company, check_subscription=False,
                        precomputed=(item.get('hash') or '',
                                     item.get('data') or {}))
                except Exception as exc:
                    _logger.warning(
                        'Taxilla inbound: cannot store document %s for %s: %s',
                        instance or tx_id, company.name, exc)
                    self.with_company(company.id).create({
                        'company_id': company.id,
                        'state': 'error',
                        'instance_identifier': instance or tx_id,
                        'taxilla_transaction_id': tx_id,
                        'taxilla_status': tx.get('status') or '',
                        'message_id': tx.get('messageId') or '',
                        'payload_xml': xml,
                        'error_message': str(exc),
                        'received_date': _parse_iso_datetime(tx.get('createdDate')),
                        'error_details': tx.get('errorDetails') or False,
                    })
                    continue
                if not record.taxilla_transaction_id:
                    record.write(meta)
                    added += 1
        return added

    def action_fetch_inbound(self):
        """Button: pull inbound documents from the Taxilla Access Point now."""
        errors = []
        count = self._sync_inbound_from_taxilla(errors=errors)
        if errors:
            return {
                'type': 'ir.actions.client',
                'tag': 'display_notification',
                'params': {
                    'type': 'warning',
                    'title': _('Inbound Sync'),
                    'message': '\n'.join(errors),
                    'sticky': True,
                },
            }
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'type': 'success',
                'title': _('Inbound Sync'),
                'message': _('%s inbound document(s) processed.' % count),
                'sticky': False,
            },
        }

    # ------------------------------------------------------------------
    # Manual load / wizard
    # ------------------------------------------------------------------
    def action_load_manual(self):
        """Open the 'Load Bill Manually' wizard to paste an XML document."""
        return {
            'type': 'ir.actions.act_window',
            'name': 'Load Bill Manually',
            'res_model': 'taxilla.inbound.import',
            'view_mode': 'form',
            'target': 'new',
            'context': self.env.context,
        }

    def action_view_log(self):
        self.ensure_one()
        if not self.log_id:
            return True
        return {
            'type': 'ir.actions.act_window',
            'res_model': 'taxilla.sync.log',
            'view_mode': 'form',
            'res_id': self.log_id.id,
        }

    # ------------------------------------------------------------------
    # Auto-sync cron
    # ------------------------------------------------------------------
    def _cron_auto_sync(self):
        """Scheduled action:
          * inbound: generate the vendor bill for every received document
            (one bill per document, deduplicated by payload hash);
          * outbound: auto-submit posted invoices / credit notes to Taxilla
            when the company has 'Auto-submit on Post' enabled and the
            document was never submitted (e.g. posted while auto-submit was
            off).
        """
        companies = self.env['res.company'].search(
            [('taxilla_enabled', '=', True)])
        if not companies:
            return
        # 1) Pull new inbound documents from the Taxilla Access Point
        #    (the fetched records then flow through the bill generation below)
        try:
            self._sync_inbound_from_taxilla()
        except Exception as exc:
            _logger.warning('Auto-sync: inbound fetch failed: %s', exc)
        for company in companies:
            # --- Inbound: received -> bill ---
            inbound = self.with_company(company.id).search([
                ('company_id', '=', company.id),
                ('state', '=', 'received'),
                ('move_id', '=', False),
            ])
            inbound._create_bills_batch()
            # --- Outbound: auto-submit posted documents never submitted ---
            if not company.taxilla_auto_submit:
                continue
            moves = self.env['account.move'].with_company(company.id).search([
                ('company_id', '=', company.id),
                ('move_type', 'in', ('out_invoice', 'out_refund')),
                ('state', '=', 'posted'),
                ('taxilla_state', '=', 'draft'),
            ])
            for move in moves:
                try:
                    move._taxilla_submit()
                except Exception as exc:
                    _logger.warning(
                        'Auto-sync: outbound submission failed for %s: %s',
                        move.name, exc)
