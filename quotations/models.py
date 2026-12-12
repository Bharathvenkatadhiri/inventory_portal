"""Quotations, both ways.

- A sales quotation (QT-) is our offer to a customer: items, rates and
  terms, valid until a date. Sent, the customer can accept or decline it
  (on MakeSetu they see it under Purchase); accepted, it becomes a sales
  order. A sent quotation can be revised: the next revision is a new draft
  and the old one is kept as superseded.
- A request for quotation (RFQ-) asks several suppliers to quote for what
  we need. Each supplier's quote is entered by the supplier (on MakeSetu)
  or by us (from their email or letter); the quotes are compared line by
  line, and awarding them makes draft purchase orders.
- An RFQ's audience can include the MakeSetu marketplace: then any
  manufacturer whose profile matches can find it (Sales → Find work) and
  quote, and its quotes sit in the same comparison (marketplace
  unification). Drawings, technology and material on its lines, and an NDA,
  tell them what's wanted.

Changes go through quotations.services.
"""
from django.conf import settings
from django.db import models

from purchase.models import MONEY, QUANTITY, TaxTotals
from sales.currency import FOREIGN_RATE, DocumentCurrency

RATE = dict(max_digits=14, decimal_places=2)


class Quotation(TaxTotals, DocumentCurrency):
    class Status(models.TextChoices):
        DRAFT = 'draft', 'Draft'
        SENT = 'sent', 'Sent'
        ACCEPTED = 'accepted', 'Accepted'
        DECLINED = 'declined', 'Declined'
        CONVERTED = 'converted', 'Sales order raised'
        SUPERSEDED = 'superseded', 'Revised'
        CANCELLED = 'cancelled', 'Cancelled'

    company = models.ForeignKey('accounts.Company', on_delete=models.CASCADE, related_name='quotations')
    number = models.CharField(max_length=30)
    revision = models.PositiveSmallIntegerField(default=1)
    previous = models.OneToOneField('self', on_delete=models.SET_NULL, null=True, blank=True, related_name='next_revision')
    customer = models.ForeignKey('accounts.Company', on_delete=models.PROTECT, related_name='quotations_received')
    quote_date = models.DateField()
    valid_until = models.DateField()
    # The customer's enquiry it answers, e.g. their RFQ number or "email of 12 Nov".
    enquiry_reference = models.CharField(max_length=100, blank=True)
    dispatch_from = models.ForeignKey('inventory.Warehouse', on_delete=models.PROTECT, related_name='+')
    delivery_days = models.PositiveIntegerField(null=True, blank=True)
    payment_terms_days = models.PositiveIntegerField(null=True, blank=True)
    terms = models.TextField(blank=True)  # e.g. freight, packing, warranty
    notes = models.TextField(blank=True)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.DRAFT)
    response_note = models.CharField(max_length=300, blank=True)  # why declined or cancelled
    # What it was before a revision superseded it, restored if that revision is deleted.
    superseded_status = models.CharField(max_length=12, blank=True)
    sales_order = models.OneToOneField('sales.SalesOrder', on_delete=models.SET_NULL, null=True, blank=True, related_name='quotation')
    # The customer's own draft PO, when they raised it from this quotation on MakeSetu.
    purchase_order = models.ForeignKey('purchase.PurchaseOrder', on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    sent_at = models.DateTimeField(null=True, blank=True)
    responded_at = models.DateTimeField(null=True, blank=True)
    responded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-quote_date', '-id']
        constraints = [models.UniqueConstraint(fields=['company', 'number', 'revision'], name='quotation_number_unique')]

    def __str__(self):
        return self.display_number

    @property
    def display_number(self):
        return self.number if self.revision == 1 else f"{self.number}-R{self.revision}"


class QuotationLine(models.Model):
    quotation = models.ForeignKey(Quotation, on_delete=models.CASCADE, related_name='lines')
    position = models.PositiveSmallIntegerField(default=0)
    item = models.ForeignKey('inventory.Item', on_delete=models.PROTECT, related_name='+')
    description = models.CharField(max_length=200, blank=True)
    quantity = models.DecimalField(**QUANTITY)
    unit = models.CharField(max_length=3)
    rate = models.DecimalField(**RATE)
    # The price in the quotation's currency when it isn't rupees (sales.currency); `rate` is it in rupees.
    foreign_rate = models.DecimalField(**FOREIGN_RATE)
    gst_rate = models.DecimalField(max_digits=5, decimal_places=2)
    taxable_value = models.DecimalField(**MONEY)
    tax_amount = models.DecimalField(**MONEY)

    class Meta:
        ordering = ['quotation', 'position', 'id']


class QuotationLineOperation(models.Model):
    """One step in working out a quoted line's price (Salesforce RFQ
    Operation): a process at so many hours a piece and a rate per hour,
    and/or a cost a piece (material, an outside vendor's charge). Kept for
    us only: the customer never sees them. The line's cost a piece is
    their total; it suggests the rate, which stays ours to set."""
    line = models.ForeignKey(QuotationLine, on_delete=models.CASCADE, related_name='operations')
    sequence = models.PositiveSmallIntegerField()
    process = models.ForeignKey('production.Process', on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    description = models.CharField(max_length=100, blank=True)  # e.g. "EN8 bar, 1.2 kg at ₹85", "Zinc plating"
    hours_per_unit = models.DecimalField(max_digits=10, decimal_places=4, default=0)
    rate_per_hour = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    cost_per_unit = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    vendor = models.ForeignKey('accounts.Company', on_delete=models.SET_NULL, null=True, blank=True, related_name='+')

    class Meta:
        ordering = ['line', 'sequence']
        constraints = [
            models.UniqueConstraint(fields=['line', 'sequence'], name='quote_operation_sequence_unique'),
            models.CheckConstraint(condition=models.Q(hours_per_unit__gte=0, rate_per_hour__gte=0, cost_per_unit__gte=0),
                                   name='quote_operation_not_negative'),
        ]

    @property
    def unit_cost(self):
        return self.hours_per_unit * self.rate_per_hour + self.cost_per_unit


class Rfq(models.Model):
    class Status(models.TextChoices):
        DRAFT = 'draft', 'Draft'
        SENT = 'sent', 'Waiting for quotes'
        AWARDED = 'awarded', 'Awarded'
        CANCELLED = 'cancelled', 'Cancelled'

    company = models.ForeignKey('accounts.Company', on_delete=models.CASCADE, related_name='rfqs')
    number = models.CharField(max_length=30)
    title = models.CharField(max_length=120)
    rfq_date = models.DateField()
    respond_by = models.DateField(null=True, blank=True)
    required_by = models.DateField(null=True, blank=True)
    ship_to = models.ForeignKey('inventory.Warehouse', on_delete=models.PROTECT, related_name='+')
    notes = models.TextField(blank=True)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.DRAFT)
    cancel_reason = models.CharField(max_length=300, blank=True)
    sent_at = models.DateTimeField(null=True, blank=True)
    awarded_at = models.DateTimeField(null=True, blank=True)
    class Audience(models.TextChoices):
        PARTNERS = 'partners', 'My partners'
        MARKETPLACE = 'marketplace', 'The marketplace'
        BOTH = 'both', 'Partners and the marketplace'

    audience = models.CharField(max_length=12, choices=Audience.choices, default=Audience.PARTNERS)
    # When it went on the marketplace (counts against the plan's monthly RFQs: plans.usage).
    published_at = models.DateTimeField(null=True, blank=True)
    # Suppliers must accept this before they see drawings and notes (RfqNdaAcceptance).
    nda_required = models.BooleanField(default=False)
    nda_text = models.TextField(blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-rfq_date', '-id']
        verbose_name = 'request for quotation'
        constraints = [models.UniqueConstraint(fields=['company', 'number'], name='rfq_number_unique')]

    def __str__(self):
        return self.number


class RfqLine(models.Model):
    rfq = models.ForeignKey(Rfq, on_delete=models.CASCADE, related_name='lines')
    position = models.PositiveSmallIntegerField(default=0)
    item = models.ForeignKey('inventory.Item', on_delete=models.PROTECT, related_name='+')
    description = models.CharField(max_length=200, blank=True)  # specification, drawing number...
    quantity = models.DecimalField(**QUANTITY)
    unit = models.CharField(max_length=3)
    # Awarded to (one supplier per line).
    awarded_to = models.ForeignKey('RfqSupplier', on_delete=models.SET_NULL, null=True, blank=True, related_name='awarded_lines')
    # What the marketplace needs to know to quote (and to match it to manufacturers).
    technology = models.CharField(max_length=60, blank=True)   # turning, milling, casting, sheet metal...
    material = models.CharField(max_length=60, blank=True)
    drawing = models.FileField(upload_to='rfq/drawings/', blank=True)

    class Meta:
        ordering = ['rfq', 'position', 'id']


class RfqSupplier(models.Model):
    """A supplier asked to quote, and their quote."""

    class Status(models.TextChoices):
        INVITED = 'invited', 'Waiting'
        QUOTED = 'quoted', 'Quoted'
        DECLINED = 'declined', 'Declined to quote'
        AWARDED = 'awarded', 'Awarded'
        NOT_AWARDED = 'not_awarded', 'Not awarded'
        REJECTED = 'rejected', 'Turned down'

    rfq = models.ForeignKey(Rfq, on_delete=models.CASCADE, related_name='suppliers')
    supplier = models.ForeignKey('accounts.Company', on_delete=models.PROTECT, related_name='rfqs_received')
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.INVITED)
    their_reference = models.CharField(max_length=60, blank=True)
    valid_until = models.DateField(null=True, blank=True)
    delivery_days = models.PositiveIntegerField(null=True, blank=True)
    payment_terms_days = models.PositiveIntegerField(null=True, blank=True)
    remarks = models.CharField(max_length=300, blank=True)
    # Who entered the quote: the supplier on MakeSetu, or the buyer for them.
    entered_by_supplier = models.BooleanField(default=False)
    quoted_at = models.DateTimeField(null=True, blank=True)
    purchase_order = models.ForeignKey('purchase.PurchaseOrder', on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    # Quoted through the marketplace rather than invited as a partner (counts against the
    # supplier's monthly quotes: plans.usage).
    via_marketplace = models.BooleanField(default=False)
    tooling_cost = models.DecimalField(max_digits=14, decimal_places=2, default=0)  # one-time, before GST
    quote_file = models.FileField(upload_to='rfq/quotes/', blank=True)
    # The buyer asked for a better offer; cleared when the supplier revises.
    revision_requested_at = models.DateTimeField(null=True, blank=True)
    revision_note = models.CharField(max_length=300, blank=True)
    revised_at = models.DateTimeField(null=True, blank=True)
    # The buyer turned the quote down (it can't be awarded or changed).
    rejection_reason = models.CharField(max_length=300, blank=True)
    rejected_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['rfq', 'id']
        constraints = [models.UniqueConstraint(fields=['rfq', 'supplier'], name='rfq_supplier_once')]


class RfqQuoteLine(models.Model):
    invite = models.ForeignKey(RfqSupplier, on_delete=models.CASCADE, related_name='quote_lines')
    line = models.ForeignKey(RfqLine, on_delete=models.CASCADE, related_name='quotes')
    rate = models.DecimalField(**RATE)
    gst_rate = models.DecimalField(max_digits=5, decimal_places=2)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['invite', 'line'], name='one_quote_per_rfq_line')]


class RfqQuoteRevision(models.Model):
    """A supplier's quote as it stood before a revision the buyer had seen:
    terms and each line's rate."""
    invite = models.ForeignKey(RfqSupplier, on_delete=models.CASCADE, related_name='revisions')
    snapshot = models.JSONField()
    changed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at', '-id']


class QuoteTemplate(models.Model):
    """Terms a supplier quotes again and again, filled into a quote in one go
    (Sales → RFQs received, Find work). The plan's quote_templates feature."""
    company = models.ForeignKey('accounts.Company', on_delete=models.CASCADE, related_name='quote_templates')
    name = models.CharField(max_length=80)
    delivery_days = models.PositiveIntegerField(null=True, blank=True)
    payment_terms_days = models.PositiveIntegerField(null=True, blank=True)
    validity_days = models.PositiveIntegerField(null=True, blank=True)  # the quote is valid this long
    tooling_cost = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    remarks = models.CharField(max_length=300, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['name', 'id']
        constraints = [models.UniqueConstraint(fields=['company', 'name'], name='quote_template_name_once')]

    def __str__(self):
        return self.name


class RfqAmendment(models.Model):
    """A change to an RFQ after it was sent (dates, quantities, specifications,
    a drawing): why, and what changed, in words suppliers read."""
    rfq = models.ForeignKey(Rfq, on_delete=models.CASCADE, related_name='amendments')
    number = models.PositiveSmallIntegerField()
    reason = models.CharField(max_length=300)
    changes = models.JSONField(default=list)  # ["Hex bolt: quantity 1000 → 1500 NOS", ...]
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['rfq', 'number']
        constraints = [models.UniqueConstraint(fields=['rfq', 'number'], name='rfq_amendment_number_once')]


class RfqNdaAcceptance(models.Model):
    """A supplier organization accepted an RFQ's NDA (and may see its drawings)."""
    rfq = models.ForeignKey(Rfq, on_delete=models.CASCADE, related_name='nda_acceptances')
    company = models.ForeignKey('accounts.Company', on_delete=models.CASCADE, related_name='+')
    accepted_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name='+')
    accepted_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['rfq', 'company'], name='rfq_nda_once')]


class RfqDelivery(models.Model):
    """A marketplace RFQ shown to a manufacturer in Find work, with how well it
    matched. Counts against the plan's monthly matched RFQs (plans.usage)."""
    rfq = models.ForeignKey(Rfq, on_delete=models.CASCADE, related_name='deliveries')
    company = models.ForeignKey('accounts.Company', on_delete=models.CASCADE, related_name='rfq_deliveries')
    match_score = models.PositiveSmallIntegerField(default=0)  # 0-100
    delivered_at = models.DateTimeField(auto_now_add=True)
    declined_at = models.DateTimeField(null=True, blank=True)
    decline_reason = models.CharField(max_length=300, blank=True)

    class Meta:
        ordering = ['-delivered_at', '-id']
        constraints = [models.UniqueConstraint(fields=['rfq', 'company'], name='rfq_delivered_once')]
