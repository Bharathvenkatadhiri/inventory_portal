"""/api/v1 endpoints for machine maintenance. Plans and jobs need
maintenance.manage; reporting a breakdown needs breakdown.report (machine
operators have it). Pro plan."""
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any, List, Optional

from django.shortcuts import get_object_or_404
from django.utils import timezone
from ninja import Router, Schema
from ninja.errors import HttpError

from inventory.api import BatchPickIn
from organizations import access
from organizations.app_api import membership_for
from production.models import Machine
from purchase.api import _name, _writes_allowed

from . import services
from .models import MaintenanceJob, MaintenancePlan

router = Router(tags=['maintenance'])
Job = MaintenanceJob


def _run(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except services.MaintenanceError as exc:
        raise HttpError(400, str(exc))


def _manager(request, write=False):
    return membership_for(request, 'maintenance.manage', write=write)


# --- Plans ----------------------------------------------------------------------------------

class MaintenancePlanIn(Schema):
    machine_id: int
    name: str
    interval_days: Optional[int] = None
    interval_hours: Optional[Decimal] = None
    checklist: str = ''
    last_done_on: Optional[date] = None
    is_active: Optional[bool] = None


class MaintenancePlanOut(Schema):
    id: int
    machine_id: int
    machine: str
    name: str
    interval_days: Optional[int]
    interval_hours: Optional[Decimal]
    checklist: str
    last_done_on: Optional[date]
    is_active: bool
    # ok, due_soon, due or overdue
    state: str
    due_on: Optional[date]
    days_left: Optional[int]
    hours_left: Optional[Decimal]
    running_hours: Decimal
    open_job_id: Optional[int]


def _plan_out(plan):
    st = services.plan_status(plan)
    return {'id': plan.pk, 'machine_id': plan.machine_id, 'machine': str(plan.machine), 'name': plan.name,
            'interval_days': plan.interval_days, 'interval_hours': plan.interval_hours, 'checklist': plan.checklist,
            'last_done_on': plan.last_done_on, 'is_active': plan.is_active, 'state': st['state'], 'due_on': st['due_on'],
            'days_left': st['days_left'], 'hours_left': st['hours_left'], 'running_hours': st['running_hours'],
            'open_job_id': st['open_job'].pk if st['open_job'] else None}


@router.get('/maintenance/plans', response=List[MaintenancePlanOut])
def list_plans(request):
    company = _manager(request).company
    plans = MaintenancePlan.objects.filter(company=company).select_related('machine')
    rows = [_plan_out(p) for p in plans]
    order = {'overdue': 0, 'due': 1, 'due_soon': 2, 'ok': 3}
    return sorted(rows, key=lambda r: (not r['is_active'], order[r['state']], r['due_on'] or date.max))


@router.post('/maintenance/plans', response=MaintenancePlanOut)
def create_plan(request, payload: MaintenancePlanIn):
    membership = _manager(request, write=True)
    return _plan_out(_run(services.save_plan, membership, MaintenancePlan(), payload.dict()))


@router.put('/maintenance/plans/{plan_id}', response=MaintenancePlanOut)
def update_plan(request, plan_id: int, payload: MaintenancePlanIn):
    membership = _manager(request, write=True)
    plan = get_object_or_404(MaintenancePlan, pk=plan_id, company=membership.company)
    return _plan_out(_run(services.save_plan, membership, plan, payload.dict()))


@router.delete('/maintenance/plans/{plan_id}', response={204: None})
def delete_plan(request, plan_id: int):
    membership = _manager(request, write=True)
    get_object_or_404(MaintenancePlan, pk=plan_id, company=membership.company).delete()
    return 204, None


# --- Jobs -----------------------------------------------------------------------------------

class SpareUseOut(Schema):
    item_code: str
    item_name: str
    unit: str
    quantity: Decimal
    rate: Decimal


class MaintenanceJobOut(Schema):
    id: int
    number: str
    machine_id: int
    machine: str
    plan_id: Optional[int]
    kind: str
    kind_label: str
    status: str
    status_label: str
    problem: str
    reported_at: datetime
    reported_by: str
    started_at: Optional[datetime]
    finished_at: Optional[datetime]
    downtime_hours: Decimal
    # For open breakdowns: how long the machine has been down so far.
    down_for_hours: Optional[Decimal]
    cause: str
    action_taken: str
    checklist_results: Any
    technician: str
    labour_cost: Decimal
    other_cost: Decimal
    spares_cost: Decimal
    total_cost: Decimal
    spares: List[SpareUseOut]
    cancel_reason: str
    can_manage: bool


def _job_out(j, membership):
    live = j.status in (Job.Status.OPEN, Job.Status.IN_PROGRESS)
    down = None
    if live and j.kind == Job.Kind.BREAKDOWN:
        down = (Decimal((timezone.now() - j.reported_at).total_seconds()) / 3600).quantize(Decimal('0.1'))
    return {
        'id': j.pk, 'number': j.number, 'machine_id': j.machine_id, 'machine': str(j.machine), 'plan_id': j.plan_id, 'kind': j.kind,
        'kind_label': j.get_kind_display(), 'status': j.status, 'status_label': j.get_status_display(), 'problem': j.problem,
        'reported_at': j.reported_at, 'reported_by': _name(j.reported_by), 'started_at': j.started_at, 'finished_at': j.finished_at,
        'downtime_hours': j.downtime_hours, 'down_for_hours': down, 'cause': j.cause, 'action_taken': j.action_taken,
        'checklist_results': j.checklist_results, 'technician': j.technician, 'labour_cost': j.labour_cost,
        'other_cost': j.other_cost, 'spares_cost': j.spares_cost, 'total_cost': j.total_cost,
        'spares': [{'item_code': s.item.code, 'item_name': s.item.name, 'unit': s.item.unit, 'quantity': s.quantity, 'rate': s.rate}
                   for s in j.spares.select_related('item')],
        'cancel_reason': j.cancel_reason,
        'can_manage': live and _writes_allowed(membership) and bool(access.check(membership, 'maintenance.manage')),
    }


def _job(membership, job_id):
    return get_object_or_404(Job.objects.select_related('machine', 'reported_by'), pk=job_id, company=membership.company)


def _viewer(request):
    membership = membership_for(request)
    if not (access.check(membership, 'maintenance.manage') or access.check(membership, 'breakdown.report')):
        raise HttpError(403, "Your role doesn't include this.")
    return membership


@router.get('/maintenance/jobs', response=List[MaintenanceJobOut])
def list_jobs(request, status: str = 'open', machine_id: Optional[int] = None):
    """Open jobs (status=open: open and in progress), or all."""
    membership = _viewer(request)
    jobs = Job.objects.filter(company=membership.company).select_related('machine', 'reported_by')
    if status == 'open':
        jobs = jobs.filter(status__in=[Job.Status.OPEN, Job.Status.IN_PROGRESS])
    if machine_id:
        jobs = jobs.filter(machine_id=machine_id)
    return [_job_out(j, membership) for j in jobs[:300]]


class BreakdownIn(Schema):
    machine_id: int
    problem: str
    reported_at: Optional[datetime] = None


@router.post('/maintenance/breakdowns', response=MaintenanceJobOut)
def report_breakdown(request, payload: BreakdownIn):
    membership = membership_for(request, 'breakdown.report', write=True)
    return _job_out(_run(services.report_breakdown, membership, payload.dict()), membership)


@router.post('/maintenance/plans/{plan_id}/job', response=MaintenanceJobOut)
def start_preventive(request, plan_id: int):
    membership = _manager(request, write=True)
    plan = get_object_or_404(MaintenancePlan, pk=plan_id, company=membership.company)
    return _job_out(_run(services.start_preventive, membership, plan), membership)


class JobStartIn(Schema):
    started_at: Optional[datetime] = None
    technician: str = ''


@router.post('/maintenance/jobs/{job_id}/start', response=MaintenanceJobOut)
def start_job(request, job_id: int, payload: JobStartIn):
    membership = _manager(request, write=True)
    return _job_out(_run(services.start, membership, _job(membership, job_id), payload.dict()), membership)


class SpareIn(Schema):
    item_id: int
    warehouse_id: int
    quantity: Decimal
    batches: List[BatchPickIn] = []


class JobCompleteIn(Schema):
    started_at: Optional[datetime] = None
    finished_at: Optional[datetime] = None
    cause: str = ''
    action_taken: str
    technician: str = ''
    checklist_results: List[Any] = []
    labour_cost: Decimal = Decimal('0')
    other_cost: Decimal = Decimal('0')
    spares: List[SpareIn] = []


@router.post('/maintenance/jobs/{job_id}/complete', response=MaintenanceJobOut)
def complete_job(request, job_id: int, payload: JobCompleteIn):
    membership = _manager(request, write=True)
    return _job_out(_run(services.complete, membership, _job(membership, job_id), payload.dict()), membership)


class JobCancelIn(Schema):
    reason: str = ''


@router.post('/maintenance/jobs/{job_id}/cancel', response=MaintenanceJobOut)
def cancel_job(request, job_id: int, payload: JobCancelIn):
    membership = _manager(request, write=True)
    return _job_out(_run(services.cancel, membership, _job(membership, job_id), payload.reason), membership)


# --- Machines -------------------------------------------------------------------------------

class MachineHealthOut(Schema):
    id: int
    code: str
    name: str
    down: bool
    down_since: Optional[datetime]
    running_hours: Decimal
    breakdowns: int
    preventive_jobs: int
    downtime_hours: Decimal
    mttr_hours: Optional[Decimal]
    mtbf_hours: Optional[Decimal]
    cost: Decimal


@router.get('/maintenance/machines', response=List[MachineHealthOut])
def machine_health(request, days: int = 90):
    """Each machine: down now or not, and its maintenance figures over the last `days`."""
    membership = _viewer(request)
    end = timezone.localdate()
    start = end - timedelta(days=max(1, min(days, 3650)))
    out = []
    for m in Machine.objects.filter(company=membership.company, is_active=True):
        broken = services.open_breakdown(m)
        stats = services.machine_stats(m, start, end)
        out.append({'id': m.pk, 'code': m.code, 'name': m.name, 'down': broken is not None,
                    'down_since': broken.reported_at if broken else None, **stats})
    return out
