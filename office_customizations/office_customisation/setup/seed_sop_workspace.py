"""
Seed the SLV SOP Discovery Workspace + Desktop Icon programmatically.

Per frappe-learnings #13 (Workspace shortcuts must appear in `content` array, not
just `shortcuts` array) and #15 (Desktop Icon record is REQUIRED for /desk
visibility — workspace alone is not enough), the proven pattern from Cona /
Tonoto is to create these via Python in an `after_migrate` hook rather than
through fixtures (which are finicky for these doctypes).

Idempotent — safe to run on every migrate. Updates content if structure
changed, leaves manual edits to other workspace fields alone.

Wire-up: called from hooks.py `after_migrate` AFTER seed_sop_options.run.
"""

from __future__ import annotations

import json

import frappe


WORKSPACE_NAME = "SLV SOP Discovery"


# Layout JSON for the workspace canvas — references shortcuts by name.
# Per learnings #13, shortcuts MUST appear in `content` to render on canvas.
CONTENT_JSON = json.dumps([
    {"id": "hdr",    "type": "header",   "data": {"text": '<span class="h4"><b>SLV SOP Discovery</b></span>', "col": 12}},
    {"id": "s1",     "type": "shortcut", "data": {"shortcut_name": "All Engagements",                "col": 3}},
    {"id": "s2",     "type": "shortcut", "data": {"shortcut_name": "New Engagement",                 "col": 3}},
    {"id": "s3",     "type": "shortcut", "data": {"shortcut_name": "All Questions",                  "col": 3}},
    {"id": "s4",     "type": "shortcut", "data": {"shortcut_name": "Vague + Not-addressed",         "col": 3}},
    {"id": "spc1",   "type": "spacer",   "data": {"col": 12}},
    {"id": "hdr2",   "type": "header",   "data": {"text": '<span class="h5"><b>Reference data</b></span>', "col": 12}},
    {"id": "s5",     "type": "shortcut", "data": {"shortcut_name": "Goals",                          "col": 3}},
    {"id": "s6",     "type": "shortcut", "data": {"shortcut_name": "Modules",                        "col": 3}},
    {"id": "s7",     "type": "shortcut", "data": {"shortcut_name": "Systems",                        "col": 3}},
    {"id": "s8",     "type": "shortcut", "data": {"shortcut_name": "Client Knowledge Base",          "col": 3}},
])


SHORTCUTS = [
    {
        "label": "All Engagements",
        "link_to": "SOP Discovery Engagement",
        "type": "DocType",
        "color": "Blue",
        "doc_view": "List",
        "icon": "edit",
        "format": "{} Active",
        "stats_filter": json.dumps({"status": ["in", ["Intake", "In Progress", "Sufficient — Ready to Compile"]]}),
    },
    {
        "label": "New Engagement",
        "link_to": "SOP Discovery Engagement",
        "type": "DocType",
        "color": "Green",
        "doc_view": "New",
        "icon": "add",
        "url": "/app/sop-discovery-engagement/new?status=Intake",
    },
    {
        "label": "All Questions",
        "link_to": "SOP Round Question",
        "type": "DocType",
        "color": "Purple",
        "doc_view": "List",
        "icon": "chat",
        "format": "{} Q's",
    },
    {
        "label": "Vague + Not-addressed",
        "link_to": "SOP Round Question",
        "type": "DocType",
        "color": "Orange",
        "doc_view": "List",
        "icon": "alert",
        "format": "{} to re-ask",
        "stats_filter": json.dumps({"answer_quality": ["in", ["Vague", "Not-addressed", "Wrong-target", "Dodged"]]}),
    },
    {"label": "Goals",                 "link_to": "SOP Goal Option",     "type": "DocType", "color": "Grey", "doc_view": "List", "icon": "settings"},
    {"label": "Modules",               "link_to": "SOP Module Option",   "type": "DocType", "color": "Grey", "doc_view": "List", "icon": "settings"},
    {"label": "Systems",               "link_to": "SOP System Option",   "type": "DocType", "color": "Grey", "doc_view": "List", "icon": "settings"},
    {"label": "Client Knowledge Base", "link_to": "Client Knowledge Base", "type": "DocType", "color": "Cyan", "doc_view": "List", "icon": "users"},
]


SIDEBAR_LINKS = [
    {"type": "Card Break", "label": "Discovery"},
    {"type": "Link", "label": "All Engagements",       "link_type": "DocType", "link_to": "SOP Discovery Engagement", "onboard": 1},
    {"type": "Link", "label": "All Questions",         "link_type": "DocType", "link_to": "SOP Round Question",       "onboard": 1},
    {"type": "Link", "label": "Coverage Snapshots",    "link_type": "DocType", "link_to": "SOP Coverage Snapshot"},

    {"type": "Card Break", "label": "Reference data"},
    {"type": "Link", "label": "Goals",                 "link_type": "DocType", "link_to": "SOP Goal Option"},
    {"type": "Link", "label": "Modules",               "link_type": "DocType", "link_to": "SOP Module Option"},
    {"type": "Link", "label": "Systems",               "link_type": "DocType", "link_to": "SOP System Option"},

    {"type": "Card Break", "label": "Client knowledge"},
    {"type": "Link", "label": "Client Knowledge Base", "link_type": "DocType", "link_to": "Client Knowledge Base"},
]


def _ensure_workspace() -> bool:
    """Insert/update the SLV SOP Discovery Workspace. Returns True if anything changed."""
    name = WORKSPACE_NAME
    existing = frappe.db.exists("Workspace", name)
    if not existing:
        ws = frappe.new_doc("Workspace")
        ws.name = name  # forced for repeatable URL
    else:
        ws = frappe.get_doc("Workspace", name)

    ws.title = name
    ws.label = name
    ws.module = "Office customisation"
    ws.app = "office_customizations"
    ws.public = 1
    ws.is_hidden = 0
    ws.pin_to_top = 1
    ws.icon = "organization"
    ws.indicator_color = "purple"
    ws.sequence_id = 100
    ws.content = CONTENT_JSON

    # Replace shortcuts wholesale (single source of truth for layout)
    ws.set("shortcuts", [])
    for sc in SHORTCUTS:
        ws.append("shortcuts", sc)

    # Replace sidebar links wholesale
    ws.set("links", [])
    for link in SIDEBAR_LINKS:
        ws.append("links", link)

    ws.flags.ignore_links = True
    ws.flags.ignore_permissions = True
    if existing:
        ws.save(ignore_permissions=True)
    else:
        ws.insert(ignore_permissions=True)
    return True


def _ensure_desktop_icon() -> bool:
    """Create / update Desktop Icon — required for /desk visibility per learning #15."""
    name = WORKSPACE_NAME
    if frappe.db.exists("Desktop Icon", name):
        # Delete + recreate to avoid stale field issues
        frappe.delete_doc("Desktop Icon", name, force=True, ignore_permissions=True)

    # module_name MUST point to a real Module Def that's in the user's
    # allowed modules (frappe.boot filters: module_name in user_allowed_modules
    # AND module_name not in user_blocked_modules). Cona/Tonoto get away with
    # leaving it unset because their workspace name == their Module Def name,
    # so Frappe falls back to label. For us, workspace label "SLV SOP Discovery"
    # is NOT a Module Def — our Module Def is "Office customisation". We must
    # set module_name to that explicitly, otherwise the icon is silently
    # dropped from frappe.boot.desktop_icons and the /desk tile never renders.
    icon = frappe.new_doc("Desktop Icon")
    icon.label = name
    icon.icon_type = "Link"
    icon.link_type = "Workspace Sidebar"
    icon.link_to = name
    icon.app = "office_customizations"
    icon.module_name = "Office customisation"  # the real Module Def, NOT the workspace label
    icon.icon = "organization"
    icon.idx = 0
    icon.standard = 1
    icon.hidden = 0
    icon.flags.ignore_links = True
    icon.insert(ignore_permissions=True)

    # Flush per-user cache so the icon shows immediately
    try:
        frappe.cache.hdel("desktop_icons", "Administrator")
    except Exception:
        pass
    frappe.clear_cache()
    return True


def run() -> dict:
    """Entry point used by after_migrate hook."""
    try:
        ws_changed = _ensure_workspace()
    except Exception as e:
        print(f"SOP workspace seed: workspace step failed — {e}")
        ws_changed = False
    try:
        icon_changed = _ensure_desktop_icon()
    except Exception as e:
        print(f"SOP workspace seed: desktop icon step failed — {e}")
        icon_changed = False

    frappe.db.commit()
    result = {"workspace": ws_changed, "desktop_icon": icon_changed}
    print(f"SOP workspace seed: {result}")
    return result


if __name__ == "__main__":
    run()
