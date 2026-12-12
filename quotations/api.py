"""/api/v1 endpoints for quotations (we quote a customer) and RFQs (we ask
suppliers to quote), on the organization the request is for.

- Sales quotations need a sales role to see (sales.api.VIEW_PERMISSIONS)
  and quotation.create to change; the customer sees sent ones under
  /purchase/quotations-received and can accept or decline (po.create).
- RFQs need a purchase role to see and po.create to change; suppliers
  asked see them under /sales/rfqs-received and quote (quotation.create).
"""
from datetime import date, datetime
from decimal import Decimal
from typing import List, Optional

import os

from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404
from ninja import File, Router, Schema
from ninja.files import UploadedFile
from ninja.errors import HttpError

from organizations import access
from organizations.app_api import membership_for
from purchase.api import VIEW_PERMISSIONS as PURCHASE_ROLES
from purchase.api import PartyOut, TotalsOut, _name, _party, _writes_allowed
from sales.api import VIEW_PERMISSIONS as SALES_ROLES
from sales.api import CurrencyOut, _currency_out

from . import services
from . import marketplace as market
from .models import Quotation, Rfq, RfqSupplier

router = Router(tags=['quotations'])
LIST_LIMIT = 500
Q = Quotation


def _run(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except services.QuotationError as exc:
        raise HttpError(400, str(exc))


def _can(membership, code, counterparty=None):
    return bool(access.check(membership, code, counterparty))


def _viewer(request, roles):
    membership = membership_for(request)
    if not any(_can(membership, code) for code in roles):
        raise HttpError(403, "Your role doesn't include this.")
    return membership


def _writer(request):
    membership = membership_for(request)
    if not _writes_allowed(membership):
        raise HttpError(402, "Your subscription has lapsed, so changes are off. Renew it under Settings, Billing.")
    return membership


# --- Sales quotations ------------------------------------------------------------------------

class QuoteOperationIn(Schema):
    process_id: Optional[int] = None
    description: str = ''
    hours_per_unit: Optional[Decimal] = None
    rate_per_hour: Optional[Decimal] = None  # left out with a process: the process's rate
    cost_per_unit: Optional[Decimal] = None  # material or an outside vendor's charge, a piece
    vendor_id: Optional[int] = None


class QuoteLineIn(Schema):
    item_id: int
    quantity: Decimal
    rate: Optional[Decimal] = None       # in the quotation's currency; left out (rupees only): the item's sale price
    gst_rate: Optional[Decimal] = None   # left out: the item's GST rate
    description: str = ''
    # How the price was worked out (ours only; the customer never sees it).
    operations: List[QuoteOperationIn] = []


class QuotationIn(Schema):
    customer_id: int
    dispatch_from_id: int
    quote_date: Optional[date] = None
    valid_until: Optional[date] = None   # left out: 30 days
    enquiry_reference: str = ''
    delivery_days: Optional[int] = None
    payment_terms_days: Optional[int] = None
    terms: str = ''
    notes: str = ''
    currency: str = 'INR'
    exchange_rate: Optional[Decimal] = None  # rupees for 1 unit; needed unless the currency is rupees
    lines: List[QuoteLineIn]


class QuoteOperationOut(Schema):
    sequence: int
    process_id: Optional[int]
    process: str
    description: str
    hours_per_unit: Decimal
    rate_per_hour: Decimal
    cost_per_unit: Decimal
    vendor_id: Optional[int]
    vendor: str
    unit_cost: Decimal


class QuoteLineOut(Schema):
    id: int
    item_id: int
    item_code: str
    item_name: str
    hsn_code: str
    description: str
    quantity: Decimal
    unit: str
    rate: Decimal
    foreign_rate: Optional[Decimal]  # the price in the quotation's currency, when it isn't rupees
    gst_rate: Decimal
    taxable_value: Decimal
    tax_amount: Decimal
    # Cost workings and their total a piece (rupees): ours only, empty / null for the customer.
    operations: List[QuoteOperationOut]
    unit_cost: Optional[Decimal]


class QuoteActionsOut(Schema):
    edit: bool
    send: bool
    revise: bool
    record_response: bool
    convert: bool
    cancel: bool
    respond: bool  # the customer can accept or decline
    raise_po: bool  # the customer can raise their own purchase order from it


class QuoteRevisionOut(Schema):
    id: int
    number: str
    status: str
    status_label: str


class QuotationOut(CurrencyOut):
    id: int
    number: str
    revision: int
    status: str
    status_label: str
    expired: bool
    seller: PartyOut
    customer: PartyOut
    quote_date: date
    valid_until: date
    enquiry_reference: str
    dispatch_from_id: int
    dispatch_from: str
    delivery_days: Optional[int]
    payment_terms_days: Optional[int]
    terms: str
    notes: str
    response_note: str
    responded_by: str
    sales_order_id: Optional[int]
    sales_order_number: str
    # The customer's PO raised from it (shown to the customer only).
    purchase_order_id: Optional[int]
    purchase_order_number: str
    revisions: List[QuoteRevisionOut]
    totals: TotalsOut
    lines: List[QuoteLineOut]
    prepared_by: str
    actions: QuoteActionsOut


def _totals(doc):
    return {'place_of_supply': doc.place_of_supply, 'is_interstate': doc.is_interstate, 'taxable_value': doc.taxable_value,
            'cgst': doc.cgst, 'sgst': doc.sgst, 'igst': doc.igst, 'round_off': doc.round_off, 'total': doc.total}


def _status(q):
    if services.expired(q):
        return 'expired', 'Expired'
    return q.status, q.get_status_display()


def _workings(line, mine):
    if not mine:
        return {'operations': [], 'unit_cost': None}
    ops = list(line.operations.all())
    return {
        'operations': [{'sequence': o.sequence, 'process_id': o.process_id, 'process': o.process.name if o.process else '',
                        'description': o.description, 'hours_per_unit': o.hours_per_unit, 'rate_per_hour': o.rate_per_hour,
                        'cost_per_unit': o.cost_per_unit, 'vendor_id': o.vendor_id,
                        'vendor': (o.vendor.name or o.vendor.legal_name) if o.vendor else '',
                        'unit_cost': o.unit_cost.quantize(Decimal('0.01'))} for o in ops],
        'unit_cost': sum((o.unit_cost for o in ops), Decimal('0')).quantize(Decimal('0.01')) if ops else None,
    }


def _quote_out(q, membership):
    mine = q.company_id == membership.company_id
    writable = _writes_allowed(membership)
    sell = mine and writable and _can(membership, 'quotation.create', q.customer)
    S = Q.Status
    status, label = _status(q)
    return {
        **_currency_out(q),
        'id': q.pk, 'number': q.display_number, 'revision': q.revision, 'status': status, 'status_label': label,
        'expired': services.expired(q), 'seller': _party(q.company), 'customer': _party(q.customer),
        'quote_date': q.quote_date, 'valid_until': q.valid_until, 'enquiry_reference': q.enquiry_reference,
        'dispatch_from_id': q.dispatch_from_id, 'dispatch_from': q.dispatch_from.name if mine else '',
        'delivery_days': q.delivery_days, 'payment_terms_days': q.payment_terms_days, 'terms': q.terms,
        'notes': q.notes if mine else '', 'response_note': q.response_note, 'responded_by': _name(q.responded_by),
        'sales_order_id': q.sales_order_id if mine else None,
        'sales_order_number': q.sales_order.number if mine and q.sales_order_id else '',
        'purchase_order_id': q.purchase_order_id if not mine else None,
        'purchase_order_number': q.purchase_order.number if not mine and q.purchase_order_id else '',
        'revisions': [{'id': r.pk, 'number': r.display_number, 'status': r.status, 'status_label': r.get_status_display()}
                      for r in Q.objects.filter(company=q.company, number=q.number).exclude(pk=q.pk).order_by('revision')
                      if mine or r.status != S.DRAFT],
        'totals': _totals(q),
        'lines': [{'id': l.pk, 'item_id': l.item_id, 'item_code': l.item.code, 'item_name': l.item.name, 'hsn_code': l.item.hsn_code,
                   'description': l.description, 'quantity': l.quantity, 'unit': l.unit, 'rate': l.rate, 'foreign_rate': l.foreign_rate,
                   'gst_rate': l.gst_rate, 'taxable_value': l.taxable_value, 'tax_amount': l.tax_amount,
                   **_workings(l, mine)}
                  for l in q.lines.select_related('item').prefetch_related('operations__process', 'operations__vendor')],
        'prepared_by': _name(q.created_by) if mine else '',
        'actions': {
            'edit': sell and q.status == S.DRAFT, 'send': sell and q.status == S.DRAFT,
            'revise': sell and q.status in (S.SENT, S.DECLINED),
            'record_response': sell and q.status == S.SENT,
            'convert': (sell and q.status in (S.SENT, S.ACCEPTED) and not q.purchase_order_id and not services.expired(q)
                        and _can(membership, 'so.create', q.customer)),
            'cancel': sell and q.status in (S.SENT, S.ACCEPTED),
            'respond': (not mine and writable and q.status == S.SENT and not services.expired(q)
                        and _can(membership, 'po.create', q.company)),
            'raise_po': (not mine and writable and q.status in (S.SENT, S.ACCEPTED) and not q.purchase_order_id
                         and not services.expired(q) and _can(membership, 'po.create', q.company)),
        },
    }


QUOTE_RELATED = ('company', 'customer', 'dispatch_from', 'sales_order', 'purchase_order', 'responded_by', 'created_by')


def _quotation(membership, quotation_id):
    return get_object_or_404(Q.objects.select_related(*QUOTE_RELATED), pk=quotation_id, company=membership.company)


class QuoteListOut(Schema):
    id: int
    number: str
    status: str
    status_label: str
    party: PartyOut
    quote_date: date
    valid_until: date
    total: Decimal
    currency: str
    foreign_total: Decimal
    sales_order_number: str


def _quote_row(q, party):
    status, label = _status(q)
    return {'id': q.pk, 'number': q.display_number, 'status': status, 'status_label': label, 'party': _party(party),
            'quote_date': q.quote_date, 'valid_until': q.valid_until, 'total': q.total,
            'currency': q.currency, 'foreign_total': q.foreign_total,
            'sales_order_number': q.sales_order.number if q.sales_order_id else ''}


@router.get('/quotations', response=List[QuoteListOut])
def list_quotations(request, status: str = ''):
    """Our quotations, newest first; revised ones are left out (the latest revision shows)."""
    membership = _viewer(request, SALES_ROLES)
    found = Q.objects.filter(company=membership.company).exclude(status=Q.Status.SUPERSEDED).select_related('customer', 'sales_order')
    if status:
        found = found.filter(status=status)
    return [_quote_row(q, q.customer) for q in found[:LIST_LIMIT]]


@router.get('/quotations/{quotation_id}', response=QuotationOut)
def get_quotation(request, quotation_id: int):
    membership = _viewer(request, SALES_ROLES)
    return _quote_out(_quotation(membership, quotation_id), membership)


@router.post('/quotations', response=QuotationOut)
def create_quotation(request, payload: QuotationIn):
    membership = _writer(request)
    q = _run(services.save_quotation, membership, Q(), payload.dict())
    return _quote_out(_quotation(membership, q.pk), membership)


@router.put('/quotations/{quotation_id}', response=QuotationOut)
def update_quotation(request, quotation_id: int, payload: QuotationIn):
    membership = _writer(request)
    q = _run(services.save_quotation, membership, _quotation(membership, quotation_id), payload.dict())
    return _quote_out(_quotation(membership, q.pk), membership)


@router.delete('/quotations/{quotation_id}', response={204: None})
def delete_quotation(request, quotation_id: int):
    membership = _writer(request)
    if not _can(membership, 'quotation.create'):
        raise HttpError(403, "Your role doesn't include this.")
    _run(services.delete_quotation, _quotation(membership, quotation_id))
    return 204, None


@router.post('/quotations/{quotation_id}/send', response=QuotationOut)
def send_quotation(request, quotation_id: int):
    membership = _writer(request)
    q = _run(services.send, membership, _quotation(membership, quotation_id))
    return _quote_out(_quotation(membership, q.pk), membership)


@router.post('/quotations/{quotation_id}/revise', response=QuotationOut)
def revise_quotation(request, quotation_id: int):
    """A new draft revision; the one sent is kept, marked revised."""
    membership = _writer(request)
    q = _run(services.revise, membership, _quotation(membership, quotation_id))
    return _quote_out(_quotation(membership, q.pk), membership)


class QuoteResponseIn(Schema):
    accepted: bool
    note: str = ''


@router.post('/quotations/{quotation_id}/response', response=QuotationOut)
def record_quotation_response(request, quotation_id: int, payload: QuoteResponseIn):
    """The customer's answer, when they gave it by phone or email."""
    membership = _writer(request)
    q = _run(services.record_response, membership, _quotation(membership, quotation_id), payload.accepted, payload.note)
    return _quote_out(_quotation(membership, q.pk), membership)


class ConvertedOut(Schema):
    sales_order_id: int
    sales_order_number: str


@router.post('/quotations/{quotation_id}/convert', response=ConvertedOut)
def convert_quotation(request, quotation_id: int):
    """A draft sales order at the quoted rates."""
    membership = _writer(request)
    order = _run(services.convert, membership, _quotation(membership, quotation_id))
    return {'sales_order_id': order.pk, 'sales_order_number': order.number}


class QuoteReasonIn(Schema):
    reason: str = ''


@router.post('/quotations/{quotation_id}/cancel', response=QuotationOut)
def cancel_quotation(request, quotation_id: int, payload: QuoteReasonIn):
    membership = _writer(request)
    q = _run(services.cancel_quotation, membership, _quotation(membership, quotation_id), payload.reason)
    return _quote_out(_quotation(membership, q.pk), membership)


def _pdf_response(data, name):
    from printouts.api import _pdf, _safe
    return _pdf(data, f"{_safe(name)}.pdf")


@router.get('/quotations/{quotation_id}/pdf')
def quotation_pdf(request, quotation_id: int):
    """The seller, and the customer once it's been sent."""
    from printouts import render

    membership = membership_for(request)
    q = Q.objects.select_related(*QUOTE_RELATED).filter(pk=quotation_id).first()
    if q is None:
        raise Http404
    seller = q.company_id == membership.company_id and any(_can(membership, c) for c in SALES_ROLES)
    customer = (q.customer_id == membership.company_id and q.status != Q.Status.DRAFT
                and any(_can(membership, c) for c in PURCHASE_ROLES))
    if not (seller or customer):
        raise Http404
    return _pdf_response(render.quotation(q), q.display_number)


# The customer's side.

def _received(membership, quotation_id):
    q = Q.objects.select_related(*QUOTE_RELATED).filter(pk=quotation_id, customer=membership.company).exclude(status=Q.Status.DRAFT).first()
    if q is None:
        raise Http404
    return q


@router.get('/purchase/quotations-received', response=List[QuoteListOut])
def quotations_received(request):
    """Quotations suppliers have sent us on MakeSetu."""
    membership = _viewer(request, PURCHASE_ROLES)
    found = (Q.objects.filter(customer=membership.company).exclude(status__in=[Q.Status.DRAFT, Q.Status.SUPERSEDED])
             .select_related('company', 'sales_order'))
    return [{**_quote_row(q, q.company), 'sales_order_number': ''} for q in found[:LIST_LIMIT]]


@router.get('/purchase/quotations-received/{quotation_id}', response=QuotationOut)
def quotation_received(request, quotation_id: int):
    membership = _viewer(request, PURCHASE_ROLES)
    return _quote_out(_received(membership, quotation_id), membership)


@router.post('/purchase/quotations-received/{quotation_id}/response', response=QuotationOut)
def respond_to_quotation(request, quotation_id: int, payload: QuoteResponseIn):
    membership = _writer(request)
    q = _run(services.customer_response, membership, _received(membership, quotation_id), payload.accepted, payload.note)
    return _quote_out(_received(membership, q.pk), membership)


class QuotePoLineIn(Schema):
    quotation_line_id: int
    item_id: int  # the customer's own item for this line


class QuotePoIn(Schema):
    ship_to_id: int
    lines: List[QuotePoLineIn]


class QuotePoOut(Schema):
    purchase_order_id: int
    purchase_order_number: str


@router.post('/purchase/quotations-received/{quotation_id}/purchase-order', response=QuotePoOut)
def raise_purchase_order(request, quotation_id: int, payload: QuotePoIn):
    """Our own draft purchase order from a supplier's quotation, at its rates."""
    membership = _writer(request)
    order = _run(services.customer_purchase_order, membership, _received(membership, quotation_id), payload.dict())
    return {'purchase_order_id': order.pk, 'purchase_order_number': order.number}


# --- Requests for quotation -----------------------------------------------------------------------

class RfqLineIn(Schema):
    id: Optional[int] = None  # an existing line, so its drawing stays with it
    item_id: int
    quantity: Decimal
    description: str = ''
    technology: str = ''      # accounts.ManufacturingTech key
    material: str = ''        # accounts.MaterialCapability key


class RfqIn(Schema):
    title: str
    ship_to_id: int
    rfq_date: Optional[date] = None
    respond_by: Optional[date] = None
    required_by: Optional[date] = None
    notes: str = ''
    lines: List[RfqLineIn]
    supplier_ids: List[int] = []
    audience: str = 'partners'  # partners, marketplace or both
    nda_required: bool = False
    nda_text: str = ''


class RfqLineOut(Schema):
    id: int
    item_id: int
    item_code: str
    item_name: str
    description: str
    quantity: Decimal
    unit: str
    awarded_to: Optional[int]  # the invite it was awarded to
    technology: str
    technology_label: str
    material: str
    material_label: str
    drawing_url: str           # '' when none


class RfqOfferOut(Schema):
    invite_id: int
    rate: Decimal
    gst_rate: Decimal
    value: Decimal
    lowest: bool


class RfqCompareLineOut(Schema):
    line: RfqLineOut
    offers: List[RfqOfferOut]


class RfqInviteOut(Schema):
    id: int
    supplier: PartyOut
    status: str
    status_label: str
    their_reference: str
    valid_until: Optional[date]
    delivery_days: Optional[int]
    payment_terms_days: Optional[int]
    remarks: str
    entered_by_supplier: bool
    lines_quoted: int
    complete: bool
    taxable_value: Decimal
    total: Decimal
    purchase_order_id: Optional[int]
    purchase_order_number: str
    via_marketplace: bool
    revision_requested: bool   # we asked them to revise; not yet revised
    revision_note: str
    revised_at: Optional[datetime]
    revisions: int             # earlier versions kept
    quoted_before_change: bool  # the RFQ changed after this quote
    rejection_reason: str
    tooling_cost: Decimal
    quote_file_url: str  # '' when they attached none


class AmendmentOut(Schema):
    number: int
    reason: str
    changes: List[str]
    created_at: datetime
    created_by: str


class RfqQuoteRevisionLineOut(Schema):
    rfq_line_id: int
    item_name: str
    rate: Decimal
    gst_rate: Decimal


class RfqQuoteRevisionOut(Schema):
    created_at: datetime   # when it was replaced
    changed_by: str
    quoted_at: Optional[datetime]
    their_reference: str
    valid_until: Optional[date]
    delivery_days: Optional[int]
    payment_terms_days: Optional[int]
    remarks: str
    tooling_cost: Decimal
    lines: List[RfqQuoteRevisionLineOut]


class RfqAmendLineIn(Schema):
    id: int
    quantity: Optional[Decimal] = None
    description: Optional[str] = None


class RfqAmendIn(Schema):
    reason: str
    respond_by: Optional[date] = None
    required_by: Optional[date] = None
    notes: Optional[str] = None
    lines: List[RfqAmendLineIn] = []


class RfqActionsOut(Schema):
    edit: bool
    send: bool
    publish: bool
    enter_quotes: bool
    award: bool
    cancel: bool
    drawings: bool  # attach or remove line drawings
    amend: bool     # change it after it's sent


class RfqOut(Schema):
    id: int
    number: str
    title: str
    status: str
    status_label: str
    rfq_date: date
    respond_by: Optional[date]
    required_by: Optional[date]
    ship_to_id: int
    ship_to: str
    notes: str
    cancel_reason: str
    lines: List[RfqCompareLineOut]
    suppliers: List[RfqInviteOut]
    created_by: str
    # On the marketplace too (POST /rfqs/{id}/publish).
    on_marketplace: bool
    audience: str
    audience_label: str
    nda_required: bool
    nda_text: str
    amendments: List[AmendmentOut]
    actions: RfqActionsOut


def _line_extras(l, drawing_url):
    return {'technology': l.technology, 'technology_label': market.TECHNOLOGIES.get(l.technology, ''),
            'material': l.material, 'material_label': market.MATERIALS.get(l.material, ''),
            'drawing_url': drawing_url if l.drawing else ''}


def _rfq_line(l):
    return {'id': l.pk, 'item_id': l.item_id, 'item_code': l.item.code, 'item_name': l.item.name, 'description': l.description,
            'quantity': l.quantity, 'unit': l.unit, 'awarded_to': l.awarded_to_id,
            **_line_extras(l, f"/api/v1/rfqs/{l.rfq_id}/lines/{l.pk}/drawing")}


def _amendments(rfq):
    return [{'number': a.number, 'reason': a.reason, 'changes': a.changes, 'created_at': a.created_at,
             'created_by': _name(a.created_by)} for a in rfq.amendments.select_related('created_by').order_by('-number')]


def _last_change(rfq):
    last = rfq.amendments.order_by('-created_at').first()
    return last.created_at if last else None


def _invite_history(invite, last_change):
    return {'revision_requested': invite.revision_requested_at is not None, 'revision_note': invite.revision_note,
            'revised_at': invite.revised_at, 'revisions': invite.revisions.count(),
            'quoted_before_change': bool(last_change and invite.quoted_at and invite.quoted_at < last_change
                                         and invite.status == RfqSupplier.Status.QUOTED),
            'rejection_reason': invite.rejection_reason}


def _revisions(invite):
    names = dict(invite.rfq.lines.values_list('pk', 'item__name'))
    out = []
    for r in invite.revisions.select_related('changed_by'):
        s = r.snapshot
        out.append({'created_at': r.created_at, 'changed_by': _name(r.changed_by),
                    'quoted_at': s.get('quoted_at'), 'their_reference': s.get('their_reference') or '',
                    'valid_until': s.get('valid_until'), 'delivery_days': s.get('delivery_days'),
                    'payment_terms_days': s.get('payment_terms_days'), 'remarks': s.get('remarks') or '',
                    'tooling_cost': s.get('tooling_cost') or '0',
                    'lines': [{'rfq_line_id': l['rfq_line_id'], 'item_name': names.get(l['rfq_line_id'], 'A line since removed'),
                               'rate': l['rate'], 'gst_rate': l['gst_rate']} for l in s.get('lines', [])]})
    return out


def _rfq_out(rfq, membership):
    compare = services.comparison(rfq)
    last_change = _last_change(rfq)
    manage = _writes_allowed(membership) and _can(membership, 'po.create')
    S = Rfq.Status
    return {
        'id': rfq.pk, 'number': rfq.number, 'title': rfq.title, 'status': rfq.status, 'status_label': rfq.get_status_display(),
        'rfq_date': rfq.rfq_date, 'respond_by': rfq.respond_by, 'required_by': rfq.required_by, 'ship_to_id': rfq.ship_to_id,
        'ship_to': rfq.ship_to.name, 'notes': rfq.notes, 'cancel_reason': rfq.cancel_reason,
        'lines': [{'line': _rfq_line(r['line']),
                   'offers': [{'invite_id': o['invite'].pk, 'rate': o['rate'], 'gst_rate': o['gst_rate'], 'value': o['value'],
                               'lowest': o['lowest']} for o in r['offers']]} for r in compare['lines']],
        'suppliers': [{
            'id': t['invite'].pk, 'supplier': _party(t['invite'].supplier), 'status': t['invite'].status,
            'status_label': t['invite'].get_status_display(), 'their_reference': t['invite'].their_reference,
            'valid_until': t['invite'].valid_until, 'delivery_days': t['invite'].delivery_days,
            'payment_terms_days': t['invite'].payment_terms_days, 'remarks': t['invite'].remarks,
            'entered_by_supplier': t['invite'].entered_by_supplier, 'lines_quoted': t['lines_quoted'], 'complete': t['complete'],
            'taxable_value': t['taxable_value'], 'total': t['total'], 'purchase_order_id': t['invite'].purchase_order_id,
            'purchase_order_number': t['invite'].purchase_order.number if t['invite'].purchase_order_id else '',
            'via_marketplace': t['invite'].via_marketplace, **_invite_history(t['invite'], last_change),
            'tooling_cost': t['invite'].tooling_cost,
            'quote_file_url': (f"/api/v1/rfqs/{rfq.pk}/suppliers/{t['invite'].pk}/quote-file" if t['invite'].quote_file else ''),
        } for t in compare['suppliers']],
        'created_by': _name(rfq.created_by),
        'on_marketplace': bool(rfq.published_at),
        'audience': rfq.audience, 'audience_label': rfq.get_audience_display(),
        'nda_required': rfq.nda_required, 'nda_text': rfq.nda_text, 'amendments': _amendments(rfq),
        'actions': {'drawings': manage and rfq.status in (S.DRAFT, S.SENT), 'amend': manage and rfq.status == S.SENT,'edit': manage and rfq.status == S.DRAFT, 'send': manage and rfq.status == S.DRAFT,
                    'publish': (manage and _can(membership, 'marketplace.rfq') and rfq.status == S.SENT
                                and not rfq.published_at),
                    'enter_quotes': manage and rfq.status == S.SENT,
                    'award': manage and rfq.status == S.SENT and any(t['lines_quoted'] for t in compare['suppliers']),
                    'cancel': manage and rfq.status in (S.DRAFT, S.SENT)},
    }


def _rfq(membership, rfq_id):
    return get_object_or_404(Rfq.objects.select_related('ship_to', 'created_by'), pk=rfq_id, company=membership.company)


class RfqListOut(Schema):
    id: int
    number: str
    title: str
    status: str
    status_label: str
    rfq_date: date
    respond_by: Optional[date]
    asked: int
    quoted: int


@router.get('/rfqs', response=List[RfqListOut])
def list_rfqs(request):
    membership = _viewer(request, PURCHASE_ROLES)
    rows = []
    for rfq in Rfq.objects.filter(company=membership.company).prefetch_related('suppliers')[:LIST_LIMIT]:
        invites = list(rfq.suppliers.all())
        rows.append({'id': rfq.pk, 'number': rfq.number, 'title': rfq.title, 'status': rfq.status,
                     'status_label': rfq.get_status_display(), 'rfq_date': rfq.rfq_date, 'respond_by': rfq.respond_by,
                     'asked': len(invites), 'quoted': sum(1 for i in invites if i.quoted_at and i.status != RfqSupplier.Status.DECLINED)})
    return rows


@router.get('/rfqs/{rfq_id}', response=RfqOut)
def get_rfq(request, rfq_id: int):
    """The RFQ with every supplier's quote side by side."""
    membership = _viewer(request, PURCHASE_ROLES)
    rfq = _rfq(membership, rfq_id)
    return _rfq_out(rfq, membership)


@router.post('/rfqs', response=RfqOut)
def create_rfq(request, payload: RfqIn):
    membership = _writer(request)
    rfq = _run(services.save_rfq, membership, Rfq(), payload.dict())
    return _rfq_out(_rfq(membership, rfq.pk), membership)


@router.put('/rfqs/{rfq_id}', response=RfqOut)
def update_rfq(request, rfq_id: int, payload: RfqIn):
    membership = _writer(request)
    rfq = _run(services.save_rfq, membership, _rfq(membership, rfq_id), payload.dict())
    return _rfq_out(_rfq(membership, rfq.pk), membership)


@router.post('/rfqs/{rfq_id}/publish', response=RfqOut)
def publish_rfq(request, rfq_id: int):
    """Puts a sent RFQ on the MakeSetu marketplace too, so suppliers who aren't partners yet can quote."""
    membership = _writer(request)
    decision = access.check(membership, 'marketplace.rfq')
    if not decision:
        raise HttpError(403, decision.reason)
    try:
        market.publish(membership, _rfq(membership, rfq_id))
    except market.MarketplaceError as exc:
        raise HttpError(400, str(exc))
    return _rfq_out(_rfq(membership, rfq_id), membership)


@router.post('/rfqs/{rfq_id}/send', response=RfqOut)
def send_rfq(request, rfq_id: int):
    membership = _writer(request)
    rfq = _run(services.send_rfq, membership, _rfq(membership, rfq_id))
    return _rfq_out(_rfq(membership, rfq.pk), membership)


class RfqAddSupplierIn(Schema):
    supplier_id: int


@router.post('/rfqs/{rfq_id}/suppliers', response=RfqOut)
def add_rfq_supplier(request, rfq_id: int, payload: RfqAddSupplierIn):
    membership = _writer(request)
    _run(services.add_supplier, membership, _rfq(membership, rfq_id), payload.supplier_id)
    return _rfq_out(_rfq(membership, rfq_id), membership)


class RfqQuoteLineIn(Schema):
    rfq_line_id: int
    rate: Optional[Decimal] = None   # left out: not quoted
    gst_rate: Optional[Decimal] = None


class RfqQuoteIn(Schema):
    their_reference: str = ''
    valid_until: Optional[date] = None
    delivery_days: Optional[int] = None
    payment_terms_days: Optional[int] = None
    remarks: str = ''
    tooling_cost: Decimal = Decimal('0')  # one-time, before GST
    lines: List[RfqQuoteLineIn]


def _invite(rfq, invite_id):
    return get_object_or_404(RfqSupplier, pk=invite_id, rfq=rfq)


@router.post('/rfqs/{rfq_id}/suppliers/{invite_id}/quote', response=RfqOut)
def enter_quote(request, rfq_id: int, invite_id: int, payload: RfqQuoteIn):
    """A supplier's quote, entered for them (from their email or letter)."""
    membership = _writer(request)
    rfq = _rfq(membership, rfq_id)
    _run(services.save_quote, membership, _invite(rfq, invite_id), payload.dict())
    return _rfq_out(_rfq(membership, rfq_id), membership)


@router.post('/rfqs/{rfq_id}/suppliers/{invite_id}/decline', response=RfqOut)
def mark_declined(request, rfq_id: int, invite_id: int, payload: QuoteReasonIn):
    """The supplier said they won't quote."""
    membership = _writer(request)
    rfq = _rfq(membership, rfq_id)
    _run(services.decline_rfq, membership, _invite(rfq, invite_id), payload.reason)
    return _rfq_out(_rfq(membership, rfq_id), membership)


class RfqAwardLineIn(Schema):
    rfq_line_id: int
    invite_id: int


class RfqAwardIn(Schema):
    # Either every line a supplier quoted for, or line by line.
    invite_id: Optional[int] = None
    awards: List[RfqAwardLineIn] = []


class RfqAwardedOut(Schema):
    rfq: RfqOut
    purchase_order_ids: List[int]


@router.post('/rfqs/{rfq_id}/award', response=RfqAwardedOut)
def award_rfq(request, rfq_id: int, payload: RfqAwardIn):
    """Awards the RFQ and raises a draft purchase order for each supplier chosen."""
    membership = _writer(request)
    orders = _run(services.award, membership, _rfq(membership, rfq_id), payload.dict())
    return {'rfq': _rfq_out(_rfq(membership, rfq_id), membership), 'purchase_order_ids': [o.pk for o in orders]}


@router.post('/rfqs/{rfq_id}/cancel', response=RfqOut)
def cancel_rfq(request, rfq_id: int, payload: QuoteReasonIn):
    membership = _writer(request)
    _run(services.cancel_rfq, membership, _rfq(membership, rfq_id), payload.reason)
    return _rfq_out(_rfq(membership, rfq_id), membership)


@router.delete('/rfqs/{rfq_id}', response={204: None})
def delete_rfq(request, rfq_id: int):
    membership = _writer(request)
    rfq = _rfq(membership, rfq_id)
    if rfq.status != Rfq.Status.DRAFT or not _can(membership, 'po.create'):
        raise HttpError(400, "Only a draft RFQ can be deleted; cancel it instead.")
    rfq.delete()
    return 204, None


@router.get('/rfqs/{rfq_id}/pdf')
def rfq_pdf(request, rfq_id: int):
    """The RFQ to send to a supplier who isn't on MakeSetu."""
    from printouts import render

    membership = _viewer(request, PURCHASE_ROLES)
    rfq = _rfq(membership, rfq_id)
    return _pdf_response(render.request_for_quotation(rfq), rfq.number)


# The supplier's side.

class RfqReceivedLineOut(Schema):
    rfq_line_id: int
    item_code: str
    item_name: str
    hsn_code: str
    description: str
    quantity: Decimal
    unit: str
    rate: Optional[Decimal]
    gst_rate: Optional[Decimal]
    awarded_to_you: Optional[bool]
    technology: str
    technology_label: str
    material: str
    material_label: str
    has_drawing: bool
    drawing_url: str  # '' until the NDA (if any) is accepted


class RfqReceivedOut(Schema):
    invite_id: int
    rfq_id: int
    rfq_number: str
    title: str
    buyer: PartyOut
    rfq_date: date
    respond_by: Optional[date]
    required_by: Optional[date]
    deliver_to: str
    notes: str
    rfq_status: str
    status: str
    status_label: str
    their_reference: str
    valid_until: Optional[date]
    delivery_days: Optional[int]
    payment_terms_days: Optional[int]
    remarks: str
    lines: List[RfqReceivedLineOut]
    can_quote: bool
    via_marketplace: bool
    nda_required: bool
    nda_text: str
    nda_accepted: bool
    revision_requested: bool
    revision_note: str
    revisions: int
    quoted_before_change: bool
    rejection_reason: str
    amendments: List[AmendmentOut]
    tooling_cost: Decimal
    quote_file_url: str




def _received_out(invite, membership):
    rfq = invite.rfq
    quotes = {q.line_id: q for q in invite.quote_lines.all()}
    address = rfq.ship_to.address
    awarded = rfq.status == Rfq.Status.AWARDED
    nda_ok = not rfq.nda_required or market.nda_accepted(rfq, membership.company)
    drawings_ok = nda_ok
    return {
        'invite_id': invite.pk, 'rfq_id': rfq.pk, 'rfq_number': rfq.number, 'title': rfq.title, 'buyer': _party(rfq.company),
        'rfq_date': rfq.rfq_date, 'respond_by': rfq.respond_by, 'required_by': rfq.required_by,
        'deliver_to': ', '.join(p for p in (address.city, address.state) if p) if address else (rfq.company.city or ''),
        'notes': rfq.notes, 'rfq_status': rfq.status, 'status': invite.status, 'status_label': invite.get_status_display(),
        'their_reference': invite.their_reference, 'valid_until': invite.valid_until, 'delivery_days': invite.delivery_days,
        'payment_terms_days': invite.payment_terms_days, 'remarks': invite.remarks,
        'lines': [{'rfq_line_id': l.pk, 'item_code': l.item.code, 'item_name': l.item.name, 'hsn_code': l.item.hsn_code,
                   'description': l.description, 'quantity': l.quantity, 'unit': l.unit,
                   'rate': quotes[l.pk].rate if l.pk in quotes else None, 'gst_rate': quotes[l.pk].gst_rate if l.pk in quotes else None,
                   'awarded_to_you': (l.awarded_to_id == invite.pk) if awarded else None,
                   'has_drawing': bool(l.drawing),
                   **_line_extras(l, f"/api/v1/sales/rfqs/{rfq.pk}/lines/{l.pk}/drawing" if drawings_ok else '')}
                  for l in rfq.lines.select_related('item')],
        'can_quote': (rfq.status == Rfq.Status.SENT and _writes_allowed(membership) and nda_ok
                      and invite.status != RfqSupplier.Status.REJECTED
                      and (_can(membership, 'marketplace.quote') if invite.via_marketplace
                           else _can(membership, 'quotation.create', rfq.company))),
        'via_marketplace': invite.via_marketplace, 'nda_required': rfq.nda_required,
        'nda_text': rfq.nda_text if rfq.nda_required else '', 'nda_accepted': nda_ok and rfq.nda_required,
        **{k: v for k, v in _invite_history(invite, _last_change(rfq)).items() if k != 'revised_at'},
        'amendments': _amendments(rfq),
        'tooling_cost': invite.tooling_cost,
        'quote_file_url': f"/api/v1/sales/rfqs-received/{invite.pk}/quote-file" if invite.quote_file else '',
    }


def _invite_received(membership, invite_id):
    invite = (RfqSupplier.objects.select_related('rfq__company', 'rfq__ship_to__address')
              .filter(pk=invite_id, supplier=membership.company).exclude(rfq__status=Rfq.Status.DRAFT).first())
    if invite is None:
        raise Http404
    return invite


@router.get('/sales/rfqs-received', response=List[RfqReceivedOut])
def rfqs_received(request):
    """RFQs customers have sent us on MakeSetu."""
    membership = _viewer(request, SALES_ROLES)
    invites = (RfqSupplier.objects.filter(supplier=membership.company).exclude(rfq__status=Rfq.Status.DRAFT)
               .select_related('rfq__company', 'rfq__ship_to__address').order_by('-rfq__rfq_date', '-id'))
    return [_received_out(i, membership) for i in invites[:LIST_LIMIT]]


@router.get('/sales/rfqs-received/{invite_id}', response=RfqReceivedOut)
def rfq_received(request, invite_id: int):
    membership = _viewer(request, SALES_ROLES)
    return _received_out(_invite_received(membership, invite_id), membership)


@router.post('/sales/rfqs-received/{invite_id}/quote', response=RfqReceivedOut)
def quote_on_rfq(request, invite_id: int, payload: RfqQuoteIn):
    """Our quote to the customer, against their RFQ."""
    membership = _writer(request)
    invite = _run(services.save_quote, membership, _invite_received(membership, invite_id), payload.dict(), True)
    return _received_out(_invite_received(membership, invite.pk), membership)


@router.post('/sales/rfqs-received/{invite_id}/quote-file', response=RfqReceivedOut)
def attach_quote_file(request, invite_id: int, file: UploadedFile = File(...)):
    """Our own quote document beside the rates (PDF, spreadsheet...; up to 10 MB)."""
    membership = _writer(request)
    invite = _run(services.set_quote_file, membership, _invite_received(membership, invite_id), file)
    return _received_out(_invite_received(membership, invite.pk), membership)


@router.delete('/sales/rfqs-received/{invite_id}/quote-file', response=RfqReceivedOut)
def remove_quote_file(request, invite_id: int):
    membership = _writer(request)
    invite = _run(services.set_quote_file, membership, _invite_received(membership, invite_id), None)
    return _received_out(_invite_received(membership, invite.pk), membership)


def _quote_file_response(invite):
    if not invite.quote_file:
        raise Http404
    ext = os.path.splitext(invite.quote_file.name)[1].lower()
    return FileResponse(invite.quote_file.open('rb'), as_attachment=True,
                        filename=f"{invite.rfq.number}-quote-{(invite.supplier.name or invite.supplier.legal_name)[:30]}{ext}")


@router.get('/sales/rfqs-received/{invite_id}/quote-file')
def our_quote_file(request, invite_id: int):
    return _quote_file_response(_invite_received(_viewer(request, SALES_ROLES), invite_id))


@router.get('/rfqs/{rfq_id}/suppliers/{invite_id}/quote-file')
def supplier_quote_file(request, rfq_id: int, invite_id: int):
    rfq = _rfq(_viewer(request, PURCHASE_ROLES), rfq_id)
    return _quote_file_response(_invite(rfq, invite_id))


# --- quote templates (Sales) -------------------------------------------------------------------

class QuoteTemplateIn(Schema):
    name: str
    delivery_days: Optional[int] = None
    payment_terms_days: Optional[int] = None
    validity_days: Optional[int] = None
    tooling_cost: Decimal = Decimal('0')
    remarks: str = ''


class QuoteTemplateOut(QuoteTemplateIn):
    id: int


class QuoteTemplatesOut(Schema):
    allowed: bool        # the plan includes quote templates
    needs_plan: str      # otherwise, the plan that does
    templates: List[QuoteTemplateOut]


def _template_out(t):
    return {'id': t.pk, 'name': t.name, 'delivery_days': t.delivery_days, 'payment_terms_days': t.payment_terms_days,
            'validity_days': t.validity_days, 'tooling_cost': t.tooling_cost, 'remarks': t.remarks}


@router.get('/sales/quote-templates', response=QuoteTemplatesOut)
def quote_templates(request):
    from plans import erp
    membership = membership_for(request)
    if not (_can(membership, 'quotation.create') or _can(membership, 'marketplace.quote')):
        raise HttpError(403, "Your role doesn't include quoting.")
    allowed = erp.includes(membership.company.erp_plan, erp.QUOTE_TEMPLATES)
    needed = '' if allowed else erp.PLANS[erp.first_plan_with(erp.QUOTE_TEMPLATES)]['label']
    templates = membership.company.quote_templates.all() if allowed else []
    return {'allowed': allowed, 'needs_plan': needed, 'templates': [_template_out(t) for t in templates]}


@router.post('/sales/quote-templates', response=QuoteTemplateOut)
def create_quote_template(request, payload: QuoteTemplateIn):
    from .models import QuoteTemplate
    membership = _writer(request)
    return _template_out(_run(services.save_template, membership, QuoteTemplate(), payload.dict()))


@router.put('/sales/quote-templates/{template_id}', response=QuoteTemplateOut)
def update_quote_template(request, template_id: int, payload: QuoteTemplateIn):
    membership = _writer(request)
    template = get_object_or_404(membership.company.quote_templates, pk=template_id)
    return _template_out(_run(services.save_template, membership, template, payload.dict()))


@router.delete('/sales/quote-templates/{template_id}', response={204: None})
def delete_quote_template(request, template_id: int):
    membership = _writer(request)
    _run(services.delete_template, membership, get_object_or_404(membership.company.quote_templates, pk=template_id))
    return 204, None


@router.get('/sales/rfqs-received/{invite_id}/revisions', response=List[RfqQuoteRevisionOut])
def our_quote_revisions(request, invite_id: int):
    """Our earlier versions of the quote."""
    membership = _viewer(request, SALES_ROLES)
    return _revisions(_invite_received(membership, invite_id))


@router.post('/sales/rfqs-received/{invite_id}/nda', response=RfqReceivedOut)
def accept_rfq_nda(request, invite_id: int):
    """We accept the buyer's NDA: the drawings open, and we can quote."""
    membership = _writer(request)
    if not _can(membership, 'quotation.create') and not _can(membership, 'marketplace.quote'):
        raise HttpError(403, "Your role doesn't include quoting.")
    invite = _invite_received(membership, invite_id)
    try:
        market.accept_nda(membership, invite.rfq)
    except market.MarketplaceError as exc:
        raise HttpError(400, str(exc))
    return _received_out(_invite_received(membership, invite_id), membership)


# --- revisions, rejections, changes after sending ------------------------------------------------


@router.post('/rfqs/{rfq_id}/suppliers/{invite_id}/request-revision', response=RfqOut)
def ask_to_revise(request, rfq_id: int, invite_id: int, payload: QuoteReasonIn):
    """Asks the supplier to revise their quote; `reason` is what we'd like changed."""
    membership = _writer(request)
    rfq = _rfq(membership, rfq_id)
    _run(services.request_revision, membership, rfq, _invite(rfq, invite_id), payload.reason)
    return _rfq_out(_rfq(membership, rfq_id), membership)


@router.post('/rfqs/{rfq_id}/suppliers/{invite_id}/reject', response=RfqOut)
def reject_supplier_quote(request, rfq_id: int, invite_id: int, payload: QuoteReasonIn):
    membership = _writer(request)
    rfq = _rfq(membership, rfq_id)
    _run(services.reject_quote, membership, rfq, _invite(rfq, invite_id), payload.reason)
    return _rfq_out(_rfq(membership, rfq_id), membership)


@router.get('/rfqs/{rfq_id}/suppliers/{invite_id}/revisions', response=List[RfqQuoteRevisionOut])
def quote_revisions(request, rfq_id: int, invite_id: int):
    """A supplier's earlier versions of their quote, newest first."""
    rfq = _rfq(_viewer(request, PURCHASE_ROLES), rfq_id)
    return _revisions(_invite(rfq, invite_id))


@router.post('/rfqs/{rfq_id}/amend', response=RfqOut)
def amend_rfq(request, rfq_id: int, payload: RfqAmendIn):
    """Changes a sent RFQ; every supplier asked (or who opened it on the marketplace) is told.
    Only the fields sent are changed."""
    membership = _writer(request)
    data = payload.dict(exclude_unset=True)
    data['lines'] = [l for l in data.get('lines', [])]
    _run(services.amend_rfq, membership, _rfq(membership, rfq_id), data)
    return _rfq_out(_rfq(membership, rfq_id), membership)


# --- drawings ---------------------------------------------------------------------------------


def _line(rfq, line_id):
    return get_object_or_404(rfq.lines.all(), pk=line_id)


def _drawing_response(rfq, line):
    if not line.drawing:
        raise Http404
    ext = os.path.splitext(line.drawing.name)[1].lower()
    return FileResponse(line.drawing.open('rb'), as_attachment=True, filename=f"{rfq.number}-line-{line.position}{ext}")


@router.post('/rfqs/{rfq_id}/lines/{line_id}/drawing', response=RfqOut)
def upload_drawing(request, rfq_id: int, line_id: int, file: UploadedFile = File(...)):
    """A line's drawing (PDF, image or CAD, up to 20 MB), while the RFQ is open."""
    membership = _writer(request)
    rfq = _rfq(membership, rfq_id)
    _run(services.set_drawing, membership, rfq, _line(rfq, line_id), file)
    return _rfq_out(_rfq(membership, rfq_id), membership)


@router.delete('/rfqs/{rfq_id}/lines/{line_id}/drawing', response=RfqOut)
def remove_drawing(request, rfq_id: int, line_id: int):
    membership = _writer(request)
    rfq = _rfq(membership, rfq_id)
    _run(services.set_drawing, membership, rfq, _line(rfq, line_id), None)
    return _rfq_out(_rfq(membership, rfq_id), membership)


@router.get('/rfqs/{rfq_id}/lines/{line_id}/drawing')
def download_drawing(request, rfq_id: int, line_id: int):
    rfq = _rfq(_viewer(request, PURCHASE_ROLES), rfq_id)
    return _drawing_response(rfq, _line(rfq, line_id))


@router.get('/sales/rfqs/{rfq_id}/lines/{line_id}/drawing')
def supplier_drawing(request, rfq_id: int, line_id: int):
    """The drawing for a supplier: asked, or opened from Find work, with the NDA accepted."""
    membership = _viewer(request, SALES_ROLES)
    rfq = get_object_or_404(Rfq, pk=rfq_id)
    if rfq.company_id == membership.company_id or not market.may_see_drawings(rfq, membership.company):
        raise Http404
    return _drawing_response(rfq, _line(rfq, line_id))


@router.post('/sales/rfqs-received/{invite_id}/decline', response=RfqReceivedOut)
def decline_rfq_received(request, invite_id: int, payload: QuoteReasonIn):
    membership = _writer(request)
    invite = _run(services.decline_rfq, membership, _invite_received(membership, invite_id), payload.reason, True)
    return _received_out(_invite_received(membership, invite.pk), membership)
