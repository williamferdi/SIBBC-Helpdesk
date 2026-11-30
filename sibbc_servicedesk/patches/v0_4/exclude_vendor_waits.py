"""Vendor / material waits are external dependencies (spec §2): exclude them from department
time by default, like requester and approval waits. Runs once."""

import frappe


def execute():
	frappe.db.set_single_value("Helpdesk Service Desk Settings", "pause_sla_on_vendor", 1)
