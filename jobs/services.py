"""Job costing (Growth and Pro: production costing).

A job is a customer's order for parts, worth the sum of its lines. Its
cost is everything charged to it:

- cost lines entered by hand or imported (vendor work, material, own
  labour, assets and tooling, other), and
- posted bills from suppliers against purchase orders raised for the job
  (PurchaseOrder.job), less their credit notes.

Margin is value less cost, all before GST. A job can be linked to the
sales order it was confirmed as; then what's been invoiced on that order
shows too.
"""
from collections import defaultdict
from decimal import ROUND_HALF_UP, Decimal

from django.db import transaction
from django.utils import timezone

from accounts.models import Company
from inventory.models import Item
from plans import erp
from purchase.services import _decimal, next_number

from .models import Job, JobCost, JobLine

ZERO = Decimal('0')
CENT = Decimal('0.01')
MAX_LINES = 200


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


@transaction.atomic
def save_job(membership, job, data):
    company = membership.company
    _require(company)
    if job.pk:
        job = Job.objects.select_for_update().get(pk=job.pk)
        if job.status == Job.Status.CANCELLED:
            raise JobError("This job is cancelled.")
    title = (data.get('title') or '').strip()[:200]
    if not title:
        raise JobError("Give the job a title, e.g. the customer's order or the part family.")
    customer = None
    if data.get('customer_id'):
        customer = Company.objects.filter(pk=data['customer_id']).first()
        from organizations.models import BusinessRelationship
        if customer is None or not BusinessRelationship.objects.filter(supplier=company, buyer=customer).exists():
            raise JobError("Choose one of your customers.")
    rows = data.get('lines') or []
    if len(rows) > MAX_LINES:
        raise JobError(f"A job can have up to {MAX_LINES} lines.")
    lines = []
    for n, row in enumerate(rows, start=1):
        item = None
        if row.get('item_id'):
            item = Item.objects.filter(company=company, pk=row['item_id']).first()
            if item is None:
                raise JobError(f"Line {n}: choose one of your items.")
        description = (row.get('description') or (item.name if item else '')).strip()[:255]
        if not description:
            raise JobError(f"Line {n}: say what the part is.")
        lines.append(JobLine(item=item, description=description,
                             quantity=_num(row.get('quantity') or 0, 'the quantity', False),
                             unit_price=_num(row.get('unit_price') or 0, 'the unit price', False),
                             fulfilled_quantity=_num(row.get('fulfilled_quantity') or 0, 'the quantity delivered', False),
                             material_kg=_num(row.get('material_kg'), 'the material weight')))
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
    # Lines are replaced; costs charged to a line that goes stay on the job.
    job.lines.all().delete()
    for line in lines:
        line.job = job
    JobLine.objects.bulk_create(lines)
    return job


@transaction.atomic
def add_cost(membership, job, data, cost=None):
    company = membership.company
    _require(company)
    job = Job.objects.select_for_update().get(pk=job.pk)
    if job.status == Job.Status.CANCELLED:
        raise JobError("This job is cancelled.")
    kind = data.get('kind')
    if kind not in JobCost.Kind.values:
        raise JobError("Say what kind of cost it is.")
    amount = _num(data.get('amount'), 'the amount', False)
    if amount == 0:
        raise JobError("Enter the amount, before GST.")
    vendor = None
    if data.get('vendor_id'):
        from organizations.models import BusinessRelationship
        vendor = Company.objects.filter(pk=data['vendor_id']).first()
        if vendor is None or not BusinessRelationship.objects.filter(buyer=company, supplier=vendor).exists():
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
    cost.save()
    return cost


@transaction.atomic
def cancel_job(membership, job, reason):
    job = Job.objects.select_for_update().get(pk=job.pk)
    if not (reason or '').strip():
        raise JobError("Say why the job is cancelled.")
    job.status = Job.Status.CANCELLED
    job.notes = (job.notes + f"\nCancelled: {reason.strip()}").strip()
    job.save(update_fields=['status', 'notes'])
    return job


# --- The cost sheet -----------------------------------------------------------------------------

def bill_costs(job):
    """[(bill, taxable value net of the supplier's notes)] for posted bills against the job's POs."""
    from adjustments.models import CreditDebitNote
    from adjustments.services import adjustments_for
    from purchase.models import PurchaseBill

    bills = list(PurchaseBill.objects.filter(company=job.company, order__job=job, status=PurchaseBill.Status.POSTED)
                 .select_related('supplier', 'order'))
    notes = adjustments_for(CreditDebitNote.Side.PURCHASE, [b.pk for b in bills])
    out = []
    for b in bills:
        debit, credit = notes.get(b.pk, (ZERO, ZERO))
        # Notes are with GST; take their taxable part in the bill's proportion.
        ratio = (b.taxable_value / b.total) if b.total else Decimal('1')
        out.append((b, (b.taxable_value + (debit - credit) * ratio).quantize(CENT, rounding=ROUND_HALF_UP)))
    return out


def sheet(job):
    lines = list(job.lines.all())
    value = sum((l.value for l in lines), ZERO).quantize(CENT)
    delivered = sum((l.fulfilled_quantity * l.unit_price for l in lines), ZERO).quantize(CENT)
    by_kind = defaultdict(lambda: ZERO)
    hours = ZERO
    for c in job.costs.all():
        by_kind[c.kind] += c.amount
        hours += (c.production_hours or ZERO)
    bills = bill_costs(job)
    by_kind['vendor'] += sum((v for _b, v in bills), ZERO)
    cost = sum(by_kind.values(), ZERO)
    invoiced = ZERO
    if job.sales_order_id:
        invoiced = sum((i.taxable_value for i in job.sales_order.invoices.filter(status='posted')), ZERO)
    margin = value - cost
    return {
        'value': value, 'delivered_value': delivered, 'invoiced': invoiced,
        'costs': {k: by_kind.get(k, ZERO) for k in JobCost.Kind.values}, 'cost': cost,
        'margin': margin, 'margin_percent': (margin * 100 / value).quantize(CENT) if value else None,
        'production_hours': hours, 'bills': bills,
    }
