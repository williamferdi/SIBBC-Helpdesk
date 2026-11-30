# Copyright (c) 2026, SIBBC and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document

from sibbc_servicedesk.engine.calendar_loader import clear_calendar_cache

SLA_FIELDS = ("acceptance_sla_hours", "queue_sla_hours", "processing_sla_hours", "handover_sla_hours")


class HelpdeskDepartment(Document):
	def validate(self):
		if self.is_service_department and not self.hd_team:
			frappe.throw(_("A service department needs a Helpdesk Team"))
		for field in SLA_FIELDS:
			if (self.get(field) or 0) < 0:
				frappe.throw(_("{0} cannot be negative").format(self.meta.get_label(field)))
		seen = set()
		for row in self.members:
			key = (row.user, row.member_role)
			if key in seen:
				frappe.throw(_("Row {0}: {1} is already listed as {2}").format(row.idx, row.user, row.member_role))
			seen.add(key)

	def on_update(self):
		clear_calendar_cache()

	def users_with_role(self, *roles: str) -> list[str]:
		"""Users holding any of ``roles`` in this department (primary head/coordinator included)."""
		users = [r.user for r in self.members if r.member_role in roles]
		if "Head" in roles and self.department_head:
			users.append(self.department_head)
		if "Coordinator" in roles and self.coordinator:
			users.append(self.coordinator)
		return list(dict.fromkeys(u for u in users if u))
