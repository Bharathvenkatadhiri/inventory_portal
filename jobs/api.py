"""/api/v1 endpoints for job costing. Needs job.manage (Growth and Pro)."""
from datetime import date
from decimal import Decimal
from typing import List, Optional

from django.http import FileResponse
from django.shortcuts import get_object_or_404
from ninja import File, Router, Schema
from ninja.files import UploadedFile
from ninja.errors import HttpError

from organizations.app_api import membership_for

from . import services
from .models import Job, JobCost

router = Router(tags=['jobs'])


def _run(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except services.JobError as exc:
        raise HttpError(400, str(exc))


def _member(request, write=False):
    return membership_for(request, 'job.manage', write=write)


class JobLineIn(Schema):
    id: Optional[int] = None  # an existing line, kept (with the costs charged to it)
    item_id: Optional[int] = None
    description: str = ''
    quantity: Decimal = Decimal('0')
    unit_price: Decimal = Decimal('0')
    fulfilled_quantity: Decimal = Decimal('0')
    material_kg: Optional[Decimal] = None


class JobIn(Schema):
    title: str
    customer_id: Optional[int] = None
    customer_po_number: str = ''
    order_date: Optional[date] = None
    due_date: Optional[date] = None
    status: str = ''
    notes: str = ''
    lines: List[JobLineIn] = []


class JobLineOut(Schema):
    id: int
    item_id: Optional[int]
    item_code: str
    description: str
    quantity: Decimal
    unit_price: Decimal
    value: Decimal
    fulfilled_quantity: Decimal
    material_kg: Optional[Decimal]


class JobCostOut(Schema):
    id: int
    kind: str
    kind_label: str
    cost_date: date
    vendor: str
    line_id: Optional[int]
    description: str
    reference: str
    amount: Decimal
    gst_amount: Decimal
    production_hours: Optional[Decimal]
    non_production_hours: Optional[Decimal]
    weight_kg: Optional[Decimal]
    source: str
    item_id: Optional[int]  # the tool or asset used (asset utilization)
    item: str
    returnable: bool
    received_via_id: Optional[int]
    received_via: str
    received_from: str
    document_name: str
    document_url: str
    operations: List['JobCostOperationOut']


class JobCostOperationOut(Schema):
    id: int
    process_id: int
    process: str
    quantity: Optional[Decimal]
    production_hours: Decimal
    non_production_hours: Decimal


JobCostOut.model_rebuild()


class JobChallanOut(Schema):
    id: int
    number: str
    challan_date: date
    job_worker: str
    process: str
    status: str
    status_label: str
    value: Decimal  # the goods sent, at cost


class JobBillOut(Schema):
    bill_id: int
    number: str
    supplier: str
    supplier_invoice_number: str
    purchase_order: str
    invoice_date: date
    amount: Decimal
    # Stock items on the bill left out because they're costed as production uses them.
    into_stock: Decimal


class JobWorkOrderOut(Schema):
    id: int
    number: str
    item_code: str
    item_name: str
    quantity: Decimal
    status: str
    status_label: str
    good: Decimal
    rejected: Decimal
    cost: Decimal
    # False for a sub-assembly order another of the job's orders uses: its cost is counted there.
    counted: bool


class JobProductionOut(Schema):
    material: Decimal
    labour: Decimal
    machine: Decimal
    overhead: Decimal
    scrap: Decimal
    total: Decimal
    machine_hours: Decimal


class JobCostsByKindOut(Schema):
    vendor: Decimal
    material: Decimal
    labour: Decimal
    asset: Decimal
    other: Decimal
    production: Decimal


class JobSummaryOut(Schema):
    id: int
    number: str
    title: str
    sales_order_id: Optional[int]
    customer: str
    customer_po_number: str
    order_date: date
    due_date: Optional[date]
    status: str
    status_label: str
    value: Decimal
    cost: Decimal
    margin: Decimal
    margin_percent: Optional[Decimal]


class JobOut(JobSummaryOut):
    customer_id: Optional[int]
    notes: str
    source: str
    sales_order_id: Optional[int]
    sales_order_number: str
    delivered_value: Decimal
    invoiced: Decimal
    production_hours: Decimal
    costs_by_kind: JobCostsByKindOut
    lines: List[JobLineOut]
    costs: List[JobCostOut]
    bills: List[JobBillOut]
    production: JobProductionOut
    work_orders: List[JobWorkOrderOut]
    challans: List[JobChallanOut]  # job work challans for the job (Delivery challans on the sales order)


def _party(c):
    return (c.name or c.legal_name) if c else ''


def _summary(job, sh):
    return {'id': job.pk, 'number': job.number, 'title': job.title, 'sales_order_id': job.sales_order_id,
            'customer': _party(job.customer),
            'customer_po_number': job.customer_po_number, 'order_date': job.order_date, 'due_date': job.due_date,
            'status': job.status, 'status_label': job.get_status_display(), 'value': sh['value'], 'cost': sh['cost'],
            'margin': sh['margin'], 'margin_percent': sh['margin_percent']}


def _job_out(job):
    sh = services.sheet(job)
    return {
        **_summary(job, sh), 'customer_id': job.customer_id, 'notes': job.notes, 'source': job.source,
        'sales_order_id': job.sales_order_id, 'sales_order_number': job.sales_order.number if job.sales_order_id else '',
        'delivered_value': sh['delivered_value'], 'invoiced': sh['invoiced'], 'production_hours': sh['production_hours'],
        'costs_by_kind': sh['costs'],
        'lines': [{'id': l.pk, 'item_id': l.item_id, 'item_code': l.item.code if l.item_id else '', 'description': l.description,
                   'quantity': l.quantity, 'unit_price': l.unit_price, 'value': l.value, 'fulfilled_quantity': l.fulfilled_quantity,
                   'material_kg': l.material_kg} for l in job.lines.select_related('item')],
        'costs': [_cost_out(job, c) for c in job.costs.select_related('vendor', 'item', 'received_via')
                  .prefetch_related('operations__process')],
        'challans': challans_out(job),
        'bills': [{'bill_id': b.pk, 'number': b.number, 'supplier': _party(b.supplier), 'supplier_invoice_number': b.supplier_invoice_number,
                   'purchase_order': b.order.number, 'invoice_date': b.invoice_date, 'amount': amount, 'into_stock': left_out}
                  for b, amount, left_out in sh['bills']],
        'production': {k: sh['production'][k] for k in ('material', 'labour', 'machine', 'overhead', 'scrap', 'total', 'machine_hours')},
        'work_orders': [{'id': wo.pk, 'number': wo.number, 'item_code': wo.item.code, 'item_name': wo.item.name, 'quantity': wo.quantity,
                         'status': wo.status, 'status_label': wo.get_status_display(), 'good': a['good'], 'rejected': a['rejected'],
                         'cost': a['total'], 'counted': counted} for wo, a, counted in sh['work_orders']],
    }


def _cost_out(job, c):
    return {'id': c.pk, 'kind': c.kind, 'kind_label': c.get_kind_display(), 'cost_date': c.cost_date, 'vendor': _party(c.vendor),
            'line_id': c.line_id, 'description': c.description, 'reference': c.reference, 'amount': c.amount,
            'gst_amount': c.gst_amount, 'production_hours': c.production_hours, 'non_production_hours': c.non_production_hours,
            'weight_kg': c.weight_kg, 'source': c.source,
            'item_id': c.item_id, 'item': f"{c.item.code} · {c.item.name}" if c.item_id else '', 'returnable': c.returnable,
            'received_via_id': c.received_via_id, 'received_via': c.received_via.name if c.received_via_id else '',
            'received_from': c.received_from, 'document_name': c.document_name if c.document else '',
            'document_url': f"/api/v1/jobs/{job.pk}/costs/{c.pk}/document" if c.document else '',
            'operations': [{'id': o.pk, 'process_id': o.process_id, 'process': o.process.name, 'quantity': o.quantity,
                            'production_hours': o.production_hours, 'non_production_hours': o.non_production_hours}
                           for o in c.operations.all()]}


def challans_out(job):
    from django.db.models import F, Sum
    rows = (job.challans.select_related('job_worker').annotate(value=Sum(F('lines__quantity') * F('lines__rate')))
            .order_by('-challan_date', '-id'))
    return [{'id': c.pk, 'number': c.number, 'challan_date': c.challan_date, 'job_worker': _party(c.job_worker),
             'process': c.process, 'status': c.status, 'status_label': c.get_status_display(),
             'value': (c.value or Decimal('0')).quantize(Decimal('0.01'))} for c in rows]


def _job(membership, job_id):
    return get_object_or_404(Job.objects.select_related('customer', 'sales_order'), pk=job_id, company=membership.company)


@router.get('/jobs', response=List[JobSummaryOut])
def list_jobs(request, status: str = ''):
    """Jobs with their value, cost so far and margin."""
    membership = _member(request)
    jobs = Job.objects.filter(company=membership.company).select_related('customer')
    if status:
        jobs = jobs.filter(status=status)
    jobs = list(jobs[:500])
    sheets = services.figures(jobs)
    return [_summary(j, sheets[j.pk]) for j in jobs]


class JobGroupOut(Schema):
    key: str
    label: str
    jobs: int
    value: Decimal
    cost: Decimal
    margin: Decimal
    margin_percent: Optional[Decimal]


class JobReportOut(Schema):
    start: date
    end: date
    jobs: List[JobSummaryOut]
    by_customer: List[JobGroupOut]
    by_month: List[JobGroupOut]
    total: JobGroupOut
    # More jobs than the report covers (services.REPORT_LIMIT): narrow the period.
    truncated: bool


def _period(start, end):
    from django.utils import timezone

    end = end or timezone.localdate()
    start = start or end.replace(month=4, day=1, year=end.year if end.month >= 4 else end.year - 1)  # the financial year
    if start > end:
        raise HttpError(400, "The start date is after the end date.")
    return start, end


@router.get('/jobs/report', response=JobReportOut)
def job_report(request, start: Optional[date] = None, end: Optional[date] = None, customer_id: Optional[int] = None):
    """Profitability of jobs ordered in the period (default: this financial year), by customer and by month."""
    membership = _member(request)
    start, end = _period(start, end)
    r = services.report(membership.company, start, end, customer_id)
    return {'start': start, 'end': end, 'jobs': [_summary(j, sh) for j, sh in r['jobs']],
            'by_customer': r['by_customer'], 'by_month': r['by_month'], 'total': r['total'], 'truncated': r['truncated']}


@router.get('/jobs/report.csv')
def job_report_csv(request, start: Optional[date] = None, end: Optional[date] = None, customer_id: Optional[int] = None):
    """The same, one row per job, for a spreadsheet."""
    import csv
    import io

    from django.http import HttpResponse

    membership = _member(request)
    start, end = _period(start, end)
    r = services.report(membership.company, start, end, customer_id)
    out = io.StringIO()
    writer = csv.writer(out)
    kinds = services.COST_KINDS
    writer.writerow(['Job', 'Title', 'Customer', 'Customer PO', 'Order date', 'Due', 'Status', 'Value']
                    + [f"Cost: {k}" for k in kinds] + ['Cost', 'Margin', 'Margin %'])

    def cell(text):
        text = str(text)
        return "'" + text if text[:1] in ('=', '+', '-', '@') else text  # not a formula in Excel

    for job, sh in r['jobs']:
        writer.writerow([job.number, cell(job.title), cell(_party(job.customer)), cell(job.customer_po_number), job.order_date,
                         job.due_date or '', job.get_status_display(), sh['value']] + [sh['costs'][k] for k in kinds]
                        + [sh['cost'], sh['margin'], sh['margin_percent'] if sh['margin_percent'] is not None else ''])
    response = HttpResponse(out.getvalue(), content_type='text/csv')
    response['Content-Disposition'] = f'attachment; filename="jobs-{start}-to-{end}.csv"'
    return response


class JobFromSalesOrderIn(Schema):
    sales_order_id: int


@router.post('/jobs/from-sales-order', response=JobOut)
def job_from_sales_order(request, payload: JobFromSalesOrderIn):
    """A job for a confirmed sales order, with its customer, dates and lines."""
    membership = _member(request, write=True)
    job = _run(services.from_sales_order, membership, payload.sales_order_id)
    return _job_out(_job(membership, job.pk))


class JobSalesOrderIn(Schema):
    sales_order_id: Optional[int] = None


@router.post('/jobs/{job_id}/sales-order', response=JobOut)
def link_sales_order(request, job_id: int, payload: JobSalesOrderIn):
    """Links the job to its sales order, or unlinks it (no sales_order_id)."""
    membership = _member(request, write=True)
    job = _run(services.link_sales_order, membership, _job(membership, job_id), payload.sales_order_id)
    return _job_out(_job(membership, job.pk))


@router.get('/jobs/{job_id}', response=JobOut)
def get_job(request, job_id: int):
    return _job_out(_job(_member(request), job_id))


@router.post('/jobs', response=JobOut)
def create_job(request, payload: JobIn):
    membership = _member(request, write=True)
    job = _run(services.save_job, membership, Job(), payload.dict())
    return _job_out(_job(membership, job.pk))


@router.put('/jobs/{job_id}', response=JobOut)
def update_job(request, job_id: int, payload: JobIn):
    membership = _member(request, write=True)
    job = _run(services.save_job, membership, _job(membership, job_id), payload.dict())
    return _job_out(_job(membership, job.pk))


class JobReasonIn(Schema):
    reason: str = ''


class JobStatusIn(Schema):
    status: str


@router.post('/jobs/{job_id}/status', response=JobOut)
def set_job_status(request, job_id: int, payload: JobStatusIn):
    membership = _member(request, write=True)
    job = _run(services.set_status, membership, _job(membership, job_id), payload.status)
    return _job_out(_job(membership, job.pk))


@router.post('/jobs/{job_id}/cancel', response=JobOut)
def cancel_job(request, job_id: int, payload: JobReasonIn):
    membership = _member(request, write=True)
    job = _run(services.cancel_job, membership, _job(membership, job_id), payload.reason)
    return _job_out(_job(membership, job.pk))


class JobCostIn(Schema):
    kind: str
    amount: Decimal
    cost_date: Optional[date] = None
    vendor_id: Optional[int] = None
    line_id: Optional[int] = None
    description: str = ''
    reference: str = ''
    gst_amount: Decimal = Decimal('0')
    production_hours: Optional[Decimal] = None
    non_production_hours: Optional[Decimal] = None
    weight_kg: Optional[Decimal] = None
    item_id: Optional[int] = None  # asset utilization: the tool or asset from Items
    returnable: bool = False
    received_via_id: Optional[int] = None  # how a vendor's invoice came in
    received_from: str = ''
    # The operations done (vendor work); their hours become the cost's. Left out: kept as they are.
    operations: Optional[List['JobCostOperationIn']] = None


class JobCostOperationIn(Schema):
    process_id: int
    quantity: Optional[Decimal] = None
    production_hours: Decimal = Decimal('0')
    non_production_hours: Decimal = Decimal('0')


JobCostIn.model_rebuild()


@router.post('/jobs/{job_id}/costs', response=JobOut)
def add_cost(request, job_id: int, payload: JobCostIn):
    membership = _member(request, write=True)
    job = _job(membership, job_id)
    _run(services.add_cost, membership, job, payload.dict())
    return _job_out(_job(membership, job_id))


@router.put('/jobs/{job_id}/costs/{cost_id}', response=JobOut)
def update_cost(request, job_id: int, cost_id: int, payload: JobCostIn):
    membership = _member(request, write=True)
    job = _job(membership, job_id)
    cost = get_object_or_404(JobCost, pk=cost_id, job=job)
    # Fields left out keep their values (older clients don't send the newer ones).
    _run(services.add_cost, membership, job, payload.dict(exclude_unset=True), cost)
    return _job_out(_job(membership, job_id))


def _cost(job, cost_id):
    return get_object_or_404(JobCost, pk=cost_id, job=job)


@router.post('/jobs/{job_id}/costs/{cost_id}/document', response=JobOut)
def attach_cost_document(request, job_id: int, cost_id: int, file: UploadedFile = File(...)):
    """The vendor's invoice, as it came in."""
    membership = _member(request, write=True)
    job = _job(membership, job_id)
    _run(services.attach_document, membership, job, _cost(job, cost_id), file)
    return _job_out(_job(membership, job_id))


@router.delete('/jobs/{job_id}/costs/{cost_id}/document', response=JobOut)
def remove_cost_document(request, job_id: int, cost_id: int):
    membership = _member(request, write=True)
    job = _job(membership, job_id)
    _run(services.remove_document, membership, job, _cost(job, cost_id))
    return _job_out(_job(membership, job_id))


@router.get('/jobs/{job_id}/costs/{cost_id}/document')
def download_cost_document(request, job_id: int, cost_id: int):
    membership = _member(request)
    cost = _cost(_job(membership, job_id), cost_id)
    if not cost.document:
        raise HttpError(404, "No invoice is attached.")
    return FileResponse(cost.document.open('rb'), as_attachment=True, filename=cost.document_name or 'Invoice')


# --- Processes --------------------------------------------------------------------------------

class ProcessIn(Schema):
    name: str
    rate_per_hour: Optional[Decimal] = None
    is_active: Optional[bool] = None


class ProcessOut(Schema):
    id: int
    name: str
    rate_per_hour: Optional[Decimal]
    is_active: bool


def _process_out(p):
    return {'id': p.pk, 'name': p.name, 'rate_per_hour': p.rate_per_hour, 'is_active': p.is_active}


@router.get('/processes', response=List[ProcessOut])
def list_processes(request, active: bool = False):
    """Operations (turning, grinding, plating...) and their hourly rates."""
    membership = membership_for(request)
    return [_process_out(p) for p in services.processes(membership.company, active_only=active)]


@router.post('/processes', response=ProcessOut)
def add_process(request, payload: ProcessIn):
    from production.models import Process
    membership = _member(request, write=True)
    return _process_out(_run(services.save_process, membership, Process(), payload.dict()))


@router.put('/processes/{process_id}', response=ProcessOut)
def update_process(request, process_id: int, payload: ProcessIn):
    from production.models import Process
    membership = _member(request, write=True)
    process = get_object_or_404(Process, pk=process_id, company=membership.company)
    return _process_out(_run(services.save_process, membership, process, payload.dict()))


@router.delete('/jobs/{job_id}/costs/{cost_id}', response=JobOut)
def delete_cost(request, job_id: int, cost_id: int):
    membership = _member(request, write=True)
    _run(services.delete_cost, membership, _job(membership, job_id), cost_id)
    return _job_out(_job(membership, job_id))
