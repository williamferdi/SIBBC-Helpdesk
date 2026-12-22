"""Requester clarification response tracking (spec §7).

Raise -> the question is posted on the ticket thread (portal + e-mail when configured), the
ticket waits for the requester, the stage pauses (excluded per settings) -> the requester's
reply (portal or e-mail) marks it Responded automatically -> agent notified, ticket back in
the processing queue. Every request and response is its own record.
"""

from __future__ import annotations

import frappe
from frappe import _
from frappe.utils import cstr, flt, get_datetime, now_datetime, strip_html

from sibbc_servicedesk.engine.calendar_loader import due_after, minutes_between
from sibbc_servicedesk.services import authz, notify, ticket_state, waits

CLARIFICATION = "Helpdesk Clarification Log"
REASON = "Requester Clarification"


def sla_hours(ticket: str) -> float:
	rule = frappe.db.get_value("HD Ticket", ticket, "sd_sla_rule") or frappe.db.get_single_value(
		"Helpdesk Service Desk Settings", "default_sla_rule"
	)
	return flt(frappe.db.get_value("Helpdesk SLA Rule", rule, "clarification_hours")) if rule else 0.0


def compute(doc) -> None:
	end = doc.response_on or (now_datetime() if doc.status == "Pending" else doc.modified)
	doc.response_minutes = minutes_between(doc.requested_on, end, department=doc.department)
	target = flt(doc.sla_target_hours)
	if not target:
		doc.sla_state = None
		return
	within = flt(doc.response_minutes) <= target * 60
	if doc.status == "Responded":
		doc.sla_state = "Met" if within else "Breached"
	elif doc.status == "Pending":
		doc.sla_state = "Within SLA" if within else "Breached"


# ------------------------------------------------------------------ controller hooks


def before_insert(doc):
	ticket = frappe.db.get_value(
		"HD Ticket", doc.ticket, ["sd_current_stage", "sd_service_department", "raised_by", "status_category"], as_dict=True
	)
	if not ticket:
		frappe.throw(_("Ticket {0} not found").format(doc.ticket))
	if ticket.status_category == "Resolved":
		frappe.throw(_("Ticket {0} is already resolved").format(doc.ticket))
	for field in ("response_on", "response", "response_communication", "cancel_reason",
	              "reminder_count", "last_reminder_on", "escalation_level", "last_escalated_on"):
		doc.set(field, None)
	doc.status = "Pending"
	doc.stage = ticket.sd_current_stage
	doc.department = (
		frappe.db.get_value("Helpdesk Department Workflow Stage", doc.stage, "department") if doc.stage else None
	) or ticket.sd_service_department
	if not doc.flags.get("sd_service") and doc.department:
		authz.require_worker(doc.department)
	doc.requested_by = frappe.session.user
	doc.requested_from = (doc.requested_from or ticket.raised_by or "").strip()
	if not doc.requested_from:
		frappe.throw(_("The ticket has no requester e-mail to ask"))
	doc.requested_on = now_datetime()
	doc.sla_target_hours = sla_hours(doc.ticket)
	doc.due_on = due_after(doc.requested_on, doc.sla_target_hours, department=doc.department) if doc.sla_target_hours else None
	compute(doc)


def after_insert(doc):
	post_question(doc)
	waits.pause_for(doc, REASON, remarks=doc.description)
	ticket_state.apply_waiting_status(doc.ticket)


def post_question(doc):
	"""Put the question on the ticket thread so the requester sees it in the portal / e-mail."""
	html = notify.ticket_banner_html(doc.ticket) + _("<p><b>We need more information to continue (ref. {0}):</b></p>{1}<p>{2}</p>").format(
		doc.name,
		frappe.utils.escape_html(doc.description).replace("\n", "<br>"),
		_("Please reply to this message.") + (
			" " + _("Requested response within {0} working hours.").format(flt(doc.sla_target_hours)) if doc.sla_target_hours else ""
		),
	)
	ticket = frappe.get_doc("HD Ticket", doc.ticket)
	try:
		ticket.reply_via_agent(message=html, to=doc.requested_from)
		return
	except Exception:
		# no outgoing e-mail account / not an HD Agent: still record the question on the thread
		frappe.clear_last_message()
	frappe.get_doc(
		{
			"doctype": "Communication",
			"communication_type": "Communication",
			"communication_medium": "",
			"content": html,
			"reference_doctype": "HD Ticket",
			"reference_name": doc.ticket,
			"sender": frappe.session.user,
			"sender_full_name": frappe.utils.get_fullname(),
			"recipients": doc.requested_from,
			"sent_or_received": "Sent",
			"status": "Linked",
			"subject": f"Re: {ticket.subject}",
		}
	).insert(ignore_permissions=True)


# ------------------------------------------------------------------ actions


def _get(clarification):
	return clarification if not isinstance(clarification, str) else frappe.get_doc(CLARIFICATION, clarification)


def _save(doc):
	compute(doc)
	doc.flags.sd_service = True
	doc.flags.ignore_permissions = True
	doc.save()
	return doc


def record_response(clarification, response: str, at=None, communication: str | None = None, apply_status: bool = True):
	doc = _get(clarification)
	if doc.status != "Pending":
		return doc
	doc.status = "Responded"
	doc.response_on = at or now_datetime()
	doc.response = cstr(response)[:10000]
	doc.response_communication = communication
	_save(doc)
	waits.resume_for(doc, REASON, at=doc.response_on)
	if apply_status:
		ticket_state.apply_waiting_status(doc.ticket)
	else:
		ticket_state.refresh(doc.ticket)
	notify_handlers(doc)
	return doc


def notify_handlers(doc):
	users = [doc.requested_by]
	if doc.stage:
		users.append(frappe.db.get_value("Helpdesk Department Workflow Stage", doc.stage, "assigned_employee"))
	assigned = frappe.parse_json(frappe.db.get_value("HD Ticket", doc.ticket, "_assign") or "[]") or []
	users.extend(assigned)
	notify.send(
		users,
		subject=_("Requester responded to clarification {0} (ticket #{1})").format(doc.name, doc.ticket),
		message=frappe.utils.escape_html(cstr(doc.response)[:1000]),
		doc=doc,
	)


def respond_on_behalf(clarification, response: str):
	"""An agent records a response received by phone / in person."""
	doc = _get(clarification)
	if doc.department:
		authz.require_worker(doc.department)
	if not (response or "").strip():
		frappe.throw(_("Enter the requester's response"))
	return record_response(doc, _("(Recorded by {0}) {1}").format(frappe.session.user, response))


def cancel(clarification, reason: str):
	doc = _get(clarification)
	if not (reason or "").strip():
		frappe.throw(_("A reason is required to cancel a clarification request"))
	if doc.department:
		authz.require_worker(doc.department)
	if doc.status != "Pending":
		frappe.throw(_("Only pending clarifications can be cancelled"))
	doc.status = "Cancelled"
	doc.cancel_reason = reason
	_save(doc)
	waits.resume_for(doc, REASON)
	ticket_state.apply_waiting_status(doc.ticket)
	return doc


# ------------------------------------------------------------------ incoming replies


def on_communication(comm, method=None):
	"""Communication.after_insert: a requester reply answers the pending clarification(s).

	Portal and e-mail replies arrive as "Received". A requester who is also an agent answers
	from the agent screen, which stores the reply as "Sent"; that counts only when it comes from
	the person the clarification was addressed to. The Helpdesk status is recomputed after commit
	(Helpdesk saves the ticket itself while handling the reply, so it is not saved here)."""
	if comm.reference_doctype != "HD Ticket" or not comm.reference_name:
		return
	if comm.sent_or_received not in ("Received", "Sent") or comm.communication_type not in (None, "", "Communication"):
		return
	pending = frappe.get_all(
		CLARIFICATION, {"ticket": comm.reference_name, "status": "Pending"}, ["name", "requested_from", "requested_by"],
		order_by="requested_on asc",
	)
	if not pending:
		return
	sender = (comm.sender or "").strip().lower()
	if comm.sent_or_received == "Sent":
		sender = sender or (comm.owner or "").strip().lower()
	raised_by = (frappe.db.get_value("HD Ticket", comm.reference_name, "raised_by") or "").strip().lower()
	text = strip_html(cstr(comm.content)).strip()
	at = get_datetime(comm.communication_date or comm.creation or now_datetime())
	answered = False
	for row in pending:
		target = (row.requested_from or "").strip().lower()
		if comm.sent_or_received == "Sent":
			# the question itself is a "Sent" message from the person who asked
			if not sender or sender != target or sender == (row.requested_by or "").strip().lower():
				continue
		elif sender and sender not in {target, raised_by}:
			continue
		record_response(row.name, text, at=at, communication=comm.name, apply_status=False)
		answered = True
	if answered:
		frappe.enqueue(
			"sibbc_servicedesk.services.ticket_state.apply_waiting_status",
			ticket=comm.reference_name,
			queue="short",
			enqueue_after_commit=True,
		)
