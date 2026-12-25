// Approve / Reject on the form, for when Telegram is not at hand. Same rules as the Telegram buttons.
frappe.ui.form.on("Manager Approval", {
	refresh(frm) {
		if (frm.is_new() || frm.doc.status !== "Pending") return;
		const decide = (approve) => {
			frappe.prompt(
				[{ fieldname: "note", fieldtype: "Small Text", label: "Note for the person (optional)" }],
				(values) => frappe.call({
					method: "office_customizations.office_customisation.manager.approvals.decide_in_erp",
					type: "POST",
					args: { name: frm.doc.name, approve: approve ? 1 : 0, note: values.note },
				}).then((r) => {
					frappe.show_alert((r.message || {}).result || "Done");
					frm.reload_doc();
				}),
				approve ? "Approve" : "Reject",
				approve ? "Approve" : "Reject"
			);
		};
		frm.add_custom_button("Approve", () => decide(true)).addClass("btn-primary");
		frm.add_custom_button("Reject", () => decide(false));
	},
});
