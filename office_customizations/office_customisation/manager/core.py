"""Shared helpers for the manager bot: settings, people, working calendar, audit trail."""

from contextlib import contextmanager

import frappe
from frappe.utils import add_days, cint, flt, get_time, getdate, now_datetime, today

SETTINGS = "SLV Manager Settings"
OPEN_STATES = ("Open", "Working", "Pending Review", "Overdue")
ACTIVE_STATES = ("Open", "Working", "Overdue")


# ── Settings ──────────────────────────────────────────────────────────────────


def settings():
	return frappe.get_single(SETTINGS)


def setting(fieldname):
	return frappe.db.get_single_value(SETTINGS, fieldname)


def bot_on():
	return bool(cint(setting("enabled")))


def agent_on():
	return bot_on() and bool(cint(setting("agent_enabled")))


def manager_user():
	return setting("manager_user")


def manager_name():
	return setting("manager_short_name") or "the manager"


def bot_name():
	return setting("bot_name") or "the office assistant"


def bot_token():
	return frappe.get_single("SLV Notification Settings").get_password(
		"telegram_bot_token", raise_exception=False
	)


# ── People ────────────────────────────────────────────────────────────────────


def pref_for_chat(chat_id):
	"""The one enabled person linked to this Telegram chat, or None."""
	if not chat_id:
		return None
	rows = frappe.get_all(
		"Notification Preference",
		filters={"telegram_chat_id": str(chat_id), "enabled": 1},
		fields=["name", "user", "user_full_name", "telegram_chat_id"],
		limit=2,
	)
	if len(rows) != 1:
		return None
	if not cint(frappe.db.get_value("User", rows[0].user, "enabled")):
		return None
	return rows[0]


def chat_for_user(user):
	return frappe.db.get_value("Notification Preference", {"user": user, "enabled": 1}, "telegram_chat_id")


def bot_people(include_manager=False):
	"""People linked to the bot. The manager is left out unless asked for."""
	rows = frappe.get_all(
		"Notification Preference",
		filters={"enabled": 1, "telegram_chat_id": ["is", "set"]},
		fields=["user", "user_full_name", "telegram_chat_id"],
		order_by="user_full_name asc",
	)
	manager = manager_user()
	out = []
	for row in rows:
		if not include_manager and row.user == manager:
			continue
		if cint(frappe.db.get_value("User", row.user, "enabled")):
			out.append(row)
	return out


def full_name(user):
	return frappe.db.get_value("User", user, "full_name") or user


def first_name(user):
	return (frappe.db.get_value("User", user, "first_name") or full_name(user)).strip().split(" ")[0]


@contextmanager
def run_as(user):
	"""Act with this person's own ERP permissions, then put the session user back."""
	previous = frappe.session.user
	frappe.set_user(user)
	try:
		yield
	finally:
		frappe.set_user(previous)


# ── Working calendar ──────────────────────────────────────────────────────────


def is_working_day(date=None):
	day = getdate(date or today())
	mode = setting("work_days") or "Monday to Saturday"
	if mode == "Monday to Friday" and day.weekday() > 4:
		return False
	if mode == "Monday to Saturday" and day.weekday() > 5:
		return False
	holiday_list = setting("holiday_list")
	if holiday_list and frappe.db.exists("Holiday", {"parent": holiday_list, "holiday_date": day}):
		return False
	return True


def on_leave(user, date=None):
	day = getdate(date or today())
	return bool(
		frappe.db.exists("Staff Leave", {"user": user, "from_date": ["<=", day], "to_date": [">=", day]})
	)


def in_quiet_hours(user):
	"""Quiet hours come from the existing notification settings, with the person's own override."""
	nset = frappe.get_single("SLV Notification Settings")
	if not cint(nset.quiet_hours_enabled):
		return False
	start, end = nset.quiet_hours_start, nset.quiet_hours_end
	pref = frappe.db.get_value(
		"Notification Preference",
		{"user": user},
		["override_quiet_hours", "quiet_hours_start", "quiet_hours_end"],
		as_dict=True,
	)
	if pref and cint(pref.override_quiet_hours) and pref.quiet_hours_start and pref.quiet_hours_end:
		start, end = pref.quiet_hours_start, pref.quiet_hours_end
	if not start or not end:
		return False
	start, end, now = get_time(start), get_time(end), now_datetime().time()
	if start > end:
		return now >= start or now < end
	return start <= now < end


def working_days_so_far_this_week(date=None):
	day = getdate(date or today())
	monday = add_days(day, -day.weekday())
	count = 0
	for offset in range(day.weekday() + 1):
		if is_working_day(add_days(monday, offset)):
			count += 1
	return monday, count


def hours_logged(user, from_date, to_date):
	"""Hours in the person's own draft and submitted timesheets."""
	employee = frappe.db.get_value("Employee", {"user_id": user}, "name")
	if not employee:
		return 0.0
	rows = frappe.get_all(
		"Timesheet",
		filters={"employee": employee, "docstatus": ["<", 2], "start_date": ["between", [from_date, to_date]]},
		fields=["total_hours"],
	)
	return flt(sum(flt(r.total_hours) for r in rows), 2)


# ── Audit trail ───────────────────────────────────────────────────────────────


def audit(action, user=None, source="Telegram", task=None, detail=None, result="OK", model=None, ref=None):
	"""Record what happened. Never lets a logging problem break the action itself."""
	try:
		doc = frappe.new_doc("Manager Audit Log")
		doc.user = user
		doc.source = source
		doc.action = str(action)[:140]
		doc.task = task if task and frappe.db.exists("Task", task) else None
		doc.detail = str(detail)[:4000] if detail else None
		doc.result = result
		doc.model = str(model)[:140] if model else None
		if ref:
			doc.reference_doctype, doc.reference_name = ref
		doc.flags.ignore_links = True
		doc.insert(ignore_permissions=True)
	except Exception:
		frappe.log_error(frappe.get_traceback(), "SLV Manager: audit log failed")
