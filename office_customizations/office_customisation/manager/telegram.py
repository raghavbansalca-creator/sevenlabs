"""Thin Telegram Bot API client. Plain text only, so nothing a person types is read as markup."""

import frappe
import requests

from office_customizations.office_customisation.manager import core

MAX_FILE_BYTES = 20 * 1024 * 1024  # Telegram lets a bot download files up to 20 MB


def _base():
	# site_config key lets a test site point at a stand-in for Telegram
	return (frappe.conf.get("slv_telegram_api_base") or "https://api.telegram.org").rstrip("/")


def call(method, payload=None, timeout=15):
	token = core.bot_token()
	if not token:
		return {"ok": False, "description": "Bot token is not set in SLV Notification Settings"}
	try:
		resp = requests.post(f"{_base()}/bot{token}/{method}", json=payload or {}, timeout=timeout)
		data = resp.json()
		return data if isinstance(data, dict) else {"ok": False, "description": "Unexpected reply"}
	except Exception as e:
		return {"ok": False, "description": str(e)[:300].replace(token, "<token>")}


def keyboard(buttons):
	"""buttons: rows of [label, callback_data] pairs."""
	rows = []
	for row in buttons or []:
		rows.append([{"text": str(label)[:60], "callback_data": str(data)[:64]} for label, data in row])
	return {"inline_keyboard": rows}


def send_message(chat_id, text, buttons=None, force_reply=False):
	payload = {"chat_id": str(chat_id), "text": (text or "")[:4000], "disable_web_page_preview": True}
	if buttons:
		payload["reply_markup"] = keyboard(buttons)
	elif force_reply:
		payload["reply_markup"] = {"force_reply": True}
	return call("sendMessage", payload)


def answer_callback(callback_id, text=None):
	payload = {"callback_query_id": callback_id}
	if text:
		payload["text"] = text[:190]
	return call("answerCallbackQuery", payload)


def clear_buttons(chat_id, message_id):
	if not message_id:
		return {"ok": False}
	return call(
		"editMessageReplyMarkup",
		{"chat_id": str(chat_id), "message_id": int(message_id), "reply_markup": {"inline_keyboard": []}},
	)


def delete_message(chat_id, message_id):
	return call("deleteMessage", {"chat_id": str(chat_id), "message_id": int(message_id)})


def download_file(file_id):
	"""Return (content bytes, file path on Telegram). Raises with a plain reason on failure."""
	info = call("getFile", {"file_id": file_id})
	if not info.get("ok"):
		raise frappe.ValidationError("Telegram did not release the file: " + str(info.get("description") or ""))
	result = info.get("result") or {}
	if (result.get("file_size") or 0) > MAX_FILE_BYTES:
		raise frappe.ValidationError("The file is larger than 20 MB")
	path = result.get("file_path")
	if not path:
		raise frappe.ValidationError("Telegram did not release the file")
	resp = requests.get(f"{_base()}/file/bot{core.bot_token()}/{path}", timeout=60)
	if resp.status_code != 200:
		raise frappe.ValidationError("The file could not be downloaded from Telegram")
	if len(resp.content) > MAX_FILE_BYTES:
		raise frappe.ValidationError("The file is larger than 20 MB")
	return resp.content, path


def set_webhook(url, secret):
	return call(
		"setWebhook",
		{"url": url, "secret_token": secret, "allowed_updates": ["message", "callback_query"]},
	)


def delete_webhook():
	return call("deleteWebhook", {})


def webhook_info():
	return call("getWebhookInfo", {})
