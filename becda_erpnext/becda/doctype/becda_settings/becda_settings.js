frappe.ui.form.on("Becda Settings", {
	test_connection(frm) {
		const run = () =>
			frappe
				.call("becda_erpnext.becda.doctype.becda_settings.becda_settings.test_connection")
				.then((r) => {
					const m = r.message || {};
					frappe.show_alert({ message: m.message, indicator: m.ok ? "green" : "red" }, 8);
					frm.reload_doc();
				});
		frm.is_dirty() ? frm.save().then(run) : run();
	},
});
