"""Machine maintenance (Pro: MAINTENANCE_AUDIT).

- A preventive plan is due every `interval_days` since it was last done,
  or every `interval_hours` the machine has run since (running hours are
  the machine hours on posted production entries), whichever comes first.
  "Due soon" is within 7 days or the last 10% of the hours.
- A job is preventive (from a plan) or a breakdown. Anyone with
  breakdown.report (machine operators too) can report a breakdown; the
  machine counts as down from then until the job is done. Preventive
  downtime runs from when work starts.
- Completing a job records what was done, the checklist, and the spares
  used, which come out of stock at average cost (by batch where tracked);
  a preventive job resets its plan's clock.
- Per machine: breakdowns, downtime, MTTR (mean time to repair: downtime
  per breakdown) and MTBF (mean time between failures: running hours per
  breakdown), and maintenance cost.
"""
from datetime import timedelta
from decimal import ROUND_HALF_UP, Decimal

from django.db import transaction
from django.db.models import Sum
from django.utils import timezone

from inventory import batches
from inventory import services as inventory
from inventory.models import Item, StockEntry
from plans import erp
from production.models import Machine, ProductionEntry
from purchase.services import _decimal, next_number

from .models import MaintenanceJob, MaintenancePlan, SpareUse

ZERO = Decimal('0')
CENT = Decimal('0.01')
SOON_DAYS = 7
Job = MaintenanceJob


class MaintenanceError(Exception):
    """A change that isn't allowed; the message says why."""


def available(company):
    return erp.includes(company.erp_plan, erp.MAINTENANCE_AUDIT)


def _require(company):
    if not available(company):
        raise MaintenanceError("Machine maintenance is on the Pro plan.")


def running_hours(machine, until=None):
    entries = ProductionEntry.objects.filter(machine=machine, status=ProductionEntry.Status.POSTED)
    if until is not None:
        entries = entries.filter(entry_date__lte=until)
    return entries.aggregate(h=Sum('machine_hours'))['h'] or ZERO


def open_breakdown(machine):
    return Job.objects.filter(machine=machine, kind=Job.Kind.BREAKDOWN,
                              status__in=[Job.Status.OPEN, Job.Status.IN_PROGRESS]).order_by('reported_at').first()


# --- Plans -------------------------------------------------------------------------------------

def save_plan(membership, plan, data):
    company = membership.company
    _require(company)
    machine = Machine.objects.filter(company=company, pk=data.get('machine_id')).first()
    if machine is None:
        raise MaintenanceError("Choose the machine.")
    name = (data.get('name') or '').strip()[:100]
    if not name:
        raise MaintenanceError("Name the plan, e.g. 'Monthly lubrication'.")
    days = data.get('interval_days')
    hours = data.get('interval_hours')
    hours = _decimal(hours, 'the running hours') if hours not in (None, '') else None
    if days is not None and days <= 0:
        raise MaintenanceError("The interval in days must be more than 0.")
    if hours is not None and hours <= 0:
        raise MaintenanceError("The interval in running hours must be more than 0.")
    if not days and not hours:
        raise MaintenanceError("Say how often: every so many days, running hours, or both.")
    plan.company, plan.machine, plan.name = company, machine, name
    plan.interval_days, plan.interval_hours = days or None, hours
    plan.checklist = (data.get('checklist') or '').strip()
    if data.get('last_done_on'):
        plan.last_done_on = data['last_done_on']
        plan.last_done_hours = running_hours(machine, data['last_done_on'])
    elif plan.pk is None:
        plan.last_done_on, plan.last_done_hours = timezone.localdate(), running_hours(machine)
    if 'is_active' in data and data['is_active'] is not None:
        plan.is_active = bool(data['is_active'])
    plan.save()
    return plan


def plan_status(plan, today=None, hours_now=None):
    """{'due_on', 'hours_left', 'state': ok | due_soon | due | overdue, 'days_left', 'open_job'}"""
    today = today or timezone.localdate()
    hours_now = running_hours(plan.machine) if hours_now is None else hours_now
    due_on = plan.last_done_on + timedelta(days=plan.interval_days) if plan.interval_days and plan.last_done_on else None
    hours_left = plan.interval_hours - (hours_now - plan.last_done_hours) if plan.interval_hours else None
    days_left = (due_on - today).days if due_on else None
    if (days_left is not None and days_left < 0) or (hours_left is not None and hours_left < 0):
        state = 'overdue'
    elif (days_left is not None and days_left == 0) or (hours_left is not None and hours_left == 0):
        state = 'due'
    elif (days_left is not None and days_left <= SOON_DAYS) or (hours_left is not None and hours_left <= plan.interval_hours / 10):
        state = 'due_soon'
    else:
        state = 'ok'
    open_job = plan.jobs.filter(status__in=[Job.Status.OPEN, Job.Status.IN_PROGRESS]).first()
    return {'due_on': due_on, 'days_left': days_left, 'hours_left': hours_left, 'running_hours': hours_now,
            'state': state, 'open_job': open_job}


# --- Jobs --------------------------------------------------------------------------------------

def _number(company):
    return next_number(company, 'erp_mj', 'MJ', timezone.localdate())


@transaction.atomic
def report_breakdown(membership, data):
    """A machine has broken down: it's down from now (or the time given)."""
    company = membership.company
    _require(company)
    machine = Machine.objects.filter(company=company, pk=data.get('machine_id')).first()
    if machine is None:
        raise MaintenanceError("Choose the machine.")
    problem = (data.get('problem') or '').strip()[:300]
    if not problem:
        raise MaintenanceError("Say what's wrong, e.g. 'Spindle making noise, stopped'.")
    if open_breakdown(machine):
        raise MaintenanceError(f"{machine.code} already has a breakdown reported; add to that job instead.")
    when = data.get('reported_at') or timezone.now()
    if when > timezone.now():
        raise MaintenanceError("It can't break down in the future.")
    return Job.objects.create(company=company, number=_number(company), machine=machine, kind=Job.Kind.BREAKDOWN,
                              problem=problem, reported_at=when, reported_by=membership.user)


@transaction.atomic
def start_preventive(membership, plan):
    """Opens a job for a due plan."""
    company = membership.company
    _require(company)
    plan = MaintenancePlan.objects.select_for_update().get(pk=plan.pk)
    if plan.jobs.filter(status__in=[Job.Status.OPEN, Job.Status.IN_PROGRESS]).exists():
        raise MaintenanceError("There's already an open job for this plan.")
    return Job.objects.create(company=company, number=_number(company), machine=plan.machine, plan=plan, kind=Job.Kind.PREVENTIVE,
                              problem=plan.name, reported_at=timezone.now(), reported_by=membership.user,
                              checklist_results=[{'check': c, 'ok': None, 'note': ''} for c in plan.checks])


def _locked(job, *statuses):
    job = Job.objects.select_for_update(of=('self',)).select_related('machine', 'plan').get(pk=job.pk)
    if statuses and job.status not in statuses:
        raise MaintenanceError(f"This job is {job.get_status_display().lower()}.")
    return job


@transaction.atomic
def start(membership, job, data):
    job = _locked(job, Job.Status.OPEN)
    when = data.get('started_at') or timezone.now()
    if when < job.reported_at or when > timezone.now():
        raise MaintenanceError("Work can't start before the job was opened, or in the future.")
    job.status, job.started_at = Job.Status.IN_PROGRESS, when
    job.technician = (data.get('technician') or job.technician or '').strip()[:100]
    job.save(update_fields=['status', 'started_at', 'technician'])
    return job


@transaction.atomic
def complete(membership, job, data):
    """Closes a job: what was done, the checklist, costs, and spares out of stock."""
    company = membership.company
    job = _locked(job, Job.Status.OPEN, Job.Status.IN_PROGRESS)
    finished = data.get('finished_at') or timezone.now()
    started = data.get('started_at') or job.started_at or (job.reported_at if job.kind == Job.Kind.BREAKDOWN else finished)
    if finished > timezone.now():
        raise MaintenanceError("It can't finish in the future.")
    if started > finished or started < job.reported_at:
        raise MaintenanceError("Work has to start after the job was opened and before it finished.")
    action = (data.get('action_taken') or '').strip()
    if not action:
        raise MaintenanceError("Say what was done.")
    if job.kind == Job.Kind.BREAKDOWN and not (data.get('cause') or '').strip():
        raise MaintenanceError("Say what caused the breakdown; it's how repeat failures get spotted.")
    results = data.get('checklist_results') or job.checklist_results
    if job.kind == Job.Kind.PREVENTIVE and any(r.get('ok') is None for r in results):
        raise MaintenanceError("Tick or cross every check on the list.")
    labour = _decimal(data.get('labour_cost') or 0, 'the labour cost')
    other = _decimal(data.get('other_cost') or 0, 'the other cost')
    if labour < 0 or other < 0:
        raise MaintenanceError("Costs can't be negative.")

    spares_cost = ZERO
    for row in data.get('spares') or []:
        item = Item.objects.filter(company=company, pk=row.get('item_id')).first()
        if item is None or not item.tracks_stock:
            raise MaintenanceError("Spares must be items you keep in stock.")
        warehouse = inventory.store(company, row.get('warehouse_id'), lock=True)
        if warehouse is None:
            raise MaintenanceError("Choose the store the spares came from.")
        quantity = _decimal(row.get('quantity'), 'a quantity')
        if quantity <= 0:
            raise MaintenanceError(f"{item.name}: the quantity must be more than 0.")
        on_hand = inventory.on_hand(company, item, warehouse)[0]
        if quantity > on_hand:
            raise MaintenanceError(f"{item.name}: only {on_hand.normalize():f} {item.unit} in {warehouse.name}.")
        rate = inventory.average_cost(company, item, warehouse)
        rows = batches.outgoing(company, item, warehouse, quantity, row.get('batches'), day=timezone.localdate())
        batches.write(company, item, warehouse, StockEntry.Kind.MAINTENANCE, rows, sign=-1, rate=rate,
                      entry_date=timezone.localtime(finished).date(), reference=job.number,
                      note=f"{job.get_kind_display()} on {job.machine.code}", user=membership.user)
        SpareUse.objects.create(job=job, item=item, warehouse=warehouse, quantity=quantity, rate=rate)
        spares_cost += (quantity * rate).quantize(CENT, rounding=ROUND_HALF_UP)

    job.started_at, job.finished_at = started, finished
    down_from = job.reported_at if job.kind == Job.Kind.BREAKDOWN else started
    job.downtime_hours = (Decimal((finished - down_from).total_seconds()) / 3600).quantize(CENT, rounding=ROUND_HALF_UP)
    job.cause = (data.get('cause') or '').strip()[:300]
    job.action_taken = action
    job.checklist_results = results
    job.technician = (data.get('technician') or job.technician or '').strip()[:100]
    job.labour_cost, job.other_cost, job.spares_cost = labour, other, spares_cost
    job.status, job.closed_by = Job.Status.DONE, membership.user
    job.save()
    if job.plan_id:
        plan = MaintenancePlan.objects.select_for_update().get(pk=job.plan_id)
        plan.last_done_on = timezone.localtime(finished).date()
        plan.last_done_hours = running_hours(job.machine)
        plan.save(update_fields=['last_done_on', 'last_done_hours'])
    return job


@transaction.atomic
def cancel(membership, job, reason):
    job = _locked(job, Job.Status.OPEN, Job.Status.IN_PROGRESS)
    reason = (reason or '').strip()
    if not reason:
        raise MaintenanceError("Say why it's cancelled, e.g. 'reported by mistake'.")
    job.status, job.cancel_reason, job.closed_by = Job.Status.CANCELLED, reason[:300], membership.user
    job.save(update_fields=['status', 'cancel_reason', 'closed_by'])
    return job


# --- Figures -----------------------------------------------------------------------------------

def machine_stats(machine, start, end):
    """Breakdowns, downtime, MTTR, MTBF and maintenance cost between two dates."""
    jobs = Job.objects.filter(machine=machine, status=Job.Status.DONE, finished_at__date__gte=start, finished_at__date__lte=end)
    breakdowns = [j for j in jobs if j.kind == Job.Kind.BREAKDOWN]
    downtime = sum((j.downtime_hours for j in jobs), ZERO)
    breakdown_hours = sum((j.downtime_hours for j in breakdowns), ZERO)
    ran = (ProductionEntry.objects.filter(machine=machine, status=ProductionEntry.Status.POSTED, entry_date__gte=start,
                                          entry_date__lte=end).aggregate(h=Sum('machine_hours'))['h'] or ZERO)
    count = len(breakdowns)
    return {
        'breakdowns': count, 'preventive_jobs': len(jobs) - count, 'downtime_hours': downtime, 'running_hours': ran,
        'mttr_hours': (breakdown_hours / count).quantize(CENT) if count else None,
        'mtbf_hours': (ran / count).quantize(CENT) if count else None,
        'cost': sum((j.total_cost for j in jobs), ZERO),
    }
