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
}

scheduler_events = {
	"cron": {
		# refresh running working-minute counters, then reminders / escalations / automatic delays
		"*/15 * * * *": ["sibbc_servicedesk.services.escalation.run"],
	},
}

# Later phases add: permission_query_conditions / has_permission.
