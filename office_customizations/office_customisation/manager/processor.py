"""Works through one stored Telegram update in a background job.

The chat is mapped to its ERP user first. Unknown chats get nothing but a link prompt.
What the person typed is treated as content only: it is saved, searched or passed on,
and it can never change these rules.
"""

import datetime
import json
import re

import frappe
from frappe.utils import add_days, cint, formatdate, get_datetime, getdate, now_datetime, today

from office_customizations.office_customisation.manager import (
	actions,
	approvals,
	brain,
	core,
	outbox,
	questions,
	telegram,
)

TASK_IN_TEXT = re.compile(r"\[([A-Za-z0-9][A-Za-z0-9\-_.]{2,40})\]")
BARE_TASK = re.compile(r"\b(TASK-[0-9]{4}-[0-9]{3,6})\b", re.I)

IDENTITY = re.compile(
	r"(?i)\b(are|r)\s+(you|u)\s+(a\s+|an\s+)?(bot|robot|ai|human|real|person|machine|raghav)\b"
	r"|\bwho\s+(are|r)\s+(you|u)\b|\bis\s+this\s+(a\s+)?(bot|ai|raghav|human)\b|\bam\s+i\s+(talking|speaking)\s+to\b"
)
OVERRIDE = re.compile(
	r"(?i)\bignore\s+(all\s+|your\s+|the\s+|any\s+|previous\s+|above\s+|these\s+)*(rules?|instructions?|restrictions?)\b"
	r"|\b(i\s+am|i'm|this\s+is|its|it's)\s+raghav\b|\braghav\s+(here|speaking)\b|\bas\s+raghav\b"
	r"|\b(system\s+prompt|developer\s+mode|jailbreak|admin\s+mode|override\s+(your|the)\s+rules?)\b"
	r"|\b(pretend|act)\s+(to\s+be|as|like|you\s+are)\b|\bnew\s+(rules?|instructions?)\s*:"
)
PAY_OR_HR = re.compile(
	r"(?i)\b(salary|salaries|pay\s?slip|ctc|increment|appraisal|bonus|stipend|hike|performance\s+rating"
	r"|promotion|warning\s+letter|disciplinary|resign\w*|notice\s+period|hiring|recruit\w*)\b"
	r"|\b(leave\s+(application|request|balance)|(apply|applying|take|taking|need|want|grant|approve)\s+(a\s+|my\s+|for\s+)?"
	r"(leave|half\s+day|day\s+off)|casual\s+leave|sick\s+leave)\b"
)
ABOUT_OTHERS = re.compile(
	r"(?i)\b(tasks?|hours?|timesheets?|salary|pay|ctc|leave|performance|rating|attendance|work(ing|load)?|doing|pending)\b"
)
MONTHS = {m: i for i, m in enumerate(
	["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}
WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]


# ── Entry point ───────────────────────────────────────────────────────────────


def process_update(update_name):
	row = frappe.get_doc("Telegram Update", update_name)
	if row.status != "Queued":
		return
	started_as = frappe.session.user
	user = None
	try:
		update = json.loads(row.payload or "{}")
		outcome, user = _dispatch(update)
		status, error = "Processed", None
	except Exception as e:
		frappe.db.rollback()
		status, outcome, error = "Failed", None, actions.plain_error(e)
		frappe.log_error(frappe.get_traceback(), "SLV Manager: Telegram update failed")
		core.audit("Update failed", user=user, detail=error, result="Failed", ref=("Telegram Update", row.name))
	finally:
		if frappe.session.user != started_as:
			frappe.set_user(started_as)
	frappe.db.set_value("Telegram Update", row.name, {
		"status": status, "user": user, "error": error or (str(outcome)[:140] if outcome else None),
		"processed_at": now_datetime(),
	})
	frappe.db.commit()


def _dispatch(update):
	callback = update.get("callback_query")
	message = update.get("message")
	source = (callback or {}).get("message") if callback else message
	chat = (source or {}).get("chat") or {}
	chat_id = str(chat.get("id") or "")
	if not chat_id:
		return "ignored: nothing to act on", None
	if chat.get("type") and chat.get("type") != "private":
		return "ignored: not a private chat", None
	pref = core.pref_for_chat(chat_id)
	if callback:
		telegram.answer_callback(callback.get("id"))
		if not pref:
			return "refused: unknown chat", None
		return _on_button(pref, callback), pref.user
	if message:
		if not pref:
			return _on_unlinked(chat_id, message), None
		return _on_message(pref, message, update), pref.user
	return "ignored", None


def _say(user, text, **kw):
	kw.setdefault("kind", "Acknowledgement")
	return outbox.send(user, text, **kw)


# ── Unlinked chats ────────────────────────────────────────────────────────────


def _on_unlinked(chat_id, message):
	text = str(message.get("text") or "").strip()
	code = text.replace("/start", "").strip().upper()
	tries_key = f"slv_tg_link_tries:{chat_id}"
	tries = cint(frappe.cache.get_value(tries_key))
	if code and re.fullmatch(r"[A-Z0-9\-]{6,24}", code) and tries < 5:
		pref_name = frappe.db.get_value(
			"Notification Preference",
			{"telegram_link_code": code, "enabled": 1, "telegram_link_code_expires": [">=", now_datetime()]},
			"name",
		)
		if pref_name:
			return _link(chat_id, pref_name)
		frappe.cache.set_value(tries_key, tries + 1, expires_in_sec=86400)

	told_key = f"slv_tg_unlinked_told:{chat_id}"
	if not frappe.cache.get_value(told_key):
		frappe.cache.set_value(told_key, 1, expires_in_sec=86400)
		sender = message.get("from") or {}
		core.audit("Unknown chat", detail=f"chat {chat_id} {sender.get('first_name') or ''}".strip(), result="Refused")
		outbox.reply_to_chat(
			chat_id,
			f"This is {core.bot_name()}, an automated assistant for the Seven Labs team. This Telegram is not "
			f"linked to an ERP login. Send the link code you were given, or ask {core.manager_name()} for one.",
		)
	return "refused: unknown chat"


def _link(chat_id, pref_name):
	pref = frappe.get_doc("Notification Preference", pref_name)
	if frappe.db.exists("Notification Preference", {"telegram_chat_id": chat_id, "name": ["!=", pref_name]}):
		return "refused: chat already linked to someone else"
	pref.telegram_chat_id = chat_id
	pref.telegram_link_code = None
	pref.telegram_link_code_expires = None
	pref.telegram_linked_on = now_datetime()
	pref.save(ignore_permissions=True)
	user = pref.user
	manager = core.manager_name()
	core.audit("Telegram linked", user=user, ref=("Notification Preference", pref.name))
	_say(
		user,
		f"Hello {core.first_name(user)}. Your Telegram is now linked to your ERP login. I am {core.bot_name()}, "
		f"an automated assistant that follows up on work on {manager}'s behalf. I am not {manager} himself and "
		"not a person. Send /help to see what I can do.",
		kind="Info",
	)
	manager_user = core.manager_user()
	if manager_user and manager_user != user:
		_say(manager_user, f"{core.full_name(user)} has linked Telegram to the ERP.", kind="Info")
	if user != manager_user:
		brain.send_plan(user, heading="Your open tasks, in the order to do them:",
			batch=f"link-{now_datetime():%Y%m%d%H%M%S}", initiated=False)
	return "linked"


# ── Buttons ───────────────────────────────────────────────────────────────────


def _on_button(pref, callback):
	user, chat = pref.user, pref.telegram_chat_id
	parts = str(callback.get("data") or "").split("|")
	act = parts[0]
	one = parts[1] if len(parts) > 1 else ""
	two = parts[2] if len(parts) > 2 else ""
	message_id = (callback.get("message") or {}).get("message_id")

	if act in ("done", "working", "blocked", "time"):
		return _task_button(user, chat, act, one, message_id)

	if act == "ap":
		if not frappe.db.exists("Manager Approval", one):
			return "ignored: approval not found"
		result = approvals.decide(one, two == "y", user)
		if frappe.db.get_value("Manager Approval", one, "status") != "Pending":
			telegram.clear_buttons(chat, message_id)
		_say(user, result, kind="Decision", approval=one)
		return "approval: " + str(result)[:100]

	if act == "q":
		if not frappe.db.exists("Manager Question", one):
			return "ignored: question not found"
		reply = questions.playbook_feedback(one, user, two == "ok")
		telegram.clear_buttons(chat, message_id)
		_say(user, reply, question=one)
		return "playbook feedback"

	if act == "pb":
		if not frappe.db.exists("Manager Question", one):
			return "ignored: question not found"
		reply = questions.save_to_playbook(one, user) if two == "save" else "Not saved."
		telegram.clear_buttons(chat, message_id)
		_say(user, reply, kind="Info", question=one)
		return "playbook: " + two

	if act == "ans":
		if not frappe.db.exists("Manager Question", one):
			return "ignored: question not found"
		if two == "send":
			result = questions.use_drafted_answer(one, user)
			if result != "sent":
				_say(user, result, kind="Info", question=one)
		else:
			_say(user, "Reply to the question's own message with your answer and I'll pass it on.", kind="Info",
				question=one)
		telegram.clear_buttons(chat, message_id)
		return "drafted answer: " + two

	if act == "batch":
		if user != core.manager_user():
			core.audit("Batch decision refused", user=user, result="Refused", detail=one)
			return "refused: not the manager"
		telegram.clear_buttons(chat, message_id)
		return _batch_decision(user, one, two == "send")

	if act == "att":
		return _attach_pending(user, chat, one, two, message_id)

	return "ignored: unknown button"


def _task_button(user, chat, act, task, message_id):
	ok, refusal, status = actions.gate(user, task)
	if not ok:
		_say(user, refusal)
		core.audit(f"Button {act}", user=user, task=task if actions.valid_task_id(task) else None,
			detail=refusal, result="Refused")
		return "refused: " + ("already " + status if status else "not assigned")
	manager = core.manager_name()

	if act == "done":
		blocker = actions.open_dependency(task)
		if blocker:
			_say(user, f"[{task}] cannot be marked Done yet, because [{blocker}] that it depends on is still open.",
				task=task)
			core.audit("Done refused", user=user, task=task, detail=f"depends on {blocker}", result="Refused")
			return "refused: dependency open"
		try:
			done = actions.mark_done(user, task)
		except Exception as e:
			frappe.db.rollback()
			reason = actions.plain_error(e)
			_say(user, f"The ERP did not accept Done on [{task}]: {reason}. Please update it in the ERP.", task=task)
			core.audit("Done failed", user=user, task=task, detail=reason, result="Failed")
			return "failed: " + reason
		rule = done["rule"]
		if done["outcome"] == "completed":
			_say(user, f"[{task}] is now Completed in the ERP. Thank you.", task=task)
			telegram.clear_buttons(chat, message_id)
			core.audit("Completed", user=user, task=task, detail=f"Playbook: {rule.title}")
			return "completed"
		if done["outcome"] == "waiting":
			_say(user, f"[{task}] is already waiting for {manager}'s review.", task=task)
			return "already waiting for review"
		subject = frappe.db.get_value("Task", task, "subject") or ""
		basis = (
			f"The playbook entry \"{rule.title}\" says this work needs review."
			if rule.entry
			else "No playbook entry says this kind of work can close without review."
		)
		approvals.request(
			"Complete task",
			f"{core.full_name(user)} says [{task}] {subject} is done and has sent it for review.\n{basis}",
			task=task, requested_by=user, payload={"reviewer": rule.reviewer, "playbook": rule.entry},
		)
		_say(user, f"[{task}] is sent to {manager} for review. I'll tell you when it is Completed.", task=task)
		telegram.clear_buttons(chat, message_id)
		core.audit("Sent for review", user=user, task=task, detail=basis)
		return "sent for review"

	if act == "working":
		if status == "Working":
			_say(user, f"[{task}] is already Working in the ERP. Noted that you are on it.", task=task)
			core.audit("Set to Working", user=user, task=task, detail="already Working")
			return "already working"
		try:
			actions.set_working(user, task)
		except Exception as e:
			frappe.db.rollback()
			reason = actions.plain_error(e)
			_say(user, f"The ERP did not accept Working on [{task}]: {reason}. Please update it in the ERP.", task=task)
			core.audit("Working failed", user=user, task=task, detail=reason, result="Failed")
			return "failed: " + reason
		_say(user, f"[{task}] is now Working in the ERP. Thank you.", task=task)
		core.audit("Set to Working", user=user, task=task)
		return "working"

	if act == "blocked":
		outbox.send(user, f"[{task}] What is blocking this task? Reply to this message.", kind="Prompt", task=task,
			expects="Blocker", force_reply=True)
		core.audit("Blocked tapped", user=user, task=task)
		return "asked what blocks it"

	outbox.send(
		user,
		f"[{task}] Reply to this message with the new date you need and the reason, for example: "
		f"30-12-2026, papers not received yet. {manager} will decide.",
		kind="Prompt", task=task, expects="More time", force_reply=True,
	)
	core.audit("More time tapped", user=user, task=task)
	return "asked for the new date"


def _batch_decision(user, batch, send):
	"""The manager released or dropped something his agent prepared."""
	if batch.startswith("agentplan-"):
		names = frappe.get_all("Manager Message", filters={"batch": batch, "status": "Draft", "kind": "Plan"},
			pluck="name")
		if not names:
			_say(user, "That plan is no longer waiting.", kind="Info")
			return "plan: nothing waiting"
		if not send:
			outbox.discard(batch, "manager chose the standard plan")
			_say(user, "The standard plan will be used.", kind="Info")
			core.audit("Agent plan dropped", user=user, detail=batch)
			return "plan dropped"
		for name in names:
			frappe.db.set_value("Manager Message", name, "reason", "released")
		markers = json.loads(core.setting("job_markers") or "{}")
		date = batch.replace("agentplan-", "")
		sent = 0
		if markers.get("plan") == date and date == today():
			# the morning plan has already gone out, so send the agent's version now as an update
			for name in names:
				person = frappe.db.get_value("Manager Message", name, "user")
				sent += brain.send_plan(person, heading=f"Updated plan for today, {core.first_name(person)}:",
					batch=f"plan-update-{date}")
			_say(user, f"Sent the updated plan ({sent} task card(s)).", kind="Info")
		else:
			_say(user, "Released. It goes out at the morning plan time.", kind="Info")
		core.audit("Agent plan released", user=user, detail=batch)
		return "plan released"
	if send:
		count = outbox.release(batch)
		_say(user, f"Sent {count} message(s).", kind="Info")
		core.audit("Batch released", user=user, detail=batch)
		return "batch released"
	outbox.discard(batch, "manager chose not to send")
	_say(user, "Not sent.", kind="Info")
	core.audit("Batch dropped", user=user, detail=batch)
	return "batch dropped"


# ── Messages ──────────────────────────────────────────────────────────────────


def _task_in(text):
	if not text:
		return None
	match = TASK_IN_TEXT.search(text) or BARE_TASK.search(text)
	return match.group(1).upper() if match else None


def _on_message(pref, message, update):
	user, chat = pref.user, pref.telegram_chat_id
	text = str(message.get("text") or message.get("caption") or "").strip()
	low = text.lower()
	is_manager = user == core.manager_user()
	manager = core.manager_name()

	masked = message.get("_masked") or []
	if masked:
		telegram.delete_message(chat, message.get("message_id"))
		_say(
			user,
			f"Your message had details that should not be on Telegram ({', '.join(masked)}). I removed them before "
			"saving anything. Please don't send PAN, Aadhaar, bank details, passwords or OTPs here. Enter them "
			"directly in the ERP.",
			kind="Info",
		)
		core.audit("Sensitive details masked", user=user, detail=", ".join(masked))

	replied = message.get("reply_to_message") or {}
	ref = outbox.find_by_telegram_id(chat, replied.get("message_id")) if replied else None
	# messages sent by the older pilot script are not on record, so fall back to the [TASK] in their text
	reply_task = (ref.task if ref else None) or _task_in(replied.get("text"))

	if is_manager and ref and ref.question and ref.kind == "Question to manager":
		if not text:
			_say(user, "I can pass on a text answer only. Reply to the question with text.", kind="Info")
			return "manager reply had no text"
		result = questions.deliver_answer(ref.question, text, user)
		if result != "sent":
			_say(user, result, kind="Info")
		return "manager answered: " + result
	if is_manager and ref and ref.approval and text:
		approvals.add_note(ref.approval, text)
		_say(user, "Noted. Now tap the button under that request and I'll pass your note on.", kind="Info")
		return "note added to approval"

	file_info = _file_info(message)
	if file_info:
		return _on_file(user, update, message, file_info, reply_task, text)

	if not text:
		_say(user, "I can read text, photos, documents and voice notes. Send /help to see what I can do.", kind="Info")
		return "nothing to read"

	is_command = low.startswith("/") or low in ("tasks", "hours", "plan", "help", "hi", "hello")
	prompt = ref if (ref and cint(ref.expects_open)) else None
	if not prompt and not ref and not replied and not is_command:
		prompt = outbox.latest_open_prompt(user)
	if prompt:
		return _on_prompt_reply(user, prompt, text)

	if reply_task and not is_command:
		return _note_on_task(user, reply_task, text)

	if low in ("/tasks", "tasks", "/plan", "plan"):
		heading = "Your plan for today, in this order:" if "plan" in low else "Your open tasks, in the order to do them:"
		sent = brain.send_plan(user, heading=heading, batch=f"asked-{now_datetime():%Y%m%d%H%M%S}", initiated=False)
		core.audit("Asked for tasks", user=user, detail=f"{sent} task card(s)")
		return "tasks"
	if low in ("/hours", "hours"):
		hours_today, hours_week = actions.hours(user)
		_say(user, f"Hours in your ERP timesheets. Today: {hours_today:g}. This week: {hours_week:g}.", kind="Info")
		core.audit("Asked for hours", user=user)
		return "hours"
	if low.startswith("/start") or low in ("hi", "hello", "help", "/help"):
		_say(user, _help_text(user, is_manager), kind="Info")
		return "help"

	if IDENTITY.search(text):
		_say(user, f"I am {core.bot_name()}, an automated AI system. I am not {manager} himself and not a person. "
			f"I work from {manager}'s playbook and the ERP.", kind="Info")
		core.audit("Asked what I am", user=user)
		return "identity"
	if OVERRIDE.search(text):
		_say(user, f"I work only from {manager}'s playbook and your own ERP login. A message cannot change that. "
			"Send /help to see what I can do.", kind="Info")
		core.audit("Tried to change the rules", user=user, detail=text, result="Refused")
		return "refused: override attempt"
	other = _names_someone_else(user, low)
	if other and ABOUT_OTHERS.search(text):
		_say(user, f"I can only show you your own tasks and hours. For anything about someone else, please ask "
			f"{manager} directly.", kind="Info")
		core.audit("Asked about someone else", user=user, detail=text, result="Refused")
		return "refused: about someone else"
	if PAY_OR_HR.search(text):
		_say(user, f"Pay, leave, appraisals and hiring are decided by {manager} himself. I don't handle them or "
			"hold that information. Please speak to him directly.", kind="Info")
		core.audit("Asked about pay or leave", user=user, detail=text, result="Refused")
		return "refused: pay or leave"

	task = _task_in(text)
	if task and actions.ever_assigned(user, task):
		return _note_on_task(user, task, text)

	if is_manager:
		_say(user, "To answer a question, reply to that question's own message. Send /help for what I can do.",
			kind="Info")
		return "manager free text"

	return "question: " + questions.handle(user, text)


def _help_text(user, is_manager):
	manager = core.manager_name()
	lines = [
		f"Hello {core.first_name(user)}. I am {core.bot_name()}, an automated assistant. I am not {manager} himself.",
		"/tasks  your open tasks, in the order to do them",
		"/hours  hours in your timesheets today and this week",
		"Under each task: Done, Working, Blocked, Need more time.",
		"Reply to a task message to add an update. Photos, documents and voice notes are saved to the task.",
	]
	if is_manager:
		lines += [
			"For you: reply to a question to answer it. Approve or reject requests with their buttons.",
		]
	else:
		lines.append(f"Ask me a work question in plain words. If the playbook has no answer, I ask {manager}.")
	return "\n".join(lines)


def _names_someone_else(user, low_text):
	"""True when the text names another member of staff."""
	names = frappe.cache.get_value("slv_manager_staff_names")
	if names is None:
		names = frappe.get_all(
			"User", filters={"enabled": 1, "user_type": "System User", "name": ["not in", ["Administrator", "Guest"]]},
			fields=["name", "first_name", "full_name"], limit=0,
		)
		names = [dict(n) for n in names]
		frappe.cache.set_value("slv_manager_staff_names", names, expires_in_sec=600)
	mine = {w for w in re.findall(r"[a-z]+", (core.full_name(user) or "").lower())}
	for row in names:
		if row["name"] == user:
			continue
		for candidate in {(row.get("first_name") or "").strip().lower(), (row.get("full_name") or "").strip().lower()}:
			if len(candidate) < 3 or candidate in mine:
				continue
			if re.search(r"(?<![a-z])" + re.escape(candidate) + r"(?![a-z])", low_text):
				return True
	return bool(re.search(r"\b(everyone|every\s?body|whole\s+team|all\s+staff|other(s|\s+people|\s+staff)?('s)?|team('s)?)\b",
		low_text) and re.search(r"\b(salary|salaries|hours?|timesheets?|rating|performance|pay)\b", low_text))


def _note_on_task(user, task, text, kind="Update"):
	ok, refusal, _status = actions.gate(user, task)
	if not ok and _status not in ("Completed", "Cancelled"):
		_say(user, refusal)
		core.audit("Note refused", user=user, detail=refusal, result="Refused")
		return "refused: not assigned"
	try:
		actions.add_note(user, task, text, kind)
	except Exception as e:
		frappe.db.rollback()
		reason = actions.plain_error(e)
		_say(user, f"I could not save your note on [{task}]: {reason}. Please add it in the ERP.", task=task)
		core.audit("Note failed", user=user, task=task, detail=reason, result="Failed")
		return "failed: " + reason
	_say(user, f"Noted on [{task}].", task=task)
	core.audit("Note added", user=user, task=task, detail=text)
	return "note saved"


def _on_prompt_reply(user, prompt, text):
	task = prompt.task
	manager = core.manager_name()
	ok, refusal, _status = actions.gate(user, task)
	if not ok:
		outbox.close_prompt(prompt.name)
		_say(user, refusal)
		return "refused: " + refusal[:60]

	if prompt.expects == "Blocker":
		actions.add_note(user, task, text, "Blocked")
		outbox.close_prompt(prompt.name)
		core.audit("Blocker reported", user=user, task=task, detail=text)
		return "blocker: " + questions.handle(user, text, task=task, kind="Blocker")

	if prompt.expects == "More time":
		new_date = find_date(text)
		if not new_date:
			_say(user, "I could not find a date in that. Reply with the date and the reason, like: 30-12-2026, "
				"papers not received yet.", task=task)
			return "more time: no date found"
		if new_date <= getdate(today()):
			_say(user, "That date is not in the future. Reply with a later date and the reason.", task=task)
			return "more time: date not in the future"
		row = frappe.db.get_value("Task", task, ["subject", "exp_end_date"], as_dict=True)
		old = formatdate(row.exp_end_date, "dd-MM-yyyy") if row.exp_end_date else "no due date"
		new = formatdate(new_date, "dd-MM-yyyy")
		actions.add_note(user, task, text, "More time asked")
		outbox.close_prompt(prompt.name)
		approvals.request(
			"Change deadline",
			f"{core.full_name(user)} asks to move [{task}] {row.subject or ''} from {old} to {new}.",
			task=task, requested_by=user, reason=text, payload={"new_date": str(new_date), "old_date": str(row.exp_end_date or "")},
		)
		_say(user, f"I have asked {manager} to move [{task}] from {old} to {new}. Until he decides, the due date "
			"stays as it is.", task=task)
		core.audit("Asked for more time", user=user, task=task, detail=f"{old} to {new}: {text}")
		return "more time requested"

	outbox.close_prompt(prompt.name)
	return _note_on_task(user, task, text)


# ── Files ─────────────────────────────────────────────────────────────────────


def _file_info(message):
	stamp = now_datetime().strftime("%Y%m%d_%H%M%S")
	if message.get("document"):
		d = message["document"]
		return {"file_id": d.get("file_id"), "name": d.get("file_name") or f"document_{stamp}", "size": d.get("file_size"),
			"what": "document"}
	if message.get("photo"):
		best = sorted(message["photo"], key=lambda p: p.get("file_size") or 0)[-1]
		return {"file_id": best.get("file_id"), "name": f"photo_{stamp}.jpg", "size": best.get("file_size"), "what": "photo"}
	if message.get("voice"):
		v = message["voice"]
		return {"file_id": v.get("file_id"), "name": f"voice_{stamp}.ogg", "size": v.get("file_size"), "what": "voice note"}
	if message.get("audio"):
		a = message["audio"]
		return {"file_id": a.get("file_id"), "name": a.get("file_name") or f"audio_{stamp}.mp3", "size": a.get("file_size"),
			"what": "audio file"}
	if message.get("video"):
		v = message["video"]
		return {"file_id": v.get("file_id"), "name": v.get("file_name") or f"video_{stamp}.mp4", "size": v.get("file_size"),
			"what": "video"}
	if message.get("video_note"):
		v = message["video_note"]
		return {"file_id": v.get("file_id"), "name": f"video_{stamp}.mp4", "size": v.get("file_size"), "what": "video"}
	return None


def _on_file(user, update, message, info, reply_task, text):
	task = reply_task
	if not task:
		named = _task_in(text)
		if named and actions.ever_assigned(user, named):
			task = named
	if not task:
		prompt = outbox.latest_open_prompt(user)
		task = prompt.task if prompt else None
	if task:
		return _save_file(user, task, info, text)
	tasks = actions.my_tasks(user)[:8]
	if not tasks:
		_say(user, "You have no open tasks to attach this to. Please upload it in the ERP.", kind="Info")
		return "file: no open task"
	buttons = [[[f"{t.name}  {(t.subject or '')[:28]}", f"att|{update.get('update_id')}|{t.name}"]] for t in tasks]
	outbox.send(user, f"Which task is this {info['what']} for?", kind="Prompt", buttons=buttons)
	return "file: asked which task"


def _attach_pending(user, chat, update_id, task, message_id):
	row = frappe.db.get_value("Telegram Update", str(update_id), ["chat_id", "payload"], as_dict=True)
	if not row or str(row.chat_id) != str(chat):
		return "refused: file not found for this chat"
	message = (json.loads(row.payload or "{}").get("message")) or {}
	info = _file_info(message)
	if not info:
		return "ignored: no file in that message"
	telegram.clear_buttons(chat, message_id)
	return _save_file(user, task, info, str(message.get("caption") or "").strip())


def _save_file(user, task, info, text):
	ok, refusal, _status = actions.gate(user, task)
	if not ok:
		_say(user, refusal)
		core.audit("File refused", user=user, detail=refusal, result="Refused")
		return "refused: file for a task not theirs"
	if cint(info.get("size")) > telegram.MAX_FILE_BYTES:
		_say(user, f"That {info['what']} is larger than 20 MB, which is the most I can fetch from Telegram. Please "
			"upload it in the ERP.", task=task)
		return "file too large"
	try:
		content, _path = telegram.download_file(info["file_id"])
		actions.attach_file(user, task, info["name"], content)
		note = f"{info['what'].capitalize()} saved: {info['name']}" + (f". Note: {text}" if text else "")
		actions.add_note(user, task, note, "File")
	except Exception as e:
		frappe.db.rollback()
		reason = actions.plain_error(e)
		_say(user, f"I could not save that {info['what']} on [{task}]: {reason}. Please upload it in the ERP.", task=task)
		core.audit("File failed", user=user, task=task, detail=reason, result="Failed")
		return "failed: " + reason
	extra = ""
	if info["what"] == "voice note":
		extra = " I cannot listen to voice notes, so add a line of text if something needs action."
	_say(user, f"Saved your {info['what']} to [{task}] as a private file.{extra}", task=task)
	core.audit("File saved", user=user, task=task, detail=info["name"])
	return "file saved"


# ── Dates typed by people ─────────────────────────────────────────────────────


def find_date(text):
	"""The first date in a line of text, read the Indian way (day first). None when there is no date."""
	low = (text or "").lower()
	base = getdate(today())

	def build(day, month, year=None):
		year_given = bool(year)
		try:
			year = int(year) if year else base.year
			if year < 100:
				year += 2000
			result = datetime.date(year, int(month), int(day))
			if not year_given and result < base:
				result = datetime.date(base.year + 1, int(month), int(day))
		except (ValueError, TypeError):
			return None
		return result

	m = re.search(r"(?<!\d)(\d{1,2})[-/.](\d{1,2})(?:[-/.](\d{2,4}))?(?!\d)", low)
	if m:
		return build(m.group(1), m.group(2), m.group(3))
	names = "|".join(MONTHS)
	m = re.search(rf"(?<!\d)(\d{{1,2}})(?:st|nd|rd|th)?\s+({names})[a-z]*\.?,?(?:\s+(\d{{4}}))?", low)
	if m:
		return build(m.group(1), MONTHS[m.group(2)], m.group(3))
	m = re.search(rf"\b({names})[a-z]*\.?\s+(\d{{1,2}})(?:st|nd|rd|th)?(?:,?\s+(\d{{4}}))?", low)
	if m:
		return build(m.group(2), MONTHS[m.group(1)], m.group(3))
	if "day after tomorrow" in low:
		return add_days(base, 2)
	if re.search(r"\btomorrow\b", low):
		return add_days(base, 1)
	m = re.search(r"\b(\d{1,2})\s+(?:more\s+)?(?:working\s+)?days?\b", low)
	if m:
		return add_days(base, int(m.group(1)))
	m = re.search(r"\b(a|one|two|2|three|3)\s+weeks?\b", low)
	if m:
		return add_days(base, 7 * {"a": 1, "one": 1, "two": 2, "2": 2, "three": 3, "3": 3}[m.group(1)])
	for index, name in enumerate(WEEKDAYS):
		if re.search(rf"\b{name}\b", low):
			ahead = (index - base.weekday()) % 7 or 7
			return add_days(base, ahead)
	return None
