"""One way to tell people something: an in-app notification plus an e-mail. Never raises.

In-app: a Frappe Notification Log of type "Service Desk". For Helpdesk agents, when the record
belongs to a ticket it references the ticket with ``app = "helpdesk"`` (the record itself is the
*source*), so it shows in the agent screen's notification panel and opens the ticket there (the
approver's decision buttons are on the ticket page). Other users get a desk notification that
opens the record itself (e.g. the approval form).

E-mail: sent here, not by Frappe. Frappe never e-mails "Alert" logs and only e-mails other types
that each user has ticked in Notification Settings, so the type is listed in
``notification_skip_email_types`` (hooks) and this module mails everyone whose e-mail
notifications are enabled. Nobody is notified about their own action.
"""

from __future__ import annotations

import frappe
from frappe import _
from frappe.desk.doctype.notification_log.notification_log import enqueue_create_notification
from frappe.desk.doctype.notification_settings.notification_settings import is_email_notifications_enabled
import html
import re

from frappe.utils import escape_html, get_url_to_form, strip_html

NOTIFICATION_TYPE = "Service Desk"
HELPDESK_APP = "helpdesk"
BANNER_MARK = "sd-ticket-banner"
HEADING_MAX = 80


def ensure_notification_type() -> None:
	if frappe.db.exists("DocType", "Notification Type") and not frappe.db.exists("Notification Type", NOTIFICATION_TYPE):
		frappe.get_doc({"doctype": "Notification Type", "type_name": NOTIFICATION_TYPE, "enabled": 1}).insert(
			ignore_permissions=True
		)


def _type() -> str:
	return NOTIFICATION_TYPE if frappe.db.exists("Notification Type", NOTIFICATION_TYPE) else "Alert"


def ticket_of(doc) -> str | None:
	if doc is None:
		return None
	if doc.doctype == "HD Ticket":
		return doc.name
	return doc.get("ticket") or None


def ticket_heading(ticket: str | None) -> str:
	"""The ticket's subject line as plain text (Frappe stores it HTML-escaped), shortened for e-mail subjects."""
	if not ticket:
		return ""
	heading = " ".join(html.unescape(strip_html(frappe.db.get_value("HD Ticket", ticket, "subject") or "")).split())
	return heading if len(heading) <= HEADING_MAX else heading[: HEADING_MAX - 1].rstrip() + "…"


def tag_subject(subject: str, ticket: str | None, html_out: bool = False) -> str:
	"""Make sure a mail / notification subject names the ticket number and its heading.
	``html_out``: the heading is HTML-escaped (in-app notifications render HTML; headings come from requesters).

	The number goes last ("... - #0558"), Helpdesk's own convention, which Frappe also reads back
	to link a reply to the ticket when the mail client dropped the threading headers."""
	subject = (subject or "").strip()
	heading = ticket_heading(ticket)
	if not ticket or not heading:
		return subject
	has_number = re.search(rf"#{re.escape(str(ticket))}(?!\d)", subject) is not None
	has_heading = heading.rstrip("…").lower() in html.unescape(subject).lower()
	if has_number and has_heading:
		return subject
	if html_out:
		heading = escape_html(heading)
	if has_heading:
		return f"{subject} - #{ticket}"
	if has_number:
		return f"{subject} - {heading}"
	return f"{subject} - {heading} - #{ticket}" if subject else f"{heading} - #{ticket}"


def mail_subject(subject: str, ticket: str | None) -> str:
	"""Plain-text e-mail subject: markup removed, entities decoded, then the ticket tag added."""
	return tag_subject(html.unescape(strip_html(subject or "")), ticket)


def ticket_banner_html(ticket: str | None) -> str:
	"""A one-line "Ticket #0558: heading" block placed at the top of every ticket mail."""
	heading = ticket_heading(ticket)
	if not ticket or not heading:
		return ""
	return (
		f'<div class="{BANNER_MARK}" style="border-left:4px solid #f59e0b;background:#fffbeb;padding:8px 12px;'
		f'margin:0 0 14px 0;font-family:Arial,Helvetica,sans-serif;font-size:14px;line-height:1.4;color:#111827"><b>{escape_html(_("Ticket #{0}").format(ticket))}</b>: '
		f"{escape_html(heading)}</div>"
	)


def ticket_banner_text(ticket: str | None) -> str:
	heading = ticket_heading(ticket)
	return f"{_('Ticket #{0}').format(ticket)}: {heading}\n\n" if ticket and heading else ""


def form_path(doc) -> str:
	return f"/app/{frappe.scrub(doc.doctype).replace('_', '-')}/{doc.name}"


def is_helpdesk_agent(user: str) -> bool:
	try:
		from helpdesk.utils import is_agent

		return bool(is_agent(user))
	except Exception:
		return False


def payload_for(subject: str, message: str, doc=None, for_agent: bool = True) -> dict:
	"""Agents: Helpdesk panel entry on the ticket (Helpdesk points ``link`` at its ticket page).
	Everyone else (e.g. an approver without Helpdesk access): desk entry opening the record."""
	actor = frappe.session.user if frappe.session.user != "Guest" else "Administrator"
	payload = {"type": _type(), "subject": subject, "email_content": message, "from_user": actor}
	if doc is None:
		return payload
	ticket = ticket_of(doc)
	if ticket and for_agent:
		payload.update({"document_type": "HD Ticket", "document_name": ticket, "app": HELPDESK_APP})
		if doc.doctype != "HD Ticket":
			payload.update({"source_doctype": doc.doctype, "source_name": doc.name})
	else:
		payload.update({"document_type": doc.doctype, "document_name": doc.name})
	payload["link"] = form_path(doc)
	return payload


def send(users, subject: str, message: str, doc=None, kind: str | None = None, email: bool = True) -> list[str]:
	actor = frappe.session.user
	in_app_subject = tag_subject(subject, ticket_of(doc), html_out=True)
	recipients = sorted({u for u in (users or []) if u and u not in ("Guest", actor)})
	recipients = [u for u in recipients if frappe.db.get_value("User", u, "enabled")]
	if not recipients:
		return []
	agents = [u for u in recipients if is_helpdesk_agent(u)]
	others = [u for u in recipients if u not in agents]
	try:
		for group, for_agent in ((agents, True), (others, False)):
			if not group:
				continue
			payload = payload_for(in_app_subject, message, doc, for_agent=for_agent)
			if kind:
				payload["type"] = kind
			enqueue_create_notification(group, payload)
	except Exception:
		frappe.log_error(title="Service Desk: notification failed")
		return []
	if email:
		send_email(recipients, subject, message, doc)
	return recipients


def send_email(recipients: list[str], subject: str, message: str, doc=None) -> list[str]:
	to = []
	for user in recipients:
		address = frappe.db.get_value("User", user, "email")
		if address and is_email_notifications_enabled(user):
			to.append(address)
	if not to:
		return []
	note = _("This is an automatic message from the SIBBC Service Desk. Please use the button to respond; replies to this e-mail are not read.")
	ticket = ticket_of(doc)
	subject = mail_subject(subject, ticket)
	banner = ticket_banner_html(ticket) if BANNER_MARK not in (message or "") else ""
	args = {"body_content": subject, "description": f"{banner}{message or ''}<p style='color:#888;font-size:12px'>{note}</p>"}
	kwargs = {}
	if doc is not None:
		args["doc_link"] = get_url_to_form(doc.doctype, doc.name)
		kwargs = {"reference_doctype": doc.doctype, "reference_name": doc.name}
	try:
		frappe.sendmail(
			recipients=to,
			subject=subject,
			template="new_notification",
			args=args,
			header=[_("Service Desk"), "orange"],
			now=frappe.flags.in_test,
			**kwargs,
		)
	except Exception:
		frappe.log_error(title="Service Desk: notification e-mail failed")
		return []
	return to
