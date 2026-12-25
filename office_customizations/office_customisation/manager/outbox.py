"""Every outgoing Telegram message goes through here.

It applies the privacy masking, the working calendar, quiet hours and the daily limit,
and keeps a row for each message so replies can be matched to what was asked.
"""

import json

import frappe
from frappe.utils import cint, now_datetime, today

from office_customizations.office_customisation.manager import core, privacy, telegram


def contacts_today(user):
	"""How many separate times the bot has started a conversation with this person today."""
	rows = frappe.get_all(
		"Manager Message",
		filters={"user": user, "initiated": 1, "status": "Sent", "sent_at": [">=", today() + " 00:00:00"]},
		fields=["batch", "name"],
		limit=0,
	)
	return len({r.batch or r.name for r in rows})


def blocked_reason(user, batch=None):
	"""Why a bot-started message should not go to this person right now, or None."""
	if not core.bot_on():
		return "bot is off"
	if not core.chat_for_user(user):
		return "Telegram not linked"
	is_manager = user == core.manager_user()
	if not is_manager:
		if not core.is_working_day():
			return "not a working day"
		if core.on_leave(user):
			return "on leave"
	if core.in_quiet_hours(user):
		return "quiet hours"
	if not is_manager:
		limit = cint(core.setting("max_contacts_per_day")) or 6
		already = frappe.db.exists(
			"Manager Message",
			{"user": user, "batch": batch, "status": "Sent", "sent_at": [">=", today() + " 00:00:00"]},
		) if batch else None
		if not already and contacts_today(user) >= limit:
			return "daily limit reached"
	return None


def send(
	user,
	text,
	*,
	kind="Info",
	task=None,
	buttons=None,
	source="Rule",
	model=None,
	batch=None,
	initiated=False,
	expects=None,
	question=None,
	approval=None,
	hold=False,
	wait=False,
	force_reply=False,
):
	"""Send to a linked person.

	initiated: the bot is starting the conversation, so the calendar, quiet hours and daily limit apply.
	wait: if it cannot go now, keep it queued and send it when allowed (used for answers and decisions).
	hold: keep as a draft until the manager releases the batch.
	"""
	doc = frappe.new_doc("Manager Message")
	doc.user = user
	doc.chat_id = core.chat_for_user(user)
	doc.kind = kind
	doc.task = task if task and frappe.db.exists("Task", task) else None
	doc.text = privacy.outbound(text)
	doc.buttons = json.dumps(buttons) if buttons else None
	doc.source = source
	doc.model = model
	doc.batch = batch
	doc.initiated = 1 if initiated else 0
	doc.expects = expects
	doc.expects_open = 1 if expects else 0
	doc.question = question
	doc.approval = approval
	doc.flags.force_reply = force_reply
	doc.flags.ignore_links = True

	if hold:
		doc.status = "Draft"
		doc.insert(ignore_permissions=True)
		return doc

	reason = blocked_reason(user, batch) if initiated else (None if doc.chat_id else "Telegram not linked")
	if not core.bot_on():
		reason = "bot is off"
	if reason:
		waitable = wait and reason in ("quiet hours", "not a working day", "on leave")
		doc.status = "Queued" if waitable else "Skipped"
		doc.reason = reason
		doc.insert(ignore_permissions=True)
		return doc

	doc.status = "Queued"
	doc.insert(ignore_permissions=True)
	_deliver(doc, force_reply=force_reply)
	return doc


def _deliver(doc, force_reply=False):
	buttons = json.loads(doc.buttons) if doc.buttons else None
	result = telegram.send_message(doc.chat_id, doc.text, buttons=buttons, force_reply=force_reply)
	if result.get("ok"):
		doc.status = "Sent"
		doc.reason = None
		doc.sent_at = now_datetime()
		doc.tg_message_id = str((result.get("result") or {}).get("message_id") or "")
	else:
		doc.status = "Failed"
		doc.reason = str(result.get("description") or "Telegram did not accept the message")[:140]
	doc.flags.ignore_links = True
	doc.save(ignore_permissions=True)
	return doc.status == "Sent"


def flush():
	"""Send what was waiting for quiet hours, leave or a holiday to end."""
	sent = 0
	rows = frappe.get_all(
		"Manager Message", filters={"status": "Queued"}, fields=["name", "user", "initiated", "batch"],
		order_by="creation asc", limit=200,
	)
	for row in rows:
		reason = blocked_reason(row.user, row.batch)
		if reason and reason != "daily limit reached":
			continue
		doc = frappe.get_doc("Manager Message", row.name)
		if _deliver(doc):
			sent += 1
	return sent


def release(batch):
	"""The manager approved a held batch: send it now."""
	sent = 0
	for name in frappe.get_all("Manager Message", filters={"batch": batch, "status": "Draft"}, pluck="name"):
		doc = frappe.get_doc("Manager Message", name)
		reason = blocked_reason(doc.user, batch) if doc.initiated else None
		if reason:
			doc.status = "Queued" if reason in ("quiet hours", "not a working day", "on leave") else "Skipped"
			doc.reason = reason
			doc.flags.ignore_links = True
			doc.save(ignore_permissions=True)
			continue
		if _deliver(doc):
			sent += 1
	return sent


def discard(batch, reason):
	for name in frappe.get_all("Manager Message", filters={"batch": batch, "status": "Draft"}, pluck="name"):
		frappe.db.set_value("Manager Message", name, {"status": "Skipped", "reason": reason[:140]})


def find_by_telegram_id(chat_id, message_id):
	if not message_id:
		return None
	return frappe.db.get_value(
		"Manager Message",
		{"chat_id": str(chat_id), "tg_message_id": str(message_id)},
		["name", "user", "kind", "task", "expects", "expects_open", "question", "approval", "batch"],
		as_dict=True,
	)


def latest_open_prompt(user, minutes=30):
	since = frappe.utils.add_to_date(now_datetime(), minutes=-minutes)
	rows = frappe.get_all(
		"Manager Message",
		filters={"user": user, "expects_open": 1, "status": "Sent", "sent_at": [">=", since]},
		fields=["name", "user", "kind", "task", "expects", "expects_open", "question", "approval", "batch"],
		order_by="sent_at desc",
		limit=1,
	)
	return rows[0] if rows else None


def close_prompt(name):
	frappe.db.set_value("Manager Message", name, "expects_open", 0)


def reply_to_chat(chat_id, text):
	"""For chats that are not linked to anyone. Nothing personal is ever sent this way."""
	return telegram.send_message(chat_id, text)
