"""Performance check (spec §18 phase 6): build N tickets with a realistic mix, time the hot
paths, then roll everything back. Nothing is committed.

bench --site erp.sibbc.org execute sibbc_servicedesk.tests.load.run --kwargs "{'n': 300}"
"""

from __future__ import annotations

import time
from unittest.mock import patch

import frappe

from sibbc_servicedesk.tests.utils import TEST_USER_PREFIX, purge_test_data

CATEGORIES = ("IT - General", "Civil - General", "Maintenance - General", "Media - General", "Printing - General",
              "Design and Printing", "Payments - General")


def run(n: int = 300):
	from sibbc_servicedesk import dashboard
	from sibbc_servicedesk.reports.registry import REPORTS
	from sibbc_servicedesk.services import escalation
	from sibbc_servicedesk.services import stage as svc

	frappe.set_user("Administrator")
	frappe.flags.mute_emails = True
	approver = f"{TEST_USER_PREFIX}load.approver@example.com"
	results = {}
	with patch.object(frappe.db, "commit", lambda *a, **k: None):
		try:
			if not frappe.db.exists("User", approver):
				frappe.get_doc({"doctype": "User", "email": approver, "first_name": "Load", "send_welcome_email": 0,
				                "roles": [{"role": "Approver"}]}).insert(ignore_permissions=True)
			t0 = time.perf_counter()
			tickets = []
			for i in range(n):
				doc = frappe.get_doc({"doctype": "HD Ticket", "subject": f"SD load {i}", "description": "load test",
				                      "raised_by": "load.requester@example.com", "sd_service_category": CATEGORIES[i % len(CATEGORIES)]}).insert(ignore_permissions=True)
				tickets.append(doc.name)
			results["create tickets (avg ms)"] = round(1000 * (time.perf_counter() - t0) / n, 1)

			t0 = time.perf_counter()
			for i, name in enumerate(tickets):
				stage = frappe.db.get_value("HD Ticket", name, "sd_current_stage")
				if i % 4 == 0:
					continue  # awaiting acceptance
				svc.accept(stage)
				svc.start(stage)
				if i % 4 == 1:
					frappe.get_doc({"doctype": "Helpdesk Approval Log", "ticket": name, "approval_type": "Financial",
					                "approver": approver, "request_details": "load"}).insert()
				elif i % 4 == 2:
					frappe.get_doc({"doctype": "Helpdesk Clarification Log", "ticket": name,
					                "clarification_category": "Other", "description": "load?"}).insert()
				else:
					svc.complete(stage)
					dept = frappe.db.get_value("Helpdesk Department Workflow Stage", stage, "department")
					svc.transfer(stage, "Printing" if dept != "Printing" else "Media", "load")
			results["workflow actions for all tickets (s)"] = round(time.perf_counter() - t0, 1)

			t0 = time.perf_counter()
			escalation.run()
			results["escalation run incl. refresh (s)"] = round(time.perf_counter() - t0, 2)

			timings = {}
			for name, fn in REPORTS.items():
				t0 = time.perf_counter()
				fn(frappe._dict())
				timings[name] = time.perf_counter() - t0
			results["all 42 reports (s)"] = round(sum(timings.values()), 2)
			slowest = sorted(timings.items(), key=lambda kv: -kv[1])[:5]
			results["slowest reports (s)"] = {k: round(v, 2) for k, v in slowest}

			t0 = time.perf_counter()
			for name in dashboard.CARD_FUNCTIONS:
				getattr(dashboard, name)()
			results["all 29 dashboard cards (s)"] = round(time.perf_counter() - t0, 2)
			results["records"] = {
				dt: frappe.db.count(dt)
				for dt in ("HD Ticket", "Helpdesk Department Workflow Stage", "Helpdesk Approval Log",
				           "Helpdesk Clarification Log", "Helpdesk Timer Event", "Helpdesk Escalation Log", "Helpdesk Delay Log")
			}
		finally:
			frappe.db.rollback()
	purge_test_data(subject_prefix="SD load ")
	frappe.db.commit()
	frappe.flags.mute_emails = False
	for k, v in results.items():
		print(f"{k}: {v}")
	return results
