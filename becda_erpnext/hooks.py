app_name = "becda_erpnext"
app_title = "Becda"
app_publisher = "Becda"
app_description = (
    "Suggests the expense account and cost center of Purchase Invoice lines and learns from "
    "what your accountants submit."
)
app_email = "support@becda.com"
app_license = "mit"
app_logo_url = "/assets/becda_erpnext/images/becda.png"

required_apps = ["erpnext"]

after_install = "becda_erpnext.install.after_install"
before_uninstall = "becda_erpnext.install.before_uninstall"
after_migrate = "becda_erpnext.install.after_migrate"
before_tests = "becda_erpnext.tests.utils.before_tests"

doctype_js = {"Purchase Invoice": "public/js/purchase_invoice.js"}

doc_events = {
    "Purchase Invoice": {
        "before_validate": "becda_erpnext.events.before_validate",
        "on_submit": "becda_erpnext.events.on_submit",
        "on_cancel": "becda_erpnext.events.on_cancel",
    }
}

scheduler_events = {
    "hourly": ["becda_erpnext.events.retry_pending"],
}
