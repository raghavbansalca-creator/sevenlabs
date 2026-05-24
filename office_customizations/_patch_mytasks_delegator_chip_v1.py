"""
v1 — Add a "delegated by X" chip on /my-tasks → My Tasks tab rows.

The Delegated tab already shows "☞ <assignee>" (mtd-assignee-tag). This patch
mirrors that on the My Tasks tab: when the task's owner is someone other than
the logged-in user, render "☜ <owner>" with a distinguishing amber tag
(mtd-delegator-tag) so assignees can see at a glance who delegated each task
to them.

Both the desktop (table) and mobile (card) row builders are patched.

Idempotent. Safe to re-run.
"""

import frappe


PAGE = "my-tasks"
SENTINEL = "/* mtd_delegator_chip_v1 */"

# CSS class — placed after the existing .mtd-assignee-tag rule.
CSS_OLD = (
    '".mtd-assignee-tag { display:inline-block; font-size:11px; '
    'color:" + COLORS.status.Open + "; background:#EBF8FF; '
    'padding:1px 8px; border-radius:10px; font-weight:500; }",'
)
CSS_NEW = (
    '".mtd-assignee-tag { display:inline-block; font-size:11px; '
    'color:" + COLORS.status.Open + "; background:#EBF8FF; '
    'padding:1px 8px; border-radius:10px; font-weight:500; }",'
    '\n            /* mtd_delegator_chip_v1 — chip shown on My Tasks tab when'
    ' the task came from someone else */\n            '
    '".mtd-delegator-tag { display:inline-block; font-size:11px; '
    'color:#9A6700; background:#FFF4E5; padding:1px 8px; border-radius:10px; '
    'font-weight:500; }",'
)

# Desktop row builder. Note the LEADING SPACE inside the single-quoted string.
DESKTOP_OLD = (
    'if (filters.view === "delegated" && t._assign) {\n'
    '                try {\n'
    '                    var assignees = JSON.parse(t._assign);\n'
    '                    if (assignees.length > 0) {\n'
    '                        var assignee = assignees[0].split("@")[0].replace(/\\./g, " ");\n'
    '                        h += \' <span class="mtd-assignee-tag">&#9758; \' + esc(assignee) + \'</span>\';\n'
    '                    }\n'
    '                } catch(e) {}\n'
    '            }'
)
DESKTOP_NEW = (
    DESKTOP_OLD
    + '\n            if (filters.view === "my_tasks" && t.owner && t.owner !== frappe.session.user) {\n'
      '                var ownerName = t.owner.split("@")[0].replace(/\\./g, " ");\n'
      '                h += \' <span class="mtd-delegator-tag" title="Delegated by \' + esc(t.owner) + \'">&#9756; \' + esc(ownerName) + \'</span>\';\n'
      '            }'
)

# Mobile card builder — same conditional, but the inner span string has NO leading space.
MOBILE_OLD = (
    'if (filters.view === "delegated" && t._assign) {\n'
    '                try {\n'
    '                    var assignees = JSON.parse(t._assign);\n'
    '                    if (assignees.length > 0) {\n'
    '                        var assignee = assignees[0].split("@")[0].replace(/\\./g, " ");\n'
    '                        h += \'<span class="mtd-assignee-tag">&#9758; \' + esc(assignee) + \'</span>\';\n'
    '                    }\n'
    '                } catch(e) {}\n'
    '            }'
)
MOBILE_NEW = (
    MOBILE_OLD
    + '\n            if (filters.view === "my_tasks" && t.owner && t.owner !== frappe.session.user) {\n'
      '                var ownerName = t.owner.split("@")[0].replace(/\\./g, " ");\n'
      '                h += \'<span class="mtd-delegator-tag" title="Delegated by \' + esc(t.owner) + \'">&#9756; \' + esc(ownerName) + \'</span>\';\n'
      '            }'
)


def run():
    doc = frappe.get_doc("Web Page", PAGE)
    js = doc.javascript or ""
    if SENTINEL in js:
        print("Already patched (sentinel found) — skipping.")
        return

    before_len = len(js)
    applied = []

    # CSS injection
    if CSS_NEW not in js and CSS_OLD in js:
        js = js.replace(CSS_OLD, CSS_NEW, 1)
        applied.append("CSS: added .mtd-delegator-tag")
    elif CSS_NEW in js:
        applied.append("CSS: already present")
    else:
        frappe.throw("CSS anchor for .mtd-assignee-tag not found — JS may have changed shape")

    # Desktop block
    if DESKTOP_OLD in js:
        js = js.replace(DESKTOP_OLD, DESKTOP_NEW, 1)
        applied.append("Desktop row: added delegator chip render")
    else:
        applied.append("Desktop row: anchor missing or already patched — check manually")

    # Mobile block
    if MOBILE_OLD in js:
        js = js.replace(MOBILE_OLD, MOBILE_NEW, 1)
        applied.append("Mobile card: added delegator chip render")
    else:
        applied.append("Mobile card: anchor missing or already patched — check manually")

    # Sentinel — place it near the top of the JS so subsequent runs detect it
    if SENTINEL not in js:
        js = js.replace(
            "/* Assignee tag for delegated view */",
            SENTINEL + "\n            /* Assignee tag for delegated view */",
            1,
        )

    if js == doc.javascript:
        print("No changes (already applied).")
        return

    doc.javascript = js
    doc.save(ignore_permissions=True)
    frappe.db.commit()
    print("Patched {} JS: {} -> {} chars".format(PAGE, before_len, len(js)))
    for a in applied:
        print("  +", a)
