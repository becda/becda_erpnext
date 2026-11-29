"""Pure logic tests. Run without a site: python -m unittest becda_erpnext.tests.test_logic"""

import unittest

from becda_erpnext import logic

CFG = {"salt": "s1", "send_supplier": True, "send_item_code": True, "send_item_group": True,
       "send_uom": True, "send_amount": True}
LINE = {"supplier_key": "TR1234567890", "company": "Demo Ltd", "item_code": "SRV-CLOUD",
        "item_group": "Services", "uom": "Nos", "amount": 1250.0}


class TestFields(unittest.TestCase):
    def test_identifiers_are_hashed(self):
        f = logic.build_fields(CFG, LINE, "expense_account")
        flat = repr(f)
        for secret in ("TR1234567890", "Demo Ltd", "SRV-CLOUD"):
            self.assertNotIn(secret, flat)
        self.assertEqual(f["supplier"], logic.hash_value("s1", "TR1234567890"))
        self.assertEqual(f["item_group"], "Services")
        self.assertEqual(f["amount_band"], "1k-10k")
        self.assertEqual(f["target"], "expense_account")

    def test_salt_changes_hash(self):
        self.assertNotEqual(logic.hash_value("a", "x"), logic.hash_value("b", "x"))
        self.assertEqual(logic.hash_value("a", " x "), logic.hash_value("a", "x"))

    def test_switches(self):
        cfg = dict(CFG, send_item_code=False, send_amount=False, send_uom=False)
        f = logic.build_fields(cfg, LINE, "cost_center")
        self.assertEqual(set(f), {"supplier", "item_group", "company", "target"})

    def test_nothing_to_send(self):
        cfg = {k: False for k in CFG}
        self.assertEqual(logic.build_fields(cfg, LINE, "expense_account"), {})

    def test_targets_differ(self):
        a = logic.build_fields(CFG, LINE, "expense_account")
        b = logic.build_fields(CFG, LINE, "cost_center")
        self.assertNotEqual(a, b)

    def test_amount_band(self):
        self.assertEqual(logic.amount_band(0), "0-10")
        self.assertEqual(logic.amount_band(-50), "10-100")
        self.assertEqual(logic.amount_band(5_000_000), "1m+")
        self.assertIsNone(logic.amount_band("x"))

    def test_key_stable(self):
        a = {"expense_account": {"x": 1, "y": 2}}
        b = {"expense_account": {"y": 2, "x": 1}}
        self.assertEqual(logic.fields_key(a), logic.fields_key(b))


class TestDecide(unittest.TestCase):
    def test_auto_fills(self):
        s = logic.decide({"code": "A", "confidence": 0.97, "auto_approved": True}, True)
        self.assertEqual(s, (logic.AUTO, "A", 0.97, "", True))

    def test_hint_does_not_fill(self):
        state, code, _c, _r, fill = logic.decide({"code": "A", "confidence": 0.6, "auto_approved": False}, True)
        self.assertEqual((state, code, fill), (logic.HINT, "A", False))

    def test_unknown_code_is_not_used(self):
        state, code, _c, reason, fill = logic.decide({"code": "Z", "auto_approved": True}, False)
        self.assertEqual((state, code, fill), (logic.NONE, None, False))
        self.assertIn("Z", reason)

    def test_no_code_and_error(self):
        self.assertEqual(logic.decide({"code": None}, False)[0], logic.NONE)
        self.assertEqual(logic.decide({"index": 0, "error": {"code": "x"}}, False)[0], logic.NONE)

    def test_should_teach(self):
        self.assertFalse(logic.should_teach(logic.AUTO, "A", "A"))  # Becda's own unchanged answer
        self.assertTrue(logic.should_teach(logic.AUTO, "A", "B"))  # person changed it
        self.assertTrue(logic.should_teach(logic.HINT, "A", "A"))  # person accepted a suggestion
        self.assertTrue(logic.should_teach(None, None, "A"))
        self.assertFalse(logic.should_teach(None, None, None))

    def test_company_default_is_not_taught(self):
        D = "Main - X"
        self.assertFalse(logic.should_teach(None, None, D, D))  # default left alone
        self.assertFalse(logic.should_teach(logic.HINT, "A", D, D))  # suggestion not taken, default kept
        self.assertTrue(logic.should_teach(logic.HINT, D, D, D))  # Becda suggested the default, kept
        self.assertTrue(logic.should_teach(logic.HINT, "A", "A", D))  # suggestion accepted
        self.assertTrue(logic.should_teach(None, None, "B", D))  # person chose another value


if __name__ == "__main__":
    unittest.main()
