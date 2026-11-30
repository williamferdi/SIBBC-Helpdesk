# Copyright (c) 2026, SIBBC and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document

from sibbc_servicedesk.services import clarification as svc
from sibbc_servicedesk.services import guard


class HelpdeskClarificationLog(Document):
	def before_insert(self):
		svc.before_insert(self)

	def validate(self):
		if not self.is_new():
			guard.protect_system_fields(self)

	def after_insert(self):
		svc.after_insert(self)

	def on_trash(self):
		if "System Manager" not in frappe.get_roles():
			frappe.throw(_("Clarification records are permanent history"), frappe.PermissionError)

	@frappe.whitelist()
	def record_response(self, response: str):
		svc.respond_on_behalf(self.name, response)

	@frappe.whitelist()
	def cancel_request(self, reason: str):
		svc.cancel(self.name, reason)
