"""The fixed rules that run the day: order of work, the morning plan, follow-ups and the evening report.

Nothing here needs an AI model. When the manager's agent has prepared a plan and he has
released it, that plan is used; otherwise these rules decide.
"""

import json

import frappe
from frappe.utils import add_days, cint, flt, formatdate, getdate, now_datetime, today

from office_customizations.office_customisation.manager import actions, approvals, core, outbox, playbook, questions

PRIORITY_POINTS = {"Urgent": 40, "High": 25, "Medium": 10, "Low": 0}
TASK_BUTTONS = lambda task: [  # noqa: E731
	[["Done", f"done|{task}"], ["Working", f"working|{task}"]],
	[["Blocked", f"blocked|{task}"], ["Need more time", f"time|{task}"]],
]


def task_card_text(task, prefix=""):
	return f"{prefix}[{task.name}] {task.subject or ''}\nStatus: {task.status}, {actions.due_text(task.exp_end_date)}"


def rank_tasks(user):
	"""The person's open tasks in the order to do them, each with the reason for its place."""
	ranked = []
	stuck_days = cint(core.setting("stuck_after_days")) or 3
	for task in actions.my_tasks(user):
		score, reasons = 0, []
		waiting = task.status == "Pending Review"
		if task.exp_end_date:
			days = (getdate(task.exp_end_date) - getdate(today())).days
			if days < 0:
				score += 100 + min(-days, 30) * 2
				reasons.append(f"overdue by {-days} day{'s' if days != -1 else ''}")
			elif days == 0:
				score += 80
				reasons.append("due today")
			elif days == 1:
				score += 50
				reasons.append("due tomorrow")
			elif days <= 7:
				score += 30 - days * 2
				reasons.append(f"due in {days} days")
			else:
				reasons.append(f"due {formatdate(task.exp_end_date, 'dd-MM-yyyy')}")
		else:
			reasons.append("no due date")
		score += PRIORITY_POINTS.get(task.priority or "Medium", 10)
		if task.priority in ("Urgent", "High"):
			reasons.append(f"{task.priority.lower()} priority")
		weight, title = playbook.priority_boost(task)
		if weight:
			score += weight * 8
			reasons.append(f"{core.manager_name()}'s priority: {title}")
		idle = (getdate(today()) - getdate(task.modified)).days
		stuck = task.status == "Working" and idle >= stuck_days
		if task.status == "Working":
			score += 5
			if stuck:
				reasons.append(f"no update for {idle} days")
		ranked.append(frappe._dict(
			name=task.name, subject=task.subject, status=task.status, priority=task.priority,
			exp_end_date=task.exp_end_date, project=task.project, type=task.type, modified=task.modified,
			score=-1 if waiting else score, reason=", ".join(reasons), waiting=waiting, stuck=stuck,
			due_or_late=bool(task.exp_end_date and getdate(task.exp_end_date) <= getdate(today())),
		))
	ranked.sort(key=lambda t: (-t.score, str(t.exp_end_date or "9999")))
	return ranked


# ── Morning plan ──────────────────────────────────────────────────────────────


def _released_agent_plan(user, date):
	"""The agent's plan for this person and day, if the manager has released it."""
	name = frappe.db.get_value(
		"Manager Message",
		{"user": user, "kind": "Plan", "source": "Agent", "batch": f"agentplan-{date}", "status": "Draft",
			"reason": "released"},
		"name",
	)
	return frappe.get_doc("Manager Message", name) if name else None


def plan_lines(user, order=None, note=None):
	"""Text of the plan. `order` is a list of {task, reason}; tasks the person no longer has are dropped."""
	ranked = rank_tasks(user)
	by_name = {t.name: t for t in ranked}
	active = [t for t in ranked if not t.waiting]
	if order:
		chosen, seen = [], set()
		for item in order:
			task = by_name.get(item.get("task"))
			if task and not task.waiting and task.name not in seen:
				task.reason = (item.get("reason") or task.reason)[:200]
				chosen.append(task)
				seen.add(task.name)
		active = chosen + [t for t in active if t.name not in seen]
	limit = cint(core.setting("max_tasks_per_plan")) or 10
	lines = []
	for i, task in enumerate(active[:limit], 1):
		lines.append(f"{i}. [{task.name}] {task.subject or ''}\n   Why now: {task.reason}")
	if len(active) > limit:
		lines.append(f"...and {len(active) - limit} more. Send /tasks to see all.")
	waiting = [t for t in ranked if t.waiting]
	if waiting:
		lines.append("Waiting for review, nothing for you to do: " + ", ".join(f"[{t.name}]" for t in waiting))
	if note:
		lines.append(str(note)[:600])
	return active[:limit], lines


def send_plan(user, heading=None, batch=None, initiated=True):
	"""Send today's plan to one person. Returns how many task cards went out."""
	date = today()
	batch = batch or f"plan-{date}"
	agent_plan = _released_agent_plan(user, date) if core.agent_on() else None
	order = note = None
	source, model = "Rule", None
	if agent_plan:
		try:
			data = json.loads(agent_plan.buttons or "{}")
			order, note = data.get("order"), data.get("note")
			source, model = "Agent", agent_plan.model
		except Exception:
			order = note = None
	active, lines = plan_lines(user, order, note)
	name = core.first_name(user)
	if not active:
		if initiated:
			return 0
		outbox.send(user, "You have no open tasks assigned in the ERP right now.", kind="Info", batch=batch)
		return 0
	heading = heading or f"Good morning {name}. Your plan for today, in this order:"
	body = heading + "\n\n" + "\n".join(lines) + "\n\nTap a button under a task below, or reply to it with your update."
	first = outbox.send(user, body, kind="Plan", source=source, model=model, batch=batch, initiated=initiated)
	if first.status != "Sent":
		return 0
	if agent_plan:
		frappe.db.set_value("Manager Message", agent_plan.name, {"status": "Sent", "reason": "used for the plan",
			"sent_at": now_datetime()})
	sent = 0
	for task in active:
		card = outbox.send(user, task_card_text(task), kind="Task card", task=task.name,
			buttons=TASK_BUTTONS(task.name), batch=batch, initiated=initiated)
		if card.status == "Sent":
			sent += 1
	core.audit("Plan sent", user=user, source="Scheduler" if initiated else "Telegram",
		detail=f"{sent} task card(s); written by {source.lower()}", model=model)
	return sent


def run_plan():
	if not core.is_working_day():
		return 0
	total = 0
	for person in core.bot_people():
		total += send_plan(person.user)
	return total


# ── Follow-up ─────────────────────────────────────────────────────────────────


def _acted_since(user, task, since):
	return bool(frappe.db.exists(
		"Manager Audit Log",
		{"user": user, "task": task, "source": "Telegram", "result": "OK", "creation": [">=", since]},
	))


def run_followup():
	"""Chase only what is due or stuck, and only where nothing has come back today."""
	if not core.is_working_day():
		return 0
	day_start = today() + " 00:00:00"
	total = 0
	for person in core.bot_people():
		batch = f"followup-{today()}"
		before = total
		for task in rank_tasks(person.user):
			if task.waiting or not (task.due_or_late or task.stuck):
				continue
			if _acted_since(person.user, task.name, day_start):
				continue
			prefix = "No update yet on this one. "
			if task.stuck and not task.due_or_late:
				prefix = "This has been Working without an update. Where does it stand? "
			card = outbox.send(person.user, task_card_text(task, prefix), kind="Follow-up", task=task.name,
				buttons=TASK_BUTTONS(task.name), batch=batch, initiated=True)
			if card.status == "Sent":
				total += 1
		if total > before:
			core.audit("Follow-up sent", user=person.user, source="Scheduler", detail=f"{total - before} task(s)")
	return total


# ── Day picture and evening report ────────────────────────────────────────────


def day_picture(date=None):
	"""What happened today for each person on the bot. Used by the report and by the agent's brief."""
	date = date or today()
	start, end = f"{date} 00:00:00", f"{date} 23:59:59"
	std = flt(core.setting("std_hours")) or 8
	monday, days_so_far = core.working_days_so_far_this_week(date)
	people = []
	for person in core.bot_people():
		user = person.user
		ranked = rank_tasks(user)
		log = frappe.get_all(
			"Manager Audit Log",
			filters={"user": user, "source": "Telegram", "creation": ["between", [start, end]]},
			fields=["action", "task", "result", "detail"],
			order_by="creation asc",
			limit=0,
		)
		moved = [f"{r.action}: [{r.task}]" for r in log if r.result == "OK" and r.task
			and r.action in ("Completed", "Sent for review", "Set to Working", "Note added", "File saved",
				"Asked for more time", "Blocker reported")]
		skipped = frappe.get_all(
			"Manager Message",
			filters={"user": user, "status": "Skipped", "creation": ["between", [start, end]]},
			fields=["reason"], limit=0,
		)
		reasons = {}
		for row in skipped:
			reasons[row.reason or "not stated"] = reasons.get(row.reason or "not stated", 0) + 1
		chased = frappe.get_all(
			"Manager Message",
			filters={"user": user, "kind": ["in", ["Task card", "Follow-up"]], "status": "Sent",
				"sent_at": ["between", [start, end]]},
			pluck="task", limit=0,
		)
		no_reply = sorted({t for t in chased if t and not _acted_since(user, t, start)
			and frappe.db.get_value("Task", t, "status") in core.ACTIVE_STATES})
		hours_today = core.hours_logged(user, date, date)
		hours_week = core.hours_logged(user, monday, date)
		people.append(frappe._dict(
			user=user, name=person.user_full_name or core.full_name(user), on_leave=core.on_leave(user, date),
			tasks=ranked, moved=moved, no_reply=no_reply, skipped=reasons,
			hours_today=hours_today, hours_week=hours_week, std_hours=std,
			week_capacity=days_so_far * std,
			open_count=len([t for t in ranked if not t.waiting]),
			overdue_count=len([t for t in ranked if t.exp_end_date and getdate(t.exp_end_date) < getdate(date)
				and not t.waiting]),
		))
	return people


def report_text(date=None, agent_note=None):
	date = date or today()
	lines = [f"{core.bot_name()}: report for {formatdate(date, 'dd-MM-yyyy')}"]
	if agent_note:
		lines += ["", "Your agent's note:", agent_note]
	people = day_picture(date)
	if not people:
		lines += ["", "Nobody is linked to the bot yet."]
	for p in people:
		lines.append("")
		lines.append(p.name + (" (on leave today)" if p.on_leave else ""))
		lines.append("What moved: " + ("; ".join(p.moved) if p.moved else "nothing recorded through the bot"))
		stuck = []
		if p.no_reply:
			stuck.append("no reply on " + ", ".join(f"[{t}]" for t in p.no_reply))
		blockers = frappe.get_all("Manager Question", filters={"user": p.user, "status": "Open"},
			fields=["kind", "task"], limit=0)
		if blockers:
			stuck.append(f"{len(blockers)} question(s) or blocker(s) waiting for you")
		lines.append("What is stuck: " + ("; ".join(stuck) if stuck else "nothing"))
		lines.append(f"Open tasks: {p.open_count}, of which overdue: {p.overdue_count}")
		used = int(round(p.hours_week * 100.0 / p.week_capacity)) if p.week_capacity else 0
		lines.append(
			f"Hours today: {p.hours_today:g} of {p.std_hours:g}. This week: {p.hours_week:g} of "
			f"{p.week_capacity:g} ({used}%)."
		)
		if p.skipped:
			lines.append("Messages I held back: " + ", ".join(f"{n} ({r})" for r, n in p.skipped.items()))
	waiting = approvals.pending()
	open_q = questions.open_questions()
	lines.append("")
	lines.append(f"Waiting for you: {len(waiting)} decision(s), {len(open_q)} question(s).")
	if waiting:
		lines.append("The decisions follow, each with its buttons.")
	return "\n".join(lines)


def run_report():
	manager = core.manager_user()
	if not manager or not core.is_working_day():
		return 0
	batch = f"report-{today()}"
	note_name = frappe.db.get_value(
		"Manager Message", {"kind": "Report", "source": "Agent", "batch": f"agentnote-{today()}", "status": "Draft"},
		"name",
	)
	note = frappe.db.get_value("Manager Message", note_name, "text") if note_name and core.agent_on() else None
	msg = outbox.send(manager, report_text(agent_note=note), kind="Report", batch=batch, initiated=True, wait=True)
	if note_name:
		frappe.db.set_value("Manager Message", note_name, {"status": "Sent", "reason": "included in the report",
			"sent_at": now_datetime()})
	if msg.status != "Sent":
		return 0
	for row in approvals.pending():
		approvals.notify(frappe.get_doc("Manager Approval", row.name))
	core.audit("Evening report sent", user=manager, source="Scheduler")
	return 1
