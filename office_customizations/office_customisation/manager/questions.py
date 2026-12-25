"""Questions and blockers. The playbook answers what it can; the rest goes to the manager, never guessed."""

import frappe
from frappe.utils import now_datetime

from office_customizations.office_customisation.manager import approvals, core, outbox, playbook, telegram


def _task_label(task):
	if not task:
		return ""
	return f"[{task}] {frappe.db.get_value('Task', task, 'subject') or ''}".strip()


def _new(user, text, task, kind):
	doc = frappe.new_doc("Manager Question")
	doc.user = user
	doc.kind = kind
	doc.task = task
	doc.question = text
	doc.flags.ignore_links = True
	doc.flags.from_bot = True
	doc.insert(ignore_permissions=True)
	return doc


def handle(user, text, task=None, kind="Question"):
	"""A staff member asked something or reported a blocker. Returns the outcome as a short word."""
	manager = core.manager_name()
	if playbook.must_ask_manager(text):
		question = _new(user, text, task, kind)
		forward(question)
		outbox.send(user, f"This is one {manager} decides himself, so I have passed it to him. I'll send you his reply.",
			kind="Acknowledgement", task=task, question=question.name)
		return "escalated"

	matches = playbook.search(text)
	best = matches[0] if matches and matches[0].confident else None
	question = _new(user, text, task, kind)
	if best:
		frappe.db.set_value("Manager Question", question.name, "playbook_match", best.name)
		ask = "Does this unblock you?" if kind == "Blocker" else "Does this answer it?"
		outbox.send(
			user,
			f"From {manager}'s playbook, \"{best.title}\":\n{best.content}\n\n{ask}",
			kind="Answer", task=task, question=question.name,
			buttons=[[["Yes", f"q|{question.name}|ok"], [f"No, ask {manager}", f"q|{question.name}|ask"]]],
		)
		core.audit("Answered from playbook", user=user, task=task, detail=f"{best.name}: {best.title}",
			ref=("Manager Question", question.name))
		return "answered from playbook"

	forward(question)
	what = "this blocker" if kind == "Blocker" else "this"
	outbox.send(
		user,
		f"I don't have an answer to {what} in {manager}'s playbook or the ERP, so I have asked him. I'll send you his reply.",
		kind="Acknowledgement", task=task, question=question.name,
	)
	return "escalated"


def forward(question):
	"""Send the question to the manager. He answers by replying to that message."""
	manager_user = core.manager_user()
	if not manager_user:
		return
	who = core.full_name(question.user)
	head = "Blocker" if question.kind == "Blocker" else "Question"
	lines = [f"{head} from {who}" + (f" on {_task_label(question.task)}" if question.task else "") + ":", question.question]
	if question.playbook_match:
		title = frappe.db.get_value("Manager Playbook", question.playbook_match, "title")
		lines.append(f"(I offered the playbook entry \"{title}\". It did not settle it.)")
	else:
		lines.append("(Nothing in the playbook matched.)")
	lines.append("Reply to this message with your answer and I'll pass it on.")
	msg = outbox.send(manager_user, "\n".join(lines), kind="Question to manager", task=question.task,
		question=question.name, initiated=True, wait=True, batch=f"question-{question.name}")
	if msg.tg_message_id:
		frappe.db.set_value("Manager Question", question.name, "manager_tg_message_id", msg.tg_message_id)
	core.audit("Asked the manager", user=question.user, task=question.task, detail=question.question,
		ref=("Manager Question", question.name))


def playbook_feedback(name, user, helped):
	"""The person tapped Yes or No under a playbook answer."""
	question = frappe.get_doc("Manager Question", name)
	if question.user != user or question.status != "Open":
		return "This one is already closed."
	question.flags.from_bot = True
	question.flags.ignore_links = True
	if helped:
		question.status = "Closed"
		question.save(ignore_permissions=True)
		core.audit("Playbook answer accepted", user=user, task=question.task, ref=("Manager Question", name))
		return "Good. Carry on."
	forward(question)
	core.audit("Playbook answer not enough", user=user, task=question.task, ref=("Manager Question", name))
	return f"I have asked {core.manager_name()}. I'll send you his reply."


def deliver_answer(name, answer, by_user, already_saved=False, source="Telegram"):
	"""Give the manager's answer to the person, note it on the task, and offer to keep it in the playbook."""
	if by_user != core.manager_user():
		return "Only the manager can answer this."
	question = frappe.get_doc("Manager Question", name)
	if question.status != "Open" and not already_saved:
		return "This question was already answered."
	answer = (answer or "").strip()
	if not answer:
		return "The answer was empty, so nothing was sent."
	if not already_saved:
		question.answer = answer
	question.status = "Answered"
	question.answered_by = by_user
	question.answered_on = now_datetime()
	question.flags.from_bot = True
	question.flags.ignore_links = True
	if already_saved:
		frappe.db.set_value("Manager Question", name, {
			"status": "Answered", "answered_by": by_user, "answered_on": question.answered_on,
		})
	else:
		question.save(ignore_permissions=True)

	manager = core.manager_name()
	about = f" on {_task_label(question.task)}" if question.task else ""
	outbox.send(question.user, f"{manager}'s answer{about}:\n{answer}", kind="Answer", task=question.task,
		question=name, source="Manager", initiated=True, wait=True, batch=f"answer-{name}")
	if question.task:
		try:
			with core.run_as(by_user):
				frappe.get_doc("Task", question.task).add_comment(
					"Comment", f"Answer to {core.full_name(question.user)} via Telegram: {answer}"
				)
		except Exception:
			frappe.log_error(frappe.get_traceback(), "SLV Manager: could not note the answer on the task")
	core.audit("Manager answered", user=by_user, source=source, task=question.task, detail=answer,
		ref=("Manager Question", name))

	outbox.send(
		by_user,
		f"Sent to {core.full_name(question.user)}. Keep this answer in the playbook, so I can give it next time?",
		kind="Info", question=name,
		buttons=[[["Save to playbook", f"pb|{name}|save"], ["No", f"pb|{name}|no"]]],
	)
	return "sent"


def save_to_playbook(name, by_user):
	"""The manager approved keeping his answer. Only then is the playbook changed."""
	if by_user != core.manager_user():
		return "Only the manager can change the playbook."
	question = frappe.get_doc("Manager Question", name)
	if question.saved_to_playbook:
		return "Already saved."
	if not (question.answer or "").strip():
		return "There is no answer to save."
	keywords = ", ".join(playbook.suggest_keywords(question.question))
	with core.run_as(by_user):
		entry = frappe.new_doc("Manager Playbook")
		entry.title = question.question.strip().split("\n")[0][:120]
		entry.category = "Standard answer"
		entry.keywords = keywords
		entry.content = question.answer
		entry.source = "Saved from my answer"
		entry.source_question = name
		entry.approved_by = by_user
		entry.approved_on = now_datetime()
		entry.flags.ignore_links = True
		entry.insert()
	frappe.db.set_value("Manager Question", name, "saved_to_playbook", entry.name)
	core.audit("Saved answer to playbook", user=by_user, detail=entry.title, ref=("Manager Playbook", entry.name))
	return (
		f"Saved as {entry.name}. It will come up for these words: {keywords or 'none yet'}. "
		"You can edit the words in the ERP under Manager Playbook."
	)


def use_drafted_answer(name, by_user):
	"""The manager tapped 'Send this answer' under an answer his agent drafted."""
	draft = frappe.db.get_value("Manager Question", name, "suggested_answer")
	if not draft:
		return "There is no drafted answer."
	return deliver_answer(name, draft, by_user)


def open_questions():
	return frappe.get_all(
		"Manager Question",
		filters={"status": "Open"},
		fields=["name", "user", "kind", "task", "question", "playbook_match", "suggested_answer", "creation",
			"manager_tg_message_id"],
		order_by="creation asc",
		limit=0,
	)
