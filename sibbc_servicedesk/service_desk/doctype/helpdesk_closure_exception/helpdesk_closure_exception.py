# Copyright (c) 2026, SIBBC and contributors
# For license information, please see license.txt

import json

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import now_datetime

from sibbc_servicedesk.services import closure, notify

APPROVER_ROLES = ("System Manager", "Helpdesk Administrator")


class HelpdeskClosureException(Document):
	def before_insert(self):
		self.status = "Pending"
		self.requested_by = frappe.session.user
		self.requested_on = now_datetime()
		self.open_items = json.dumps(closure.open_items(self.ticket), indent=1, default=str)
		if frappe.db.exists("Helpdesk Closure Exception", {"ticket": self.ticket, "status": "Pending"}):
			frappe.throw(_("A closure exception for ticket {0} is already pending").format(self.ticket))

	def validate(self):
		if not self.is_new() and self.has_value_changed("status") and not self.flags.decision_via_method:
			frappe.throw(_("Use the Approve / Reject actions to decide a closure exception"))

	def after_insert(self):
		notify.send(
			self.approvers(),
			subject=_("Closure exception requested for ticket #{0}").format(self.ticket),
			message=_("{0} asks to close ticket {1} with open items.<br>Reason: {2}").format(
				self.requested_by, self.ticket, self.reason
			),
			doc=self,
		)

	def approvers(self) -> list[str]:
		users = []
		if self.service_department:
			dept = frappe.get_cached_doc("Helpdesk Department", self.service_department)
			users += dept.users_with_role("Head")
		users += frappe.get_all(
			"Has Role", filters={"role": "Helpdesk Administrator", "parenttype": "User"}, pluck="parent"
		)
		return list(dict.fromkeys(u for u in users if u and u != "Administrator"))

	def can_decide(self, user: str | None = None) -> bool:
		user = user or frappe.session.user
		roles = set(frappe.get_roles(user))
		if "System Manager" in roles:
			return True
		if user == self.requested_by:
			return False  # nobody approves their own exception
		if "Helpdesk Administrator" in roles:
			return True
		if self.service_department:
			dept = frappe.get_cached_doc("Helpdesk Department", self.service_department)
			return user in dept.users_with_role("Head")
		return False

	@frappe.whitelist()
	def approve(self, remarks: str | None = None):
		self._decide("Approved", remarks)

	@frappe.whitelist()
	def reject(self, remarks: str | None = None):
		self._decide("Rejected", remarks)

	@frappe.whitelist()
	def cancel_request(self):
		if frappe.session.user != self.requested_by and "System Manager" not in frappe.get_roles():
			frappe.throw(_("Only the requester can cancel this request"), frappe.PermissionError)
		self._set_status("Cancelled", None)

	def _decide(self, status: str, remarks: str | None):
		if self.status != "Pending":
			frappe.throw(_("This request is already {0}").format(self.status))
		if not self.can_decide():
			frappe.throw(_("You are not authorised to decide closure exceptions for this ticket"), frappe.PermissionError)
		self._set_status(status, remarks)
		notify.send(
			[self.requested_by],
			subject=_("Closure exception for ticket #{0}: {1}").format(self.ticket, status),
			message=remarks or "",
			doc=self,
		)

	def _set_status(self, status: str, remarks: str | None):
		if self.status != "Pending":
			frappe.throw(_("This request is already {0}").format(self.status))
		self.status = status
		self.decided_by = frappe.session.user
		self.decided_on = now_datetime()
		if remarks:
			self.decision_remarks = remarks
		self.flags.decision_via_method = True
		self.flags.ignore_permissions = True
		self.save()
