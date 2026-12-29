# -*- coding: utf-8 -*-
"""
Inbound webhook for Taxilla push notifications.

Taxilla can push purchase invoices (received from the Peppol network) to your
ERP. This controller receives the PINT XML, validates it against the company
webhook token and hands it to the taxilla.inbound pipeline (same one used by
the 'Load Bill Manually' wizard and the auto-sync cron):

    create_from_xml()  -> deduplicates by payload hash / InstanceIdentifier
    _create_bill()     -> matches/creates products and creates the vendor bill

The document therefore appears in the Taxilla -> Inbound Invoices dashboard
and can never create more than one bill, regardless of how many times Taxilla
re-delivers it.

Configure the callback URL in the Taxilla dashboard as:
    https://<your-odoo-host>/taxilla/webhook
and put the token issued by Taxilla in the 'Taxilla Webhook Token' field on
the same company (Accounting -> Configuration -> Taxilla e-Invoicing -> Configuration).
"""
import hmac
import logging

from odoo import fields, http
from odoo.http import request

_logger = logging.getLogger(__name__)


class TaxillaWebhook(http.Controller):

    @http.route('/taxilla/webhook', type='http', auth='public',
                methods=['POST'], csrf=False)
    def taxilla_webhook(self, **kw):
        """Receive PINT XML pushed by Taxilla and create the vendor bill."""
        # The token is read from headers only. A query-string token is
        # accepted only for legacy companies that explicitly enabled it,
        # because URLs end up in proxy and web-server access logs.
        header_token = (request.httprequest.headers.get('X-Webhook-ApiKey')
                        or request.httprequest.headers.get('Authorization'))
        if header_token and header_token.lower().startswith('bearer '):
            header_token = header_token[7:]
        header_token = (header_token or '').strip()

        body = request.httprequest.get_data(as_text=True)

        # taxilla_webhook_token is stored encrypted, so it cannot be used in
        # a search domain - compare in Python (a handful of companies).
        query_token = (kw.get('token') or kw.get('apiKey') or '').strip()
        company = None
        for candidate in request.env['res.company'].sudo().search([]):
            stored = (candidate.taxilla_webhook_token or '').strip()
            if not stored:
                continue
            if header_token and hmac.compare_digest(
                    stored.encode(), header_token.encode()):
                company = candidate
                break
            if (not header_token and query_token
                    and candidate.taxilla_webhook_allow_query_token
                    and hmac.compare_digest(
                        stored.encode(), query_token.encode())):
                company = candidate
                break
        if not company:
            _logger.warning('Taxilla webhook with unknown/invalid token')
            return self._error('Invalid webhook token', status=401)
        inbound_model = request.env['taxilla.inbound'].sudo()

        try:
            inbound = inbound_model.create_from_xml(body, company=company)
        except Exception as exc:
            _logger.exception('Taxilla webhook: cannot process payload')
            request.env['taxilla.sync.log'].sudo().create({
                'company_id': company.id,
                'direction': 'inbound',
                'state': 'error',
                'last_error': str(exc),
                'response_data': body[:2000],
                'response_date': fields.Datetime.now(),
            })
            return self._error(str(exc))

        if inbound.move_id:
            # Re-delivery of a document that already produced a bill
            bill = inbound.move_id
            return self._ok(
                'Bill %s already exists for this document' % bill.name)

        try:
            bill = inbound._create_bill()
        except Exception as exc:
            _logger.exception('Taxilla webhook: bill creation failed')
            return self._error(str(exc))

        return self._ok('Bill %s created' % bill.name)

    # ------------------------------------------------------------------
    # Responses
    # ------------------------------------------------------------------
    def _ok(self, message):
        return request.make_json_response({'success': True, 'message': message})

    def _error(self, message, status=400):
        return request.make_json_response({'success': False, 'message': message},
                                          status=status)
