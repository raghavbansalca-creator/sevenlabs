"""
v1 — Redirect unauthenticated visitors of /my-tasks to /login.

The /my-tasks Web Page is published=1 (publicly addressable URL). When a
Guest hits it, the page renders the dashboard shell but the JS immediately
calls frappe.client.get_list / get_value, which are not whitelisted for
Guest — Frappe shows an ugly "Method Not Allowed: Function ... is not
whitelisted" modal instead of a clean login prompt.

This patch adds a one-line guard at the top of frappe.ready: if the user
is Guest, redirect to /login?redirect-to=/my-tasks so they land back on
the dashboard after signing in.

Idempotent.
"""

import frappe


PAGE = "my-tasks"
SENTINEL = "mtd_guest_redirect_v1"

OLD = (
    'frappe.ready(function () {\n'
    '        injectStyles();'
)
NEW = (
    'frappe.ready(function () {\n'
    '        /* ' + SENTINEL + ' — bounce Guest to /login so the page does not\n'
    '           try get_list and show a "not whitelisted" modal. */\n'
    '        if (frappe.session.user === "Guest") {\n'
    '            window.location.href = "/login?redirect-to=" + encodeURIComponent("/my-tasks");\n'
    '            return;\n'
    '        }\n'
    '        injectStyles();'
)


def run():
    doc = frappe.get_doc("Web Page", PAGE)
    js = doc.javascript or ""
    if SENTINEL in js:
        print("Already patched — skipping.")
        return
    if OLD not in js:
        frappe.throw("Anchor 'frappe.ready(function () { injectStyles();' not found")
    before_len = len(js)
    js = js.replace(OLD, NEW, 1)
    doc.javascript = js
    doc.save(ignore_permissions=True)
    frappe.db.commit()
    print(f"Patched {PAGE}: {before_len} -> {len(js)} chars (guest redirect added)")
