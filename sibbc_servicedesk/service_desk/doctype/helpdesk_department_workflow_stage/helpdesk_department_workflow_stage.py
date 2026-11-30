# Copyright (c) 2026, SIBBC and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document

from sibbc_servicedesk.services import guard
from sibbc_servicedesk.services import stage as svc


class HelpdeskDepartmentWorkflowStage(Document):
	def validate(self):
		if self.is_new() and not self.flags.get("sd_service"):
			frappe.throw(_("Workflow stages are created by ticket routing and transfers"), frappe.PermissionError)
		guard.protect_system_fields(self)

	def on_trash(self):
		if "System Manager" not in frappe.get_roles():
			frappe.throw(_("Workflow stages are permanent history"), frappe.PermissionError)

	@frappe.whitelist()
	def accept(self, assign_to: str | None = None):
		svc.accept(self.name, assign_to=assign_to)

	@frappe.whitelist()
	def assign(self, user: str):
		svc.assign(self.name, user)

	@frappe.whitelist()
	def start_work(self):
		svc.start(self.name)

	@frappe.whitelist()
	def hold(self, reason: str = "Manual Hold", remarks: str | None = None, delay_category: str | None = None):
		if reason not in ("Manual Hold", "Vendor / Material", "Other"):
			frappe.throw(_("Clarification and approval holds are created from those records"))
		svc.hold(self.name, reason, remarks, delay_category)

	@frappe.whitelist()
	def resume(self):
		svc.resume(self.name)

	@frappe.whitelist()
	def complete(self, remarks: str | None = None):
		svc.complete(self.name, remarks)

	@frappe.whitelist()
	def transfer(self, to_department: str, remarks: str | None = None, stage_type: str | None = None):
		return svc.transfer(self.name, to_department, remarks, stage_type).name

	@frappe.whitelist()
	def send_back(self, reason: str, to_department: str | None = None):
		return svc.send_back(self.name, reason, to_department).name

	@frappe.whitelist()
	def recompute(self):
		from sibbc_servicedesk.services import timing

		timing.recompute_stage(self)
		self.flags.sd_service = True
		self.flags.ignore_permissions = True
		self.save()
