"""Department workflow stages, transfers and handovers (spec §5).

One HD Ticket keeps its ID for life. Every visit of a department is a separate
Helpdesk Department Workflow Stage, every move between departments a Helpdesk Department
Handover Log. Actions are server-side functions with their own permission checks;
document controllers, the Helpdesk agent UI and the API all call these.

Stage lifecycle:
  Awaiting Acceptance -> Accepted -> Queued (employee assigned) -> In Progress <-> On Hold
  -> Completed | Returned (sent back / rejected) | Cancelled (reassigned before acceptance)
"""

from __future__ import annotations

import frappe
from frappe import _
from frappe.utils import cint, now_datetime

from sibbc_servicedesk.engine.calendar_loader import minutes_between
from sibbc_servicedesk.services import authz, notify, ticket_state, timers, timing
from sibbc_servicedesk.services.timing import OPEN_STAGE

STAGE = "Helpdesk Department Workflow Stage"
HANDOVER = "Helpdesk Department Handover Log"

# ticket operational stage per stage status
OPERATIONAL = {
	"Transfer Initiated": "Awaiting Acceptance",
	"Awaiting Acceptance": "Awaiting Acceptance",
	"Accepted": "Queued",
	"Queued": "Queued",
	"In Progress": "In Progress",
	"Completed": "Stage Completed",
}
HOLD_OPERATIONAL = {
	"Requester Clarification": "Waiting for Requester",
	"Approval": "Waiting for Approval",
	"Vendor / Material": "Waiting for Vendor/Material",
}
HOLD_DELAY = {
	# timer reason -> (delay category, responsibility, internal/external)
	"Requester Clarification": ("Requester clarification", "Requester", "External"),
	"Approval": ("Approval pending", "Approver", "External"),
	"Vendor / Material": ("Vendor delay", "Vendor", "External"),
	"Manual Hold": ("Other", "Service Department", "Internal"),
	"Other": ("Other", "Service Department", "Internal"),
}


# ------------------------------------------------------------------ helpers


def get_stage(stage) :
	return stage if not isinstance(stage, str) else frappe.get_doc(STAGE, stage)


def current_stage(ticket: str):
	name = frappe.db.get_value("HD Ticket", ticket, "sd_current_stage")
	return frappe.get_doc(STAGE, name) if name else None


def is_ticket_resolved(ticket: str) -> bool:
	"""Resolved / Closed: work restarts only through Helpdesk's reopen (with a reason), which adds a rework stage."""
	return frappe.db.get_value("HD Ticket", ticket, "status_category") == "Resolved"


def require_open_ticket(ticket: str) -> None:
	if is_ticket_resolved(ticket):
		frappe.throw(_("Ticket {0} is resolved or closed. Reopen it with a reason first.").format(ticket))


def open_stages(ticket: str) -> list[str]:
	return frappe.get_all(STAGE, {"ticket": ticket, "status": ["in", OPEN_STAGE]}, pluck="name")


def _save(doc):
	doc.flags.sd_service = True
	doc.flags.ignore_permissions = True
	if doc.doctype == STAGE:
		timing.recompute_stage(doc)
	elif doc.doctype == HANDOVER:
		timing.recompute_handover(doc)
	if doc.is_new():
		doc.insert()
	else:
		doc.save()
	return doc


def _require_status(stage, allowed, action):
	if stage.status not in allowed:
		frappe.throw(
			_("Cannot {0} stage {1} while it is {2}").format(action, stage.name, stage.status),
			title=_("Invalid stage action"),
		)


def _update_ticket(ticket: str, *, save: bool, **values):
	"""Point the ticket at its current stage. ``save`` runs Helpdesk's own logic (team change)."""
	values = {k: v for k, v in values.items()}
	if not save:
		frappe.db.set_value("HD Ticket", ticket, values, update_modified=False)
		return
	doc = frappe.get_doc("HD Ticket", ticket)
	doc.update(values)
	doc.flags.sd_workflow = True
	doc.flags.ignore_permissions = True
	doc.flags.ignore_customer_edit_guard = True
	doc.save()


def _operational(stage) -> str:
	return OPERATIONAL.get(stage.status, "In Progress")


def _department_users(department: str, *roles: str) -> list[str]:
	return frappe.get_cached_doc("Helpdesk Department", department).users_with_role(*roles)


# ------------------------------------------------------------------ creation


def create_stage(ticket, department: str, *, previous=None, transfer_type: str = "Initial", remarks: str | None = None,
                 stage_type: str | None = None, at=None, update_ticket: str = "save"):
	"""New stage + inbound handover for ``department``. ``update_ticket``: 'save' | 'db' | 'none'."""
	ticket = ticket if not isinstance(ticket, str) else frappe.get_doc("HD Ticket", ticket)
	dept = frappe.get_cached_doc("Helpdesk Department", department)
	if not dept.is_service_department or dept.disabled:
		frappe.throw(_("{0} is not an active service department").format(department))
	at = at or now_datetime()
	number = cint(frappe.db.count(STAGE, {"ticket": ticket.name})) + 1
	acc_h, queue_h, proc_h = timing.stage_targets(ticket, department)
	rework = cint(previous.rework_count) + 1 if previous is not None and transfer_type in ("Return", "Reopen") else 0

	stage = frappe.get_doc(
		{
			"doctype": STAGE,
			"ticket": ticket.name,
			"stage_number": number,
			"stage_type": stage_type or ("Rework" if transfer_type == "Return" else _route_stage_type(ticket, department)),
			"is_mandatory": 1,
			"status": "Awaiting Acceptance",
			"department": department,
			"previous_department": previous.department if previous is not None else None,
			"coordinator": dept.coordinator,
			"department_head": dept.department_head,
			"transfer_initiated_on": at,
			"received_on": at,
			"acceptance_target_hours": acc_h,
			"queue_target_hours": queue_h,
			"processing_target_hours": proc_h,
			"acceptance_due": timing.acceptance_due(at, acc_h, department),
			"rework_count": rework,
		}
	)
	_save(stage)

	handover = frappe.get_doc(
		{
			"doctype": HANDOVER,
			"ticket": ticket.name,
			"transfer_type": transfer_type,
			"status": "Pending",
			"from_department": previous.department if previous is not None else None,
			"to_department": department,
			"from_stage": previous.name if previous is not None else None,
			"to_stage": stage.name,
			"requested_by": frappe.session.user,
			"transfer_on": at,
			"receiving_coordinator": dept.coordinator,
			"acceptance_due": stage.acceptance_due,
			"handover_remarks": remarks,
		}
	)
	_save(handover)
	stage.db_set("inbound_handover", handover.name, update_modified=False)

	values = dict(
		sd_current_stage=stage.name,
		sd_stage_count=number,
		sd_operational_stage="Awaiting Acceptance",
	)
	if transfer_type != "Initial":
		values.update(
			sd_service_department=department,
			sd_coordinator=dept.coordinator,
		)
		if dept.hd_team:
			values["agent_group"] = dept.hd_team
		if transfer_type == "Transfer":
			values["sd_transfer_count"] = cint(ticket.get("sd_transfer_count")) + 1
		if transfer_type == "Return":
			values["sd_rework_count"] = cint(ticket.get("sd_rework_count")) + 1
	if update_ticket != "none":
		_update_ticket(ticket.name, save=(update_ticket == "save"), **values)

	if transfer_type == "Initial":
		return stage  # the new-ticket notification already went to the department
	notify.send(
		_department_users(department, "Coordinator", "Head"),
		subject=_("Ticket #{0} awaits acceptance by {1}").format(ticket.name, department),
		message=_("{0} ({1}). From: {2}. Remarks: {3}").format(
			ticket.subject, transfer_type, stage.previous_department or _("new request"), remarks or "-"
		),
		doc=stage,
	)
	return stage


def _route_stage_type(ticket, department: str) -> str:
	category = ticket.get("sd_subcategory") or ticket.get("sd_category")
	if category:
		for row in frappe.get_cached_doc("Helpdesk Service Category", category).default_route:
			if row.department == department and row.stage_type in ("Processing", "Design", "Production", "Quality Check", "Rework", "Delivery"):
				return row.stage_type
	return "Processing"


def ensure_initial_stage(ticket_doc):
	"""First stage when a ticket first gets a service department (insert or later triage)."""
	if not ticket_doc.get("sd_service_department") or ticket_doc.get("sd_current_stage"):
		return None
	if frappe.db.exists(STAGE, {"ticket": ticket_doc.name}):
		return None
	at = ticket_doc.get("sd_registered_on") or ticket_doc.creation
	stage = create_stage(ticket_doc, ticket_doc.sd_service_department, transfer_type="Initial", at=at, update_ticket="db")
	ticket_doc.sd_current_stage = stage.name
	ticket_doc.sd_operational_stage = "Awaiting Acceptance"
	return stage


# ------------------------------------------------------------------ acceptance / assignment / work


def accept(stage, *, assign_to: str | None = None):
	stage = get_stage(stage)
	authz.require_coordinator(stage.department)
	_require_status(stage, ("Transfer Initiated", "Awaiting Acceptance"), _("accept"))
	now = now_datetime()
	stage.accepted_on = now
	stage.status = "Accepted"
	_save(stage)
	_close_inbound_handover(stage, "Accepted", at=now)
	if assign_to:
		return assign(stage, assign_to)
	ticket_state.refresh(stage.ticket)
	return stage


def _close_inbound_handover(stage, status: str, *, at, reason: str | None = None):
	if not stage.inbound_handover:
		return
	handover = frappe.get_doc(HANDOVER, stage.inbound_handover)
	if handover.status != "Pending":
		return
	handover.status = status
	handover.accepted_by = frappe.session.user
	handover.accepted_on = at
	if reason:
		handover.rejection_reason = reason
	_save(handover)
	if handover.from_stage and status == "Accepted":
		prev = frappe.get_doc(STAGE, handover.from_stage)
		prev.handover_accepted_on = at
		_save(prev)


def assign(stage, user: str):
	stage = get_stage(stage)
	authz.require_coordinator(stage.department)
	if not frappe.db.get_value("User", user, "enabled"):
		frappe.throw(_("User {0} is not enabled").format(user))
	if stage.status in ("Transfer Initiated", "Awaiting Acceptance"):
		stage = accept(stage)
	_require_status(stage, ("Accepted", "Queued", "In Progress", "On Hold"), _("assign"))
	stage.assigned_employee = user
	if stage.status == "Accepted":
		stage.status = "Queued"
	_save(stage)
	_assign_ticket(stage.ticket, user)
	ticket_state.refresh(stage.ticket)
	notify.send([user], _("You have been assigned ticket #{0} ({1})").format(stage.ticket, stage.department), "", doc=stage)
	return stage


def _assign_ticket(ticket: str, user: str):
	"""Mirror the stage assignee onto the ticket so it shows in Helpdesk's agent views."""
	from frappe.desk.form.assign_to import add as add_assignment

	try:
		add_assignment({"assign_to": [user], "doctype": "HD Ticket", "name": ticket}, ignore_permissions=True)
	except Exception:
		# already assigned / assignment rule conflicts must not undo the stage action
		frappe.clear_last_message()


def start(stage):
	stage = get_stage(stage)
	authz.require_worker(stage.department, stage.assigned_employee)
	_require_status(stage, ("Accepted", "Queued"), _("start"))
	stage.work_started_on = now_datetime()
	stage.status = "In Progress"
	if not stage.assigned_employee:
		stage.assigned_employee = frappe.session.user
		_assign_ticket(stage.ticket, frappe.session.user)
	_save(stage)
	ticket_state.refresh(stage.ticket)
	return stage


def hold(stage, reason: str = "Manual Hold", remarks: str | None = None, delay_category: str | None = None, reference=None,
         responsible_employee: str | None = None):
	"""Pause execution. Records a Timer Event and an open Delay Log (who is responsible)."""
	stage = get_stage(stage)
	if reference is None:
		authz.require_worker(stage.department, stage.assigned_employee)
		_require_status(stage, ("In Progress", "On Hold"), _("hold"))
	else:
		# approvals / clarifications may be raised at any point while the stage is open
		_require_status(stage, OPEN_STAGE, _("pause"))
	now = now_datetime()
	event = timers.record(stage.ticket, "Pause", scope="Stage", stage=stage.name, reason=reason,
	                      remarks=remarks, reference=reference, at=now)
	category, responsibility, dependency = HOLD_DELAY.get(reason, HOLD_DELAY["Other"])
	delay = frappe.get_doc(
		{
			"doctype": "Helpdesk Delay Log",
			"ticket": stage.ticket,
			"stage": stage.name,
			"department": stage.department,
			"delay_category": delay_category or category,
			"responsibility": responsibility,
			"dependency_type": dependency,
			"responsible_employee": responsible_employee
			or (stage.assigned_employee if responsibility == "Service Department" else None),
			"start_on": now,
			"source": "Automatic",
			"source_rule": f"Stage hold: {reason}",
			"reference_doctype": "Helpdesk Timer Event",
			"reference_name": event,
			"remarks": remarks,
		}
	)
	delay.flags.ignore_permissions = True
	delay.flags.sd_service = True
	delay.insert()
	if stage.status == "In Progress":
		stage.status = "On Hold"
	if delay_category:
		stage.delay_category = delay_category
	if remarks:
		stage.delay_reason = remarks
	_save(stage)
	ticket_state.refresh(stage.ticket)
	return stage


def resume(stage, reason: str = "Manual Hold", reference=None, at=None):
	"""End the pause for this reason/source; the stage runs again when no pause is left open."""
	stage = get_stage(stage)
	if reference is None:
		authz.require_worker(stage.department, stage.assigned_employee)
		_require_status(stage, ("On Hold", "In Progress"), _("resume"))
	elif (reference.doctype, reference.name) not in {
		(k[0], k[1]) for k in timers.open_pause_keys(timers.stage_filters(stage.name))
	}:
		return stage  # nothing open for this source (e.g. the stage was returned meanwhile)
	now = at or now_datetime()  # a response recorded later still resumes at the moment it arrived
	if reference is None:
		# A person resuming ends every manual hold; clarification/approval pauses end with their source.
		open_keys = timers.open_pause_keys(timers.stage_filters(stage.name))
		manual = [timers.key_reason(k) for k in open_keys if not k[1]]
		if not manual and open_keys:
			waiting = ", ".join(f"{k[0]} {k[1]}" for k in open_keys if k[1])
			frappe.throw(_("This stage is waiting for {0}; it resumes automatically when that is answered or decided").format(waiting))
		for manual_reason in manual or [reason]:
			timers.record(stage.ticket, "Resume", scope="Stage", stage=stage.name, reason=manual_reason or reason, at=now)
			_close_hold_delays(stage.name, manual_reason or reason, None, now)
	else:
		timers.record(stage.ticket, "Resume", scope="Stage", stage=stage.name, reason=reason, reference=reference, at=now)
		_close_hold_delays(stage.name, reason, reference, now)
	if stage.status == "On Hold" and not timers.has_open_pause(timers.stage_filters(stage.name)):
		stage.status = "In Progress"
	_save(stage)
	ticket_state.refresh(stage.ticket)
	return stage


def _close_hold_delays(stage_name: str, reason: str, reference, at):
	"""Close the open automatic delay whose pause matches this resume."""
	pauses = frappe.get_all(
		"Helpdesk Timer Event",
		filters={
			"stage": stage_name,
			"scope": "Stage",
			"event": "Pause",
			"reason": reason,
			"reference_doctype": reference.doctype if reference is not None else ["is", "not set"],
			"reference_name": reference.name if reference is not None else ["is", "not set"],
		},
		pluck="name",
	)
	for name in frappe.get_all(
		"Helpdesk Delay Log",
		{"status": "Open", "reference_doctype": "Helpdesk Timer Event", "reference_name": ["in", pauses or [""]]},
		pluck="name",
	):
		delay = frappe.get_doc("Helpdesk Delay Log", name)
		delay.end_on = at
		delay.flags.ignore_permissions = True
		delay.flags.sd_service = True
		delay.save()


def close_open_delays(stage_name: str, at):
	for name in frappe.get_all("Helpdesk Delay Log", {"stage": stage_name, "status": "Open", "source": "Automatic"}, pluck="name"):
		delay = frappe.get_doc("Helpdesk Delay Log", name)
		delay.end_on = at
		delay.flags.ignore_permissions = True
		delay.flags.sd_service = True
		delay.save()


def reopen_stage(ticket_doc, reason: str | None = None):
	"""A reopened ticket gets a fresh stage in its service department (history untouched)."""
	department = ticket_doc.get("sd_service_department")
	if not department or open_stages(ticket_doc.name):
		return None
	last = frappe.get_all(STAGE, {"ticket": ticket_doc.name}, pluck="name", order_by="stage_number desc", limit=1)
	previous = frappe.get_doc(STAGE, last[0]) if last else None
	return create_stage(ticket_doc, department, previous=previous, transfer_type="Reopen", remarks=reason,
	                    stage_type="Rework", update_ticket="db")


def complete(stage, remarks: str | None = None):
	stage = get_stage(stage)
	authz.require_worker(stage.department, stage.assigned_employee)
	_require_status(stage, ("In Progress",), _("complete"))
	busy = frappe.get_all(
		"Helpdesk Activity Log",
		{"stage": stage.name, "status": ["in", ["Pending", "In Progress", "On Hold"]]},
		pluck="name",
	)
	if busy:
		frappe.throw(_("Complete or cancel these activities first: {0}").format(", ".join(busy)))
	now = now_datetime()
	stage.work_completed_on = now
	stage.ended_on = now
	stage.status = "Completed"
	if remarks:
		stage.completion_remarks = remarks
	_save(stage)
	ticket_state.refresh(stage.ticket)
	return stage


# ------------------------------------------------------------------ transfers / returns


def transfer(stage, to_department: str, remarks: str | None = None, stage_type: str | None = None):
	"""Hand the same ticket to another department after this stage is completed."""
	stage = get_stage(stage)
	if not (authz.can_coordinate(stage.department) or stage.assigned_employee == frappe.session.user):
		authz.require(False, _("Only the coordinator, head or assigned employee of {0} can transfer").format(stage.department))
	_require_status(stage, ("Completed",), _("transfer"))
	if stage.name != frappe.db.get_value("HD Ticket", stage.ticket, "sd_current_stage"):
		frappe.throw(_("Only the ticket's current stage can be transferred"))
	if to_department == stage.department:
		frappe.throw(_("Choose a different department"))
	now = now_datetime()
	stage.next_department = to_department
	stage.handover_initiated_on = now
	if remarks:
		stage.handover_remarks = remarks
	_save(stage)
	return create_stage(stage.ticket, to_department, previous=stage, transfer_type="Transfer", remarks=remarks,
	                    stage_type=stage_type, at=now)


def send_back(stage, reason: str, to_department: str | None = None):
	"""Reject an incoming transfer or return work for rework; creates a new stage for the target."""
	stage = get_stage(stage)
	reason = (reason or "").strip()
	if not reason:
		frappe.throw(_("A reason is required to return a ticket"))
	if not (authz.can_coordinate(stage.department) or stage.assigned_employee == frappe.session.user):
		authz.require(False, _("Only the coordinator, head or assigned employee of {0} can return work").format(stage.department))
	_require_status(stage, ("Transfer Initiated", "Awaiting Acceptance", "Accepted", "Queued", "In Progress", "On Hold"), _("return"))
	target = to_department or stage.previous_department
	if not target:
		frappe.throw(_("This is the first stage; choose the department to send it to"))
	busy = frappe.get_all(
		"Helpdesk Activity Log", {"stage": stage.name, "status": ["in", ["In Progress", "On Hold"]]}, pluck="name"
	)
	if busy:
		frappe.throw(_("Stop these running activities first: {0}").format(", ".join(busy)))
	now = now_datetime()
	if timers.has_open_pause(timers.stage_filters(stage.name)):
		for key in timers.open_pause_keys(timers.stage_filters(stage.name)):
			ref_dt, ref_name = key[0], key[1]
			open_reason = frappe.db.get_value(
				"Helpdesk Timer Event",
				{"stage": stage.name, "event": "Pause", "reference_name": ref_name},
				"reason",
			) if ref_name else timers.key_reason(key)
			timers.record(stage.ticket, "Resume", scope="Stage", stage=stage.name, reason=open_reason or "Other",
			              remarks=_("Stage returned"), at=now,
			              reference=frappe._dict(doctype=ref_dt, name=ref_name) if ref_name else None)
	close_open_delays(stage.name, now)
	was_pending = stage.status in ("Transfer Initiated", "Awaiting Acceptance")
	stage.status = "Returned"
	stage.ended_on = now
	stage.next_department = target
	stage.handover_initiated_on = now
	stage.handover_remarks = reason
	_save(stage)
	_close_inbound_handover(stage, "Rejected" if was_pending else "Returned", at=now, reason=reason)
	return create_stage(stage.ticket, target, previous=stage, transfer_type="Return", remarks=reason, at=now)


def reassign_department(ticket_doc, old_stage_name: str, new_department: str, reason: str | None = None):
	"""Department corrected before the stage was accepted: cancel it, open one for the right department."""
	old = frappe.get_doc(STAGE, old_stage_name)
	now = now_datetime()
	old.status = "Cancelled"
	old.ended_on = now
	old.handover_remarks = reason or _("Reassigned to {0}").format(new_department)
	_save(old)
	_close_inbound_handover(old, "Cancelled", at=now, reason=old.handover_remarks)
	previous = frappe.get_doc(STAGE, frappe.db.get_value(HANDOVER, old.inbound_handover, "from_stage")) if (
		old.inbound_handover and frappe.db.get_value(HANDOVER, old.inbound_handover, "from_stage")
	) else None
	return create_stage(ticket_doc, new_department, previous=previous, transfer_type="Reassignment",
	                    remarks=old.handover_remarks, at=now, update_ticket="db")


# ------------------------------------------------------------------ requester confirmation


def request_confirmation(ticket: str, remarks: str | None = None):
	require_open_ticket(ticket)
	stage = current_stage(ticket)
	if stage is None or stage.status != "Completed":
		frappe.throw(_("Complete the current stage before asking the requester to confirm"))
	if not (authz.can_coordinate(stage.department) or stage.assigned_employee == frappe.session.user):
		authz.require(False, _("Only the coordinator, head or assigned employee can request confirmation"))
	doc = frappe.get_doc("HD Ticket", ticket)
	doc.sd_delivered_on = now_datetime()
	doc.sd_operational_stage = "Awaiting Requester Confirmation"
	doc.status = "Awaiting Confirmation"
	doc.flags.sd_workflow = True
	doc.flags.ignore_permissions = True
	doc.save()
	requester = frappe.db.get_value("User", {"name": doc.raised_by}) if doc.raised_by else None
	notify.send(
		[requester] if requester else [],
		subject=_("Please confirm ticket #{0} is complete").format(ticket),
		message=_("{0}<br>{1}<br>Open the ticket in the Helpdesk portal and choose 'Confirm completion', or reply if something is wrong.").format(doc.subject, remarks or ""),
		doc=doc,
	)
	return doc


def _same_email(a: str | None, b: str | None) -> bool:
	return bool(a and b) and a.strip().lower() == b.strip().lower()


def is_requester_awaiting_confirmation(ticket: str) -> bool:
	status, raised_by = frappe.db.get_value("HD Ticket", ticket, ["status", "raised_by"]) or (None, None)
	return status == "Awaiting Confirmation" and _same_email(frappe.session.user, raised_by)


def confirm_completion(ticket: str, rating: int | None = None, comment: str | None = None):
	"""Requester confirms delivery (with their satisfaction rating 1-5, spec §4 requester feedback)."""
	doc = frappe.get_doc("HD Ticket", ticket)
	user = frappe.session.user
	is_requester = _same_email(user, doc.raised_by)
	dept = doc.get("sd_service_department")
	if not (is_requester or authz.can_coordinate(dept)):
		authz.require(False, _("Only the requester can confirm completion"))
	if doc.status != "Awaiting Confirmation":
		frappe.throw(_("Ticket {0} is not awaiting confirmation").format(ticket))
	if rating not in (None, ""):
		rating = cint(rating)
		if not 1 <= rating <= 5:
			frappe.throw(_("Rating must be between 1 and 5"))
		doc.feedback_rating = rating / 5.0  # Helpdesk stores ratings as 0-1
		if comment:
			doc.feedback_extra = comment
	elif is_requester and doc.has_agent_replied and frappe.db.get_single_value("HD Settings", "is_feedback_mandatory"):
		# same condition as Helpdesk's own feedback rule, with a clearer message
		frappe.throw(_("Please rate the service from 1 to 5 when confirming"))
	now = now_datetime()
	doc.sd_confirmed_on = now
	doc.sd_confirmation_minutes = minutes_between(doc.sd_delivered_on, now, department=dept) if doc.sd_delivered_on else 0
	doc.status = "Resolved"
	doc.flags.sd_workflow = True
	doc.flags.ignore_permissions = True
	doc.flags.ignore_customer_edit_guard = True
	doc.save()
	return doc


# ------------------------------------------------------------------ actions for UIs


def available_actions(ticket: str) -> list[dict]:
	"""Actions the session user may take on the ticket's current stage (for the agent UI)."""
	stage = current_stage(ticket)
	actions = []
	if is_requester_awaiting_confirmation(ticket):
		# a requester who is also an agent sees the agent screen, not the portal button
		actions.append({"action": "confirm_completion", "label": _("Confirm completion and rate")})
	if stage is None or is_ticket_resolved(ticket):
		return actions
	coord = authz.can_coordinate(stage.department)
	worker = authz.can_work(stage.department, stage.assigned_employee)
	s = stage.status
	if coord and s in ("Transfer Initiated", "Awaiting Acceptance"):
		actions.append({"action": "accept", "label": _("Accept for {0}").format(stage.department)})
	if coord and s in ("Transfer Initiated", "Awaiting Acceptance", "Accepted", "Queued", "In Progress", "On Hold"):
		actions.append({"action": "assign", "label": _("Assign employee")})
	if worker and s in ("Accepted", "Queued"):
		actions.append({"action": "start", "label": _("Start work")})
	if worker and s == "In Progress":
		actions.append({"action": "hold", "label": _("Put on hold")})
		actions.append({"action": "complete", "label": _("Complete stage")})
	if worker and s == "On Hold":
		actions.append({"action": "resume", "label": _("Resume work")})
	if (coord or stage.assigned_employee == frappe.session.user) and s == "Completed":
		actions.append({"action": "transfer", "label": _("Transfer to department")})
		if frappe.db.get_value("HD Ticket", ticket, "status") != "Awaiting Confirmation":
			actions.append({"action": "request_confirmation", "label": _("Ask requester to confirm")})
	if (coord or stage.assigned_employee == frappe.session.user) and s in OPEN_STAGE:
		actions.append({"action": "send_back", "label": _("Return / reject")})
	return actions


def perform(ticket: str, action: str, **kwargs):
	require_open_ticket(ticket)
	stage = current_stage(ticket)
	if stage is None:
		frappe.throw(_("Ticket {0} has no workflow stage yet").format(ticket))
	if action == "accept":
		return accept(stage, assign_to=kwargs.get("assign_to"))
	if action == "assign":
		return assign(stage, kwargs.get("user") or frappe.session.user)
	if action == "start":
		return start(stage)
	if action == "hold":
		return hold(stage, kwargs.get("reason") or "Manual Hold", kwargs.get("remarks"), kwargs.get("delay_category"))
	if action == "resume":
		return resume(stage, kwargs.get("reason") or "Manual Hold")
	if action == "complete":
		return complete(stage, kwargs.get("remarks"))
	if action == "transfer":
		return transfer(stage, kwargs.get("to_department"), kwargs.get("remarks"), kwargs.get("stage_type"))
	if action == "send_back":
		return send_back(stage, kwargs.get("reason"), kwargs.get("to_department"))
	if action == "request_confirmation":
		return request_confirmation(ticket, kwargs.get("remarks"))
	frappe.throw(_("Unknown action {0}").format(action))
