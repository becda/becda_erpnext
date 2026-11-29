# Becda for ERPNext

Becda suggests the **expense account** and the **cost center** of each Purchase Invoice line. It learns
from the invoices your accountants submit. When Becda is sure, it fills the field. When it is not sure,
it only shows a suggestion and the accountant chooses.

![Auto-filled lines](magaza/invoice_auto_filled.png)

## What it does

- **On draft save** each line is sent to Becda in one `predict-batch` call. Becda returns a code, a
  confidence and a reason for each line.
  - *Auto-filled* (green): Becda is sure (`auto_approved`) and the code is a valid ledger account (or cost
    center) of this company. The field is filled.
  - *Suggestion* (orange): the field is not changed. The suggested value, the confidence and the reason
    show under the Items table and in the row's *Becda* section.
  - *No suggestion*: Becda has not seen enough approved records yet, or the code is not valid here.
  A line is asked again only when its sent fields change. **Ask Becda** on a draft asks again for all lines.
- **On submit** a background job teaches Becda (`/v2/tenants/{id}/learn`) the account and the cost center
  of each line. A value that Becda filled and nobody changed is *not* taught back, because teaching a model
  its own answers makes its mistakes stronger. A value the accountant chose or accepted is taught.
- **On cancel** a background job undoes exactly what that invoice taught (`/rollback`, with an
  idempotency key).
- **Never blocks.** If Becda is slow or unreachable, the invoice saves, submits and cancels normally.
  An hourly job retries learning and undoing from the last 7 days.

Becda never replaces a value a person typed or accepted, or an expense account set on the Item card.
It fills a field only when the field is empty, holds the company-wide default (*Default Expense Account*
or *Cost Center* of the Company, which ERPNext uses as a placeholder), or still holds Becda's own earlier
auto-fill. Otherwise its answer is shown as a suggestion. A company-wide default left as it was is not
taught to Becda: it is not a decision. A suggestion that names the default and is kept is taught.

Lines of stock items and fixed assets are skipped: ERPNext's inventory and asset rules set their accounts.
Return invoices (debit notes) are skipped.

![A suggestion only](magaza/invoice_suggestion.png)

## Setup

1. Install the app on a site with ERPNext v15.
2. Open **Becda Settings** as a System Manager (Accounts Managers can read it but not change it).
   Enter the tenant ID and an API key from the Becda portal (API keys page).
   Use a write key; a read-only key can suggest but cannot learn.
3. Click **Test connection**.
4. Choose which fields are sent (see below).

Each line uses one decision for the account and, if *Also suggest the cost center* is on, one more for
the cost center. Learning and undoing do not use decisions.

![Settings](magaza/settings.png)

## What is sent

| Field | How it is sent |
| --- | --- |
| Supplier | Salted HMAC-SHA256 of the supplier's tax id (or of its record name if there is no tax id) |
| Item code | Salted hash |
| Company | Salted hash (keeps two companies on one tenant apart) |
| Item group | As is (for example `Services`) |
| Unit of measure | As is (for example `Nos`) |
| Amount band | A range such as `100-1k`, never the exact amount |
| Target | `expense_account` or `cost_center` |
| Code | The account or cost center name you approved, e.g. `Travel Expenses - DTL` (learn and rollback only) |

Supplier, item code, item group, unit and amount band can each be turned off. Names, descriptions,
addresses, bank details and exact amounts are never sent. The salt is made at install time and stays
on your site. Do not change it after you start: changed hashes do not match the earlier records.
See [PRIVACY.md](PRIVACY.md).

The API key is sent only over `https://` (plain `http://` is accepted for `localhost` only). Redirects are
not followed, so the key is never sent to another address. If you change the API base URL, enter the
API key again in the same save.

## Tests

```bash
bench --site <site> set-config allow_tests true
bench --site <site> run-tests --app becda_erpnext
```

The flow tests run against a small fake Becda server inside the test process. They need no network.

## Compatibility

ERPNext and Frappe v15.

## Support

support@becda.com

## License

MIT
