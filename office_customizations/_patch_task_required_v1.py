"""
Server-side enforcement: every Task must have at least one assignee.

NOTE (2026-05-24, Raghav): The original v1 also created a Property Setter
`Task.exp_end_date.reqd = 1`. That setter was REMOVED because it blocked
inline status-pill saves on legacy tasks that don't have an end date —
the assignee couldn't change Open → Working without first filling the end
date. The "+ Add Task" modals on /my-tasks, /master-task-board, and
project-task-board still enforce end date at the UI layer for new tasks,
so the server-side reqd was redundant. If the setter ever comes back via
a stray fixture, run `_patch_remove_exp_end_date_reqd_v1.run()` to drop it.

What remains:
  - Client Script — on `before_save`, blocks save if the doc has no
    assignee in __onload.assignments (covers /app/task/new).

API-driven creates (e.g. the Telegram bot) bypass the Client Script. The
`task_events.after_insert` hook auto-assigns the creator as a backstop.

Run via:
  docker exec erpnext-slv-backend-1 bench --site frontend execute \
    office_customizations._patch_task_required_v1.run

Idempotent.
"""

import frappe


END_DATE_PROP = "office_customizations: exp_end_date reqd"
CLIENT_SCRIPT_NAME = "office_customizations: Task assignee required"
CLIENT_SCRIPT_BODY = """frappe.ui.form.on('Task', {
    before_save: function(frm) {
        // Allow save if status is Cancelled or Template — no assignment needed
        if (frm.doc.status === 'Cancelled' || frm.doc.status === 'Template') return;

        var assignments = (frm.doc.__onload && frm.doc.__onload.assignments) || [];
        if (!assignments.length) {
            frappe.throw({
                title: __('Assignee Required'),
                message: __('Please assign this task to at least one user before saving. Use the "Assigned to" widget on the right sidebar.')
            });
        }
    }
});"""


def run():
    # ─── 1. Property Setter exp_end_date.reqd is INTENTIONALLY NOT RECREATED ──
    # Drop any leftover so this script is genuinely corrective.
    existing_ps = frappe.db.get_value(
        "Property Setter",
        {"doc_type": "Task", "field_name": "exp_end_date", "property": "reqd"},
        "name",
    )
    if existing_ps:
        frappe.delete_doc("Property Setter", existing_ps, ignore_permissions=True)
        print(f"  Property Setter deleted: {existing_ps} (was blocking inline saves)")
    else:
        print(f"  Property Setter exp_end_date.reqd already absent — good")

    # ─── 2. Client Script: block save if no assignee ────────────────────
    if frappe.db.exists("Client Script", CLIENT_SCRIPT_NAME):
        cs = frappe.get_doc("Client Script", CLIENT_SCRIPT_NAME)
        if cs.script != CLIENT_SCRIPT_BODY or cs.dt != "Task" or cs.view != "Form" or not cs.enabled:
            cs.script = CLIENT_SCRIPT_BODY
            cs.dt = "Task"
            cs.view = "Form"
            cs.enabled = 1
            cs.save(ignore_permissions=True)
            print(f"  Client Script updated: {CLIENT_SCRIPT_NAME}")
        else:
            print(f"  Client Script already up to date: {CLIENT_SCRIPT_NAME}")
    else:
        cs = frappe.get_doc({
            "doctype": "Client Script",
            "name": CLIENT_SCRIPT_NAME,
            "dt": "Task",
            "view": "Form",
            "enabled": 1,
            "script": CLIENT_SCRIPT_BODY,
        })
        cs.flags.ignore_permissions = True
        cs.insert()
        print(f"  Client Script created: {CLIENT_SCRIPT_NAME}")

    frappe.db.commit()
    frappe.clear_cache(doctype="Task")
    print("Done — cache cleared. Reload your browser tab to pick up the new rules.")
