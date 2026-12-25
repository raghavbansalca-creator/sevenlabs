import frappe
from frappe.model.document import Document


class ManagerQuestion(Document):
	def on_update(self):
		# An answer typed on the form goes to the person the same way a Telegram reply does.
		before = self.get_doc_before_save()
		if not before or self.flags.from_bot:
			return
		if (self.answer or "").strip() and not (before.answer or "").strip() and before.status == "Open":
			from office_customizations.office_customisation.manager import questions

			questions.deliver_answer(self.name, self.answer, frappe.session.user, already_saved=True)
