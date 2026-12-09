"""HD Ticket integration records: custom fields, extra statuses, template rows, HD Settings.

All functions are idempotent. Custom fields are (re)applied on every migrate because
`create_custom_fields` updates existing definitions in place; statuses and template rows
are create-only so administrators can relabel them.
"""

from __future__ import annotations

import frappe
from frappe.custom.doctype.custom_field.custom_field import create_custom_fields

OPERATIONAL_STAGES = (
	"New",
	"Awaiting Acceptance",
	"Queued",
	"In Progress",
	"Waiting for Approval",
	"Waiting for Requester",
	"Waiting for Vendor/Material",
	"Quality Check",
	"Stage Completed",
	"Awaiting Requester Confirmation",
	"Completed",
)

SLA_STATES = "\nWithin SLA\nMet\nBreached"

TICKET_FIELDS = {
	"HD Ticket": [
		{"fieldname": "sd_tab", "fieldtype": "Tab Break", "label": "Service Desk", "insert_after": "feedback_extra"},
		# --- request
		{"fieldname": "sd_request_section", "fieldtype": "Section Break", "label": "Request", "insert_after": "sd_tab"},
		{
			"fieldname": "sd_service_category",
			"fieldtype": "Link",
			"label": "Service Category",
			"options": "Helpdesk Service Category",
			"insert_after": "sd_request_section",
			"in_standard_filter": 1,
			"search_index": 1,
		},
		{
			"fieldname": "sd_category",
			"fieldtype": "Link",
			"label": "Category",
			"options": "Helpdesk Service Category",
			"read_only": 1,
			"insert_after": "sd_service_category",
		},
		{
			"fieldname": "sd_subcategory",
			"fieldtype": "Link",
			"label": "Subcategory",
			"options": "Helpdesk Service Category",
			"read_only": 1,
			"insert_after": "sd_category",
		},
		{
			"fieldname": "sd_expected_completion",
			"fieldtype": "Date",
			"label": "Expected Completion Date",
			"insert_after": "sd_subcategory",
		},
		{"fieldname": "sd_request_cb", "fieldtype": "Column Break", "insert_after": "sd_expected_completion"},
		{
			"fieldname": "sd_requester_employee_id",
			"fieldtype": "Data",
			"label": "Requester Employee ID",
			"read_only": 1,
			"insert_after": "sd_request_cb",
			"search_index": 1,
		},
		{
			"fieldname": "sd_requester_name",
			"fieldtype": "Data",
			"label": "Requester Name",
			"read_only": 1,
			"insert_after": "sd_requester_employee_id",
		},
		{
			"fieldname": "sd_requesting_department",
			"fieldtype": "Link",
			"label": "Requesting Department",
			"options": "Helpdesk Department",
			"insert_after": "sd_requester_name",
			"in_standard_filter": 1,
			"search_index": 1,
		},
		# --- responsibility
		{"fieldname": "sd_resp_section", "fieldtype": "Section Break", "label": "Responsibility", "insert_after": "sd_requesting_department"},
		{
			"fieldname": "sd_service_department",
			"fieldtype": "Link",
			"label": "Service Department",
			"options": "Helpdesk Department",
			"insert_after": "sd_resp_section",
			"in_standard_filter": 1,
			"search_index": 1,
		},
		{
			"fieldname": "sd_coordinator",
			"fieldtype": "Link",
			"label": "Coordinator",
			"options": "User",
			"insert_after": "sd_service_department",
		},
		{"fieldname": "sd_resp_cb", "fieldtype": "Column Break", "insert_after": "sd_coordinator"},
		{
			"fieldname": "sd_operational_stage",
			"fieldtype": "Select",
			"label": "Operational Stage",
			"options": "\n".join(OPERATIONAL_STAGES),
			"default": "New",
			"read_only": 1,
			"insert_after": "sd_resp_cb",
			"in_standard_filter": 1,
			"search_index": 1,
		},
		{
			"fieldname": "sd_current_stage",
			"fieldtype": "Link",
			"label": "Current Workflow Stage",
			"options": "Helpdesk Department Workflow Stage",
			"read_only": 1,
			"insert_after": "sd_operational_stage",
		},
		{"fieldname": "sd_stage_count", "fieldtype": "Int", "label": "Workflow Stages", "read_only": 1, "default": "0", "insert_after": "sd_current_stage"},
		{"fieldname": "sd_transfer_count", "fieldtype": "Int", "label": "Department Transfers", "read_only": 1, "default": "0", "insert_after": "sd_stage_count"},
		{"fieldname": "sd_rework_count", "fieldtype": "Int", "label": "Returns / Rework", "read_only": 1, "default": "0", "insert_after": "sd_transfer_count"},
		# --- SLA
		{"fieldname": "sd_sla_section", "fieldtype": "Section Break", "label": "Service Desk SLA (working hours)", "insert_after": "sd_rework_count"},
		{
			"fieldname": "sd_sla_rule",
			"fieldtype": "Link",
			"label": "SLA Rule",
			"options": "Helpdesk SLA Rule",
			"read_only": 1,
			"insert_after": "sd_sla_section",
		},
		{"fieldname": "sd_registered_on", "fieldtype": "Datetime", "label": "Registered On", "read_only": 1, "insert_after": "sd_sla_rule"},
		{"fieldname": "sd_first_response_due", "fieldtype": "Datetime", "label": "First Response Due", "read_only": 1, "insert_after": "sd_registered_on"},
		{"fieldname": "sd_resolution_due", "fieldtype": "Datetime", "label": "Resolution Due", "read_only": 1, "insert_after": "sd_first_response_due", "search_index": 1},
		{"fieldname": "sd_sla_cb", "fieldtype": "Column Break", "insert_after": "sd_resolution_due"},
		{"fieldname": "sd_first_response_minutes", "fieldtype": "Float", "label": "First Response (working min)", "read_only": 1, "precision": "2", "insert_after": "sd_sla_cb"},
		{"fieldname": "sd_first_response_sla", "fieldtype": "Select", "label": "First Response SLA", "options": SLA_STATES, "read_only": 1, "insert_after": "sd_first_response_minutes"},
		{"fieldname": "sd_resolution_minutes", "fieldtype": "Float", "label": "Resolution (working min)", "read_only": 1, "precision": "2", "insert_after": "sd_first_response_sla"},
		{"fieldname": "sd_resolution_sla", "fieldtype": "Select", "label": "Resolution SLA", "options": SLA_STATES, "read_only": 1, "insert_after": "sd_resolution_minutes", "in_standard_filter": 1},
		{
			"fieldname": "sd_excluded_wait_minutes",
			"fieldtype": "Float",
			"label": "Excluded Waiting (working min)",
			"description": "Requester / approval / vendor waiting excluded from resolution time per Service Desk Settings.",
			"read_only": 1,
			"precision": "2",
			"insert_after": "sd_resolution_sla",
		},
		{"fieldname": "sd_pending_approvals", "fieldtype": "Int", "label": "Pending Approvals", "read_only": 1, "default": "0", "insert_after": "sd_excluded_wait_minutes", "in_standard_filter": 1},
		{"fieldname": "sd_pending_clarifications", "fieldtype": "Int", "label": "Pending Clarifications", "read_only": 1, "default": "0", "insert_after": "sd_pending_approvals", "in_standard_filter": 1},
		# --- closure / reopen
		{"fieldname": "sd_closure_section", "fieldtype": "Section Break", "label": "Closure & Reopening", "insert_after": "sd_resolution_sla"},
		{"fieldname": "sd_delivered_on", "fieldtype": "Datetime", "label": "Delivered To Requester", "read_only": 1, "insert_after": "sd_closure_section"},
		{"fieldname": "sd_confirmed_on", "fieldtype": "Datetime", "label": "Requester Confirmed", "read_only": 1, "insert_after": "sd_delivered_on"},
		{"fieldname": "sd_confirmation_minutes", "fieldtype": "Float", "label": "Requester Confirmation (working min)", "read_only": 1, "precision": "2", "insert_after": "sd_confirmed_on"},
		{"fieldname": "sd_resolved_on", "fieldtype": "Datetime", "label": "Resolved On", "read_only": 1, "insert_after": "sd_confirmation_minutes"},
		{"fieldname": "sd_closed_on", "fieldtype": "Datetime", "label": "Closed On", "read_only": 1, "insert_after": "sd_resolved_on"},
		{"fieldname": "sd_closure_cb", "fieldtype": "Column Break", "insert_after": "sd_closed_on"},
		{"fieldname": "sd_reopen_count", "fieldtype": "Int", "label": "Times Reopened", "read_only": 1, "default": "0", "insert_after": "sd_closure_cb"},
		{
			"fieldname": "sd_reopen_reason",
			"fieldtype": "Small Text",
			"label": "Reason For Reopening",
			"description": "Fill in before moving a resolved or closed ticket back to an open status.",
			"insert_after": "sd_reopen_count",
		},
	]
}

# Extra statuses: Paused category stops Helpdesk's own SLA clock.
STATUSES = (
	# name, category, customer label, color, order
	("Awaiting Requester", "Paused", "Awaiting Your Response", "Orange", 5),
	("Awaiting Approval", "Paused", "Awaiting Approval", "Purple", 6),
	("Awaiting Confirmation", "Paused", "Please Confirm Completion", "Cyan", 7),
)

# Fields on Helpdesk's ticket pages (Default template): portal form + agent sidebar.
TEMPLATE_FIELDS = (
	# fieldname, required, visible_to, editable_after_creation, url_method, placeholder
	("sd_service_category", 1, "Everyone", 0, "sibbc_servicedesk.api.portal_service_categories", "What do you need help with?"),
	("sd_expected_completion", 0, "Everyone", 0, None, "When do you need this by?"),
	("sd_service_department", 0, "Agents", 1, None, None),
	("sd_requesting_department", 0, "Agents", 1, None, None),
	("sd_operational_stage", 0, "Agents", 0, None, None),
)


def ensure_ticket_fields():
	create_custom_fields(TICKET_FIELDS, ignore_validate=True, update=True)


def ensure_ticket_statuses():
	for name, category, label_customer, color, order in STATUSES:
		if frappe.db.exists("HD Ticket Status", name):
			continue
		frappe.get_doc(
			{
				"doctype": "HD Ticket Status",
				"label_agent": name,
				"label_customer": label_customer,
				"category": category,
				"color": color,
				"order": order,
				"enabled": 1,
			}
		).insert(ignore_permissions=True)


def ensure_template_fields(template: str = "Default"):
	if not frappe.db.exists("HD Ticket Template", template):
		return
	doc = frappe.get_doc("HD Ticket Template", template)
	present = {row.fieldname for row in doc.fields}
	added = False
	for fieldname, required, visible_to, editable, url_method, placeholder in TEMPLATE_FIELDS:
		if fieldname in present:
			continue
		doc.append(
			"fields",
			{
				"fieldname": fieldname,
				"required": required,
				"visible_to": visible_to,
				"editable_after_creation": editable,
				"url_method": url_method,
				"placeholder": placeholder,
			},
		)
		added = True
	if added:
		doc.flags.ignore_permissions = True
		doc.save()


AGENT_FORM_SCRIPT = "SIBBC Service Desk - Agent Workflow"
PORTAL_FORM_SCRIPT = "SIBBC Service Desk - Requester Confirmation"

REQUESTS_JS = r"""
// Approvals and clarifications popup, shared by the agent and requester ticket screens.
function sdShowRequests(doc, r, $dialog, say) {
  const staff = !r.requester_view;
  const esc = (v) => String(v == null ? "" : v).replace(/[&<>"']/g, (ch) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[ch]);
  const nl = (v) => esc(v).split(String.fromCharCode(10)).join("<br>");
  const hrs = (v) => (v == null ? "" : esc(v) + " working h");
  const COLORS = { Pending: "#b45309", Approved: "#15803d", Responded: "#15803d", Rejected: "#b91c1c", "Returned for Clarification": "#7c3aed", Cancelled: "#6b7280" };
  const pill = (s) => '<span style="display:inline-block;padding:1px 8px;border-radius:10px;font-size:12px;font-weight:600;color:#fff;background:' + (COLORS[s] || "#6b7280") + '">' + esc(s) + "</span>";
  const slaPill = (s) => (s ? ' <span style="font-size:12px;color:' + (s === "Breached" ? "#b91c1c" : "#15803d") + '">SLA ' + esc(s) + "</span>" : "");
  const row = (label, value) => (value === "" || value == null ? "" : '<tr><td style="color:#6b7280;padding:2px 12px 2px 0;vertical-align:top;white-space:nowrap">' + label + '</td><td style="padding:2px 0">' + value + "</td></tr>");
  const card = (title, href, status, sla, rows) =>
    '<div style="border:1px solid #e5e7eb;border-radius:8px;padding:10px 12px;margin-bottom:10px">' +
    '<div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:6px;gap:8px">' +
    (staff ? '<a href="' + href + '" target="_blank" style="font-weight:600;text-decoration:underline">' + esc(title) + "</a>" : '<span style="font-weight:600">' + esc(title) + "</span>") +
    "<span>" + pill(status) + slaPill(sla) + "</span></div>" +
    '<table style="width:100%;font-size:13px;border-collapse:collapse">' + rows.join("") + "</table></div>";
  const heading = (t, n) => '<div style="font-weight:600;font-size:14px;margin:14px 0 8px">' + t + " (" + n + ")</div>";
  const apr = r.approvals.map((a) => card(
    a.name + " · " + (a.type || "Approval") + (a.level > 1 ? " · Level " + a.level : ""),
    "/app/helpdesk-approval-log/" + encodeURIComponent(a.name), a.status, a.sla_state, [
      row("Request", nl(a.details)),
      row("Amount", a.amount != null ? esc(Number(a.amount).toLocaleString("en-IN", { minimumFractionDigits: 2 })) : ""),
      row("Requested by", esc(a.requested_by) + (a.department ? " (" + esc(a.department) + ")" : "")),
      row("Approver", esc(a.approver)),
      row("Requested on", esc(a.requested_on)),
      row("Due", esc(a.due_on)),
      row("Decided on", esc(a.decided_on) || (staff || !a.pending ? "" : '<i style="color:#b45309">Waiting for the approver</i>')),
      row(a.pending ? "Waiting so far" : "Waited", hrs(a.waiting_hours)),
      row(staff ? "Approver remarks" : "Remarks", nl(a.remarks)),
      row("Resubmission of", esc(a.resubmission_of)),
    ]));
  const clr = r.clarifications.map((c) => card(
    c.name + " · " + (c.category || "Clarification"),
    "/app/helpdesk-clarification-log/" + encodeURIComponent(c.name), c.status, c.sla_state, [
      row("Question", nl(c.question)),
      row("Asked by", esc(c.requested_by) + (c.department ? " (" + esc(c.department) + ")" : "")),
      row("Asked to", esc(c.requested_from)),
      row("Asked on", esc(c.requested_on)),
      row(staff ? "Due" : "Please answer by", c.pending || staff ? esc(c.due_on) : ""),
      row(c.status === "Cancelled" ? "Cancel reason" : "Answer", nl(c.response) || (c.pending ? '<i style="color:#b45309">' + (staff ? "Waiting for the requester" : "Waiting for your answer: reply to this ticket") + "</i>" : "")),
      row("Answered on", esc(c.response_on)),
      row(c.pending ? "Waiting so far" : "Response time", hrs(c.waiting_hours)),
      row("Reminders sent", c.reminders ? esc(c.reminders) : ""),
    ]));
  const none = '<div style="color:#6b7280;font-size:13px">None</div>';
  const html = '<div style="max-height:65vh;overflow-y:auto;padding-right:4px">' +
    heading("Approvals", apr.length) + (apr.join("") || none) +
    heading("Clarifications", clr.length) + (clr.join("") || none) + "</div>";
  if ($dialog) $dialog({ title: "Approvals and clarifications · #" + doc.name, size: "3xl", html });
  else if (say) say("Please refresh the page to view the details", "error");
}

function sdRequestsButton(doc, requests, $dialog, say) {
  const nApr = requests.approvals.length, nClr = requests.clarifications.length;
  if (!nApr && !nClr) return null;
  const waiting = requests.approvals.filter((a) => a.pending).length + requests.clarifications.filter((c) => c.pending).length;
  return {
    label: "Approvals " + nApr + " · Clarifications " + nClr + (waiting ? " (" + waiting + " pending)" : ""),
    variant: waiting ? "subtle" : "outline",
    theme: waiting ? "orange" : "gray",
    onClick: () => sdShowRequests(doc, requests, $dialog, say),
  };
}
"""

AGENT_SCRIPT = REQUESTS_JS + r"""
// Managed by sibbc_servicedesk (overwritten on migrate). Workflow actions for the ticket's current stage.
async function setupForm({ doc, call, toast, createToast, $dialog }) {
  if (!doc || !doc.name) return { actions: [] };
  let available = [];
  let requests = { approvals: [], clarifications: [] };
  try {
    [available, requests] = await Promise.all([
      call("sibbc_servicedesk.api.workflow_actions", { ticket: doc.name }),
      call("sibbc_servicedesk.api.ticket_requests", { ticket: doc.name }).catch(() => requests),
    ]);
    available = available || [];
    requests = requests || { approvals: [], clarifications: [] };
  } catch (e) {
    return { actions: [] };
  }
  const say = (message, type) => {
    if (createToast) createToast({ message, type });
    else if (toast) toast(message);
  };
  const run = async (action, args) => {
    try {
      await call("sibbc_servicedesk.api.workflow_do", Object.assign({ ticket: doc.name, action }, args || {}));
      say("Done", "success");
      setTimeout(() => window.location.reload(), 700);
    } catch (e) {
      say((e && e.messages && e.messages[0]) || (e && e.message) || "Action failed", "error");
    }
  };
  const ask = (question, fallback) => {
    const v = window.prompt(question, fallback || "");
    return v === null ? null : v.trim();
  };
  const handlers = {
    accept: () => run("accept"),
    assign: () => { const u = ask("Assign to (user e-mail):"); if (u) run("assign", { user: u }); },
    start: () => run("start"),
    hold: () => { const r = ask("Reason for putting the stage on hold:"); if (r) run("hold", { remarks: r }); },
    resume: () => run("resume"),
    complete: () => { const r = ask("Completion remarks (optional):"); if (r !== null) run("complete", { remarks: r }); },
    transfer: async () => {
      const depts = (await call("sibbc_servicedesk.api.service_departments", {})) || [];
      const d = ask("Transfer to which department?\n" + depts.join(", "));
      if (!d) return;
      const r = ask("Handover remarks (optional):");
      if (r === null) return;
      run("transfer", { to_department: d, remarks: r });
    },
    send_back: () => { const r = ask("Reason for returning / rejecting:"); if (r) run("send_back", { reason: r }); },
    request_confirmation: () => { const r = ask("Message to the requester (optional):"); if (r !== null) run("request_confirmation", { remarks: r }); },
    approve: (a) => {
      if (!window.confirm("Approve this request?\n\n" + summary(a))) return;
      const r = ask("Remarks (optional):");
      if (r !== null) run("approve", { approval: a.approval, remarks: r });
    },
    reject: (a) => { const r = ask("Reason for rejecting:\n\n" + summary(a)); if (r) run("reject", { approval: a.approval, remarks: r }); },
    return_approval: (a) => { const r = ask("What is unclear? (sent back to the requester)\n\n" + summary(a)); if (r) run("return_approval", { approval: a.approval, remarks: r }); },
    open_approval: (a) => window.open("/app/helpdesk-approval-log/" + encodeURIComponent(a.approval), "_blank"),
    confirm_completion: async () => {
      if (!window.confirm("Confirm that this request has been completed?")) return;
      const answer = ask("How satisfied are you? Rate from 1 (poor) to 5 (excellent):", "5");
      if (answer === null) return;
      const rating = parseInt(answer, 10);
      if (!(rating >= 1 && rating <= 5)) { say("Please enter a number from 1 to 5", "error"); return; }
      const comment = ask("Any comments for the team? (optional)");
      if (comment === null) return;
      try {
        await call("sibbc_servicedesk.api.confirm_completion", { ticket: doc.name, rating, comment });
        say("Thank you, the ticket is resolved", "success");
        setTimeout(() => window.location.reload(), 700);
      } catch (e) {
        say((e && e.messages && e.messages[0]) || (e && e.message) || "Could not confirm", "error");
      }
    },
  };
  const summary = (a) => [a.details, a.requested_by ? "Requested by: " + a.requested_by : "", a.due_on ? "Due: " + a.due_on : ""]
    .filter(Boolean).join("\n");
  const approvalOptions = available
    .filter((a) => a.approval && handlers[a.action])
    .map((a) => ({ label: a.label, onClick: () => handlers[a.action](a) }));
  const confirmOptions = available
    .filter((a) => a.action === "confirm_completion")
    .map((a) => ({ label: a.label, onClick: () => handlers[a.action](a) }));
  const options = available
    .filter((a) => !a.approval && a.action !== "confirm_completion" && handlers[a.action])
    .map((a) => ({ label: a.label, onClick: () => handlers[a.action](a) }));
  if (doc.sd_current_stage) {
    options.push({ label: "Open stage record", onClick: () => window.open("/app/helpdesk-department-workflow-stage/" + doc.sd_current_stage, "_blank") });
  }
  const newRecord = (slug) => () => window.open("/app/" + slug + "/new?ticket=" + encodeURIComponent(doc.name), "_blank");
  options.push({ label: "Add activity", onClick: newRecord("helpdesk-activity-log") });
  options.push({ label: "Ask requester for clarification", onClick: newRecord("helpdesk-clarification-log") });
  options.push({ label: "Request approval", onClick: newRecord("helpdesk-approval-log") });
  options.push({ label: "Record a delay", onClick: newRecord("helpdesk-delay-log") });
  const actions = [];
  const requestsButton = sdRequestsButton(doc, requests, $dialog, say);
  if (requestsButton) actions.push(requestsButton);
  if (confirmOptions.length) {
    actions.push({ group: "Confirmation", buttonLabel: "Confirm completion", variant: "solid", options: confirmOptions });
  }
  if (approvalOptions.length) {
    actions.push({ group: "Approval", buttonLabel: "Approval pending", variant: "solid", options: approvalOptions });
  }
  actions.push({ group: "Stage actions", buttonLabel: "Workflow", options });
  return { actions };
}
"""

PORTAL_SCRIPT = REQUESTS_JS + r"""
// Managed by sibbc_servicedesk (overwritten on migrate). Requester: approvals/clarifications on the
// ticket, and confirming a delivered service.
async function setupForm({ doc, call, createToast, $dialog }) {
  if (!doc || !doc.name) return { actions: [] };
  const say = (message, type) => createToast && createToast({ message, type });
  const actions = [];
  try {
    const requests = await call("sibbc_servicedesk.api.ticket_requests", { ticket: doc.name });
    const button = requests && sdRequestsButton(doc, requests, $dialog, say);
    if (button) actions.push(button);
  } catch (e) {
    // no access or not available: just show no button
  }
  if (doc.status !== "Awaiting Confirmation") return { actions };
  return {
    actions: actions.concat([
      {
        label: "Confirm completion",
        variant: "solid",
        onClick: async () => {
          if (!window.confirm("Confirm that this request has been completed?")) return;
          const answer = window.prompt("How satisfied are you? Rate from 1 (poor) to 5 (excellent):", "5");
          if (answer === null) return;
          const rating = parseInt(answer, 10);
          if (!(rating >= 1 && rating <= 5)) {
            if (createToast) createToast({ message: "Please enter a number from 1 to 5", type: "error" });
            return;
          }
          const comment = window.prompt("Any comments for the team? (optional)", "") || "";
          try {
            await call("sibbc_servicedesk.api.confirm_completion", { ticket: doc.name, rating, comment });
            window.location.reload();
          } catch (e) {
            const msg = (e && e.messages && e.messages[0]) || "Could not confirm";
            if (createToast) createToast({ message: msg, type: "error" });
          }
        },
      },
    ]),
  };
}
"""


def ensure_form_scripts():
	"""Managed HD Form Scripts (agent workflow dropdown, requester confirmation button)."""
	for name, script, portal in ((AGENT_FORM_SCRIPT, AGENT_SCRIPT, 0), (PORTAL_FORM_SCRIPT, PORTAL_SCRIPT, 1)):
		values = {
			"dt": "HD Ticket",
			"apply_to": "Form",
			"enabled": 1,
			"script": script.strip(),
			"apply_to_customer_portal": portal,
			"apply_on_new_page": 0,
		}
		if frappe.db.exists("HD Form Script", name):
			doc = frappe.get_doc("HD Form Script", name)
			if all(doc.get(k) == v for k, v in values.items() if k != "enabled"):
				continue
			doc.update({k: v for k, v in values.items() if k != "enabled"})  # admins may disable it
			doc.flags.ignore_permissions = True
			doc.save()
		else:
			doc = frappe.new_doc("HD Form Script")
			doc.update(values)
			doc.flags.ignore_permissions = True
			doc.insert(set_name=name)


def configure_helpdesk_settings():
	"""One-time HD Settings defaults for this site (run from a patch and after install)."""
	settings = frappe.get_single("HD Settings")
	settings.restrict_tickets_by_agent_group = 1
	if not settings.default_priority and frappe.db.exists("HD Ticket Priority", "Medium"):
		settings.default_priority = "Medium"
	settings.flags.ignore_permissions = True
	settings.flags.ignore_mandatory = True
	settings.save()
