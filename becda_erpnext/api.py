import frappe
from frappe import _


@frappe.whitelist()
def refresh_suggestions(invoice):
    """'Ask Becda' button: asks again for every line of a draft invoice and saves it."""
    doc = frappe.get_doc("Purchase Invoice", invoice)
    doc.check_permission("write")
    if doc.docstatus != 0:
        frappe.throw(_("Becda suggests accounts for draft invoices only."))
    doc.flags.becda_force = True
    doc.save()
    return doc.flags.becda_result or {}
