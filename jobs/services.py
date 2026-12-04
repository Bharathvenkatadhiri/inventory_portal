"""Job costing (Growth and Pro: production costing).

A job is a customer's order for parts, worth the sum of its lines. Its
cost is everything charged to it:

- cost lines entered by hand or imported (vendor work, material, own
  labour, assets and tooling, other);
- posted bills from suppliers against purchase orders raised for the job
  (PurchaseOrder.job), less their credit notes; and
- production on work orders raised for the job (WorkOrder.job): the
  material, labour, machine and overhead of their posted entries, less
  scrap. A work order whose output another of the job's work orders uses
  (a sub-assembly) isn't counted again: its cost is in what the other
  order used.
- freight paid on the linked sales order's dispatches
  (Dispatch.freight_amount), as an other expense.

Stock bought on the job's bills and then used by its work orders would
count twice, so the bills' stock lines give way to production as it uses
them, item by item: a bill line counts in full until production uses that
item, and only what's left unused still counts from the bill.

Margin is value less cost, all before GST. A job can be made from, or
linked to, the sales order it was confirmed as; then what's been
dispatched and invoiced (less credit notes) on that order shows too.

figures() works out many jobs at once in a fixed number of queries (lists
and the report); sheet() is one job's.
"""
from collections import defaultdict
from decimal import ROUND_HALF_UP, Decimal

from django.db import transaction
from django.utils import timezone

from accounts.models import Company
from inventory.models import Item
from plans import erp
from purchase.services import _decimal, next_number

from .models import Job, JobCost, JobCostOperation, JobLine

ZERO = Decimal('0')
CENT = Decimal('0.01')
MAX_LINES = 200
MAX_OPERATIONS = 30
MAX_PROCESSES = 200
REPORT_LIMIT = 2000
COST_KINDS = list(JobCost.Kind.values) + ['production']


class JobError(Exception):
    """A change that isn't allowed; the message says why."""


def available(company):
    return erp.includes(company.erp_plan, erp.PRODUCTION_COSTING)


def _require(company):
    if not available(company):
        raise JobError("Job costing is on the Growth and Pro plans.")


def _num(value, what, allow_blank=True):
    if value in (None, '') and allow_blank:
        return None
    try:
        number = _decimal(value, what)
    except Exception as exc:
        raise JobError(str(exc))
    if number < 0:
        raise JobError(f"{what[0].upper()}{what[1:]} can't be negative.")
    return number


def _partner(company, other_id, *, as_customer):
    """The other company, if it's an active customer (or supplier) of `company`."""
    from organizations.models import BusinessRelationship

    sides = {'supplier': company, 'buyer_id': other_id} if as_customer else {'buyer': company, 'supplier_id': other_id}
    relationship = (BusinessRelationship.objects.filter(status=BusinessRelationship.Status.ACTIVE, **sides)
                    .select_related('buyer' if as_customer else 'supplier').first())
    if relationship is None:
        return None
    return relationship.buyer if as_customer else relationship.supplier


def _locked_job(job):
    job = Job.objects.select_for_update().get(pk=job.pk)
    if job.status == Job.Status.CANCELLED:
        raise JobError("This job is cancelled.")
    return job


@transaction.atomic
def save_job(membership, job, data):
    """Creates a job, or updates one. Lines with an id are updated in
    place (costs charged to them stay on them); lines left out are removed."""
    company = membership.company
    _require(company)
    if job.pk:
        job = _locked_job(job)
    title = (data.get('title') or '').strip()[:200]
    if not title:
        raise JobError("Give the job a title, e.g. the customer's order or the part family.")
    customer = None
    if data.get('customer_id'):
        customer = _partner(company, data['customer_id'], as_customer=True)
        if customer is None:
            raise JobError("Choose one of your customers.")
    rows = data.get('lines') or []
    if len(rows) > MAX_LINES:
        raise JobError(f"A job can have up to {MAX_LINES} lines.")
    existing = {l.pk: l for l in job.lines.all()} if job.pk else {}
    lines = []
    for n, row in enumerate(rows, start=1):
        line = JobLine()
        if row.get('id'):
            line = existing.get(row['id'])
            if line is None:
                raise JobError(f"Line {n} isn't on this job.")
        item = None
        if row.get('item_id'):
            item = Item.objects.filter(company=company, pk=row['item_id']).first()
            if item is None:
                raise JobError(f"Line {n}: choose one of your items.")
        description = (row.get('description') or (item.name if item else '')).strip()[:255]
        if not description:
            raise JobError(f"Line {n}: say what the part is.")
        line.item, line.description = item, description
        line.quantity = _num(row.get('quantity') or 0, 'the quantity', False)
        line.unit_price = _num(row.get('unit_price') or 0, 'the unit price', False)
        line.fulfilled_quantity = _num(row.get('fulfilled_quantity') or 0, 'the quantity delivered', False)
        line.material_kg = _num(row.get('material_kg'), 'the material weight')
        lines.append(line)
    job.company, job.title, job.customer = company, title, customer
    job.customer_po_number = (data.get('customer_po_number') or '').strip()[:80]
    job.order_date = data.get('order_date') or job.order_date or timezone.localdate()
    job.due_date = data.get('due_date')
    job.notes = (data.get('notes') or '').strip()
    if data.get('status') in Job.Status.values and data['status'] != Job.Status.CANCELLED:
        job.status = data['status']
    if job.pk is None:
        job.number = next_number(company, 'erp_job', 'JOB', job.order_date)
        job.created_by = membership.user
    job.save()
    kept = {l.pk for l in lines if l.pk}
    # Costs charged to a line that goes stay on the job (JobCost.line is SET_NULL).
    job.lines.exclude(pk__in=kept).delete()
    for line in lines:
        line.job = job
        line.save()
    return job


@transaction.atomic
def add_cost(membership, job, data, cost=None):
    company = membership.company
    _require(company)
    job = _locked_job(job)
    kind = data.get('kind')
    if kind not in JobCost.Kind.values:
        raise JobError("Say what kind of cost it is.")
    amount = _num(data.get('amount'), 'the amount', False)
    if amount == 0:
        raise JobError("Enter the amount, before GST.")
    vendor = None
    if data.get('vendor_id'):
        vendor = _partner(company, data['vendor_id'], as_customer=False)
        if vendor is None:
            raise JobError("Choose one of your suppliers.")
    line = None
    if data.get('line_id'):
        line = job.lines.filter(pk=data['line_id']).first()
        if line is None:
            raise JobError("That part isn't on this job.")
    cost = cost or JobCost(job=job, created_by=membership.user)
    cost.line, cost.kind, cost.vendor, cost.amount = line, kind, vendor, amount
    cost.cost_date = data.get('cost_date') or timezone.localdate()
    cost.description = (data.get('description') or '').strip()[:255]
    cost.reference = (data.get('reference') or '').strip()[:80]
    cost.gst_amount = _num(data.get('gst_amount') or 0, 'the GST', False)
    cost.production_hours = _num(data.get('production_hours'), 'the production hours')
    cost.non_production_hours = _num(data.get('non_production_hours'), 'the non-production hours')
    cost.weight_kg = _num(data.get('weight_kg'), 'the weight')
    _asset(company, cost, data)
    _received(company, cost, data)
    operations = _operations(company, data) if data.get('operations') is not None else None
    if operations:
        cost.production_hours = sum((o.production_hours for o in operations), ZERO)
        cost.non_production_hours = sum((o.non_production_hours for o in operations), ZERO)
    cost.save()
    if operations is not None:
        cost.operations.all().delete()
        for o in operations:
            o.cost = cost
        JobCostOperation.objects.bulk_create(operations)
    return cost


def _asset(company, cost, data):
    """Asset utilization: the tool or asset used, from Items, and whether it comes back.
    An update that leaves them out keeps them."""
    if cost.pk and 'item_id' not in data and 'returnable' not in data:
        return
    cost.item, cost.returnable = None, False
    if data.get('item_id'):
        cost.item = Item.objects.filter(company=company, pk=data['item_id']).first()
        if cost.item is None:
            raise JobError("Choose one of your items.")
    if cost.kind == JobCost.Kind.ASSET:
        cost.returnable = bool(data.get('returnable'))
        if not cost.description and cost.item:
            cost.description = cost.item.name[:255]


def _received(company, cost, data):
    """How a vendor's invoice came in (Settings → Names and sources). An update that leaves it out keeps it."""
    from organizations import naming
    if cost.pk and 'received_via_id' not in data and 'received_from' not in data:
        return
    try:
        cost.received_via = naming.channel_for(company, data.get('received_via_id'))
    except naming.NamingError as exc:
        raise JobError(str(exc))
    cost.received_from = ' '.join((data.get('received_from') or '').split())[:200]


def _operations(company, data):
    from production.models import Process
    rows = data.get('operations') or []
    if len(rows) > MAX_OPERATIONS:
        raise JobError(f"Up to {MAX_OPERATIONS} operations can be added to one invoice.")
    processes = {p.pk: p for p in Process.objects.filter(company=company, pk__in=[r.get('process_id') for r in rows])}
    out = []
    for n, row in enumerate(rows, start=1):
        process = processes.get(row.get('process_id'))
        if process is None:
            raise JobError(f"Operation {n}: choose one of your processes.")
        out.append(JobCostOperation(
            process=process, quantity=_num(row.get('quantity'), 'the quantity'),
            production_hours=_num(row.get('production_hours') or 0, 'the production hours', False),
            non_production_hours=_num(row.get('non_production_hours') or 0, 'the non-production hours', False)))
    return out


def attach_document(membership, job, cost, upload):
    """The vendor's invoice (PDF or scan) kept on its cost line."""
    from django.core.exceptions import ValidationError
    from core.validators import validate_upload
    _require(membership.company)
    _locked_job(job)
    try:
        validate_upload(upload)
    except ValidationError as exc:
        raise JobError(' '.join(exc.messages))
    if cost.document:
        cost.document.delete(save=False)
    cost.document, cost.document_name = upload, (upload.name or 'Invoice')[:255]
    cost.save(update_fields=['document', 'document_name'])
    return cost


def remove_document(membership, job, cost):
    _require(membership.company)
    _locked_job(job)
    if cost.document:
        cost.document.delete(save=False)
    cost.document, cost.document_name = '', ''
    cost.save(update_fields=['document', 'document_name'])
    return cost


# --- Processes (operations and their hourly rates) -------------------------------------------

def processes(company, active_only=False):
    from production.models import Process
    rows = Process.objects.filter(company=company)
    return rows.filter(is_active=True) if active_only else rows


def save_process(membership, process, data):
    from production.models import Process
    company = membership.company
    _require(company)
    name = ' '.join((data.get('name') or '').split())[:80]
    if not name:
        raise JobError("Name the process, e.g. CNC turning.")
    if Process.objects.filter(company=company, name__iexact=name).exclude(pk=process.pk).exists():
        raise JobError(f"You already have a process called {name}.")
    if process.pk is None and Process.objects.filter(company=company).count() >= MAX_PROCESSES:
        raise JobError(f"Up to {MAX_PROCESSES} processes can be kept.")
    process.company, process.name = company, name
    process.rate_per_hour = _num(data.get('rate_per_hour'), 'the rate per hour')
    if data.get('is_active') is not None:
        process.is_active = bool(data['is_active'])
    process.save()
    return process


@transaction.atomic
def delete_cost(membership, job, cost_id):
    _require(membership.company)
    job = _locked_job(job)
    cost = job.costs.filter(pk=cost_id).first()
    if cost is None:
        raise JobError("That cost isn't on this job.")
    cost.delete()


@transaction.atomic
def cancel_job(membership, job, reason):
    _require(membership.company)
    job = _locked_job(job)
    if not (reason or '').strip():
        raise JobError("Say why the job is cancelled.")
    job.status = Job.Status.CANCELLED
    job.notes = (job.notes + f"\nCancelled: {reason.strip()}").strip()
    job.save(update_fields=['status', 'notes'])
    return job


# --- Sales orders ---------------------------------------------------------------------------------

def _sales_order(company, sales_order_id):
    from sales.models import SalesOrder

    S = SalesOrder.Status
    order = (SalesOrder.objects.select_for_update(of=('self',)).select_related('customer')
             .filter(company=company, pk=sales_order_id).first())
    if order is None:
        raise JobError("Choose one of your sales orders.")
    if order.status in (S.DRAFT, S.PENDING_APPROVAL, S.CANCELLED):
        raise JobError(f"{order.number} isn't confirmed; a job is for a confirmed order.")
    return order


def _status_for(order):
    S = order.Status
    if order.status in (S.DISPATCHED, S.CLOSED):
        return Job.Status.COMPLETED
    if order.status == S.PARTIALLY_DISPATCHED:
        return Job.Status.IN_PROGRESS
    return Job.Status.OPEN


def _copy_lines(job, order):
    JobLine.objects.bulk_create([
        JobLine(job=job, item=l.item, description=(l.description or l.item.name)[:255], quantity=l.quantity,
                unit_price=l.rate, fulfilled_quantity=l.dispatched_quantity)
        for l in order.lines.select_related('item')])


@transaction.atomic
def from_sales_order(membership, sales_order_id):
    """A job for a confirmed sales order: its customer, PO number, dates and lines."""
    company = membership.company
    _require(company)
    order = _sales_order(company, sales_order_id)
    if Job.objects.filter(sales_order=order).exists():
        raise JobError(f"{order.number} already has a job.")
    return _create_for(order, membership.user)


def _create_for(order, user):
    customer = order.customer
    job = Job.objects.create(
        company=order.company, number=next_number(order.company, 'erp_job', 'JOB', order.order_date), sales_order=order,
        title=f"{order.number} for {customer.name or customer.legal_name}"[:200], customer=customer,
        customer_po_number=order.customer_po_number, order_date=order.order_date, due_date=order.delivery_date,
        status=_status_for(order), created_by=user)
    _copy_lines(job, order)
    return job


def open_for_order(order, user):
    """Every customer PO gets its job: called when a sales order is
    confirmed, so its costs and margin can be kept from day one. Only on
    plans with job costing; an order that already has a job keeps it.
    Call inside the transaction that confirms the order."""
    if not available(order.company) or Job.objects.filter(sales_order=order).exists():
        return None
    return _create_for(order, user)


def close_for_cancelled_order(order, reason):
    """A cancelled sales order's job is cancelled too, unless costs were
    already charged to it (then someone has to decide what happens to them)."""
    job = Job.objects.select_for_update().filter(sales_order=order).first()
    if job is None or job.status == Job.Status.CANCELLED or job.costs.exists():
        return None
    job.status = Job.Status.CANCELLED
    job.notes = (job.notes + f"\nCancelled with {order.number}" + (f": {reason}" if reason else '.')).strip()
    job.save(update_fields=['status', 'notes'])
    return job


@transaction.atomic
def set_status(membership, job, status):
    """The project status (open, in progress, on hold, ready to dispatch,
    completed). Cancelling has its own action, with a reason."""
    _require(membership.company)
    job = _locked_job(job)
    if status not in Job.Status.values or status == Job.Status.CANCELLED:
        raise JobError("Choose open, in progress, on hold, ready to dispatch or completed.")
    job.status = status
    job.save(update_fields=['status'])
    return job


@transaction.atomic
def link_sales_order(membership, job, sales_order_id):
    """Links a job to its sales order (or unlinks it, with None). A job
    without lines takes the order's."""
    company = membership.company
    _require(company)
    job = _locked_job(job)
    if not sales_order_id:
        job.sales_order = None
        job.save(update_fields=['sales_order'])
        return job
    order = _sales_order(company, sales_order_id)
    if Job.objects.filter(sales_order=order).exclude(pk=job.pk).exists():
        raise JobError(f"{order.number} already has a job.")
    if job.customer_id and job.customer_id != order.customer_id:
        raise JobError(f"{order.number} is for another customer.")
    job.sales_order, job.customer = order, order.customer
    job.customer_po_number = job.customer_po_number or order.customer_po_number
    job.save(update_fields=['sales_order', 'customer', 'customer_po_number'])
    if not job.lines.exists():
        _copy_lines(job, order)
    return job


# --- The cost sheet -----------------------------------------------------------------------------

def _money(value):
    return Decimal(value).quantize(CENT, rounding=ROUND_HALF_UP)


def figures(jobs):
    """{job id: cost sheet} for `jobs`, in a fixed number of queries."""
    from adjustments.models import CreditDebitNote
    from adjustments.services import adjustments_for
    from production.costing import actuals
    from production.models import BomComponent, ProductionEntry, WorkOrder
    from purchase.models import PurchaseBill
    from sales.models import SalesInvoice, SalesOrderLine

    jobs = list(jobs)
    ids = [j.pk for j in jobs]
    if not ids:
        return {}
    lines, costs = defaultdict(list), defaultdict(list)
    for l in JobLine.objects.filter(job_id__in=ids):
        lines[l.job_id].append(l)
    for c in JobCost.objects.filter(job_id__in=ids):
        costs[c.job_id].append(c)

    # Production.
    orders = list(WorkOrder.objects.filter(job_id__in=ids).exclude(status=WorkOrder.Status.CANCELLED)
                  .select_related('item').order_by('created_at', 'id'))
    components = defaultdict(set)  # bom id: component item ids
    for bom_id, item_id in BomComponent.objects.filter(bom_id__in={o.bom_id for o in orders}).values_list('bom_id', 'item_id'):
        components[bom_id].add(item_id)
    entries = defaultdict(list)
    consumed = defaultdict(lambda: defaultdict(lambda: ZERO))  # job: item: value used
    for e in (ProductionEntry.objects.filter(work_order__in=orders, status=ProductionEntry.Status.POSTED)
              .prefetch_related('consumption')):
        entries[e.work_order_id].append(e)
    orders_by_job = defaultdict(list)
    for o in orders:
        orders_by_job[o.job_id].append(o)
        for e in entries[o.pk]:
            for used in e.consumption.all():
                consumed[o.job_id][used.item_id] += used.quantity * used.rate

    # Bills against the job's purchase orders, and their notes.
    bills = defaultdict(list)
    all_bills = list(PurchaseBill.objects.filter(order__job_id__in=ids, status=PurchaseBill.Status.POSTED)
                     .select_related('supplier', 'order').prefetch_related('lines__item').order_by('invoice_date', 'id'))
    for b in all_bills:
        bills[b.order.job_id].append(b)
    bill_notes = adjustments_for(CreditDebitNote.Side.PURCHASE, [b.pk for b in all_bills])

    # The linked sales orders: dispatched and invoiced.
    order_ids = [j.sales_order_id for j in jobs if j.sales_order_id]
    dispatched = defaultdict(lambda: ZERO)
    for l in SalesOrderLine.objects.filter(order_id__in=order_ids):
        dispatched[l.order_id] += l.dispatched_quantity * l.rate
    invoices = list(SalesInvoice.objects.filter(order_id__in=order_ids, status=SalesInvoice.Status.POSTED))
    invoice_notes = adjustments_for(CreditDebitNote.Side.SALES, [i.pk for i in invoices])
    invoiced = defaultdict(lambda: ZERO)
    for i in invoices:
        debit, credit = invoice_notes.get(i.pk, (ZERO, ZERO))
        ratio = (i.taxable_value / i.total) if i.total else Decimal('1')
        invoiced[i.order_id] += i.taxable_value + (debit - credit) * ratio
    # Freight paid on the orders' dispatches counts as an other expense.
    from django.db.models import Sum
    from sales.models import Dispatch
    freight = dict(Dispatch.objects.filter(order_id__in=order_ids).values('order_id').annotate(f=Sum('freight_amount'))
                   .values_list('order_id', 'f'))

    out = {}
    for job in jobs:
        value = _money(sum((l.value for l in lines[job.pk]), ZERO))
        by_kind = defaultdict(lambda: ZERO)
        hours = ZERO
        for c in costs[job.pk]:
            by_kind[c.kind] += c.amount
            hours += c.production_hours or ZERO
        if job.sales_order_id:
            by_kind['other'] += freight.get(job.sales_order_id) or ZERO

        mine = orders_by_job[job.pk]
        # A sub-assembly order's output is used by another of the job's orders: counted there.
        used_inside = set().union(*(components[o.bom_id] for o in mine)) if mine else set()
        per_order, counted = [], []
        for o in mine:
            a = actuals(entries[o.pk])
            inside = o.item_id in used_inside
            per_order.append((o, a, not inside))
            if not inside:
                counted.extend(entries[o.pk])
        made = actuals(counted)
        by_kind['production'] = made['total']
        hours += made['labour_hours']

        # Bills: a stock line gives way to production as production uses that item.
        left = dict(consumed[job.pk])
        job_bills = []
        for b in bills[job.pk]:
            left_out = ZERO
            for l in b.lines.all():
                if l.item.tracks_stock and left.get(l.item_id, ZERO) > 0:
                    take = min(l.taxable_value, left[l.item_id])
                    left[l.item_id] -= take
                    left_out += take
            left_out = _money(left_out)
            share = ((b.taxable_value - left_out) / b.taxable_value) if b.taxable_value else Decimal('1')
            debit, credit = bill_notes.get(b.pk, (ZERO, ZERO))
            ratio = (b.taxable_value / b.total) if b.total else Decimal('1')  # notes are with GST
            job_bills.append((b, _money(b.taxable_value - left_out + (debit - credit) * ratio * share), left_out))
        by_kind['vendor'] += sum((v for _b, v, _s in job_bills), ZERO)

        cost = sum(by_kind.values(), ZERO)
        if job.sales_order_id:
            delivered, billed = _money(dispatched[job.sales_order_id]), _money(invoiced[job.sales_order_id])
        else:
            delivered, billed = _money(sum((l.fulfilled_quantity * l.unit_price for l in lines[job.pk]), ZERO)), ZERO
        margin = value - cost
        out[job.pk] = {
            'value': value, 'delivered_value': delivered, 'invoiced': billed,
            'costs': {k: by_kind.get(k, ZERO) for k in COST_KINDS}, 'cost': cost,
            'margin': margin, 'margin_percent': (margin * 100 / value).quantize(CENT) if value else None,
            'production_hours': hours, 'bills': job_bills, 'production': made, 'work_orders': per_order,
        }
    return out


def sheet(job):
    return figures([job])[job.pk]


# --- Profitability ------------------------------------------------------------------------------

def report(company, start, end, customer_id=None):
    """Jobs ordered between start and end (not cancelled), with totals by
    customer and by month. Past REPORT_LIMIT jobs it stops and says so."""
    jobs = list(Job.objects.filter(company=company, order_date__gte=start, order_date__lte=end)
                .exclude(status=Job.Status.CANCELLED).select_related('customer').order_by('order_date', 'id')
                .filter(**({'customer_id': customer_id} if customer_id else {}))[:REPORT_LIMIT + 1])
    truncated = len(jobs) > REPORT_LIMIT
    jobs = jobs[:REPORT_LIMIT]
    sheets = figures(jobs)
    rows, customers, months = [], {}, {}

    def add(group, key, label, sh):
        g = group.setdefault(key, {'key': key, 'label': label, 'jobs': 0, 'value': ZERO, 'cost': ZERO})
        g['jobs'] += 1
        g['value'] += sh['value']
        g['cost'] += sh['cost']

    for job in jobs:
        sh = sheets[job.pk]
        rows.append((job, sh))
        name = (job.customer.name or job.customer.legal_name) if job.customer_id else 'No customer set'
        add(customers, str(job.customer_id or ''), name, sh)
        add(months, job.order_date.strftime('%Y-%m'), job.order_date.strftime('%b %Y'), sh)

    def finish(groups):
        for g in groups:
            g['margin'] = g['value'] - g['cost']
            g['margin_percent'] = (g['margin'] * 100 / g['value']).quantize(CENT) if g['value'] else None
        return groups

    total = {'key': '', 'label': 'All jobs', 'jobs': len(rows), 'value': sum((sh['value'] for _j, sh in rows), ZERO),
             'cost': sum((sh['cost'] for _j, sh in rows), ZERO)}
    return {
        'jobs': rows, 'truncated': truncated,
        'by_customer': finish(sorted(customers.values(), key=lambda g: g['value'], reverse=True)),
        'by_month': finish(sorted(months.values(), key=lambda g: g['key'])),
        'total': finish([total])[0],
    }
