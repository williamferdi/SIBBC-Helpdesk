# Copyright (c) 2026, SIBBC and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document

TARGET_FIELDS = (
	"first_response_hours",
	"resolution_hours",
	"acceptance_hours",
	"processing_hours",
	"approval_hours",
	"clarification_hours",
	"final_handover_hours",
)


class HelpdeskSLARule(Document):
	def validate(self):
		for field in TARGET_FIELDS:
			if (self.get(field) or 0) < 0:
				frappe.throw(_("{0} cannot be negative").format(self.meta.get_label(field)))
		if self.first_response_hours and self.resolution_hours and self.first_response_hours > self.resolution_hours:
			frappe.throw(_("First Response target cannot exceed the Resolution target"))
		if not 0 < (self.warning_percent or 0) <= 100:
			frappe.throw(_("Warn At must be between 1 and 100 percent"))

	def on_update(self):
		self._sync_helpdesk()

	def on_trash(self):
		self._sync_helpdesk(after_commit=True)  # the row is only gone once committed

	def _sync_helpdesk(self, after_commit: bool = False):
		if self.priority and not self.service_department and not self.category:
			from sibbc_servicedesk.services.hd_sla_sync import sync_safely

			if after_commit:
				frappe.db.after_commit.add(sync_safely)
			else:
				sync_safely()

	@property
	def specificity(self) -> int:
		"""Higher wins: category (4) > department (2) > priority (1)."""
		return (4 if self.category else 0) + (2 if self.service_department else 0) + (1 if self.priority else 0)


def find_rule(priority: str | None, service_department: str | None, category=None) -> str | None:
	"""Name of the most specific enabled rule matching the ticket, else the settings fallback.

	``category`` may be one name or a list (subcategory and its parent both match).
	"""
	categories = set(category if isinstance(category, (list, tuple, set)) else [category] if category else [])
	rules = frappe.get_all(
		"Helpdesk SLA Rule",
		filters={"enabled": 1},
		fields=["name", "priority", "service_department", "category"],
	)
	best, best_score = None, -1
	for r in rules:
		if r.priority and r.priority != priority:
			continue
		if r.service_department and r.service_department != service_department:
			continue
		if r.category and r.category not in categories:
			continue
		score = (4 if r.category else 0) + (2 if r.service_department else 0) + (1 if r.priority else 0)
		if score > best_score:
			best, best_score = r.name, score
	return best or frappe.db.get_single_value("Helpdesk Service Desk Settings", "default_sla_rule")
