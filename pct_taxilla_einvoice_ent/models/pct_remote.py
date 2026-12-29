# -*- coding: utf-8 -*-
"""Thin client for the Perfonec PCT Taxilla backend service.

The heavy logic (UAE PINT XML building/parsing, Taxilla Access Point API,
delivery status, artifacts and the subscription gate) runs on the Perfonec
server. This module only collects the company's Taxilla settings and sends
JSON requests to it.

    BACKEND_BASE_URL <- fixed Perfonec endpoint (not a customer setting)
"""
import datetime
import json
import logging
from decimal import Decimal

import requests

from odoo import _
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)

# The Perfonec Taxilla backend service. It is fixed in code: it is not a
# customer setting and is not shown in the UI.
BACKEND_BASE_URL = 'https://odooesyncdb.perfonec.net'
REQUEST_TIMEOUT = 60


def _json_default(value):
    if isinstance(value, (datetime.datetime, datetime.date)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return float(value)
    return str(value)


class PctRemoteClient:
    """JSON client for the Perfonec Taxilla backend service."""

    def __init__(self, env, company):
        self.env = env
        self.company = company.sudo()

    # ------------------------------------------------------------------
    # Configuration
    # ------------------------------------------------------------------
    def settings(self):
        c = self.company
        return {
            'company_name': c.name or '',
            'client_id': c.taxilla_client_id or '',
            'client_secret': c.taxilla_client_secret or '',
            'peppol_id': c.taxilla_peppol_id or '',
            'trn': c.taxilla_trn or '',
            'tin': c.taxilla_tin or '',
            'environment': c.taxilla_environment or 'qa',
            'token_url': c.taxilla_token_url or '',
            'outbound_url': c.taxilla_outbound_url or '',
            'transaction_status_url': c.taxilla_transaction_status_url or '',
            'document_transactions_url': (
                c.taxilla_document_transactions_url or ''),
            'transaction_stream_url': c.taxilla_transaction_stream_url or '',
            'org_id': c.taxilla_org_id or '',
            'inbound_fetch_days': c.taxilla_inbound_fetch_days or 30,
            'inbound_fetch_size': c.taxilla_inbound_fetch_size or 10,
        }

    def _credentials(self):
        key = (self.company.pct_license_key or '').strip()
        if not key:
            raise UserError(_(
                "No PCT Subscription Key is configured for company %s.\n"
                "Enter the key issued by Perfonec in Accounting -> "
                "Configuration -> Taxilla e-Invoicing -> Configuration -> "
                "Subscription.") % self.company.name)
        client_id = (self.company.taxilla_client_id or '').strip()
        if not client_id:
            raise UserError(_(
                "No Taxilla Client ID is configured for company %s.\n"
                "Enter it in Accounting -> Configuration -> Taxilla "
                "e-Invoicing -> Configuration -> Credentials & Endpoints "
                "-> Client ID.") % self.company.name)
        return key, client_id

    # ------------------------------------------------------------------
    # Transport
    # ------------------------------------------------------------------
    def call(self, endpoint, payload=None):
        key, client_id = self._credentials()
        body = {
            'license_key': key,
            'client_id': client_id,
            'settings': self.settings(),
        }
        body.update(payload or {})
        url = '%s/pct_taxilla/api/%s' % (BACKEND_BASE_URL, endpoint)
        _logger.info('PCT Taxilla backend call %s for company %s',
                     endpoint, self.company.name)
        try:
            # Normalise the body (dates, Decimal) to plain JSON values.
            encoded = json.dumps(body, default=_json_default)
            response = requests.post(
                url, data=encoded.encode('utf-8'),
                timeout=REQUEST_TIMEOUT,
                headers={'Accept': 'application/json',
                         'Content-Type': 'application/json'})
        except requests.exceptions.RequestException as exc:
            raise UserError(_(
                "The PCT Taxilla service cannot be reached.\n"
                "URL: %s\nDetails: %s\n"
                "Check the server's internet connection and try again."
            ) % (url, exc))
        try:
            data = response.json()
        except ValueError:
            raise UserError(_(
                "The PCT Taxilla service returned an unexpected answer "
                "(HTTP %s).\nURL: %s") % (response.status_code, url))
        if not isinstance(data, dict):
            raise UserError(_(
                "The PCT Taxilla service returned an unexpected answer "
                "(HTTP %s).\nURL: %s") % (response.status_code, url))
        if not data.get('success'):
            raise UserError(data.get('message') or _(
                "The PCT Taxilla service refused the request."))
        return data.get('result') or {}

    # ------------------------------------------------------------------
    # Typed helpers
    # ------------------------------------------------------------------
    def build_document(self, snapshot, validate=False):
        """Build the XML on the backend (and validate when asked). Returns
        the full result dict (``xml`` and ``instance_identifier``)."""
        return self.call('build', {'snapshot': snapshot,
                                   'validate': bool(validate)})

    def build_xml(self, data):
        return self.call('build', {'data': data}).get('xml') or ''

    def submit_xml(self, xml):
        return self.call('submit', {'xml': xml}).get('response') or {}

    def parse_xml(self, xml):
        result = self.call('parse', {'xml': xml})
        return result.get('hash') or '', result.get('data') or {}

    def fetch_status(self, instance_identifier, transmission_type):
        return self.call('status', {
            'instance_identifier': instance_identifier,
            'transmission_type': transmission_type,
        })

    def fetch_artifact(self, transaction_id):
        result = self.call('artifact', {'transaction_id': transaction_id})
        import base64
        content = base64.b64decode(result.get('content_b64') or '')
        return (result.get('filename') or 'taxilla-artifact.bin',
                result.get('mimetype') or 'application/octet-stream',
                content)

    def fetch_inbound_transactions(self, start_date=None, end_date=None):
        payload = {}
        if start_date:
            payload['start_date'] = start_date
        if end_date:
            payload['end_date'] = end_date
        result = self.call('inbound_list', payload)
        org_id = result.get('org_id')
        if org_id and not self.company.taxilla_org_id:
            self.company.write({'taxilla_org_id': org_id})
        return result.get('transactions') or []

    def fetch_transaction_xml(self, transaction_id):
        return self.call('inbound_xml', {
            'transaction_id': transaction_id}).get('xml') or ''

    def fetch_inbound_documents(self, start_date=None, end_date=None,
                                known_instances=None, known_ids=None):
        """Fetch INBOUND transactions with their XML already fetched and
        parsed by the backend, in one request. Returns a list of
        ``{'transaction', 'xml', 'hash', 'data', 'error', 'skipped'}``
        items. Transactions in ``known_instances`` / ``known_ids`` are not
        downloaded again.

        When the backend is still the old build (it does not know
        ``inbound_fetch``), fall back to the separate ``inbound_list``,
        ``inbound_xml`` and ``parse`` calls so the sync still works.
        """
        payload = {}
        if start_date:
            payload['start_date'] = start_date
        if end_date:
            payload['end_date'] = end_date
        if known_instances:
            payload['known_instances'] = list(known_instances)
        if known_ids:
            payload['known_ids'] = list(known_ids)
        try:
            result = self.call('inbound_fetch', payload)
        except UserError as exc:
            if 'Unknown endpoint' not in str(exc):
                raise
            _logger.warning(
                'PCT Taxilla backend has no inbound_fetch endpoint. '
                'Using the slow per-document calls.')
            return self._fetch_inbound_documents_compat(
                start_date=start_date, end_date=end_date,
                known_instances=set(known_instances or []),
                known_ids=set(known_ids or []))
        org_id = result.get('org_id')
        if org_id and not self.company.taxilla_org_id:
            self.company.write({'taxilla_org_id': org_id})
        return result.get('documents') or []

    def _fetch_inbound_documents_compat(self, start_date=None, end_date=None,
                                        known_instances=None, known_ids=None):
        """Old-backend path: list, then download and parse each new XML."""
        known_instances = set(known_instances or [])
        known_ids = set(known_ids or [])
        documents = []
        for tx in self.fetch_inbound_transactions(start_date, end_date):
            item = {'transaction': tx}
            tx_id = tx.get('id') if isinstance(tx, dict) else None
            if not tx_id:
                item['error'] = 'Transaction id is missing.'
                documents.append(item)
                continue
            instance = tx.get('instanceIdentifier') or ''
            if tx_id in known_ids or (instance and
                                      instance in known_instances):
                item['skipped'] = True
                documents.append(item)
                continue
            try:
                xml = self.fetch_transaction_xml(tx_id) or ''
            except Exception as exc:
                item['error'] = 'Artifact fetch failed: %s' % exc
                documents.append(item)
                continue
            item['xml'] = xml
            try:
                item['hash'], item['data'] = self.parse_xml(xml)
            except Exception as exc:
                item['error'] = ('Cannot parse the inbound document: %s'
                                 % exc)
            documents.append(item)
        return documents
