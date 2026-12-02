"""Central working-hours engine (pure Python, no Frappe import).

Every duration in the service desk (tickets, stages, transfers, queues, approvals,
clarifications, activities, delays) is computed here so all modules agree.

Rules
- A calendar has weekly working windows (e.g. Mon-Fri 09:00-17:00), optional break
  windows, holidays, special working days and temporary overrides.
- Time before the first window of a day is not counted (the clock "starts at 9");
  time after the last window resumes on the next working day.
- Timestamps are never modified. Naive datetimes are read as wall-clock time in the
  calendar's time zone (Frappe stores naive datetimes in the system time zone).
  Aware datetimes are converted. Elapsed time is measured in UTC, so daylight-saving
  transitions inside a working window are handled correctly.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta, timezone
from functools import lru_cache
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

Window = tuple[time, time]

DEFAULT_TZ = "Asia/Kolkata"

# Legacy IANA names that newer OS tz packages no longer ship (e.g. Ubuntu moved them to
# "tzdata-legacy"). Frappe still offers some of them in System Settings.
TZ_ALIASES = {
	"Asia/Calcutta": "Asia/Kolkata",
	"Asia/Katmandu": "Asia/Kathmandu",
	"Asia/Dacca": "Asia/Dhaka",
	"Asia/Rangoon": "Asia/Yangon",
	"Asia/Saigon": "Asia/Ho_Chi_Minh",
	"Asia/Thimbu": "Asia/Thimphu",
	"Asia/Ujung_Pandang": "Asia/Makassar",
	"Asia/Ulan_Bator": "Asia/Ulaanbaatar",
	"Asia/Chongqing": "Asia/Shanghai",
	"Asia/Istanbul": "Europe/Istanbul",
	"Europe/Kiev": "Europe/Kyiv",
	"America/Buenos_Aires": "America/Argentina/Buenos_Aires",
	"America/Indianapolis": "America/Indiana/Indianapolis",
	"Pacific/Truk": "Pacific/Chuuk",
	"US/Eastern": "America/New_York",
	"US/Central": "America/Chicago",
	"US/Mountain": "America/Denver",
	"US/Pacific": "America/Los_Angeles",
	"GMT": "Etc/GMT",
	"UTC": "Etc/UTC",
	"Universal": "Etc/UTC",
	"Zulu": "Etc/UTC",
}


@lru_cache(maxsize=64)
def zone_for(name: str | None) -> ZoneInfo:
	"""ZoneInfo for ``name``, resolving legacy aliases (``Asia/Calcutta`` -> ``Asia/Kolkata``).

	Raises ZoneInfoNotFoundError only when neither the name nor its alias exists.
	"""
	name = (name or DEFAULT_TZ).strip()
	candidates = [name]
	if name in TZ_ALIASES:
		candidates.append(TZ_ALIASES[name])
	last_error: Exception | None = None
	for candidate in candidates:
		try:
			return ZoneInfo(candidate)
		except (ZoneInfoNotFoundError, ValueError) as exc:
			last_error = exc
	raise ZoneInfoNotFoundError(f"No time zone found with key {name}") from last_error


def is_known_zone(name: str | None) -> bool:
	try:
		zone_for(name)
		return True
	except ZoneInfoNotFoundError:
		return False
# Safety bound for searches (add_working_seconds / next working moment).
MAX_SEARCH_DAYS = 3660


@dataclass(frozen=True)
class Override:
	"""Temporary change for a date range. Empty ``windows`` means closed."""

	from_date: date
	to_date: date
	windows: tuple[Window, ...] = ()


@dataclass(frozen=True)
class Break:
	"""Non-working interval inside the day. ``weekday`` None means every day (0 = Monday)."""

	start: time
	end: time
	weekday: int | None = None


@dataclass(frozen=True)
class Calendar:
	tz: str = DEFAULT_TZ
	# weekday (0 = Monday) -> working windows
	weekly: dict[int, tuple[Window, ...]] = field(default_factory=dict)
	breaks: tuple[Break, ...] = ()
	holidays: frozenset[date] = frozenset()
	# date -> working windows on a day that is otherwise not a working day
	special_days: dict[date, tuple[Window, ...]] = field(default_factory=dict)
	overrides: tuple[Override, ...] = ()

	@property
	def zone(self) -> ZoneInfo:
		return zone_for(self.tz)

	def windows_for(self, day: date) -> list[Window]:
		"""Working windows of ``day`` with breaks removed, sorted and non-overlapping."""
		if day in self.holidays:
			return []
		base: tuple[Window, ...] | None = None
		# Later overrides win over earlier ones.
		for ov in self.overrides:
			if ov.from_date <= day <= ov.to_date:
				base = ov.windows
		if base is None:
			if day in self.special_days:
				base = self.special_days[day]
			else:
				base = self.weekly.get(day.weekday(), ())
		windows = _merge_time_windows([w for w in base if w[0] < w[1]])
		cuts = [(b.start, b.end) for b in self.breaks if b.start < b.end and b.weekday in (None, day.weekday())]
		for cut in _merge_time_windows(cuts):
			windows = _subtract_time_window(windows, cut)
		return windows


def standard_calendar(tz: str = DEFAULT_TZ, holidays=(), breaks=()) -> Calendar:
	"""Mon-Fri 09:00-17:00 — the organisation's initial schedule."""
	nine_to_five = ((time(9, 0), time(17, 0)),)
	return Calendar(
		tz=tz,
		weekly={d: nine_to_five for d in range(5)},
		holidays=frozenset(holidays),
		breaks=tuple(breaks),
	)


# --------------------------------------------------------------------------- core API


def working_seconds(start: datetime | None, end: datetime | None, cal: Calendar) -> int:
	"""Working seconds between ``start`` and ``end`` (0 if either missing or end <= start)."""
	if not start or not end:
		return 0
	zone = cal.zone
	s = _to_local(start, zone)
	e = _to_local(end, zone)
	if e <= s:
		return 0
	s_utc, e_utc = s.astimezone(timezone.utc), e.astimezone(timezone.utc)
	total = 0.0
	day = s.date()
	last = e.date()
	while day <= last:
		for ws, we in cal.windows_for(day):
			w_start = _combine(day, ws, zone).astimezone(timezone.utc)
			w_end = _combine(day, we, zone).astimezone(timezone.utc)
			lo = max(w_start, s_utc)
			hi = min(w_end, e_utc)
			if hi > lo:
				total += (hi - lo).total_seconds()
		day += timedelta(days=1)
	return int(round(total))


def working_minutes(start: datetime | None, end: datetime | None, cal: Calendar) -> float:
	"""Working minutes (2 decimals) between two timestamps."""
	return round(working_seconds(start, end, cal) / 60.0, 2)


def add_working_seconds(start: datetime, seconds: float, cal: Calendar) -> datetime:
	"""The moment ``seconds`` of working time after ``start`` (deadline calculation).

	``seconds == 0`` returns the next moment the clock is running (e.g. a ticket raised
	at 07:30 on Monday -> Monday 09:00). The result has the same naive/aware form as
	``start``.
	"""
	if seconds < 0:
		raise ValueError("seconds must be >= 0")
	zone = cal.zone
	local = _to_local(start, zone)
	cursor_utc = local.astimezone(timezone.utc)
	remaining = float(seconds)
	day = local.date()
	for _ in range(MAX_SEARCH_DAYS):
		for ws, we in cal.windows_for(day):
			w_start = _combine(day, ws, zone).astimezone(timezone.utc)
			w_end = _combine(day, we, zone).astimezone(timezone.utc)
			lo = max(w_start, cursor_utc)
			if w_end <= lo:
				continue
			available = (w_end - lo).total_seconds()
			if remaining <= available:
				result = lo + timedelta(seconds=remaining)
				return _from_utc_like(result, start, zone)
			remaining -= available
		day += timedelta(days=1)
	raise ValueError("No working time found in calendar within search horizon")


def add_working_minutes(start: datetime, minutes: float, cal: Calendar) -> datetime:
	return add_working_seconds(start, minutes * 60.0, cal)


def add_working_hours(start: datetime, hours: float, cal: Calendar) -> datetime:
	return add_working_seconds(start, hours * 3600.0, cal)


def next_working_moment(moment: datetime, cal: Calendar) -> datetime:
	return add_working_seconds(moment, 0, cal)


def is_working_moment(moment: datetime, cal: Calendar) -> bool:
	zone = cal.zone
	local = _to_local(moment, zone)
	t = local.timetz().replace(tzinfo=None)
	return any(ws <= t < we for ws, we in cal.windows_for(local.date()))


# --------------------------------------------------------------------------- helpers


def _to_local(dt: datetime, zone: ZoneInfo) -> datetime:
	if dt.tzinfo is None:
		return dt.replace(tzinfo=zone)
	return dt.astimezone(zone)


def _combine(day: date, t: time, zone: ZoneInfo) -> datetime:
	return datetime.combine(day, t).replace(tzinfo=zone)


def _from_utc_like(result_utc: datetime, like: datetime, zone: ZoneInfo) -> datetime:
	local = result_utc.astimezone(zone)
	if like.tzinfo is None:
		return local.replace(tzinfo=None)
	return result_utc.astimezone(like.tzinfo)


def _merge_time_windows(windows: list[Window]) -> list[Window]:
	out: list[list[time]] = []
	for ws, we in sorted(windows):
		if out and ws <= out[-1][1]:
			out[-1][1] = max(out[-1][1], we)
		else:
			out.append([ws, we])
	return [(a, b) for a, b in out]


def _subtract_time_window(windows: list[Window], cut: Window) -> list[Window]:
	cs, ce = cut
	out: list[Window] = []
	for ws, we in windows:
		if ce <= ws or cs >= we:
			out.append((ws, we))
			continue
		if ws < cs:
			out.append((ws, cs))
		if ce < we:
			out.append((ce, we))
	return out


WEEKDAY_NAMES = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")


def weekday_index(name: str) -> int:
	return WEEKDAY_NAMES.index(name)
