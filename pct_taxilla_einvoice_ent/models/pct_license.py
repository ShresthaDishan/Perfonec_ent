# -*- coding: utf-8 -*-
# Part of Perfonec. See LICENSE file for full copyright and licensing details.
"""PCT OeSync subscription gate.

Every document this module sends to Taxilla (including a retry) and every
vendor bill it creates from a received e-invoice consumes one *document
credit* on the Perfonec subscription server (module ``pct_oesync_key``).

The server owns the client name, the two limits and the counters; this module
only asks for permission and mirrors the answer on the company record so the
user can see what is left:

    res.company.pct_license_key            <- the key typed by the customer
    res.company.pct_license_state          <- valid / disabled / exhausted / invalid
    res.company.pct_license_incoming_*     <- last known limit / used / remaining

Nothing works without a valid, enabled key: ``_pct_license_consume()`` raises
a UserError explaining exactly what is wrong and what to do about it.
"""
import logging

import requests

from odoo import fields, _
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)

# The Perfonec subscription server. It is fixed in code: it is not a
# customer setting and is not shown in the UI.
LICENSE_BASE_URL = 'https://sales.perfonec.net'
DIRECTION_INCOMING = 'incoming'
DIRECTION_OUTGOING = 'outgoing'
# Plain strings: a module-level _() has no language to translate with at
# import time and logs a stack trace on every server start.
DIRECTION_LABELS = {
    DIRECTION_INCOMING: 'Incoming Document',
    DIRECTION_OUTGOING: 'Outgoing Document',
}
REQUEST_TIMEOUT = 20


class PctLicenseClient:
    """Thin JSON client for the ``pct_oesync_key`` subscription service."""

    def __init__(self, env, company):
        self.env = env
        self.company = company

    # ------------------------------------------------------------------
    # Configuration
    # ------------------------------------------------------------------
    def _base_url(self):
        return LICENSE_BASE_URL

    def _url(self, endpoint):
        return '%s/pct_oesync/api/%s' % (self._base_url(), endpoint)

    def _key(self):
        key = (self.company.sudo().pct_license_key or '').strip()
        if not key:
            raise UserError(_(
                "No PCT Subscription Key is configured for company %s.\n"
                "Enter the key issued by Perfonec in "
                "Accounting -> Configuration -> Taxilla e-Invoicing -> Configuration -> Subscription. Nothing "
                "can be sent to or received from Taxilla without it."
            ) % self.company.name)
        return key

    # ------------------------------------------------------------------
    # Transport
    # ------------------------------------------------------------------
    def _client_id(self):
        client_id = (self.company.sudo().taxilla_client_id or '').strip()
        if not client_id:
            raise UserError(_(
                "No Taxilla Client ID is configured for company %s.\n"
                "The PCT subscription is bound to a Client ID: enter it in "
                "Accounting -> Configuration -> Taxilla e-Invoicing -> Configuration -> Credentials & Endpoints "
                "-> Client ID.") % self.company.name)
        return client_id

    def _call(self, endpoint, values=None):
        """POST to the subscription server and return the decoded payload."""
        key = self._key()
        client_id = self._client_id()
        url = self._url(endpoint)
        payload = {'key': key, 'client_id': client_id}
        payload.update(values or {})
        _logger.info('PCT subscription %s for company %s',
                     endpoint, self.company.name)
        try:
            response = requests.post(
                url, json=payload, timeout=REQUEST_TIMEOUT,
                headers={'Accept': 'application/json'})
        except requests.exceptions.RequestException as exc:
            raise UserError(_(
                "The PCT subscription server cannot be reached.\n"
                "URL: %s\nDetails: %s\n"
                "Check the server's internet connection and try again."
            ) % (url, exc))

        try:
            data = response.json()
        except ValueError:
            raise UserError(_(
                "The PCT subscription server returned an unexpected answer "
                "(HTTP %s).\nURL: %s\n"
                "The Perfonec subscription server did not answer with a "
                "valid response. Try again in a few minutes or contact "
                "Perfonec."
            ) % (response.status_code, url))
        if not isinstance(data, dict):
            raise UserError(_(
                "The PCT subscription server returned an unexpected answer "
                "(HTTP %s).\nURL: %s") % (response.status_code, url))

        data.setdefault('success', response.status_code < 400)
        data.setdefault('allowed', False)
        return data

    # ------------------------------------------------------------------
    # State mirror
    # ------------------------------------------------------------------
    def _apply(self, data):
        """Store the answer on the company (read-only mirror for the UI)."""
        company = self.company.sudo()
        vals = {
            'pct_license_last_check': fields.Datetime.now(),
            'pct_license_message': (data.get('message') or '')[:255],
        }
        if data.get('client_name'):
            vals['pct_license_client_name'] = data['client_name']
        for direction in (DIRECTION_INCOMING, DIRECTION_OUTGOING):
            info = data.get(direction) or {}
            vals['pct_license_%s_limit' % direction] = info.get('limit') or 0
            vals['pct_license_%s_used' % direction] = info.get('used') or 0
        if data.get('reason') in ('client_mismatch', 'client_id_not_set'):
            vals['pct_license_state'] = 'client_mismatch'
        elif not data.get('success'):
            vals['pct_license_state'] = 'invalid'
        elif not data.get('active', True):
            vals['pct_license_state'] = 'disabled'
        elif not data.get('allowed', True):
            vals['pct_license_state'] = 'exhausted'
        else:
            vals['pct_license_state'] = 'valid'
        try:
            company.write(vals)
        except Exception:        # never break a submission for bookkeeping
            _logger.exception('Cannot store the PCT subscription status')

    # ------------------------------------------------------------------
    # Read-only check
    # ------------------------------------------------------------------
    def fetch(self):
        """Ask the server for the current state; never raises for a refused
        key (the payload carries success / allowed / message)."""
        return self._call('validate')

    def check(self):
        """Validate the key and raise if the subscription is unusable."""
        data = self.fetch()
        self._apply(data)
        if data.get('reason') in ('client_mismatch', 'client_id_not_set'):
            raise UserError(_(
                "The PCT subscription cannot be used with this Taxilla "
                "Client ID (company %s).\n%s\n"
                "Only the Client ID assigned to the subscription by Perfonec "
                "can use it."
            ) % (self.company.name, data.get('message') or ''))
        if not data.get('success'):
            raise UserError(_(
                "The PCT Subscription Key of company %s was rejected.\n%s\n"
                "Copy the key again from Perfonec: an extra space or a "
                "missing character is enough to make it invalid."
            ) % (self.company.name,
                 data.get('message') or _('Invalid subscription key.')))
        if not data.get('active', True):
            raise UserError(_(
                "The PCT subscription of '%s' is disabled.\n%s\n"
                "Contact Perfonec to re-enable it; no document can be sent "
                "to Taxilla or received from it until then."
            ) % (data.get('client_name') or self.company.name,
                 data.get('message') or ''))
        return data

    def check_notification(self):
        """Same as :meth:`check`, but returns a notification for a button."""
        try:
            data = self.check()
        except UserError as exc:
            return {
                'type': 'ir.actions.client',
                'tag': 'display_notification',
                'params': {
                    'type': 'danger',
                    'title': _('Subscription Check Failed'),
                    'message': str(exc),
                    'sticky': True,
                },
            }
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'type': 'success',
                'title': _('Subscription Valid'),
                'message': _(
                    "%(client)s - incoming: %(incoming)s, outgoing: %(outgoing)s",
                    client=data.get('client_name') or '',
                    incoming=self._direction_text(data, DIRECTION_INCOMING),
                    outgoing=self._direction_text(data, DIRECTION_OUTGOING)),
                'sticky': False,
            },
        }

    @staticmethod
    def _direction_text(data, direction):
        info = data.get(direction) or {}
        if info.get('unlimited'):
            return _('%s used / unlimited') % (info.get('used') or 0)
        return _('%s of %s left') % (info.get('remaining') or 0,
                                     info.get('limit') or 0)

    # ------------------------------------------------------------------
    # Consumption
    # ------------------------------------------------------------------
    def consume(self, direction, count=1, reference=None):
        """Reserve ``count`` credits and raise a UserError when refused."""
        if direction not in (DIRECTION_INCOMING, DIRECTION_OUTGOING):
            raise ValueError('Unknown document direction: %s' % direction)
        data = self._call('consume', {
            'direction': direction,
            'count': count,
            'reference': reference or '',
        })
        self._apply(data)
        label = DIRECTION_LABELS[direction]
        client_name = data.get('client_name') or self.company.name

        if not data.get('success'):
            raise UserError(_(
                "The PCT subscription server refused the request.\n%s"
            ) % (data.get('message') or _('Invalid subscription key.')))
        if not data.get('active', True):
            raise UserError(_(
                "The PCT subscription of '%s' is disabled, so this %s "
                "cannot be processed.\nContact Perfonec to re-enable the "
                "subscription.") % (client_name, label.lower()))
        if not data.get('allowed', True):
            info = data.get(direction) or {}
            if info.get('unlimited'):
                detail = _('%(used)s document(s) already used.',
                           used=info.get('used') or 0)
            else:
                detail = _('%(used)s of %(limit)s documents used.',
                           used=info.get('used') or 0,
                           limit=info.get('limit') or 0)
            raise UserError(_(
                "The %(label)s limit of the PCT subscription for "
                "'%(client)s' is reached.\n%(detail)s\n"
                "Contact Perfonec to increase the %(label)s limit, then try "
                "again. No document was sent or created."
            ) % {'label': label, 'client': client_name, 'detail': detail})
        return data

    def release(self, direction, count=1, reference=None):
        """Give back a credit reserved for an operation that did not succeed.

        Best effort: the caller is already handling a failure, so a release
        that cannot reach the server is logged and ignored instead of hiding
        the original error. The document stays charged until the next usage
        check.
        """
        if direction not in (DIRECTION_INCOMING, DIRECTION_OUTGOING):
            raise ValueError('Unknown document direction: %s' % direction)
        try:
            data = self._call('release', {
                'direction': direction,
                'count': count,
                'reference': reference or '',
            })
            self._apply(data)
            return data
        except Exception:
            _logger.warning(
                'PCT subscription: could not release one %s credit for %s',
                direction, self.company.name, exc_info=True)
            return {}
