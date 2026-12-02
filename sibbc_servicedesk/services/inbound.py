"""Incoming e-mail: senders whose mail must never become a ticket (spec §16 channel control).

Helpdesk parks machine mail (bounces, auto-submitted) as "Unhandled Email" through its
module-level ``auto_generated_reason(msg)``. We extend that check with the configurable
*Ignored Sender Addresses* list (Service Desk Settings), e.g. the old Spiceworks helpdesk
that still copies helpdesk@sibbc.org, and Google account alerts. Parked mail is kept for
review and is not fetched again (Helpdesk's ``is_parked``).

The bench serves several sites from one process, so the check only applies on sites where
this app is installed.
"""

from __future__ import annotations

from email.utils import parseaddr

import frappe

APP = "sibbc_servicedesk"
DEFAULT_IGNORED = ("help@sibbc.on.spiceworks.com", "no-reply@accounts.google.com")


def _app_installed() -> bool:
	try:
		return APP in frappe.get_installed_apps()
	except Exception:
		return False


def ignored_patterns() -> list[str]:
	raw = frappe.db.get_single_value("Helpdesk Service Desk Settings", "ignored_sender_addresses") or ""
	return [line.strip().lower() for line in raw.replace(",", "\n").splitlines() if line.strip()]


def sender_ignored(address: str, patterns: list[str]) -> bool:
	address = (address or "").strip().lower()
	if not address:
		return False
	domain = address.rsplit("@", 1)[-1]
	for pattern in patterns:
		if pattern.startswith("@") and domain == pattern[1:]:
			return True
		if address == pattern:
			return True
	return False


def ignored_sender_reason(msg) -> str | None:
	"""Reason text when ``msg`` (email.message.Message) comes from an ignored sender, else None.

	Starts with "Auto-Submitted" so that, should the mail reply to an existing ticket,
	Helpdesk notes it as an automatic reply rather than a delivery failure.
	"""
	if not _app_installed():
		return None
	address = parseaddr(msg.get("From") or "")[1]
	if sender_ignored(address, ignored_patterns()):
		return f"Auto-Submitted: ignored sender {address.lower()} (Service Desk Settings)"
	return None
