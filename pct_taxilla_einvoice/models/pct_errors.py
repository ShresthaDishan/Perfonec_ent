# -*- coding: utf-8 -*-
"""Turn raw Taxilla / HTTP failures into actionable user messages.

The Access Point returns a mix of OAuth errors, HTTP status texts, UBL schema
errors (``cvc-...``), PINT business-rule codes (``IBR-...``) and free text.
The raw payload is always kept for support (``error_details``); this module
adds a short, translatable summary that says *what to do*.
"""
import re

# (compiled pattern, user-facing hint). The first match wins.
_HINTS = (
    (r'invalid_grant|invalid_client|unauthorized|401',
     "Taxilla rejected the credentials. Check the Client ID / Client Secret "
     "and that the company is configured for the selected environment."),
    (r'access_denied|403|forbidden',
     "Taxilla refused access to this document. Verify that the sender Peppol "
     "ID is registered for the company account."),
    (r'timed?\s*out|timeout|connection|network|unreachable',
     "The Taxilla Access Point could not be reached. Check the network and "
     "retry; the document keeps its Instance Identifier."),
    (r'already\s+exists|duplicate|duplicated|IBR-SR-',
     "Taxilla reports this document as a duplicate. Do not resend it: check "
     "the earlier transmission, or correct the invoice number / instance "
     "identifier."),
    (r'cvc-|schema|not valid|xmllint|unexpected element',
     "The XML was rejected by schema validation. A field value is malformed "
     "(often a code list or a date). Review the highlighted field in the "
     "submitted XML."),
    (r'IBR-(\d+)(?:-AE)?',
     "Taxilla rejected a UAE PINT business rule (IBR-\\1). Fix the field "
     "named in the message and submit again."),
    (r'trn|tax registration',
     "The tax registration number was rejected. A UAE TRN is 15 digits and "
     "starts with 1; a TIN is 10 digits."),
    (r'peppol|participant|endpoint',
     "The Peppol participant identifier was rejected. Use the "
     "iso6523-actorid-upis form, e.g. 0235:1234567890."),
    (r'currency|exchange rate',
     "A currency or exchange-rate value was rejected. Check the document "
     "currency, the VAT accounting currency and the exchange rate."),
)

_COMPILED = tuple((re.compile(pattern, re.I), hint) for pattern, hint in _HINTS)


def normalise_error(text, limit=400):
    """Return a user-facing summary for a raw Taxilla/HTTP error.

    ``text`` may be None, a string, a list of strings or an exception. The
    original content is always appended (truncated) so support keeps the
    technical detail.
    """
    if text is None:
        return ''
    if isinstance(text, (list, tuple)):
        text = '; '.join(str(item) for item in text if item)
    text = str(text).strip()
    if not text:
        return ''
    if len(text) > 2000:
        text = text[:2000]
    for pattern, hint in _COMPILED:
        match = pattern.search(text)
        if match:
            try:
                hint = hint.replace('\\1', match.group(1) or '')
            except IndexError:
                pass
            return '%s Technical detail: %s' % (hint, text[:limit])
    first = text.splitlines()[0].strip()
    return ('Taxilla rejected the document: %s. Correct the document or the '
            'configuration and retry.' % first[:limit])
