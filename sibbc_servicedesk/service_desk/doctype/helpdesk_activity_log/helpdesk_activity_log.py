# Copyright (c) 2026, SIBBC and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document

from sibbc_servicedesk.services import activity as svc
from sibbc_servicedesk.services import authz, guard

ENDED_STAGE = ("Completed", "Returned", "Cancelled")


class HelpdeskActivityLog(Document):
	def validate(self):
		guard.protect_system_fields(self, allow=("department",))
		if self.is_new():
			self.set_stage_and_department()
		elif self.has_value_changed("stage") or self.has_value_changed("ticket"):
			frappe.throw(_("An activity cannot move to another ticket or stage"))
		if self.handover_required and not self.next_department:
			frappe.throw(_("Choose the next department when a handover is required"))
		if (self.estimated_hours or 0) < 0:
			frappe.throw(_("Estimated duration cannot be negative"))

	def set_stage_and_department(self):
		if not self.stage:
			self.stage = frappe.db.get_value("HD Ticket", self.ticket, "sd_current_stage")
		if not self.stage:
			frappe.throw(_("Ticket {0} has no workflow stage yet; route it to a department first").format(self.ticket))
		stage = frappe.db.get_value(
			"Helpdesk Department Workflow Stage", self.stage, ["ticket", "department", "status"], as_dict=True
		)
		if not stage or stage.ticket != self.ticket:
			frappe.throw(_("Stage {0} does not belong to ticket {1}").format(self.stage, self.ticket))
		if stage.status in ENDED_STAGE and not authz.is_admin():
			frappe.throw(_("Stage {0} is {1}; activities can only be added to open stages").format(self.stage, stage.status))
		self.department = stage.department
		if not self.flags.get("sd_service"):
			authz.require_worker(self.department)

	@frappe.whitelist()
	def start_activity(self):
		svc.start(self.name)

	@frappe.whitelist()
	def hold_activity(self, remarks: str | None = None):
		svc.hold(self.name, remarks)

	@frappe.whitelist()
	def resume_activity(self):
		svc.resume(self.name)

	@frappe.whitelist()
	def complete_activity(self, remarks: str | None = None):
		svc.complete(self.name, remarks)

	@frappe.whitelist()
	def cancel_activity(self, reason: str):
		svc.cancel(self.name, reason)
