import secrets

import frappe
from frappe.model.document import Document

WEBHOOK_METHOD = "office_customizations.office_customisation.manager.webhook.telegram"


class SLVManagerSettings(Document):
	def validate(self):
		if not self.get_password("webhook_secret", raise_exception=False):
			self.webhook_secret = secrets.token_urlsafe(32)
		self.webhook_url = frappe.utils.get_url("/api/method/" + WEBHOOK_METHOD)
		if self.enabled and not self.manager_user:
			frappe.throw("Choose the manager before switching the bot on.")
		for field, low, high in (
			("max_contacts_per_day", 1, 50),
			("max_tasks_per_plan", 1, 30),
			("stuck_after_days", 1, 60),
		):
			value = frappe.utils.cint(self.get(field))
			if value < low or value > high:
				frappe.throw(f"{self.meta.get_label(field)} must be between {low} and {high}.")
