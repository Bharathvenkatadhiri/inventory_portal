# Hidden features

Some features are switched off for every organization. They are hidden, not deleted:
their code, tables, migrations and tests stay in the repository, and they can be
switched back on in a later phase.

The git tag `before-o2p-v2` marks the code just before the order-to-payment (v2)
change that introduced the focused menu (2026-12-12).

## How hiding works

There is one list of keys, kept in two places that must match:

- `organizations/hidden_options.py`: `OPTIONS`, `API_PATHS` and `DEFAULT_HIDDEN`.
- `frontend/apps/web/src/lib/options.ts`: `OPTION_PATHS`.

The list in force is the `HIDDEN_OPTIONS` Django setting when it is set. Otherwise it is
`DEFAULT_HIDDEN`. Companies can't change it themselves; changing it is a release.

When a key is hidden:

| Layer | What happens |
|---|---|
| Menus and tabs | The page leaves the main menu and the module tabs (`AppShell.tsx`, the `*Layout.tsx` files). |
| Page | Opening its URL shows a short "not available" notice (`PageOrHiddenNotice`). The route stays. |
| Code download | The page is a lazy route (`lazyRouteComponent` in `router.tsx`), so its code only downloads if someone opens it. |
| API | Paths listed in `API_PATHS` answer **404** with `{"detail": "… isn't available in this version.", "hidden_option": "<key>"}` (`HiddenApiMiddleware`). |
| Workflow | Two keys switch a workflow to its simpler form; see [Workflow switches](#workflow-switches). |

Some keys list no API paths because visible screens still call those endpoints. For
these keys hiding is display only:

- `approvals`
- `purchase.notes`
- `sales.notes`
- `settings.names`
- `orders.progress_panel`

Tests run with every option shown (`conftest.py` sets `HIDDEN_OPTIONS = []`), so the
hidden features' own tests keep proving that they work. Tests of the focused setup use
`override_settings(HIDDEN_OPTIONS=hidden_options.DEFAULT_HIDDEN)`.

## Switching a feature back on

1. Take its key out of `DEFAULT_HIDDEN`, or set `HIDDEN_OPTIONS` in the environment's settings.
2. Read the "Before switching on" notes for that key in the table below.
3. Run `python manage.py check_hidden_options --all` to see open work per option.
4. Run the full test suite. The front end needs no change, since `/me` returns the new list.

## The keys

Every key below is hidden by default except `settings.teams` and
`settings.approval_rules`, which are part of the focused menu.

### Main menu

| Key | What it is | Main files | API turned off | Before switching on |
|---|---|---|---|---|
| `production` | Production menu: work orders, entries, BOMs, job work, costing, maintenance, MRP, jobs | `production/`, `jobwork/`, `maintenance/`, `mrp/`, `jobs/`; `pages/production/*` | `production/…`, `boms`, `work-orders`, `job-work`, `maintenance/…`, `mrp` | Needs stock (Inventory). Turn `inventory` on first. |
| `qc` | QC menu: inspection lots | `quality/`; `pages/quality/QcPage.tsx` | `qc/…` | Lots come from goods receipts, so turn on `purchase.receipts` too. |
| `inventory` | Inventory menu: items, warehouses, stock, batches. Items stay usable as **Part master** (`/parts`). | `inventory/`; `pages/inventory/*` | `stock`, `batches`, `batch-labels/…` | Bills don't post stock (see [Workflow switches](#workflow-switches)), so set opening stock first. The PO and SO forms show their warehouse fields again automatically. |
| `approvals` | Approvals inbox (main menu) | `approvals/`; `components/Approvals.tsx` | none (the approval chain on documents uses the same endpoints) | Nothing: approval chains keep running while this is hidden. |

### Purchase

| Key | What it is | Main files | API turned off | Before switching on |
|---|---|---|---|---|
| `purchase.rfqs` | RFQs | `quotations/` (RFQ models); `pages/purchase/RfqsPage.tsx` | `rfqs…` | Also switch on `sales.rfqs_received` for suppliers. |
| `purchase.quotations_received` | Quotations from suppliers | `quotations/`; `pages/purchase/QuotationsReceivedPage.tsx` | `purchase/quotations-received…` | Goes with `purchase.rfqs`. |
| `purchase.receipts` | Goods receipts (GRN) | `purchase/services.py` (`post_receipt`), `GoodsReceipt` and `GoodsReceiptLine`; `pages/purchase/ReceiptsPage.tsx`, the Receive modal in `OrderDetailPage.tsx` | `goods-receipts`, `purchase-orders/{id}/receipts` | **Workflow switch.** Bills then cap at *received − billed* instead of *ordered − billed*, and POs move to received states instead of partly billed / billed. Free-text PO lines can't be received, because a GRN needs a Part master item. Check open POs in `partially_billed` or `billed`. |
| `purchase.notes` | Supplier credit and debit notes | `adjustments/`; `pages/notes/NotesPage.tsx` | none (shared with bill detail) | Supplier notes need an item on each bill line, so they only work for bill lines with a Part master item. |
| `purchase.rfq_report` | RFQ report | `quotations/reports_api.py`; `pages/MarketplaceReports.tsx` | `purchase/rfq-report` | none |

### Sales

| Key | What it is | Main files | API turned off | Before switching on |
|---|---|---|---|---|
| `sales.find_work` | Marketplace RFQs to quote on | `quotations/find_work_api.py`; `pages/sales/FindWorkPage.tsx` | `sales/find-work…` | none |
| `sales.rfqs_received` | RFQs from customers | `quotations/`; `pages/sales/RfqsReceivedPage.tsx` | `sales/rfqs-received…`, `sales/rfqs/…`, `sales/quote-templates` | none |
| `sales.quotations` | Your quotations to customers | `quotations/`; `pages/sales/QuotationsPage.tsx`, `CostWorkings.tsx` | `quotations…` | none |
| `sales.orders_received` | POs customers sent on MakeSetu | `sales/services.py` (`accept`, `decline`); `pages/sales/OrdersReceivedPage.tsx` | `sales/orders-received…` | Customers' free-text PO lines have no item, so the supplier must map each one to their own item when accepting. |
| `sales.dispatches` | Dispatches (delivery challans) | `sales/services.py` (`post_dispatch`), `Dispatch`; `pages/sales/DispatchesPage.tsx`, the Dispatch modal in `SalesOrderDetailPage.tsx` | `dispatches…`, `sales-orders/{id}/dispatches` | **Workflow switch.** Invoices then cap at *dispatched − invoiced* instead of *ordered − invoiced*. Dispatch needs stock, so switch on `inventory` first. |
| `sales.notes` | Your credit and debit notes | `adjustments/`; `pages/notes/NotesPage.tsx` | none (shared) | none |
| `sales.quote_report` | Quote report | `quotations/reports_api.py` | `sales/quote-report` | none |

### Accounts

| Key | What it is | Main files | API turned off | Before switching on |
|---|---|---|---|---|
| `accounts.tds` | TDS register, 26Q, deposits | `tds/`; `pages/accounts/TdsPage.tsx` | `tds/register`, `tds/26q`, `tds/deposits` (`tds/sections` stays open for partner settings) | TDS is still worked out on every posted bill, so the register is complete. |
| `accounts.msme` | MSME 45-day report | `finance/msme.py`; `pages/accounts/MsmePage.tsx` | `accounts/msme…` | MSME due dates are still set on every posted bill. |
| `accounts.gst_portal` | E-invoice and e-way bill | `einvoice/`; `components/GstPortal.tsx` | `gst-portal/…` | E-way bills hang off dispatches, so switch on `sales.dispatches` too. |
| `accounts.gst_returns` | GSTR-1 and GSTR-3B | `gstreturns/`; `pages/accounts/GstReturnsPage.tsx` | `gst-returns/…` | Bills without a PO are included as usual. |

### Production sub-tabs

These still work if `production` is switched on alone.

| Key | Page | API turned off |
|---|---|---|
| `production.work_orders` | Work orders | `work-orders` |
| `production.entries` | Production entries | `production/entries` |
| `production.boms` | Bills of materials | `boms` |
| `production.costing` | Costing | `production/costs`, `production/cost-settings` |
| `production.mrp` | MRP | `mrp` |
| `production.maintenance` | Maintenance | `maintenance/…` |
| `inventory.batches` | Inventory → Batches | `batches`, `batch-labels/…` |

### Partners, settings and panels

| Key | What it is | API turned off | Before switching on |
|---|---|---|---|
| `partners.discover` | Discover suppliers (marketplace) | `marketplace/suppliers…` | none |
| `settings.marketplace_profile` | Marketplace profile | `organization/marketplace-profile…` | none |
| `settings.names` | Names and sources (PO names, channels, custom fields) | none (sales orders use them) | none |
| `settings.teams` | Teams. **Shown.** | `teams` when hidden | none |
| `settings.approval_rules` | Approval rules. **Shown.** | `approval-rules` when hidden | none |
| `orders.progress_panel` | Progress and rating panel on order pages | none | none |

## Workflow switches

| Option hidden | Bills / invoices | Order status |
|---|---|---|
| `purchase.receipts` | A bill can take up to *ordered − billed* on each PO line. | Posting a bill moves the PO to `partially_billed` or `billed`, and cancelling one moves it back. Close works from `partially_billed`. |
| `sales.dispatches` | An invoice can take up to *ordered − invoiced* on each SO line. | The SO stays `confirmed`, because its statuses follow dispatches. |
| `inventory` | Bills don't add stock. | A PO or SO with no warehouse given goes to or from the main store, which is created the first time it's needed. |

## Never hidden

The following keys can't be put on the list; the system check `options.E001` refuses them:

- `sales.orders`
- `sales.invoices`
- `purchase.orders`
- `purchase.bills`
- `purchase.allocations`
- `parts`
- `messages`
