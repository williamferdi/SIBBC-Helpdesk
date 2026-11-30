"""Frappe adapter for the working-hours engine.

Loads ``Helpdesk Working Calendar`` records into engine ``Calendar`` objects (cached in
redis, invalidated on save) and exposes helpers that take/return Frappe's naive
system-time-zone datetimes, so callers never deal with time zones themselves.
"""

from __future__ import annotations

from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

import frappe
from frappe.utils import get_datetime, get_system_timezone, getdate, now_datetime

from . import intervals as iv
from . import working_hours as wh

CACHE_KEY = "sibbc_sd_calendars"
DEFAULT_KEY = "__default__"
LOCAL_ATTR = "sibbc_sd_calendars"


# ------------------------------------------------------------------ loading / caching


def to_time(value) -> time:
	"""Frappe Time values arrive as str, time or timedelta (from the DB)."""
	if isinstance(value, time):
		return value
	if isinstance(value, timedelta):
		secs = int(value.total_seconds()) % 86400
		return time(secs // 3600, (secs % 3600) // 60, secs % 60)
	if isinstance(value, str):
		parts = [int(float(p)) for p in value.split(":")]
		while len(parts) < 3:
			parts.append(0)
		return time(parts[0] % 24, parts[1], parts[2])
	raise ValueError(f"Unsupported time value: {value!r}")


def build_calendar(doc) -> wh.Calendar:
	weekly: dict[int, list[wh.Window]] = {}
	for row in doc.get("working_hours") or []:
		weekly.setdefault(wh.weekday_index(row.weekday), []).append((to_time(row.start_time), to_time(row.end_time)))
	breaks = tuple(
		wh.Break(
			to_time(row.start_time),
			to_time(row.end_time),
			None if row.weekday in (None, "", "All Days") else wh.weekday_index(row.weekday),
		)
		for row in doc.get("breaks") or []
	)
	special: dict = {}
	for row in doc.get("special_days") or []:
		special.setdefault(getdate(row.work_date), []).append((to_time(row.start_time), to_time(row.end_time)))
	overrides = tuple(
		wh.Override(
			getdate(row.from_date),
			getdate(row.to_date),
			() if row.is_closed else ((to_time(row.start_time), to_time(row.end_time)),),
		)
		for row in doc.get("overrides") or []
	)
	return wh.Calendar(
		tz=doc.time_zone or get_system_timezone(),
		weekly={k: tuple(v) for k, v in weekly.items()},
		breaks=breaks,
		holidays=frozenset(getdate(r.holiday_date) for r in doc.get("holidays") or []),
		special_days={k: tuple(v) for k, v in special.items()},
		overrides=overrides,
	)


def default_calendar_name() -> str | None:
	name = frappe.db.get_single_value("Helpdesk Service Desk Settings", "default_calendar")
	if name:
		return name
	return frappe.db.get_value("Helpdesk Working Calendar", {"is_default": 1, "enabled": 1}, "name")


def get_calendar(name: str | None = None, department: str | None = None) -> wh.Calendar:
	"""Calendar by name, else the department's calendar, else the organisation default."""
	if not name and department:
		name = frappe.get_cached_value("Helpdesk Department", department, "calendar")
	key = name or DEFAULT_KEY

	# frappe.local is a werkzeug Local: plain attribute access only (no __dict__).
	local_cache = getattr(frappe.local, LOCAL_ATTR, None)
	if local_cache is None:
		local_cache = {}
		setattr(frappe.local, LOCAL_ATTR, local_cache)
	if key in local_cache:
		return local_cache[key]

	cal = frappe.cache.hget(CACHE_KEY, key)
	if cal is None:
		resolved = name or default_calendar_name()
		if resolved and frappe.db.exists("Helpdesk Working Calendar", resolved):
			cal = build_calendar(frappe.get_doc("Helpdesk Working Calendar", resolved))
		else:
			cal = wh.standard_calendar(tz=get_system_timezone())
		frappe.cache.hset(CACHE_KEY, key, cal)
	local_cache[key] = cal
	return cal


def clear_calendar_cache(*args, **kwargs):
	frappe.cache.delete_key(CACHE_KEY)
	if getattr(frappe.local, LOCAL_ATTR, None) is not None:
		setattr(frappe.local, LOCAL_ATTR, None)


# ------------------------------------------------------------------ system-time helpers


def _aware(dt) -> datetime | None:
	"""Frappe naive datetime (system tz) -> aware datetime."""
	if not dt:
		return None
	dt = get_datetime(dt)
	if dt.tzinfo is None:
		return dt.replace(tzinfo=ZoneInfo(get_system_timezone()))
	return dt


def _naive_system(dt: datetime) -> datetime:
	return dt.astimezone(ZoneInfo(get_system_timezone())).replace(tzinfo=None)


def minutes_between(start, end, *, department: str | None = None, calendar: str | None = None) -> float:
	"""Working minutes between two Frappe datetimes (end None -> now)."""
	if not start:
		return 0.0
	cal = get_calendar(calendar, department)
	return wh.working_minutes(_aware(start), _aware(end or now_datetime()), cal)


def due_after(start, hours: float, *, department: str | None = None, calendar: str | None = None) -> datetime | None:
	"""Naive system-tz datetime that is ``hours`` working hours after ``start``."""
	if not start or hours is None:
		return None
	cal = get_calendar(calendar, department)
	return _naive_system(wh.add_working_hours(_aware(start), float(hours), cal))


def net_minutes(start, end, pauses, *, department: str | None = None, calendar: str | None = None) -> float:
	"""Working minutes in [start, end] minus paused intervals [(pause_start, pause_end|None)]."""
	if not start:
		return 0.0
	now = _aware(now_datetime())
	cal = get_calendar(calendar, department)
	pause_ivs = [(_aware(s), _aware(e) if e else now) for s, e in pauses if s]
	return iv.net_working_minutes(_aware(start), _aware(end) if end else now, pause_ivs, cal)


def union_minutes(intervals, *, department: str | None = None, calendar: str | None = None) -> float:
	"""Working minutes covered by any interval — overlaps counted once (end None -> now)."""
	now = _aware(now_datetime())
	cal = get_calendar(calendar, department)
	return iv.union_working_minutes([(_aware(s), _aware(e) if e else now) for s, e in intervals if s], cal)
