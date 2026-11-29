// Becda: shows the suggestion, confidence and reason of each line, and an "Ask Becda" button on drafts.
(() => {
	const STATE_COLOR = { "Auto-filled": "green", Suggestion: "orange", "No suggestion": "gray" };

	const cell = (state, code, conf, current) => {
		if (!state) return `<span class="text-muted">-</span>`;
		const esc = frappe.utils.escape_html;
		let label = __(state);
		let color = STATE_COLOR[state] || "gray";
		if (state === "Auto-filled" && current && code && current !== code) {
			label = __("Changed by you");
			color = "blue";
		}
		const pct = conf ? ` · ${Math.round(conf)}%` : "";
		const name = code ? `<b>${esc(code)}</b>` : "";
		return `<span class="indicator-pill ${color}">${label}${pct}</span> ${name}`;
	};

	const render = (frm) => {
		const $items = $(frm.fields_dict.items.wrapper);
		$items.find(".becda-panel").remove();
		const rows = (frm.doc.items || []).filter((r) => r.becda_account_state || r.becda_cost_center_state);
		if (!rows.length) return;
		const esc = frappe.utils.escape_html;
		const body = rows
			.map(
				(r) => `<tr>
				<td>${r.idx}</td><td>${esc(r.item_code || r.item_name || "")}</td>
				<td>${cell(r.becda_account_state, r.becda_account, r.becda_account_confidence, r.expense_account)}</td>
				<td>${cell(r.becda_cost_center_state, r.becda_cost_center, r.becda_cost_center_confidence, r.cost_center)}</td>
				<td class="small text-muted">${esc(r.becda_reason || "").replace(/\n/g, "<br>")}</td></tr>`
			)
			.join("");
		const html = `<div class="becda-panel" style="margin-top:12px">
			<div style="font-weight:600;margin-bottom:6px">${__("Becda suggestions")}</div>
			<table class="table table-sm table-bordered" style="margin:0">
			<thead><tr><th>#</th><th>${__("Item")}</th><th>${__("Account")}</th><th>${__("Cost center")}</th>
			<th>${__("Why")}</th></tr></thead><tbody>${body}</tbody></table>
			<div class="small text-muted" style="margin-top:6px">${__(
				"Green: Becda was sure and filled the field. Orange: a suggestion only; the field is yours to choose. Your choices are taught to Becda when you submit."
			)}</div></div>`;
		$items.append(html);
	};

	frappe.ui.form.on("Purchase Invoice", {
		refresh(frm) {
			render(frm);
			if (frm.doc.docstatus !== 0 || frm.doc.is_return || frm.is_new()) return;
			frm.add_custom_button(__("Ask Becda"), () => {
				const run = () =>
					frappe
						.call({
							method: "becda_erpnext.api.refresh_suggestions",
							args: { invoice: frm.doc.name },
							freeze: true,
							freeze_message: __("Asking Becda..."),
						})
						.then((r) => {
							const m = r.message || {};
							if (m.skipped === "not_configured") {
								frappe.msgprint(__("Becda is not configured. Open Becda Settings."));
							} else if (!m.error) {
								frappe.show_alert({
									message: __("Becda: {0} filled, {1} suggested, {2} without suggestion.", [
										m.auto || 0,
										m.hint || 0,
										m.none || 0,
									]),
									indicator: "green",
								});
							}
							frm.reload_doc();
						});
				frm.is_dirty() ? frm.save().then(run) : run();
			});
		},
	});
})();
