// Copyright (c) 2026, SIBBC and contributors
// For license information, please see license.txt

frappe.ui.form.on("Helpdesk Closure Exception", {
	refresh(frm) {
		if (frm.is_new() || frm.doc.status !== "Pending") return;
		const decide = (method, label) =>
			frappe.prompt(
				{ fieldname: "remarks", fieldtype: "Small Text", label: __("Remarks") },
				({ remarks }) => frm.call(method, { remarks }).then(() => frm.reload_doc()),
				label
			);
		frm.add_custom_button(__("Approve"), () => decide("approve", __("Approve exception")), __("Decide"));
		frm.add_custom_button(__("Reject"), () => decide("reject", __("Reject exception")), __("Decide"));
		if (frm.doc.requested_by === frappe.session.user) {
			frm.add_custom_button(__("Cancel Request"), () =>
				frm.call("cancel_request").then(() => frm.reload_doc())
			);
		}
	},
});
