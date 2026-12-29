/** @odoo-module **/

import { registry } from "@web/core/registry";

// Open the Configuration screen first, then the contact popup on top of it,
// so closing the popup leaves the user on Configuration.
async function openConfigWithContact(env, action) {
    await env.services.action.doAction(action.params.config_action, {
        clearBreadcrumbs: true,
    });
    await env.services.action.doAction(action.params.wizard_action);
}

registry
    .category("actions")
    .add("pct_taxilla_einvoice_ent.open_config", openConfigWithContact);
