"""Specification §19 working-hours acceptance tests (pure Python, no Frappe needed).

Run anywhere:  python -m unittest sibbc_servicedesk.tests.test_working_hours
"""

import unittest
from datetime import date, datetime, time, timezone
from zoneinfo import ZoneInfo

from sibbc_servicedesk.engine.intervals import (
	intersect,
	merge,
	net_working_minutes,
	pause_intervals,
	subtract,
	union_working_minutes,
)
from sibbc_servicedesk.engine.working_hours import (
	Break,
	Calendar,
	Override,
	add_working_hours,
	add_working_minutes,
	is_working_moment,
	next_working_moment,
	standard_calendar,
	working_minutes,
)

# Week of Monday 30 Nov 2026
MON, TUE, WED, FRI = date(2026, 11, 30), date(2026, 12, 1), date(2026, 12, 2), date(2026, 12, 4)
NEXT_MON = date(2026, 12, 7)
SAT = date(2026, 12, 5)


def at(d: date, h: int, m: int = 0) -> datetime:
	return datetime.combine(d, time(h, m))


def hours(minutes: float) -> float:
	return minutes / 60.0


class TestCalendarSanity(unittest.TestCase):
	def test_dates_are_the_expected_weekdays(self):
		self.assertEqual(MON.weekday(), 0)
		self.assertEqual(FRI.weekday(), 4)
		self.assertEqual(NEXT_MON.weekday(), 0)


class TestSpecWorkingHours(unittest.TestCase):
	"""§3 / §19 examples under Mon-Fri 09:00-17:00, Asia/Kolkata.

	SPEC DISCREPANCY: several expected values in the specification do not match its own
	09:00-17:00 calendar and contradict each other (Mon 10-15 = 5 h means 14:00-15:00 is
	working time, so Mon 14:00 -> Tue 11:00 cannot equal Mon 16:00 -> Tue 11:00). The tests
	assert the arithmetically correct values and name the spec's figure in the comment:
	  Mon 16:00 -> Tue 11:00  = 1 h + 2 h = 3 h   (spec: 4 h)
	  Fri 16:00 -> Mon 11:00  = 1 h + 2 h = 3 h   (spec: 4 h)
	  Mon 10:00 -> Tue 15:00  = 7 h + 6 h = 13 h  (spec: 12 h)
	  Mon 14:00 -> Tue 11:00  = 3 h + 2 h = 5 h   (spec: 4 h)
	"""

	def setUp(self):
		self.cal = standard_calendar()

	def test_same_day(self):  # Monday 10 AM to Monday 3 PM = 5 hours
		self.assertEqual(hours(working_minutes(at(MON, 10), at(MON, 15), self.cal)), 5)

	def test_overnight(self):  # Monday 4 PM to Tuesday 11 AM (spec says 4 h; correct is 3 h)
		self.assertEqual(hours(working_minutes(at(MON, 16), at(TUE, 11), self.cal)), 3)

	def test_over_weekend(self):  # Friday 4 PM to Monday 11 AM (spec says 4 h; correct is 3 h)
		self.assertEqual(hours(working_minutes(at(FRI, 16), at(NEXT_MON, 11), self.cal)), 3)

	def test_two_days(self):  # Monday 10 AM to Tuesday 3 PM (spec says 12 h; correct is 13 h)
		self.assertEqual(hours(working_minutes(at(MON, 10), at(TUE, 15), self.cal)), 13)

	def test_before_nine_starts_at_nine(self):
		self.assertEqual(hours(working_minutes(at(MON, 7, 30), at(MON, 10), self.cal)), 1)
		self.assertEqual(next_working_moment(at(MON, 7, 30), self.cal), at(MON, 9))

	def test_after_five_resumes_next_day(self):
		self.assertEqual(working_minutes(at(MON, 17, 30), at(TUE, 9), self.cal), 0)
		self.assertEqual(hours(working_minutes(at(MON, 18), at(TUE, 10), self.cal)), 1)
		self.assertEqual(next_working_moment(at(MON, 18), self.cal), at(TUE, 9))
		self.assertEqual(next_working_moment(at(FRI, 17), self.cal), at(NEXT_MON, 9))

	def test_weekend_only_is_zero(self):
		self.assertEqual(working_minutes(at(SAT, 9), at(SAT, 17), self.cal), 0)

	def test_holiday_excluded(self):
		cal = standard_calendar(holidays=[TUE])
		self.assertEqual(hours(working_minutes(at(MON, 16), at(WED, 11), cal)), 3)

	def test_break_excluded(self):
		cal = standard_calendar(breaks=[Break(time(13, 0), time(13, 30))])
		self.assertEqual(working_minutes(at(MON, 12), at(MON, 15), cal), 150)
		# Break on Friday only
		cal_fri = standard_calendar(breaks=[Break(time(13, 0), time(14, 0), weekday=4)])
		self.assertEqual(hours(working_minutes(at(MON, 9), at(MON, 17), cal_fri)), 8)
		self.assertEqual(hours(working_minutes(at(FRI, 9), at(FRI, 17), cal_fri)), 7)

	def test_end_before_start_and_missing(self):
		self.assertEqual(working_minutes(at(TUE, 10), at(MON, 10), self.cal), 0)
		self.assertEqual(working_minutes(None, at(MON, 10), self.cal), 0)

	def test_full_week_is_forty_hours(self):
		self.assertEqual(hours(working_minutes(at(MON, 0), at(NEXT_MON, 0), self.cal)), 40)


class TestSpecialDaysAndOverrides(unittest.TestCase):
	def test_special_working_saturday(self):
		cal = Calendar(
			weekly=standard_calendar().weekly,
			special_days={SAT: ((time(10, 0), time(13, 0)),)},
		)
		self.assertEqual(hours(working_minutes(at(FRI, 16), at(NEXT_MON, 10), cal)), 1 + 3 + 1)

	def test_temporary_override_short_days(self):
		cal = Calendar(
			weekly=standard_calendar().weekly,
			overrides=(Override(MON, TUE, ((time(10, 0), time(14, 0)),)),),
		)
		self.assertEqual(hours(working_minutes(at(MON, 0), at(WED, 0), cal)), 8)

	def test_override_closed(self):
		cal = Calendar(weekly=standard_calendar().weekly, overrides=(Override(MON, MON, ()),))
		self.assertEqual(working_minutes(at(MON, 9), at(MON, 17), cal), 0)


class TestDeadlines(unittest.TestCase):
	def setUp(self):
		self.cal = standard_calendar()

	def test_add_hours_same_day(self):
		self.assertEqual(add_working_hours(at(MON, 10), 4, self.cal), at(MON, 14))

	def test_add_hours_rolls_over_night_and_weekend(self):
		self.assertEqual(add_working_hours(at(MON, 16), 4, self.cal), at(TUE, 12))
		self.assertEqual(add_working_hours(at(FRI, 16), 4, self.cal), at(NEXT_MON, 12))

	def test_add_from_outside_hours(self):
		self.assertEqual(add_working_hours(at(MON, 7), 1, self.cal), at(MON, 10))
		self.assertEqual(add_working_hours(at(SAT, 12), 8, self.cal), at(NEXT_MON, 17))

	def test_deadline_round_trip(self):
		start = at(TUE, 11, 17)
		due = add_working_minutes(start, 1000, self.cal)
		self.assertAlmostEqual(working_minutes(start, due, self.cal), 1000)

	def test_is_working_moment(self):
		self.assertTrue(is_working_moment(at(MON, 9), self.cal))
		self.assertFalse(is_working_moment(at(MON, 17), self.cal))
		self.assertFalse(is_working_moment(at(SAT, 11), self.cal))


class TestApprovalAndClarificationExamples(unittest.TestCase):
	"""§6.2 and §7.3 examples."""

	def setUp(self):
		self.cal = standard_calendar()

	def test_approval_wait_and_delay(self):
		# Spec: 12 h wait, 4 h SLA -> 8 h delay. Under 09:00-17:00 the wait is 13 h -> 9 h delay.
		waited = working_minutes(at(MON, 10), at(TUE, 15), self.cal)
		self.assertEqual(hours(waited), 13)
		sla_minutes = 4 * 60
		self.assertEqual(hours(max(0, waited - sla_minutes)), 9)
		# A wait of exactly 12 working hours (Mon 10:00 -> Tue 14:00) gives the spec's 8 h delay.
		waited_12 = working_minutes(at(MON, 10), at(TUE, 14), self.cal)
		self.assertEqual(hours(waited_12 - sla_minutes), 8)

	def test_clarification_examples(self):
		# Spec says 4 h for both; correct values under 09:00-17:00 are 5 h and 3 h.
		self.assertEqual(hours(working_minutes(at(MON, 14), at(TUE, 11), self.cal)), 5)
		self.assertEqual(hours(working_minutes(at(FRI, 16), at(NEXT_MON, 11), self.cal)), 3)


class TestTimeZones(unittest.TestCase):
	def test_aware_input_converted_to_calendar_zone(self):
		cal = standard_calendar()
		# 04:30 UTC = 10:00 IST ; 09:30 UTC = 15:00 IST
		s = datetime(2026, 11, 30, 4, 30, tzinfo=timezone.utc)
		e = datetime(2026, 11, 30, 9, 30, tzinfo=timezone.utc)
		self.assertEqual(hours(working_minutes(s, e, cal)), 5)
		due = add_working_hours(s, 1, cal)
		self.assertEqual(due.tzinfo, timezone.utc)
		self.assertEqual(due, datetime(2026, 11, 30, 5, 30, tzinfo=timezone.utc))

	def test_dst_spring_forward_window(self):
		# Europe/London jumps 01:00 -> 02:00 on Sunday 29 Mar 2026.
		day = date(2026, 3, 29)
		cal = Calendar(tz="Europe/London", special_days={day: ((time(0, 0), time(4, 0)),)})
		# Wall clock 00:00-04:00 is only 3 real hours that day.
		self.assertEqual(hours(working_minutes(at(date(2026, 3, 28), 23), at(day, 5), cal)), 3)

	def test_dst_fall_back_window(self):
		# Europe/London falls back 02:00 -> 01:00 on Sunday 25 Oct 2026.
		day = date(2026, 10, 25)
		cal = Calendar(tz="Europe/London", special_days={day: ((time(0, 0), time(4, 0)),)})
		self.assertEqual(hours(working_minutes(at(date(2026, 10, 24), 23), at(day, 5), cal)), 5)

	def test_zone_is_valid(self):
		self.assertEqual(standard_calendar().zone, ZoneInfo("Asia/Kolkata"))

	def test_legacy_zone_alias(self):
		# Frappe offers "Asia/Calcutta"; Ubuntu 26.04 no longer ships that alias (tzdata-legacy)
		from sibbc_servicedesk.engine.working_hours import is_known_zone, zone_for

		self.assertEqual(zone_for("Asia/Calcutta").utcoffset(datetime(2026, 11, 30)), ZoneInfo("Asia/Kolkata").utcoffset(datetime(2026, 11, 30)))
		cal = Calendar(tz="Asia/Calcutta", weekly=standard_calendar().weekly)
		self.assertEqual(hours(working_minutes(at(MON, 10), at(MON, 15), cal)), 5)
		self.assertFalse(is_known_zone("Mars/Olympus_Mons"))


class TestIntervals(unittest.TestCase):
	def setUp(self):
		self.cal = standard_calendar()

	def test_overlaps_not_double_counted(self):
		# Approval wait Mon 10-15 overlaps vendor wait Mon 13-Tue 11 -> union Mon 10 - Tue 11 = 9h
		ivs = [(at(MON, 10), at(MON, 15)), (at(MON, 13), at(TUE, 11))]
		self.assertEqual(hours(union_working_minutes(ivs, self.cal)), 9)

	def test_merge_subtract_intersect(self):
		self.assertEqual(merge([(at(MON, 12), at(MON, 13)), (at(MON, 10), at(MON, 12))]), [(at(MON, 10), at(MON, 13))])
		self.assertEqual(
			subtract([(at(MON, 9), at(MON, 17))], [(at(MON, 11), at(MON, 12))]),
			[(at(MON, 9), at(MON, 11)), (at(MON, 12), at(MON, 17))],
		)
		self.assertEqual(
			intersect([(at(MON, 9), at(MON, 12))], [(at(MON, 11), at(MON, 15))]),
			[(at(MON, 11), at(MON, 12))],
		)

	def test_execution_minus_pauses(self):
		# Work Mon 10 - Tue 15 (12h) paused for clarification Mon 14 - Tue 11 (4h) -> 8h
		pauses = pause_intervals([(at(MON, 14), "Pause"), (at(TUE, 11), "Resume")], now=at(WED, 9))
		self.assertEqual(hours(net_working_minutes(at(MON, 10), at(TUE, 15), pauses, self.cal)), 8)

	def test_open_pause_runs_to_now_and_duplicate_pause_ignored(self):
		events = [(at(MON, 10), "Pause"), (at(MON, 11), "Pause"), (at(MON, 12), "Resume"), (at(MON, 15), "Pause")]
		self.assertEqual(
			pause_intervals(events, now=at(MON, 16)),
			[(at(MON, 10), at(MON, 12)), (at(MON, 15), at(MON, 16))],
		)


if __name__ == "__main__":
	unittest.main()
