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
	def ticket_summary(self):
		"""What the approval is about, for approvers who cannot open HD Ticket themselves."""
		self.check_permission("read")
		t = frappe.db.get_value(
			"HD Ticket",
			self.ticket,
			["name", "subject", "description", "raised_by", "priority", "status", "sd_service_department"],
			as_dict=True,
		)
		if not t:
			return None
		t.description = frappe.utils.strip_html(t.description or "").strip()[:3000]
		t.can_open = bool(frappe.has_permission("HD Ticket", "read", self.ticket))
		return t

	@frappe.whitelist()
	def reassign(self, new_approver: str, reason: str):
		return svc.reassign(self.name, new_approver, reason).name
