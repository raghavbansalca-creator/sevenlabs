"""Timed jobs. The scheduler calls tick() every few minutes; each job runs once a day when its time has come."""

import json

import frappe
from frappe.utils import get_time, now_datetime, today

from office_customizations.office_customisation.manager import approvals, brain, core, outbox

LATE_LIMIT_MINUTES = 120  # a job that could not start within this window is skipped for the day

JOBS = (
	("plan", "plan_time", brain.run_plan),
	("followup", "followup_time", brain.run_followup),
	("report", "report_time", brain.run_report),
)


def tick():
	if not core.bot_on():
		return {"ran": [], "bot": "off"}
	now = now_datetime()
	date = today()
	try:
		markers = json.loads(core.setting("job_markers") or "{}")
	except Exception:
		markers = {}
	ran = []
	for job, field, run in JOBS:
		due = core.setting(field)
		if not due or markers.get(job) == date:
			continue
		due_time = get_time(due)
		minutes_late = (now.hour * 60 + now.minute) - (due_time.hour * 60 + due_time.minute)
		if minutes_late < 0:
			continue
		# mark first, so a failure half-way can never send the same thing twice
		markers[job] = date
		frappe.db.set_single_value(core.SETTINGS, "job_markers", json.dumps(markers))
		frappe.db.commit()
		if minutes_late > LATE_LIMIT_MINUTES:
			core.audit(f"Job skipped: {job}", source="Scheduler", detail=f"{minutes_late} minutes late", result="Refused")
			continue
		try:
			count = run()
			ran.append(job)
			core.audit(f"Job ran: {job}", source="Scheduler", detail=f"{count} sent")
		except Exception:
			frappe.db.rollback()
			frappe.log_error(frappe.get_traceback(), f"SLV Manager: job {job} failed")
			core.audit(f"Job failed: {job}", source="Scheduler", result="Failed")
		frappe.db.commit()
	try:
		outbox.flush()
		approvals.expire_old()
	except Exception:
		frappe.db.rollback()
		frappe.log_error(frappe.get_traceback(), "SLV Manager: tick housekeeping failed")
	frappe.db.set_single_value(core.SETTINGS, "last_tick", now)
	frappe.db.commit()
	return {"ran": ran}


@frappe.whitelist(methods=["POST"])
def run_now(job):
	"""Run one job by hand from the settings page. System Manager only."""
	frappe.only_for("System Manager")
	runners = {name: run for name, _field, run in JOBS}
	if job not in runners:
		frappe.throw("Unknown job")
	if not core.bot_on():
		frappe.throw("The manager bot is switched off.")
	count = runners[job]()
	core.audit(f"Job run by hand: {job}", user=frappe.session.user, source="Console", detail=f"{count} sent")
	return {"job": job, "sent": count}
