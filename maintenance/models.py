"""Machine maintenance (Pro): preventive plans, maintenance and breakdown
jobs, and the spares they use. Changes go through maintenance.services."""
from django.conf import settings
from django.db import models

HOURS = dict(max_digits=10, decimal_places=2)
MONEY = dict(max_digits=14, decimal_places=2)


class MaintenancePlan(models.Model):
    """Preventive maintenance for a machine: every `interval_days`, or every
    `interval_hours` of running (from production entries), whichever comes first."""
    company = models.ForeignKey('accounts.Company', on_delete=models.CASCADE, related_name='maintenance_plans')
    machine = models.ForeignKey('production.Machine', on_delete=models.CASCADE, related_name='maintenance_plans')
    name = models.CharField(max_length=100)  # e.g. "Monthly lubrication", "Spindle service"
    interval_days = models.PositiveIntegerField(null=True, blank=True)
    interval_hours = models.DecimalField(**HOURS, null=True, blank=True)
    checklist = models.TextField(blank=True)  # one check per line
    # When it was last done; the next one is due from here.
    last_done_on = models.DateField(null=True, blank=True)
    last_done_hours = models.DecimalField(**HOURS, default=0)  # the machine's running hours then
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['company', 'machine__code', 'name']

    def __str__(self):
        return f"{self.machine.code}: {self.name}"

    @property
    def checks(self):
        return [line.strip() for line in self.checklist.splitlines() if line.strip()]


class MaintenanceJob(models.Model):
    class Kind(models.TextChoices):
        PREVENTIVE = 'preventive', 'Preventive'
        BREAKDOWN = 'breakdown', 'Breakdown'

    class Status(models.TextChoices):
        OPEN = 'open', 'Open'
        IN_PROGRESS = 'in_progress', 'In progress'
        DONE = 'done', 'Done'
        CANCELLED = 'cancelled', 'Cancelled'

    company = models.ForeignKey('accounts.Company', on_delete=models.CASCADE, related_name='maintenance_jobs')
    number = models.CharField(max_length=30)
    machine = models.ForeignKey('production.Machine', on_delete=models.PROTECT, related_name='maintenance_jobs')
    plan = models.ForeignKey(MaintenancePlan, on_delete=models.SET_NULL, null=True, blank=True, related_name='jobs')
    kind = models.CharField(max_length=10, choices=Kind.choices)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.OPEN)
    problem = models.CharField(max_length=300, blank=True)  # what's wrong (breakdowns) or what's due
    # A breakdown stops the machine from when it's reported; preventive work from when it starts.
    reported_at = models.DateTimeField()
    started_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)
    downtime_hours = models.DecimalField(**HOURS, default=0)
    cause = models.CharField(max_length=300, blank=True)
    action_taken = models.TextField(blank=True)
    checklist_results = models.JSONField(default=list)  # [{"check": ..., "ok": true, "note": ...}]
    technician = models.CharField(max_length=100, blank=True)  # our technician or the service engineer
    labour_cost = models.DecimalField(**MONEY, default=0)
    other_cost = models.DecimalField(**MONEY, default=0)  # e.g. a service engineer's visit
    spares_cost = models.DecimalField(**MONEY, default=0)
    cancel_reason = models.CharField(max_length=300, blank=True)
    reported_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name='+')
    closed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-reported_at', '-id']
        constraints = [models.UniqueConstraint(fields=['company', 'number'], name='maintenance_job_number_unique')]

    def __str__(self):
        return self.number

    @property
    def total_cost(self):
        return self.labour_cost + self.other_cost + self.spares_cost


class SpareUse(models.Model):
    """A spare part or consumable taken out of stock for a job."""
    job = models.ForeignKey(MaintenanceJob, on_delete=models.CASCADE, related_name='spares')
    item = models.ForeignKey('inventory.Item', on_delete=models.PROTECT, related_name='+')
    warehouse = models.ForeignKey('inventory.Warehouse', on_delete=models.PROTECT, related_name='+')
    quantity = models.DecimalField(max_digits=14, decimal_places=3)
    rate = models.DecimalField(max_digits=14, decimal_places=2, default=0)

    class Meta:
        ordering = ['job', 'id']
