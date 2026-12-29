# -*- coding: utf-8 -*-
from odoo import _, models
from odoo.exceptions import UserError

try:
    from odoo.addons.base.models.ir_model import MODULE_UNINSTALL_FLAG
except ImportError:  # pragma: no cover
    MODULE_UNINSTALL_FLAG = '_force_unlink'


class PctNoDeleteMixin(models.AbstractModel):
    """Records of the Taxilla models can never be deleted or duplicated.

    This covers the transmission log (outbound / inbound XML and JSON
    payloads), the received inbound documents, the instance identifier
    history, the conversion rates and the configuration. Nobody can delete
    them - not even the Administrator role or the superuser. The access
    rights (``perm_unlink = 0`` in ir.model.access.csv) hide the Delete
    action in the UI; this override is the second line of defence that also
    stops code, imports and RPC calls running with elevated rights.

    Invoices / vendor bills (``account.move``) are NOT affected: they keep
    Odoo's standard delete rules, and deleting one leaves its Taxilla
    records in place.

    The only exception is the module uninstall, which must be able to clean
    its own data.
    """
    _name = 'pct.no.delete.mixin'
    _description = 'Taxilla records cannot be deleted'

    def copy(self, default=None):
        raise UserError(_(
            'Taxilla e-Invoicing records cannot be duplicated.'))

    def unlink(self):
        if not self.env.context.get(MODULE_UNINSTALL_FLAG):
            raise UserError(_(
                'Taxilla e-Invoicing records cannot be deleted. They are the '
                'permanent audit trail of every document exchanged with '
                'Taxilla.'))
        return super().unlink()
