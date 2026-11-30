"""Interval algebra so overlapping waits/delays/activities are never double-counted.

Pure Python. Intervals are ``(start, end)`` datetime pairs; ``end`` None means
"still open" and is replaced by ``now`` by the caller before use.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime

from .working_hours import Calendar, working_seconds

Interval = tuple[datetime, datetime]


def merge(intervals: Iterable[Interval]) -> list[Interval]:
	"""Sorted union of intervals (touching or overlapping ones are joined)."""
	items = sorted((s, e) for s, e in intervals if s and e and e > s)
	out: list[list[datetime]] = []
	for s, e in items:
		if out and s <= out[-1][1]:
			out[-1][1] = max(out[-1][1], e)
		else:
			out.append([s, e])
	return [(s, e) for s, e in out]


def subtract(base: Iterable[Interval], cuts: Iterable[Interval]) -> list[Interval]:
	"""Parts of ``base`` not covered by any of ``cuts``."""
	result = merge(base)
	for cs, ce in merge(cuts):
		nxt: list[Interval] = []
		for s, e in result:
			if ce <= s or cs >= e:
				nxt.append((s, e))
				continue
			if s < cs:
				nxt.append((s, cs))
			if ce < e:
				nxt.append((ce, e))
		result = nxt
	return result


def intersect(a: Iterable[Interval], b: Iterable[Interval]) -> list[Interval]:
	a_m, b_m = merge(a), merge(b)
	out: list[Interval] = []
	i = j = 0
	while i < len(a_m) and j < len(b_m):
		lo = max(a_m[i][0], b_m[j][0])
		hi = min(a_m[i][1], b_m[j][1])
		if hi > lo:
			out.append((lo, hi))
		if a_m[i][1] < b_m[j][1]:
			i += 1
		else:
			j += 1
	return out


def union_working_seconds(intervals: Iterable[Interval], cal: Calendar) -> int:
	"""Working seconds covered by at least one interval (overlaps counted once)."""
	return sum(working_seconds(s, e, cal) for s, e in merge(intervals))


def union_working_minutes(intervals: Iterable[Interval], cal: Calendar) -> float:
	return round(union_working_seconds(intervals, cal) / 60.0, 2)


def net_working_seconds(start: datetime, end: datetime, pauses: Iterable[Interval], cal: Calendar) -> int:
	"""Working seconds in ``[start, end]`` excluding paused intervals (pause/resume events)."""
	if not start or not end or end <= start:
		return 0
	return sum(working_seconds(s, e, cal) for s, e in subtract([(start, end)], pauses))


def net_working_minutes(start: datetime, end: datetime, pauses: Iterable[Interval], cal: Calendar) -> float:
	return round(net_working_seconds(start, end, pauses, cal) / 60.0, 2)


def pause_intervals(events: Iterable[tuple[datetime, str]], now: datetime) -> list[Interval]:
	"""Turn chronological ``(timestamp, "Pause" | "Resume")`` events into paused intervals.

	Repeated pauses while already paused are ignored; an unmatched final pause runs to ``now``.
	"""
	out: list[Interval] = []
	paused_at: datetime | None = None
	for ts, kind in sorted(events, key=lambda x: x[0]):
		if kind == "Pause" and paused_at is None:
			paused_at = ts
		elif kind == "Resume" and paused_at is not None:
			out.append((paused_at, ts))
			paused_at = None
	if paused_at is not None and now > paused_at:
		out.append((paused_at, now))
	return out
