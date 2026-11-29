import frappe


def before_tests():
    """Completes the ERPNext setup wizard on an empty test site (the CI site)."""
    frappe.clear_cache()
    if not frappe.db.a_row_exists("Company"):
        from erpnext.setup.utils import before_tests as erpnext_before_tests

        erpnext_before_tests()
    frappe.db.commit()
