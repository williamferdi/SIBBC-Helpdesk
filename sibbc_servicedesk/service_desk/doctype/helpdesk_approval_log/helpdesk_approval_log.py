# Copyright (c) 2026, SIBBC and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document

from sibbc_servicedesk.services import approval as svc
from sibbc_servicedesk.services import guard


class HelpdeskApprovalLog(Document):
	def before_insert(self):
		svc.before_insert(self)

	def validate(self):
		if not self.is_new():
			guard.protect_system_fields(self)

	def after_insert(self):
		svc.after_insert(self)

	def on_trash(self):
		if "System Manager" not in frappe.get_roles():
			frappe.throw(_("Approval records are permanent history"), frappe.PermissionError)

	@frappe.whitelist()
	def approve(self, remarks: str | None = None):
		svc.decide(self.name, "Approved", remarks)

	@frappe.whitelist()
	def reject(self, remarks: str):
		svc.decide(self.name, "Rejected", remarks)

	@frappe.whitelist()
	def return_for_clarification(self, remarks: str):
		svc.decide(self.name, "Returned for Clarification", remarks)

	@frappe.whitelist()
	def cancel_request(self, reason: str):
		svc.cancel(self.name, reason)

	@frappe.whitelist()
	def resubmit(self, request_details: str | None = None, approver: str | None = None, remarks: str | None = None):
		return svc.resubmit(self.name, request_details, approver, remarks).name

	@frappe.whitelist()
	def reassign(self, new_approver: str, reason: str):
		return svc.reassign(self.name, new_approver, reason).name
