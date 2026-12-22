"""Registry of all API endpoints from the Donor Management API.

Used by test_api_coverage.py to verify every endpoint is referenced
in at least one skill file.
"""

DONOR_ENDPOINTS = {
    # Contacts
    "GET /api/v1/contacts": {"description": "List/search contacts", "domain": "donor"},
    "GET /api/v1/contacts/{id}": {"description": "Get contact detail", "domain": "donor"},
    "GET /api/v1/contacts/{id}/summary": {"description": "Get contact summary (giving, activity, pledges)", "domain": "donor"},
    "GET /api/v1/contacts/summaries": {"description": "One giving-and-activity row per contact, filtered and sorted", "domain": "donor"},
    "POST /api/v1/contacts": {"description": "Create contact", "domain": "donor"},
    # The update verb is PATCH on every resource (sr-assistant#19); the deprecated PUT aliases
    # are in EXCLUDED_ENDPOINTS.
    "PATCH /api/v1/contacts/{id}": {"description": "Update contact (omitted keys untouched)", "domain": "donor"},
    "DELETE /api/v1/contacts/{id}": {"description": "Delete contact", "domain": "donor"},
    "GET /api/v1/contacts/{id}/merge-preview": {"description": "What merging a duplicate into this contact would move (?merge_id=)", "domain": "donor"},
    "POST /api/v1/contacts/{id}/merge": {"description": "Merge a duplicate into this contact and delete it", "domain": "donor"},
    # Contact sub-resources — brianroberg/sr-assistant#46 (merged as b9d1f13, live 2026-09-24).
    "GET /api/v1/contacts/{contact_id}/addresses": {"description": "List a contact's addresses", "domain": "donor"},
    "POST /api/v1/contacts/{contact_id}/addresses": {"description": "Add an address (201)", "domain": "donor"},
    "PATCH /api/v1/contacts/{contact_id}/addresses/{address_id}": {"description": "Partially update an address", "domain": "donor"},
    "DELETE /api/v1/contacts/{contact_id}/addresses/{address_id}": {"description": "Delete an address (204)", "domain": "donor"},
    "GET /api/v1/contacts/{contact_id}/emails": {"description": "List a contact's email addresses", "domain": "donor"},
    "POST /api/v1/contacts/{contact_id}/emails": {"description": "Add an email address (201)", "domain": "donor"},
    "PATCH /api/v1/contacts/{contact_id}/emails/{email_id}": {"description": "Partially update an email address", "domain": "donor"},
    "DELETE /api/v1/contacts/{contact_id}/emails/{email_id}": {"description": "Delete an email address (204)", "domain": "donor"},
    "GET /api/v1/contacts/{contact_id}/phones": {"description": "List a contact's phone numbers", "domain": "donor"},
    "POST /api/v1/contacts/{contact_id}/phones": {"description": "Add a phone number (201)", "domain": "donor"},
    "PATCH /api/v1/contacts/{contact_id}/phones/{phone_id}": {"description": "Partially update a phone number", "domain": "donor"},
    "DELETE /api/v1/contacts/{contact_id}/phones/{phone_id}": {"description": "Delete a phone number (204)", "domain": "donor"},
    # Gifts
    "GET /api/v1/gifts": {"description": "List gifts", "domain": "donor"},
    "GET /api/v1/gifts/{id}": {"description": "Get gift detail", "domain": "donor"},
    "POST /api/v1/gifts": {"description": "Create gift", "domain": "donor"},
    "PATCH /api/v1/gifts/{id}": {"description": "Update gift (omitted keys untouched)", "domain": "donor"},
    "PATCH /api/v1/gifts/{id}/campaign": {"description": "Link a gift to a campaign, or unlink it with null", "domain": "donor"},
    "DELETE /api/v1/gifts/{id}": {"description": "Delete gift", "domain": "donor"},
    "GET /api/v1/giving/totals": {"description": "Gift totals by month, year or contact over a window", "domain": "donor"},
    # History
    "GET /api/v1/history": {"description": "List interaction history", "domain": "donor"},
    "GET /api/v1/history/{id}": {"description": "Get history entry", "domain": "donor"},
    "POST /api/v1/history": {"description": "Create history entry", "domain": "donor"},
    "PATCH /api/v1/history/{id}": {"description": "Update history entry (omitted keys untouched)", "domain": "donor"},
    "DELETE /api/v1/history/{id}": {"description": "Delete history entry", "domain": "donor"},
    "GET /api/v1/history/types": {"description": "List history types", "domain": "donor"},
    "GET /api/v1/history/results": {"description": "List history results", "domain": "donor"},
    # Tasks
    "GET /api/v1/tasks": {"description": "List donor tasks", "domain": "donor"},
    "GET /api/v1/tasks/{id}": {"description": "Get donor task", "domain": "donor"},
    "POST /api/v1/tasks": {"description": "Create donor task", "domain": "donor"},
    "PATCH /api/v1/tasks/{id}": {"description": "Update donor task (omitted keys untouched)", "domain": "donor"},
    "DELETE /api/v1/tasks/{id}": {"description": "Delete donor task", "domain": "donor"},
    "GET /api/v1/tasks/types": {"description": "List task types", "domain": "donor"},
    "POST /api/v1/tasks/{id}/complete": {"description": "Complete donor task", "domain": "donor"},
    # Pledges
    "GET /api/v1/pledges": {"description": "List pledges", "domain": "donor"},
    "GET /api/v1/pledges/{id}": {"description": "Get pledge detail", "domain": "donor"},
    "POST /api/v1/pledges": {"description": "Create pledge", "domain": "donor"},
    "PATCH /api/v1/pledges/{id}": {"description": "Update pledge (omitted keys untouched)", "domain": "donor"},
    "DELETE /api/v1/pledges/{id}": {"description": "Delete pledge", "domain": "donor"},
    "GET /api/v1/pledges/frequencies": {"description": "List pledge frequencies", "domain": "donor"},
    "POST /api/v1/pledges/{id}/deactivate": {"description": "Deactivate pledge", "domain": "donor"},
    "GET /api/v1/pledges/summary": {"description": "Pledge totals in force, by frequency and state", "domain": "donor"},
    "GET /api/v1/pledges/fulfillment": {"description": "Pledge Fulfillment Report, grouped by lateness", "domain": "donor"},
    # Pledge history — sr-assistant#142. DELETE is in EXCLUDED_ENDPOINTS.
    "GET /api/v1/pledge-history": {"description": "List a contact's pledge periods (?contact_id= required)", "domain": "donor"},
    "PATCH /api/v1/pledge-history/{id}": {"description": "Correct a pledge period", "domain": "donor"},
    # Campaigns — brianroberg/sr-assistant#42 (merged 2026-09-17). TntConnect's appeal:
    # a label gifts, pledges, history entries and tasks can carry.
    "GET /api/v1/campaigns": {"description": "List campaigns (?is_active=true|false)", "domain": "donor"},
    "GET /api/v1/campaigns/{id}": {"description": "Get campaign detail", "domain": "donor"},
    "GET /api/v1/campaigns/{id}/summary": {"description": "Campaign totals: asks, commitments, gifts", "domain": "donor"},
    "POST /api/v1/campaigns": {"description": "Create campaign (201)", "domain": "donor"},
    "PATCH /api/v1/campaigns/{id}": {"description": "Update campaign (omitted keys untouched)", "domain": "donor"},
    "DELETE /api/v1/campaigns/{id}": {"description": "Delete campaign (204; 409 if anything references it)", "domain": "donor"},
    "GET /api/v1/campaigns/{id}/targets": {"description": "List a campaign's target contacts", "domain": "donor"},
    "POST /api/v1/campaigns/{id}/targets": {"description": "Add target contacts (answers with the whole list)", "domain": "donor"},
    "DELETE /api/v1/campaigns/{id}/targets/{contact_id}": {"description": "Remove a target contact (204)", "domain": "donor"},
    # Groups
    "GET /api/v1/groups": {"description": "List groups", "domain": "donor"},
    "GET /api/v1/groups/{id}": {"description": "Get group with members", "domain": "donor"},
    "POST /api/v1/groups": {"description": "Create group", "domain": "donor"},
    "PATCH /api/v1/groups/{id}": {"description": "Update group (omitted keys untouched)", "domain": "donor"},
    "DELETE /api/v1/groups/{id}": {"description": "Delete group", "domain": "donor"},
    "POST /api/v1/groups/{id}/contacts": {"description": "Add contacts to group", "domain": "donor"},
    "DELETE /api/v1/groups/{id}/contacts": {"description": "Remove contacts from group", "domain": "donor"},
    # Sync
    "POST /api/v1/sync/trigger": {"description": "Trigger DonorHub sync", "domain": "donor"},
    "GET /api/v1/sync/status": {"description": "Get sync status", "domain": "donor"},
    "GET /api/v1/sync/pending": {"description": "List pending sync items", "domain": "donor"},
    "POST /api/v1/sync/pending/{id}/resolve": {"description": "Resolve pending sync item", "domain": "donor"},
    "POST /api/v1/sync/trigger-addresses": {"description": "Pull contact addresses from DonorHub", "domain": "donor"},
    # Export
    "POST /api/v1/export/mailing-list": {"description": "Export mailing list CSV", "domain": "donor"},
}

# Endpoints intentionally NOT covered by skills, each with the reason it is excluded.
#
# Keys are written exactly as the live OpenAPI spec writes them (including its own
# placeholder names, e.g. `{contact_id}`); test_openapi_sync.py normalizes placeholder
# names before comparing, so `{contact_id}` here and `{id}` in DONOR_ENDPOINTS match.
# A reason is required: an exclusion with no stated reason is indistinguishable from an
# oversight a year later.
EXCLUDED_ENDPOINTS = {
    # OAuth flow — browser-based, not suitable for CLI skill
    "GET /api/v1/sync/oauth/authorize": "OAuth flow — browser-based, not usable from a CLI skill",
    "GET /api/v1/sync/oauth/callback": "OAuth flow — browser-based, not usable from a CLI skill",
    # Infrastructure — no skill will ever call these
    "GET /": "Infrastructure — service root/index page, nothing for a skill to call",
    "GET /health": "Infrastructure — liveness probe, nothing for a skill to call",
    # Browser session auth — skills authenticate with the X-API-Key header instead
    "GET /login": "Browser session auth — skills use the X-API-Key header, not a login form",
    "POST /login": "Browser session auth — skills use the X-API-Key header, not a login form",
    "GET /logout": "Browser session auth — skills use the X-API-Key header, not a login form",
    # Unversioned aliases — legacy/convenience duplicates of the /api/v1 routes.
    # Skills always use the /api/v1 form, which is the one the registry above covers.
    "GET /contacts": "Unversioned alias of GET /api/v1/contacts",
    "GET /contacts/{contact_id}": "Unversioned alias of GET /api/v1/contacts/{id}",
    "GET /groups": "Unversioned alias of GET /api/v1/groups",
    "GET /groups/{group_id}": "Unversioned alias of GET /api/v1/groups/{id}",
    "GET /sync/pending": "Unversioned alias of GET /api/v1/sync/pending",
    "GET /sync/status": "Unversioned alias of GET /api/v1/sync/status",
    "POST /sync/trigger": "Unversioned alias of POST /api/v1/sync/trigger",
    "POST /sync/pending/{item_id}/resolve": "Unversioned alias of POST /api/v1/sync/pending/{id}/resolve",
    # Web pages — sr-assistant's `web_*` routers, mounted with `require_login` (main.py at
    # ca0b7c1): HTML pages and their form posts, which take a browser session and refuse the
    # API key. Each reason names the API route that answers the same question, where there is one.
    "GET /contacts/{contact_id}/gifts": "Web page behind the login — skills use GET /api/v1/gifts?contact_id= and /contacts/{id}/summary",
    "GET /contacts/{contact_id}/history": "Web page behind the login — skills use GET /api/v1/history?contact_id=",
    "GET /contacts/{contact_id}/pledges": "Web page behind the login — skills use GET /api/v1/pledges?contact_id= and /pledge-history",
    "GET /contacts/{contact_id}/tasks": "Web page behind the login — skills use GET /api/v1/tasks?contact_id=",
    "GET /pledges/fulfillment": "Web page behind the login — skills use GET /api/v1/pledges/fulfillment",
    "GET /campaigns": "Web page behind the login — skills use GET /api/v1/campaigns",
    "GET /campaigns/{campaign_id}": "Web page behind the login — skills use GET /api/v1/campaigns/{id} and its /summary and /targets",
    "POST /campaigns/{campaign_id}/tag": "Web form behind the login — skills PATCH campaign_id on the entry itself",
    "POST /campaigns/{campaign_id}/gifts/{gift_id}/link": "Web form behind the login — skills use PATCH /api/v1/gifts/{id}/campaign",
    "POST /campaigns/{campaign_id}/prospects": "Web form behind the login — skills use POST /api/v1/campaigns/{id}/targets",
    "POST /campaigns/{campaign_id}/workbook": "Web form behind the login — updates the budget workbook; no API route does this",
    "GET /sync/pending/{item_id}/merge-preview": "Web page behind the login — skills use GET /api/v1/contacts/{id}/merge-preview",
    "GET /mailing-list": "Web page behind the login — the page for the human-only POST /api/v1/export/mailing-list",
    "GET /mailing-list/download": "Web page behind the login — the human-only mailing-list export as a browser download",
    # Left to Brian — an API route the agent key can call today, on purpose not documented.
    "DELETE /api/v1/pledge-history/{period_id}": "Cannot be undone: no route creates a period. sr-assistant#170 asks Brian to make it human-only; donor-sync says to hand it to him",
    # Deprecated aliases — the same handler as the PATCH route, kept upstream for old callers
    # (sr-assistant#19). Skills document PATCH. When upstream retires the alias, the sync
    # test's stale-exclusion check fails and this entry goes.
    # Each is marked deprecated in the live openapi.json (read 2026-12-22).
    "PUT /api/v1/campaigns/{campaign_id}": "Deprecated alias of PATCH /api/v1/campaigns/{id} (sr-assistant#19)",
    "PUT /api/v1/contacts/{contact_id}": "Deprecated alias of PATCH /api/v1/contacts/{id} (sr-assistant#19)",
    "PUT /api/v1/gifts/{gift_id}": "Deprecated alias of PATCH /api/v1/gifts/{id} (sr-assistant#19)",
    "PUT /api/v1/groups/{group_id}": "Deprecated alias of PATCH /api/v1/groups/{id} (sr-assistant#19)",
    "PUT /api/v1/history/{history_id}": "Deprecated alias of PATCH /api/v1/history/{id} (sr-assistant#19)",
    "PUT /api/v1/pledges/{pledge_id}": "Deprecated alias of PATCH /api/v1/pledges/{id} (sr-assistant#19)",
    "PUT /api/v1/tasks/{task_id}": "Deprecated alias of PATCH /api/v1/tasks/{id} (sr-assistant#19)",
}
