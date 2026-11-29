"""Pure decision logic. No Frappe import, so it is unit-tested without a site.

A Purchase Invoice line has two decisions: the expense account and the cost center.
Each one is a separate Becda record. The field ``target`` keeps the two apart.
"""

import hashlib
import hmac
import json

TARGETS = ("expense_account", "cost_center")

AUTO = "Auto-filled"
HINT = "Suggestion"
NONE = "No suggestion"

# Bands, not exact amounts: a band is enough to separate small and large purchases.
_BANDS = ((10, "0-10"), (100, "10-100"), (1000, "100-1k"), (10000, "1k-10k"), (100000, "10k-100k"),
          (1000000, "100k-1m"))


def hash_value(salt, value):
    """Salted HMAC-SHA256. The same value always gives the same digest, so Becda can learn
    "this supplier again" without seeing the tax id or the name."""
    return hmac.new(str(salt or "").encode("utf-8"), str(value).strip().encode("utf-8"),
                    hashlib.sha256).hexdigest()[:32]


def amount_band(amount):
    try:
        a = abs(float(amount or 0))
    except (TypeError, ValueError):
        return None
    for limit, label in _BANDS:
        if a < limit:
            return label
    return "1m+"


def build_fields(cfg, line, target):
    """Fields sent for one decision.

    cfg: dict with salt and send_* flags. line: dict with supplier_key, company, item_code,
    item_group, uom, amount. Identifiers (supplier, company, item code) are always hashed.
    Returns an empty dict when there is nothing to send.
    """
    salt = cfg.get("salt")
    f = {}
    if cfg.get("send_supplier") and line.get("supplier_key"):
        f["supplier"] = hash_value(salt, line["supplier_key"])
    if cfg.get("send_item_code") and line.get("item_code"):
        f["item"] = hash_value(salt, line["item_code"])
    if cfg.get("send_item_group") and line.get("item_group"):
        f["item_group"] = str(line["item_group"])
    if cfg.get("send_uom") and line.get("uom"):
        f["uom"] = str(line["uom"])
    if cfg.get("send_amount"):
        band = amount_band(line.get("amount"))
        if band:
            f["amount_band"] = band
    if not f:
        return {}
    if line.get("company"):
        f["company"] = hash_value(salt, line["company"])
    f["target"] = target
    return f


def fields_key(fields_by_target):
    """Short digest of what was sent. The line is asked again only when this changes."""
    raw = json.dumps(fields_by_target, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def decide(response, resolves):
    """Turns one /predict answer into (state, code, confidence, reason, fill).

    resolves: True when the code exists in this company as the right kind of record
    (a ledger Account for expense_account, a Cost Center for cost_center).
    The field is filled only when Becda says auto_approved and the code resolves.
    """
    response = response or {}
    code = response.get("code")
    conf = float(response.get("confidence") or 0.0)
    reason = (response.get("reason") or "").strip()
    if "error" in response or not code:
        return NONE, None, 0.0, reason, False
    if not resolves:
        why = "Becda suggested %s, which is not valid here." % code
        return NONE, None, conf, (why + " " + reason).strip(), False
    if response.get("auto_approved"):
        return AUTO, code, conf, reason, True
    return HINT, code, conf, reason, False


def should_teach(state, suggested, final, placeholder=None):
    """Guide rule: do not teach Becda its own automatic answer back.

    A value Becda filled and nobody changed is skipped. A suggestion the accountant accepted,
    or any value the accountant chose, is taught. The company-wide default (placeholder) left as it
    was is not a decision and is skipped, unless Becda suggested exactly that value and it was kept.
    """
    if not final:
        return False
    if state == AUTO and suggested == final:
        return False
    if placeholder and final == placeholder:
        return state == HINT and suggested == final
    return True
