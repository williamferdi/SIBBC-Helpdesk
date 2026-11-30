# Copyright (c) 2026, SIBBC and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document

from sibbc_servicedesk.services import guard


class HelpdeskDepartmentHandoverLog(Document):
	def validate(self):
		if not self.flags.get("sd_service"):
			frappe.throw(_("Handover records are written by the workflow and cannot be edited"), frappe.PermissionError)
		guard.protect_system_fields(self)

	def on_trash(self):
		if "System Manager" not in frappe.get_roles():
			frappe.throw(_("Handover records are permanent history"), frappe.PermissionError)
