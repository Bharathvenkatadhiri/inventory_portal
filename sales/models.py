"""Sales orders, dispatches and GST tax invoices. The selling organization
is `company`; `customer` is the buyer. A sales order made by accepting a
customer's purchase order points to it (purchase_order), so both sides
look at the same deal. Changes go through sales.services."""
from django.conf import settings
from django.db import models
from django.db.models import Q

from organizations.models import SentVia
from purchase.models import MONEY, QUANTITY, TaxTotals

from .currency import FOREIGN_RATE, DocumentCurrency


def request_file_path(instance, filename):
    """A random name, so the file's address can't be guessed: it's only
    downloaded through the API (the original name is request_file_name)."""
    import os
    import uuid
    return f"orders/requests/{uuid.uuid4().hex}{os.path.splitext(filename)[1].lower()[:10]}"


class SalesOrder(TaxTotals, DocumentCurrency):
    class Status(models.TextChoices):
        DRAFT = 'draft', 'Draft'
        PENDING_APPROVAL = 'pending_approval', 'Waiting for approval'
        CONFIRMED = 'confirmed', 'Confirmed'
        PARTIALLY_DISPATCHED = 'partially_dispatched', 'Partly dispatched'
        DISPATCHED = 'dispatched', 'Dispatched'
        CLOSED = 'closed', 'Closed'
        CANCELLED = 'cancelled', 'Cancelled'

    class Stage(models.TextChoices):
        CONFIRMED = 'confirmed', 'Order confirmed'
        MATERIAL = 'material_received', 'Material received'
        MACHINING = 'machining', 'Machining'
        FINISHING = 'finishing_qc', 'Finishing and QC'
        DISPATCHED = 'dispatched', 'Dispatched'
        DELIVERED = 'delivered', 'Delivered'

    company = models.ForeignKey('accounts.Company', on_delete=models.CASCADE, related_name='sales_orders')
    customer = models.ForeignKey('accounts.Company', on_delete=models.PROTECT, related_name='sales_orders_placed')
    # Where the work is, as the customer sees it on their PO (order progress). Moved on by
    # production, QC and dispatches, or set by hand.
    stage = models.CharField(max_length=20, choices=Stage.choices, default=Stage.CONFIRMED)
    number = models.CharField(max_length=30)
    status = models.CharField(max_length=24, choices=Status.choices, default=Status.DRAFT)
    order_date = models.DateField()
    delivery_date = models.DateField(null=True, blank=True)
    # The customer's PO this order came from, when they raised it on MakeSetu.
    purchase_order = models.OneToOneField('purchase.PurchaseOrder', on_delete=models.PROTECT, null=True, blank=True,
                                          related_name='sales_order')
    customer_po_number = models.CharField(max_length=40, blank=True)
    dispatch_from = models.ForeignKey('inventory.Warehouse', on_delete=models.PROTECT, related_name='sales_orders')
    ship_to = models.TextField(blank=True)  # the customer's delivery address
    payment_terms_days = models.PositiveSmallIntegerField(null=True, blank=True)
    notes = models.TextField(blank=True)
    # The customer PO as the company knows it (Settings → Names and sources; organizations.naming).
    po_name = models.CharField(max_length=60, blank=True)
    po_value = models.DecimalField(max_digits=14, decimal_places=2, null=True, blank=True)  # as written on the PO, in `currency`
    # How the PO came in: the channel, who sent it (email, phone, caller), when, and the PO itself.
    received_via = models.ForeignKey('organizations.Channel', on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    received_from = models.CharField(max_length=200, blank=True)
    received_at = models.DateTimeField(null=True, blank=True)
    request_file = models.FileField(upload_to=request_file_path, blank=True)
    request_file_name = models.CharField(max_length=255, blank=True)
    # The company's own fields (organizations.CustomField): {field id: value}.
    extra = models.JSONField(default=dict, blank=True)

    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name='+')
    approved_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    approved_at = models.DateTimeField(null=True, blank=True)
    rejection_reason = models.CharField(max_length=300, blank=True)
    closed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-order_date', '-id']
        constraints = [models.UniqueConstraint(fields=['company', 'number'], name='sales_order_number_unique'),
                       models.UniqueConstraint(fields=['company', 'po_name'], condition=~Q(po_name=''),
                                               name='sales_order_po_name_unique')]

    def __str__(self):
        return self.number


class SalesOrderLine(models.Model):
    order = models.ForeignKey(SalesOrder, on_delete=models.CASCADE, related_name='lines')
    position = models.PositiveSmallIntegerField(default=0)
    item = models.ForeignKey('inventory.Item', on_delete=models.PROTECT, related_name='sales_order_lines')
    # From an accepted PO: the customer's own item and line, so the next
    # order from them can suggest the same item.
    customer_item = models.ForeignKey('inventory.Item', on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    purchase_order_line = models.OneToOneField('purchase.PurchaseOrderLine', on_delete=models.PROTECT, null=True, blank=True,
                                               related_name='sales_order_line')
    description = models.CharField(max_length=200, blank=True)
    quantity = models.DecimalField(**QUANTITY)
    unit = models.CharField(max_length=3)
    rate = models.DecimalField(max_digits=14, decimal_places=2)
    # The price in the document's currency when it isn't rupees (sales.currency); `rate` is it in rupees.
    foreign_rate = models.DecimalField(**FOREIGN_RATE)
    gst_rate = models.DecimalField(max_digits=5, decimal_places=2)
    taxable_value = models.DecimalField(**MONEY)
    tax_amount = models.DecimalField(**MONEY)
    dispatched_quantity = models.DecimalField(max_digits=14, decimal_places=3, default=0)
    comments = models.TextField(blank=True)  # notes on this item (drawing revision, finish...)

    class Meta:
        ordering = ['order', 'position', 'id']


class Dispatch(models.Model):
    """Goods sent against a sales order (a delivery challan). Posting it
    takes them out of stock at average cost."""
    company = models.ForeignKey('accounts.Company', on_delete=models.CASCADE, related_name='dispatches')
    order = models.ForeignKey(SalesOrder, on_delete=models.PROTECT, related_name='dispatches')
    number = models.CharField(max_length=30)
    warehouse = models.ForeignKey('inventory.Warehouse', on_delete=models.PROTECT, related_name='dispatches')
    dispatch_date = models.DateField()
    vehicle_number = models.CharField(max_length=20, blank=True)
    transporter = models.CharField(max_length=100, blank=True)
    # A courier consignment, for the customer to track.
    courier = models.CharField(max_length=60, blank=True)
    tracking_number = models.CharField(max_length=60, blank=True)
    notes = models.CharField(max_length=300, blank=True)
    # What the shipment's freight cost, before GST: an expense on the order (its job), not charged to the customer.
    freight_amount = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-dispatch_date', '-id']
        verbose_name_plural = 'dispatches'
        constraints = [models.UniqueConstraint(fields=['company', 'number'], name='dispatch_number_unique')]

    def __str__(self):
        return self.number


class DispatchLine(models.Model):
    dispatch = models.ForeignKey(Dispatch, on_delete=models.CASCADE, related_name='lines')
    order_line = models.ForeignKey(SalesOrderLine, on_delete=models.PROTECT, related_name='dispatch_lines')
    quantity = models.DecimalField(**QUANTITY)


class DispatchPackage(models.Model):
    """A box, pallet or crate in a dispatch (Box_Pallet_Details): what's in it
    and its weights. What's packed of a line can't exceed what was sent."""
    class Kind(models.TextChoices):
        BOX = 'box', 'Box'
        PALLET = 'pallet', 'Pallet'
        CRATE = 'crate', 'Crate'
        BAG = 'bag', 'Bag'

    dispatch = models.ForeignKey(Dispatch, on_delete=models.CASCADE, related_name='packages')
    number = models.PositiveSmallIntegerField()  # box 1, box 2...
    kind = models.CharField(max_length=10, choices=Kind.choices, default=Kind.BOX)
    dispatch_line = models.ForeignKey(DispatchLine, on_delete=models.CASCADE, null=True, blank=True, related_name='packages')
    quantity = models.DecimalField(**QUANTITY, null=True, blank=True)
    net_kg = models.DecimalField(max_digits=10, decimal_places=3, null=True, blank=True)
    gross_kg = models.DecimalField(max_digits=10, decimal_places=3, null=True, blank=True)

    class Meta:
        ordering = ['dispatch', 'number', 'id']
        constraints = [models.CheckConstraint(condition=Q(net_kg__gte=0) | Q(net_kg__isnull=True), name='package_net_kg'),
                       models.CheckConstraint(condition=Q(gross_kg__gte=0) | Q(gross_kg__isnull=True), name='package_gross_kg')]


class SalesInvoice(TaxTotals, DocumentCurrency, SentVia):
    """A GST tax invoice. Its number is given when it's posted, so drafts
    never leave gaps in the series GST requires."""

    class Status(models.TextChoices):
        DRAFT = 'draft', 'Draft'
        POSTED = 'posted', 'Posted'
        CANCELLED = 'cancelled', 'Cancelled'

    company = models.ForeignKey('accounts.Company', on_delete=models.CASCADE, related_name='sales_invoices')
    customer = models.ForeignKey('accounts.Company', on_delete=models.PROTECT, related_name='sales_invoices_received')
    order = models.ForeignKey(SalesOrder, on_delete=models.PROTECT, related_name='invoices')
    number = models.CharField(max_length=16, blank=True)  # GST allows up to 16 characters
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.DRAFT)
    invoice_date = models.DateField()
    due_date = models.DateField(null=True, blank=True)
    notes = models.TextField(blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name='+')
    posted_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    posted_at = models.DateTimeField(null=True, blank=True)
    cancelled_at = models.DateTimeField(null=True, blank=True)
    cancel_reason = models.CharField(max_length=300, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-invoice_date', '-id']
        constraints = [models.UniqueConstraint(fields=['company', 'number'], condition=~Q(number=''),
                                               name='sales_invoice_number_unique')]

    def __str__(self):
        return self.number or f"Draft invoice #{self.pk}"


class SalesInvoiceLine(models.Model):
    invoice = models.ForeignKey(SalesInvoice, on_delete=models.CASCADE, related_name='lines')
    order_line = models.ForeignKey(SalesOrderLine, on_delete=models.PROTECT, related_name='invoice_lines')
    item = models.ForeignKey('inventory.Item', on_delete=models.PROTECT, related_name='sales_invoice_lines')
    hsn_code = models.CharField(max_length=8, blank=True)  # as on the item when invoiced
    quantity = models.DecimalField(**QUANTITY)
    unit = models.CharField(max_length=3)
    rate = models.DecimalField(max_digits=14, decimal_places=2)
    # The price in the document's currency when it isn't rupees (sales.currency); `rate` is it in rupees.
    foreign_rate = models.DecimalField(**FOREIGN_RATE)
    gst_rate = models.DecimalField(max_digits=5, decimal_places=2)
    taxable_value = models.DecimalField(**MONEY)
    tax_amount = models.DecimalField(**MONEY)

    class Meta:
        ordering = ['invoice', 'order_line__position', 'id']


class OrderUpdate(models.Model):
    """A note or photo the supplier posts on an order; the customer sees it on their PO."""
    order = models.ForeignKey(SalesOrder, on_delete=models.CASCADE, related_name='updates')
    note = models.TextField(blank=True)
    photo = models.ImageField(upload_to='orders/updates/', blank=True)
    stage = models.CharField(max_length=20, blank=True)  # the stage it moved the order to, if any
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at', '-id']


class OrderActivity(models.Model):
    """A call, an email, a task or a note on a customer order (Sales order → Activities)."""
    class Kind(models.TextChoices):
        CALL = 'call', 'Call'
        EMAIL_IN = 'email_in', 'Email received'
        EMAIL_OUT = 'email_out', 'Email sent'
        TASK = 'task', 'Task'
        NOTE = 'note', 'Note'

    order = models.ForeignKey(SalesOrder, on_delete=models.CASCADE, related_name='activities')
    kind = models.CharField(max_length=10, choices=Kind.choices)
    subject = models.CharField(max_length=200)
    contact = models.CharField(max_length=200, blank=True)  # who it was with
    happened_at = models.DateTimeField(null=True, blank=True)
    due_date = models.DateField(null=True, blank=True)  # tasks
    done = models.BooleanField(default=False)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['done', '-happened_at', '-id']
        indexes = [models.Index(fields=['order', 'done'], name='order_activity_open')]
