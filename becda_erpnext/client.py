"""Becda HTTP client. Standard library only. Every call has a timeout; errors never block an invoice."""

import json
import logging
import time
import urllib.error
import urllib.parse
import urllib.request

from becda_erpnext import __version__

logger = logging.getLogger(__name__)

CLIENT_HEADER = "erpnext-15/%s" % __version__
DEFAULT_URL = "https://api.becda.com"

# After a network error, interactive calls skip Becda for a short time (per process).
_OPEN_UNTIL = {"t": 0.0}
CIRCUIT_SECONDS = 30


LOCAL_HOSTS = ("localhost", "127.0.0.1", "::1")
INSECURE_FLAG = "becda_allow_insecure_http"  # site_config, for a test machine only


def url_problem(base):
    """None when the address may receive the API key. https is required, except for a server on this
    machine (localhost) or when the site config sets becda_allow_insecure_http (test machines)."""
    parts = urllib.parse.urlsplit(base or "")
    if parts.scheme == "https" and parts.hostname:
        return None
    if parts.scheme == "http" and parts.hostname:
        if parts.hostname in LOCAL_HOSTS or parts.hostname.endswith(".localhost") or _insecure_allowed():
            return None
        return "The Becda address must use https:// (http:// is allowed only for localhost)."
    return "The Becda address must start with https://."


def _insecure_allowed():
    try:
        import frappe

        return bool(frappe.conf.get(INSECURE_FLAG))
    except Exception:  # noqa: BLE001 - outside a Frappe site
        return False


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """A redirect would carry the Authorization header to another address. Stop instead: the 3xx
    comes back as an HTTPError and is reported as a failed call."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


_OPENER = urllib.request.build_opener(_NoRedirect)


class BecdaError(Exception):
    def __init__(self, message, status=None, code=None, transient=False):
        super().__init__(message)
        self.status = status
        self.code = code
        self.transient = transient


def call(cfg, method, path, body=None, timeout=None, interactive=False, headers=None):
    """One call to /v2/tenants/{tenant}/{path}. Returns the parsed JSON. Raises BecdaError."""
    if not cfg.get("configured"):
        raise BecdaError("Becda is not configured.", code="not_configured")
    if interactive and time.monotonic() < _OPEN_UNTIL["t"]:
        raise BecdaError("Becda was unreachable a moment ago; skipped.", code="circuit_open", transient=True)
    base = (cfg.get("base_url") or DEFAULT_URL).rstrip("/")
    problem = url_problem(base)
    if problem:
        raise BecdaError(problem, code="bad_url")
    url = "%s/v2/tenants/%s/%s" % (base, urllib.parse.quote(cfg["tenant"], safe=""), path.lstrip("/"))
    data = json.dumps(body).encode("utf-8") if body is not None else None
    h = {
        "Authorization": "Bearer " + cfg["api_key"],
        "Content-Type": "application/json",
        "Accept": "application/json",
        "X-Becda-Client": CLIENT_HEADER,
        "User-Agent": "becda-erpnext/" + __version__,
    }
    h.update(headers or {})
    req = urllib.request.Request(url, data=data, method=method.upper(), headers=h)
    try:
        with _OPENER.open(req, timeout=timeout or cfg.get("timeout") or 5) as r:
            raw, status = r.read(), r.status
    except urllib.error.HTTPError as e:
        status, raw = e.code, e.read() or b""
    except (urllib.error.URLError, OSError, ValueError) as e:  # timeout, refused, DNS
        _OPEN_UNTIL["t"] = time.monotonic() + CIRCUIT_SECONDS
        logger.info("Becda unreachable: %s", e.__class__.__name__)
        raise BecdaError("Becda is unreachable (%s)." % e.__class__.__name__, code="unreachable",
                         transient=True) from None
    try:
        parsed = json.loads(raw) if raw else {}
    except ValueError:
        parsed = {}
    if status >= 300:  # redirects are not followed (see _NoRedirect)
        err = parsed.get("error", {}) if isinstance(parsed, dict) else {}
        transient = status >= 500 or status == 429
        if transient:
            _OPEN_UNTIL["t"] = time.monotonic() + CIRCUIT_SECONDS
        raise BecdaError(err.get("message") or "HTTP %s" % status, status=status,
                         code=err.get("code") or "http_%s" % status, transient=transient)
    _OPEN_UNTIL["t"] = 0.0
    return parsed


def reset_circuit():
    _OPEN_UNTIL["t"] = 0.0
