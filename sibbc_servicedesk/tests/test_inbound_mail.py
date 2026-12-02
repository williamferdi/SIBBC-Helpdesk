"""Incoming e-mail: ignored senders are parked, real mail becomes a ticket; time-zone aliases.

bench --site erp.sibbc.org run-tests --skip-test-records --module sibbc_servicedesk.tests.test_inbound_mail
"""

from email import message_from_string
from unittest.mock import patch

import frappe

from sibbc_servicedesk.services import inbound
from sibbc_servicedesk.tests.utils import ServiceDeskTestCase


def mail(sender: str, subject: str = "SD inbound test") -> object:
	return message_from_string(f"From: {sender}\nTo: helpdesk@sibbc.org\nSubject: {subject}\nMessage-ID: <sd-test@x>\n\nHello")


class TestInboundMail(ServiceDeskTestCase):
	def test_default_list_is_seeded(self):
		patterns = inbound.ignored_patterns()
		self.assertIn("help@sibbc.on.spiceworks.com", patterns)
		self.assertIn("no-reply@accounts.google.com", patterns)

	def test_matching(self):
		patterns = ["help@sibbc.on.spiceworks.com", "@noise.example"]
		self.assertTrue(inbound.sender_ignored("Help@SIBBC.on.spiceworks.com", patterns))
		self.assertTrue(inbound.sender_ignored("anyone@noise.example", patterns))
		self.assertFalse(inbound.sender_ignored("baptistmatrichss@gmail.com", patterns))
		self.assertFalse(inbound.sender_ignored("", patterns))

	def test_helpdesk_parking_check_includes_ignored_senders(self):
		# importing the override installs the wrapper around Helpdesk's own check
		import sibbc_servicedesk.overrides.email_account  # noqa: F401
		from helpdesk.overrides import email_account as hd

		reason = hd.auto_generated_reason(mail("SIBBC Help Desk <help@sibbc.on.spiceworks.com>"))
		self.assertTrue(reason and reason.startswith("Auto-Submitted: ignored sender"))
		self.assertIsNone(hd.auto_generated_reason(mail("School <baptistmatrichss@gmail.com>")))
		if frappe.db.exists("Email Account", "HelpDesk"):
			self.assertEqual(frappe.get_doc("Email Account", "HelpDesk").__class__.__name__, "ServiceDeskEmailAccount")

	def test_check_is_inactive_on_other_sites(self):
		with patch.object(inbound, "_app_installed", return_value=False):
			self.assertIsNone(inbound.ignored_sender_reason(mail("help@sibbc.on.spiceworks.com")))

	def test_ticket_from_mail_with_legacy_time_zone(self):
		"""The incident: System Settings time zone 'Asia/Calcutta' broke every ticket insert."""
		with patch("sibbc_servicedesk.engine.calendar_loader.get_system_timezone", return_value="Asia/Calcutta"):
			from sibbc_servicedesk.engine.calendar_loader import due_after

			self.assertIsNotNone(due_after(frappe.utils.now_datetime(), 4))
			t = frappe.get_doc(
				{"doctype": "HD Ticket", "subject": "SD inbound tz test", "raised_by": "someone@example.com",
				 "description": "from e-mail"}
			).insert(ignore_permissions=True)
			self.assertTrue(t.sd_first_response_due)
