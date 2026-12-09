"""Phase 5: the 42 MIS reports, dashboard cards, workspaces (spec §12-§14).

bench --site erp.sibbc.org run-tests --skip-test-records --module sibbc_servicedesk.tests.test_reports
"""

import frappe
from frappe.desk.query_report import run as run_report

from sibbc_servicedesk import dashboard
from sibbc_servicedesk.reports.registry import REPORTS
from sibbc_servicedesk.services import approval as apr
from sibbc_servicedesk.services import clarification as clr
from sibbc_servicedesk.services import stage as svc
from sibbc_servicedesk.tests.test_approvals_clarifications import (
	AGENT,
	APPROVER,
	MON,
	TUE,
	ask,
	at,
	clock,
	make_user,
	new_ticket,
	request_approval,
)
from sibbc_servicedesk.tests.test_ticket_integration import make_requester
from sibbc_servicedesk.tests.utils import ServiceDeskTestCase


def rows(name, filters=None):
	result = run_report(name, filters or {})
	return result["result"]


class TestReports(ServiceDeskTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		frappe.set_user("Administrator")
		make_requester()
		make_user(AGENT, ["Agent", "Department Coordinator"])
		make_user(APPROVER, ["Approver"])
		media = frappe.get_doc("Helpdesk Department", "Media")
		media.append("members", {"user": AGENT, "member_role": "Coordinator"})
		media.save(ignore_permissions=True)
		frappe.clear_cache(doctype="Helpdesk Department")
		cls.build_scenario()

	@classmethod
	def build_scenario(cls):
		# 1) Media -> Printing, completed and confirmed
		t1 = new_ticket(at(MON, 9), "Design and Printing")
		with clock(at(MON, 10)):
			svc.accept(t1.sd_current_stage)
			svc.start(t1.sd_current_stage)
		with clock(at(MON, 12)):
			svc.complete(t1.sd_current_stage)
			printing = svc.transfer(t1.sd_current_stage, "Printing", "print it").name
		with clock(at(MON, 15)):
			svc.accept(printing)
			svc.start(printing)
		with clock(at(TUE, 11)):
			svc.complete(printing)
		cls.t1 = t1.name
		# 2) Media ticket with an approval (decided) and a pending one
		t2 = new_ticket(at(MON, 9), "Media - General")
		with clock(at(MON, 9)):
			svc.accept(t2.sd_current_stage)
			svc.start(t2.sd_current_stage)
		a1 = request_approval(t2.name, at(MON, 10), amount=12000)
		frappe.set_user(APPROVER)
		with clock(at(MON, 15)):
			apr.decide(a1.name, "Approved", "ok")
		frappe.set_user("Administrator")
		cls.pending_approval = request_approval(t2.name, at(MON, 16), approval_level=2).name
		cls.t2 = t2.name
		# 3) clarification answered + one pending
		c1 = ask(t2.name, at(TUE, 9))
		clr.record_response(c1.name, "A3", at=at(TUE, 11))
		cls.pending_clarification = ask(t2.name, at(TUE, 12), "Colour?").name
		# 4) pending transfer into IT (not accepted)
		cls.t3 = new_ticket(at(MON, 9), "IT - General").name
		# 5) overlapping manual delays on the Media stage of ticket 2 (Mon 10-14 and 12-16 = 6 h net, 8 h summed)
		stage2 = frappe.db.get_value("HD Ticket", t2.name, "sd_current_stage")
		for start, end in ((at(MON, 10), at(MON, 14)), (at(MON, 12), at(MON, 16))):
			frappe.get_doc(
				{"doctype": "Helpdesk Delay Log", "ticket": t2.name, "stage": stage2, "delay_category": "Manpower shortage",
				 "responsibility": "Service Department", "dependency_type": "Internal", "start_on": start, "end_on": end}
			).insert()

	def tearDown(self):
		frappe.set_user("Administrator")

	# ------------------------------------------------------------ records

	def test_report_records_exist(self):
		self.assertEqual(len(REPORTS), 42)
		for name in REPORTS:
			self.assertTrue(frappe.db.exists("Report", name), name)
			self.assertEqual(frappe.db.get_value("Report", name, "report_type"), "Script Report")
		self.assertEqual(frappe.db.count("Number Card", {"module": "Service Desk"}), 29)
		self.assertEqual(frappe.db.count("Dashboard Chart", {"module": "Service Desk"}), 7)
		for ws in ("Service Desk", "Service Desk Operations", "Service Desk Approvals"):
			self.assertTrue(frappe.db.exists("Workspace", ws), ws)

	def test_every_report_runs(self):
		for name in REPORTS:
			with self.subTest(report=name):
				result = run_report(name, {})
				self.assertIsInstance(result["columns"], list)
				self.assertIsInstance(result["result"], list)

	def test_every_card_returns_a_value(self):
		for name in dashboard.CARD_FUNCTIONS:
			with self.subTest(card=name):
				out = getattr(dashboard, name)()
				self.assertIn("value", out)
				self.assertIn("route", out)
		self.assertGreaterEqual(dashboard.pending_approvals()["value"], 1)
		self.assertGreaterEqual(dashboard.pending_transfers()["value"], 1)

	def test_workspace_cards_show_for_non_admin_roles(self):
		"""babumm (Management Viewer): cards with an empty Document Type were hidden from everyone
		but System Managers, so the dashboards showed only charts."""
		import json

		from frappe.desk.desktop import get_desktop_page

		viewer, approver_only = "sd.test.mgmt@example.com", APPROVER
		make_user(viewer, ["Management Viewer"])
		expected = {
			viewer: ("Service Desk", "Service Desk Operations", "Service Desk Approvals"),
			approver_only: ("Service Desk Approvals",),
		}
		for user, workspaces in expected.items():
			frappe.set_user(user)
			for name in workspaces:
				with self.subTest(user=user, workspace=name):
					ws = frappe.get_doc("Workspace", name)
					page = get_desktop_page(json.dumps({"name": name, "title": ws.title, "public": ws.public}))
					shown = {c.get("number_card_name") for c in page["number_cards"]["items"]}
					self.assertEqual(shown, {c.number_card_name for c in ws.number_cards})
		frappe.set_user("Administrator")
		self.assertFalse(frappe.get_all("Number Card", {"module": "Service Desk", "document_type": ["in", ["", None]]}))

	# ------------------------------------------------------------ figures

	def test_transfer_matrix(self):
		data = {r["from_department"]: r for r in rows("Department Transfer Matrix")}
		self.assertGreaterEqual(data["Media"]["to_printing"], 1)
		self.assertGreaterEqual(data["(New request)"]["to_media"], 2)

	def test_stage_register_timings(self):
		data = [r for r in rows("Department Workflow Stage Register", {"ticket": self.t1}) if r.get("ticket") == self.t1]
		media = next(r for r in data if r["department"] == "Media")
		printing = next(r for r in data if r["department"] == "Printing")
		# accepted Mon 10 (1 h), worked 10-12 (2 h), handover Mon 12 -> accepted Mon 15 (3 h)
		self.assertEqual((media["transfer_wait_hours"], media["execution_hours"], media["handover_wait_hours"]), (1, 2, 3))
		# Printing worked Mon 15 -> Tue 11 = 2 h + 2 h
		self.assertEqual(printing["execution_hours"], 4)

	def test_delays_counted_once(self):
		# scoped to the test ticket: the live site has real Media delays of the same category
		data = rows("Department Delay Analysis", {"department": "Media", "delay_category": "Manpower shortage", "ticket": self.t2})
		top = next(r for r in data if r["delay_category"] == "All categories")
		self.assertEqual((top["sum_hours"], top["net_hours"]), (8, 6))

	def test_approval_reports(self):
		pending = rows("Pending Approval Register")
		self.assertIn(self.pending_approval, [r["approval"] for r in pending])
		self.assertIn("amount", pending[0])  # Administrator may see amounts
		by_approver = {r["approver"]: r for r in rows("Approver-wise Delay Report")}
		# decided after Mon 10 -> 15 = 5 h against a 4 h SLA
		self.assertEqual(by_approver[APPROVER]["decided"], 1)
		self.assertEqual(by_approver[APPROVER]["sla_compliance"], 0)
		levels = {(r["level"], r["approval_type"]) for r in rows("Approval Level Analysis")}
		self.assertTrue({(1, "Financial"), (2, "Financial")} <= levels)

	def test_clarification_reports(self):
		pending = rows("Requester Clarification Pending Register")
		self.assertIn(self.pending_clarification, [r["clarification"] for r in pending])
		repeated = {r["ticket"]: r for r in rows("Repeated Clarification Requests Report")}
		self.assertEqual(repeated[self.t2]["requests"], 2)

	def test_department_summary_and_open(self):
		summary = {r["department"]: r for r in rows("Department-wise Ticket Summary", {"from_date": "2026-11-01", "to_date": "2026-11-30"})}
		self.assertGreaterEqual(summary["Media"]["received"], 1)
		self.assertGreaterEqual(summary["IT"]["open"], 1)
		history = rows("Multi-Department Ticket History", {"from_date": "2026-11-01", "to_date": "2026-11-30"})
		path = next(r["path"] for r in history if r["ticket"] == self.t1)
		self.assertEqual(path, "Media → Printing")

	# ------------------------------------------------------------ scope

	def test_coordinator_sees_only_own_department(self):
		# live data may hold real transfers; the coordinator must see exactly Media's, never IT's
		media_pending = frappe.db.count("Helpdesk Department Handover Log", {"status": "Pending", "to_department": "Media"})
		frappe.set_user(AGENT)
		depts = {r["department"] for r in rows("Department-wise Ticket Summary", {"from_date": "2026-11-01", "to_date": "2026-11-30"})}
		self.assertEqual(depts, {"Media"})
		tickets = {r["ticket"] for r in rows("Daily Ticket Register", {"from_date": "2026-11-01", "to_date": "2026-11-30"})}
		self.assertNotIn(self.t3, tickets)  # IT ticket
		self.assertIn(self.t2, tickets)
		pending = rows("Pending Approval Register")
		self.assertTrue(pending)
		self.assertNotIn("amount", pending[0])  # financial amount hidden from non-finance roles
		self.assertEqual(dashboard.pending_transfers()["value"], media_pending)  # the test's pending transfer is IT's
