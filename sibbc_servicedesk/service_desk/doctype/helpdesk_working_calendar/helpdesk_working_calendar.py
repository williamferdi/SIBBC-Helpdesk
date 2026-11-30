# Copyright (c) 2026, SIBBC and contributors
# For license information, please see license.txt

from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import getdate

from sibbc_servicedesk.engine.calendar_loader import clear_calendar_cache, to_time


class HelpdeskWorkingCalendar(Document):
	def validate(self):
		self.validate_time_zone()
		for table in ("working_hours", "breaks", "special_days"):
			for row in self.get(table):
				self.check_window(row, table)
		for row in self.overrides:
			if getdate(row.from_date) > getdate(row.to_date):
				frappe.throw(_("Override row {0}: From Date is after To Date").format(row.idx))
			if not row.is_closed:
				self.check_window(row, "overrides")
		self.dedupe_holidays()
		if not self.working_hours and not self.special_days:
			frappe.msgprint(_("This calendar has no working hours; all durations will be zero."), indicator="orange")

	def validate_time_zone(self):
		try:
			ZoneInfo(self.time_zone)
		except (ZoneInfoNotFoundError, ValueError):
			frappe.throw(_("Unknown time zone {0}. Use an IANA name such as Asia/Kolkata.").format(self.time_zone))

	def check_window(self, row, table):
		if to_time(row.start_time) >= to_time(row.end_time):
			frappe.throw(
				_("{0} row {1}: Start Time must be before End Time").format(
					self.meta.get_label(table), row.idx
				)
			)

	def dedupe_holidays(self):
		seen, rows = set(), []
		for row in self.holidays:
			d = getdate(row.holiday_date)
			if d in seen:
				continue
			seen.add(d)
			rows.append(row)
		self.holidays = sorted(rows, key=lambda r: getdate(r.holiday_date))
		for i, row in enumerate(self.holidays, start=1):
			row.idx = i

	def on_update(self):
		if self.is_default:
			frappe.db.set_value(
				"Helpdesk Working Calendar",
				{"name": ("!=", self.name), "is_default": 1},
				"is_default",
				0,
			)
		clear_calendar_cache()
		from sibbc_servicedesk.engine.calendar_loader import default_calendar_name
		from sibbc_servicedesk.services.hd_sla_sync import sync_safely

		if default_calendar_name() == self.name:
			sync_safely()

	def on_trash(self):
		clear_calendar_cache()
