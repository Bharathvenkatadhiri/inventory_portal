# Plans

Every organization is on one plan: Free, Starter, Growth or Pro. The plan sets which features the organization has, how many people it can have, its monthly marketplace limits and its storage. What each person can do is their role ([organizations.md](organizations.md)). Every action is checked as role, then side (buying or selling), then plan feature, then (for marketplace actions) the month's limit.

Everything is defined once, in `plans/erp.py`. The pricing page, the app's Billing tab and every check read from there; change a plan there and everything follows.

| | Free | Starter | Growth | Pro |
|---|---|---|---|---|
| Price / month | ₹0 | ₹1,500 | ₹4,000 | ₹10,000 |
| Full users | 2 | 3 | 10 | 25 |
| Light users included | — | 5 | 20 | 50 |
| Teams | 1 | 2 | 5 | No limit |
| Warehouses | 1 | 1 | 3 | 10 |
| Storage | 1 GB | 5 GB | 25 GB | 100 GB |
| Support | Email | Email/chat | Phone | Priority |

Light users beyond those included cost ₹150 a month each.

## Features

| | Free | Starter | Growth | Pro |
|---|---|---|---|---|
| Items, warehouses, purchase (RFQs, POs), sales (quotations, sales orders) | ✓ | ✓ | ✓ | ✓ |
| Marketplace: discover suppliers, put RFQs on the marketplace, find work, quote, profile, messages | ✓ | ✓ | ✓ | ✓ |
| Inventory, GST invoicing and payments, challans and returns, GSTR and Tally export, e-way bills, single-level BOM, quote templates | | ✓ | ✓ | ✓ |
| e-Invoicing | | Add-on | ✓ | ✓ |
| Multi-level BOM and work orders, QC, batch/serial tracking, job work, production costing, approvals, marketplace matching and reports | | | ✓ | ✓ |
| Multi-level approvals, MRP, maintenance and audit log | | | | ✓ |

## Marketplace limits

Counted per calendar month by `plans/usage.py`:

| | Free | Starter | Growth | Pro |
|---|---|---|---|---|
| RFQs put on the marketplace | 5 | 25 | 100 | No limit |
| Matched RFQs in Find work | 10 | 50 | No limit | No limit |
| Quotes sent on the marketplace | 10 | 50 | No limit | No limit |
| Listing in Discover | Basic | Full | Full | Priority |

RFQs sent only to partners, and quotes to a buyer you're already partnered with, don't count. Reaching a limit never undoes anything; it blocks the next one until the month turns or the plan is upgraded.

## Billing

`billing/erp.py`, with `OrganizationSubscription` and `OrganizationPayment`:

- **Sign-up:** a paid plan starts with a trial; Free is active straight away and never expires.
- **Changing plan:** upgrades take effect now, charged pro rata; downgrades wait for the end of the paid period. Moving to Free waits too when a period is paid up, otherwise it happens at once. Free can't be cancelled (there's nothing to cancel).
- **Renewal:** `manage.py process_subscriptions` (hourly) sends reminders, ends trials, renews, retries failed payments within the grace period, lapses unpaid subscriptions and moves scheduled ones to Free.
- Only the mock payment gateway exists so far.
