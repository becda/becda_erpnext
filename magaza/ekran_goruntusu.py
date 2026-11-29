"""Marketplace screenshots from the local test stack (test_altyapi). Needs Playwright + Chrome.

python magaza/ekran_goruntusu.py http://localhost:8086 '{"auto": "ACC-PINV-...", "hint": "ACC-PINV-...", "cancelled": "ACC-PINV-..."}' magaza
"""
import json
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

base, inv, out = sys.argv[1], json.loads(sys.argv[2]), Path(sys.argv[3])
out.mkdir(parents=True, exist_ok=True)

with sync_playwright() as p:
    b = p.chromium.launch(channel="chrome", headless=True)
    pg = b.new_page(viewport={"width": 1366, "height": 900}, locale="en-US")
    pg.goto(base + "/login")
    pg.fill("#login_email", "Administrator")
    pg.fill("#login_password", "admin")
    pg.click(".btn-login")
    pg.wait_for_url("**/app**", timeout=60000)

    def invoice(name, file, open_row=False):
        pg.goto("%s/app/purchase-invoice/%s" % (base, name))
        pg.wait_for_selector(".becda-panel", timeout=30000)
        pg.wait_for_timeout(1500)
        pg.locator(".becda-panel").scroll_into_view_if_needed()
        pg.evaluate("window.scrollBy(0, -160)")
        pg.wait_for_timeout(500)
        pg.screenshot(path=str(out / file))
        if open_row:
            pg.locator(".frappe-control[data-fieldname=items] .grid-row[data-idx='1'] .btn-open-row").first.click()
            head = pg.locator(".grid-form-body .section-head", has_text="Becda").first
            head.scroll_into_view_if_needed()
            head.click()
            pg.wait_for_selector(".grid-form-body [data-fieldname=becda_account_state]", state="visible", timeout=15000)
            head.scroll_into_view_if_needed()
            pg.evaluate("window.scrollBy(0, -80)")
            pg.wait_for_timeout(800)
            pg.screenshot(path=str(out / ("row_" + file)))

    invoice(inv["auto"], "invoice_auto_filled.png")
    invoice(inv["hint"], "invoice_suggestion.png", open_row=True)
    if inv.get("cancelled"):
        invoice(inv["cancelled"], "invoice_cancelled.png")

    pg.goto(base + "/app/becda-settings")
    pg.wait_for_selector("[data-fieldname=tenant_id]", timeout=30000)
    pg.wait_for_timeout(1200)
    pg.screenshot(path=str(out / "settings.png"), full_page=True)
    b.close()
