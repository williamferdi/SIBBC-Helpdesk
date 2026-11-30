// Copyright (c) 2026, SIBBC and contributors
// For license information, please see license.txt

frappe.ui.form.on("Helpdesk Clarification Log", {
	refresh(frm) {
		if (frm.is_new()) return;
		const run = (method, args) => frm.call(method, args || {}).then(() => frm.reload_doc());
		if (frm.doc.status === "Pending") {
			frm.add_custom_button(__("Record Response (phone / in person)"), () =>
				frappe.prompt({ fieldname: "response", fieldtype: "Small Text", label: __("Response"), reqd: 1 },
					(v) => run("record_response", v), __("Record response")));
			frm.add_custom_button(__("Cancel Request"), () =>
				frappe.prompt({ fieldname: "reason", fieldtype: "Small Text", label: __("Reason"), reqd: 1 },
					(v) => run("cancel_request", v), __("Cancel clarification")));
		}
		frm.add_custom_button(__("Open Ticket"), () => frappe.set_route("Form", "HD Ticket", frm.doc.ticket));
	},
});
