# Copyright (c) 2026, SIBBC and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document

from sibbc_servicedesk.engine.calendar_loader import clear_calendar_cache


class HelpdeskServiceDeskSettings(Document):
	def validate(self):
		for field in ("reminder_before_due_hours", "no_update_alert_hours"):
			if (self.get(field) or 0) < 0:
				frappe.throw(_("{0} cannot be negative").format(self.meta.get_label(field)))

	def on_update(self):
		clear_calendar_cache()
		if self.has_value_changed("default_calendar"):
			from sibbc_servicedesk.services.hd_sla_sync import sync_safely

			sync_safely()
