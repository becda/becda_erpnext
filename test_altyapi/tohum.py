"""Demo data and end-to-end run against a real (local) Becda API. Test machine only.

bench --site becda.localhost execute test_altyapi.tohum.kur --kwargs "{'url':..., 'tenant':..., 'key':...}"
bench --site becda.localhost execute test_altyapi.tohum.gecmis --kwargs "{'n': 12}"
bench --site becda.localhost execute test_altyapi.tohum.taslak
"""

import frappe
from frappe.utils import add_days, today

COMPANY = "Demo Trading Ltd"
ABBR = "DTL"
ACCOUNTS = ["Software Subscriptions", "Travel Expenses", "Office Supplies", "Cleaning Services"]
COST_CENTERS = ["IT", "Sales", "Operations"]
SUPPLIERS = [("Cloudly Hosting", "TR1111111111"), ("SkyAir Travel", "TR2222222222"),
             ("Paper & Co", "TR3333333333"), ("Sparkle Cleaning", "TR4444444444")]
ITEMS = [("SRV-HOSTING", "Cloud hosting"), ("SRV-FLIGHT", "Flight ticket"), ("SRV-STATIONERY", "Stationery pack"),
         ("SRV-CLEANING", "Office cleaning")]
# supplier, item, account, cost center
PATTERNS = [(0, 0, 0, 0), (1, 1, 1, 1), (2, 2, 2, 2), (3, 3, 3, 2)]


def _acc(i):
    return "%s - %s" % (ACCOUNTS[i], ABBR)


def _cc(i):
    return "%s - %s" % (COST_CENTERS[i], ABBR)


def kur(url, tenant, key):
    if not frappe.db.exists("Company", COMPANY):
        frappe.get_doc({"doctype": "Company", "company_name": COMPANY, "abbr": ABBR, "default_currency": "USD",
                        "country": "United States", "chart_of_accounts": "Standard"}).insert()
    frappe.db.set_default("company", COMPANY)
    frappe.defaults.set_user_default("company", COMPANY, "Administrator")
    parent = frappe.db.get_value("Account", {"company": COMPANY, "account_name": "Indirect Expenses", "is_group": 1})
    for a in ACCOUNTS:
        if not frappe.db.exists("Account", "%s - %s" % (a, ABBR)):
            frappe.get_doc({"doctype": "Account", "account_name": a, "parent_account": parent,
                            "company": COMPANY}).insert()
    root = frappe.db.get_value("Cost Center", {"company": COMPANY, "is_group": 1})
    for c in COST_CENTERS:
        if not frappe.db.exists("Cost Center", "%s - %s" % (c, ABBR)):
            frappe.get_doc({"doctype": "Cost Center", "cost_center_name": c, "parent_cost_center": root,
                            "company": COMPANY}).insert()
    group = frappe.db.get_value("Supplier Group", {"is_group": 0})
    for name, tax in SUPPLIERS:
        if not frappe.db.exists("Supplier", name):
            frappe.get_doc({"doctype": "Supplier", "supplier_name": name, "supplier_group": group,
                            "tax_id": tax}).insert()
    for code, name in ITEMS:
        if not frappe.db.exists("Item", code):
            frappe.get_doc({"doctype": "Item", "item_code": code, "item_name": name, "item_group": "Services",
                            "stock_uom": "Nos", "is_stock_item": 0}).insert()
    s = frappe.get_single("Becda Settings")
    s.update({"enabled": 1, "base_url": url, "tenant_id": tenant, "api_key": key, "timeout": 10})
    s.save()
    frappe.db.commit()
    return "ok"


def _invoice(p, days_ago=0, filled=True, qty=1, rate=None):
    s, i, a, c = PATTERNS[p]
    row = {"item_code": ITEMS[i][0], "qty": qty, "rate": rate or (100 + 40 * p)}
    if filled:
        row.update({"expense_account": _acc(a), "cost_center": _cc(c)})
    return frappe.get_doc({"doctype": "Purchase Invoice", "supplier": SUPPLIERS[s][0], "company": COMPANY,
                           "posting_date": add_days(today(), -days_ago), "set_posting_time": 1,
                           "bill_no": "B-%s-%s" % (p, frappe.generate_hash(length=5)), "items": [row]})


def gecmis(n=12):
    """Approved history: n invoices per pattern, chosen and submitted by a person (taught by the worker)."""
    out = []
    for k in range(int(n)):
        for p in range(len(PATTERNS)):
            d = _invoice(p, days_ago=60 - k)
            d.insert()
            d.submit()
            out.append(d.name)
        frappe.db.commit()
    return out


def taslak():
    """New drafts without accounts: shows what Becda suggests now."""
    out = {}
    for p in range(len(PATTERNS)):
        d = _invoice(p, filled=False)
        d.insert()
        frappe.db.commit()
        r = d.items[0]
        out[d.name] = {"pattern": p, "expense_account": r.expense_account, "cost_center": r.cost_center,
                       "account": [r.becda_account_state, r.becda_account, r.becda_account_confidence],
                       "cost_center_s": [r.becda_cost_center_state, r.becda_cost_center,
                                         r.becda_cost_center_confidence],
                       "reason": r.becda_reason}
    return out


def durum(invoice):
    d = frappe.get_doc("Purchase Invoice", invoice)
    return {"docstatus": d.docstatus, "rows": [{"taught": r.becda_taught, "account": r.expense_account,
                                                 "state": r.becda_account_state} for r in d.items]}


def ozet():
    """How many submitted demo lines are fully taught, and what was sent."""
    rows = frappe.db.sql("""select it.becda_taught from `tabPurchase Invoice Item` it
        join `tabPurchase Invoice` pi on pi.name = it.parent
        where pi.company = %s and pi.docstatus = 1""", COMPANY, pluck=True)
    import json as _j
    tam = [r for r in rows if r and _j.loads(r).get("complete")]
    gonderilen = sum(len(_j.loads(r)["sent"]) for r in tam)
    ornek = _j.loads(tam[0])["sent"][0]["payload"] if tam else None
    return {"submitted_lines": len(rows), "complete": len(tam), "records_taught": gonderilen, "example": ornek}


def belirsiz():
    """Known supplier, item never bought from it, larger amount: Becda should be unsure."""
    d = frappe.get_doc({"doctype": "Purchase Invoice", "supplier": SUPPLIERS[0][0], "company": COMPANY,
                        "posting_date": today(), "set_posting_time": 1, "bill_no": "B-new",
                        "items": [{"item_code": ITEMS[2][0], "qty": 30, "rate": 95},
                                  {"item_code": ITEMS[0][0], "qty": 1, "rate": 140}]})
    d.insert()
    frappe.db.commit()
    return {d.name: [[r.item_code, r.expense_account, r.becda_account_state, r.becda_account,
                      r.becda_account_confidence, r.becda_cost_center_state, r.becda_cost_center,
                      r.becda_reason] for r in d.items]}


def iptal(invoice):
    d = frappe.get_doc("Purchase Invoice", invoice)
    d.cancel()
    frappe.db.commit()
    return invoice


def yeni_tedarikci():
    """New supplier, known item: Becda has only part of the pattern."""
    if not frappe.db.exists("Supplier", "Nimbus Cloud"):
        frappe.get_doc({"doctype": "Supplier", "supplier_name": "Nimbus Cloud", "tax_id": "TR5555555555",
                        "supplier_group": frappe.db.get_value("Supplier Group", {"is_group": 0})}).insert()
    d = frappe.get_doc({"doctype": "Purchase Invoice", "supplier": "Nimbus Cloud", "company": COMPANY,
                        "posting_date": today(), "set_posting_time": 1, "bill_no": "N-1",
                        "items": [{"item_code": ITEMS[0][0], "qty": 1, "rate": 2400},
                                  {"item_code": ITEMS[3][0], "qty": 4, "rate": 60}]})
    d.insert()
    frappe.db.commit()
    return {d.name: [[r.item_code, r.expense_account, r.becda_account_state, r.becda_account,
                      r.becda_account_confidence, r.becda_cost_center_state, r.becda_reason] for r in d.items]}


def az_gorulen(ogret=1):
    """A new supplier and item, approved `ogret` times, then a new draft."""
    if not frappe.db.exists("Supplier", "Lumen Legal"):
        frappe.get_doc({"doctype": "Supplier", "supplier_name": "Lumen Legal", "tax_id": "TR6666666666",
                        "supplier_group": frappe.db.get_value("Supplier Group", {"is_group": 0})}).insert()
    if not frappe.db.exists("Item", "SRV-LEGAL"):
        frappe.get_doc({"doctype": "Item", "item_code": "SRV-LEGAL", "item_name": "Legal advice",
                        "item_group": "Services", "stock_uom": "Hour", "is_stock_item": 0}).insert()

    def inv(filled):
        row = {"item_code": "SRV-LEGAL", "qty": 3, "rate": 250, "uom": "Hour"}
        if filled:
            row.update({"expense_account": _acc(2), "cost_center": _cc(1)})
        return frappe.get_doc({"doctype": "Purchase Invoice", "supplier": "Lumen Legal", "company": COMPANY,
                               "posting_date": today(), "set_posting_time": 1,
                               "bill_no": "L-%s" % frappe.generate_hash(length=4), "items": [row]})
    for _ in range(int(ogret)):
        d = inv(True)
        d.insert()
        d.submit()
    frappe.db.commit()
    import time
    time.sleep(5)  # the worker teaches
    d = inv(False)
    d.insert()
    frappe.db.commit()
    r = d.items[0]
    return {d.name: [r.expense_account, r.becda_account_state, r.becda_account, r.becda_account_confidence,
                     r.becda_cost_center_state, r.becda_cost_center, r.becda_reason]}


def celiski():
    """Same supplier and item approved once with another account and cost center: a real conflict."""
    row = {"item_code": "SRV-LEGAL", "qty": 3, "rate": 250, "uom": "Hour",
           "expense_account": _acc(3), "cost_center": _cc(2)}
    d = frappe.get_doc({"doctype": "Purchase Invoice", "supplier": "Lumen Legal", "company": COMPANY,
                        "posting_date": today(), "set_posting_time": 1, "bill_no": "L-c", "items": [row]})
    d.insert()
    d.items[0].expense_account, d.items[0].cost_center = _acc(3), _cc(2)  # the person overrides
    d.save()
    d.submit()
    frappe.db.commit()
    import time
    time.sleep(5)
    n = frappe.get_doc({"doctype": "Purchase Invoice", "supplier": "Lumen Legal", "company": COMPANY,
                        "posting_date": today(), "set_posting_time": 1, "bill_no": "L-d",
                        "items": [{"item_code": "SRV-LEGAL", "qty": 3, "rate": 250, "uom": "Hour"}]})
    n.insert()
    frappe.db.commit()
    r = n.items[0]
    return {n.name: [r.expense_account, r.becda_account_state, r.becda_account, r.becda_account_confidence,
                     r.becda_cost_center_state, r.becda_cost_center, r.becda_cost_center_confidence,
                     r.becda_reason], "taught": frappe.db.get_value("Purchase Invoice Item", d.items[0].name,
                                                                    "becda_taught")[:200]}
