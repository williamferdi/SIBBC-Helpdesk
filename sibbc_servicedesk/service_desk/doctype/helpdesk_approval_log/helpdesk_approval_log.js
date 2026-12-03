// Copyright (c) 2026, SIBBC and contributors
// For license information, please see license.txt

frappe.ui.form.on("Helpdesk Approval Log", {
	setup(frm) {
		frm.set_query("approver", () => ({
			query: "frappe.core.doctype.user.user.user_query",
			filters: { ignore_user_type: 1 },
		}));
		frm.set_query("requesting_department", () => ({ filters: { disabled: 0 } }));
	},
	refresh(frm) {
		if (frm.is_new()) return;
		const run = (method, args) => frm.call(method, args || {}).then(() => frm.reload_doc());
		const open = (r) => r && r.message && frappe.set_route("Form", frm.doctype, r.message);
		const remarks = (label, reqd) => ({ fieldname: "remarks", fieldtype: "Small Text", label, reqd: reqd ? 1 : 0 });
		const me = frappe.session.user;
		if (frm.doc.status === "Pending" && frm.doc.approver === me) {
			const g = __("Decide");
			frm.add_custom_button(__("Approve"), () =>
				frappe.prompt(remarks(__("Remarks"), 0), (v) => run("approve", v), __("Approve")), g);
			frm.add_custom_button(__("Reject"), () =>
				frappe.prompt(remarks(__("Reason"), 1), (v) => run("reject", v), __("Reject")), g);
			frm.add_custom_button(__("Return For Clarification"), () =>
				frappe.prompt(remarks(__("What is unclear?"), 1), (v) => run("return_for_clarification", v), __("Return")), g);
		}
		if (frm.doc.status === "Pending" && frm.doc.approver !== me) {
			frm.add_custom_button(__("Withdraw Request"), () =>
				frappe.prompt({ fieldname: "reason", fieldtype: "Small Text", label: __("Reason"), reqd: 1 },
					(v) => run("cancel_request", v), __("Withdraw")));
			frm.add_custom_button(__("Reassign Approver"), () =>
				frappe.prompt([
					{ fieldname: "new_approver", fieldtype: "Link", options: "User", label: __("New Approver"), reqd: 1 },
					{ fieldname: "reason", fieldtype: "Small Text", label: __("Reason"), reqd: 1 },
				], (v) => frm.call("reassign", v).then(open), __("Reassign")));
		}
		if (["Rejected", "Returned for Clarification", "Cancelled"].includes(frm.doc.status)) {
			frm.add_custom_button(__("Resubmit"), () =>
				frappe.prompt([
					{ fieldname: "request_details", fieldtype: "Small Text", label: __("Updated Request"), default: frm.doc.request_details },
					{ fieldname: "approver", fieldtype: "Link", options: "User", label: __("Approver"), default: frm.doc.approver },
					remarks(__("Resubmission Remarks"), 0),
				], (v) => frm.call("resubmit", v).then(open), __("Resubmit")));
		}
		frm.call("ticket_summary").then((r) => {
			const t = r && r.message;
			if (!t) return;
			const e = frappe.utils.escape_html;
			frm.set_intro(
				`<b>${__("Ticket")} #${e(t.name)}: ${e(t.subject || "")}</b><br>` +
				`${__("Requester")}: ${e(t.raised_by || "")} &middot; ${__("Priority")}: ${e(t.priority || "")}` +
				` &middot; ${__("Department")}: ${e(t.sd_service_department || "")} &middot; ${__("Status")}: ${e(t.status || "")}` +
				(t.description ? `<div style="margin-top:6px;white-space:pre-wrap">${e(t.description)}</div>` : ""),
				"blue"
			);
			if (t.can_open) {
				frm.add_custom_button(__("Open Ticket"), () => frappe.set_route("Form", "HD Ticket", t.name));
			}
		});
	},
});
