"""Server-side protection for system-maintained fields (spec §16: never rely on hidden UI).

Read-only fields of workflow records may only change through the service layer, which sets
``doc.flags.sd_service``. Anything else (desk form, REST API, data import) is rejected.
"""

from __future__ import annotations

import frappe
from frappe import _
from frappe.model import no_value_fields
from frappe.utils import cint, cstr, flt, get_datetime


def _norm(df, value):
	if value in (None, ""):
		return None
	if df.fieldtype in ("Datetime",):
		return get_datetime(value).replace(microsecond=0)
	if df.fieldtype in ("Float", "Currency", "Percent"):
		return round(flt(value), 4) or None
	if df.fieldtype in ("Int", "Check"):
		return cint(value) or None
	return cstr(value)


def protect_system_fields(doc, allow: tuple[str, ...] = ()):
	if doc.flags.get("sd_service") or frappe.flags.in_install or frappe.flags.in_migrate:
		return
	if doc.is_new():
		protected_new = [
			df.label for df in doc.meta.fields
			if df.read_only and not df.fetch_from and df.fieldtype not in no_value_fields
			and df.fieldname not in allow and doc.get(df.fieldname) not in (None, "", 0) and not df.default
		]
		if protected_new:
			frappe.throw(_("These fields are set by the system: {0}").format(", ".join(protected_new)), frappe.PermissionError)
		return
	before = doc.get_doc_before_save()
	if not before:
		return
	changed = [
		df.label for df in doc.meta.fields
		if df.read_only and not df.fetch_from and df.fieldtype not in no_value_fields and df.fieldname not in allow
		and _norm(df, doc.get(df.fieldname)) != _norm(df, before.get(df.fieldname))
	]
	if changed:
		frappe.throw(_("These fields are maintained by the workflow and cannot be edited: {0}").format(", ".join(changed)), frappe.PermissionError)


def immutable(doc):
	if doc.is_new() or frappe.flags.in_install or frappe.flags.in_migrate:
		return
	if "System Manager" in frappe.get_roles() and doc.flags.get("sd_service"):
		return
	frappe.throw(_("{0} records are permanent audit history and cannot be edited").format(doc.doctype), frappe.PermissionError)
