"""Decisions that wait for the manager. He answers with a button; the change is then made as him."""

import json

import frappe
from frappe.utils import add_to_date, cint, formatdate, get_datetime, getdate, now_datetime, today

from office_customizations.office_customisation.manager import core, outbox, telegram

BUTTONS = {
	"Complete task": ("Mark Completed", "Send back"),
}
PRIORITIES = ("Low", "Medium", "High", "Urgent")


def _load(doc):
	try:
		return json.loads(doc.payload or "{}") or {}
	except Exception:
		return {}


def request(approval_type, summary, *, task=None, requested_by=None, source="Staff", reason=None,
		suggestion=None, payload=None, model=None):
	"""Create a pending decision and send it to the manager with buttons."""
	if task and approval_type in ("Complete task", "Change deadline", "Change priority"):
		existing = frappe.db.get_value(
			"Manager Approval", {"approval_type": approval_type, "task": task, "status": "Pending"}, "name"
		)
		if existing:
			# one open request of a kind per task: the newer one replaces the older
			frappe.db.set_value(
				"Manager Approval", existing, {"status": "Expired", "result": "Replaced by a newer request"}
			)
	doc = frappe.new_doc("Manager Approval")
	doc.approval_type = approval_type
	doc.summary = summary[:1000]
	doc.task = task
	doc.requested_by = requested_by
	doc.source = source
	doc.reason = (reason or "")[:1000] or None
	doc.suggestion = (suggestion or "")[:1000] or None
	doc.payload = json.dumps(payload or {}, default=str)
	doc.model = model
	doc.flags.ignore_links = True
	doc.insert(ignore_permissions=True)
	notify(doc)
	core.audit("Approval requested: " + approval_type, user=requested_by, source="Agent" if source == "Agent" else "Telegram",
		task=task, detail=summary, model=model, ref=("Manager Approval", doc.name))
	return doc


def message_text(doc):
	lines = []
	if doc.source == "Agent":
		lines.append("Suggested by your agent:")
	lines.append(doc.summary)
	if doc.reason:
		lines.append("Reason: " + doc.reason)
	if doc.suggestion:
		lines.append("Suggested decision: " + doc.suggestion)
	return "\n".join(lines)


def notify(doc):
	"""Send (or send again) the decision to the manager with its buttons."""
	manager = core.manager_user()
	if not manager:
		return None
	yes, no = BUTTONS.get(doc.approval_type, ("Approve", "Reject"))
	msg = outbox.send(
		manager,
		message_text(doc),
		kind="Approval request",
		task=doc.task,
		buttons=[[[yes, f"ap|{doc.name}|y"], [no, f"ap|{doc.name}|n"]]],
		source="Agent" if doc.source == "Agent" else "Rule",
		model=doc.model,
		approval=doc.name,
		initiated=True,
		wait=True,
		batch=f"approval-{doc.name}",
	)
	if msg.tg_message_id:
		frappe.db.set_value("Manager Approval", doc.name, "tg_message_id", msg.tg_message_id)
	return msg


def decide(name, approve, by_user, source="Telegram"):
	"""Apply the manager's decision. Returns a short line describing what happened."""
	if by_user != core.manager_user():
		core.audit("Approval decision refused", user=by_user, source=source, result="Refused",
			detail="Only the manager can decide", ref=("Manager Approval", name))
		return "Only the manager can decide this."
	doc = frappe.get_doc("Manager Approval", name)
	if doc.status != "Pending":
		return f"This was already {doc.status.lower()}."
	doc.decided_by = by_user
	doc.decided_at = now_datetime()
	doc.flags.ignore_links = True
	try:
		if approve:
			with core.run_as(by_user):
				result = _execute(doc)
			doc.status = "Approved"
		else:
			with core.run_as(by_user):
				result = _reject(doc)
			doc.status = "Rejected"
		doc.result = result
	except Exception as e:
		frappe.db.rollback()
		from office_customizations.office_customisation.manager.actions import plain_error

		doc.reload()
		doc.status = "Failed"
		doc.decided_by = by_user
		doc.decided_at = now_datetime()
		doc.result = "The ERP did not accept this: " + plain_error(e)
		doc.flags.ignore_links = True
	doc.save(ignore_permissions=True)
	core.audit(
		f"Approval {doc.status.lower()}: {doc.approval_type}", user=by_user, source=source, task=doc.task,
		detail=doc.result, result="OK" if doc.status in ("Approved", "Rejected") else "Failed",
		ref=("Manager Approval", doc.name),
	)
	_tell_requester(doc)
	return doc.result


@frappe.whitelist(methods=["POST"])
def decide_in_erp(name, approve, note=None):
	"""Approve or reject from the Manager Approval form, for when Telegram is not at hand. Manager only."""
	if frappe.session.user != core.manager_user():
		frappe.throw("Only the manager can decide this.", frappe.PermissionError)
	if note:
		add_note(name, note)
	result = decide(name, cint(approve) == 1, frappe.session.user, source="Console")
	doc = frappe.db.get_value("Manager Approval", name, ["status", "tg_message_id"], as_dict=True)
	chat = core.chat_for_user(core.manager_user())
	if doc and doc.tg_message_id and chat and doc.status != "Pending":
		telegram.clear_buttons(chat, doc.tg_message_id)
	return {"status": doc.status if doc else None, "result": result}


def _task_label(task):
	subject = frappe.db.get_value("Task", task, "subject") or ""
	return f"[{task}] {subject}".strip()


def _execute(doc):
	data = _load(doc)
	kind = doc.approval_type
	if kind == "Complete task":
		task = frappe.get_doc("Task", doc.task)
		if task.status == "Completed":
			return f"{_task_label(doc.task)} was already Completed."
		task.status = "Completed"
		task.completed_by = doc.requested_by or frappe.session.user
		task.completed_on = today()
		task.save()
		task.add_comment("Comment", f"Reviewed and marked Completed by {core.full_name(frappe.session.user)} from Telegram.")
		return f"{_task_label(doc.task)} is now Completed."
	if kind == "Change deadline":
		task = frappe.get_doc("Task", doc.task)
		old = task.exp_end_date
		new_date = getdate(data.get("new_date"))
		time_part = get_datetime(old).strftime("%H:%M:%S") if old else "18:00:00"
		task.exp_end_date = f"{new_date} {time_part}"
		if task.status == "Overdue" and new_date >= getdate(today()):
			task.status = "Open"
		task.save()
		task.add_comment(
			"Comment",
			f"Due date moved to {formatdate(new_date, 'dd-MM-yyyy')} by {core.full_name(frappe.session.user)} from Telegram."
			+ (f" Reason given: {doc.reason}" if doc.reason else ""),
		)
		return f"{_task_label(doc.task)} is now due {formatdate(new_date, 'dd-MM-yyyy')}."
	if kind == "Change priority":
		priority = data.get("priority")
		if priority not in PRIORITIES:
			frappe.throw("Priority must be Low, Medium, High or Urgent")
		task = frappe.get_doc("Task", doc.task)
		task.priority = priority
		task.save()
		task.add_comment("Comment", f"Priority set to {priority} by {core.full_name(frappe.session.user)} from Telegram.")
		return f"{_task_label(doc.task)} is now {priority} priority."
	if kind == "Reassign task":
		from frappe.desk.form import assign_to

		to_user = data.get("to_user")
		if not to_user or not frappe.db.exists("User", {"name": to_user, "enabled": 1}):
			frappe.throw("The person to assign to was not found")
		subject = frappe.db.get_value("Task", doc.task, "subject")
		assign_to.add({"doctype": "Task", "name": doc.task, "assign_to": [to_user], "description": subject})
		if data.get("from_user") and data.get("from_user") != to_user:
			assign_to.remove("Task", doc.task, data.get("from_user"))
		return f"{_task_label(doc.task)} is now assigned to {core.full_name(to_user)}."
	if kind == "New task":
		from frappe.desk.form import assign_to

		task = frappe.new_doc("Task")
		task.subject = (data.get("subject") or "").strip()[:140]
		task.project = data.get("project") or None
		task.priority = data.get("priority") if data.get("priority") in PRIORITIES else "Medium"
		if data.get("due_date"):
			task.exp_end_date = f"{getdate(data.get('due_date'))} 18:00:00"
		task.description = data.get("description") or None
		task.insert()
		if data.get("assign_to"):
			assign_to.add({"doctype": "Task", "name": task.name, "assign_to": [data.get("assign_to")],
				"description": task.subject})
		return f"Created {_task_label(task.name)}" + (
			f", assigned to {core.full_name(data.get('assign_to'))}." if data.get("assign_to") else "."
		)
	if kind == "Message staff":
		msg = outbox.send(
			data.get("user"), data.get("text") or "", kind="Note", task=doc.task, source="Agent", model=doc.model,
			initiated=True, wait=True, batch=f"note-{doc.name}",
		)
		who = core.full_name(data.get("user"))
		if msg.status == "Sent":
			return f"Message sent to {who}."
		if msg.status == "Queued":
			return f"Message to {who} will go when allowed ({msg.reason})."
		return f"Message to {who} was not sent ({msg.reason})."
	if kind == "Save to playbook":
		entry = frappe.new_doc("Manager Playbook")
		entry.title = (data.get("title") or "")[:140]
		entry.category = data.get("category") or "Standard answer"
		entry.keywords = data.get("keywords")
		entry.content = data.get("content")
		entry.weight = cint(data.get("weight"))
		entry.review_required = 0 if str(data.get("review_required")) in ("0", "False", "false") else 1
		entry.source = data.get("source") or "Suggested by the agent"
		entry.source_question = data.get("question") or None
		entry.approved_by = frappe.session.user
		entry.approved_on = now_datetime()
		entry.flags.ignore_links = True
		entry.insert()
		if data.get("question"):
			frappe.db.set_value("Manager Question", data.get("question"), "saved_to_playbook", entry.name)
		return f"Saved to the playbook as {entry.name}: {entry.title}"
	frappe.throw("Unknown kind of decision")


def _reject(doc):
	if doc.approval_type == "Complete task":
		task = frappe.get_doc("Task", doc.task)
		if task.status == "Pending Review":
			task.status = "Working"
			task.save()
			task.add_comment("Comment", f"Sent back by {core.full_name(frappe.session.user)} from Telegram."
				+ (f" Note: {doc.decision_note}" if doc.decision_note else ""))
		return f"{_task_label(doc.task)} was sent back and is Working again."
	if doc.source == "Staff" and doc.requested_by:
		return f"Not approved. {core.full_name(doc.requested_by)} has been told."
	return "Not approved. Nothing was changed."


def _tell_requester(doc):
	"""Staff who asked for something hear the outcome. Agent proposals have nobody to tell."""
	if doc.source != "Staff" or not doc.requested_by or doc.requested_by == core.manager_user():
		return
	manager = core.manager_name()
	note = f"\n{manager}'s note: {doc.decision_note}" if doc.decision_note else ""
	if doc.status == "Approved":
		text = f"{manager} approved it. {doc.result}{note}"
	elif doc.status == "Rejected":
		if doc.approval_type == "Complete task":
			text = f"{manager} reviewed {_task_label(doc.task)} and sent it back. It is Working again.{note}"
		elif doc.approval_type == "Change deadline":
			text = f"{manager} did not approve more time on {_task_label(doc.task)}. The due date stays as it is.{note}"
		else:
			text = f"{manager} did not approve this: {doc.summary}{note}"
	else:
		return
	outbox.send(doc.requested_by, text, kind="Decision", task=doc.task, initiated=True, wait=True,
		approval=doc.name, batch=f"decision-{doc.name}")


def add_note(name, note):
	frappe.db.set_value("Manager Approval", name, "decision_note", (note or "")[:1000])


def pending():
	return frappe.get_all(
		"Manager Approval",
		filters={"status": "Pending"},
		fields=["name", "approval_type", "task", "requested_by", "source", "summary", "reason", "suggestion",
			"creation", "tg_message_id"],
		order_by="creation asc",
		limit=0,
	)


def expire_old():
	"""Housekeeping, run with every tick.

	A review request follows the task: it never lapses on its own, and closes itself when the task has
	already been completed or reopened in the ERP. Other requests lapse after the set hours, and the
	person who asked is told.
	"""
	closed = 0
	manager_chat = core.chat_for_user(core.manager_user())
	for name in frappe.get_all("Manager Approval", filters={"status": "Pending", "approval_type": "Complete task"},
			pluck="name"):
		doc = frappe.get_doc("Manager Approval", name)
		status = frappe.db.get_value("Task", doc.task, "status") if doc.task else None
		if status == "Pending Review":
			continue
		doc.status = "Approved" if status == "Completed" else "Expired"
		doc.result = f"Settled in the ERP: the task is {status or 'gone'}."
		doc.flags.ignore_links = True
		doc.save(ignore_permissions=True)
		if doc.tg_message_id and manager_chat:
			telegram.clear_buttons(manager_chat, doc.tg_message_id)
		closed += 1

	hours = cint(core.setting("approval_expiry_hours")) or 72
	cutoff = add_to_date(now_datetime(), hours=-hours)
	names = frappe.get_all(
		"Manager Approval",
		filters={"status": "Pending", "creation": ["<", cutoff], "approval_type": ["!=", "Complete task"]},
		pluck="name",
	)
	for name in names:
		doc = frappe.get_doc("Manager Approval", name)
		doc.status = "Expired"
		doc.result = f"No decision in {hours} hours"
		doc.flags.ignore_links = True
		doc.save(ignore_permissions=True)
		if doc.tg_message_id and manager_chat:
			telegram.clear_buttons(manager_chat, doc.tg_message_id)
		if doc.source == "Staff" and doc.requested_by and doc.requested_by != core.manager_user():
			outbox.send(
				doc.requested_by,
				f"{core.manager_name()} has not decided on this in {hours} hours, so the request has lapsed: "
				f"{doc.summary}\nNothing was changed. If you still need it, ask again or speak to him.",
				kind="Decision", task=doc.task, initiated=True, wait=True, approval=doc.name,
				batch=f"decision-{doc.name}",
			)
		core.audit("Approval expired", user=doc.requested_by, source="Scheduler", task=doc.task,
			ref=("Manager Approval", doc.name))
	return closed + len(names)
