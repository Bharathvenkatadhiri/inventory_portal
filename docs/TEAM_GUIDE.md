# MakeSetu ERP: team guide

This guide is for the team building and supporting the MakeSetu ERP. It covers how the
app is built, the tables behind it, the screens people use, the features that are hidden
for now, and how the main flows work. It describes the **order to payment (v2)** release
of 12 Dec 2026, which uses the focused menu.

---

## 1. Tech

### Back end

| Part | What we use |
|---|---|
| Language and framework | Python 3.12, Django 5.1 |
| API | django-ninja 1.3, under `/api/v1/` (`core/api.py` adds every app's `router`). The OpenAPI schema drives the typed front-end client. |
| Database | PostgreSQL, through psycopg 3 |
| Background work | Celery 5.4 with Redis (beat for scheduled jobs) |
| PDFs | ReportLab (`printouts/render.py`) |
| Static files | WhiteNoise |
| App server | gunicorn (staging and production run as compose stacks; see `docs/DEPLOYMENT.md`) |

How the code is laid out:

- **Business rules live in `services.py`** in each app. An API endpoint checks the plain
  permission; the service checks the rest (relationships, status, quantities) and raises
  `PurchaseError`, `SalesError` or `FinanceError` with a message to show. The API turns
  that into HTTP 400.
- **Permissions** are checked with `organizations.access.check(membership, code)`.
  `membership_for(request, code, write=True)` also refuses writes when the subscription
  has lapsed.
- **Document numbers** come from `next_number(company, kind, prefix, date)`, for example
  `PO-2627-0001`, `PB-…`, `SO-…`, `RCPT-…` and `PAY-…`. Numbers run per organization,
  per document kind and per financial year, with no gaps.
- **GST** is worked out in `apply_totals`: CGST and SGST within a state, IGST across
  states, rounded to the rupee.

### Front end

| Part | What we use |
|---|---|
| Web app | React 19, TypeScript 5.7, Vite 6, in `frontend/apps/web` (a pnpm workspace) |
| Routing | TanStack Router (`src/router.tsx`, base path `/app`) |
| Data | TanStack Query, plus the typed client `@makesetu/api` (`frontend/packages/api`) generated from `openapi.json` |
| Styling | Tailwind 3. Shared classes (`btn-primary`, `card`, `field-input`, `table-head`, `table-cell`) and components in `src/components/ui.tsx` |
| Tests | Vitest and Testing Library |

### Day-to-day commands

The database and Python virtualenv live in WSL Ubuntu; the front end runs on Windows.

| Task | Command |
|---|---|
| Back-end tests (WSL) | `sudo service postgresql start; venv/bin/python -m pytest -q` |
| Migrations (WSL) | `venv/bin/python manage.py migrate` |
| Reset the demo data (WSL) | `venv/bin/python manage.py seed_erp_demo --flush` |
| Rebuild `docs/ERP_demo_data.xlsx` (WSL, after a reseed) | `venv/bin/python manage.py export_demo_workbook` (needs `requirements-dev.txt`) |
| Export the API schema (WSL) | `venv/bin/python manage.py export_openapi_schema --api core.api.api --output frontend/packages/api/openapi.json --indent 2 --sorted` |
| Regenerate the typed client | `npx -y pnpm@9.15.9 generate-api` (in `frontend/`) |
| Typecheck and build | `npx -y pnpm@9.15.9 typecheck`, then `npx -y pnpm@9.15.9 --filter web build` |
| Front-end tests | `npx vitest run`, from `C:\Users\…\frontend\apps\web` (uppercase drive letter) |

After any change to an API schema, export `openapi.json` and regenerate the client, or
the front end won't typecheck.

---

## 2. Tables

These are the tables behind the focused menu. Hidden features keep their own tables
(goods receipts, dispatches, RFQs, production and so on); they are unchanged.

### Part master

`inventory_item` is the **Part master**. The Part master screen is the Items list under
its business name.

| Field | Notes |
|---|---|
| `company` | owner |
| `code`, `name` | unique code per company |
| `kind` | raw material, component, finished good, consumable, tool, service |
| `unit` | NOS, KGS, MTR… |
| `category`, `hsn_code`, `gst_rate` | |
| `purchase_price`, `sale_price` | defaults on documents |
| `description`, `is_active` | |
| stock fields | `tracking`, `reorder_level`, `lead_time_days`, `inspection_required`; used when Inventory is on |

`inventory_partspec` holds drawing and material details, one row per item:
drawing number and revision, raw material, shape, sizes, density, raw and finish weight,
and the drawing file.

### Sales

`sales_salesorder` is the customer's PO, entered as a sales order:

- `customer`, `number`, `status`, `order_date`, `delivery_date`
- `customer_po_number`, `po_name`, `received_via`, `po_value`, `payment_terms_days`
- `dispatch_from`: a warehouse; the main store when Inventory is hidden
- totals

`sales_salesorderline` holds the **SO parts**:

- `order`, `position`
- `item`: required, from Part master
- `quantity`, `unit`, `rate`, `gst_rate`, `taxable_value`, `tax_amount`
- `dispatched_quantity`, `comments`

`sales_salesinvoice` and `sales_salesinvoiceline` are your invoices. Each invoice belongs
to one sales order (`order` is required).

### Purchase

`purchase_purchaseorder` is optional:

- `supplier`, `number`, `status`, `order_date`, `expected_date`
- `ship_to`: the main store when Inventory is hidden
- `payment_terms_days`, `supplier_reference`, `notes`, totals
- **New statuses:** `partially_billed` and `billed`

`purchase_purchaseorderline` holds **free-text lines**:

- `description`, `quantity`, `unit`, `rate`, `gst_rate`
- **`remarks` (new)**
- **`item`: now optional**
- `received_quantity`, used when goods receipts are on

`purchase_purchasebill` is the supplier's bill:

- **`order`: now optional**
- `supplier`, `number` (ours, `PB-…`), `supplier_invoice_number` (the bill number)
- `invoice_date`, `due_date`, `status`, totals, TDS and MSME fields

`purchase_purchasebillline` holds bill lines:

- **`line_type` (new):** `direct`, `overhead` or `asset`
- **`item`: now optional.** It is required for Direct lines; the service enforces this.
- **`order_line`: now optional**
- **`description`, `unit` and `position` (new)**
- `quantity`, `rate`, `gst_rate`, amounts

**`purchase_purchaseallocation` (new)** traces a bill line to an SO part:

| Field | Notes |
|---|---|
| `company` | owner |
| `bill_line` | a Direct line on a posted bill |
| `sales_order` | the sales order the material is for |
| `sales_order_line` | the SO part, on that sales order |
| `quantity` | more than 0 (a database check) |
| `value` | `quantity × bill_line.rate` |
| `allocated_on` | the date |
| `notes`, `created_by` | |

### Accounts

`finance_payment` records money in and out:

- `direction` (received or made), `party`, `number`, `status`
- `payment_date`, `amount`, `mode` (bank, UPI, cheque, cash), `reference`, `bank_account`
- **`sales_order` (new):** the SO for money received
- **`purchase_order` (new):** optional, the PO for money paid

`finance_paymentallocation` sets part of a payment against **exactly one** sales invoice
or purchase bill.

### Migrations in this release

| Migration | What it does |
|---|---|
| `purchase/0009_o2p_v2` | PO line `item` nullable; adds `remarks`; adds the PO statuses; bill `order` nullable; bill line `order_line` and `item` nullable; adds `line_type`, `description`, `unit` and `position`; creates `PurchaseAllocation` |
| `finance/0002_o2p_v2` | `Payment.sales_order` and `Payment.purchase_order` |

Every change only adds a column or makes one optional, so existing rows stay valid.
Existing bill lines default to `line_type = direct`. Old demo data was reset with
`seed_erp_demo --flush`.

---

## 3. Screens (the focused menu)

### Home and Partners

| Menu | Screen | What it's for |
|---|---|---|
| Home | Dashboard | What needs attention |
| Partners | Customers and suppliers | Relationships, payment terms, credit limits |

### Purchase

| Screen | What it's for |
|---|---|
| Purchase orders | Optional POs with free-text lines (description, qty, unit, rate, GST, remarks). Statuses: issued → partly billed → billed. |
| Purchase orders → Enter bill | Opens the bill form, pre-filled from the PO |
| Bills | Search, filter by PO (including "No PO") and payment status. Columns: supplier, PO, payment, balance, amount. |
| Bills → Enter a bill | Bill number, bill date, supplier, optional PO; lines with **Line type**, Part master lookup, qty, unit, rate, GST and amount |
| Bill detail | Lines with type, **Allocated** and **Unallocated** quantities, an **Allocate** action per Direct line, payment status |

### Sales

| Screen | What it's for |
|---|---|
| Sales orders | The customer's PO. Each line picks its part from Part master through a searchable lookup, on create and edit. |
| Sales order detail | Parts, invoices, **Material allocated** per part (bill, supplier, item, qty, value) and the **material cost** total |
| Invoices | Raise invoices for what's ordered and not yet invoiced |

### Accounts

| Screen | What it's for |
|---|---|
| Receivables | Ageing; open invoices with a **Sales order** column and filter; "Record receipt" per invoice |
| Payables | Ageing; open bills with a **Purchase order** column and filter (including "No PO"); "Pay" per bill |
| Payments | Every receipt and payment, with the SO or PO it's for |
| Record money received / Record a payment | Party; **sales order (required)** or **purchase order (optional)**; amount; date; mode; reference; account; settles the oldest documents first |

### Purchase allocation and Part master

| Menu | Screen | What it's for |
|---|---|---|
| Purchase allocation | List | Filter by supplier, bill, sales order, SO part and date range; totals; a notice of lines still to allocate |
| Purchase allocation | Allocate material | Bill line (only Direct lines with quantity left), allocated item (read-only), sales order, SO part (filtered to that order), quantity, value. It shows what remains and blocks over-allocation. |
| Part master | Part list | Add and edit parts and materials, with part details (drawing, material, sizes) |

### Settings

| Screen | What it's for |
|---|---|
| Company | Name, GST registration, addresses, bank accounts |
| People | Users and their roles |
| Roles | What each role can do |
| Teams | Departments |
| Billing | The MakeSetu plan |
| Approvals | Approval rules |
| Audit log | Who changed what, and when |

### URLs

| Screen | URL |
|---|---|
| Part master | `/app/parts` |
| Purchase allocation | `/app/purchase-allocation`. Add `?line=ID` to allocate a given bill line, or `?sales_order=ID` to filter by a sales order. |
| New bill | `/app/purchase/bills/new`. Add `?order=ID` to pre-fill from a PO. |
| Edit a draft bill | `/app/purchase/bills/ID/edit` |

---

## 4. Hidden options

Hidden features are switched off, not deleted. The full list, the files behind each key
and what to check before switching one on are in **`docs/hidden-features.md`**.

### What is hidden in the focused menu

| Area | Hidden |
|---|---|
| Main menu | Production, QC, Inventory (items live on as Part master), Approvals inbox |
| Purchase | RFQs, Quotations received, Goods receipts, Supplier notes, RFQ report |
| Sales | Find work, RFQs received, Quotations, Orders received, Dispatches, Credit/debit notes, Quote report |
| Accounts | TDS, MSME, E-invoice & EWB, GST returns |
| Settings | Marketplace profile, Names and sources |
| Elsewhere | Partners → Discover; the order progress panel |

### How hiding works

1. **One list of keys** is kept in two places:
   - `organizations/hidden_options.py`: `DEFAULT_HIDDEN`, overridable with the `HIDDEN_OPTIONS` setting
   - `frontend/apps/web/src/lib/options.ts`
2. **Web app:**
   - The page leaves menus and tabs.
   - Opening its URL shows a notice.
   - Its code is a lazy chunk, only downloaded if opened.
3. **API:** `HiddenApiMiddleware` answers **404 "not available"** on the hidden feature's
   endpoints.
4. **Workflows:**
   - With goods receipts hidden, bills follow *ordered − billed*.
   - With dispatches hidden, invoices follow *ordered − invoiced*.
5. **To bring a feature back**, take its key off the list, run
   `manage.py check_hidden_options --all`, then run the tests.
6. **Tests** run with everything shown, so hidden code stays tested.

The git tag `before-o2p-v2` marks the code before this release.

---

## 5. Functionality: how the flow works

```
Customer PO ─► Sales order (parts from Part master)
                     │
                     ├─► Invoice ─► Money received (linked to the SO) ─► Receivables
                     │
Purchase order (optional, free text)
                     │
                     ▼
Supplier bill (with or without a PO; lines typed Direct / Overhead / Asset)
                     │
        ┌────────────┴────────────┐
        ▼                         ▼
Payment (full or part,      Purchase allocation
optional PO link)           (Direct line ─► SO part)
        │                         │
        ▼                         ▼
Payables, bill status       Material cost on the sales order
```

### Sales order

Every line picks its part from Part master through the searchable lookup. You can type
part of the code, name, HSN or category. A draft is confirmed from its page, or sent for
approval when the plan has approvals and the person can't approve.

### Purchase order (optional)

Lines are free text: description, quantity, unit, rate, GST and remarks. When it's
issued, the supplier sees it on MakeSetu. Posting a bill moves the PO from issued to
**partly billed** to **billed**; cancelling a bill moves it back. A partly billed PO can
be closed.

### Bill

1. Enter the bill number, bill date and supplier.
2. Optionally link a PO. Its open lines are pre-filled and stay editable; the quantity
   can't exceed what's still to bill on the PO.
3. Give every line a **Line type**:
   - **Direct**: material for sales orders. A Part master item is **required**; the save
     is blocked without one.
   - **Overhead**: freight, power and similar costs. Only the type is stored, ready for
     overhead allocation later.
   - **Asset**: machines and tools. Only the type is stored, ready for the asset register
     later.
4. Amount = qty × rate. GST is CGST and SGST, or IGST, from the supplier's state.
5. Post the bill (or send it for approval). Posting works out TDS and the MSME due date.
6. The same supplier invoice number can't be entered twice.
7. A bill with allocations can't be edited or cancelled until those allocations are
   removed.

### Payments

Record a full or part payment against one or more bills or invoices: date, amount, mode
(bank, UPI, cheque, cash) and reference. Each bill or invoice then shows **Unpaid**,
**Partially paid** or **Paid** (and **Overdue** past its due date).

- **Money received** must name its **sales order**. If you don't choose one and every
  invoice you settle is on the same sales order, that order is used. Only that order's
  invoices can be settled.
- **Money paid** can name a **purchase order**. Only that order's bills can then be
  settled. Bills without a PO are paid without one.
- Cash receipts of ₹2,00,000 or more are refused (s.269ST).
- Money left over after settling is held as an advance.

### Purchase allocation

Allocation traces direct material from a supplier's bill to the sales order parts it was
bought for. **Example:** bill PB from Kaveri carries Aluminium 200 kg @ ₹300 and Steel
rod 50 kg @ ₹1,200.

| Allocation | Qty | Value |
|---|---|---|
| Aluminium → SO-1 Part A | 60 kg | ₹18,000 |
| Aluminium → SO-1 Part B | 40 kg | ₹12,000 |
| Aluminium → SO-2 Part C | 100 kg | ₹30,000 |
| Steel rod | 50 kg | left to allocate |

The rules:

- Only **Direct** lines on **posted** bills can be allocated, and only lines with a Part
  master item.
- The SO part must be on the chosen sales order, and that order must not be a draft or
  cancelled.
- The quantity must be more than 0. All allocations of a line together can't exceed the
  line's quantity. The line is locked while saving, so two people can't take its last
  kilo; if you over-allocate, the save is blocked and the remaining quantity is shown.
- **Value = quantity × the bill line's rate.**
- Editing or removing an allocation frees its quantity again.
- **Where it shows:**
  - The bill shows Allocated and Unallocated quantities per line.
  - The sales order shows the material allocated per part and the material cost.
  - The allocation list filters by supplier, bill, sales order, SO part and dates.

### Demo data

`seed_erp_demo` sets up Sri Lakshmi (Org Admin `arjun`) with this release's example:

- two sales orders from Tejas: Part A and Part B, and Part C
- a free-text PO to Kaveri
- Kaveri's bill **KC/2627/1442** without a PO, with its Aluminium allocated as above
  and the Steel rod left to allocate
- a part payment on the bill
- a part receipt against SO-1's invoice

### API endpoints added or changed in this release

**Purchase allocation (new):**

| Method and path | What it does |
|---|---|
| `GET /purchase-allocations` | List; filters `supplier_id`, `bill_id`, `sales_order_id`, `sales_order_line_id`, `date_from`, `date_to` |
| `GET /purchase-allocations/lines` | Direct bill lines with quantity left |
| `POST /purchase-allocations` | Create |
| `PUT /purchase-allocations/{id}` | Change |
| `DELETE /purchase-allocations/{id}` | Remove |

**Changed:**

| Method and path | What changed |
|---|---|
| `POST` and `PUT /purchase-bills` | `order_id` optional; `supplier_id`; lines with `line_type`, `item_id`, `description`, `unit` |
| `GET /purchase-bills` | Filters `order_id`, `no_order`, `supplier_id`, `q` |
| `POST` and `PUT /purchase-orders` | `ship_to_id` optional; lines with optional `item_id`, plus `unit` and `remarks` |
| `GET /sales-orders/{id}` | Returns `allocated_materials` and `material_cost` |
| `POST /payments` | Accepts `sales_order_id` and `purchase_order_id` |
| `GET /payments` | Filters by `sales_order_id` and `purchase_order_id` |
| `GET /accounts/outstanding` | Filters `order_id` and `no_order`; documents carry `order_id` and `order_number` |
