"""Job costing for contract manufacturers: a customer's order as a job,
what it's worth, and everything it cost (vendors' work, material, the
company's own hours and assets). Changes go through jobs.services."""
from django.conf import settings
from django.db import models

MONEY = dict(max_digits=16, decimal_places=2)
QUANTITY = dict(max_digits=14, decimal_places=3)


class Job(models.Model):
    class Status(models.TextChoices):
        OPEN = 'open', 'Open'
        IN_PROGRESS = 'in_progress', 'In progress'
        ON_HOLD = 'on_hold', 'On hold'
        READY_TO_DISPATCH = 'ready_to_dispatch', 'Ready to dispatch'
        COMPLETED = 'completed', 'Completed'
        CANCELLED = 'cancelled', 'Cancelled'

    company = models.ForeignKey('accounts.Company', on_delete=models.CASCADE, related_name='jobs')
    number = models.CharField(max_length=30)
    title = models.CharField(max_length=200)
    customer = models.ForeignKey('accounts.Company', on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    customer_po_number = models.CharField(max_length=80, blank=True)
    order_date = models.DateField()
    due_date = models.DateField(null=True, blank=True)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.OPEN)
    notes = models.TextField(blank=True)
    sales_order = models.OneToOneField('sales.SalesOrder', on_delete=models.SET_NULL, null=True, blank=True, related_name='job')
    # Where it came from when imported (e.g. "mfportal purchase order 12").
    source = models.CharField(max_length=80, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-order_date', '-id']
        constraints = [models.UniqueConstraint(fields=['company', 'number'], name='job_number_unique')]

    def __str__(self):
        return self.number


class JobLine(models.Model):
    """A part the customer ordered on the job, and what it's sold for."""
    job = models.ForeignKey(Job, on_delete=models.CASCADE, related_name='lines')
    item = models.ForeignKey('inventory.Item', on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    description = models.CharField(max_length=255)
    quantity = models.DecimalField(**QUANTITY, default=0)
    unit_price = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    fulfilled_quantity = models.DecimalField(**QUANTITY, default=0)
    # Raw material to order for it (kg), when known (mfportal's blank-weight figure).
    material_kg = models.DecimalField(**QUANTITY, null=True, blank=True)

    class Meta:
        ordering = ['job', 'id']

    @property
    def value(self):
        return self.quantity * self.unit_price


def document_path(instance, filename):
    """A random name: the file is only downloaded through the API (document_name keeps the original)."""
    import os
    import uuid
    return f"jobs/costs/{uuid.uuid4().hex}{os.path.splitext(filename)[1].lower()[:10]}"


class JobCost(models.Model):
    """One cost charged to a job: a vendor's bill line, material, our own
    hours or an asset bought for it, entered by hand or imported. Amounts
    are before GST (input GST is credit, not cost); the GST is kept for
    reference. Bills against the job's purchase orders count as well, read
    from purchase (jobs.services.sheet), so they aren't copied here."""

    class Kind(models.TextChoices):
        VENDOR = 'vendor', 'Vendor work'
        MATERIAL = 'material', 'Material'
        LABOUR = 'labour', 'Own labour'
        ASSET = 'asset', 'Asset / tooling'
        OTHER = 'other', 'Other'

    job = models.ForeignKey(Job, on_delete=models.CASCADE, related_name='costs')
    line = models.ForeignKey(JobLine, on_delete=models.SET_NULL, null=True, blank=True, related_name='costs')
    kind = models.CharField(max_length=10, choices=Kind.choices)
    cost_date = models.DateField()
    vendor = models.ForeignKey('accounts.Company', on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    description = models.CharField(max_length=255, blank=True)
    reference = models.CharField(max_length=80, blank=True)  # the vendor's invoice number
    amount = models.DecimalField(**MONEY)  # before GST
    gst_amount = models.DecimalField(**MONEY, default=0)
    production_hours = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    non_production_hours = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    weight_kg = models.DecimalField(**QUANTITY, null=True, blank=True)
    source = models.CharField(max_length=80, blank=True)
    # Asset utilization: the tool or asset (an item) used on the job, and whether it comes back.
    item = models.ForeignKey('inventory.Item', on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    returnable = models.BooleanField(default=False)
    # Vendor invoices: how the invoice came in, and the invoice itself.
    received_via = models.ForeignKey('organizations.Channel', on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    received_from = models.CharField(max_length=200, blank=True)
    document = models.FileField(upload_to=document_path, blank=True)
    document_name = models.CharField(max_length=255, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['job', 'cost_date', 'id']


class JobCostOperation(models.Model):
    """An operation on a vendor invoice transaction (Salesforce's
    Production_Operation_Detail): the process, how many parts, and the hours.
    The cost's hours are their totals."""
    cost = models.ForeignKey(JobCost, on_delete=models.CASCADE, related_name='operations')
    process = models.ForeignKey('production.Process', on_delete=models.PROTECT, related_name='+')
    quantity = models.DecimalField(**QUANTITY, null=True, blank=True)
    production_hours = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    non_production_hours = models.DecimalField(max_digits=10, decimal_places=2, default=0)

    class Meta:
        ordering = ['cost', 'id']
        constraints = [models.CheckConstraint(condition=models.Q(production_hours__gte=0, non_production_hours__gte=0),
                                              name='job_cost_operation_hours')]
