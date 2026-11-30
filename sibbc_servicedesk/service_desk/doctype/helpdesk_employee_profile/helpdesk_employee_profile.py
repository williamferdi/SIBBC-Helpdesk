# Copyright (c) 2026, SIBBC and contributors
# For license information, please see license.txt

from frappe.model.document import Document


class HelpdeskEmployeeProfile(Document):
	def validate(self):
		self.employee_id = (self.employee_id or "").strip().upper()
		if not self.full_name and self.user:
			import frappe

			self.full_name = frappe.db.get_value("User", self.user, "full_name")
