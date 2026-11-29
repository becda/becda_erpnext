import secrets

import frappe
from frappe import _
from frappe.model.document import Document

from becda_erpnext import client


class BecdaSettings(Document):
    def validate(self):
        self.base_url = (self.base_url or client.DEFAULT_URL).strip().rstrip("/")
        problem = client.url_problem(self.base_url)
        if problem:
            frappe.throw(_(problem))
        self.ask_key_again_if_url_changed()
        self.tenant_id = (self.tenant_id or "").strip()
        self.timeout = max(1, min(60, int(self.timeout or 5)))
        if not self.salt:
            self.salt = secrets.token_hex(16)

    def ask_key_again_if_url_changed(self):
        """The stored key goes only to the address it was entered for. A new address needs the key
        typed again in the same save (an unchanged Password field holds only asterisks)."""
        before = self.get_doc_before_save()
        if not before or (before.base_url or "").rstrip("/") == self.base_url:
            return
        if not before.api_key:
            return
        if not self.api_key or set(self.api_key) == {"*"}:
            frappe.throw(_("The API base URL changed. Enter the API key again to send it to the new address."))


def get_cfg():
    """Settings as a plain dict. Never raises: a broken setting turns Becda off, not the invoice."""
    s = frappe.get_cached_doc("Becda Settings")
    if not s.salt:  # never hash with an empty salt
        frappe.db.set_single_value("Becda Settings", "salt", secrets.token_hex(16))
        frappe.clear_document_cache("Becda Settings", "Becda Settings")
        s = frappe.get_cached_doc("Becda Settings")
    key = s.get_password("api_key", raise_exception=False) if s.api_key else ""
    cfg = {
        "enabled": bool(s.enabled),
        "base_url": s.base_url or client.DEFAULT_URL,
        "tenant": s.tenant_id or "",
        "api_key": key or "",
        "timeout": int(s.timeout or 5),
        "suggest_cost_center": bool(s.suggest_cost_center),
        "send_supplier": bool(s.send_supplier),
        "send_item_code": bool(s.send_item_code),
        "send_item_group": bool(s.send_item_group),
        "send_uom": bool(s.send_uom),
        "send_amount": bool(s.send_amount),
        "salt": s.salt or "",
    }
    cfg["configured"] = bool(cfg["enabled"] and cfg["tenant"] and cfg["api_key"])
    return cfg


@frappe.whitelist()
def test_connection():
    frappe.only_for("System Manager")
    client.reset_circuit()
    try:
        r = client.call(get_cfg(), "GET", "whoami", timeout=10)
    except client.BecdaError as e:
        msg = _("Failed: {0}").format(str(e))
        ok = False
    else:
        ok = True
        msg = _("Connected to tenant {0}.").format(r.get("tenant_id", ""))
        if r.get("read_only"):
            msg += " " + _("This key is read-only: suggestions work, learning does not.")
    stamp = frappe.utils.now_datetime().strftime("%Y-%m-%d %H:%M")
    frappe.db.set_single_value("Becda Settings", "connection_status", "%s  %s" % (stamp, msg))
    return {"ok": ok, "message": msg}
