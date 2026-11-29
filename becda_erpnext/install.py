import secrets

import frappe
from frappe.custom.doctype.custom_field.custom_field import create_custom_fields

from becda_erpnext.logic import AUTO, HINT, NONE

STATES = "\n".join(["", AUTO, HINT, NONE])
_COMMON = {"no_copy": 1, "print_hide": 1, "report_hide": 1}


def _ro(**kw):
    d = dict(_COMMON, read_only=1)
    d.update(kw)
    return d


def custom_fields():
    return {
        "Purchase Invoice Item": [
            _ro(fieldname="becda_section", fieldtype="Section Break", label="Becda", insert_after="cost_center",
                collapsible=1, read_only=0),
            _ro(fieldname="becda_account_state", fieldtype="Select", label="Account", options=STATES,
                insert_after="becda_section"),
            _ro(fieldname="becda_account", fieldtype="Link", label="Suggested account", options="Account",
                insert_after="becda_account_state"),
            _ro(fieldname="becda_account_confidence", fieldtype="Percent", label="Account confidence",
                insert_after="becda_account"),
            _ro(fieldname="becda_column", fieldtype="Column Break", insert_after="becda_account_confidence",
                read_only=0),
            _ro(fieldname="becda_cost_center_state", fieldtype="Select", label="Cost center", options=STATES,
                insert_after="becda_column"),
            _ro(fieldname="becda_cost_center", fieldtype="Link", label="Suggested cost center",
                options="Cost Center", insert_after="becda_cost_center_state"),
            _ro(fieldname="becda_cost_center_confidence", fieldtype="Percent", label="Cost center confidence",
                insert_after="becda_cost_center"),
            _ro(fieldname="becda_reason", fieldtype="Small Text", label="Becda reason",
                insert_after="becda_cost_center_confidence"),
            _ro(fieldname="becda_key", fieldtype="Data", hidden=1, insert_after="becda_reason"),
            _ro(fieldname="becda_taught", fieldtype="Long Text", hidden=1, allow_on_submit=1,
                insert_after="becda_key"),
        ]
    }


def _ensure_salt():
    if not frappe.db.get_single_value("Becda Settings", "salt"):
        frappe.db.set_single_value("Becda Settings", "salt", secrets.token_hex(16))


def after_install():
    create_custom_fields(custom_fields(), ignore_validate=True)
    for k, v in (("enabled", 1), ("base_url", "https://api.becda.com"), ("timeout", 5),
                 ("suggest_cost_center", 1), ("send_supplier", 1), ("send_item_code", 1),
                 ("send_item_group", 1), ("send_uom", 1), ("send_amount", 1)):
        # tabSingles has no "modified" column, so a plain SQL lookup instead of get_value (which orders by it)
        stored = frappe.db.sql("select value from `tabSingles` where doctype=%s and field=%s",
                               ("Becda Settings", k))
        if not stored:
            frappe.db.set_single_value("Becda Settings", k, v)
    _ensure_salt()


def after_migrate():
    create_custom_fields(custom_fields(), ignore_validate=True)
    _ensure_salt()


def before_uninstall():
    names = [f["fieldname"] for f in custom_fields()["Purchase Invoice Item"]]
    for name in frappe.get_all("Custom Field", filters={"dt": "Purchase Invoice Item", "fieldname": ["in", names]},
                               pluck="name"):
        frappe.delete_doc("Custom Field", name, ignore_permissions=True)
    frappe.clear_cache(doctype="Purchase Invoice Item")
