"""One-time Helpdesk settings for erp.sibbc.org: restrict tickets by team, default priority."""

from sibbc_servicedesk.setup.ticket_setup import configure_helpdesk_settings


def execute():
	configure_helpdesk_settings()
