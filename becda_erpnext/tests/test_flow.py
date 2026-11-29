"""Purchase Invoice flow against an in-process fake Becda: suggest on draft, learn on submit, undo on cancel.

bench --site <site> run-tests --app becda_erpnext
"""

import json

import frappe
from frappe.tests.utils import FrappeTestCase
from frappe.utils import today

from becda_erpnext import client, events, logic
from becda_erpnext.tests.fake_becda import FakeBecda

TAX_ID = "TR9876543210"
SUPPLIER = "Becda Test Supplier Ltd"
SERVICE = "BECDA-SRV-CLOUD"
STOCK = "BECDA-STOCK-PAPER"
OWN = "BECDA-SRV-LEGAL"  # has its own default expense account on the Item card


def _company():
    return frappe.defaults.get_global_default("company") or frappe.get_all("Company", pluck="name")[0]


def _ensure(doctype, name, values):
    if not frappe.db.exists(doctype, name):
        frappe.get_doc(dict(doctype=doctype, **values)).insert(ignore_permissions=True)
    return name


class TestBecdaFlow(FrappeTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = _company()
        abbr = frappe.get_cached_value("Company", cls.company, "abbr")
        parent = frappe.db.get_value("Account", {"company": cls.company, "root_type": "Expense", "is_group": 1,
                                                 "account_name": "Indirect Expenses"}) or \
            frappe.db.get_value("Account", {"company": cls.company, "root_type": "Expense", "is_group": 1})
        cls.software = _ensure("Account", "Becda Software - %s" % abbr, {
            "account_name": "Becda Software", "parent_account": parent, "company": cls.company})
        cls.travel = _ensure("Account", "Becda Travel - %s" % abbr, {
            "account_name": "Becda Travel", "parent_account": parent, "company": cls.company})
        main_cc = frappe.get_cached_value("Company", cls.company, "cost_center")
        cls.main_cc = main_cc
        root_cc = frappe.db.get_value("Cost Center", main_cc, "parent_cost_center")
        cls.ops_cc = _ensure("Cost Center", "Becda Ops - %s" % abbr, {
            "cost_center_name": "Becda Ops", "parent_cost_center": root_cc, "company": cls.company})
        group = frappe.db.get_value("Supplier Group", {"is_group": 0}) or "All Supplier Groups"
        if not frappe.db.exists("Supplier", {"supplier_name": SUPPLIER}):
            frappe.get_doc({"doctype": "Supplier", "supplier_name": SUPPLIER, "supplier_group": group,
                            "tax_id": TAX_ID}).insert(ignore_permissions=True)
        cls.supplier = frappe.db.get_value("Supplier", {"supplier_name": SUPPLIER})
        ig = "Services" if frappe.db.exists("Item Group", "Services") else "All Item Groups"
        uom = "Nos" if frappe.db.exists("UOM", "Nos") else frappe.get_all("UOM", pluck="name", limit=1)[0]
        _ensure("Item", SERVICE, {"item_code": SERVICE, "item_name": "Cloud subscription", "item_group": ig,
                                  "stock_uom": uom, "is_stock_item": 0})
        _ensure("Item", STOCK, {"item_code": STOCK, "item_name": "Printer paper", "item_group": ig,
                                "stock_uom": uom, "is_stock_item": 1})
        cls.fake = FakeBecda()

    @classmethod
    def tearDownClass(cls):
        cls.fake.close()
        super().tearDownClass()

    def setUp(self):
        self.fake.mode = "ok"
        self.fake.requests.clear()
        self.fake.memory.clear()
        client.reset_circuit()
        self.configure()

    def configure(self, **kw):
        s = frappe.get_single("Becda Settings")
        s.update(dict(enabled=1, base_url=self.fake.url, tenant_id="t-test", api_key="test-key", timeout=2,
                      suggest_cost_center=1, send_supplier=1, send_item_code=1, send_item_group=1,
                      send_uom=1, send_amount=1))
        s.update(kw)
        s.save(ignore_permissions=True)

    def invoice(self, account=None, cost_center=None, item=SERVICE, save=True):
        row = {"item_code": item, "qty": 1, "rate": 120}
        if account:
            row["expense_account"] = account
        if cost_center:
            row["cost_center"] = cost_center
        doc = frappe.get_doc({"doctype": "Purchase Invoice", "supplier": self.supplier, "company": self.company,
                              "posting_date": today(), "set_posting_time": 1, "items": [row]})
        if save:
            doc.insert(ignore_permissions=True)
        return doc

    # ------------------------------------------------------------------ the main cycle
    def test_suggest_learn_rollback_cycle(self):
        # 1) No history: nothing suggested, the accountant chooses.
        inv1 = self.invoice(account=self.software, cost_center=self.ops_cc)
        row = inv1.items[0]
        self.assertEqual(row.becda_account_state, logic.NONE)
        self.assertEqual(row.expense_account, self.software)
        self.assertEqual(len(self.fake.paths("/predict-batch")), 1)
        self.assertEqual(len(self.fake.paths("/predict-batch")[0]["body"]["records"]), 2)

        inv1.submit()
        learned = self.fake.paths("/learn")
        self.assertEqual({r["body"]["code"] for r in learned}, {self.software, self.ops_cc})
        self.assertEqual({r["body"]["fields"]["target"] for r in learned}, {"expense_account", "cost_center"})
        state = json.loads(frappe.db.get_value("Purchase Invoice Item", row.name, "becda_taught"))
        self.assertTrue(state["complete"])
        self.assertEqual(len(state["sent"]), 2)

        # 2) Seen once: a suggestion only; the field keeps ERPNext's default.
        inv2 = self.invoice()
        row2 = inv2.items[0]
        self.assertEqual(row2.becda_account_state, logic.HINT)
        self.assertEqual(row2.becda_account, self.software)
        self.assertNotEqual(row2.expense_account, self.software)
        self.assertEqual(row2.becda_account_confidence, 60.0)
        self.assertIn("check", row2.becda_reason)
        # The accountant accepts the suggestions, then submits: taught again.
        row2.expense_account, row2.cost_center = self.software, self.ops_cc
        inv2.save()
        self.fake.requests.clear()
        inv2.submit()
        self.assertEqual(len(self.fake.paths("/learn")), 2)

        # 3) Seen twice: Becda is sure and fills the fields.
        inv3 = self.invoice()
        row3 = inv3.items[0]
        self.assertEqual(row3.becda_account_state, logic.AUTO)
        self.assertEqual(row3.expense_account, self.software)
        # The company default cost center is only a placeholder: Becda replaces it.
        self.assertEqual(row3.cost_center, self.ops_cc)
        self.assertEqual(row3.becda_cost_center_state, logic.AUTO)
        # Unchanged automatic answers are not taught back (guide rule).
        self.fake.requests.clear()
        inv3.submit()
        self.assertEqual(self.fake.paths("/learn"), [])

        # 4) Cancel inv2: exactly what it taught is rolled back.
        taught = json.loads(frappe.db.get_value("Purchase Invoice Item", row2.name, "becda_taught"))["sent"]
        self.fake.requests.clear()
        inv2.reload()
        inv2.cancel()
        rb = self.fake.paths("/rollback")
        self.assertEqual(sorted(json.dumps(r["body"], sort_keys=True) for r in rb),
                         sorted(json.dumps(s["payload"], sort_keys=True) for s in taught))
        self.assertTrue(all(r["headers"].get("Idempotency-Key", "").endswith(":rollback") for r in rb))
        after = json.loads(frappe.db.get_value("Purchase Invoice Item", row2.name, "becda_taught"))
        self.assertTrue(all(s["rb"] == 1 for s in after["sent"]))

    def test_changed_auto_value_is_taught(self):
        for _ in range(2):
            self.invoice(account=self.software, cost_center=self.ops_cc).submit()
        inv = self.invoice()
        row = inv.items[0]
        self.assertEqual(row.becda_account_state, logic.AUTO)
        row.expense_account = self.travel  # the accountant overrides Becda
        inv.save()
        self.assertEqual(inv.items[0].expense_account, self.travel)  # not overwritten on save
        self.fake.requests.clear()
        inv.submit()
        codes = [r["body"]["code"] for r in self.fake.paths("/learn")]
        self.assertEqual(codes, [self.travel])

    def test_person_value_is_never_overwritten(self):
        for _ in range(2):
            self.invoice(account=self.software, cost_center=self.ops_cc).submit()
        # The accountant typed another account before Becda was asked: it stays, Becda only suggests.
        inv = self.invoice(account=self.travel)
        row = inv.items[0]
        self.assertEqual(row.expense_account, self.travel)
        self.assertEqual(row.becda_account_state, logic.HINT)
        self.assertEqual(row.becda_account, self.software)
        # "Ask Becda" (force) does not overwrite it either.
        inv.flags.becda_force = True
        inv.save()
        self.assertEqual(inv.items[0].expense_account, self.travel)
        self.assertEqual(inv.items[0].becda_account_state, logic.HINT)
        # Submit teaches the person's value.
        self.fake.requests.clear()
        inv.submit()
        self.assertIn(self.travel, [r["body"]["code"] for r in self.fake.paths("/learn")])

    def test_company_default_is_a_placeholder(self):
        inv = self.invoice()  # no history yet: ERPNext fills the company defaults on validate
        defaults = events.company_defaults(self.company)
        self.assertEqual(inv.items[0].expense_account, defaults["expense_account"])
        self.assertEqual(inv.items[0].cost_center, defaults["cost_center"])
        for _ in range(2):
            self.invoice(account=self.software, cost_center=self.ops_cc).submit()
        inv.reload()
        inv.flags.becda_force = True
        inv.save()
        self.assertEqual(inv.items[0].expense_account, self.software)  # Becda is sure: replaced
        self.assertEqual(inv.items[0].cost_center, self.ops_cc)
        self.assertEqual(inv.items[0].becda_account_state, logic.AUTO)

    def test_untouched_company_default_is_not_taught(self):
        inv = self.invoice()
        self.assertEqual(inv.items[0].expense_account, events.company_defaults(self.company)["expense_account"])
        inv.submit()
        self.assertEqual(self.fake.paths("/learn"), [])
        state = json.loads(frappe.db.get_value("Purchase Invoice Item", inv.items[0].name, "becda_taught"))
        self.assertEqual(state, {"sent": [], "complete": True})

    def test_item_own_default_account_is_kept(self):
        _ensure("Item", OWN, {"item_code": OWN, "item_name": "Legal advice", "is_stock_item": 0,
                              "item_group": frappe.db.get_value("Item", SERVICE, "item_group"),
                              "stock_uom": frappe.db.get_value("Item", SERVICE, "stock_uom"),
                              "item_defaults": [{"company": self.company, "expense_account": self.travel,
                                                 "default_warehouse": frappe.db.get_value(
                                                     "Warehouse", {"company": self.company, "is_group": 0})}]})
        inv = self.invoice(item=OWN)
        self.assertEqual(inv.items[0].expense_account, self.travel)  # from the Item card
        for _ in range(2):
            self.invoice(account=self.software, cost_center=self.ops_cc, item=OWN).submit()
        inv.reload()
        inv.flags.becda_force = True
        inv.save()
        self.assertEqual(inv.items[0].expense_account, self.travel)
        self.assertEqual(inv.items[0].becda_account_state, logic.HINT)
        self.assertEqual(inv.items[0].becda_account, self.software)

    def test_becda_own_fill_is_updated(self):
        for _ in range(2):
            self.invoice(account=self.software, cost_center=self.ops_cc).submit()
        inv = self.invoice()
        self.assertEqual(inv.items[0].becda_account_state, logic.AUTO)
        for _ in range(3):  # Becda now prefers another account for the same line
            self.invoice(account=self.travel, cost_center=self.ops_cc).submit()
        inv.reload()
        inv.flags.becda_force = True
        inv.save()
        self.assertEqual(inv.items[0].expense_account, self.travel)  # still Becda's value: replaced
        self.assertEqual(inv.items[0].becda_account_state, logic.AUTO)

    def test_learn_sends_a_stable_idempotency_key(self):
        inv = self.invoice(account=self.software, cost_center=self.ops_cc)
        inv.submit()
        keys = [r["headers"].get("Idempotency-Key") for r in self.fake.paths("/learn")]
        self.assertEqual(len(keys), 2)
        self.assertEqual(len(set(keys)), 2)
        self.assertTrue(all(k.startswith("erpnext:%s:" % inv.name) and ":learn:" in k for k in keys))
        sent = json.loads(frappe.db.get_value("Purchase Invoice Item", inv.items[0].name, "becda_taught"))["sent"]
        self.assertEqual(sorted(keys), sorted(events.learn_key(s["payload"]) for s in sent))

    def test_ask_again_only_when_line_changes(self):
        inv = self.invoice()
        self.assertEqual(len(self.fake.paths("/predict-batch")), 1)
        inv.save()
        self.assertEqual(len(self.fake.paths("/predict-batch")), 1)  # same fields: no new decision used
        inv.items[0].rate = 50000  # amount band changes
        inv.save()
        self.assertEqual(len(self.fake.paths("/predict-batch")), 2)
        inv.flags.becda_force = True
        inv.save()
        self.assertEqual(len(self.fake.paths("/predict-batch")), 3)

    # ------------------------------------------------------------------ privacy
    def test_no_plain_identifiers_are_sent(self):
        self.invoice(account=self.software, cost_center=self.ops_cc).submit()
        sent = json.dumps([r["body"] for r in self.fake.requests])
        for secret in (TAX_ID, SUPPLIER, self.supplier, SERVICE, "Cloud subscription", self.company):
            self.assertNotIn(secret, sent)
        self.assertTrue(all(r["headers"].get("Authorization") == "Bearer test-key" for r in self.fake.requests))
        self.assertTrue(all(r["headers"].get("X-Becda-Client", "").startswith("erpnext-15/")
                            for r in self.fake.requests))

    def test_field_switches(self):
        self.configure(send_supplier=0, send_item_code=0, send_amount=0, send_uom=0, suggest_cost_center=0)
        self.invoice()
        recs = self.fake.paths("/predict-batch")[0]["body"]["records"]
        self.assertEqual(len(recs), 1)
        self.assertEqual(set(recs[0]["fields"]), {"item_group", "company", "target"})

    # ------------------------------------------------------------------ failures never block
    def test_becda_down_then_retry(self):
        self.fake.mode = "down"
        inv = self.invoice(account=self.software, cost_center=self.ops_cc)
        self.assertFalse(inv.items[0].becda_account_state)
        self.assertFalse(inv.items[0].becda_key)  # asked again next time
        inv.submit()  # learning fails quietly
        self.assertEqual(inv.docstatus, 1)
        pending = json.loads(frappe.db.get_value("Purchase Invoice Item", inv.items[0].name, "becda_taught"))
        self.assertEqual(pending, {"sent": [], "complete": False})
        self.fake.mode = "ok"
        client.reset_circuit()
        self.fake.requests.clear()
        events.retry_pending()
        self.assertEqual({r["body"]["code"] for r in self.fake.paths("/learn")}, {self.software, self.ops_cc})
        self.fake.requests.clear()
        events.retry_pending()  # nothing twice
        self.assertEqual(self.fake.paths("/learn"), [])

    def test_timeout_does_not_block(self):
        self.configure(timeout=1)
        self.fake.mode = "slow"
        inv = self.invoice(account=self.software)
        self.assertEqual(inv.docstatus, 0)
        self.assertEqual(inv.items[0].expense_account, self.software)

    def test_not_configured_sends_nothing(self):
        self.configure(tenant_id="")
        inv = self.invoice(account=self.software)
        inv.submit()
        self.assertEqual(self.fake.requests, [])

    def test_stock_items_are_left_alone(self):
        self.invoice(item=STOCK)
        self.assertEqual(self.fake.paths("/predict-batch"), [])

    def test_unknown_code_is_not_used(self):
        self.fake.memory[json.dumps(
            events.fields_by_target(events.get_cfg(), self.invoice(save=False),
                                    frappe._dict(item_code=SERVICE, qty=1, rate=120))["expense_account"],
            sort_keys=True)]["Not An Account"] += 3
        inv = self.invoice()
        self.assertEqual(inv.items[0].becda_account_state, logic.NONE)
        self.assertIn("Not An Account", inv.items[0].becda_reason)
