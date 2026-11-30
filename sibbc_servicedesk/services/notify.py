"""One way to tell people something: Frappe Notification Log (bell icon), which Frappe
also e-mails according to each user's Notification Settings. Never raises."""

from __future__ import annotations

import frappe
from frappe.desk.doctype.notification_log.notification_log import enqueue_create_notification


def send(users, subject: str, message: str, doc=None, kind: str = "Alert") -> list[str]:
	recipients = sorted({u for u in (users or []) if u and u not in ("Guest",)})
	recipients = [u for u in recipients if frappe.db.get_value("User", u, "enabled")]
	if not recipients:
		return []
	payload = {
		"type": kind,
		"subject": subject,
		"email_content": message,
		"from_user": frappe.session.user if frappe.session.user != "Guest" else "Administrator",
	}
	if doc is not None:
		payload["document_type"] = doc.doctype
		payload["document_name"] = doc.name
	try:
		enqueue_create_notification(recipients, payload)
	except Exception:
		frappe.log_error(title="Service Desk: notification failed")
		return []
	return recipients
