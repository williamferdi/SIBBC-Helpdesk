"""Ticket number and heading in the subject and body of every ticket e-mail.

bench --site erp.sibbc.org run-tests --skip-test-records --module sibbc_servicedesk.tests.test_mail_tagging
"""

import email
from email.header import decode_header, make_header

import frappe
from sibbc_servicedesk.tests.utils import ServiceDeskTestCase

from sibbc_servicedesk.services import escalation, notify
from sibbc_servicedesk.tests.test_ticket_integration import REQUESTER, make_requester

HEADING = "SD mail tag test - Christmas poster <A3>"
OUTSIDE = "sd.test.mailtag@example.com"


def queued(ticket: str):
	"""(subject, html, text, raw) of the newest queued mail for the ticket."""
	name = frappe.get_all("Email Queue", {"reference_doctype": "HD Ticket", "reference_name": ticket},
	                      pluck="name", order_by="creation desc", limit=1)[0]
	raw = frappe.db.get_value("Email Queue", name, "message")
	msg = email.message_from_string(raw)
	bodies = {}
	for part in msg.walk():
		if part.get_content_type() in ("text/html", "text/plain") and not part.is_multipart():
			bodies.setdefault(part.get_content_type(), part.get_payload(decode=True).decode(part.get_content_charset() or "utf-8"))
	return str(make_header(decode_header(msg["Subject"]))), bodies.get("text/html", ""), bodies.get("text/plain", ""), raw


class TestMailTagging(ServiceDeskTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		frappe.set_user("Administrator")
		make_requester()
		if not frappe.db.exists("User", OUTSIDE):
			frappe.get_doc({"doctype": "User", "email": OUTSIDE, "first_name": "Mail Tag", "send_welcome_email": 0}).insert(
				ignore_permissions=True
			)
		cls.ticket = frappe.get_doc(
			{"doctype": "HD Ticket", "subject": HEADING, "description": "Poster", "raised_by": REQUESTER,
			 "sd_service_category": "Design and Printing"}
		).insert(ignore_permissions=True).name

	def test_subject_names_number_and_heading_once(self):
		t, h = self.ticket, HEADING
		self.assertEqual(notify.tag_subject(f"Re: {h}", t), f"Re: {h} - #{t}")
		self.assertEqual(notify.tag_subject(f"Approval requested: ticket #{t} (Financial, level 1)", t),
		                 f"Approval requested: ticket #{t} (Financial, level 1) - {h}")
		self.assertEqual(notify.tag_subject("Weekly digest", t), f"Weekly digest - {h} - #{t}")
		done = f"New Media ticket #{t}: {h}"
		self.assertEqual(notify.tag_subject(done, t), done)  # already complete: unchanged
		self.assertEqual(notify.tag_subject(notify.tag_subject("Weekly digest", t), t), f"Weekly digest - {h} - #{t}")
		self.assertEqual(notify.tag_subject(f"Ticket #{t}0 overdue", t), f"Ticket #{t}0 overdue - {h} - #{t}")  # another ticket's number
		self.assertEqual(notify.tag_subject("Anything", None), "Anything")
		self.assertEqual(notify.tag_subject("Weekly digest", t, html_out=True),
		                 f"Weekly digest - SD mail tag test - Christmas poster &lt;A3&gt; - #{t}")  # in-app: escaped
		long = "SD " + "very long heading " * 6
		frappe.db.set_value("HD Ticket", t, "subject", long, update_modified=False)
		self.assertLessEqual(len(notify.ticket_heading(t)), notify.HEADING_MAX)
		self.assertTrue(notify.ticket_heading(t).endswith("…"))
		frappe.db.set_value("HD Ticket", t, "subject", h, update_modified=False)

	def test_helpdesk_reply_mail_is_tagged(self):
		"""A Helpdesk-built reply ("Re: <subject>"): subject and body gain the number and heading."""
		frappe.sendmail(recipients=[OUTSIDE], subject=f"Re: {HEADING}", message="<p>Your poster is ready.</p>",
		                reference_doctype="HD Ticket", reference_name=self.ticket, delayed=True)
		subject, html, text, raw = queued(self.ticket)
		self.assertEqual(subject, f"Re: {HEADING} - #{self.ticket}")
		self.assertEqual(html.count(notify.BANNER_MARK), 1)
		self.assertIn(f"Ticket #{self.ticket}</b>: SD mail tag test - Christmas poster &lt;A3&gt;", html)  # escaped
		self.assertLess(html.index(notify.BANNER_MARK), html.index("Your poster is ready."))
		self.assertTrue(text.startswith(f"Ticket #{self.ticket}: {HEADING}"))
		self.assertIn("<!--recipient-->", raw)  # Frappe's per-recipient placeholders survive

	def test_acknowledgement_gets_heading(self):
		frappe.sendmail(recipients=[OUTSIDE], subject=f"Ticket #{self.ticket}: We've received your request",
		                message="<p>Thanks</p>", reference_doctype="HD Ticket", reference_name=self.ticket, delayed=True)
		self.assertEqual(queued(self.ticket)[0], f"Ticket #{self.ticket}: We've received your request - {HEADING}")

	def test_service_desk_notification_tagged_once(self):
		"""Mails built by notify.py are tagged at source; the queue hook does not add a second banner."""
		notify.send_email([OUTSIDE], f"[Escalation L1] Ticket #{self.ticket} resolution is overdue", "<p>Act now</p>",
		                  doc=frappe.get_doc("HD Ticket", self.ticket))
		subject, html, text, _raw = queued(self.ticket)
		self.assertEqual(subject, f"[Escalation L1] Ticket #{self.ticket} resolution is overdue - {HEADING}")
		self.assertEqual(html.count(notify.BANNER_MARK), 1)
		self.assertEqual(escalation._when("2026-12-08 10:50:22.265564"), "08-12-2026 10:50")

	def test_clarification_question_names_ticket_in_portal_and_mail(self):
		"""The question posted on the requester's ticket thread starts with the ticket line, once (also in its e-mail)."""
		from sibbc_servicedesk.services import clarification

		before = set(frappe.get_all("Email Queue", {"reference_doctype": "HD Ticket", "reference_name": self.ticket}, pluck="name"))
		clarification.post_question(frappe._dict(name="CLR-SD-TEST", description="Which size?", sla_target_hours=8,
		                                          ticket=self.ticket, requested_from=OUTSIDE))
		content = frappe.get_all("Communication", {"reference_doctype": "HD Ticket", "reference_name": self.ticket},
		                         pluck="content", order_by="creation desc", limit=1)[0]
		plain = " ".join(frappe.utils.strip_html(content).split())
		self.assertIn(f"Ticket #{self.ticket}: SD mail tag test - Christmas poster", plain.replace("&lt;", "<").replace("&gt;", ">"))
		self.assertLess(plain.index(f"Ticket #{self.ticket}"), plain.index("We need more information"))
		new = set(frappe.get_all("Email Queue", {"reference_doctype": "HD Ticket", "reference_name": self.ticket}, pluck="name")) - before
		if new:  # mailed when an outgoing account is set up
			subject, html, text, _raw = queued(self.ticket)
			self.assertEqual(subject, f"Re: {HEADING} - #{self.ticket}")
			self.assertEqual(" ".join(frappe.utils.strip_html(html).split()).count(f"Ticket #{self.ticket}"), 1)

	def test_unrelated_mail_untouched(self):
		before = frappe.db.count("Email Queue")
		frappe.sendmail(recipients=[OUTSIDE], subject="SD unrelated", message="<p>Hi</p>", delayed=True)
		name = frappe.get_all("Email Queue", pluck="name", order_by="creation desc", limit=1)[0]
		self.assertEqual(frappe.db.count("Email Queue"), before + 1)
		raw = frappe.db.get_value("Email Queue", name, "message")
		self.assertNotIn(notify.BANNER_MARK, raw)
		self.assertIn("Subject: SD unrelated", raw)
		frappe.db.delete("Email Queue Recipient", {"parent": name})
		frappe.db.delete("Email Queue", name)
