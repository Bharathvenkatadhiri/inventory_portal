"""/api/v1 Sales → Find work: RFQs on the marketplace that a manufacturer
can quote on, best match first. Opening one (to see its lines and drawings)
counts against the plan's matched RFQs for the month; quoting joins the RFQ
(quotations.marketplace.join) and then works like any RFQ received."""
from datetime import date, datetime
from decimal import Decimal
from typing import List, Optional

from django.http import Http404
from django.shortcuts import get_object_or_404
from ninja import Router, Schema
from ninja.errors import HttpError

from organizations.app_api import membership_for
from plans import erp, usage

from . import marketplace as market
from .models import Rfq, RfqDelivery, RfqSupplier

router = Router(tags=['find work'])
LIST_LIMIT = 200
PERMISSION = 'marketplace.quote'


def _run(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except market.MarketplaceError as exc:
        raise HttpError(400, str(exc))


class BuyerOut(Schema):
    id: int
    name: str
    city: str
    state: str


class FindWorkRowOut(Schema):
    rfq_id: int
    number: str
    title: str
    buyer: BuyerOut
    respond_by: Optional[date]
    required_by: Optional[date]
    lines: int
    processes: List[str]
    materials: List[str]
    match_score: Optional[int]  # None when the plan doesn't include matching
    opened: bool
    declined: bool
    nda_required: bool
    invite_id: Optional[int]  # set once we've joined (or were asked): quote in RFQs received
    invite_status: str


class LimitOut(Schema):
    used: int
    limit: Optional[int]


class FindWorkOut(Schema):
    opened_this_month: LimitOut
    profile_ready: bool  # the marketplace profile names processes, so matching works
    matching: bool       # match scores and details are on the plan
    matching_plan: str   # otherwise, the plan that has them
    items: List[FindWorkRowOut]


class FindWorkLineOut(Schema):
    item_name: str
    description: str
    quantity: Decimal
    unit: str
    technology_label: str
    material_label: str
    has_drawing: bool
    drawing_url: str  # '' until the NDA (if any) is accepted
    process_match: Optional[bool]   # we have the process (None: not named, or matching not on the plan)
    material_match: Optional[bool]


class FindWorkChangeOut(Schema):
    number: int
    reason: str
    changes: List[str]
    created_at: datetime


class FindWorkDetailOut(FindWorkRowOut):
    changes: List[FindWorkChangeOut]
    notes: str
    deliver_to: str
    nda_text: str
    nda_accepted: bool
    detail_lines: List[FindWorkLineOut]


class DeclineIn(Schema):
    reason: str = ''


def _buyer(company):
    return {'id': company.pk, 'name': company.name or company.legal_name, 'city': company.city or '', 'state': company.state or ''}


def _row(rfq, deliveries, invites, capabilities, materials, matching=True):
    lines = list(rfq.lines.all())
    delivery = deliveries.get(rfq.pk)
    invite = invites.get(rfq.pk)
    return {
        'rfq_id': rfq.pk, 'number': rfq.number, 'title': rfq.title, 'buyer': _buyer(rfq.company),
        'respond_by': rfq.respond_by, 'required_by': rfq.required_by, 'lines': len(lines),
        'processes': sorted({market.TECHNOLOGIES[l.technology] for l in lines if l.technology in market.TECHNOLOGIES}),
        'materials': sorted({market.MATERIALS[l.material] for l in lines if l.material in market.MATERIALS}),
        'match_score': (delivery.match_score if delivery else market.match_score(rfq, capabilities, materials)) if matching else None,
        'opened': delivery is not None, 'declined': bool(delivery and delivery.declined_at),
        'nda_required': rfq.nda_required,
        'invite_id': invite.pk if invite else None, 'invite_status': invite.get_status_display() if invite else '',
    }


def _context(company, rfqs):
    ids = [r.pk for r in rfqs]
    deliveries = {d.rfq_id: d for d in RfqDelivery.objects.filter(company=company, rfq_id__in=ids)}
    invites = {i.rfq_id: i for i in RfqSupplier.objects.filter(supplier=company, rfq_id__in=ids)}
    capabilities, materials = market.profile_keys(company)
    return deliveries, invites, capabilities, materials


def _detail(rfq, membership):
    company = membership.company
    matching = market.matching_on(company)
    context = _context(company, [rfq])
    row = _row(rfq, *context, matching=matching)
    if not row['opened'] and row['invite_id'] is None:
        raise Http404
    nda_ok = not rfq.nda_required or market.nda_accepted(rfq, company)
    address = rfq.ship_to.address
    return {
        **row, 'notes': rfq.notes,
        'changes': [{'number': a.number, 'reason': a.reason, 'changes': a.changes, 'created_at': a.created_at}
                    for a in rfq.amendments.order_by('-number')], 'nda_text': rfq.nda_text if rfq.nda_required else '',
        'nda_accepted': rfq.nda_required and nda_ok,
        'deliver_to': ', '.join(p for p in (address.city, address.state) if p) if address else (rfq.company.city or ''),
        'detail_lines': [{
            'item_name': l.item.name, 'description': l.description, 'quantity': l.quantity, 'unit': l.unit,
            'technology_label': market.TECHNOLOGIES.get(l.technology, ''), 'material_label': market.MATERIALS.get(l.material, ''),
            'has_drawing': bool(l.drawing),
            'drawing_url': f"/api/v1/sales/rfqs/{rfq.pk}/lines/{l.pk}/drawing" if l.drawing and nda_ok else '',
            **dict(zip(('process_match', 'material_match'),
                       market.line_match(l, context[2], context[3]) if matching else (None, None))),
        } for l in rfq.lines.select_related('item')],
    }


def _open_rfq(company, rfq_id):
    """A marketplace RFQ this company can see in Find work (open, or already joined)."""
    rfq = (Rfq.objects.select_related('company', 'ship_to__address').filter(pk=rfq_id, published_at__isnull=False)
           .exclude(company=company).exclude(status=Rfq.Status.DRAFT).first())
    if rfq is None:
        raise Http404
    return rfq


@router.get('/sales/find-work', response=FindWorkOut)
def find_work(request):
    """Open marketplace RFQs: best match first, ones we passed on last."""
    membership = membership_for(request, PERMISSION)
    company = membership.company
    rfqs = list(market.open_rfqs(company).select_related('company').prefetch_related('lines')
                .order_by('respond_by', '-published_at')[:LIST_LIMIT])
    context = _context(company, rfqs)
    matching = market.matching_on(company)
    rows = [_row(r, *context, matching=matching) for r in rfqs]
    # Best match first when the plan has matching; otherwise soonest due first (as fetched).
    rows.sort(key=lambda r: (r['declined'], -(r['match_score'] or 0)))
    plan = company.erp_plan or erp.DEFAULT_PLAN
    return {'opened_this_month': {'used': usage.used(company, erp.RFQS_RECEIVED),
                                  'limit': erp.marketplace_limit(plan, erp.RFQS_RECEIVED)},
            'profile_ready': bool(context[2]), 'matching': matching,
            'matching_plan': '' if matching else erp.PLANS[erp.first_plan_with(erp.MARKETPLACE_MATCHING)]['label'],
            'items': rows}


@router.get('/sales/find-work/{rfq_id}', response=FindWorkDetailOut)
def find_work_rfq(request, rfq_id: int):
    """An RFQ already opened (or joined)."""
    membership = membership_for(request, PERMISSION)
    return _detail(_open_rfq(membership.company, rfq_id), membership)


@router.post('/sales/find-work/{rfq_id}/open', response=FindWorkDetailOut)
def open_find_work_rfq(request, rfq_id: int):
    """See the RFQ's lines and drawings. The first time counts against the month's matched RFQs."""
    membership = membership_for(request, PERMISSION)
    rfq = _open_rfq(membership.company, rfq_id)
    _run(market.open_rfq, membership, rfq)
    return _detail(rfq, membership)


@router.post('/sales/find-work/{rfq_id}/nda', response=FindWorkDetailOut)
def accept_find_work_nda(request, rfq_id: int):
    membership = membership_for(request, PERMISSION, write=True)
    rfq = _open_rfq(membership.company, rfq_id)
    _run(market.accept_nda, membership, rfq)
    return _detail(rfq, membership)


class JoinOut(Schema):
    invite_id: int


@router.post('/sales/find-work/{rfq_id}/join', response=JoinOut)
def join_find_work_rfq(request, rfq_id: int):
    """We'll quote: the RFQ joins our RFQs received, where the quote is entered."""
    membership = membership_for(request, PERMISSION, write=True)
    invite = _run(market.join, membership, get_object_or_404(Rfq, pk=rfq_id))
    return {'invite_id': invite.pk}


@router.post('/sales/find-work/{rfq_id}/decline', response={204: None})
def decline_find_work_rfq(request, rfq_id: int, payload: DeclineIn):
    membership = membership_for(request, PERMISSION)
    _run(market.decline, membership, _open_rfq(membership.company, rfq_id), payload.reason)
    return 204, None
