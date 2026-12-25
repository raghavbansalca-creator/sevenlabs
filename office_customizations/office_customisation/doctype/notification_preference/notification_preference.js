// Button on Notification Preference: create the one-time code a person sends to the bot to link their Telegram.
frappe.ui.form.on("Notification Preference", {
	refresh(frm) {
		if (frm.is_new()) return;
		frm.add_custom_button("Create Telegram link code", () => {
			frappe.confirm(
				"This unlinks any Telegram already linked for this person and creates a new one-time code. Continue?",
				() => frappe.call({
					method: "office_customizations.office_customisation.manager.setup.create_link_code",
					type: "POST",
					args: { user: frm.doc.user },
				}).then((r) => {
					const m = r.message || {};
					frappe.msgprint({
						title: "Link code",
						message: "Ask " + (frm.doc.user_full_name || frm.doc.user) + " to send this code to the bot" +
							(m.bot ? " @" + frappe.utils.escape_html(m.bot) : "") + " from their own Telegram:<br><br><b>" +
							frappe.utils.escape_html(m.code) + "</b><br><br>It works once and is valid for " + m.valid_hours + " hours.",
					});
					frm.reload_doc();
				})
			);
		});
	},
});
