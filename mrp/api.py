"""/api/v1/mrp: material requirements planning (Pro). Seeing the plan
needs mrp.plan; turning a suggestion into a draft work order needs
work_order.manage, into a draft purchase order po.create."""
from collections import defaultdict
from datetime import date
from decimal import Decimal
from typing import List, Optional

from django.utils import timezone
from ninja import Router, Schema
from ninja.errors import HttpError

from inventory.models import Item, Warehouse
from organizations.app_api import membership_for
from production import services as production
from production.models import WorkOrder
from purchase import services as purchase
from purchase.api import PartyOut, _party
from purchase.models import PurchaseOrder

from . import engine

router = Router(tags=['mrp'])


class MrpSuggestionOut(Schema):
    item_id: int
    item_code: str
    item_name: str
    unit: str
    # make (a work order) or buy (a purchase order)
    action: str
    quantity: Decimal
    need_by: date
    order_by: date
    late: bool
    reason: str
    supplier: Optional[PartyOut]
    lead_time_days: int


class MrpItemOut(Schema):
    item_id: int
    item_code: str
    item_name: str
    unit: str
    action: str
    on_hand: Decimal
    reorder_level: Decimal
    demand: Decimal
    supply: Decimal
    planned: Decimal


class MrpOut(Schema):
    today: date
    suggestions: List[MrpSuggestionOut]
    items: List[MrpItemOut]


@router.get('/mrp', response=MrpOut)
def mrp_plan(request, horizon_days: Optional[int] = None):
    """What to make and buy, by when, from open orders, BOMs, stock and what's already coming."""
    company = membership_for(request, 'mrp.plan').company
    plans = engine.run(company, horizon_days=horizon_days)
    suppliers = {}
    suggestions, items = [], []
    for plan in sorted(plans.values(), key=lambda p: p.item.code):
        item = plan.item
        if plan.action == 'buy' and plan.orders and item.pk not in suppliers:
            suppliers[item.pk] = engine.last_supplier(company, item)
        for o in plan.orders:
            supplier = suppliers.get(item.pk)
            suggestions.append({
                'item_id': item.pk, 'item_code': item.code, 'item_name': item.name, 'unit': item.unit, 'action': plan.action,
                'quantity': o['quantity'], 'need_by': o['need_by'], 'order_by': o['order_by'], 'late': o['late'], 'reason': o['for'],
                'supplier': _party(supplier) if supplier else None, 'lead_time_days': item.lead_time_days or 0,
            })
        items.append({'item_id': item.pk, 'item_code': item.code, 'item_name': item.name, 'unit': item.unit, 'action': plan.action,
                      'on_hand': plan.on_hand, 'reorder_level': plan.safety, 'demand': plan.demand, 'supply': plan.supply,
                      'planned': sum((o['quantity'] for o in plan.orders), Decimal('0'))})
    suggestions.sort(key=lambda s: (s['order_by'], s['item_code']))
    return {'today': timezone.localdate(), 'suggestions': suggestions, 'items': items}


class MrpMakeIn(Schema):
    item_id: int
    quantity: Decimal
    due_date: Optional[date] = None
    warehouse_id: Optional[int] = None


class MrpCreatedOut(Schema):
    id: int
    number: str


def _default_store(company, warehouse_id=None):
    if warehouse_id:
        return warehouse_id
    store = (Warehouse.objects.filter(company=company, kind=Warehouse.Kind.STORE, is_active=True).order_by('-is_default', 'name').first())
    if store is None:
        raise HttpError(400, "Add a warehouse first.")
    return store.pk


@router.post('/mrp/make', response=MrpCreatedOut)
def make(request, payload: MrpMakeIn):
    """A draft work order for a 'make' suggestion."""
    membership = membership_for(request, 'work_order.manage', write=True)
    store = _default_store(membership.company, payload.warehouse_id)
    try:
        wo = production.save_work_order(membership, WorkOrder(), {
            'item_id': payload.item_id, 'quantity': payload.quantity, 'due_date': payload.due_date,
            'source_warehouse_id': store, 'notes': 'Planned by MRP'})
    except production.ProductionError as exc:
        raise HttpError(400, str(exc))
    return {'id': wo.pk, 'number': wo.number}


class MrpBuyLineIn(Schema):
    item_id: int
    quantity: Decimal


class MrpBuyIn(Schema):
    supplier_id: int
    expected_date: Optional[date] = None
    warehouse_id: Optional[int] = None
    lines: List[MrpBuyLineIn]


@router.post('/mrp/buy', response=MrpCreatedOut)
def buy(request, payload: MrpBuyIn):
    """A draft purchase order for 'buy' suggestions from one supplier."""
    membership = membership_for(request, 'po.create', write=True)
    company = membership.company
    merged = defaultdict(Decimal)
    for line in payload.lines:
        merged[line.item_id] += line.quantity
    if not Item.objects.filter(company=company, pk__in=merged).count() == len(merged):
        raise HttpError(400, "Choose your own items.")
    expected = payload.expected_date if payload.expected_date and payload.expected_date >= timezone.localdate() else None
    try:
        order = purchase.save_order(membership, PurchaseOrder(), {
            'supplier_id': payload.supplier_id, 'ship_to_id': _default_store(company, payload.warehouse_id),
            'expected_date': expected, 'notes': 'Planned by MRP',
            'lines': [{'item_id': item_id, 'quantity': quantity} for item_id, quantity in merged.items()]})
    except purchase.PurchaseError as exc:
        raise HttpError(400, str(exc))
    return {'id': order.pk, 'number': order.number}
