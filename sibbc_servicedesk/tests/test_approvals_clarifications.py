"""Phase 4: approval delay tracking, requester clarifications, pause rules, escalations (spec §6, §7, §19).

bench --site erp.sibbc.org run-tests --skip-test-records --module sibbc_servicedesk.tests.test_approvals_clarifications

Working hours follow the configured Mon-Fri 09:00-17:00 calendar (decision 2026-11-30), so
the spec's "12 h / 4 h" examples appear here as their calendar-correct values.
"""

from contextlib import ExitStack, contextmanager
from datetime import datetime
from unittest.mock import patch

import frappe
from sibbc_servicedesk.tests.utils import ServiceDeskTestCase

from sibbc_servicedesk.services import approval as apr
from sibbc_servicedesk.services import clarification as clr
from sibbc_servicedesk.services import escalation, timing
from sibbc_servicedesk.services import stage as svc
from sibbc_servicedesk.tests.test_ticket_integration import REQUESTER, make_requester

AGENT = "sd.test.agent@example.com"
APPROVER = "sd.test.approver@example.com"
AGENT_APPROVER = "sd.test.agentapprover@example.com"
STAGE = "Helpdesk Department Workflow Stage"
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
MON, TUE, FRI, NEXT_MON = 23, 24, 27, 30  # November 2026


def at(day, hour, minute=0):
	return datetime(2026, 11, day, hour, minute)


@contextmanager
def clock(moment):
	with ExitStack() as stack:
		for module in CLOCKED:
			stack.enter_context(patch(f"{module}.now_datetime", return_value=moment))
		yield


def make_user(email, roles, user_type="System User"):
	if not frappe.db.exists("User", email):
		frappe.get_doc(
			{"doctype": "User", "email": email, "first_name": email.split("@")[0], "send_welcome_email": 0,
			 "user_type": user_type, "roles": [{"role": r} for r in roles]}
		).insert(ignore_permissions=True)


def new_ticket(moment, category="Media - General"):
	with clock(moment):
		doc = frappe.get_doc(
			{"doctype": "HD Ticket", "subject": "SD phase 4 test", "description": "Need a poster.",
			 "raised_by": REQUESTER, "sd_service_category": category}
		).insert(ignore_permissions=True)
	return frappe.get_doc("HD Ticket", doc.name)


def request_approval(ticket, moment, **kw):
	with clock(moment):
		return frappe.get_doc(
			{"doctype": "Helpdesk Approval Log", "ticket": ticket, "approval_type": "Financial",
			 "approver": APPROVER, "request_details": "Print budget Rs 12,000", **kw}
		).insert()


def ask(ticket, moment, text="Which size do you need?"):
	with clock(moment):
		return frappe.get_doc(
			{"doctype": "Helpdesk Clarification Log", "ticket": ticket,
			 "clarification_category": "Specification / design details", "description": text}
		).insert()


class TestApprovalsAndClarifications(ServiceDeskTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		frappe.set_user("Administrator")
		make_requester()
		make_user(AGENT, ["Agent", "Department Coordinator"])
		make_user(APPROVER, ["Approver"])
		make_user(AGENT_APPROVER, ["Agent", "Approver"])
		for user, name in ((AGENT, "SD Test Agent"), (AGENT_APPROVER, "SD Test Agent Approver")):
			if not frappe.db.exists("HD Agent", {"user": user}):
				frappe.get_doc({"doctype": "HD Agent", "user": user, "agent_name": name}).insert(ignore_permissions=True)
		media = frappe.get_doc("Helpdesk Department", "Media")
		media.coordinator = AGENT
		if not any(m.user == AGENT for m in media.members):
			media.append("members", {"user": AGENT, "member_role": "Coordinator"})
		media.save(ignore_permissions=True)
		team = frappe.get_doc("HD Team", "Media")
		if not any(u.user == AGENT for u in team.users):
			team.append("users", {"user": AGENT})
			team.save(ignore_permissions=True)
		frappe.clear_cache(doctype="Helpdesk Department")

	def tearDown(self):
		frappe.set_user("Administrator")

	def started_ticket(self, moment):
		t = new_ticket(moment)
		with clock(moment):
			svc.accept(t.sd_current_stage)
			svc.start(t.sd_current_stage)
		return frappe.get_doc("HD Ticket", t.name)

	# ------------------------------------------------------------ approvals

	def test_approval_timing_delay_and_not_charged_to_department(self):
		t = self.started_ticket(at(MON, 9))
		a = request_approval(t.name, at(MON, 10))
		self.assertEqual((a.status, a.sla_target_hours, a.approval_level), ("Pending", 4, 1))
		self.assertEqual(a.due_on, at(MON, 14))
		self.assertEqual(frappe.db.get_value("HD Ticket", t.name, "status"), "Awaiting Approval")
		self.assertEqual(frappe.db.get_value(STAGE, t.sd_current_stage, "status"), "On Hold")

		frappe.set_user(APPROVER)
		with clock(at(TUE, 15)):
			apr.decide(a.name, "Approved", "OK within budget")
		frappe.set_user("Administrator")
		a.reload()
		# Monday 10:00 -> Tuesday 15:00 = 7 h + 6 h = 13 working hours; SLA 4 h -> 9 h delay
		self.assertEqual((a.status, a.pending_minutes, a.delay_minutes, a.sla_state), ("Approved", 780, 540, "Breached"))
		self.assertEqual(frappe.db.get_value("HD Ticket", t.name, "status"), "Open")

		with clock(at(TUE, 16)):
			svc.complete(t.sd_current_stage)
		s = frappe.get_doc(STAGE, t.sd_current_stage)
		# worked Mon 09:00 -> Tue 16:00 (15 h) minus the 13 h approval wait
		self.assertEqual((s.execution_minutes, s.paused_minutes), (120, 780))
		delay = frappe.get_all("Helpdesk Delay Log", {"ticket": t.name, "delay_category": "Approval pending"},
		                       ["responsibility", "dependency_type", "responsible_employee", "working_minutes", "status"])
		self.assertEqual(len(delay), 1)
		self.assertEqual(tuple(delay[0].values()), ("Approver", "External", APPROVER, 780, "Closed"))

	def test_return_and_resubmit_keep_history(self):
		t = self.started_ticket(at(MON, 9))
		a = request_approval(t.name, at(MON, 10))
		frappe.set_user(APPROVER)
		with clock(at(MON, 11)):
			apr.decide(a.name, "Returned for Clarification", "Attach the quotation")
		frappe.set_user("Administrator")
		with clock(at(MON, 12)):
			b = apr.resubmit(a.name, "Print budget Rs 12,000 - quotation attached")
		a.reload()
		self.assertEqual((a.status, a.approver_remarks), ("Returned for Clarification", "Attach the quotation"))
		self.assertEqual((b.status, b.previous_approval, b.resubmission_count), ("Pending", a.name, 1))
		frappe.set_user(APPROVER)
		with clock(at(MON, 13)):
			apr.decide(b.name, "Rejected", "Over budget")
		frappe.set_user("Administrator")
		self.assertEqual(frappe.db.count("Helpdesk Approval Log", {"ticket": t.name}), 2)
		with self.assertRaisesRegex(frappe.ValidationError, "already Rejected"):
			frappe.set_user(APPROVER)
			apr.decide(b.name, "Approved")

	def test_only_authorised_approvers(self):
		t = self.started_ticket(at(MON, 9))
		a = request_approval(t.name, at(MON, 10))
		frappe.set_user(AGENT)
		with self.assertRaises(frappe.PermissionError):
			apr.decide(a.name, "Approved")
		frappe.set_user("Administrator")
		with self.assertRaisesRegex(frappe.PermissionError, "Approver role"):
			request_approval(t.name, at(MON, 11), approver=AGENT)
		frappe.set_user(APPROVER)
		with self.assertRaises(frappe.PermissionError):  # an approver cannot request their own approval
			request_approval(t.name, at(MON, 11))

	def test_approval_request_notifies_and_emails_approver(self):
		"""The approver gets a Helpdesk-panel notification (ticket + approval source) and an e-mail."""
		t = self.started_ticket(at(MON, 9))
		fields = ["type", "app", "document_type", "document_name", "source_doctype", "link"]
		# an approver who works in Helpdesk: panel entry on the ticket (Helpdesk links it to its ticket page)
		with patch("sibbc_servicedesk.services.notify.frappe.sendmail") as sendmail:
			a = request_approval(t.name, at(MON, 10), approver=AGENT_APPROVER)
		rows = frappe.get_all("Notification Log", {"for_user": AGENT_APPROVER, "source_name": a.name}, fields)
		self.assertEqual(len(rows), 1)
		self.assertEqual(tuple(rows[0].values())[:5], ("Service Desk", "helpdesk", "HD Ticket", t.name, "Helpdesk Approval Log"))
		self.assertTrue(rows[0].link.endswith(f"/helpdesk/tickets/{t.name}"))
		sendmail.assert_called_once()
		self.assertEqual(sendmail.call_args.kwargs["recipients"], [AGENT_APPROVER])
		self.assertTrue(sendmail.call_args.kwargs["args"]["doc_link"].endswith(a.name))
		with clock(at(MON, 11)):
			apr.cancel(a.name, "test")
		# an approver without Helpdesk access: desk entry that opens the approval form
		with patch("sibbc_servicedesk.services.notify.frappe.sendmail") as sendmail:
			b = request_approval(t.name, at(MON, 11))
		rows = frappe.get_all("Notification Log", {"for_user": APPROVER, "document_name": b.name}, fields)
		self.assertEqual(len(rows), 1)
		self.assertEqual((rows[0].type, rows[0].document_type, rows[0].link),
		                 ("Service Desk", "Helpdesk Approval Log", f"/app/helpdesk-approval-log/{b.name}"))
		self.assertEqual(sendmail.call_args.kwargs["recipients"], [APPROVER])
		# Frappe must not mail a second copy of the same notification
		from frappe.desk.doctype.notification_settings.notification_settings import is_email_notifications_enabled_for_type

		self.assertFalse(is_email_notifications_enabled_for_type(APPROVER, "Service Desk"))

	def test_approver_decides_from_ticket_page(self):
		t = self.started_ticket(at(MON, 9))
		a = request_approval(t.name, at(MON, 10))
		self.assertEqual(apr.actions_for(t.name), [])  # only the assigned approver gets the buttons
		other = new_ticket(at(MON, 10))
		frappe.set_user(APPROVER)
		self.assertEqual({x["action"] for x in apr.actions_for(t.name)}, {"approve", "reject", "return_approval", "open_approval"})
		self.assertTrue(all(x["approval"] == a.name for x in apr.actions_for(t.name)))
		with self.assertRaisesRegex(frappe.ValidationError, "does not belong"):
			apr.decide_on_ticket(other.name, a.name, "approve")
		with self.assertRaisesRegex(frappe.ValidationError, "Remarks are required"):
			apr.decide_on_ticket(t.name, a.name, "reject")
		with clock(at(MON, 12)):
			apr.decide_on_ticket(t.name, a.name, "approve", "OK")
		self.assertEqual(apr.actions_for(t.name), [])
		frappe.set_user("Administrator")
		self.assertEqual(frappe.db.get_value("Helpdesk Approval Log", a.name, "status"), "Approved")

	def test_approver_without_ticket_access_sees_pending_approvals(self):
		"""babumm (Approver only, no Agent role): the register failed with 'No permission to read HD Ticket'."""
		import frappe.desk.query_report

		t = self.started_ticket(at(MON, 9))
		a = request_approval(t.name, at(MON, 10))
		frappe.set_user(APPROVER)
		self.assertFalse(frappe.has_permission("HD Ticket", "read"))
		res = frappe.desk.query_report.run("Pending Approval Register", filters={})
		self.assertIn(a.name, [r.get("approval") for r in res["result"] if isinstance(r, dict)])
		ticket_col = next(c for c in res["columns"] if c["fieldname"] == "ticket")
		self.assertEqual(ticket_col["fieldtype"], "Data")
		summary = frappe.get_doc("Helpdesk Approval Log", a.name).ticket_summary()
		self.assertEqual((summary.name, summary.subject, summary.can_open), (t.name, t.subject, False))
		frappe.set_user("Administrator")
		res = frappe.desk.query_report.run("Pending Approval Register", filters={})
		self.assertEqual(next(c for c in res["columns"] if c["fieldname"] == "ticket")["fieldtype"], "Link")

	def test_ticket_screen_lists_approvals_and_clarifications(self):
		"""Agent ticket screen: 'Approvals · Clarifications' button shows both histories."""
		from sibbc_servicedesk import api

		t = self.started_ticket(at(MON, 9))
		a = request_approval(t.name, at(MON, 10), amount=12000)
		frappe.set_user(APPROVER)
		with clock(at(TUE, 15)):
			apr.decide(a.name, "Approved", "OK within budget")
		frappe.set_user("Administrator")
		c = ask(t.name, at(TUE, 16), "Which <b>size</b>?")

		frappe.set_user(AGENT)
		out = api.ticket_requests(t.name)
		self.assertEqual([x["name"] for x in out["approvals"]], [a.name])
		got = out["approvals"][0]
		self.assertEqual((got["status"], got["remarks"], got["waiting_hours"], got["pending"]), ("Approved", "OK within budget", 13.0, False))
		self.assertIsNone(got["amount"])  # coordinators/agents do not see amounts (permlevel 1)
		self.assertEqual([x["name"] for x in out["clarifications"]], [c.name])
		self.assertEqual((out["clarifications"][0]["question"], out["clarifications"][0]["pending"]), ("Which size?", True))

		frappe.set_user(APPROVER)  # cannot read the ticket -> no data
		with self.assertRaises(frappe.PermissionError):
			api.ticket_requests(t.name)
		frappe.set_user(REQUESTER)  # requester portal: same requests, no internal figures
		mine = api.ticket_requests(t.name)
		self.assertTrue(mine["requester_view"])
		self.assertEqual([x["name"] for x in mine["approvals"]], [a.name])
		self.assertEqual(mine["approvals"][0]["remarks"], "OK within budget")
		for hidden in ("amount", "sla_state", "waiting_hours", "due_on", "requested_by"):
			self.assertNotIn(hidden, mine["approvals"][0])
		self.assertEqual(mine["clarifications"][0]["question"], "Which size?")
		for hidden in ("sla_state", "waiting_hours", "reminders", "requested_from"):
			self.assertNotIn(hidden, mine["clarifications"][0])
		frappe.set_user("Administrator")
		self.assertEqual(api.ticket_requests(t.name)["approvals"][0]["amount"], 12000)

	def test_ticket_timeline_time_per_department(self):
		"""Agent ticket screen: 'Time & timeline' shows each department's working time, live, plus every event."""
		from sibbc_servicedesk import api

		t = self.started_ticket(at(MON, 9))  # Media accepts and starts at once
		media = t.sd_current_stage
		c = ask(t.name, at(MON, 10))
		clr.record_response(c.name, "A3 please", at=at(MON, 12))  # clarification pause 10-12, not Media's work
		with clock(at(MON, 13)):
			svc.hold(media, "Manual Hold", "Designer in a meeting")  # manual hold stays Media's work time
		with clock(at(MON, 14)):
			svc.resume(media)
		with clock(at(MON, 15)):
			svc.complete(media, "Design done")
		with clock(at(MON, 16)):
			printing = svc.transfer(media, "Printing", "Print 50 copies").name

		# Tuesday 11:00: Printing has not accepted yet, so its acceptance wait is still running
		with clock(at(TUE, 11)), patch("frappe.utils.now_datetime", return_value=at(TUE, 11)):
			out = api.ticket_timeline(t.name)
		stages = {s["name"]: s for s in out["stages"]}
		m, p = stages[media], stages[printing]
		self.assertEqual((m["acceptance_hours"], m["queue_hours"], m["work_hours"], m["paused_hours"], m["after_hours"]), (0, 0, 4.0, 2.0, 1.0))
		self.assertEqual((m["held_hours"], m["handover_hours"], m["running"]), (7.0, 3.0, False))
		self.assertEqual((p["status"], p["acceptance_hours"], p["held_hours"], p["running"]), ("Awaiting Acceptance", 3.0, 3.0, True))
		depts = {d["department"]: d for d in out["departments"]}
		# handover wait (Mon 16 -> Tue 11) is counted once, in Printing's acceptance time
		self.assertEqual((depts["Media"]["held_hours"], depts["Printing"]["held_hours"]), (7.0, 3.0))
		self.assertEqual(out["total_hours"], 10.0)  # Mon 9-17 + Tue 9-11
		self.assertEqual(out["waiting_requester_hours"], 2.0)
		self.assertEqual((out["current"]["department"], out["current"]["running"]), ("Printing", True))
		texts = [e["text"] for e in out["events"]]
		self.assertEqual(texts[0], "Ticket registered")
		order = [
			next(i for i, x in enumerate(texts) if x.startswith(f"Clarification {c.name} asked")),
			texts.index(f"Clarification {c.name} answered by the requester"),
			next(i for i, x in enumerate(texts) if x.startswith("Put on hold (Manual Hold)")),
			texts.index("Resumed work"),
			next(i for i, x in enumerate(texts) if "stage completed" in x and "Media" in x),
			next(i for i, x in enumerate(texts) if "transferred to Printing" in x),
		]
		self.assertEqual(order, sorted(order))
		self.assertEqual(out["events"][texts.index("Resumed work")]["gap_hours"], 1.0)
		# nothing is written: the stored figures stay as last saved
		self.assertEqual(frappe.db.get_value(STAGE, printing, "transfer_wait_minutes"), 0)

		frappe.set_user(REQUESTER)  # staff only
		with self.assertRaises(frappe.PermissionError):
			api.ticket_timeline(t.name)
		frappe.set_user(APPROVER)  # cannot read the ticket
		with self.assertRaises(frappe.PermissionError):
			api.ticket_timeline(t.name)

	def test_pending_approval_blocks_closure(self):
		t = self.started_ticket(at(MON, 9))
		request_approval(t.name, at(MON, 10))
		t.reload()
		t.status = "Resolved"
		with self.assertRaisesRegex(frappe.ValidationError, "approval"):
			t.save(ignore_permissions=True)

	def test_amount_is_restricted_to_finance(self):
		meta = frappe.get_meta("Helpdesk Approval Log")
		self.assertEqual(meta.get_field("amount").permlevel, 1)
		level1 = {p.role for p in meta.permissions if p.permlevel == 1 and p.read}
		self.assertIn("Helpdesk Finance", level1)
		self.assertNotIn("Agent", level1)
		self.assertNotIn("Department Coordinator", level1)

	# ------------------------------------------------------------ clarifications

	def test_clarification_working_hours(self):
		t = self.started_ticket(at(MON, 9))
		c = ask(t.name, at(MON, 14))
		clr.record_response(c.name, "A3", at=at(TUE, 11))
		self.assertEqual(frappe.db.get_value("Helpdesk Clarification Log", c.name, "response_minutes"), 300)  # 3 h + 2 h
		t2 = self.started_ticket(at(FRI, 9))
		c2 = ask(t2.name, at(FRI, 16))
		clr.record_response(c2.name, "A4", at=at(NEXT_MON, 11))
		self.assertEqual(frappe.db.get_value("Helpdesk Clarification Log", c2.name, "response_minutes"), 180)  # 1 h + 2 h

	def test_requester_who_is_an_agent_answers_from_the_agent_screen(self):
		"""Ticket 0517: the requester is also an agent; the reply is stored as 'Sent'."""
		from sibbc_servicedesk.services import ticket_state

		t = self.started_ticket(at(MON, 9))
		frappe.set_user(AGENT)
		c = ask(t.name, at(MON, 10))
		frappe.set_user("Administrator")

		def reply(sender, text):
			frappe.get_doc({"doctype": "Communication", "communication_type": "Communication", "communication_medium": "Email",
			                "sent_or_received": "Sent", "sender": sender, "subject": "Re: " + t.subject, "content": text,
			                "reference_doctype": "HD Ticket", "reference_name": t.name}).insert(ignore_permissions=True)

		reply(AGENT, "Any update?")  # another agent's message is not an answer
		self.assertEqual(frappe.db.get_value("Helpdesk Clarification Log", c.name, "status"), "Pending")
		reply(REQUESTER, "A3 landscape")
		self.assertEqual(frappe.db.get_value("Helpdesk Clarification Log", c.name, "status"), "Responded")
		self.assertEqual(frappe.db.get_value("HD Ticket", t.name, "sd_pending_clarifications"), 0)
		ticket_state.apply_waiting_status(t.name)  # runs after commit in production
		self.assertNotEqual(frappe.db.get_value("HD Ticket", t.name, "status"), "Awaiting Requester")

	def test_portal_reply_answers_clarification_and_notifies_agent(self):
		t = self.started_ticket(at(MON, 9))
		frappe.set_user(AGENT)
		c = ask(t.name, at(MON, 10))
		frappe.set_user("Administrator")
		self.assertEqual(c.requested_from, REQUESTER)
		self.assertEqual(frappe.db.get_value("HD Ticket", t.name, ["status", "sd_operational_stage", "sd_pending_clarifications"]),
		                 ("Awaiting Requester", "Waiting for Requester", 1))
		# the question is on the ticket thread for the requester
		self.assertTrue(frappe.db.exists("Communication", {"reference_name": t.name, "sent_or_received": "Sent", "content": ["like", f"%{c.name}%"]}))

		frappe.set_user(REQUESTER)
		frappe.get_doc("HD Ticket", t.name).create_communication_via_contact("A3 size, landscape please")
		frappe.set_user("Administrator")
		c.reload()
		self.assertEqual(c.status, "Responded")
		self.assertIn("A3 size", c.response)
		self.assertTrue(c.response_communication)
		self.assertTrue(frappe.db.exists("Notification Log", {"for_user": AGENT, "source_name": c.name,
		                                                      "document_name": t.name, "app": "helpdesk"}))
		self.assertEqual(frappe.db.get_value("HD Ticket", t.name, "sd_pending_clarifications"), 0)
		self.assertNotEqual(frappe.db.get_value("HD Ticket", t.name, "status"), "Awaiting Requester")
		self.assertEqual(frappe.db.get_value(STAGE, t.sd_current_stage, "status"), "In Progress")

	def test_multiple_cycles_and_pending_age(self):
		t = self.started_ticket(at(MON, 9))
		c1 = ask(t.name, at(MON, 10), "Size?")
		clr.record_response(c1.name, "A3", at=at(MON, 12))
		c2 = ask(t.name, at(MON, 13), "Colour?")
		with clock(at(MON, 16)):
			timing.refresh_open_records()  # pending age refreshes automatically
		self.assertEqual(frappe.db.get_value("Helpdesk Clarification Log", c2.name, "response_minutes"), 180)
		clr.record_response(c2.name, "Blue", at=at(TUE, 10))
		rows = frappe.get_all("Helpdesk Clarification Log", {"ticket": t.name}, ["status", "response_minutes"], order_by="requested_on")
		# Mon 10-12 = 2 h; Mon 13 -> Tue 10 = 4 h + 1 h
		self.assertEqual([(r.status, r.response_minutes) for r in rows], [("Responded", 120), ("Responded", 300)])
		events = frappe.get_all("Helpdesk Timer Event", {"ticket": t.name, "reason": "Requester Clarification"}, pluck="event", order_by="event_on")
		self.assertEqual(events, ["Pause", "Resume", "Pause", "Resume"])

	def test_pause_rule_follows_configuration(self):
		settings = frappe.get_single("Helpdesk Service Desk Settings")
		for pause in (1, 0):
			settings.pause_sla_on_clarification = pause
			settings.save()
			frappe.clear_document_cache("Helpdesk Service Desk Settings", "Helpdesk Service Desk Settings")
			t = self.started_ticket(at(MON, 9))
			c = ask(t.name, at(MON, 10))
			self.assertEqual(frappe.db.get_value("HD Ticket", t.name, "status"), "Awaiting Requester" if pause else "Open")
			clr.record_response(c.name, "ok", at=at(MON, 13))
			with clock(at(MON, 15)):
				svc.complete(t.sd_current_stage)
			s = frappe.get_doc(STAGE, t.sd_current_stage)
			# 6 h of work, 3 h waiting for the requester: excluded only when the rule says so
			self.assertEqual(s.execution_minutes, 180 if pause else 360)
			# the requester's waiting time is always recorded separately
			self.assertEqual(frappe.db.get_value("Helpdesk Delay Log", {"ticket": t.name, "responsibility": "Requester"}, "working_minutes"), 180)
		settings.pause_sla_on_clarification = 1
		settings.save()

	def test_cancel_requires_reason(self):
		t = self.started_ticket(at(MON, 9))
		c = ask(t.name, at(MON, 10))
		with self.assertRaisesRegex(frappe.ValidationError, "reason is required"):
			clr.cancel(c.name, " ")
		clr.cancel(c.name, "Found the details in the attachment")
		self.assertEqual(frappe.db.get_value("Helpdesk Clarification Log", c.name, "status"), "Cancelled")
		self.assertEqual(frappe.db.get_value(STAGE, t.sd_current_stage, "status"), "In Progress")

	# ------------------------------------------------------------ escalation

	def test_unaccepted_transfer_escalates_and_records_delay(self):
		t = new_ticket(at(MON, 9))
		stage = t.sd_current_stage
		self.assertEqual(frappe.db.get_value(STAGE, stage, "acceptance_due"), at(MON, 13))
		with clock(at(TUE, 12)):
			escalation.run()
			escalation.run()  # idempotent within the repeat window
		logs = frappe.get_all("Helpdesk Escalation Log", {"reference_name": stage}, ["rule", "escalation_level", "notified_users"])
		by_rule = {l.rule: l for l in logs}
		self.assertEqual(set(by_rule), {"Transfer not accepted - coordinator", "Transfer not accepted - head"})
		self.assertIn(AGENT, by_rule["Transfer not accepted - coordinator"].notified_users)
		delay = frappe.get_all("Helpdesk Delay Log", {"reference_name": stage, "source_rule": "Escalation: Transfer Not Accepted"},
		                       ["name", "start_on", "status", "responsibility", "responsible_employee"])
		self.assertEqual(len(delay), 1)
		self.assertEqual((delay[0].start_on, delay[0].status, delay[0].responsibility, delay[0].responsible_employee),
		                 (at(MON, 13), "Open", "Department Coordinator", AGENT))
		with clock(at(TUE, 14)):
			svc.accept(stage)
			escalation.run()
		d = frappe.get_doc("Helpdesk Delay Log", delay[0].name)
		# Monday 13:00 -> Tuesday 14:00 = 4 h + 5 h
		self.assertEqual((d.status, d.end_on, d.working_minutes), ("Closed", at(TUE, 14), 540))

	def test_approval_reminder_before_due(self):
		t = self.started_ticket(at(MON, 9))
		a = request_approval(t.name, at(MON, 10))  # due Monday 14:00
		with clock(at(MON, 12)):
			escalation.run()
		self.assertFalse(frappe.db.exists("Helpdesk Escalation Log", {"reference_name": a.name}))
		with clock(at(MON, 13, 30)):
			escalation.run()
		self.assertTrue(frappe.db.exists("Helpdesk Escalation Log", {"reference_name": a.name, "rule": "Approval reminder"}))
		self.assertEqual(frappe.db.get_value("Helpdesk Approval Log", a.name, "reminder_count"), 1)
		with clock(at(MON, 15)):
			escalation.run()
		self.assertEqual(frappe.db.get_value("Helpdesk Approval Log", a.name, "escalation_level"), 1)
