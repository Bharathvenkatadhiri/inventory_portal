import os
import uuid
from datetime import timedelta
from decimal import Decimal

from django.conf import settings
from django.db import models
from django.utils import timezone
from django.utils.functional import cached_property
from django_fsm import FSMField, transition

from accounts.models import ManufacturerProfile, ConsumerProfile

GST_RATE = Decimal('0.18')
INDIA_NAMES = {'india', 'in', 'ind', 'bharat'}

# How GST applies to an order, from the buyer's country and the
# manufacturer's LUT (see gst_treatment).
GST_DOMESTIC = 'domestic'
GST_EXPORT_LUT = 'export_lut'      # zero-rated export under LUT: no GST charged
GST_EXPORT_IGST = 'export_igst'    # export on payment of IGST (refundable to the exporter)
GST_LABELS = {
    GST_DOMESTIC: 'GST (18%)',
    GST_EXPORT_LUT: 'GST (0%, export under LUT)',
    GST_EXPORT_IGST: 'IGST (18%, export)',
}


def is_india(country):
    return (country or 'India').strip().lower() in INDIA_NAMES


def gst_treatment(requirement, supplier):
    """Exports (buyer outside India) are zero-rated: no GST when the
    manufacturer has a valid LUT, IGST otherwise. Everything else is a
    domestic supply at 18%."""
    if not requirement.is_export:
        return GST_DOMESTIC
    company = getattr(supplier, 'company', None) if supplier else None
    return GST_EXPORT_LUT if company and company.has_valid_lut() else GST_EXPORT_IGST


# Internal sign-off before something leaves the company (marketplace.approvals).
# Existing rows, and everything since RFQs and quotes stopped needing approval, are 'approved'.
APPROVAL_PENDING = 'pending'
APPROVAL_APPROVED = 'approved'
APPROVAL_REJECTED = 'rejected'
APPROVAL_STATUS_CHOICES = [
    (APPROVAL_PENDING, 'Awaiting approval'),
    (APPROVAL_APPROVED, 'Approved'),
    (APPROVAL_REJECTED, 'Rejected internally'),
]


# Contains requirements (RFQs) submitted by consumers
class Requirement(models.Model):
    REQUIREMENT_STATUS = [
        ('Approved', 'Approved'),
        ('Rejected', 'Rejected'),
        ('Production', 'Production'),
        ('Completed', 'Completed'),
    ]
    CURRENCY_CHOICES = [
        ('INR', 'Indian Rupee'),
        ('USD', 'US Dollar'),
        ('EUR', 'Euro'),
        ('JPY', 'Japanese Yen'),
        ('GBP', 'British Pound'),
        ('AUD', 'Australian Dollar'),
        ('CAD', 'Canadian Dollar'),
        ('CHF', 'Swiss Franc'),
        ('CNY', 'Chinese Yuan'),
        ('SEK', 'Swedish Krona'),
        ('NZD', 'New Zealand Dollar'),
        # Add more currencies as needed
    ]
    REQUEST_REASON_CHOICES = [
        ('new_product', 'New product'),
        ('second_source', 'Second source'),
        ('supplier_failure', 'Supplier failure'),
        ('benchmarking', 'Benchmarking'),
        ('other', 'Other'),
    ]
    id = models.AutoField(primary_key=True)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    title = models.CharField(max_length=200, verbose_name='Name')
    rfq_desc = models.CharField(max_length=400, verbose_name='Name')
    nda_required = models.BooleanField(default=False)
    quote_currency = models.CharField(max_length=50, choices=CURRENCY_CHOICES)
    request_reason = models.CharField(max_length=50, choices=REQUEST_REASON_CHOICES)
    parts = models.IntegerField(default=1)
    end_date = models.DateTimeField(blank=True, null=True)
    industry = models.CharField(max_length=200, blank=True, null=True)
    file = models.FileField(upload_to='requirement_files/', blank=True, null=True)
    status = models.CharField(max_length=50, blank=True, null=True, choices=REQUIREMENT_STATUS)
    # Suppliers only ever see 'approved' RFQs (services.open_requirements_for).
    approval_status = models.CharField(max_length=10, choices=APPROVAL_STATUS_CHOICES, default=APPROVAL_APPROVED)
    is_deleted = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"Requirement #{self.id} - {self.user.first_name}"

    @cached_property
    def is_export(self):
        """The buyer's company is outside India, so supplies to it are exports."""
        from accounts import team
        customer = team.buyer_profile(self.user)
        return not is_india(customer.country if customer else None)

    def total_parts_quantity(self):
        return sum(part.quantity for part in self.requirement_parts.all())

    def is_open_for_quotes(self):
        """Same rule as services.open_requirements_for: not deleted, not yet
        awarded, and quotes not yet due."""
        if self.is_deleted or self.status or self.quote.filter(is_selected=True).exists():
            return False
        return self.end_date is None or self.end_date >= timezone.now()

    def live_quotes(self):
        """Submitted quotes still in play (not drafts, not deleted, not decided)."""
        return self.quote.filter(is_deleted=False, is_draft=False, is_selected=False, status__isnull=True)

    def is_expired_without_quotes(self):
        """Quotes were due, the RFQ is still unawarded, and nobody quoted."""
        return (
            not self.is_deleted and not self.status and self.end_date is not None
            and self.end_date < timezone.now()
            and not self.quote.filter(is_deleted=False, is_draft=False).exists()
        )

    def pending_amendment(self):
        return self.amendments.filter(status=RequirementAmendment.PENDING).first()

    def is_finished(self):
        """Work on this RFQ is over: it's Completed, or its order was
        completed or cancelled. Its conversations may be closed from then."""
        return self.status == 'Completed' or self.orders.filter(status__in=['completed', 'cancelled']).exists()

    def nda_accepted_by(self, supplier):
        """Whether `supplier` has accepted this RFQ's NDA — always True
        when no NDA is required. `supplier` may be None (buyer/staff
        viewing, or a manufacturer with no profile yet)."""
        if not self.nda_required:
            return True
        return supplier is not None and self.nda_acceptances.filter(supplier=supplier).exists()


class RequirementPart(models.Model):
    TECHNOLOGY_TYPES = [
        ('Anodizing', 'Anodizing'),
        ('Full-range turning', 'Full-range turning'),
        ('Turning', 'Turning'),
        ('Milling', 'Milling'),
    ]
    MATERIAL_TYPES = [
        ('Structural steel', 'Structural steel'),
        ('Stainless steel', 'Stainless steel'),
        ('Aluminium', 'Aluminium'),
        ('Case hardening', 'Case hardening'),
    ]
    id = models.AutoField(primary_key=True)
    requirement = models.ForeignKey(Requirement, on_delete=models.CASCADE, related_name='requirement_parts')
    part_name = models.CharField(max_length=100, verbose_name='Name')
    Part_desc = models.CharField(max_length=200, blank=True, null=True)
    technology = models.CharField(max_length=50, choices=TECHNOLOGY_TYPES)
    Material = models.CharField(max_length=50, choices=MATERIAL_TYPES)
    file = models.FileField(upload_to='requirement_files/parts/', blank=True, null=True)
    quantity = models.IntegerField(default=1)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"RequirementPart #{self.id} - {self.requirement.title}"


class Quote(models.Model):
    QUOTE_STATUS = [
        ('Approved', 'Approved'),
        ('Hold', 'Hold'),
        ('Rejected', 'Rejected'),
    ]
    LEAD_TIME_UNIT_CHOICES = [
        ('days', 'Days'),
        ('weeks', 'Weeks'),
    ]
    PAYMENT_TERMS_CHOICES = [
        ('100_advance', '100% advance'),
        ('50_50', '50% advance / 50% on delivery'),
        ('net_15', 'Net 15'),
        ('net_30', 'Net 30'),
        ('net_45', 'Net 45'),
        ('against_lc', 'Against LC'),
    ]
    id = models.AutoField(primary_key=True)
    requirement = models.ForeignKey(Requirement, on_delete=models.CASCADE, related_name='quote')
    supplier = models.ForeignKey(ManufacturerProfile, on_delete=models.CASCADE, related_name='quotes')
    # Unit price. Already treated as a per-unit price elsewhere (see
    # OrderDetailView's total calc: total_quantity * quote_price) — kept as
    # one field rather than adding a parallel "unit_price" to avoid two
    # sources of truth for the same number.
    quote_price = models.DecimalField(max_digits=10, decimal_places=2)
    tooling_cost = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    lead_time_value = models.PositiveIntegerField(blank=True, null=True)
    lead_time_unit = models.CharField(max_length=10, choices=LEAD_TIME_UNIT_CHOICES, default='days')
    payment_terms = models.CharField(max_length=20, choices=PAYMENT_TERMS_CHOICES, blank=True)
    valid_until = models.DateField(blank=True, null=True)
    quote_file = models.FileField(upload_to='quote_files/', blank=True, null=True)
    is_draft = models.BooleanField(default=False)
    # When the quote was first sent to the buyer (not saved as a draft): what
    # a supplier plan's quotes-per-month limit counts (plans.access).
    submitted_at = models.DateTimeField(blank=True, null=True)
    # A user's first submission waits as a draft (so buyers can't see it)
    # with approval_status 'pending' until the owner or an admin approves.
    approval_status = models.CharField(max_length=10, choices=APPROVAL_STATUS_CHOICES, default=APPROVAL_APPROVED)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    # "Notes to buyer" — widened from a 200-char CharField to a TextField
    # (same column, no data loss) now that the quote form has more to say.
    note = models.TextField(blank=True, null=True)
    status = models.CharField(max_length=50, blank=True, null=True, choices=QUOTE_STATUS)
    is_selected = models.BooleanField(default=False)
    is_deleted = models.BooleanField(default=False)
    # Set when the buyer awards or rejects this quote (including the
    # automatic rejection of the others at award) — drives the supplier's
    # notification.
    decided_at = models.DateTimeField(blank=True, null=True)
    # Buyer asked the supplier to revise this quote. It stays undecided
    # (status stays empty) so it can still be awarded or rejected; the
    # request is cleared when the supplier submits a revision.
    revision_requested_at = models.DateTimeField(blank=True, null=True)
    revision_note = models.TextField(blank=True)
    revised_at = models.DateTimeField(blank=True, null=True)
    # Supplier chose to keep their quote as it was. Not notified to the
    # buyer; the quote simply goes back on the buyer's review pile.
    revision_declined_at = models.DateTimeField(blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"Quote #{self.id} - {self.requirement.title}"

    @property
    def is_undecided(self):
        return not self.is_selected and not self.status

    @property
    def awaiting_revision(self):
        return self.revision_requested_at is not None and self.is_undecided

    def pending_amendment_response(self):
        """A buyer change request this supplier still has to answer, if any."""
        return self.amendment_responses.filter(status='pending').select_related('amendment').first()

    @property
    def revision_was_declined(self):
        """The latest revision request was turned down (not superseded by a later revision)."""
        return (
            self.revision_declined_at is not None and self.revision_requested_at is None
            and (self.revised_at is None or self.revised_at < self.revision_declined_at)
        )

    def gst_treatment(self):
        return gst_treatment(self.requirement, self.supplier)

    def part_price_map(self):
        """{requirement part id: unit price} for the parts priced on their own (QuotePartPrice)."""
        return {p.part_id: p.unit_price for p in self.part_prices.all()}

    def price_for(self, part, prices=None):
        """This quote's unit price for one part of the RFQ."""
        prices = self.part_price_map() if prices is None else prices
        return prices.get(part.pk, self.quote_price or Decimal('0'))

    def part_lines(self, parts=None):
        """[(part, unit price, amount)] for `parts` (default: all the RFQ's parts)."""
        prices = self.part_price_map()
        parts = self.requirement.requirement_parts.order_by('pk') if parts is None else parts
        out = []
        for part in parts:
            price = self.price_for(part, prices)
            out.append((part, price, price * part.quantity))
        return out

    def parts_subtotal(self, parts=None):
        """The parts (default: all) at their prices, before tooling and GST."""
        return sum((amount for _p, _price, amount in self.part_lines(parts)), Decimal('0'))

    def get_breakdown(self, parts=None):
        """Totals for the whole quote, or for `parts` of it (an order awarded only some)."""
        quantity = sum(p.quantity for p in parts) if parts is not None else self.requirement.total_parts_quantity()
        unit_price = self.quote_price or Decimal('0')
        subtotal = self.parts_subtotal(parts) + self.tooling_cost
        treatment = self.gst_treatment()
        rate = Decimal('0') if treatment == GST_EXPORT_LUT else GST_RATE
        gst = (subtotal * rate).quantize(Decimal('0.01'))
        return {
            'quantity': quantity,
            'unit_price': unit_price,
            'priced_per_part': self.part_prices.exists(),
            'subtotal': subtotal,
            'tooling_cost': self.tooling_cost,
            'gst': gst,
            'gst_rate': rate,
            'gst_treatment': treatment,
            'gst_label': GST_LABELS[treatment],
            'total': subtotal + gst,
        }

    def lead_time_as_timedelta(self):
        if not self.lead_time_value:
            return None
        unit = 'weeks' if self.lead_time_unit == 'weeks' else 'days'
        return timedelta(**{unit: self.lead_time_value})


class QuotePartPrice(models.Model):
    """A quote's unit price for one part of a multi-part RFQ. Parts without
    one are at the quote's unit price (Quote.quote_price)."""
    quote = models.ForeignKey(Quote, on_delete=models.CASCADE, related_name='part_prices')
    part = models.ForeignKey(RequirementPart, on_delete=models.CASCADE, related_name='quoted_prices')
    unit_price = models.DecimalField(max_digits=10, decimal_places=2)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['quote', 'part'], name='one_price_per_quoted_part')]

    def __str__(self):
        return f"Quote #{self.quote_id}, part #{self.part_id}: {self.unit_price}"


class Order(models.Model):
    STATUS_CHOICES = [
        ('submitted', 'Submitted'),
        ('quoted', 'Quoted'),
        ('quote_selected', 'Quote Selected'),
        ('in_production', 'In Production'),
        ('payment_pending', 'Payment Pending'),
        ('paid', 'Paid'),
        ('completed', 'Completed'),
        ('cancelled', 'Cancelled'),
    ]

    # Shop-floor production tracking. Deliberately a plain field, not a
    # second FSMField: these 6 stages are a strictly linear checklist
    # advanced by one "mark complete" button, and keeping this independent
    # of the commercial `status` FSM above avoids entangling two different
    # state machines. Nothing here auto-triggers `status` transitions or
    # vice versa (see `start_production()`, which seeds this at the one
    # point the two intentionally intersect).
    PRODUCTION_STAGE_CHOICES = [
        ('order_confirmed', 'Order confirmed'),
        ('material_received', 'Material received'),
        ('machining', 'Machining'),
        ('finishing_qc', 'Finishing & QC'),
        ('dispatched', 'Dispatched'),
        ('delivered', 'Delivered'),
    ]
    PRODUCTION_STAGES = [key for key, _ in PRODUCTION_STAGE_CHOICES]

    # Button text for moving the order *to* each status.
    ACTION_LABELS = {
        'quoted': 'Mark as quoted',
        'quote_selected': 'Confirm selected quote',
        'in_production': 'Start production',
        'payment_pending': 'Request payment',
        'paid': 'Mark as paid',
        'completed': 'Mark order completed',
        'cancelled': 'Cancel order',
    }

    COURIER_CHOICES = [
        ('delhivery', 'Delhivery'),
        ('bluedart', 'Blue Dart'),
        ('dtdc', 'DTDC'),
        ('fedex', 'FedEx'),
        ('other', 'Other'),
    ]

    billno = models.AutoField(primary_key=True)
    requirement = models.ForeignKey(Requirement, on_delete=models.CASCADE, related_name='orders')
    quote = models.ForeignKey(Quote, on_delete=models.CASCADE, related_name='orders')
    # The parts awarded, when the buyer gave the supplier only some of the RFQ
    # (an ERP RFQ split between suppliers). None listed: all of them.
    parts = models.ManyToManyField(RequirementPart, blank=True, related_name='awarded_in_orders')
    supplier = models.ForeignKey(ManufacturerProfile, on_delete=models.CASCADE, related_name='orders')
    customer = models.ForeignKey(ConsumerProfile, on_delete=models.CASCADE, related_name='orders')
    status = FSMField(default='submitted', choices=STATUS_CHOICES)
    production_stage = models.CharField(max_length=20, choices=PRODUCTION_STAGE_CHOICES, default='order_confirmed')
    ship_by_date = models.DateField(blank=True, null=True)
    courier = models.CharField(max_length=20, choices=COURIER_CHOICES, blank=True)
    courier_other = models.CharField(max_length=50, blank=True)
    tracking_number = models.CharField(max_length=60, blank=True)
    eway_bill_number = models.CharField(max_length=30, blank=True)
    # The buyer's ERP purchase order raised from this award (purchase.marketplace).
    erp_purchase_order = models.OneToOneField('purchase.PurchaseOrder', on_delete=models.SET_NULL, null=True, blank=True,
                                              related_name='marketplace_order')
    # The 5 fixed QC checks (QC_CHECKLIST_ITEMS), stored on the order as a
    # list of {"label", "checked", "checked_at", "checked_by"} — they never
    # vary per order, so they don't need a table of their own.
    qc_checklist = models.JSONField(default=list, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def awarded_parts(self):
        """The parts this order is for: those awarded, else all of the RFQ's."""
        chosen = list(self.parts.order_by('pk'))
        return chosen or list(self.requirement.requirement_parts.order_by('pk'))

    def part_lines(self):
        """[(part, unit price, amount)] for what's on the order."""
        return self.quote.part_lines(self.awarded_parts())

    def get_breakdown(self):
        """The order's totals: the awarded parts at the quote's prices, its tooling and GST."""
        return self.quote.get_breakdown(self.awarded_parts())

    def __str__(self):
        return "Order no: " + str(self.billno)

    def get_items_list(self):
        return self.awarded_parts()

    def _log(self, from_status, to_status, note=''):
        OrderEvent.objects.create(order=self, kind=OrderEvent.KIND_STATUS, from_value=from_status, to_value=to_status, note=note or '')

    def status_events(self):
        return self.events.filter(kind=OrderEvent.KIND_STATUS)

    def stage_events(self):
        return self.events.filter(kind=OrderEvent.KIND_STAGE)

    def production_progress_percent(self):
        index = self.PRODUCTION_STAGES.index(self.production_stage)
        return (index + 1) * 100 // len(self.PRODUCTION_STAGES)

    def next_production_stage(self):
        index = self.PRODUCTION_STAGES.index(self.production_stage)
        if index + 1 >= len(self.PRODUCTION_STAGES):
            return None
        return self.PRODUCTION_STAGES[index + 1]

    def advance_production_stage(self, note=''):
        """Plain (non-FSM) forward-only advance of the shop-floor tracker.
        Gate calling this on `status in ('in_production', 'payment_pending',
        'paid')` in the view/template — nothing here enforces that, by
        design, since the two fields are intentionally independent."""
        next_stage = self.next_production_stage()
        if next_stage is None:
            return False
        from_stage = self.production_stage
        self.production_stage = next_stage
        self.save(update_fields=['production_stage', 'updated_at'])
        OrderEvent.objects.create(order=self, kind=OrderEvent.KIND_STAGE, from_value=from_stage, to_value=next_stage, note=note or '')
        return True

    def _seed_qc_checklist(self):
        existing = {item['label'] for item in self.qc_checklist}
        for label in QC_CHECKLIST_ITEMS:
            if label not in existing:
                self.qc_checklist.append({'label': label, 'checked': False, 'checked_at': None, 'checked_by': None, 'checked_by_name': ''})

    def toggle_qc_item(self, index, user):
        """Flips one checklist item and records who did it. Returns False for an unknown index."""
        if not 0 <= index < len(self.qc_checklist):
            return False
        item = self.qc_checklist[index]
        item['checked'] = not item['checked']
        if item['checked']:
            item['checked_at'] = timezone.now().isoformat()
            item['checked_by'] = user.pk
            item['checked_by_name'] = user.get_full_name() or user.email
        else:
            item.update({'checked_at': None, 'checked_by': None, 'checked_by_name': ''})
        self.save(update_fields=['qc_checklist', 'updated_at'])
        return True

    @transition(field=status, source='submitted', target='quoted')
    def mark_quoted(self, note=''):
        self._log('submitted', 'quoted', note)

    @transition(field=status, source='quoted', target='quote_selected')
    def select_quote(self, note=''):
        self._log('quoted', 'quote_selected', note)

    @transition(field=status, source='quote_selected', target='in_production')
    def start_production(self, note=''):
        self._log('quote_selected', 'in_production', note)
        self._seed_qc_checklist()
        lead_time = self.quote.lead_time_as_timedelta()
        if lead_time is not None:
            self.ship_by_date = timezone.now().date() + lead_time

    @transition(field=status, source='in_production', target='payment_pending')
    def request_payment(self, note=''):
        self._log('in_production', 'payment_pending', note)

    @transition(field=status, source='payment_pending', target='paid')
    def mark_paid(self, note=''):
        self._log('payment_pending', 'paid', note)

    @transition(field=status, source='paid', target='completed')
    def complete(self, note=''):
        self._log('paid', 'completed', note)

    @transition(field=status, source=[
        'submitted', 'quoted', 'quote_selected', 'in_production', 'payment_pending',
    ], target='cancelled')
    def cancel(self, note=''):
        self._log(self.status, 'cancelled', note)


class OrderEvent(models.Model):
    """One timeline for everything that happens to an order: a commercial
    status change (kind "status", e.g. quoted -> quote_selected) or a
    shop-floor stage change (kind "stage", e.g. machining -> finishing_qc)."""
    KIND_STATUS = 'status'
    KIND_STAGE = 'stage'
    KIND_CHOICES = [(KIND_STATUS, 'Status change'), (KIND_STAGE, 'Production stage change')]

    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name='events')
    kind = models.CharField(max_length=10, choices=KIND_CHOICES)
    from_value = models.CharField(max_length=30, blank=True)
    to_value = models.CharField(max_length=30)
    note = models.CharField(max_length=200, blank=True)
    changed_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['changed_at', 'pk']
        indexes = [models.Index(fields=['order', 'kind'])]

    def __str__(self):
        return f"Order #{self.order_id} {self.kind}: {self.from_value or '-'} -> {self.to_value}"

    def to_label(self):
        labels = dict(Order.STATUS_CHOICES if self.kind == self.KIND_STATUS else Order.PRODUCTION_STAGE_CHOICES)
        return labels.get(self.to_value, self.to_value)

    def from_label(self):
        labels = dict(Order.STATUS_CHOICES if self.kind == self.KIND_STATUS else Order.PRODUCTION_STAGE_CHOICES)
        return labels.get(self.from_value, self.from_value)


# Fixed, not manufacturer-configurable — matches the QC checklist shown in
# the manufacturer dashboard mockup. Seeded onto Order.qc_checklist in
# Order.start_production().
QC_CHECKLIST_ITEMS = [
    "First article inspection passed",
    "Dimensional report attached",
    "Material certification verified",
    "Visual / cosmetic inspection passed",
    "Packaging inspected",
]


class ProductionUpdate(models.Model):
    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name='updates')
    author = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True)
    body = models.TextField()
    photo = models.ImageField(upload_to='order_updates/photos/', blank=True, null=True)
    document = models.FileField(upload_to='order_updates/documents/', blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f"Update on order #{self.order_id} by {self.author}"


class MessageThread(models.Model):
    """One conversation between a buyer and a supplier, scoped to the RFQ
    they're discussing — matches how every thread in the buyer/supplier
    messaging screens is grouped (always shown with its RFQ or order, never
    as a bare DM). Read state is tracked per side with a single timestamp
    rather than per-message flags, since there are only ever two
    participants."""
    requirement = models.ForeignKey(Requirement, on_delete=models.CASCADE, related_name='message_threads')
    supplier = models.ForeignKey(ManufacturerProfile, on_delete=models.CASCADE, related_name='message_threads')
    buyer_last_read_at = models.DateTimeField(blank=True, null=True)
    supplier_last_read_at = models.DateTimeField(blank=True, null=True)
    # Set automatically when the order is completed/cancelled, or by either
    # participant once the RFQ is finished (see Requirement.is_finished).
    # A closed thread is read-only: no new messages, no deletions.
    closed_at = models.DateTimeField(blank=True, null=True)
    closed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = [('requirement', 'supplier')]
        ordering = ['-created_at']

    def __str__(self):
        return f"Thread: requirement #{self.requirement_id} <-> supplier #{self.supplier_id}"

    @property
    def is_closed(self):
        return self.closed_at is not None

    def can_be_closed(self):
        return not self.is_closed and self.requirement.is_finished()

    def close(self, user=None):
        self.closed_at = timezone.now()
        self.closed_by = user
        self.save(update_fields=['closed_at', 'closed_by'])

    def is_participant(self, user):
        """Anyone on the buyer's or the supplier's company account."""
        from accounts import team
        return team.is_teammate(user, self.requirement.user_id) or team.is_teammate(user, self.supplier.user_id)

    def _is_buyer_side(self, user):
        from accounts import team
        return team.is_teammate(user, self.requirement.user_id)

    def last_message(self):
        return self.messages.order_by('-created_at', '-pk').first()

    def unread_count_for(self, user):
        """Messages from the other side newer than this side's last read.
        Read state is per side, so a colleague opening the thread counts as
        the company having read it."""
        from accounts import team
        is_buyer = self._is_buyer_side(user)
        last_read = self.buyer_last_read_at if is_buyer else self.supplier_last_read_at
        qs = self.messages.exclude(sender_id__in=team.team_user_ids(user)).filter(is_deleted=False)
        if last_read:
            qs = qs.filter(created_at__gt=last_read)
        return qs.count()

    def mark_read_for(self, user):
        now = timezone.now()
        field = 'buyer_last_read_at' if self._is_buyer_side(user) else 'supplier_last_read_at'
        setattr(self, field, now)
        self.save(update_fields=[field])


def message_attachment_path(instance, filename):
    # Random name so storage URLs can't be guessed; downloads go through
    # MessageAttachmentDownloadView, which checks the viewer is a participant.
    ext = os.path.splitext(filename)[1].lower()[:10]
    return f"message_attachments/{uuid.uuid4().hex}{ext}"


class Message(models.Model):
    thread = models.ForeignKey(MessageThread, on_delete=models.CASCADE, related_name='messages')
    sender = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='+')
    body = models.TextField(blank=True)
    attachment = models.FileField(upload_to=message_attachment_path, blank=True)
    attachment_name = models.CharField(max_length=255, blank=True)
    attachment_content_type = models.CharField(max_length=100, blank=True)
    attachment_size = models.PositiveIntegerField(default=0)
    is_deleted = models.BooleanField(default=False)
    deleted_at = models.DateTimeField(blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['created_at']

    def __str__(self):
        return f"Message #{self.pk} on thread #{self.thread_id}"

    @property
    def has_attachment(self):
        return bool(self.attachment) and not self.is_deleted

    def soft_delete(self):
        """Keeps the row (so the conversation still shows "message deleted"
        in place) but wipes the text and removes the stored file."""
        if self.attachment:
            self.attachment.delete(save=False)
        self.body = ''
        self.attachment_name = ''
        self.attachment_content_type = ''
        self.attachment_size = 0
        self.is_deleted = True
        self.deleted_at = timezone.now()
        self.save()


class NotificationRead(models.Model):
    """Read state for the derived notification feed (services.notification_feed).
    The feed itself isn't stored — each event has a stable key such as
    "quote:12" or "order-status:7", and a row here means this user has read
    that event."""
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='notification_reads')
    key = models.CharField(max_length=64)
    read_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = [('user', 'key')]

    def __str__(self):
        return f"{self.user} read {self.key}"


class RequirementAmendment(models.Model):
    """A buyer's edit to an RFQ that already has quotes. The RFQ is NOT
    changed when this is created: each quoting supplier accepts (with
    updated pricing) or rejects it, and the changes are applied to the RFQ
    only when the buyer accepts a supplier's updated pricing.

    `changes` holds only what differs, e.g.
    {"requirement": {"quote_currency": {"old": "INR", "new": "USD"}},
     "parts": {"12": {"quantity": {"old": 250, "new": 400}}}}"""
    PENDING = 'pending'
    APPLIED = 'applied'
    WITHDRAWN = 'withdrawn'
    CLOSED = 'closed'
    STATUS_CHOICES = [
        (PENDING, 'Awaiting suppliers'),
        (APPLIED, 'Applied'),
        (WITHDRAWN, 'Withdrawn by buyer'),
        (CLOSED, 'Closed when the RFQ was awarded'),
    ]

    # Editable through a change request, with the labels shown in the UI.
    REQUIREMENT_FIELDS = {
        'title': 'Title', 'rfq_desc': 'Description', 'quote_currency': 'Currency',
        'request_reason': 'Reason for request', 'industry': 'Industry', 'nda_required': 'NDA required',
    }
    PART_FIELDS = {
        'part_name': 'Part name', 'Part_desc': 'Part description', 'technology': 'Process',
        'Material': 'Material', 'quantity': 'Quantity',
    }

    requirement = models.ForeignKey(Requirement, on_delete=models.CASCADE, related_name='amendments')
    proposed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name='+')
    changes = models.JSONField()
    status = models.CharField(max_length=12, choices=STATUS_CHOICES, default=PENDING)
    created_at = models.DateTimeField(auto_now_add=True)
    applied_at = models.DateTimeField(blank=True, null=True)
    closed_at = models.DateTimeField(blank=True, null=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f"Amendment #{self.pk} to RFQ-{self.requirement_id} ({self.status})"

    def change_rows(self):
        """Flat, display-ready list: [{"label", "old", "new"}, ...]."""
        rows = []
        for field, diff in self.changes.get('requirement', {}).items():
            rows.append({'label': self.REQUIREMENT_FIELDS.get(field, field), 'old': _display(diff['old']), 'new': _display(diff['new'])})
        parts = {str(p.pk): p for p in self.requirement.requirement_parts.all()}
        for part_pk, fields in self.changes.get('parts', {}).items():
            part = parts.get(part_pk)
            name = part.part_name if part else f"Part #{part_pk}"
            for field, diff in fields.items():
                rows.append({'label': f"{name} \u00b7 {self.PART_FIELDS.get(field, field)}", 'old': _display(diff['old']), 'new': _display(diff['new'])})
        return rows

    def apply(self):
        """Writes the proposed values onto the RFQ and its parts."""
        requirement = self.requirement
        for field, diff in self.changes.get('requirement', {}).items():
            setattr(requirement, field, diff['new'])
        requirement.save()
        for part in requirement.requirement_parts.filter(pk__in=[int(pk) for pk in self.changes.get('parts', {})]):
            for field, diff in self.changes['parts'][str(part.pk)].items():
                setattr(part, field, diff['new'])
            part.save()
        self.status = self.APPLIED
        self.applied_at = timezone.now()
        self.save(update_fields=['status', 'applied_at'])

    def close(self, status):
        self.status = status
        self.closed_at = timezone.now()
        self.save(update_fields=['status', 'closed_at'])
        self.responses.filter(status__in=[AmendmentResponse.PENDING, AmendmentResponse.ACCEPTED]).update(status=AmendmentResponse.CLOSED)


def _display(value):
    if value is True:
        return 'Yes'
    if value is False:
        return 'No'
    return '\u2014' if value in (None, '') else value


class AmendmentResponse(models.Model):
    """One quoting supplier's answer to a change request, and then the
    buyer's decision on the updated pricing if the supplier accepted."""
    PENDING = 'pending'                  # waiting on the supplier
    REJECTED = 'rejected'                # supplier won't quote on the changed RFQ
    ACCEPTED = 'accepted'                # supplier sent new pricing; waiting on the buyer
    BUYER_ACCEPTED = 'buyer_accepted'    # buyer took the new pricing: RFQ and quote updated
    BUYER_DECLINED = 'buyer_declined'    # buyer kept the old details
    CLOSED = 'closed'                    # change request withdrawn or RFQ awarded first
    STATUS_CHOICES = [
        (PENDING, 'Waiting for supplier'),
        (REJECTED, 'Supplier rejected the changes'),
        (ACCEPTED, 'New pricing sent — waiting for buyer'),
        (BUYER_ACCEPTED, 'Buyer accepted the new pricing'),
        (BUYER_DECLINED, 'Buyer kept the original details'),
        (CLOSED, 'Closed'),
    ]
    # The quote fields a supplier re-prices when accepting.
    PRICING_FIELDS = ['quote_price', 'tooling_cost', 'lead_time_value', 'lead_time_unit', 'payment_terms', 'valid_until']

    amendment = models.ForeignKey(RequirementAmendment, on_delete=models.CASCADE, related_name='responses')
    quote = models.ForeignKey(Quote, on_delete=models.CASCADE, related_name='amendment_responses')
    status = models.CharField(max_length=16, choices=STATUS_CHOICES, default=PENDING)
    supplier_note = models.TextField(blank=True)
    quote_price = models.DecimalField(max_digits=10, decimal_places=2, blank=True, null=True)
    tooling_cost = models.DecimalField(max_digits=10, decimal_places=2, blank=True, null=True)
    lead_time_value = models.PositiveIntegerField(blank=True, null=True)
    lead_time_unit = models.CharField(max_length=10, choices=Quote.LEAD_TIME_UNIT_CHOICES, blank=True)
    payment_terms = models.CharField(max_length=20, choices=Quote.PAYMENT_TERMS_CHOICES, blank=True)
    valid_until = models.DateField(blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)
    responded_at = models.DateTimeField(blank=True, null=True)
    buyer_decided_at = models.DateTimeField(blank=True, null=True)

    class Meta:
        unique_together = [('amendment', 'quote')]
        ordering = ['created_at']

    def __str__(self):
        return f"Response to amendment #{self.amendment_id} for quote #{self.quote_id} ({self.status})"

    def pricing_rows(self):
        """Old vs new pricing for the buyer to compare."""
        quote = self.quote
        currency = self.amendment.requirement.quote_currency
        return [
            {'label': 'Unit price', 'old': f"{currency} {quote.quote_price}", 'new': f"{currency} {self.quote_price}"},
            {'label': 'Tooling / setup', 'old': f"{currency} {quote.tooling_cost}", 'new': f"{currency} {self.tooling_cost}"},
            {'label': 'Lead time', 'old': _lead_time(quote.lead_time_value, quote.lead_time_unit), 'new': _lead_time(self.lead_time_value, self.lead_time_unit)},
            {'label': 'Payment terms', 'old': quote.get_payment_terms_display() or '\u2014', 'new': self.get_payment_terms_display() or '\u2014'},
            {'label': 'Valid until', 'old': quote.valid_until or '\u2014', 'new': self.valid_until or '\u2014'},
        ]

    def apply_pricing(self):
        for field in self.PRICING_FIELDS:
            setattr(self.quote, field, getattr(self, field))
        self.quote.revised_at = timezone.now()
        self.quote.save()


def _lead_time(value, unit):
    return f"{value} {unit}" if value else '\u2014'


class RFQDecline(models.Model):
    requirement = models.ForeignKey(Requirement, on_delete=models.CASCADE, related_name='declines')
    supplier = models.ForeignKey(ManufacturerProfile, on_delete=models.CASCADE, related_name='rfq_declines')
    reason = models.CharField(max_length=200, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = [('requirement', 'supplier')]

    def __str__(self):
        return f"Decline: requirement #{self.requirement_id} by supplier #{self.supplier_id}"


class RequirementNDAAcceptance(models.Model):
    """Records that a manufacturer accepted an NDA'd RFQ's terms. Until
    this row exists for a given supplier, the RFQ page shows only the
    summary — nda_required was previously stored and displayed but never
    actually enforced anywhere, so the master file and every part's
    description and drawing were reachable by anyone who could open the
    RFQ at all."""
    requirement = models.ForeignKey(Requirement, on_delete=models.CASCADE, related_name='nda_acceptances')
    supplier = models.ForeignKey(ManufacturerProfile, on_delete=models.CASCADE, related_name='nda_acceptances')
    accepted_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = [('requirement', 'supplier')]

    def __str__(self):
        return f"NDA accepted: requirement #{self.requirement_id} by supplier #{self.supplier_id}"


class SupplierReview(models.Model):
    """The buyer's rating of the manufacturer on a completed order — one per
    order. The supplier is reached through the order, so ratings can't be
    attached to a manufacturer the buyer never actually worked with."""
    RATING_CHOICES = [(n, str(n)) for n in range(1, 6)]

    order = models.OneToOneField(Order, on_delete=models.CASCADE, related_name='review')
    rating = models.PositiveSmallIntegerField(choices=RATING_CHOICES)
    comment = models.TextField(max_length=1000, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"Review of order #{self.order_id}: {self.rating}/5"


class ExchangeRate(models.Model):
    """INR per one unit of a currency, maintained by staff in the admin.
    Reports convert completed-order values to INR with the current rate;
    INR itself needs no row. A currency without a row is left out of INR
    totals and flagged on the report rather than guessed."""
    currency = models.CharField(max_length=3, unique=True, choices=[c for c in Requirement.CURRENCY_CHOICES if c[0] != 'INR'])
    inr_per_unit = models.DecimalField(max_digits=14, decimal_places=6)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['currency']

    def __str__(self):
        return f"1 {self.currency} = ₹{self.inr_per_unit}"


class DocumentSequence(models.Model):
    """Gap-free running number per issuer, document kind and Indian
    financial year (April–March), e.g. a manufacturer's invoices for FY
    2026-27. Rows are locked with select_for_update while a number is taken."""
    issuer_key = models.CharField(max_length=40)  # "buyer:<ConsumerProfile id>" or "supplier:<ManufacturerProfile id>"
    kind = models.CharField(max_length=10)
    financial_year = models.CharField(max_length=4)  # "2627" for FY 2026-27
    last_number = models.PositiveIntegerField(default=0)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['issuer_key', 'kind', 'financial_year'], name='unique_document_sequence')]

    def __str__(self):
        return f"{self.issuer_key} {self.kind} FY{self.financial_year}: {self.last_number}"


def order_document_path(instance, filename):
    # Random name: document.number (e.g. "PO-2627-0001") is per-issuer, not
    # globally unique, so two companies' first PO would otherwise share one
    # storage key and, on a backend that overwrites same-name uploads,
    # buyer A's download could start serving buyer B's PO. The number stays
    # the friendly name shown to the user via the download view's
    # `filename=`, never the storage key.
    ext = os.path.splitext(filename)[1].lower() or '.pdf'
    return f"order_documents/{uuid.uuid4().hex}{ext}"


class OrderDocument(models.Model):
    """A purchase order (issued by the buyer at award) or a GST tax invoice
    (issued by the manufacturer at dispatch). Party details, lines and tax
    are copied in when the document is created, as the Company model
    requires, so a later profile edit or GST re-verification never changes
    an issued document. The PDF is rendered from these copies."""
    PURCHASE_ORDER = 'po'
    INVOICE = 'invoice'
    KIND_CHOICES = [(PURCHASE_ORDER, 'Purchase order'), (INVOICE, 'Tax invoice')]

    order = models.ForeignKey(Order, on_delete=models.PROTECT, related_name='documents')
    kind = models.CharField(max_length=10, choices=KIND_CHOICES)
    number = models.CharField(max_length=16)  # GST caps invoice numbers at 16 characters
    issuer_key = models.CharField(max_length=40)
    issued_at = models.DateTimeField(default=timezone.now)
    seller = models.JSONField()
    buyer = models.JSONField()
    details = models.JSONField()  # references, terms, lines and tax breakdown
    currency = models.CharField(max_length=3)
    total = models.DecimalField(max_digits=14, decimal_places=2)
    pdf = models.FileField(upload_to=order_document_path, blank=True)

    class Meta:
        ordering = ['issued_at']
        constraints = [
            models.UniqueConstraint(fields=['order', 'kind'], name='one_document_of_each_kind_per_order'),
            models.UniqueConstraint(fields=['issuer_key', 'kind', 'number'], name='unique_document_number_per_issuer'),
        ]

    def __str__(self):
        return f"{self.get_kind_display()} {self.number} (order #{self.order_id})"


class ApprovalRequest(models.Model):
    """Something a team member did that waits for the owner's or an
    admin's sign-off before it takes effect — see
    marketplace.approvals for what each kind does on approval. Belongs to
    the requester's company (buyer or supplier, exactly one)."""
    RFQ = 'rfq'
    QUOTE = 'quote'
    AWARD = 'award'
    PAYMENT = 'payment'
    KIND_CHOICES = [
        (RFQ, 'Send RFQ to suppliers'),
        (QUOTE, 'Send quote to buyer'),
        (AWARD, 'Award quote'),
        (PAYMENT, 'Confirm payment'),
    ]
    PENDING = 'pending'
    APPROVED = 'approved'
    REJECTED = 'rejected'
    CANCELLED = 'cancelled'
    STATUS_CHOICES = [
        (PENDING, 'Pending'),
        (APPROVED, 'Approved'),
        (REJECTED, 'Rejected'),
        (CANCELLED, 'Cancelled'),
    ]

    kind = models.CharField(max_length=10, choices=KIND_CHOICES)
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default=PENDING)
    buyer = models.ForeignKey(ConsumerProfile, on_delete=models.CASCADE, null=True, blank=True, related_name='approval_requests')
    supplier = models.ForeignKey(ManufacturerProfile, on_delete=models.CASCADE, null=True, blank=True, related_name='approval_requests')
    requirement = models.ForeignKey(Requirement, on_delete=models.CASCADE, null=True, blank=True, related_name='approval_requests')
    quote = models.ForeignKey(Quote, on_delete=models.CASCADE, null=True, blank=True, related_name='approval_requests')
    order = models.ForeignKey(Order, on_delete=models.CASCADE, null=True, blank=True, related_name='approval_requests')
    # Kind-specific detail: a quote revision's new values, or the change
    # request whose pricing an award accepts.
    payload = models.JSONField(default=dict, blank=True)
    requested_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name='+')
    note = models.TextField(blank=True)
    decided_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    decided_at = models.DateTimeField(null=True, blank=True)
    decision_note = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']
        indexes = [models.Index(fields=['buyer', 'status']), models.Index(fields=['supplier', 'status'])]

    def __str__(self):
        return f"{self.get_kind_display()} #{self.pk} ({self.status})"

    @property
    def is_revision(self):
        return self.kind == self.QUOTE and 'revision' in self.payload


class QuoteRevision(models.Model):
    """What a quote said before a change the buyer could already see — the
    revision history on supplier plans with advanced quote management."""
    quote = models.ForeignKey(Quote, on_delete=models.CASCADE, related_name='revisions')
    quote_price = models.DecimalField(max_digits=10, decimal_places=2)
    # {requirement part id: unit price} for parts that were priced on their own (QuotePartPrice).
    part_prices = models.JSONField(default=dict, blank=True)
    tooling_cost = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    lead_time_value = models.PositiveIntegerField(blank=True, null=True)
    lead_time_unit = models.CharField(max_length=10, blank=True)
    payment_terms = models.CharField(max_length=20, blank=True)
    valid_until = models.DateField(blank=True, null=True)
    note = models.TextField(blank=True)
    changed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']

    @classmethod
    def snapshot(cls, quote, user):
        """Records `quote` as it is in the database now, before a change."""
        current = Quote.objects.get(pk=quote.pk)
        return cls.objects.create(
            quote=current, quote_price=current.quote_price, tooling_cost=current.tooling_cost,
            lead_time_value=current.lead_time_value, lead_time_unit=current.lead_time_unit or '',
            payment_terms=current.payment_terms or '', valid_until=current.valid_until, note=current.note or '',
            part_prices={str(k): str(v) for k, v in current.part_price_map().items()}, changed_by=user,
        )

    def part_price_rows(self):
        """[(part name, unit price)] for the parts priced on their own, for the history."""
        if not self.part_prices:
            return []
        names = dict(RequirementPart.objects.filter(pk__in=[int(k) for k in self.part_prices]).values_list('pk', 'part_name'))
        return [(names.get(int(k), f"Part #{k}"), v) for k, v in self.part_prices.items()]


class QuoteTemplate(models.Model):
    """A supplier's reusable quote terms, to prefill new quotes from."""
    supplier = models.ForeignKey(ManufacturerProfile, on_delete=models.CASCADE, related_name='quote_templates')
    name = models.CharField(max_length=100)
    tooling_cost = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    lead_time_value = models.PositiveIntegerField(blank=True, null=True)
    lead_time_unit = models.CharField(max_length=10, choices=Quote.LEAD_TIME_UNIT_CHOICES, default='days')
    payment_terms = models.CharField(max_length=20, choices=Quote.PAYMENT_TERMS_CHOICES, blank=True)
    valid_for_days = models.PositiveIntegerField(blank=True, null=True)
    note = models.TextField(blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['name']
        constraints = [models.UniqueConstraint(fields=['supplier', 'name'], name='quotetemplate_unique_name')]

    def __str__(self):
        return self.name

    def initial(self):
        """Form initial data for a new quote."""
        data = {
            'tooling_cost': self.tooling_cost, 'lead_time_value': self.lead_time_value,
            'lead_time_unit': self.lead_time_unit, 'payment_terms': self.payment_terms, 'note': self.note,
        }
        if self.valid_for_days:
            data['valid_until'] = timezone.localdate() + timedelta(days=self.valid_for_days)
        return data


class RFQAlertPreference(models.Model):
    """What a supplier wants RFQ alerts about, on plans with advanced RFQ
    alerts. Empty lists mean "anything that matches our capabilities"."""
    supplier = models.OneToOneField(ManufacturerProfile, on_delete=models.CASCADE, related_name='rfq_alert_preference')
    processes = models.JSONField(default=list, blank=True)
    materials = models.JSONField(default=list, blank=True)
    min_quantity = models.PositiveIntegerField(blank=True, null=True)
    updated_at = models.DateTimeField(auto_now=True)
