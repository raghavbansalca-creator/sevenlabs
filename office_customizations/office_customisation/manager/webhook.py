"""The one address Telegram calls. It checks the secret, stores the update once, and hands it to a background job."""

import hmac
import json

import frappe

from office_customizations.office_customisation.manager import core, privacy


def _chat_and_kind(update):
	if update.get("callback_query"):
		message = update["callback_query"].get("message") or {}
		return str((message.get("chat") or {}).get("id") or ""), "button"
	if update.get("message"):
		message = update["message"]
		kind = "text"
		for key in ("photo", "document", "voice", "audio", "video", "video_note"):
			if message.get(key):
				kind = key
				break
		return str((message.get("chat") or {}).get("id") or ""), kind
	return "", "other"


def _mask_update(update):
	"""Mask sensitive details in what the person typed, before anything is stored."""
	message = update.get("message")
	if not isinstance(message, dict):
		return update
	found = []
	for key in ("text", "caption"):
		if message.get(key):
			message[key], kinds = privacy.mask_sensitive(str(message[key]))
			found += kinds
	reply = message.get("reply_to_message")
	if isinstance(reply, dict):
		# only the id and our own text are needed from the message being replied to
		message["reply_to_message"] = {
			"message_id": reply.get("message_id"),
			"text": privacy.mask_sensitive(str(reply.get("text") or ""))[0][:300],
		}
	if found:
		message["_masked"] = sorted(set(found))
	return update


@frappe.whitelist(allow_guest=True, methods=["POST"])
def telegram():
	secret = core.settings().get_password("webhook_secret", raise_exception=False) or ""
	header = frappe.get_request_header("X-Telegram-Bot-Api-Secret-Token") or ""
	if not secret or not hmac.compare_digest(str(header), str(secret)):
		frappe.local.response.http_status_code = 403
		return {"ok": False}

	update = frappe.request.get_json(silent=True) or {}
	update_id = update.get("update_id")
	if not isinstance(update, dict) or update_id is None:
		return {"ok": True, "ignored": "no update id"}
	update_id = str(update_id)[:60]

	if frappe.db.exists("Telegram Update", update_id):
		return {"ok": True, "duplicate": True}

	chat_id, kind = _chat_and_kind(update)
	doc = frappe.new_doc("Telegram Update")
	doc.update_id = update_id
	doc.chat_id = chat_id
	doc.kind = kind
	doc.status = "Queued" if core.bot_on() else "Ignored"
	doc.payload = json.dumps(_mask_update(update))
	try:
		doc.insert(ignore_permissions=True)
	except (frappe.DuplicateEntryError, frappe.UniqueValidationError):
		frappe.db.rollback()
		return {"ok": True, "duplicate": True}
	frappe.db.commit()

	if doc.status == "Queued":
		frappe.enqueue(
			"office_customizations.office_customisation.manager.processor.process_update",
			queue="short",
			update_name=doc.name,
			job_id=f"slv_tg_update_{doc.name}",
			deduplicate=True,
		)
	return {"ok": True}
