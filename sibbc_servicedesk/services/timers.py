"""Pause / resume events (Helpdesk Timer Event) and the paused intervals they imply.

Several pauses may overlap (e.g. a clarification and an approval at the same time).
Each pause is paired with the resume that names the same source (reference doc, or the
reason when there is none); the paused time is the union of those intervals, so overlaps
are never counted twice, and a stage only resumes when no pause is left open.
"""

from __future__ import annotations

import frappe
from frappe.utils import get_datetime, now_datetime

from sibbc_servicedesk.engine import intervals as iv


def record(ticket: str, event: str, *, scope: str, stage: str | None = None, activity: str | None = None,
           reason: str = "Manual Hold", remarks: str | None = None, reference=None, at=None) -> str:
	doc = frappe.get_doc(
		{
			"doctype": "Helpdesk Timer Event",
			"ticket": ticket,
			"scope": scope,
			"stage": stage,
			"activity": activity,
			"event": event,
			"event_on": at or now_datetime(),
			"reason": reason,
			"recorded_by": frappe.session.user,
			"remarks": remarks,
			"reference_doctype": reference.doctype if reference is not None else None,
			"reference_name": reference.name if reference is not None else None,
		}
	)
	doc.flags.ignore_permissions = True
	doc.insert()
	return doc.name


REASON_SETTING = {
	"Requester Clarification": "pause_sla_on_clarification",
	"Approval": "pause_sla_on_approval",
	"Vendor / Material": "pause_sla_on_vendor",
}


def excluded_reasons() -> tuple[str, ...]:
	"""Pause reasons excluded from department execution / ticket resolution time (settings §7.4).
	Manual or internal holds are never excluded: they stay the department's time."""
	settings = frappe.get_cached_doc("Helpdesk Service Desk Settings")
	return tuple(reason for reason, field in REASON_SETTING.items() if settings.get(field))


def _events(filters: dict, reasons=None) -> list:
	filters = dict(filters)
	if reasons is not None:
		filters["reason"] = ["in", list(reasons) or [""]]
	return frappe.get_all(
		"Helpdesk Timer Event",
		filters=filters,
		fields=["event", "event_on", "reason", "stage", "reference_doctype", "reference_name"],
		order_by="event_on asc, creation asc",
	)


def _key(e) -> tuple:
	return (e.reference_doctype or "", e.reference_name or "", "" if e.reference_name else f"{e.stage or ''}|{e.reason or ''}")


def paired_intervals(filters: dict, reasons=None) -> list[tuple]:
	"""[(pause_start, pause_end or None)] per source, in chronological order.
	``reasons`` limits to those pause reasons (None = all)."""
	open_by_key: dict[tuple, object] = {}
	out = []
	for e in _events(filters, reasons):
		k = _key(e)
		if e.event == "Pause":
			open_by_key.setdefault(k, get_datetime(e.event_on))
		elif e.event == "Resume" and k in open_by_key:
			out.append((open_by_key.pop(k), get_datetime(e.event_on)))
	out.extend((start, None) for start in open_by_key.values())
	return out


def key_reason(key: tuple) -> str:
	"""The pause reason stored in a key without a reference ("stage|reason")."""
	return key[2].split("|", 1)[-1] if key[2] else ""


def open_pause_keys(filters: dict) -> list[tuple]:
	return [k for k, _ in _open(filters).items()]


def _open(filters: dict) -> dict:
	open_by_key = {}
	for e in _events(filters):
		k = _key(e)
		if e.event == "Pause":
			open_by_key.setdefault(k, e)
		elif e.event == "Resume":
			open_by_key.pop(k, None)
	return open_by_key


def has_open_pause(filters: dict) -> bool:
	return bool(_open(filters))


def stage_filters(stage: str) -> dict:
	return {"stage": stage, "scope": "Stage"}


def activity_filters(activity: str) -> dict:
	return {"activity": activity, "scope": "Activity"}


def merged(intervals: list[tuple]) -> list[tuple]:
	now = now_datetime()
	return iv.merge([(s, e or now) for s, e in intervals])
