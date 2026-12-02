"""Maintenance commands for administrators (run with bench execute).

Re-process mail that ended up in "Unhandled Email" (e.g. after a bug was fixed):

    bench --site erp.sibbc.org execute sibbc_servicedesk.maintenance.reprocess_unhandled_mail
    bench --site erp.sibbc.org execute sibbc_servicedesk.maintenance.reprocess_unhandled_mail \
        --kwargs "{'dry_run': False}"

Each distinct message is handled once: mail from ignored / automated senders stays parked,
mail already in the system is skipped, everything else becomes a ticket (or joins its thread)
exactly as the scheduled fetch would do it. By default outgoing e-mail is muted for the run so
old requests do not trigger acknowledgement e-mails.
"""

from __future__ import annotations

import email

import frappe


def _strip_id(message_id: str | None) -> str:
	return (message_id or "").strip().strip("<>").strip()


def reprocess_unhandled_mail(account: str = "HelpDesk", dry_run: bool = True, mute_emails: bool = True) -> list[dict]:
	from frappe.email.receive import SentEmailInInboxError
	from helpdesk.overrides import email_account as hd

	import sibbc_servicedesk.overrides.email_account  # noqa: F401  (installs the ignored-sender check)

	frappe.set_user("Administrator")
	acc = frappe.get_doc("Email Account", account)
	rows = frappe.db.sql(
		"""select message_id, min(name) as name, min(creation) as first_seen
		from `tabUnhandled Email` where email_account = %s group by message_id order by first_seen""",
		account,
		as_dict=True,
	)
	previous_mute = frappe.flags.mute_emails
	frappe.flags.mute_emails = bool(mute_emails)
	results = []
	try:
		for row in rows:
			raw = frappe.db.get_value("Unhandled Email", row.name, ["raw", "uid"], as_dict=True)
			msg = email.message_from_string(raw.raw or "")
			info = {"from": msg.get("From", ""), "subject": msg.get("Subject", ""), "date": msg.get("Date", "")}
			reason = hd.auto_generated_reason(msg)
			if reason:
				results.append({**info, "result": "parked", "detail": reason})
				continue
			mid = _strip_id(row.message_id)
			if mid and frappe.db.exists(
				"Communication", {"message_id": mid, "email_account": account, "sent_or_received": "Received"}
			):
				results.append({**info, "result": "already in system"})
				continue
			if dry_run:
				results.append({**info, "result": "would import"})
				continue
			try:
				inbound = hd.CustomInboundMail((raw.raw or "").encode(), acc, raw.uid, None, "HD Ticket")
				communication = inbound.process()
				frappe.db.commit()
				results.append({**info, "result": "imported",
				                "detail": f"{communication.reference_doctype} {communication.reference_name}"})
			except SentEmailInInboxError:
				frappe.db.rollback()
				results.append({**info, "result": "skipped (sent by the helpdesk mailbox itself)"})
			except Exception:
				frappe.db.rollback()
				frappe.log_error(title="Service Desk: re-processing unhandled mail failed")
				results.append({**info, "result": "failed", "detail": frappe.get_traceback().splitlines()[-1]})
	finally:
		frappe.flags.mute_emails = previous_mute
	for r in results:
		print(f"{r['result']:<28} | {r['from'][:45]:<45} | {r['subject'][:60]} {('| ' + r['detail']) if r.get('detail') else ''}")
	summary = {}
	for r in results:
		summary[r["result"]] = summary.get(r["result"], 0) + 1
	print("SUMMARY", summary)
	return results
