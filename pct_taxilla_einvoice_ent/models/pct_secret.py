# -*- coding: utf-8 -*-
"""Transparent encryption for credentials stored on ``res.company``.

Odoo stores ``Char`` fields as plain text in PostgreSQL. The Taxilla client
secret and the inbound webhook token are credentials, so they are written
through :class:`PctEncryptedChar`: the database value is a Fernet token
(``pctenc:1:...``) while the ORM - and therefore the settings screen, the HTTP
client and the webhook - always sees the clear value.

The key lives in ``ir.config_parameter`` (``pct_taxilla.secret_key``) and is
generated on first use. Values written before this change (plain text) are
read as-is and re-encrypted the next time they are saved, so existing
databases keep working without a migration.

If the ``cryptography`` package is unavailable the field degrades to plain
storage and logs a warning instead of breaking the module.
"""
import logging

from odoo import fields

try:  # pragma: no cover - depends on the server installation
    from cryptography.fernet import Fernet, InvalidToken
except ImportError:  # pragma: no cover
    Fernet = None
    InvalidToken = Exception

_logger = logging.getLogger(__name__)

PREFIX = 'pctenc:1:'
KEY_PARAM = 'pct_taxilla.secret_key'


def _fernet(env):
    """Return a Fernet instance for ``env`` (or None when unavailable)."""
    if Fernet is None:
        return None
    try:
        params = env['ir.config_parameter'].sudo()
        key = params.get_param(KEY_PARAM)
        if not key:
            key = Fernet.generate_key().decode()
            params.set_param(KEY_PARAM, key)
        return Fernet(key.encode() if isinstance(key, str) else key)
    except Exception:  # database not ready / restricted environment
        _logger.warning('Taxilla: cannot initialise the credential cipher')
        return None


def encrypt(env, value):
    """Encrypt ``value`` once. Already-encrypted values are returned as-is."""
    if not value or not isinstance(value, str):
        return value
    if value.startswith(PREFIX):
        return value
    cipher = _fernet(env)
    if not cipher:
        return value
    try:
        return PREFIX + cipher.encrypt(value.encode()).decode()
    except Exception:
        _logger.warning('Taxilla: credential encryption failed')
        return value


def decrypt(env, value):
    """Decrypt a stored value; plain text (legacy) is returned unchanged."""
    if not value or not isinstance(value, str) or not value.startswith(PREFIX):
        return value
    cipher = _fernet(env)
    if not cipher:
        return ''
    try:
        return cipher.decrypt(value[len(PREFIX):].encode()).decode()
    except Exception:
        _logger.warning('Taxilla: cannot decrypt a stored credential')
        return ''


class PctEncryptedChar(fields.Char):
    """``Char`` field stored encrypted, read transparently."""

    def convert_to_column(self, value, record, *args, **kwargs):
        value = super().convert_to_column(value, record, *args, **kwargs)
        if value and isinstance(value, str):
            return encrypt(record.env, value)
        return value

    def convert_to_cache(self, value, record, *args, **kwargs):
        value = super().convert_to_cache(value, record, *args, **kwargs)
        if value and isinstance(value, str) and value.startswith(PREFIX):
            return decrypt(record.env, value)
        return value

    def convert_to_record(self, value, record):
        # Stored values are read straight from SQL into the cache, so the
        # decryption has to happen when the field is turned into a record
        # value (and therefore also for read()/the web client).
        value = super().convert_to_record(value, record)
        if isinstance(value, str) and value.startswith(PREFIX):
            return decrypt(record.env, value)
        return value
