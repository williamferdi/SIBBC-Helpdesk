"""One way to tell people something: an in-app notification plus an e-mail. Never raises.

In-app: a Frappe Notification Log of type "Service Desk". When the record belongs to a ticket
it references the ticket with ``app = "helpdesk"`` (the record itself is the *source*), so it
shows in the Helpdesk agent screen's notification panel and opens the ticket there; ``link``
points the desk bell at the record itself (e.g. the approval form, where the decision buttons are).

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
from frappe.utils import get_url_to_form, strip_html

NOTIFICATION_TYPE = "Service Desk"
HELPDESK_APP = "helpdesk"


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


def form_path(doc) -> str:
	return f"/app/{frappe.scrub(doc.doctype).replace('_', '-')}/{doc.name}"


def payload_for(subject: str, message: str, doc=None) -> dict:
	actor = frappe.session.user if frappe.session.user != "Guest" else "Administrator"
	payload = {"type": _type(), "subject": subject, "email_content": message, "from_user": actor}
	if doc is None:
		return payload
	ticket = ticket_of(doc)
	if ticket:
		payload.update({"document_type": "HD Ticket", "document_name": ticket, "app": HELPDESK_APP})
		if doc.doctype != "HD Ticket":
			payload.update({"source_doctype": doc.doctype, "source_name": doc.name})
	else:
		payload.update({"document_type": doc.doctype, "document_name": doc.name})
	payload["link"] = form_path(doc)
	return payload


def send(users, subject: str, message: str, doc=None, kind: str | None = None, email: bool = True) -> list[str]:
	actor = frappe.session.user
	recipients = sorted({u for u in (users or []) if u and u not in ("Guest", actor)})
	recipients = [u for u in recipients if frappe.db.get_value("User", u, "enabled")]
	if not recipients:
		return []
	payload = payload_for(subject, message, doc)
	if kind:
		payload["type"] = kind
	try:
		enqueue_create_notification(recipients, payload)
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
	args = {"body_content": subject, "description": f"{message or ''}<p style='color:#888;font-size:12px'>{note}</p>"}
	kwargs = {}
	if doc is not None:
		args["doc_link"] = get_url_to_form(doc.doctype, doc.name)
		kwargs = {"reference_doctype": doc.doctype, "reference_name": doc.name}
	try:
		frappe.sendmail(
			recipients=to,
			subject=strip_html(subject),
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
