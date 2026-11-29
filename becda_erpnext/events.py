"""Purchase Invoice hooks.

Draft save  -> one predict-batch call for the lines that changed; fill the field only when Becda is sure.
Submit      -> background job: /learn for each decision a person made (not for Becda's own unchanged answer).
Cancel      -> background job: /rollback for each record that was taught.
Hourly      -> retry what failed because Becda was unreachable.
A Becda error never stops saving, submitting or cancelling.
"""

import hashlib
import json
import logging

import frappe
from frappe import _
from frappe.utils import add_days, getdate, now_datetime

from becda_erpnext import client, logic
from becda_erpnext.becda.doctype.becda_settings.becda_settings import get_cfg

logger = logging.getLogger(__name__)

MAX_LINES = 200  # two records per line; the batch API takes up to 1000
LABEL = {"expense_account": "Account", "cost_center": "Cost center"}
FIELDS = {  # target -> (state field, suggested code field, confidence field)
    "expense_account": ("becda_account_state", "becda_account", "becda_account_confidence"),
    "cost_center": ("becda_cost_center_state", "becda_cost_center", "becda_cost_center_confidence"),
}


# ---------------------------------------------------------------- what is sent
def targets(cfg):
    return logic.TARGETS if cfg["suggest_cost_center"] else ("expense_account",)


def eligible_rows(doc):
    """Lines of services and non-stock items. Stock items and fixed assets get their account from
    ERPNext's inventory and asset rules, so Becda leaves them alone."""
    out = []
    for row in doc.get("items") or []:
        if row.get("is_fixed_asset"):
            continue
        if row.item_code and frappe.get_cached_value("Item", row.item_code, "is_stock_item"):
            continue
        out.append(row)
    return out[:MAX_LINES]


def supplier_key(doc):
    if not doc.supplier:
        return None
    tax_id = (frappe.get_cached_value("Supplier", doc.supplier, "tax_id") or "").replace(" ", "")
    return tax_id or "supplier:" + doc.supplier


def line_of(doc, row):
    item = {}
    if row.item_code and not (row.item_group and row.uom):
        item = frappe.get_cached_value("Item", row.item_code, ["item_group", "stock_uom"], as_dict=True) or {}
    # Current qty x rate in company currency: before_validate runs before ERPNext recomputes totals.
    amount = (row.qty or 0) * (row.rate or 0) * (doc.get("conversion_rate") or 1)
    return {
        "supplier_key": supplier_key(doc),
        "company": doc.company,
        "item_code": row.item_code,
        "item_group": row.item_group or item.get("item_group"),
        "uom": row.uom or item.get("stock_uom"),
        "amount": amount,
    }


def fields_by_target(cfg, doc, row):
    line = line_of(doc, row)
    out = {}
    for t in targets(cfg):
        f = logic.build_fields(cfg, line, t)
        if f:
            out[t] = f
    return out


def item_id(doc, row, target):
    return "erpnext:%s:%s:%s" % (doc.name, row.name, target)


def learn_key(payload):
    """Same invoice, line, target and taught content -> same key, so a retry is recognisable."""
    digest = hashlib.sha256(json.dumps(payload, sort_keys=True).encode("utf-8")).hexdigest()[:16]
    return "%s:learn:%s" % (payload["item_id"], digest)


def record_date(doc):
    return int(getdate(doc.posting_date or now_datetime()).strftime("%Y%m%d"))


def company_defaults(company):
    """The company-wide defaults ERPNext puts into a line when nothing more specific is set.
    Becda treats them as placeholders: it may replace them, and does not learn them when left alone."""
    v = frappe.get_cached_value("Company", company, ["default_expense_account", "cost_center"], as_dict=True) or {}
    return {"expense_account": v.get("default_expense_account"), "cost_center": v.get("cost_center")}


def resolves(target, code, company):
    doctype = "Account" if target == "expense_account" else "Cost Center"
    return bool(code) and bool(frappe.db.exists(doctype, {"name": code, "company": company,
                                                           "is_group": 0, "disabled": 0}))


# ---------------------------------------------------------------- suggestions on save
def before_validate(doc, method=None):
    if doc.docstatus != 0 or doc.get("is_return"):
        return
    if frappe.flags.in_import or frappe.flags.in_install or frappe.flags.in_migrate or frappe.flags.in_patch:
        return
    try:
        doc.flags.becda_result = suggest(doc, force=bool(doc.flags.becda_force))
    except Exception:  # noqa: BLE001 - a suggestion problem never stops saving
        logger.warning("Becda suggestion failed", exc_info=True)


def suggest(doc, force=False):
    """Asks Becda for the lines whose fields changed (all lines when force). Returns counts."""
    result = {"auto": 0, "hint": 0, "none": 0, "asked": 0}
    cfg = get_cfg()
    if not cfg["configured"]:
        result["skipped"] = "not_configured"
        return result
    todo, records = [], []
    for row in eligible_rows(doc):
        fbt = fields_by_target(cfg, doc, row)
        if not fbt:
            continue
        key = logic.fields_key(fbt)
        if not force and row.get("becda_key") == key:
            continue
        for t, f in fbt.items():
            todo.append((row, t, key))
            records.append({"fields": f, "item_id": item_id(doc, row, t)})
    if not records:
        return result
    try:
        r = client.call(cfg, "POST", "predict-batch", {"records": records}, interactive=True)
    except client.BecdaError as e:
        logger.info("Becda suggestion skipped: %s", e.code)
        frappe.msgprint(_("Becda could not be reached ({0}). The invoice is saved without suggestions.").format(
            e.code), alert=True, indicator="orange")
        result["error"] = e.code
        return result

    answers = r.get("results") or []
    placeholders = company_defaults(doc.company)
    reasons, failed = {}, set()
    for i, (row, t, _key) in enumerate(todo):
        res = answers[i] if i < len(answers) and isinstance(answers[i], dict) else {"error": {}}
        if "error" in res:
            failed.add(row.name)
        state_f, code_f, conf_f = FIELDS[t]
        prev_state, prev_code = row.get(state_f), row.get(code_f)
        state, code, conf, reason, fill = logic.decide(res, resolves(t, res.get("code"), doc.company))
        row.set(state_f, state)
        row.set(code_f, code)
        row.set(conf_f, round(conf * 100, 1))
        # Fill only a field that is empty, holds the company-wide default (a placeholder), or still holds
        # Becda's own earlier auto-fill. A value a person typed or accepted, or an Item's own default
        # account, stays; Becda's answer is then only shown as a suggestion.
        current = row.get(t)
        ours = (not current or current == placeholders[t]
                or (prev_state == logic.AUTO and prev_code and current == prev_code))
        if fill and ours:
            row.set(t, code)
        elif state == logic.AUTO:
            row.set(state_f, logic.HINT)
            state = logic.HINT
        if reason:
            reasons.setdefault(row.name, []).append("%s: %s" % (LABEL[t], reason))
        result[{logic.AUTO: "auto", logic.HINT: "hint"}.get(state, "none")] += 1
        result["asked"] += 1
    for row, _t, key in todo:
        row.becda_reason = ("\n".join(reasons.get(row.name, [])))[:1000] or None
        row.becda_key = None if row.name in failed else key
    return result


# ---------------------------------------------------------------- learning on submit
def _enqueue(method, invoice):
    frappe.enqueue(method, queue="short", invoice=invoice, enqueue_after_commit=True,
                   now=bool(frappe.flags.in_test))


def on_submit(doc, method=None):
    if doc.get("is_return"):
        return
    try:
        if get_cfg()["configured"]:
            _enqueue("becda_erpnext.events.learn_invoice", doc.name)
    except Exception:  # noqa: BLE001 - never block submit
        logger.warning("Becda learn queueing failed", exc_info=True)


def on_cancel(doc, method=None):
    try:
        if any(r.get("becda_taught") for r in doc.get("items") or []):
            _enqueue("becda_erpnext.events.rollback_invoice", doc.name)
    except Exception:  # noqa: BLE001 - never block cancel
        logger.warning("Becda rollback queueing failed", exc_info=True)


def _load(row):
    try:
        return json.loads(row.get("becda_taught") or "null")
    except ValueError:
        return None


def _store(row, state):
    raw = json.dumps(state)
    frappe.db.set_value("Purchase Invoice Item", row.name, "becda_taught", raw, update_modified=False)
    row.becda_taught = raw


def _note_error(e):
    stamp = now_datetime().strftime("%Y-%m-%d %H:%M")
    frappe.db.set_single_value("Becda Settings", "connection_status", "%s  %s: %s" % (stamp, e.code, e))


def learn_invoice(invoice):
    """Teaches the decisions of a submitted invoice. Safe to run again: sent records are not sent twice."""
    doc = frappe.get_doc("Purchase Invoice", invoice)
    if doc.docstatus != 1 or doc.get("is_return"):
        return
    cfg = get_cfg()
    if not cfg["configured"]:
        return
    rows = {r.name for r in eligible_rows(doc)}
    placeholders = company_defaults(doc.company)
    for row in doc.items:
        state = _load(row) or {"sent": [], "complete": False}
        if state.get("complete"):
            continue
        done = {s["target"] for s in state["sent"]}
        fbt = fields_by_target(cfg, doc, row) if row.name in rows else {}
        for t, f in fbt.items():
            if t in done:
                continue
            state_f, code_f, _c = FIELDS[t]
            final = row.get(t)
            if not logic.should_teach(row.get(state_f), row.get(code_f), final, placeholders[t]):
                continue
            payload = {"fields": f, "code": final, "date": record_date(doc), "item_id": item_id(doc, row, t)}
            try:
                client.call(cfg, "POST", "learn", payload, timeout=15,
                            headers={"Idempotency-Key": learn_key(payload)})
            except client.BecdaError as e:
                if e.transient:
                    _store(row, state)
                    logger.info("Becda learn postponed: %s", e.code)
                    return  # the hourly job tries again
                _note_error(e)
                logger.warning("Becda learn rejected: %s", e.code)
                continue
            state["sent"].append({"target": t, "payload": payload, "rb": 0})
        state["complete"] = True
        _store(row, state)


def rollback_invoice(invoice):
    """Undoes what a cancelled invoice taught. Rollback is asynchronous on Becda's side (202 + job)."""
    doc = frappe.get_doc("Purchase Invoice", invoice)
    if doc.docstatus != 2:
        return
    cfg = get_cfg()
    if not cfg["configured"]:
        return
    for row in doc.items:
        state = _load(row)
        if not state:
            continue
        changed = False
        for s in state.get("sent", []):
            if s.get("rb"):
                continue
            key = "%s:rollback" % s["payload"]["item_id"]
            try:
                r = client.call(cfg, "POST", "rollback", s["payload"], timeout=15, headers={"Idempotency-Key": key})
            except client.BecdaError as e:
                if e.transient:
                    if changed:
                        _store(row, state)
                    return
                _note_error(e)
                s["rb"] = -1  # rejected; not retried
            else:
                s["rb"] = 1
                s["job"] = r.get("job_id")
            changed = True
        if changed:
            _store(row, state)


def retry_pending():
    """Hourly: teach submitted invoices of the last 7 days that are not complete, undo cancelled ones."""
    if not get_cfg()["configured"]:
        return
    since = add_days(now_datetime(), -7)
    learn = frappe.db.sql(
        """select distinct pi.name from `tabPurchase Invoice` pi
           join `tabPurchase Invoice Item` it on it.parent = pi.name and it.parenttype = 'Purchase Invoice'
           where pi.docstatus = 1 and pi.is_return = 0 and pi.modified >= %s
             and (it.becda_taught is null or it.becda_taught not like %s)
           limit 200""", (since, '%"complete": true%'), pluck=True)
    undo = frappe.db.sql(
        """select distinct pi.name from `tabPurchase Invoice` pi
           join `tabPurchase Invoice Item` it on it.parent = pi.name and it.parenttype = 'Purchase Invoice'
           where pi.docstatus = 2 and pi.modified >= %s and it.becda_taught like %s
           limit 200""", (since, '%"rb": 0%'), pluck=True)
    for name in learn:
        learn_invoice(name)
        _commit()
    for name in undo:
        rollback_invoice(name)
        _commit()


def _commit():
    if not frappe.flags.in_test:
        frappe.db.commit()  # nosemgrep - keep progress per invoice
