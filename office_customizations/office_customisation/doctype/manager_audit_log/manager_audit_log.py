import frappe
from frappe.model.document import Document
from frappe.query_builder import Interval
from frappe.query_builder.functions import Now


class ManagerAuditLog(Document):
	@staticmethod
	def clear_old_logs(days=180):
		table = frappe.qb.DocType("Manager Audit Log")
		frappe.db.delete(table, filters=(table.creation < (Now() - Interval(days=days))))
