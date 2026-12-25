"""Set-up actions for the settings pages: link codes and the Telegram webhook. System Manager only."""

import secrets

import frappe
from frappe.utils import add_to_date, cint, now_datetime

from office_customizations.office_customisation.manager import core, telegram

CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # no 0/O or 1/I, which people mistype


@frappe.whitelist(methods=["POST"])
def create_link_code(user):
	"""A one-time code the person sends to the bot from their own Telegram. Creating a new one unlinks the old chat."""
	frappe.only_for("System Manager")
	if not frappe.db.exists("User", {"name": user, "enabled": 1}):
		frappe.throw("That user is not active.")
	name = frappe.db.get_value("Notification Preference", {"user": user}, "name")
	pref = frappe.get_doc("Notification Preference", name) if name else frappe.new_doc("Notification Preference")
	if not name:
		pref.user = user
		pref.enabled = 1
		pref.primary_channel = "Telegram"
	hours = cint(core.setting("link_code_valid_hours")) or 48
	pref.telegram_chat_id = None
	pref.telegram_link_code = "SLV-" + "".join(secrets.choice(CODE_ALPHABET) for _ in range(8))
	pref.telegram_link_code_expires = add_to_date(now_datetime(), hours=hours)
	pref.save(ignore_permissions=True)
	core.audit("Link code created", user=user, source="Console", ref=("Notification Preference", pref.name))
	return {"code": pref.telegram_link_code, "valid_hours": hours, "bot": frappe.db.get_single_value(
		"SLV Notification Settings", "telegram_bot_username")}


@frappe.whitelist(methods=["POST"])
def connect_webhook():
	"""Point the Telegram bot at this site. From this moment Telegram sends every message here."""
	frappe.only_for("System Manager")
	settings = core.settings()
	settings.save()  # makes sure a secret exists and the address is current
	result = telegram.set_webhook(settings.webhook_url, settings.get_password("webhook_secret"))
	core.audit("Webhook connected", user=frappe.session.user, source="Console", detail=str(result.get("description")),
		result="OK" if result.get("ok") else "Failed")
	return {"ok": bool(result.get("ok")), "description": result.get("description"), "url": settings.webhook_url}


@frappe.whitelist(methods=["POST"])
def disconnect_webhook():
	frappe.only_for("System Manager")
	result = telegram.delete_webhook()
	core.audit("Webhook disconnected", user=frappe.session.user, source="Console",
		result="OK" if result.get("ok") else "Failed")
	return {"ok": bool(result.get("ok")), "description": result.get("description")}


@frappe.whitelist()
def webhook_status():
	frappe.only_for("System Manager")
	info = telegram.webhook_info().get("result")
	if not isinstance(info, dict):
		info = {}
	expected = core.settings().webhook_url
	return {
		"connected_here": bool(info.get("url")) and info.get("url") == expected,
		"url": info.get("url") or None,
		"expected_url": expected,
		"pending": info.get("pending_update_count"),
		"last_error": info.get("last_error_message"),
		"last_error_date": info.get("last_error_date"),
	}


@frappe.whitelist(methods=["POST"])
def new_webhook_secret():
	"""Replace the secret. The webhook must be connected again afterwards."""
	frappe.only_for("System Manager")
	settings = core.settings()
	settings.webhook_secret = secrets.token_urlsafe(32)
	settings.save()
	core.audit("Webhook secret replaced", user=frappe.session.user, source="Console")
	return {"ok": True}
