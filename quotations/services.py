"""Every change to quotations and RFQs goes through here. Callers
(quotations.api) have checked the subscription allows changes; this
checks permissions against the other company and applies the rules."""
from datetime import timedelta
from decimal import Decimal

from django.db import transaction
from django.utils import timezone

from accounts.models import Company
from inventory import services as inventory
from inventory.models import GST_RATE_VALUES, Item
from organizations import access
from purchase import services as purchase
from purchase.models import PurchaseOrder
from purchase.services import _decimal, apply_totals, is_interstate, next_number, place_of_supply
from sales import currency
from sales import services as sales
from sales.models import SalesOrder

from .models import (Quotation, QuotationLine, QuotationLineOperation, QuoteTemplate, Rfq, RfqAmendment, RfqLine, RfqQuoteLine, RfqQuoteRevision,
                     RfqSupplier)
from . import marketplace as market

ZERO = Decimal('0')
MAX_LINES = 100
MAX_SUPPLIERS = 10
MAX_OPERATIONS = 30  # cost working steps on one line
DEFAULT_VALIDITY_DAYS = 30
Q = Quotation


class QuotationError(Exception):
    """A change that isn't allowed; the message says why."""


def _check(membership, code, counterparty=None):
    decision = access.check(membership, code, counterparty)
    if not decision:
        raise QuotationError(decision.reason)


def _wrap(fn, *args, **kwargs):
    """Runs a purchase or sales service, turning its error into ours."""
    try:
        return fn(*args, **kwargs)
    except (purchase.PurchaseError, sales.SalesError) as exc:
        raise QuotationError(str(exc))


def expired(q, today=None):
    return q.status == Q.Status.SENT and q.valid_until < (today or timezone.localdate())


# --- Sales quotations ---------------------------------------------------------------------------

def _locked(q, *statuses):
    q = Q.objects.select_for_update().get(pk=q.pk)
    if statuses and q.status not in statuses:
        raise QuotationError(f"This quotation is {q.get_status_display().lower()}.")
    return q


def _number(value, what, where):
    if value in (None, ''):
        return ZERO
    try:
        number = Decimal(str(value))
    except Exception:
        raise QuotationError(f"{where}: enter {what} as a number.")
    if not number.is_finite() or number < 0:
        raise QuotationError(f"{where}: {what} can't be negative.")
    if number >= Decimal('1e8'):
        raise QuotationError(f"{where}: {what} is too large.")
    return number


def _operations(company, rows):
    """Each line's cost workings (QuotationLineOperation, unsaved), from the
    lines' `operations`, in the order given."""
    from jobs.services import _partner
    from production.models import Process
    wanted = [o.get('process_id') for r in rows for o in (r.get('operations') or [])]
    processes = {p.pk: p for p in Process.objects.filter(company=company, pk__in=[w for w in wanted if w])}
    out = []
    for n, row in enumerate(rows, start=1):
        steps = row.get('operations') or []
        if len(steps) > MAX_OPERATIONS:
            raise QuotationError(f"Line {n}: up to {MAX_OPERATIONS} cost working steps.")
        line_ops = []
        for k, step in enumerate(steps, start=1):
            where = f"Line {n}, step {k}"
            process = None
            if step.get('process_id'):
                process = processes.get(step['process_id'])
                if process is None:
                    raise QuotationError(f"{where}: choose one of your processes.")
            vendor = None
            if step.get('vendor_id'):
                vendor = _partner(company, step['vendor_id'], as_customer=False)
                if vendor is None:
                    raise QuotationError(f"{where}: the vendor must be one of your suppliers.")
            description = ' '.join((step.get('description') or '').split())[:100]
            hours = _number(step.get('hours_per_unit'), 'the hours a piece', where)
            rate = step.get('rate_per_hour')
            if rate in (None, '') and process is not None:
                rate = process.rate_per_hour  # the process's own rate when none is given
            rate = _number(rate, 'the rate per hour', where)
            cost = _number(step.get('cost_per_unit'), 'the cost a piece', where)
            if not (process or description or vendor):
                raise QuotationError(f"{where}: choose a process or say what it is.")
            line_ops.append(QuotationLineOperation(sequence=k, process=process, description=description, hours_per_unit=hours,
                                                   rate_per_hour=rate, cost_per_unit=cost, vendor=vendor))
        out.append(line_ops)
    return out


def _save_operations(lines, operations):
    rows = []
    for line, ops in zip(lines, operations):
        for op in ops:
            op.line = line
            rows.append(op)
    QuotationLineOperation.objects.bulk_create(rows)


@transaction.atomic
def save_quotation(membership, q, data):
    """Creates a draft quotation, or updates a draft."""
    company = membership.company
    if q.pk:
        q = _locked(q, Q.Status.DRAFT)
    customer = Company.objects.filter(pk=data.get('customer_id')).first()
    if customer is None or customer.pk == company.pk:
        raise QuotationError("Choose a customer.")
    _check(membership, 'quotation.create', counterparty=customer)
    warehouse = inventory.store(company, data.get('dispatch_from_id'))
    if warehouse is None:
        raise QuotationError("Choose the warehouse you'd supply from.")
    quote_date = data.get('quote_date') or timezone.localdate()
    valid_until = data.get('valid_until') or quote_date + timedelta(days=DEFAULT_VALIDITY_DAYS)
    if valid_until < quote_date:
        raise QuotationError("It can't be valid until before it's dated.")
    rows = data.get('lines') or []
    if len(rows) > MAX_LINES:
        raise QuotationError(f"A quotation can have up to {MAX_LINES} lines.")
    # Same checks as a sales order's lines (rate defaults to the item's sale price).
    order_lines = _wrap(sales._order_lines, company, rows)
    operations = _operations(company, rows)

    q.company, q.customer, q.dispatch_from = company, customer, warehouse
    q.quote_date, q.valid_until = quote_date, valid_until
    q.enquiry_reference = (data.get('enquiry_reference') or '').strip()[:100]
    relationship = sales._relationship(company, customer)
    terms = data.get('payment_terms_days')
    q.payment_terms_days = terms if terms is not None else (relationship.payment_terms_days if relationship else None)
    q.delivery_days = data.get('delivery_days')
    q.terms = (data.get('terms') or '').strip()
    q.notes = (data.get('notes') or '').strip()
    q.place_of_supply = purchase._state_of(customer)
    q.is_interstate = is_interstate(company, q.place_of_supply)
    lines = [QuotationLine(position=l.position, item=l.item, description=l.description, quantity=l.quantity, unit=l.unit,
                           rate=l.rate, gst_rate=l.gst_rate) for l in order_lines]
    _wrap(sales._currency, q, customer, data, lines)
    if q.pk is None:
        q.number = next_number(company, 'erp_qt', 'QT', quote_date)
        q.created_by = membership.user
    apply_totals(q, lines)
    currency.finish(q, lines)
    q.save()
    q.lines.all().delete()
    for line in lines:
        line.quotation = q
    lines = QuotationLine.objects.bulk_create(lines)
    _save_operations(lines, operations)
    return q


@transaction.atomic
def send(membership, q):
    q = _locked(q, Q.Status.DRAFT)
    _check(membership, 'quotation.create', counterparty=q.customer)
    if q.valid_until < timezone.localdate():
        raise QuotationError("Its validity has already run out; change the 'valid until' date first.")
    q.status, q.sent_at = Q.Status.SENT, timezone.now()
    q.save(update_fields=['status', 'sent_at', 'updated_at'])
    return q


@transaction.atomic
def revise(membership, q):
    """A new draft revision of a sent or declined quotation; the old one is kept as revised."""
    q = _locked(q, Q.Status.SENT, Q.Status.DECLINED)
    _check(membership, 'quotation.create', counterparty=q.customer)
    old_pk = q.pk
    lines = list(QuotationLine.objects.filter(quotation_id=old_pk).prefetch_related('operations'))
    operations = [list(line.operations.all()) for line in lines]
    q.superseded_status, q.status = q.status, Q.Status.SUPERSEDED
    q.save(update_fields=['status', 'superseded_status', 'updated_at'])
    new = Q.objects.get(pk=old_pk)
    new.pk = new.id = None
    new.revision = Q.objects.filter(company=q.company, number=q.number).order_by('-revision').first().revision + 1
    new.previous_id = old_pk
    new.status, new.sent_at, new.responded_at, new.responded_by, new.response_note = Q.Status.DRAFT, None, None, None, ''
    new.quote_date = timezone.localdate()
    new.valid_until = max(new.valid_until, new.quote_date + timedelta(days=DEFAULT_VALIDITY_DAYS))
    new.created_by = membership.user
    new.save()
    for line in lines:
        line.pk = line.id = None
        line.quotation = new
    lines = QuotationLine.objects.bulk_create(lines)
    for ops in operations:
        for op in ops:
            op.pk = op.id = None
    _save_operations(lines, operations)
    return new


def _respond(q, accepted, membership, note):
    if accepted and expired(q):
        raise QuotationError(f"This quotation expired on {q.valid_until:%d %b %Y}. Ask for a revised one.")
    q.status = Q.Status.ACCEPTED if accepted else Q.Status.DECLINED
    q.responded_at, q.responded_by, q.response_note = timezone.now(), membership.user, (note or '').strip()[:300]
    q.save(update_fields=['status', 'responded_at', 'responded_by', 'response_note', 'updated_at'])
    return q


@transaction.atomic
def record_response(membership, q, accepted, note=''):
    """We note the customer's answer (they told us by phone or email)."""
    q = _locked(q, Q.Status.SENT)
    _check(membership, 'quotation.create', counterparty=q.customer)
    if not accepted and not (note or '').strip():
        raise QuotationError("Say why they declined, e.g. price or delivery.")
    return _respond(q, accepted, membership, note)


@transaction.atomic
def customer_response(membership, q, accepted, note=''):
    """The customer answers on MakeSetu."""
    q = _locked(q, Q.Status.SENT)
    if q.customer_id != membership.company_id:
        raise QuotationError("This quotation isn't addressed to you.")
    _check(membership, 'po.create', counterparty=q.company)
    if not accepted and not (note or '').strip():
        raise QuotationError("Tell the supplier why, e.g. price or delivery.")
    return _respond(q, accepted, membership, note)


@transaction.atomic
def customer_purchase_order(membership, q, data):
    """The customer raises their own draft PO from a quotation on MakeSetu, at
    its rates, choosing their own item for each line (the seller's items are
    the seller's). Accepts the quotation if it was still waiting. Issued, the
    PO reaches the seller as usual for them to accept."""
    q = _locked(q, Q.Status.SENT, Q.Status.ACCEPTED)
    if q.customer_id != membership.company_id:
        raise QuotationError("This quotation isn't addressed to you.")
    if expired(q):
        raise QuotationError(f"This quotation expired on {q.valid_until:%d %b %Y}. Ask for a revised one.")
    if q.purchase_order_id and PurchaseOrder.objects.filter(pk=q.purchase_order_id).exclude(status='cancelled').exists():
        raise QuotationError("You've already raised a purchase order from this quotation.")
    _check(membership, 'po.create', counterparty=q.company)
    mapping = {row.get('quotation_line_id'): row.get('item_id') for row in data.get('lines') or []}
    lines = []
    for l in q.lines.select_related('item'):
        item_id = mapping.get(l.pk)
        if not item_id:
            raise QuotationError(f"Choose your own item for {l.item.name}.")
        item = Item.objects.filter(company=membership.company, pk=item_id, is_active=True).first()
        if item is None:
            raise QuotationError(f"Choose one of your active items for {l.item.name}.")
        lines.append({'item_id': item.pk, 'quantity': l.quantity, 'rate': l.rate, 'gst_rate': l.gst_rate,
                      'description': l.description or l.item.name})
    order = _wrap(purchase.save_order, membership, PurchaseOrder(), {
        'supplier_id': q.company_id, 'ship_to_id': data.get('ship_to_id'), 'order_date': timezone.localdate(),
        'expected_date': timezone.localdate() + timedelta(days=q.delivery_days) if q.delivery_days else None,
        'payment_terms_days': q.payment_terms_days, 'supplier_reference': f"Quotation {q.display_number}"[:100],
        'notes': '\n'.join(p for p in (f"Against your quotation {q.display_number}.", q.terms) if p), 'lines': lines,
    })
    if q.status == Q.Status.SENT:
        _respond(q, True, membership, f"Purchase order {order.number} raised")
    q.purchase_order = order
    q.save(update_fields=['purchase_order', 'updated_at'])
    return order


@transaction.atomic
def convert(membership, q):
    """A sales order (draft) from an accepted quotation, at its rates."""
    q = _locked(q, Q.Status.ACCEPTED, Q.Status.SENT)
    if q.purchase_order_id:
        raise QuotationError("The customer raised their own purchase order from this; accept it under Orders received instead.")
    if q.status == Q.Status.SENT:
        if expired(q):
            raise QuotationError(f"This quotation expired on {q.valid_until:%d %b %Y}. Revise it first.")
        _respond(q, True, membership, 'Accepted (recorded with the sales order)')
    order = _wrap(sales.save_order, membership, SalesOrder(), {
        'customer_id': q.customer_id, 'dispatch_from_id': q.dispatch_from_id, 'order_date': timezone.localdate(),
        'delivery_date': timezone.localdate() + timedelta(days=q.delivery_days) if q.delivery_days else None,
        'customer_po_number': q.enquiry_reference[:40], 'payment_terms_days': q.payment_terms_days,
        'notes': '\n'.join(p for p in (f"Against quotation {q.display_number}.", q.terms) if p),
        'currency': q.currency, 'exchange_rate': q.exchange_rate,
        # In the quotation's currency: the foreign price, else the rupee rate.
        'lines': [{'item_id': l.item_id, 'quantity': l.quantity, 'rate': l.foreign_rate if q.currency != 'INR' else l.rate,
                   'gst_rate': l.gst_rate, 'description': l.description}
                  for l in q.lines.all()],
    })
    q.status, q.sales_order = Q.Status.CONVERTED, order
    q.save(update_fields=['status', 'sales_order', 'updated_at'])
    return order


@transaction.atomic
def cancel_quotation(membership, q, reason):
    q = _locked(q, Q.Status.SENT, Q.Status.ACCEPTED)
    _check(membership, 'quotation.create', counterparty=q.customer)
    if not (reason or '').strip():
        raise QuotationError("Say why it's being withdrawn; the customer sees this.")
    q.status, q.response_note = Q.Status.CANCELLED, reason.strip()[:300]
    q.save(update_fields=['status', 'response_note', 'updated_at'])
    return q


@transaction.atomic
def delete_quotation(q):
    q = _locked(q, Q.Status.DRAFT)
    if q.previous_id:
        previous = Q.objects.select_for_update().get(pk=q.previous_id)
        previous.status, previous.superseded_status = previous.superseded_status or Q.Status.SENT, ''
        previous.save(update_fields=['status', 'superseded_status', 'updated_at'])
    q.delete()


# --- Requests for quotation -----------------------------------------------------------------------

def _locked_rfq(rfq, *statuses):
    rfq = Rfq.objects.select_for_update().get(pk=rfq.pk)
    if statuses and rfq.status not in statuses:
        raise QuotationError(f"This RFQ is {rfq.get_status_display().lower()}.")
    return rfq


@transaction.atomic
def save_rfq(membership, rfq, data):
    """Creates a draft RFQ, or updates a draft: what's needed and who to ask."""
    company = membership.company
    _check(membership, 'po.create')
    if rfq.pk:
        rfq = _locked_rfq(rfq, Rfq.Status.DRAFT)
    title = (data.get('title') or '').strip()[:120]
    if not title:
        raise QuotationError("Give the RFQ a title, e.g. 'EN8 bar for March'.")
    warehouse = inventory.store(company, data.get('ship_to_id'))
    if warehouse is None:
        raise QuotationError("Choose the warehouse the goods would go to.")
    rfq_date = data.get('rfq_date') or timezone.localdate()
    for field, what in (('respond_by', 'reply'), ('required_by', 'goods')):
        if data.get(field) and data[field] < rfq_date:
            raise QuotationError(f"The date for the {what} can't be before the RFQ date.")

    rows = data.get('lines') or []
    if not rows:
        raise QuotationError("Add at least one item.")
    if len(rows) > MAX_LINES:
        raise QuotationError(f"An RFQ can have up to {MAX_LINES} lines.")
    items = {i.pk: i for i in Item.objects.filter(company=company, pk__in=[r.get('item_id') for r in rows])}
    kept_drawings = dict(rfq.lines.exclude(drawing='').values_list('pk', 'drawing')) if rfq.pk else {}
    audience = data.get('audience') or Rfq.Audience.PARTNERS
    if audience not in Rfq.Audience.values:
        raise QuotationError("Choose who the RFQ goes to.")
    if audience != Rfq.Audience.PARTNERS:
        _check(membership, 'marketplace.rfq')
    nda_required = bool(data.get('nda_required'))
    nda_text = (data.get('nda_text') or '').strip()
    if nda_required and not nda_text:
        raise QuotationError("Write the NDA suppliers must accept before they see the drawings.")
    if len(nda_text) > 5000:
        raise QuotationError("Keep the NDA under 5,000 characters.")
    lines = []
    for position, row in enumerate(rows, start=1):
        item = items.get(row.get('item_id'))
        if item is None or not item.is_active:
            raise QuotationError(f"Line {position}: choose one of your active items.")
        quantity = _decimal(row.get('quantity'), 'the quantity')
        if quantity <= 0:
            raise QuotationError(f"Line {position}: the quantity must be more than 0.")
        technology, material = (row.get('technology') or '').strip(), (row.get('material') or '').strip()
        if technology and technology not in market.TECHNOLOGIES:
            raise QuotationError(f"Line {position}: choose the process from the list.")
        if material and material not in market.MATERIALS:
            raise QuotationError(f"Line {position}: choose the material from the list.")
        # A line edited in place keeps the drawing already attached to it.
        drawing = kept_drawings.get(row.get('id')) or ''
        lines.append(RfqLine(position=position, item=item, description=(row.get('description') or '').strip()[:200],
                             quantity=quantity, unit=item.unit, technology=technology, material=material, drawing=drawing))

    supplier_ids = list(dict.fromkeys(data.get('supplier_ids') or []))
    if len(supplier_ids) > MAX_SUPPLIERS:
        raise QuotationError(f"Ask up to {MAX_SUPPLIERS} suppliers.")
    suppliers = {c.pk: c for c in Company.objects.filter(pk__in=supplier_ids)}
    for supplier_id in supplier_ids:
        supplier = suppliers.get(supplier_id)
        if supplier is None or supplier.pk == company.pk:
            raise QuotationError("Choose your suppliers.")
        _check(membership, 'po.create', counterparty=supplier)

    rfq.company, rfq.title, rfq.ship_to, rfq.rfq_date = company, title, warehouse, rfq_date
    rfq.respond_by, rfq.required_by = data.get('respond_by'), data.get('required_by')
    rfq.notes = (data.get('notes') or '').strip()
    rfq.audience, rfq.nda_required, rfq.nda_text = audience, nda_required, nda_text if nda_required else ''
    if rfq.pk is None:
        rfq.number = next_number(company, 'erp_rfq', 'RFQ', rfq_date)
        rfq.created_by = membership.user
    rfq.save()
    rfq.lines.all().delete()
    for line in lines:
        line.rfq = rfq
    RfqLine.objects.bulk_create(lines)
    rfq.suppliers.exclude(supplier_id__in=supplier_ids).delete()
    have = set(rfq.suppliers.values_list('supplier_id', flat=True))
    RfqSupplier.objects.bulk_create([RfqSupplier(rfq=rfq, supplier=suppliers[s]) for s in supplier_ids if s not in have])
    return rfq


@transaction.atomic
def set_drawing(membership, rfq, line, upload):
    """Attaches (or with None, removes) a line's drawing while the RFQ is open."""
    from django.core.exceptions import ValidationError
    from core.validators import DOCUMENT_EXTENSIONS, validate_upload

    rfq = _locked_rfq(rfq, Rfq.Status.DRAFT, Rfq.Status.SENT)
    _check(membership, 'po.create')
    line = RfqLine.objects.get(pk=line.pk, rfq=rfq)
    if upload is not None:
        try:
            validate_upload(upload, DOCUMENT_EXTENSIONS, max_bytes=market.DRAWING_MAX_BYTES)
        except ValidationError as exc:
            raise QuotationError(' '.join(exc.messages))
    if line.drawing:
        line.drawing.delete(save=False)
    if upload is not None:
        line.drawing.save(market.drawing_name(upload.name), upload, save=False)
    line.save(update_fields=['drawing'])
    if rfq.status == Rfq.Status.SENT:
        what = f"{line.item.name}: {'new drawing' if upload is not None else 'drawing removed'}"
        _record_amendment(membership, rfq, what, [what])
    return line


@transaction.atomic
def send_rfq(membership, rfq):
    rfq = _locked_rfq(rfq, Rfq.Status.DRAFT)
    _check(membership, 'po.create')
    if rfq.audience == Rfq.Audience.PARTNERS and not rfq.suppliers.exists():
        raise QuotationError("Choose at least one supplier to ask, or put the RFQ on the marketplace.")
    rfq.status, rfq.sent_at = Rfq.Status.SENT, timezone.now()
    rfq.save(update_fields=['status', 'sent_at'])
    if rfq.audience != Rfq.Audience.PARTNERS:
        try:
            market.publish(membership, rfq)
        except market.MarketplaceError as exc:
            raise QuotationError(str(exc))
    for invite in rfq.suppliers.select_related('supplier'):
        _tell_supplier_asked(rfq, invite.supplier)
    return rfq


def _company_name(company):
    return company.name or company.legal_name


def _tell_supplier_asked(rfq, supplier):
    from messaging.services import notify
    notify(supplier, ('quotation.create',), 'rfq_received', f"RFQ from {_company_name(rfq.company)}: {rfq.number}",
           rfq.title, '/sales/rfqs-received')


@transaction.atomic
def add_supplier(membership, rfq, supplier_id):
    """Asks one more supplier after the RFQ has gone out."""
    rfq = _locked_rfq(rfq, Rfq.Status.DRAFT, Rfq.Status.SENT)
    supplier = Company.objects.filter(pk=supplier_id).exclude(pk=rfq.company_id).first()
    if supplier is None:
        raise QuotationError("Choose a supplier.")
    # A partner is asked as a partner; a company found in Discover that isn't one is asked
    # through the marketplace (it becomes a partner if it wins).
    via_marketplace = not access.check(membership, 'po.create', counterparty=supplier)
    if via_marketplace:
        if not market.discoverable(supplier) or market.blocked(rfq.company, supplier):
            _check(membership, 'po.create', counterparty=supplier)  # the partnership error
        _check(membership, 'po.create')
        _check(membership, 'marketplace.rfq')
        # Only an RFQ that goes to the marketplace (and so counts toward the month's
        # marketplace RFQs) can ask companies that aren't partners yet.
        if rfq.audience == Rfq.Audience.PARTNERS and not rfq.published_at:
            raise QuotationError(f"{supplier.name or supplier.legal_name} isn't a partner yet. Put the RFQ on the "
                                 "marketplace first (or send it to partners and the marketplace), then ask them.")
    else:
        _check(membership, 'po.create', counterparty=supplier)
    if rfq.suppliers.filter(supplier=supplier).exists():
        raise QuotationError(f"{supplier.name or supplier.legal_name} has already been asked.")
    if rfq.suppliers.count() >= MAX_SUPPLIERS:
        raise QuotationError(f"Ask up to {MAX_SUPPLIERS} suppliers.")
    invite = RfqSupplier.objects.create(rfq=rfq, supplier=supplier, via_marketplace=via_marketplace)
    if rfq.status == Rfq.Status.SENT:
        _tell_supplier_asked(rfq, supplier)
    return invite


def _can_quote(membership, invite, by_supplier):
    rfq = invite.rfq
    if by_supplier:
        if invite.supplier_id != membership.company_id:
            raise QuotationError("This RFQ wasn't sent to you.")
        if invite.via_marketplace:
            _check(membership, 'marketplace.quote')
            if rfq.nda_required and not market.nda_accepted(rfq, membership.company):
                raise QuotationError("Accept the buyer's NDA first.")
        else:
            _check(membership, 'quotation.create', counterparty=rfq.company)
    else:
        if rfq.company_id != membership.company_id:
            raise QuotationError("This isn't your RFQ.")
        _check(membership, 'po.create', counterparty=invite.supplier)
    if rfq.status != Rfq.Status.SENT:
        raise QuotationError(f"This RFQ is {rfq.get_status_display().lower()}; quotes can't change now.")
    if invite.status == RfqSupplier.Status.REJECTED:
        raise QuotationError("The buyer has turned this quote down.")


@transaction.atomic
def save_quote(membership, invite, data, by_supplier=False):
    """A supplier's quote against an RFQ: entered by the supplier on
    MakeSetu, or by the buyer from their email. Lines left out aren't quoted."""
    invite = RfqSupplier.objects.select_for_update().select_related('rfq', 'supplier').get(pk=invite.pk)
    _can_quote(membership, invite, by_supplier)
    rfq_lines = {l.pk: l for l in invite.rfq.lines.select_related('item')}
    quotes = []
    for row in data.get('lines') or []:
        line = rfq_lines.get(row.get('rfq_line_id'))
        if line is None:
            raise QuotationError("A line isn't on this RFQ.")
        if row.get('rate') in (None, ''):
            continue
        rate = _decimal(row.get('rate'), 'the rate')
        gst_rate = _decimal(row.get('gst_rate') if row.get('gst_rate') not in (None, '') else line.item.gst_rate, 'the GST rate')
        if rate < 0:
            raise QuotationError(f"{line.item.name}: the rate can't be negative.")
        if gst_rate not in GST_RATE_VALUES:
            raise QuotationError(f"{line.item.name}: that isn't a GST rate.")
        quotes.append(RfqQuoteLine(invite=invite, line=line, rate=rate, gst_rate=gst_rate))
    if not quotes:
        raise QuotationError("Enter a rate for at least one line.")
    valid_until = data.get('valid_until')
    if valid_until and valid_until < timezone.localdate():
        raise QuotationError("The quote's validity has already run out.")
    tooling = _decimal(data.get('tooling_cost') or 0, 'the tooling cost')
    if tooling < 0:
        raise QuotationError("The tooling cost can't be negative.")
    if by_supplier and invite.via_marketplace and invite.quoted_at is None:
        from plans import erp, usage
        allowed = usage.check(invite.supplier, erp.QUOTES_SENT)
        if not allowed:
            raise QuotationError(allowed.reason)
    revising = invite.quoted_at is not None and invite.quote_lines.exists()
    if revising:
        _snapshot(invite, membership.user)
    invite.quote_lines.all().delete()
    RfqQuoteLine.objects.bulk_create(quotes)
    invite.their_reference = (data.get('their_reference') or '').strip()[:60]
    invite.valid_until, invite.delivery_days = valid_until, data.get('delivery_days')
    invite.payment_terms_days = data.get('payment_terms_days')
    invite.remarks = (data.get('remarks') or '').strip()[:300]
    invite.tooling_cost = tooling
    invite.status, invite.quoted_at, invite.entered_by_supplier = RfqSupplier.Status.QUOTED, timezone.now(), by_supplier
    asked = invite.revision_requested_at is not None
    if revising:
        invite.revised_at = invite.quoted_at
    invite.revision_requested_at, invite.revision_note = None, ''
    invite.save()
    if by_supplier:
        from messaging.services import notify
        what = "Revised quote" if revising else "Quote"
        notify(invite.rfq.company, ('po.create',), 'quote_received',
               f"{what} from {_company_name(invite.supplier)} on {invite.rfq.number}",
               "As you asked." if asked else invite.rfq.title, f"/purchase/rfqs/{invite.rfq_id}")
    return invite


@transaction.atomic
def set_quote_file(membership, invite, upload):
    """The supplier's own quote document (PDF, spreadsheet...) beside their rates; None removes it."""
    from django.core.exceptions import ValidationError
    from core.validators import DOCUMENT_EXTENSIONS, validate_upload

    invite = RfqSupplier.objects.select_for_update().select_related('rfq', 'supplier').get(pk=invite.pk)
    _can_quote(membership, invite, True)
    if upload is not None:
        try:
            validate_upload(upload, DOCUMENT_EXTENSIONS, max_bytes=10 * 1024 * 1024)
        except ValidationError as exc:
            raise QuotationError(' '.join(exc.messages))
    if invite.quote_file:
        invite.quote_file.delete(save=False)
    if upload is not None:
        invite.quote_file.save(market.drawing_name(upload.name), upload, save=False)
    invite.save(update_fields=['quote_file'])
    return invite


def _templates_allowed(membership):
    from plans import erp
    if not (access.check(membership, 'quotation.create') or access.check(membership, 'marketplace.quote')):
        raise QuotationError("Your role doesn't include quoting.")
    if not erp.includes(membership.company.erp_plan, erp.QUOTE_TEMPLATES):
        needed = erp.first_plan_with(erp.QUOTE_TEMPLATES)
        raise QuotationError(f"Quote templates need the {erp.PLANS[needed]['label']} plan." if needed else "Not on your plan.")


@transaction.atomic
def save_template(membership, template, data):
    _templates_allowed(membership)
    name = (data.get('name') or '').strip()[:80]
    if not name:
        raise QuotationError("Name the template, e.g. 'Standard castings terms'.")
    if QuoteTemplate.objects.filter(company=membership.company, name__iexact=name).exclude(pk=template.pk).exists():
        raise QuotationError(f"There's already a template called {name}.")
    tooling = _decimal(data.get('tooling_cost') or 0, 'the tooling cost')
    if tooling < 0:
        raise QuotationError("The tooling cost can't be negative.")
    for field in ('delivery_days', 'payment_terms_days', 'validity_days'):
        value = data.get(field)
        if value is not None and not 0 <= value <= 3650:
            raise QuotationError("Days must be between 0 and 3,650.")
    template.company, template.name, template.tooling_cost = membership.company, name, tooling
    template.delivery_days, template.payment_terms_days = data.get('delivery_days'), data.get('payment_terms_days')
    template.validity_days, template.remarks = data.get('validity_days'), (data.get('remarks') or '').strip()[:300]
    template.save()
    return template


def delete_template(membership, template):
    _templates_allowed(membership)
    template.delete()


def _snapshot(invite, user):
    """The quote as it stood, kept before it changes (the revision history)."""
    RfqQuoteRevision.objects.create(invite=invite, changed_by=user, snapshot={
        'quoted_at': invite.quoted_at.isoformat() if invite.quoted_at else None,
        'their_reference': invite.their_reference, 'valid_until': invite.valid_until.isoformat() if invite.valid_until else None,
        'delivery_days': invite.delivery_days, 'payment_terms_days': invite.payment_terms_days, 'remarks': invite.remarks,
        'tooling_cost': str(invite.tooling_cost),
        'lines': [{'rfq_line_id': q.line_id, 'rate': str(q.rate), 'gst_rate': str(q.gst_rate)} for q in invite.quote_lines.all()],
    })


def _buyer_invite(membership, rfq, invite):
    rfq = _locked_rfq(rfq, Rfq.Status.SENT)
    _check(membership, 'po.create')
    invite = RfqSupplier.objects.select_for_update().select_related('supplier').get(pk=invite.pk, rfq=rfq)
    if invite.status != RfqSupplier.Status.QUOTED:
        raise QuotationError(f"{_company_name(invite.supplier)} hasn't quoted.")
    return rfq, invite


@transaction.atomic
def request_revision(membership, rfq, invite, note):
    """Asks a supplier for a better offer (or a fix); they're told, and can revise."""
    from messaging.services import notify

    rfq, invite = _buyer_invite(membership, rfq, invite)
    note = (note or '').strip()
    if not note:
        raise QuotationError("Say what you'd like changed, e.g. 'Can you match ₹5.60 on the bolts?'")
    invite.revision_requested_at, invite.revision_note = timezone.now(), note[:300]
    invite.save(update_fields=['revision_requested_at', 'revision_note'])
    notify(invite.supplier, ('quotation.create', 'marketplace.quote'), 'revision_requested',
           f"{_company_name(rfq.company)} asks you to revise your quote on {rfq.number}", note[:200], '/sales/rfqs-received')
    return invite


@transaction.atomic
def reject_quote(membership, rfq, invite, reason):
    """Turns a quote down: it can't be awarded or changed, and the supplier is told why."""
    from messaging.services import notify

    rfq, invite = _buyer_invite(membership, rfq, invite)
    reason = (reason or '').strip()
    if not reason:
        raise QuotationError("Say why; the supplier will see it.")
    invite.status, invite.rejection_reason, invite.rejected_at = RfqSupplier.Status.REJECTED, reason[:300], timezone.now()
    invite.revision_requested_at, invite.revision_note = None, ''
    invite.save(update_fields=['status', 'rejection_reason', 'rejected_at', 'revision_requested_at', 'revision_note'])
    notify(invite.supplier, ('quotation.create', 'marketplace.quote'), 'quote_rejected',
           f"{_company_name(rfq.company)} turned down your quote on {rfq.number}", reason[:200], '/sales/rfqs-received')
    return invite


AMENDABLE_FIELDS = (('respond_by', 'Quotes due by'), ('required_by', 'Needed by'))


@transaction.atomic
def amend_rfq(membership, rfq, data):
    """Changes a sent RFQ (dates, notes, quantities, descriptions) and tells every
    supplier asked or who opened it on the marketplace. Quotes already in stay,
    marked as made before the change."""
    rfq = _locked_rfq(rfq, Rfq.Status.SENT)
    _check(membership, 'po.create')
    reason = (data.get('reason') or '').strip()
    if not reason:
        raise QuotationError("Say why it changed; suppliers will see it.")
    changes = []
    for field, label in AMENDABLE_FIELDS:
        if field in data and data[field] != getattr(rfq, field):
            if data[field] and data[field] < rfq.rfq_date:
                raise QuotationError(f"{label} can't be before the RFQ date.")
            before = getattr(rfq, field)
            changes.append(f"{label}: {before.strftime('%d %b %Y') if before else 'not set'} → "
                           f"{data[field].strftime('%d %b %Y') if data[field] else 'not set'}")
            setattr(rfq, field, data[field])
    if 'notes' in data and (data['notes'] or '').strip() != rfq.notes:
        rfq.notes = (data['notes'] or '').strip()
        changes.append("Notes changed")
    lines = {l.pk: l for l in rfq.lines.select_related('item')}
    for row in data.get('lines') or []:
        line = lines.get(row.get('id'))
        if line is None:
            raise QuotationError("A line isn't on this RFQ.")
        if row.get('quantity') not in (None, ''):
            quantity = _decimal(row['quantity'], 'the quantity')
            if quantity <= 0:
                raise QuotationError(f"{line.item.name}: the quantity must be more than 0.")
            if quantity != line.quantity:
                changes.append(f"{line.item.name}: quantity {line.quantity.normalize():f} → {quantity.normalize():f} {line.unit}")
                line.quantity = quantity
        if row.get('description') is not None and row['description'].strip()[:200] != line.description:
            line.description = row['description'].strip()[:200]
            changes.append(f"{line.item.name}: specification changed")
        line.save(update_fields=['quantity', 'description'])
    if not changes:
        raise QuotationError("Nothing changed.")
    rfq.save(update_fields=['respond_by', 'required_by', 'notes'])
    return _record_amendment(membership, rfq, reason, changes)


def _record_amendment(membership, rfq, reason, changes):
    from messaging.services import notify

    number = rfq.amendments.count() + 1
    amendment = RfqAmendment.objects.create(rfq=rfq, number=number, reason=reason[:300], changes=changes,
                                            created_by=membership.user)
    told = set()
    for supplier in [i.supplier for i in rfq.suppliers.select_related('supplier')] + \
            [d.company for d in rfq.deliveries.select_related('company')]:
        if supplier.pk in told:
            continue
        told.add(supplier.pk)
        notify(supplier, ('quotation.create', 'marketplace.quote'), 'rfq_changed',
               f"{_company_name(rfq.company)} changed {rfq.number} (change {number})", reason[:200], '/sales/rfqs-received')
    return amendment


@transaction.atomic
def decline_rfq(membership, invite, reason, by_supplier=False):
    invite = RfqSupplier.objects.select_for_update().select_related('rfq', 'supplier').get(pk=invite.pk)
    _can_quote(membership, invite, by_supplier)
    invite.quote_lines.all().delete()
    invite.status, invite.remarks, invite.quoted_at = RfqSupplier.Status.DECLINED, (reason or '').strip()[:300], timezone.now()
    invite.entered_by_supplier = by_supplier
    invite.save()
    return invite


def comparison(rfq):
    """The quotes side by side: per line, each supplier's rate and value
    (lowest marked), and per supplier the totals and terms."""
    invites = list(rfq.suppliers.select_related('supplier').prefetch_related('quote_lines'))
    lines = list(rfq.lines.select_related('item', 'awarded_to'))
    quotes = {(q.invite_id, q.line_id): q for i in invites for q in i.quote_lines.all()}
    rows = []
    for line in lines:
        offers = [(i, quotes[(i.pk, line.pk)]) for i in invites
                  if (i.pk, line.pk) in quotes and i.status != RfqSupplier.Status.REJECTED]
        lowest = min((q.rate for _i, q in offers), default=None)
        rows.append({'line': line, 'offers': [{'invite': i, 'rate': q.rate, 'gst_rate': q.gst_rate,
                                               'value': purchase._money(line.quantity * q.rate),
                                               'lowest': q.rate == lowest and len(offers) > 1} for i, q in offers]})
    totals = []
    for i in invites:
        mine = [(line, quotes[(i.pk, line.pk)]) for line in lines if (i.pk, line.pk) in quotes]
        taxable = sum((purchase._money(l.quantity * q.rate) for l, q in mine), ZERO)
        tax = sum((purchase._money(purchase._money(l.quantity * q.rate) * q.gst_rate / 100) for l, q in mine), ZERO)
        totals.append({'invite': i, 'lines_quoted': len(mine), 'complete': len(mine) == len(lines),
                       'taxable_value': taxable, 'total': taxable + tax, 'tooling_cost': i.tooling_cost})
    return {'lines': rows, 'suppliers': totals}


@transaction.atomic
def award(membership, rfq, data):
    """Awards lines to suppliers (`awards`: [{rfq_line_id, invite_id}], or
    `invite_id` for every line it quoted) and raises a draft purchase
    order for each supplier at their quoted rates."""
    rfq = _locked_rfq(rfq, Rfq.Status.SENT)
    _check(membership, 'po.create')
    invites = {i.pk: i for i in rfq.suppliers.select_related('supplier')}
    lines = {l.pk: l for l in rfq.lines.select_related('item')}
    quotes = {(q.invite_id, q.line_id): q for q in RfqQuoteLine.objects.filter(invite__rfq=rfq)}
    awards = data.get('awards') or []
    if data.get('invite_id'):
        awards = [{'rfq_line_id': line_id, 'invite_id': data['invite_id']} for line_id in lines
                  if (data['invite_id'], line_id) in quotes]
    if not awards:
        raise QuotationError("Choose who to award each line to.")
    chosen = {}
    for a in awards:
        line, invite = lines.get(a.get('rfq_line_id')), invites.get(a.get('invite_id'))
        if line is None or invite is None:
            raise QuotationError("A line or supplier isn't on this RFQ.")
        if invite.status == RfqSupplier.Status.REJECTED:
            raise QuotationError(f"You turned down {invite.supplier.name or invite.supplier.legal_name}'s quote.")
        if (invite.pk, line.pk) not in quotes:
            raise QuotationError(f"{invite.supplier.name or invite.supplier.legal_name} didn't quote for {line.item.name}.")
        if line.pk in chosen:
            raise QuotationError(f"{line.item.name} is awarded twice.")
        chosen[line.pk] = invite
    winners = list({i.pk: i for i in chosen.values()}.values())
    try:
        market.check_award(rfq, winners)
    except market.MarketplaceError as exc:
        raise QuotationError(str(exc))
    market.connect_winners(membership, rfq, winners)
    orders = []
    for invite in invites.values():
        mine = [lines[line_id] for line_id, i in chosen.items() if i.pk == invite.pk]
        if not mine:
            if invite.status == RfqSupplier.Status.QUOTED:
                invite.status = RfqSupplier.Status.NOT_AWARDED
                invite.save(update_fields=['status'])
            continue
        order = _wrap(purchase.save_order, membership, PurchaseOrder(), {
            'supplier_id': invite.supplier_id, 'ship_to_id': rfq.ship_to_id, 'order_date': timezone.localdate(),
            'expected_date': rfq.required_by if rfq.required_by and rfq.required_by >= timezone.localdate() else None,
            'payment_terms_days': invite.payment_terms_days,
            'supplier_reference': (invite.their_reference or f"Quote against {rfq.number}")[:100],
            'notes': f"Against {rfq.number} ({rfq.title})."
                     + (f" One-time tooling quoted: ₹{invite.tooling_cost:,.2f} before GST (not on this order's lines)."
                        if invite.tooling_cost else ''),
            'lines': [{'item_id': l.item_id, 'quantity': l.quantity, 'rate': quotes[(invite.pk, l.pk)].rate,
                       'gst_rate': quotes[(invite.pk, l.pk)].gst_rate, 'description': l.description}
                      for l in sorted(mine, key=lambda l: l.position)],
        })
        for l in mine:
            l.awarded_to = invite
            l.save(update_fields=['awarded_to'])
        invite.status, invite.purchase_order = RfqSupplier.Status.AWARDED, order
        invite.save(update_fields=['status', 'purchase_order'])
        orders.append(order)
    rfq.status, rfq.awarded_at = Rfq.Status.AWARDED, timezone.now()
    rfq.save(update_fields=['status', 'awarded_at'])
    from messaging.services import notify
    for invite in winners:
        notify(invite.supplier, ('quotation.create',), 'awarded', f"{_company_name(rfq.company)} chose your quote on {rfq.number}",
               "Their purchase order follows once it's issued.", '/sales/rfqs-received')
    return orders


@transaction.atomic
def cancel_rfq(membership, rfq, reason):
    rfq = _locked_rfq(rfq, Rfq.Status.DRAFT, Rfq.Status.SENT)
    _check(membership, 'po.create')
    if rfq.status == Rfq.Status.SENT and not (reason or '').strip():
        raise QuotationError("Say why; the suppliers asked will see it.")
    rfq.status, rfq.cancel_reason = Rfq.Status.CANCELLED, (reason or '').strip()[:300]
    rfq.save(update_fields=['status', 'cancel_reason'])
    return rfq
