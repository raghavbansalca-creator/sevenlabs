// Buttons on SLV Manager Settings: connect the Telegram webhook and run a job by hand.
frappe.ui.form.on("SLV Manager Settings", {
	refresh(frm) {
		const base = "office_customizations.office_customisation.manager.";
		frm.add_custom_button("Check webhook", () => {
			frappe.call(base + "setup.webhook_status").then((r) => {
				const m = r.message || {};
				frappe.msgprint({
					title: "Telegram webhook",
					message: [
						m.connected_here ? "Telegram is sending messages to this site." : "Telegram is NOT sending messages to this site.",
						"Telegram's address: " + (m.url || "none"),
						"This site's address: " + m.expected_url,
						"Waiting on Telegram: " + (m.pending == null ? "unknown" : m.pending),
						m.last_error ? "Last error: " + m.last_error : "",
					].filter(Boolean).join("<br>"),
				});
			});
		}, "Telegram");
		frm.add_custom_button("Connect webhook to this site", () => {
			frappe.confirm(
				"From this moment Telegram sends every message to this site, and the older pilot script stops receiving them. Connect now?",
				() => frappe.call({ method: base + "setup.connect_webhook", type: "POST" }).then((r) => {
					const m = r.message || {};
					frappe.msgprint(m.ok ? "Connected. Telegram now sends messages here." : "Telegram refused: " + (m.description || "no reason given"));
					frm.reload_doc();
				})
			);
		}, "Telegram");
		frm.add_custom_button("Disconnect webhook", () => {
			frappe.confirm("Telegram will stop sending messages to any address. Disconnect?", () =>
				frappe.call({ method: base + "setup.disconnect_webhook", type: "POST" }).then((r) => {
					frappe.msgprint((r.message || {}).ok ? "Disconnected." : "Telegram refused.");
				})
			);
		}, "Telegram");
		["plan", "followup", "report"].forEach((job) => {
			frm.add_custom_button("Run " + job + " now", () => {
				frappe.confirm("Send the " + job + " now, to real people?", () =>
					frappe.call({ method: base + "jobs.run_now", type: "POST", args: { job } }).then((r) => {
						frappe.msgprint("Sent: " + ((r.message || {}).sent || 0));
					})
				);
			}, "Run by hand");
		});
	},
});
