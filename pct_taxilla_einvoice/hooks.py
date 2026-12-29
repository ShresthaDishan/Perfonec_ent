# -*- coding: utf-8 -*-


def post_init_hook(env):
    """Seed the data the connector needs on existing companies.

    * A conversion rate row for every common currency. The rates are left
      undefined (0): they only start converting documents once the company
      enables Cross-Currency Conversion and a rate is entered.
    * The UAE 'Out of Scope' sales tax for every UAE company that lacks it.
    """
    env['taxilla.currency.rate'].sudo()._seed_common_currencies()
    env['account.tax']._taxilla_seed_out_of_scope_tax()
