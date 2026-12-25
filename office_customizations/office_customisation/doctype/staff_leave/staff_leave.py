import frappe
from frappe.model.document import Document


class StaffLeave(Document):
	def validate(self):
		if frappe.utils.getdate(self.to_date) < frappe.utils.getdate(self.from_date):
			frappe.throw("The last day of leave cannot be before the first day.")
