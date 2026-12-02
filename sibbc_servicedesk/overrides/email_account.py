"""Park mail from ignored senders (Service Desk Settings) instead of creating tickets.

Helpdesk's ``CustomEmailAccount.get_inbound_mails`` calls the module-level
``helpdesk.overrides.email_account.auto_generated_reason`` by name; wrapping it once extends
Helpdesk's own parking ("Unhandled Email" with a reason, never re-processed). The wrapper is
chained, not replaced, so other apps on the bench (e.g. sibbc_helpdesk, which wraps the same
function for onlinesupport.sibbc.org) keep working, and it does nothing on sites without
this app. If a Helpdesk upgrade removes the function, the wrap is skipped and logged.
"""

import frappe
from helpdesk.overrides import email_account as hd_email_account
from helpdesk.overrides.email_account import CustomEmailAccount

from sibbc_servicedesk.services.inbound import ignored_sender_reason

MARKER = "_sibbc_servicedesk_wrapped"


def _install_wrapper():
	original = getattr(hd_email_account, "auto_generated_reason", None)
	if original is None:
		frappe.log_error(
			title="Service Desk: Helpdesk no longer has auto_generated_reason; ignored-sender filter inactive",
			message="Review sibbc_servicedesk/overrides/email_account.py after the Helpdesk upgrade.",
		)
		return
	if getattr(original, MARKER, False):
		return

	def auto_generated_reason(msg):
		return original(msg) or ignored_sender_reason(msg)

	setattr(auto_generated_reason, MARKER, True)
	hd_email_account.auto_generated_reason = auto_generated_reason


_install_wrapper()


class ServiceDeskEmailAccount(CustomEmailAccount):
	"""Helpdesk's account class unchanged; importing this module installs the wrapper."""
