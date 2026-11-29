# Privacy note: Becda for ERPNext

This app sends data from your ERPNext site to the Becda API address set in **Becda Settings**
(by default `https://api.becda.com`). Nothing is sent until you enter a tenant ID and an API key.

## What is sent

For each line of a Purchase Invoice that is not a stock item or a fixed asset:

- the supplier, as a salted hash of its tax id (or of its record name if it has no tax id);
- the item code and the company, as salted hashes;
- the item group and the unit of measure, as plain text;
- the amount as a band (for example `100-1k`), not the exact amount;
- whether the decision is for the expense account or the cost center;
- when the invoice is submitted or cancelled: the approved account or cost center name, the posting date
  (YYYYMMDD) and a line reference (`erpnext:<invoice>:<row>:<target>`).

You can turn off the supplier, item code, item group, unit and amount band in **Becda Settings**.

## What is never sent

Supplier and customer names, addresses, contact details, tax ids in plain text, bank details, item names
and descriptions, exact amounts, attachments, and user names.

## Hashing

Hashes are HMAC-SHA256 with a salt that is created on your site at install time. The salt is not sent.
Becda can see that two lines have the same supplier, but it cannot see who the supplier is.

## Storage on your site

The API key is stored encrypted (Frappe Password field). Only a System Manager can change Becda Settings.
The key is sent only over https (http for localhost only), redirects are not followed, and a new API
address needs the key to be entered again. Each invoice line stores the suggestion, its
confidence and reason, and a copy of what was taught, so that a cancel can undo exactly that.

## Deleting data at Becda

Cancel an invoice to undo what it taught. To remove all records of one supplier (for example after a
deletion request), use the Becda API `/forget` endpoint with the hashed value, or contact
support@becda.com. Becda's own privacy policy applies to data held by Becda.
