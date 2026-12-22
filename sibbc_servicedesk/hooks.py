app_name = "sibbc_servicedesk"
app_title = "SIBBC Service Desk"
app_publisher = "SIBBC"
app_description = (
	"Multi-department service desk on Frappe Helpdesk: workflow stages, handovers, approvals, "
	"requester clarifications, activities, delays, working-hours SLA engine, dashboards and MIS"
)
app_email = ""
app_license = "mit"

# Installed only on erp.sibbc.org. Never modifies Helpdesk core; integrates via hooks below.
required_apps = ["helpdesk"]

# Roles must exist before DocType permissions are synced.
before_install = "sibbc_servicedesk.setup.install.before_install"
after_install = "sibbc_servicedesk.setup.install.after_install"
before_migrate = "sibbc_servicedesk.setup.install.before_migrate"
after_migrate = "sibbc_servicedesk.setup.install.after_migrate"

# Subclass of Helpdesk's own account class: parks mail from ignored senders (Settings).
override_doctype_class = {
	"Email Account": "sibbc_servicedesk.overrides.email_account.ServiceDeskEmailAccount",
}

# Service Desk notifications are e-mailed by services/notify.py itself (to everyone with
# e-mail notifications enabled), so Frappe must not send a second copy.
notification_skip_email_types = ["Service Desk"]

doc_events = {
	"HD Ticket": {
		"before_insert": "sibbc_servicedesk.services.ticket.before_insert",
		"after_insert": "sibbc_servicedesk.services.ticket.after_insert",
		"validate": "sibbc_servicedesk.services.ticket.validate",
		"on_update": "sibbc_servicedesk.services.ticket.on_update",
	},
	"Assignment Rule": {
		"validate": "sibbc_servicedesk.services.assignment.validate_assignment_rule",
	},
	# requester replies (portal or e-mail) answer pending clarifications
	"Communication": {
		"after_insert": "sibbc_servicedesk.services.clarification.on_communication",
	},
	# ticket number + heading on Helpdesk's own ticket mails (replies, acknowledgement, feedback)
	"Email Queue": {
		"before_insert": "sibbc_servicedesk.services.mail_tag.tag_ticket_mail",
	},
}

scheduler_events = {
	"cron": {
		# refresh running working-minute counters, then reminders / escalations / automatic delays
		"*/15 * * * *": ["sibbc_servicedesk.services.escalation.run"],
	},
}



# Document-level scope (spec §16): which records of these DocTypes a user may see.
permission_query_conditions = {
	"Helpdesk Department Workflow Stage": "sibbc_servicedesk.permissions.query_helpdesk_department_workflow_stage",
	"Helpdesk Department Handover Log": "sibbc_servicedesk.permissions.query_helpdesk_department_handover_log",
	"Helpdesk Activity Log": "sibbc_servicedesk.permissions.query_helpdesk_activity_log",
	"Helpdesk Delay Log": "sibbc_servicedesk.permissions.query_helpdesk_delay_log",
	"Helpdesk Approval Log": "sibbc_servicedesk.permissions.query_helpdesk_approval_log",
	"Helpdesk Clarification Log": "sibbc_servicedesk.permissions.query_helpdesk_clarification_log",
	"Helpdesk Timer Event": "sibbc_servicedesk.permissions.query_helpdesk_timer_event",
	"Helpdesk Escalation Log": "sibbc_servicedesk.permissions.query_helpdesk_escalation_log",
	"Helpdesk Ticket Reopen Log": "sibbc_servicedesk.permissions.query_helpdesk_ticket_reopen_log",
	"Helpdesk Closure Exception": "sibbc_servicedesk.permissions.query_helpdesk_closure_exception",
}

has_permission = {
	"Helpdesk Department Workflow Stage": "sibbc_servicedesk.permissions.perm_helpdesk_department_workflow_stage",
	"Helpdesk Department Handover Log": "sibbc_servicedesk.permissions.perm_helpdesk_department_handover_log",
	"Helpdesk Activity Log": "sibbc_servicedesk.permissions.perm_helpdesk_activity_log",
	"Helpdesk Delay Log": "sibbc_servicedesk.permissions.perm_helpdesk_delay_log",
	"Helpdesk Approval Log": "sibbc_servicedesk.permissions.perm_helpdesk_approval_log",
	"Helpdesk Clarification Log": "sibbc_servicedesk.permissions.perm_helpdesk_clarification_log",
	"Helpdesk Timer Event": "sibbc_servicedesk.permissions.perm_helpdesk_timer_event",
	"Helpdesk Escalation Log": "sibbc_servicedesk.permissions.perm_helpdesk_escalation_log",
	"Helpdesk Ticket Reopen Log": "sibbc_servicedesk.permissions.perm_helpdesk_ticket_reopen_log",
	"Helpdesk Closure Exception": "sibbc_servicedesk.permissions.perm_helpdesk_closure_exception",
}
