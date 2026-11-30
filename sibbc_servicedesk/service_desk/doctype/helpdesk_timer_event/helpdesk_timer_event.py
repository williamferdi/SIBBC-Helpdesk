# Copyright (c) 2026, SIBBC and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document

from sibbc_servicedesk.services import guard


class HelpdeskTimerEvent(Document):
	def validate(self):
		if self.is_new() and not self.flags.get("ignore_permissions"):
			frappe.throw(_("Pause / resume events are recorded by workflow actions"), frappe.PermissionError)
		guard.immutable(self)

	def on_trash(self):
		if "System Manager" not in frappe.get_roles():
			frappe.throw(_("Pause / resume events are permanent history"), frappe.PermissionError)
