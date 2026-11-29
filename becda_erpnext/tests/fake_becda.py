"""Small in-process stand-in for the Becda v2 API, for tests only.

It remembers what was taught: a pattern taught once is a suggestion (ask_human), taught twice or
more is confident (auto_approved). Rollback removes one teaching. Every request is recorded.
mode: "ok" | "down" (HTTP 503) | "slow" (sleeps past the client timeout).
"""

import json
import threading
import time
from collections import Counter, defaultdict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


def _key(fields):
    return json.dumps(fields, sort_keys=True)


class FakeBecda:
    def __init__(self, mode="ok"):
        self.mode = mode
        self.requests = []
        self.memory = defaultdict(Counter)  # fields -> Counter(code)
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _send(self, status, body):
                raw = json.dumps(body).encode()
                try:
                    self.send_response(status)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(raw)))
                    self.end_headers()
                    self.wfile.write(raw)
                except OSError:
                    pass

            def _handle(self):
                n = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(n) or b"{}") if n else {}
                fake.requests.append({"method": self.command, "path": self.path, "body": body,
                                      "headers": dict(self.headers)})
                if fake.mode == "slow":
                    time.sleep(8)
                if fake.mode == "down":
                    return self._send(503, {"error": {"code": "internal_error", "message": "down"}})
                p = self.path
                if p.endswith("/whoami"):
                    return self._send(200, {"tenant_id": "t-test", "read_only": False})
                if p.endswith("/predict-batch"):
                    return self._send(200, {"processed": len(body["records"]), "succeeded": len(body["records"]),
                                            "results": [fake.predict(r["fields"]) for r in body["records"]]})
                if p.endswith("/predict"):
                    return self._send(200, fake.predict(body["fields"]))
                if p.endswith("/learn"):
                    fake.memory[_key(body["fields"])][body["code"]] += 1
                    return self._send(200, {"status": "learned", "observations": 1})
                if p.endswith("/rollback"):
                    c = fake.memory[_key(body["fields"])]
                    if c[body["code"]] > 0:
                        c[body["code"]] -= 1
                    return self._send(202, {"job_id": "job-%d" % len(fake.requests), "status": "accepted"})
                return self._send(404, {"error": {"code": "not_found", "message": p}})

            do_GET = do_POST = _handle

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        self.url = "http://127.0.0.1:%s" % self.server.server_port
        self._thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self._thread.start()

    def predict(self, fields):
        c = +self.memory.get(_key(fields), Counter())
        if not c:
            return {"code": None, "confidence": 0.0, "auto_approved": False, "route": "no_suggestion",
                    "reason": "No similar approved record yet."}
        code, n = c.most_common(1)[0]
        if n >= 2:
            return {"code": code, "confidence": 0.97, "auto_approved": True, "route": "confident",
                    "reason": "Same supplier and item were approved %d times." % n}
        return {"code": code, "confidence": 0.6, "auto_approved": False, "route": "ask_human",
                "reason": "Seen once; please check."}

    def paths(self, suffix):
        return [r for r in self.requests if r["path"].endswith(suffix)]

    def close(self):
        self.server.shutdown()
        self.server.server_close()
        self._thread.join(timeout=3)
