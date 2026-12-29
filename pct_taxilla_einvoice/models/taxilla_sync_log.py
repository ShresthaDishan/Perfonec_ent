# -*- coding: utf-8 -*-
import base64
import io

from odoo import api, fields, models, _
from odoo.exceptions import UserError

from .pct_errors import normalise_error
from .pint_codes import CORNER_STATUS_SELECTION, NOT_AVAILABLE


class TaxillaSyncLog(models.Model):
    """Audit log for every inbound/outbound Taxilla interaction.

    Mirrors the response envelope returned by the Taxilla Access Point
    (id, messageId, instanceIdentifier, sender/receiver participant IDs,
    documentTypeID, status, errorDetails, createdDate).
    """
    _name = 'taxilla.sync.log'
    _inherit = ['pct.no.delete.mixin']
    _description = 'Taxilla Transmission Log'
    _order = 'id desc'
    _rec_name = 'display_name'

    display_name = fields.Char(string='Reference', compute='_compute_display_name')
    company_id = fields.Many2one(
        'res.company', string='Company', required=True,
        default=lambda self: self.env.company)
    move_id = fields.Many2one('account.move', string='Invoice / Bill', ondelete='set null')
    direction = fields.Selection([
        ('outbound', 'Outbound (sent to Taxilla)'),
        ('inbound', 'Inbound (purchase document)'),
    ], string='Direction', default='outbound', required=True)
    document_type = fields.Selection([
        ('out_invoice', '380 - Commercial Invoice (Outbound)'),
        ('out_invoice_480', '480 - Invoice out of scope for tax (Outbound)'),
        ('out_refund', '381 - Credit Note (Outbound)'),
        ('out_refund_81', '81 - Credit note out of scope for tax (Outbound)'),
        ('in_invoice', '380 - Commercial Invoice (Inbound)'),
        ('in_refund', '381 - Credit Note (Inbound)'),
    ], string='Document Type')
    state = fields.Selection([
        ('pending', 'Pending'),
        ('sent', 'Sent'),
        ('success', 'Success'),
        ('validation_error', 'Validation Error'),
        ('error', 'Error'),
    ], string='Status', default='pending', required=True)

    # Taxilla response envelope
    taxilla_id = fields.Char(string='Taxilla Document ID')
    message_id = fields.Char(string='Message ID')
    instance_identifier = fields.Char(string='Instance Identifier')
    sender_participant_id = fields.Char(string='Sender Participant ID')
    receiver_participant_id = fields.Char(string='Receiver Participant ID')
    document_type_id = fields.Char(string='Document Type ID')
    error_details = fields.Text(string='Error Details')

    # Asynchronous Peppol delivery status (polled from the Taxilla
    # transactions API; the submission SUCCESS only means the Access Point
    # accepted the document, not that the receiver got it).
    delivery_status = fields.Selection([
        ('processing', 'Processing'),
        ('delivered', 'Delivered'),
        ('failed', 'Delivery Failed'),
    ], string='Delivery Status', default='processing',
        help="Peppol delivery confirmation polled from the Taxilla Access "
             "Point transactions API. 'Delivered' is the final end-to-end "
             "acknowledgement; submission SUCCESS alone is not.")
    transaction_id = fields.Char(string='Transaction ID')
    c3_status = fields.Selection(
        CORNER_STATUS_SELECTION, string='ASP Status (C3)',
        default=NOT_AVAILABLE, readonly=True, copy=False,
        help="Status of the second party's Access Point (Peppol corner 3), "
             "taken from the C3 steps of the Taxilla status API.")
    c5_status = fields.Selection(
        CORNER_STATUS_SELECTION, string='FTA Status (C5)',
        default=NOT_AVAILABLE, readonly=True, copy=False,
        help="Status of the tax authority reporting (Peppol corner 5), "
             "taken from the C5 steps of the Taxilla status API.")

    # Payloads / audit trail
    payload_xml = fields.Text(string='Submitted XML', readonly=True)
    response_data = fields.Text(string='API Response', readonly=True)
    status_response = fields.Text(
        string='Delivery Status Response', readonly=True,
        help="Raw JSON returned by the last 'Refresh Peppol Status' poll "
             "(every flow step: OUTBOUND, C2_TDD_OUTBOUND, MLS_INBOUND...).")
    attempts = fields.Integer(string='Attempts', default=0)
    error_summary = fields.Text(
        string='Error Summary', readonly=True,
        help="Actionable summary derived from the raw Taxilla error.")
    artifact_attachment_id = fields.Many2one(
        'ir.attachment', string='Taxilla Artifact', readonly=True, copy=False)
    payment_state = fields.Selection(
        related='move_id.taxilla_payment_state', string='Settlement',
        readonly=True)
    identifier_history_ids = fields.One2many(
        'taxilla.identifier.history', 'log_id',
        string='Identifier History', readonly=True)
    last_error = fields.Text(string='Last Error')
    sent_date = fields.Datetime(string='Sent Date')
    response_date = fields.Datetime(string='Response Date')
    sent_by = fields.Many2one('res.users', string='Sent By')

    @api.model
    def _taxilla_error_vals(self, vals):
        """Fill ``error_summary`` whenever a raw error is written."""
        if 'error_details' in vals or 'last_error' in vals:
            raw = vals.get('error_details') or vals.get('last_error')
            vals['error_summary'] = normalise_error(raw) if raw else False

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            self._taxilla_error_vals(vals)
        return super().create(vals_list)

    def write(self, vals):
        self._taxilla_error_vals(vals)
        return super().write(vals)

    def _compute_display_name(self):
        for rec in self:
            ref = rec.instance_identifier or rec.move_id.name or str(rec.id)
            rec.display_name = '%s [%s]' % (ref, rec.state)

    def action_fetch_artifact(self):
        """Download and attach the Taxilla PDF/XML for these transmissions."""
        self.ensure_one()
        if not (self.transaction_id or self.taxilla_id):
            raise UserError(_(
                "This transmission has no Taxilla transaction/document id "
                "yet - submit the document first."))
        from .pct_remote import PctRemoteClient
        filename, mimetype, content = PctRemoteClient(
            self.env, self.company_id).fetch_artifact(
            self.transaction_id or self.taxilla_id)
        attachment = self.env['ir.attachment'].sudo().create({
            'name': filename,
            'datas': base64.b64encode(content),
            'mimetype': mimetype,
            'res_model': 'account.move' if self.move_id else 'taxilla.sync.log',
            'res_id': self.move_id.id if self.move_id else self.id,
        })
        self.artifact_attachment_id = attachment
        return {
            'type': 'ir.actions.act_url',
            'url': '/web/content/%s?download=true' % attachment.id,
            'target': 'self',
        }

    def action_export_xlsx(self):
        """Export the selected transmissions (XLSX, CSV fallback)."""
        headers = ['Date', 'Reference', 'Document', 'Direction',
                   'Document Type', 'Status', 'Delivery', 'ASP Status (C3)',
                   'FTA Status (C5)', 'Settlement',
                   'Taxilla ID', 'Transaction ID', 'Receiver', 'Attempts',
                   'Error']
        rows = []
        for rec in self:
            rows.append([
                str(rec.sent_date or ''), rec.display_name or '',
                rec.move_id.name or '', rec.direction or '',
                rec.document_type or '', rec.state or '',
                rec.delivery_status or '', rec.c3_status or '',
                rec.c5_status or '', rec.payment_state or '',
                rec.taxilla_id or '', rec.transaction_id or '',
                rec.receiver_participant_id or '', rec.attempts or 0,
                (rec.error_summary or rec.last_error or '')[:500],
            ])
        try:
            import xlsxwriter
            output = io.BytesIO()
            book = xlsxwriter.Workbook(output, {'in_memory': True})
            sheet = book.add_worksheet('Transmissions')
            bold = book.add_format({'bold': True})
            for col, header in enumerate(headers):
                sheet.write(0, col, header, bold)
            for row_idx, row in enumerate(rows, start=1):
                for col, value in enumerate(row):
                    sheet.write(row_idx, col, value)
            sheet.set_column(0, len(headers) - 1, 22)
            book.close()
            content = output.getvalue()
            mimetype, ext = ('application/vnd.openxmlformats-officedocument'
                             '.spreadsheetml.sheet', 'xlsx')
        except ImportError:  # pragma: no cover - xlsxwriter is an Odoo dep
            lines = [','.join(headers)]
            for row in rows:
                lines.append(','.join(
                    '"%s"' % str(value).replace('"', '""') for value in row))
            content = ('\n'.join(lines) + '\n').encode('utf-8')
            mimetype, ext = 'text/csv', 'csv'
        attachment = self.env['ir.attachment'].sudo().create({
            'name': 'taxilla-transmissions-%s.%s'
                    % (fields.Date.today(), ext),
            'datas': base64.b64encode(content),
            'mimetype': mimetype,
            'res_model': 'taxilla.sync.log',
        })
        return {
            'type': 'ir.actions.act_url',
            'url': '/web/content/%s?download=true' % attachment.id,
            'target': 'self',
        }

    def action_view_move(self):
        self.ensure_one()
        if not self.move_id:
            return True
        return {
            'type': 'ir.actions.act_window',
            'res_model': 'account.move',
            'view_mode': 'form',
            'res_id': self.move_id.id,
        }

    def action_view_payload(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': 'Taxilla Payload',
            'res_model': 'taxilla.sync.log',
            'view_mode': 'form',
            'res_id': self.id,
            'context': {'readonly_payload': True},
        }

    def action_taxilla_retry(self):
        """Button: re-submit the failed transmissions of this record."""
        for log in self:
            log._taxilla_retry()
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'type': 'warning' if any(
                    l.state in ('error', 'validation_error') for l in self)
                else 'success',
                'title': 'Retry Submission',
                'message': ('Retry failed - see Last Error.' if any(
                    l.state in ('error', 'validation_error') for l in self)
                    else 'Document accepted by Taxilla.'),
                'sticky': False,
                'next': {'type': 'ir.actions.client',
                         'tag': 'soft_reload'},
            },
        }

    def _taxilla_retry(self):
        """Re-submit a failed document using the same Instance Identifier
        (allowed by Taxilla for validation/auth/timeout errors). Both
        outbound and inbound documents are submitted through the same
        submission endpoint - Taxilla derives the direction from the SBDH
        sender.
        """
        self.ensure_one()
        if not self.move_id:
            return self
        from .pct_license import DIRECTION_OUTGOING
        from .pct_remote import PctRemoteClient
        remote = PctRemoteClient(self.env, self.company_id)
        self.attempts += 1
        self.env['taxilla.identifier.history'].create({
            'company_id': self.company_id.id,
            'move_id': self.move_id.id,
            'log_id': self.id,
            'instance_identifier': (self.instance_identifier
                                    or self.move_id.name),
            'attempt': self.attempts + 1,
            'state': 'pending',
            'note': 'Automatic retry',
        })
        # A retry is another send to Taxilla, so it reserves an outgoing credit
        # like the original submission - and returns it again if the retry is
        # not accepted.
        try:
            self.company_id._pct_license_consume(
                DIRECTION_OUTGOING,
                reference=self.instance_identifier or self.display_name)
        except Exception as exc:
            self.write({
                'state': 'error',
                'last_error': str(exc),
                'response_date': fields.Datetime.now(),
            })
            return self
        try:
            response = remote.submit_xml(self.payload_xml)
        except Exception as exc:
            # Not accepted: return the credit reserved for this retry.
            self.company_id._pct_license_release(
                DIRECTION_OUTGOING,
                reference=self.instance_identifier or self.display_name)
            self.write({
                'state': 'error',
                'last_error': str(exc),
                'response_date': fields.Datetime.now(),
            })
            return self
        resp = response.get('response') or {}
        status = (resp.get('status') or '').upper()
        if status != 'SUCCESS':
            # Taxilla refused the document: return the reserved credit.
            self.company_id._pct_license_release(
                DIRECTION_OUTGOING,
                reference=self.instance_identifier or self.display_name)
        self.write({
            'c3_status': NOT_AVAILABLE,
            'c5_status': NOT_AVAILABLE,
            'state': 'success' if status == 'SUCCESS' else 'validation_error',
            'taxilla_id': resp.get('id'),
            'message_id': resp.get('messageId'),
            'error_details': resp.get('errorDetails'),
            'response_data': str(response),
            'response_date': fields.Datetime.now(),
        })
        if self.move_id:
            self.move_id.taxilla_state = self.state
        return self

    def action_taxilla_refresh_status(self):
        """Button: poll the Peppol delivery status for these transmissions."""
        for log in self:
            if log.instance_identifier:
                log._taxilla_refresh_status()
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'type': 'warning' if any(
                    l.delivery_status == 'failed' for l in self) else 'info',
                'title': 'Peppol Delivery Status',
                'message': ('Delivery failed - see Last Error / Delivery '
                            'Status Response.' if any(
                                l.delivery_status == 'failed' for l in self)
                            else 'Delivery status refreshed.'),
                'sticky': False,
                'next': {'type': 'ir.actions.client',
                         'tag': 'soft_reload'},
            },
        }

    def _taxilla_refresh_status(self):
        """Poll the asynchronous Peppol delivery status from Taxilla and
        store it on the log."""
        self.ensure_one()
        if not self.instance_identifier:
            return self
        from .pct_remote import PctRemoteClient
        transmission = 'inbound' if self.direction == 'inbound' else 'outbound'
        result = PctRemoteClient(self.env, self.company_id).fetch_status(
            self.instance_identifier, transmission)
        status = (result.get('status') or 'PROCESSING').upper()
        mapping = {'SUCCESS': 'delivered', 'FAILED': 'failed',
                   'PROCESSING': 'processing'}
        import json
        vals = {
            'delivery_status': mapping.get(status, 'processing'),
            'transaction_id': (result.get('transaction_id')
                               or self.transaction_id),
            'response_date': fields.Datetime.now(),
            'status_response': json.dumps(
                result.get('raw') or {}, indent=2, ensure_ascii=False,
                default=str),
        }
        for key in ('c3_status', 'c5_status'):
            if result.get(key):
                vals[key] = result[key]
        failures = result.get('failures') or []
        if status == 'FAILED':
            steps = result.get('steps') or []
            vals['last_error'] = '\n'.join(
                (['Steps: ' + '; '.join(steps)] if steps else [])
                + failures) or 'Delivery failed (no detail returned).'
            vals['error_details'] = '\n'.join(failures) or self.error_details
        elif self.state == 'success':
            # The submission was accepted and no step is failing any more, so
            # drop the stale text left over from earlier rejected attempts.
            vals.update({'last_error': False, 'error_details': False})
        self.write(vals)
        return self
