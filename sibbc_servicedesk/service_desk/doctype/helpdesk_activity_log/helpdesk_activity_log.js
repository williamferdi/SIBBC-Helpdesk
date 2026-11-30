// Copyright (c) 2026, SIBBC and contributors
// For license information, please see license.txt

frappe.ui.form.on("Helpdesk Activity Log", {
	setup(frm) {
		frm.set_query("next_department", () => ({ filters: { is_service_department: 1, disabled: 0 } }));
		frm.set_query("stage", () => ({ filters: { ticket: frm.doc.ticket } }));
	},
	refresh(frm) {
		if (frm.is_new()) return;
		const s = frm.doc.status;
		const run = (method, args) => frm.call(method, args || {}).then(() => frm.reload_doc());
		const group = __("Activity");
		if (s === "Pending") frm.add_custom_button(__("Start"), () => run("start_activity"), group);
		if (s === "In Progress") {
			frm.add_custom_button(__("Put On Hold"), () =>
				frappe.prompt({ fieldname: "remarks", fieldtype: "Small Text", label: __("Reason") },
					(v) => run("hold_activity", v), __("Hold activity")), group);
		}
		if (s === "On Hold") frm.add_custom_button(__("Resume"), () => run("resume_activity"), group);
		if (["In Progress", "On Hold"].includes(s)) {
			frm.add_custom_button(__("Complete"), () =>
				frappe.prompt({ fieldname: "remarks", fieldtype: "Small Text", label: __("Remarks") },
					(v) => run("complete_activity", v), __("Complete activity")), group);
		}
		if (["Pending", "In Progress", "On Hold"].includes(s)) {
			frm.add_custom_button(__("Cancel"), () =>
				frappe.prompt({ fieldname: "reason", fieldtype: "Small Text", label: __("Reason"), reqd: 1 },
					(v) => run("cancel_activity", v), __("Cancel activity")), group);
		}
	},
});
