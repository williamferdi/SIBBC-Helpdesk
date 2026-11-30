"""Final acceptance scenario (spec §20) - one ticket, two departments, an approval, a requester
clarification, several activities, a delayed transfer with escalation, final handover and
requester confirmation, all on a fixed working-hours timeline (week of Mon 23 Nov 2026).

Used by tests/test_acceptance.py (rolled back) and, on request, to load a labelled walkthrough
onto the site:
    bench --site erp.sibbc.org execute sibbc_servicedesk.demo.load_demo
    bench --site erp.sibbc.org execute sibbc_servicedesk.demo.remove_demo

Timeline (working hours Mon-Fri 09:00-17:00)
  Mon 09:00  requester raises "Design and Printing" in the portal -> routed to Media
  Mon 09:30  Media coordinator accepts and assigns; Mon 10:00 activity "Draft design" starts work
  Mon 12:00  draft done; clarification "Which size?" asked; requester answers Mon 14:00
  Mon 14:00  activity "Final artwork" (to 16:00); Mon 16:00 Financial approval requested
  Tue 10:00  approver approves; Tue 10:30 Media completes and transfers to Printing
  Tue 15:00  escalation run: Printing has not accepted (due Tue 14:30) -> coordinator alerted, delay opened
  Wed 09:00  Printing accepts (delay closes); 09:30 activity "Print 200 copies" (estimate 4 h) starts
  Wed 14:00  printing done (4.5 h, over estimate); 14:15 stage complete; 14:30 requester asked to confirm
  Thu 10:00  requester confirms -> ticket resolved, same ticket ID throughout
"""

from __future__ import annotations

from contextlib import ExitStack, contextmanager
from datetime import datetime
from unittest.mock import patch

import frappe

CLOCKED = (
	"sibbc_servicedesk.services.stage",
	"sibbc_servicedesk.services.timing",
	"sibbc_servicedesk.services.timers",
	"sibbc_servicedesk.services.activity",
	"sibbc_servicedesk.services.ticket",
	"sibbc_servicedesk.services.waits",
	"sibbc_servicedesk.services.approval",
	"sibbc_servicedesk.services.clarification",
	"sibbc_servicedesk.services.escalation",
	"sibbc_servicedesk.engine.calendar_loader",
)
MON, TUE, WED, THU = 23, 24, 25, 26


def at(day: int, hour: int, minute: int = 0) -> datetime:
	return datetime(2026, 11, day, hour, minute)


@contextmanager
def clock(moment: datetime):
	with ExitStack() as stack:
		for module in CLOCKED:
			stack.enter_context(patch(f"{module}.now_datetime", return_value=moment))
		yield


@contextmanager
def as_user(user: str):
	previous = frappe.session.user
	frappe.set_user(user)
	try:
		yield
	finally:
		frappe.set_user(previous)


# ------------------------------------------------------------------ people


def ensure_people(prefix: str, requesting_department: str, employee_id: str) -> dict:
	people = {
		"requester": f"{prefix}requester@example.com",
		"media": f"{prefix}media.coordinator@example.com",
		"printing": f"{prefix}printing.coordinator@example.com",
		"approver": f"{prefix}approver@example.com",
	}
	roles = {
		"requester": ([], "Website User"),
		"media": (["Agent", "Department Coordinator"], "System User"),
		"printing": (["Agent", "Department Coordinator"], "System User"),
		"approver": (["Approver"], "System User"),
	}
	for key, email in people.items():
		if not frappe.db.exists("User", email):
			role_list, user_type = roles[key]
			frappe.get_doc(
				{"doctype": "User", "email": email, "first_name": key.title(), "last_name": "(demo)" if "demo" in prefix else "(test)",
				 "send_welcome_email": 0, "user_type": user_type, "roles": [{"role": r} for r in role_list]}
			).insert(ignore_permissions=True)
	for key in ("media", "printing"):
		if not frappe.db.exists("HD Agent", {"user": people[key]}):
			frappe.get_doc({"doctype": "HD Agent", "user": people[key], "agent_name": f"{key.title()} Coordinator"}).insert(ignore_permissions=True)
	for dept_name, key in (("Media", "media"), ("Printing", "printing")):
		dept = frappe.get_doc("Helpdesk Department", dept_name)
		dept.coordinator = people[key]
		if not any(m.user == people[key] for m in dept.members):
			dept.append("members", {"user": people[key], "member_role": "Coordinator"})
		dept.save(ignore_permissions=True)
		team = frappe.get_doc("HD Team", dept_name)
		if not any(u.user == people[key] for u in team.users):
			team.append("users", {"user": people[key]})
			team.save(ignore_permissions=True)
	if not frappe.db.exists("Helpdesk Department", requesting_department):
		frappe.get_doc({"doctype": "Helpdesk Department", "department_name": requesting_department}).insert(ignore_permissions=True)
	if not frappe.db.exists("Helpdesk Employee Profile", employee_id):
		frappe.get_doc(
			{"doctype": "Helpdesk Employee Profile", "employee_id": employee_id, "user": people["requester"],
			 "department": requesting_department, "designation": "Programme Officer"}
		).insert(ignore_permissions=True)
	frappe.clear_cache(doctype="Helpdesk Department")
	return people


# ------------------------------------------------------------------ scenario


def build(people: dict, subject: str) -> frappe._dict:
	from sibbc_servicedesk import api
	from sibbc_servicedesk.services import activity as act
	from sibbc_servicedesk.services import approval as apr
	from sibbc_servicedesk.services import clarification as clr
	from sibbc_servicedesk.services import escalation
	from sibbc_servicedesk.services import stage as svc

	out = frappe._dict()
	# Mon 09:00 - raised by the requester in the portal
	with as_user(people["requester"]), clock(at(MON, 9)):
		ticket = frappe.get_doc(
			{"doctype": "HD Ticket", "subject": subject, "sd_service_category": "Design and Printing",
			 "description": "Please design and print 200 A3 posters for the annual day."}
		).insert()
	out.ticket = ticket.name
	media_stage = frappe.db.get_value("HD Ticket", ticket.name, "sd_current_stage")
	out.media_stage = media_stage

	with as_user(people["media"]):
		with clock(at(MON, 9, 30)):
			svc.accept(media_stage, assign_to=people["media"])
		with clock(at(MON, 10)):
			draft = frappe.get_doc(
				{"doctype": "Helpdesk Activity Log", "ticket": ticket.name, "activity_category": "Design",
				 "description": "Draft poster design", "estimated_hours": 2}
			).insert()
			act.start(draft.name)
		with clock(at(MON, 12)):
			act.complete(draft.name, "Draft shared internally")
			clarification = frappe.get_doc(
				{"doctype": "Helpdesk Clarification Log", "ticket": ticket.name,
				 "clarification_category": "Specification / design details",
				 "description": "Which size and orientation do you need, and should the logo be in colour?"}
			).insert()
		out.clarification = clarification.name
	clr.record_response(clarification.name, "A3 portrait, colour logo please.", at=at(MON, 14))

	with as_user(people["media"]):
		with clock(at(MON, 14)):
			final = frappe.get_doc(
				{"doctype": "Helpdesk Activity Log", "ticket": ticket.name, "activity_category": "Design",
				 "description": "Final artwork", "estimated_hours": 2}
			).insert()
			act.start(final.name)
		with clock(at(MON, 16)):
			act.complete(final.name, "Approved by requester on call")
			approval = frappe.get_doc(
				{"doctype": "Helpdesk Approval Log", "ticket": ticket.name, "approval_type": "Financial",
				 "approver": people["approver"], "request_details": "Printing budget for 200 A3 colour posters",
				 "approval_reference": "NOTE/2026/117"}
			).insert()
		out.approval = approval.name
	with as_user(people["approver"]), clock(at(TUE, 10)):
		apr.decide(approval.name, "Approved", "Within the annual day budget")

	with as_user(people["media"]), clock(at(TUE, 10, 30)):
		svc.complete(media_stage, "Artwork final, approved, ready to print")
		printing_stage = svc.transfer(media_stage, "Printing", "Print 200 A3 colour posters, artwork attached").name
	out.printing_stage = printing_stage

	with clock(at(TUE, 15)):
		escalation.run()  # Printing has not accepted within 4 working hours (due Tue 14:30)

	with as_user(people["printing"]):
		with clock(at(WED, 9)):
			svc.accept(printing_stage, assign_to=people["printing"])
			escalation.close_cleared_delays()
		with clock(at(WED, 9, 30)):
			prints = frappe.get_doc(
				{"doctype": "Helpdesk Activity Log", "ticket": ticket.name, "activity_category": "Printing",
				 "description": "Print 200 A3 posters", "estimated_hours": 4}
			).insert()
			act.start(prints.name)
		with clock(at(WED, 14)):
			act.complete(prints.name, "Printed and trimmed")
		with clock(at(WED, 14, 15)):
			svc.complete(printing_stage, "Posters ready for collection")
		with clock(at(WED, 14, 30)):
			svc.request_confirmation(ticket.name, "Posters ready at the Printing counter")
	out.activities = [draft.name, final.name, prints.name]

	with as_user(people["requester"]), clock(at(THU, 10)):
		api.confirm_completion(ticket.name, rating=5, comment="Excellent posters, delivered as agreed.")
	return out


# ------------------------------------------------------------------ live walkthrough


DEMO_PREFIX = "sd.demo."
DEMO_SUBJECT = "DEMO - Annual day posters (design and print)"
DEMO_DEPARTMENT = "Demo - Administration"
DEMO_EMPLOYEE = "DEMO-0001"


def load_demo():
	"""Create the acceptance scenario as visible demo data (users cannot log in: no passwords)."""
	frappe.flags.mute_emails = True
	frappe.set_user("Administrator")
	people = ensure_people(DEMO_PREFIX, DEMO_DEPARTMENT, DEMO_EMPLOYEE)
	result = build(people, DEMO_SUBJECT)
	frappe.db.commit()
	print(f"Demo ticket {result.ticket} created. Remove with sibbc_servicedesk.demo.remove_demo")
	return result


def remove_demo():
	from sibbc_servicedesk.tests.utils import purge_test_data

	counts = purge_test_data(user_prefix=DEMO_PREFIX, subject_prefix="DEMO - ", departments=(DEMO_DEPARTMENT,), employee_ids=(DEMO_EMPLOYEE,), verbose=True)
	frappe.db.commit()
	return counts
