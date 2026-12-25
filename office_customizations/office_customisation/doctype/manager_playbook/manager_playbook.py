import frappe
from frappe.model.document import Document


class ManagerPlaybook(Document):
	def validate(self):
		self.keywords = ", ".join(
			k.strip() for k in (self.keywords or "").replace("\n", ",").split(",") if k.strip()
		)
		if self.category == "Priority":
			self.weight = max(0, min(10, frappe.utils.cint(self.weight)))
		if self.category in ("Standard answer", "Always ask me") and not self.keywords:
			frappe.msgprint(
				"Add the words that should bring this entry up, otherwise the bot cannot find it.",
				indicator="orange",
				alert=True,
			)

	def on_update(self):
		frappe.cache.delete_value("slv_manager_playbook")

	def on_trash(self):
		frappe.cache.delete_value("slv_manager_playbook")
