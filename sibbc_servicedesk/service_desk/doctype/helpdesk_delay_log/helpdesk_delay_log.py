# Copyright (c) 2026, SIBBC and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import get_datetime

from sibbc_servicedesk.engine.calendar_loader import minutes_between
from sibbc_servicedesk.services import authz, guard


class HelpdeskDelayLog(Document):
	def validate(self):
		guard.protect_system_fields(self)
		if self.stage:
			stage = frappe.db.get_value("Helpdesk Department Workflow Stage", self.stage, ["ticket", "department"], as_dict=True)
			if not stage or stage.ticket != self.ticket:
				frappe.throw(_("Stage {0} does not belong to ticket {1}").format(self.stage, self.ticket))
			self.department = self.department or stage.department
		if not self.department:
			self.department = frappe.db.get_value("HD Ticket", self.ticket, "sd_service_department")
		if self.end_on and get_datetime(self.end_on) < get_datetime(self.start_on):
			frappe.throw(_("Delay End cannot be before Delay Start"))
		if self.is_new() and not self.flags.get("sd_service") and self.department:
			authz.require_worker(self.department)
		# working_minutes / status are system fields; allow the service layer to set them here
		self.flags.sd_service = True
		self.status = "Closed" if self.end_on else "Open"
		self.working_minutes = minutes_between(self.start_on, self.end_on, department=self.department)
