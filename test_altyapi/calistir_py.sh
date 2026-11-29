#!/usr/bin/env bash
# Runs a test_altyapi.tohum function inside the backend container: calistir_py.sh <function> [python args]
cd "$(dirname "$0")"
docker compose exec -T backend bash -c "cd sites && ../env/bin/python -c \"
import json, frappe
frappe.init(site='becda.localhost'); frappe.connect(); frappe.set_user('Administrator')
import test_altyapi.tohum as t
print(json.dumps(t.$1($2), indent=1, default=str)); frappe.db.commit()
\""
