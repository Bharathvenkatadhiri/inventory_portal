"""/api/v1 endpoints for job costing. Needs job.manage (Growth and Pro)."""
from datetime import date
from decimal import Decimal
from typing import List, Optional

from django.shortcuts import get_object_or_404
from ninja import Router, Schema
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


class JobBillOut(Schema):
    bill_id: int
    number: str
    supplier: str
    supplier_invoice_number: str
    purchase_order: str
    invoice_date: date
    amount: Decimal


class JobCostsByKindOut(Schema):
    vendor: Decimal
    material: Decimal
    labour: Decimal
    asset: Decimal
    other: Decimal


class JobSummaryOut(Schema):
    id: int
    number: str
    title: str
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


def _party(c):
    return (c.name or c.legal_name) if c else ''


def _summary(job, sh):
    return {'id': job.pk, 'number': job.number, 'title': job.title, 'customer': _party(job.customer),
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
        'costs': [{'id': c.pk, 'kind': c.kind, 'kind_label': c.get_kind_display(), 'cost_date': c.cost_date, 'vendor': _party(c.vendor),
                   'line_id': c.line_id, 'description': c.description, 'reference': c.reference, 'amount': c.amount,
                   'gst_amount': c.gst_amount, 'production_hours': c.production_hours, 'non_production_hours': c.non_production_hours,
                   'weight_kg': c.weight_kg, 'source': c.source} for c in job.costs.select_related('vendor')],
        'bills': [{'bill_id': b.pk, 'number': b.number, 'supplier': _party(b.supplier), 'supplier_invoice_number': b.supplier_invoice_number,
                   'purchase_order': b.order.number, 'invoice_date': b.invoice_date, 'amount': amount} for b, amount in sh['bills']],
    }


def _job(membership, job_id):
    return get_object_or_404(Job.objects.select_related('customer', 'sales_order'), pk=job_id, company=membership.company)


@router.get('/jobs', response=List[JobSummaryOut])
def list_jobs(request, status: str = ''):
    """Jobs with their value, cost so far and margin."""
    membership = _member(request)
    jobs = Job.objects.filter(company=membership.company).select_related('customer', 'sales_order').prefetch_related('lines', 'costs')
    if status:
        jobs = jobs.filter(status=status)
    return [_summary(j, services.sheet(j)) for j in jobs[:500]]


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
    _run(services.add_cost, membership, job, payload.dict(), cost)
    return _job_out(_job(membership, job_id))


@router.delete('/jobs/{job_id}/costs/{cost_id}', response=JobOut)
def delete_cost(request, job_id: int, cost_id: int):
    membership = _member(request, write=True)
    job = _job(membership, job_id)
    get_object_or_404(JobCost, pk=cost_id, job=job).delete()
    return _job_out(_job(membership, job_id))
