"""What a staff member can do through the bot. Each action runs with that person's own ERP permissions."""

import re

import frappe
from frappe.utils import add_days, formatdate, getdate, today

from office_customizations.office_customisation.manager import core, playbook

TASK_FIELDS = ["name", "subject", "status", "priority", "exp_end_date", "project", "type", "modified"]
TASK_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9\-_.]{0,40}$")


def valid_task_id(task):
	return bool(task and TASK_ID.match(str(task)))


def plain_error(exc):
	"""The ERP's own reason, without markup, short enough for a chat message."""
	text = re.sub(r"<[^>]+>", " ", str(exc) or "")
	text = re.sub(r"\s+", " ", text).strip()
	return text[:200] or "not stated"


def my_tasks(user, states=core.OPEN_STATES, limit=None):
	"""Open tasks assigned to this person that they are also allowed to read in the ERP."""
	names = frappe.get_all(
		"ToDo",
		filters={"reference_type": "Task", "allocated_to": user, "status": "Open"},
		pluck="reference_name",
		limit=0,
	)
	names = list(dict.fromkeys(n for n in names if n))
	if not names:
		return []
	rows = frappe.get_all(
		"Task", filters={"name": ["in", names], "status": ["in", list(states)]}, fields=TASK_FIELDS, limit=0
	)
	rows = [r for r in rows if frappe.has_permission("Task", "read", doc=r.name, user=user)]
	rows.sort(key=lambda r: (r.exp_end_date is None, str(r.exp_end_date or "")))
	return rows[:limit] if limit else rows


def ever_assigned(user, task):
	return bool(
		frappe.db.exists(
			"ToDo",
			{"reference_type": "Task", "reference_name": task, "allocated_to": user, "status": ["!=", "Cancelled"]},
		)
	)


def gate(user, task):
	"""Return (ok, message for the person, current status)."""
	status = frappe.db.get_value("Task", task, "status") if valid_task_id(task) else None
	if (
		not status
		or not ever_assigned(user, task)
		or not frappe.has_permission("Task", "read", doc=task, user=user)
	):
		shown = f"[{task}]" if valid_task_id(task) else "That task"
		return False, f"{shown} is not assigned to you in the ERP, so I left it unchanged.", None
	if status in ("Completed", "Cancelled"):
		return False, f"[{task}] is already {status} in the ERP, so I left it unchanged.", status
	return True, None, status


def due_text(exp_end_date):
	if not exp_end_date:
		return "no due date"
	days = (getdate(exp_end_date) - getdate(today())).days
	label = formatdate(exp_end_date, "dd-MM-yyyy")
	if days < 0:
		return f"was due {label} ({-days} day{'s' if days != -1 else ''} late)"
	if days == 0:
		return f"due today ({label})"
	if days == 1:
		return f"due tomorrow ({label})"
	return f"due {label}"


def set_working(user, task):
	with core.run_as(user):
		doc = frappe.get_doc("Task", task)
		doc.status = "Working"
		doc.save()
		doc.add_comment("Comment", f"{core.full_name(user)} set this to Working from Telegram.")


def open_dependency(task):
	for dep in frappe.get_all("Task Depends On", filters={"parent": task, "parenttype": "Task"}, pluck="task"):
		status = frappe.db.get_value("Task", dep, "status")
		if status and status not in ("Completed", "Cancelled"):
			return dep
	return None


def mark_done(user, task):
	"""Complete the task, or send it for review when the playbook does not allow closing without one.

	Returns a dict with `outcome`: completed, submitted or waiting.
	"""
	row = frappe.db.get_value("Task", task, ["name", "subject", "project", "type", "status"], as_dict=True)
	rule = playbook.review_rule(row)
	name = core.full_name(user)
	if rule.review_required:
		if row.status == "Pending Review":
			return {"outcome": "waiting", "rule": rule}
		with core.run_as(user):
			doc = frappe.get_doc("Task", task)
			doc.status = "Pending Review"
			doc.save()
			doc.add_comment("Comment", f"{name} marked this done from Telegram and sent it for review.")
		return {"outcome": "submitted", "rule": rule}
	with core.run_as(user):
		doc = frappe.get_doc("Task", task)
		doc.status = "Completed"
		doc.completed_by = user
		doc.completed_on = today()
		doc.save()
		doc.add_comment("Comment", f"{name} marked this Completed from Telegram.")
	return {"outcome": "completed", "rule": rule}


def add_note(user, task, text, kind="Update"):
	with core.run_as(user):
		doc = frappe.get_doc("Task", task)
		doc.check_permission("read")
		doc.add_comment("Comment", f"{kind} from {core.full_name(user)} via Telegram: {text}")


def attach_file(user, task, filename, content):
	"""Save a file against the task as a private attachment, as the person who sent it."""
	safe = re.sub(r"[^A-Za-z0-9._\- ]", "_", filename or "file").strip(" .") or "file"
	with core.run_as(user):
		frappe.get_doc("Task", task).check_permission("write")
		file_doc = frappe.get_doc(
			{
				"doctype": "File",
				"file_name": safe[:120],
				"attached_to_doctype": "Task",
				"attached_to_name": task,
				"is_private": 1,
				"content": content,
			}
		)
		file_doc.insert()
	return file_doc.name


def hours(user):
	monday = add_days(today(), -getdate(today()).weekday())
	return core.hours_logged(user, today(), today()), core.hours_logged(user, monday, today())
