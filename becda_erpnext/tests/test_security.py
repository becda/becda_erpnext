"""Where the API key may go: https only (localhost excepted), no redirects, settings writable by System Manager,
a new address needs the key again.

bench --site <site> run-tests --app becda_erpnext --module becda_erpnext.tests.test_security
"""

import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import frappe
from frappe.tests.utils import FrappeTestCase

from becda_erpnext import client


def _server(handler):
    s = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    s.daemon_threads = True
    threading.Thread(target=s.serve_forever, daemon=True).start()
    return s


class TestAddress(FrappeTestCase):
    def test_https_required_outside_localhost(self):
        self.assertIsNone(client.url_problem("https://api.becda.com"))
        self.assertIsNone(client.url_problem("http://localhost:8000"))
        self.assertIsNone(client.url_problem("http://127.0.0.1:9"))
        self.assertIsNone(client.url_problem("http://becda.localhost"))
        self.assertTrue(client.url_problem("http://api.becda.com"))
        self.assertTrue(client.url_problem("http://localhost.evil.example"))
        self.assertTrue(client.url_problem("file:///etc/passwd"))
        self.assertTrue(client.url_problem("ftp://api.becda.com"))
        self.assertTrue(client.url_problem("https://"))

    def test_http_call_to_remote_host_is_refused(self):
        cfg = {"configured": True, "base_url": "http://api.becda.com", "tenant": "t", "api_key": "k"}
        with self.assertRaises(client.BecdaError) as e:
            client.call(cfg, "GET", "whoami")
        self.assertEqual(e.exception.code, "bad_url")


class TestNoRedirect(FrappeTestCase):
    def test_redirect_is_not_followed(self):
        seen = []

        class Target(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                seen.append(dict(self.headers))
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b"{}")

        target = _server(Target)
        where = "http://127.0.0.1:%s/elsewhere" % target.server_port

        class Redirect(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                self.send_response(302)
                self.send_header("Location", where)
                self.send_header("Content-Length", "0")
                self.end_headers()

        origin = _server(Redirect)
        try:
            cfg = {"configured": True, "base_url": "http://127.0.0.1:%s" % origin.server_port, "tenant": "t",
                   "api_key": "secret-key", "timeout": 2}
            with self.assertRaises(client.BecdaError) as e:
                client.call(cfg, "GET", "whoami")
            self.assertEqual(e.exception.status, 302)
            self.assertFalse(e.exception.transient)
            self.assertEqual(seen, [])  # the key never reached the other address
        finally:
            client.reset_circuit()
            for s in (origin, target):
                s.shutdown()
                s.server_close()


class TestSettings(FrappeTestCase):
    def setUp(self):
        s = frappe.get_single("Becda Settings")
        s.update({"base_url": "http://127.0.0.1:9", "api_key": "first-key", "tenant_id": "t-sec"})
        s.save(ignore_permissions=True)

    def test_new_address_needs_the_key_again(self):
        s = frappe.get_single("Becda Settings")  # api_key holds asterisks, as in the form
        s.base_url = "https://other.example.com"
        self.assertRaises(frappe.ValidationError, s.save, ignore_permissions=True)
        s = frappe.get_single("Becda Settings")
        s.update({"base_url": "https://other.example.com", "api_key": "second-key"})
        s.save(ignore_permissions=True)
        self.assertEqual(frappe.get_single("Becda Settings").get_password("api_key"), "second-key")

    def test_same_address_keeps_the_key(self):
        s = frappe.get_single("Becda Settings")
        s.timeout = 7
        s.save(ignore_permissions=True)
        self.assertEqual(frappe.get_single("Becda Settings").get_password("api_key"), "first-key")

    def test_only_system_manager_writes(self):
        perms = {p.role: p for p in frappe.get_meta("Becda Settings").permissions}
        self.assertTrue(perms["System Manager"].write)
        self.assertFalse(perms["Accounts Manager"].write)
        self.assertFalse(perms["Accounts Manager"].create)
        self.assertTrue(perms["Accounts Manager"].read)

    def test_http_address_is_rejected_on_save(self):
        s = frappe.get_single("Becda Settings")
        s.update({"base_url": "http://api.becda.com", "api_key": "k"})
        self.assertRaises(frappe.ValidationError, s.save, ignore_permissions=True)
