"""Seed the ignored-sender list once (old Spiceworks helpdesk, Google account alerts)."""

import frappe

from sibbc_servicedesk.services.inbound import DEFAULT_IGNORED


def execute():
	current = frappe.db.get_single_value("Helpdesk Service Desk Settings", "ignored_sender_addresses")
	if not (current or "").strip():
		frappe.db.set_single_value("Helpdesk Service Desk Settings", "ignored_sender_addresses", "\n".join(DEFAULT_IGNORED))
