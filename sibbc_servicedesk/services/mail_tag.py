"""Ticket number and heading on every outgoing ticket e-mail, including Helpdesk's own.

Helpdesk core builds its own mails (agent replies "Re: <subject>", the acknowledgement
"Ticket #N: We've received your request", feedback requests ...). Its code is not changed;
instead each queued e-mail that belongs to a ticket is adjusted just before it is stored
(``Email Queue`` before_insert):

* the Subject gets the ticket number and heading (``notify.tag_subject``), and
* the HTML / plain-text body starts with a "Ticket #N: heading" line.

Mails built by this app (notify.py, escalations) are tagged where they are made and are left
alone here. Anything unexpected leaves the mail exactly as it was: a mail is never blocked.
"""

from __future__ import annotations

import email
import html
import re
from email import policy
from email.header import decode_header, make_header

import frappe
from frappe.utils import strip_html

from sibbc_servicedesk.services import notify

BODY_TAG = re.compile(r"<body[^>]*>", re.IGNORECASE)


def ticket_for(doctype: str | None, name: str | None) -> str | None:
	if not doctype or not name:
		return None
	if doctype == "HD Ticket":
		return name
	meta = frappe.get_meta(doctype)
	field = meta.get_field("ticket")
	if field and field.fieldtype == "Link" and field.options == "HD Ticket":
		return frappe.db.get_value(doctype, name, "ticket")
	return None


def tag_ticket_mail(doc, method=None):
	"""Email Queue before_insert."""
	try:
		ticket = ticket_for(doc.reference_doctype, doc.reference_name)
		if not ticket or not doc.message or not frappe.db.exists("HD Ticket", ticket):
			return
		tagged = tag_message(doc.message, ticket)
		if tagged:
			doc.message = tagged
	except Exception:
		frappe.log_error(title="Service Desk: could not add the ticket heading to an e-mail")


def tag_message(raw: str, ticket: str) -> str | None:
	"""Return the MIME message with the ticket tag added, or None when nothing changes."""
	msg = email.message_from_string(raw)
	changed = False

	old = str(make_header(decode_header(msg.get("Subject", "")))).strip()
	new = notify.tag_subject(html.unescape(old), ticket)  # Helpdesk puts the HTML-escaped subject in
	if new != old:
		del msg["Subject"]
		msg["Subject"] = new
		changed = True

	# the message body: the first text/html and first text/plain part that are not attachments
	bodies = {}
	for part in msg.walk():
		ctype = part.get_content_type()
		if part.is_multipart() or ctype not in ("text/html", "text/plain") or ctype in bodies:
			continue
		if part.get_filename() or (part.get("Content-Disposition") or "").lower().startswith("attachment"):
			continue
		charset = part.get_content_charset() or "utf-8"
		bodies[ctype] = (part, charset, part.get_payload(decode=True).decode(charset, errors="replace"))

	# already tagged where it was built (this app's own mails, the clarification question on the
	# thread); the plain line also counts, in case the banner's markup was cleaned on the way
	line = notify.ticket_banner_text(ticket).strip()

	def tagged(text: str) -> bool:
		return notify.BANNER_MARK in text or line in " ".join(html.unescape(strip_html(text)).split())

	if not any(tagged(text) for _part, _cs, text in bodies.values()):
		for ctype, (part, charset, text) in bodies.items():
			if ctype == "text/html":
				banner = notify.ticket_banner_html(ticket)
				match = BODY_TAG.search(text)
				text = text[: match.end()] + banner + text[match.end():] if match else banner + text
			else:
				text = notify.ticket_banner_text(ticket) + text
			del part["Content-Transfer-Encoding"]
			part.set_payload(text, charset=charset)  # re-encoded as Frappe encodes it (quoted-printable)
			changed = True

	return msg.as_string(policy=policy.SMTP) if changed else None
