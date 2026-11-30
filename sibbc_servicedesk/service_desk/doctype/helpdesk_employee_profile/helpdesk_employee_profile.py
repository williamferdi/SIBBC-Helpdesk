# Copyright (c) 2026, SIBBC and contributors
# For license information, please see license.txt

import frappe
from frappe.model.document import Document

# Helpdesk's portal role: lets an employee raise, read and reply to their own tickets.
REQUESTER_ROLE = "HD Customer"


class HelpdeskEmployeeProfile(Document):
	def validate(self):
		self.employee_id = (self.employee_id or "").strip().upper()
		if not self.full_name and self.user:
			self.full_name = frappe.db.get_value("User", self.user, "full_name")

	def on_update(self):
		if self.is_active and self.user and frappe.db.exists("Role", REQUESTER_ROLE):
			if REQUESTER_ROLE not in frappe.get_roles(self.user):
				user = frappe.get_doc("User", self.user)
				user.flags.ignore_permissions = True
				user.add_roles(REQUESTER_ROLE)
