// Copyright (c) 2026, SIBBC and contributors
// For license information, please see license.txt

const SD_STAGE_GROUP = __("Workflow");

frappe.ui.form.on("Helpdesk Department Workflow Stage", {
	refresh(frm) {
		if (frm.is_new()) return;
		frm.set_intro(
			__("Status, timestamps and minutes are maintained by workflow actions."),
			"blue"
		);
		const s = frm.doc.status;
		const run = (method, args) =>
			frm.call(method, args || {}).then(() => frm.reload_doc());
		const add = (label, fn) => frm.add_custom_button(label, fn, SD_STAGE_GROUP);

		if (["Transfer Initiated", "Awaiting Acceptance"].includes(s)) {
			add(__("Accept"), () => run("accept"));
		}
		if (["Transfer Initiated", "Awaiting Acceptance", "Accepted", "Queued", "In Progress", "On Hold"].includes(s)) {
			add(__("Assign Employee"), () =>
				frappe.prompt(
					{ fieldname: "user", fieldtype: "Link", options: "User", label: __("Employee"), reqd: 1 },
					(v) => run("assign", v),
					__("Assign employee")
				)
			);
			add(__("Return / Reject"), () =>
				frappe.prompt(
					[
						{ fieldname: "reason", fieldtype: "Small Text", label: __("Reason"), reqd: 1 },
						{
							fieldname: "to_department",
							fieldtype: "Link",
							options: "Helpdesk Department",
							label: __("Send to (default: previous department)"),
							get_query: () => ({ filters: { is_service_department: 1, disabled: 0 } }),
						},
					],
					(v) => run("send_back", v).then(() => frappe.set_route("Form", "HD Ticket", frm.doc.ticket)),
					__("Return ticket")
				)
			);
		}
		if (["Accepted", "Queued"].includes(s)) add(__("Start Work"), () => run("start_work"));
		if (s === "In Progress") {
			add(__("Put On Hold"), () =>
				frappe.prompt(
					[
						{ fieldname: "reason", fieldtype: "Select", options: "Manual Hold\nVendor / Material\nOther", default: "Manual Hold", label: __("Reason") },
						{ fieldname: "delay_category", fieldtype: "Select", label: __("Delay Category"),
						  options: "\nMaterial procurement\nVendor delay\nOther department dependency\nTechnical complexity\nManpower shortage\nIncorrect assignment\nPayment processing\nOther" },
						{ fieldname: "remarks", fieldtype: "Small Text", label: __("Remarks") },
					],
					(v) => run("hold", v),
					__("Put stage on hold")
				)
			);
			add(__("Complete Stage"), () =>
				frappe.prompt(
					{ fieldname: "remarks", fieldtype: "Small Text", label: __("Completion Remarks") },
					(v) => run("complete", v),
					__("Complete stage")
				)
			);
		}
		if (s === "On Hold") add(__("Resume"), () => run("resume"));
		if (s === "Completed" && !frm.doc.handover_initiated_on) {
			add(__("Transfer To Department"), () =>
				frappe.prompt(
					[
						{
							fieldname: "to_department",
							fieldtype: "Link",
							options: "Helpdesk Department",
							label: __("Department"),
							reqd: 1,
							get_query: () => ({ filters: { is_service_department: 1, disabled: 0 } }),
						},
						{ fieldname: "remarks", fieldtype: "Small Text", label: __("Handover Remarks") },
					],
					(v) => run("transfer", v),
					__("Transfer ticket")
				)
			);
		}
		frm.add_custom_button(__("Recalculate Times"), () => run("recompute"));
		frm.add_custom_button(__("Open Ticket"), () => frappe.set_route("Form", "HD Ticket", frm.doc.ticket));
	},
});
