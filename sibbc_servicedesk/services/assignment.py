"""Guard for Helpdesk team assignment rules.

Helpdesk creates a round-robin Assignment Rule per HD Team and only mirrors the team's
`disabled` flag onto it. A rule with no users crashes Frappe's round robin
(IndexError) on every ticket save for that team. A rule without users can never assign
anyone, so we keep it disabled until members exist; when an admin adds members, Helpdesk
re-saves the rule and this hook lets it run again.
"""

from __future__ import annotations

import frappe


def _has_users(rule) -> bool:
	return any(r.user for r in (rule.get("users") or [])) or any(r.user for r in (rule.get("weighted_users") or []))


def validate_assignment_rule(doc, method=None):
	if doc.document_type == "HD Ticket" and not doc.disabled and not _has_users(doc):
		doc.disabled = 1


def disable_empty_ticket_rules():
	"""One pass over existing rules (seed/migrate)."""
	for name in frappe.get_all("Assignment Rule", {"document_type": "HD Ticket", "disabled": 0}, pluck="name"):
		rule = frappe.get_doc("Assignment Rule", name)
		if not _has_users(rule):
			rule.disabled = 1
			rule.flags.ignore_permissions = True
			rule.save()
