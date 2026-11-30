"""Keep Helpdesk's own default SLA in step with the Service Desk calendar and rules.

Helpdesk's SLA drives the due badges in its agent UI and pauses on "Paused" statuses.
The Service Desk engine stays authoritative for reports; this sync only makes the two
agree on working days, hours, holidays and per-priority targets.

Helpdesk limitations (documented, not errors): one working window per weekday (we use the
span from first start to last end), no breaks, no special working days.
"""

from __future__ import annotations

from datetime import timedelta

import frappe
from frappe.utils import add_days, getdate, today

from sibbc_servicedesk.engine import working_hours as wh
from sibbc_servicedesk.engine.calendar_loader import build_calendar, default_calendar_name, to_time

HOLIDAY_LIST = "SIBBC Service Desk Holidays"
MAX_OVERRIDE_DAYS = 366


def sync_safely():
	"""Entry point for save hooks: never blocks the user's save."""
	try:
		return sync()
	except Exception:
		frappe.log_error(title="Service Desk: Helpdesk SLA sync failed")
		frappe.msgprint(
			frappe._("Saved, but Helpdesk's SLA could not be synchronised. See Error Log."),
			indicator="orange",
			alert=True,
		)


def sync() -> bool:
	"""Returns True if Helpdesk's default SLA was changed."""
	sla_name = frappe.db.get_value("HD Service Level Agreement", {"default_sla": 1}, "name")
	cal_name = default_calendar_name()
	if not sla_name or not cal_name:
		return False
	caldoc = frappe.get_doc("Helpdesk Working Calendar", cal_name)
	cal = build_calendar(caldoc)

	sync_holiday_list(caldoc)

	sla = frappe.get_doc("HD Service Level Agreement", sla_name)
	changed = False

	days = desired_service_days(cal)
	current_days = [(r.workday, to_time(r.start_time), to_time(r.end_time)) for r in sla.support_and_resolution]
	if current_days != days:
		sla.set("support_and_resolution", [])
		for workday, start, end in days:
			sla.append(
				"support_and_resolution",
				{"workday": workday, "start_time": start.strftime("%H:%M:%S"), "end_time": end.strftime("%H:%M:%S")},
			)
		changed = True

	if sla.holiday_list != HOLIDAY_LIST:
		sla.holiday_list = HOLIDAY_LIST
		changed = True

	for priority, (response, resolution) in desired_priority_targets().items():
		row = next((p for p in sla.priorities if p.priority == priority), None)
		if row is None:
			sla.append("priorities", {"priority": priority, "response_time": response, "resolution_time": resolution})
			changed = True
		elif float(row.response_time or 0) != response or float(row.resolution_time or 0) != resolution:
			row.response_time, row.resolution_time = response, resolution
			changed = True

	if changed:
		sla.flags.ignore_permissions = True
		sla.save()
	return changed


def desired_service_days(cal: wh.Calendar) -> list[tuple[str, object, object]]:
	days = []
	for idx, name in enumerate(wh.WEEKDAY_NAMES):
		windows = cal.weekly.get(idx) or ()
		if windows:
			days.append((name, min(w[0] for w in windows), max(w[1] for w in windows)))
	return days


def desired_priority_targets() -> dict[str, tuple[float, float]]:
	"""Priority-only rules (no department/category) -> (response s, resolution s)."""
	out = {}
	rules = frappe.get_all(
		"Helpdesk SLA Rule",
		filters={"enabled": 1, "priority": ["is", "set"]},
		fields=["priority", "service_department", "category", "first_response_hours", "resolution_hours"],
	)
	for r in rules:
		if r.service_department or r.category or not r.first_response_hours:
			continue
		out[r.priority] = (float(r.first_response_hours) * 3600.0, float(r.resolution_hours or 0) * 3600.0)
	return out


def holiday_dates(caldoc) -> dict:
	dates = {getdate(r.holiday_date): (r.description or "Holiday") for r in caldoc.holidays}
	for ov in caldoc.overrides:
		if not ov.is_closed:
			continue
		d, end = getdate(ov.from_date), getdate(ov.to_date)
		for _ in range(MAX_OVERRIDE_DAYS):
			if d > end:
				break
			dates.setdefault(d, ov.description or "Closed")
			d += timedelta(days=1)
	return dates


def sync_holiday_list(caldoc):
	dates = holiday_dates(caldoc)
	start = min([getdate(add_days(today(), -365)), *dates.keys()])
	end = max([getdate(add_days(today(), 730)), *dates.keys()])
	rows = [{"holiday_date": d, "description": desc} for d, desc in sorted(dates.items())]
	if frappe.db.exists("HD Service Holiday List", HOLIDAY_LIST):
		doc = frappe.get_doc("HD Service Holiday List", HOLIDAY_LIST)
		current = sorted((getdate(r.holiday_date), r.description) for r in doc.holidays)
		if current == [(r["holiday_date"], r["description"]) for r in rows] and getdate(doc.from_date) <= start and getdate(doc.to_date) >= end:
			return
		doc.set("holidays", rows)
	else:
		doc = frappe.new_doc("HD Service Holiday List")
		doc.holiday_list_name = HOLIDAY_LIST
		doc.set("holidays", rows)
	doc.from_date, doc.to_date = start, end
	doc.description = "Managed by Service Desk: edit holidays in the Helpdesk Working Calendar."
	doc.flags.ignore_permissions = True
	doc.save()
