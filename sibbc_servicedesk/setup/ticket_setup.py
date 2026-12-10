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

TIMELINE_JS = r"""
// Time spent per department and the event timeline (agent screen only).
function sdShowTimeline(doc, t, $dialog, say) {
  const esc = (v) => String(v == null ? "" : v).replace(/[&<>"']/g, (ch) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[ch]);
  const dur = (h) => { h = Number(h) || 0; if (h <= 0) return "–"; if (h < 1) return Math.max(1, Math.round(h * 60)) + " min"; return h.toFixed(1) + " h"; };
  const SEG = [
    ["acceptance_hours", "Waiting for acceptance", "#0e7490"],
    ["queue_hours", "Queued (accepted, not started)", "#d97706"],
    ["work_hours", "Working", "#2563eb"],
    ["paused_hours", "Paused (clarification / approval / vendor)", "#9ca3af"],
    ["after_hours", "Completed, not yet handed on", "#7c3aed"],
  ];
  const SLA = { Breached: "#b91c1c", Met: "#15803d", "Within SLA": "#15803d" };
  const sla = (label, s) => (s ? '<span style="font-size:11px;font-weight:600;color:' + (SLA[s] || "#6b7280") + ';margin-left:8px">' + label + " " + esc(s) + "</span>" : "");
  const tile = (label, value, sub, color) =>
    '<div style="flex:1 1 120px;border:1px solid #e5e7eb;border-radius:8px;padding:8px 10px">' +
    '<div style="font-size:11px;color:#6b7280;text-transform:uppercase;letter-spacing:.03em">' + label + "</div>" +
    '<div style="font-size:18px;font-weight:700;color:' + (color || "#111827") + '">' + value + "</div>" +
    (sub ? '<div style="font-size:12px;color:#6b7280">' + sub + "</div>" : "") + "</div>";
  const heading = (text) => '<div style="font-weight:600;font-size:14px;margin:16px 0 8px">' + text + "</div>";

  const cur = t.current;
  const tiles = [
    tile("Total working time", dur(t.total_hours), "since " + esc(t.registered_on) + (t.resolved ? " · until " + esc(t.ended_on) : " · until now")),
    tile("Currently with", t.resolved ? "Resolved" : (cur ? esc(cur.department) : "–"),
      t.resolved ? esc(t.status) : (cur ? esc(cur.status) + " · " + dur(cur.held_hours) + (cur.running ? " and counting" : "") : ""),
      cur && cur.running ? "#b45309" : null),
    tile("Waiting for requester", dur(t.waiting_requester_hours), "clarifications"),
    tile("Waiting for approver", dur(t.waiting_approver_hours), "approvals"),
    tile("Awaiting confirmation", dur(t.confirmation_hours), "requester to confirm"),
  ];

  const max = Math.max(0.01, ...t.departments.map((d) => Number(d.held_hours) || 0));
  const total = Number(t.total_hours) || 0;
  const bars = t.departments.map((d) => {
    const held = Number(d.held_hours) || 0;
    const segs = SEG.map(([key, label, color]) => {
      const v = Number(d[key]) || 0;
      if (v <= 0) return "";
      return '<div title="' + esc(label + ": " + dur(v)) + '" style="width:' + (100 * v / max).toFixed(2) + "%;background:" + color + ';height:100%"></div>';
    }).join("");
    const note = [
      d.visits > 1 ? d.visits + " visits" : "",
      total ? Math.round((100 * held) / total) + "% of total" : "",
      d.breached ? '<span style="color:#b91c1c;font-weight:600">' + d.breached + " SLA breach" + (d.breached > 1 ? "es" : "") + "</span>" : "",
      d.running ? '<span style="color:#b45309;font-weight:600">● with them now</span>' : (d.is_current ? "current stage" : ""),
    ].filter(Boolean).join(" · ");
    const parts = SEG.filter(([key]) => (Number(d[key]) || 0) > 0).map(([key, label]) => esc(label.split(" (")[0]) + " " + dur(d[key])).join(" · ");
    return '<div style="margin-bottom:12px' + (d.running ? ";background:#fffbeb;border-radius:6px;padding:6px 8px" : "") + '">' +
      '<div style="display:flex;justify-content:space-between;gap:8px;font-size:13px;margin-bottom:4px">' +
      '<span><b>' + esc(d.department) + "</b>" + (note ? ' <span style="color:#6b7280">· ' + note + "</span>" : "") + "</span>" +
      '<b style="white-space:nowrap">' + dur(held) + "</b></div>" +
      '<div style="display:flex;height:14px;background:#f3f4f6;border-radius:4px;overflow:hidden">' + segs + "</div>" +
      (parts ? '<div style="font-size:12px;color:#6b7280;margin-top:3px">' + parts + "</div>" : "") + "</div>";
  }).join("");
  const legend = '<div style="display:flex;flex-wrap:wrap;gap:4px 14px;font-size:12px;color:#4b5563;margin-bottom:10px">' +
    SEG.map(([, label, color]) => '<span><span style="display:inline-block;width:10px;height:10px;border-radius:2px;background:' + color + ';margin-right:4px;vertical-align:-1px"></span>' + esc(label) + "</span>").join("") + "</div>";

  const th = (x, right) => '<th style="text-align:' + (right ? "right" : "left") + ';padding:4px 6px;border-bottom:1px solid #e5e7eb;font-weight:600;white-space:nowrap">' + x + "</th>";
  const td = (x, right) => '<td style="text-align:' + (right ? "right" : "left") + ';padding:4px 6px;border-bottom:1px solid #f3f4f6;vertical-align:top' + (right ? ";white-space:nowrap" : "") + '">' + x + "</td>";
  const stageRows = t.stages.map((s) =>
    "<tr" + (s.running ? ' style="background:#fffbeb"' : "") + ">" +
    td('<a href="/app/helpdesk-department-workflow-stage/' + encodeURIComponent(s.name) + '" target="_blank" style="text-decoration:underline">' + esc(s.stage_number) + "</a>") +
    td("<b>" + esc(s.department) + "</b>" + (s.assignee ? '<div style="color:#6b7280">' + esc(s.assignee) + "</div>" : "")) +
    td(esc(s.status) + (s.running ? ' <span style="color:#b45309">●</span>' : "") + '<div style="color:#6b7280">' + esc(s.received_on) + "</div>") +
    td(dur(s.acceptance_hours) + (s.acceptance_sla === "Breached" ? ' <span style="color:#b91c1c">!</span>' : ""), true) +
    td(dur(s.queue_hours), true) +
    td(dur(s.work_hours) + (s.processing_sla === "Breached" ? ' <span style="color:#b91c1c">!</span>' : ""), true) +
    td(dur(s.paused_hours), true) +
    td(dur(s.after_hours), true) +
    td("<b>" + dur(s.held_hours) + "</b>", true) +
    td(dur(s.handover_hours), true) +
    td(Number(s.delay_hours) > 0 ? '<span style="color:#b91c1c">' + dur(s.delay_hours) + "</span>" : "–", true) +
    "</tr>").join("");
  const table = '<div style="overflow-x:auto"><table style="width:100%;font-size:12px;border-collapse:collapse"><thead><tr>' +
    th("#") + th("Department") + th("Status") + th("Acceptance", 1) + th("Queue", 1) + th("Work", 1) + th("Paused", 1) +
    th("After done", 1) + th("Dept. total", 1) + th("Handover", 1) + th("Over target", 1) + "</tr></thead><tbody>" + stageRows + "</tbody></table></div>";

  const DOT = { start: "#111827", stage: "#2563eb", done: "#15803d", hold: "#d97706", warn: "#b91c1c" };
  const events = t.events.map((e) =>
    '<div style="display:flex;gap:10px;padding:5px 0;border-left:2px solid #e5e7eb;margin-left:5px;padding-left:12px;position:relative;font-size:13px">' +
    '<span style="position:absolute;left:-6px;top:9px;width:10px;height:10px;border-radius:50%;background:' + (DOT[e.kind] || "#6b7280") + '"></span>' +
    '<span style="white-space:nowrap;color:#6b7280;min-width:112px">' + esc(e.on) + "</span>" +
    '<span style="flex:1">' + esc(e.text) +
    (e.by || e.department ? ' <span style="color:#6b7280">— ' + esc([e.by, e.department].filter(Boolean).join(", ")) + "</span>" : "") + "</span>" +
    '<span style="white-space:nowrap;color:#6b7280;font-size:12px">' + (Number(e.gap_hours) > 0 ? "+" + dur(e.gap_hours) : "") + "</span></div>").join("");

  const html = '<div style="max-height:70vh;overflow-y:auto;padding-right:4px">' +
    '<div style="display:flex;flex-wrap:wrap;gap:8px">' + tiles.join("") + "</div>" +
    heading("Time by department") + legend + (bars || '<div style="color:#6b7280;font-size:13px">No department stages yet</div>') +
    heading("Stages") + table +
    heading("Timeline (" + t.events.length + " events)") + events +
    '<div style="font-size:11px;color:#6b7280;margin-top:12px">All times are working hours (holidays and off-hours excluded), as of ' + esc(t.as_of) +
    ". A department's total runs from when the ticket reached it until it was handed on; handover waiting is shown per stage but counted once, in the receiving department's acceptance time. \"+ time\" is the working time since the previous event.</div></div>";
  if ($dialog) $dialog({ title: "Time & timeline · #" + doc.name, size: "4xl", html });
  else if (say) say("Please refresh the page to view the timeline", "error");
}
"""

AGENT_SCRIPT = REQUESTS_JS + TIMELINE_JS + r"""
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
  if (doc.sd_current_stage) {
    actions.push({
      label: "Time & timeline",
      variant: "outline",
      theme: "gray",
      onClick: async () => {
        try {
          const t = await call("sibbc_servicedesk.api.ticket_timeline", { ticket: doc.name });
          sdShowTimeline(doc, t, $dialog, say);
        } catch (e) {
          say((e && e.messages && e.messages[0]) || (e && e.message) || "Could not load the timeline", "error");
        }
      },
    });
  }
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
