# -*- coding: utf-8 -*-
"""Public UAE PINT code lists and small helpers used by the Odoo fields.

Only the selection lists shown in the UI and trivial code checks live here.
The XML builder and parser are on the Perfonec backend service.
"""
import re

NOT_AVAILABLE = 'not_available'
PROCESSING = 'processing'
SUCCESS = 'success'
FAILED = 'failed'

CORNER_STATUS_SELECTION = [
    (NOT_AVAILABLE, 'Not Available'),
    (PROCESSING, 'Processing'),
    (SUCCESS, 'Success'),
    (FAILED, 'Failed'),
]

TRANSACTION_TYPE_STANDARD = '00000000'

TRANSACTION_TYPES = [
    (TRANSACTION_TYPE_STANDARD, '00000000 - Standard Tax Invoice'),
    ('10000000', '10000000 - Free Trade Zone'),
    ('01000000', '01000000 - Deemed Supply'),
    ('00100000', '00100000 - Profit Margin Scheme'),
    ('00010000', '00010000 - Summary Invoice'),
    ('00001000', '00001000 - Continuous Supply'),
    ('00000100', '00000100 - Disclosed Agent Billing'),
    ('00000010', '00000010 - Supply through e-commerce'),
    ('00000001', '00000001 - Exports'),
]

GOODS_SERVICES_TYPES = [
    ('DL8.48.8.2', 'DL8.48.8.2 - Electronic Devices'),
    ('DL8.48.8.1', 'DL8.48.8.1 - Gold and Diamonds'),
    ('DL8.48.3.1', 'DL8.48.3.1 - Crude or refined oil'),
    ('DL8.48.3.2', 'DL8.48.3.2 - Unprocessed or processed natural gas'),
    ('DL8.48.3.3', 'DL8.48.3.3 - Pure hydrocarbons'),
]

TAX_EXEMPTION_REASONS = [
    ('DL8.46.1', 'DL8.46.1 - Cetrain financial services'),
    ('DL8.46.2', 'DL8.46.2 - Supply of residential units (lease or sale)'),
    ('DL8.46.3', 'DL8.46.3 - Bare land'),
    ('DL8.46.4', 'DL8.46.4 - Local passenger transport'),
]

CREDIT_NOTE_REASONS = [
    ('DL8.61.1.A', 'DL8.61.1.A - Supply was cancelled'),
    ('DL8.61.1.B', 'DL8.61.1.B - Tax treatment of the supply changed'),
    ('DL8.61.1.C', 'DL8.61.1.C - Consideration was altered (e.g. bad debt relief)'),
    ('DL8.61.1.D', 'DL8.61.1.D - Goods/services returned to the registrant'),
    ('DL8.61.1.E', 'DL8.61.1.E - Tax charged / tax treatment applied in error'),
    ('VD', 'VD - Volume discount'),
]

TRANSACTION_TYPE_FLAGS = {
    'free_trade_zone': 0,
    'deemed_supply': 1,
    'margin_scheme': 2,
    'summary_invoice': 3,
    'continuous_supply': 4,
    'disclosed_agent_billing': 5,
    'ecommerce': 6,
    'exports': 7,
}

PAYMENT_MEANS_CODES = {
    '1': 'Instrument not defined',
    '10': 'Cash',
    '20': 'Cheque',
    '30': 'Credit transfer',
    '42': 'Payment to bank account',
    '48': 'Bank card',
    '49': 'Direct debit',
    '54': 'Credit card',
    '55': 'Debit card',
    '58': 'SEPA credit transfer',
    '59': 'SEPA direct debit',
    '60': 'Promissory note',
    '70': 'Credit note',
    '97': 'Clearing between partners',
}


def valid_code(code_list, code):
    code = (code or '').strip()
    return code if code in dict(code_list) else False


def transaction_type_flag(code, name):
    position = TRANSACTION_TYPE_FLAGS.get(name)
    code = code or TRANSACTION_TYPE_STANDARD
    if position is None or len(code) != 8:
        return '0'
    return code[position]


def is_valid_payment_means(code):
    return bool(code) and bool(
        re.fullmatch(r'[0-9]{1,2}', str(code).strip())) \
        and str(code).strip() != '00'


def payment_means_label(code):
    code = str(code or '').strip()
    return PAYMENT_MEANS_CODES.get(code, code or 'not set')


def clean_hs_code(value):
    """Normalise an item classification (HS) code: keep alphanumerics only."""
    return ''.join(ch for ch in (value or '') if ch.isalnum())
