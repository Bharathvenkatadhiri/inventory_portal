"""MRP: what to make and what to buy, and by when (Pro plan: MRP).

For every stock item, from the top of the BOMs down (low-level coding, so
an item used at several levels is planned once, after everything that
uses it):

  demand  = what's still to dispatch on confirmed sales orders (by their
            delivery date), + what released work orders still have to
            take (by the order's due date), + what planned orders of the
            items above need (by their start date)
  supply  = stock in stores and under inspection now, + what's still due
            on open purchase orders (by their expected date), + what open
            work orders still have to make (by their due date)

Running through the dates, whenever the projected stock would fall below
the item's reorder level (its safety stock, 0 if none) a planned order is
raised for exactly the shortfall (lot for lot), needed on that date and
to be started or ordered `lead_time_days` before it. Items with an active
default BOM are made (a planned work order, exploded into its components'
demand at its start date); the rest are bought (from the supplier last
ordered from). Planned orders whose start date has passed are late.

Nothing is changed until someone turns a suggestion into a draft work
order or purchase order (mrp.api).
"""
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal

from django.db.models import F, Sum
from django.utils import timezone

from inventory.models import Item, StockEntry, Warehouse
from production.models import BillOfMaterials, WorkOrder
from purchase.models import PurchaseOrder, PurchaseOrderLine
from sales.models import SalesOrder, SalesOrderLine

ZERO = Decimal('0')
MAX_LEVEL = 20


@dataclass
class Movement:
    day: date
    quantity: Decimal          # always positive
    kind: str                  # 'demand' (takes stock) or 'supply' (adds it)
    source: str                # e.g. "SO-2627-0004", "PO-2627-0002", "WO-2627-0001", "planned for GEAR"


@dataclass
class Plan:
    item: Item
    action: str = ''           # 'make' or 'buy'
    on_hand: Decimal = ZERO
    safety: Decimal = ZERO
    demand: Decimal = ZERO
    supply: Decimal = ZERO
    movements: list = field(default_factory=list)
    orders: list = field(default_factory=list)  # [{'quantity', 'need_by', 'order_by', 'late', 'for'}]
    bom: object = None


def _levels(items, boms):
    """{item id: lowest BOM level it appears at} (0 = not used in any BOM)."""
    children = defaultdict(set)
    for bom in boms.values():
        for c in bom.components.all():
            children[bom.item_id].add(c.item_id)
    level = {pk: 0 for pk in items}

    def walk(pk, depth):
        if depth > MAX_LEVEL:
            return
        for child in children.get(pk, ()):
            if level.get(child, 0) < depth + 1:
                level[child] = depth + 1
                walk(child, depth + 1)
    for pk in list(items):
        walk(pk, level[pk])
    return level


def run(company, today=None, horizon_days=None):
    """{item id: Plan} for every item with demand, supply or a planned order."""
    today = today or timezone.localdate()
    items = {i.pk: i for i in Item.objects.filter(company=company, is_active=True).exclude(kind__in=[Item.Kind.SERVICE, Item.Kind.ASSET])}
    boms = {b.item_id: b for b in BillOfMaterials.objects.filter(company=company, is_default=True, is_active=True)
            .prefetch_related('components')}
    plans = {pk: Plan(item=i, bom=boms.get(pk), action='make' if pk in boms else 'buy',
                      safety=i.reorder_level or ZERO) for pk, i in items.items()}

    # Stock now: stores and what's under inspection (it'll be usable soon); not rejected goods or job work.
    for row in (StockEntry.objects.filter(company=company, item_id__in=items,
                                          warehouse__kind__in=[Warehouse.Kind.STORE, Warehouse.Kind.QC_HOLD])
                .values('item_id').annotate(q=Sum('quantity'))):
        plans[row['item_id']].on_hand = row['q'] or ZERO

    def add(item_id, day, quantity, kind, source):
        if item_id in plans and quantity > 0:
            plans[item_id].movements.append(Movement(max(day or today, today), quantity, kind, source))

    for line in (SalesOrderLine.objects.filter(order__company=company, order__status__in=[
            SalesOrder.Status.CONFIRMED, SalesOrder.Status.PARTIALLY_DISPATCHED], quantity__gt=F('dispatched_quantity'))
            .select_related('order')):
        add(line.item_id, line.order.delivery_date, line.quantity - line.dispatched_quantity, 'demand', line.order.number)

    for line in (PurchaseOrderLine.objects.filter(order__company=company, order__status__in=[
            PurchaseOrder.Status.ISSUED, PurchaseOrder.Status.PARTIALLY_RECEIVED], quantity__gt=F('received_quantity'), item__isnull=False)
            .exclude(order__supplier_response='declined').select_related('order')):
        add(line.item_id, line.order.expected_date, line.quantity - line.received_quantity, 'supply', line.order.number)

    from production.services import progress
    for wo in (WorkOrder.objects.filter(company=company, status__in=[WorkOrder.Status.RELEASED, WorkOrder.Status.IN_PROGRESS])
               .select_related('bom', 'source_warehouse')):
        p = progress(wo)
        add(wo.item_id, wo.due_date, p['remaining'], 'supply', wo.number)
        for m in p['materials']:
            add(m['item'].pk, wo.due_date, max(m['planned'] - m['used'], ZERO), 'demand', wo.number)

    level = _levels(items, boms)
    for pk in sorted(plans, key=lambda k: (level.get(k, 0), plans[k].item.code)):
        plan = plans[pk]
        lead = timedelta(days=plan.item.lead_time_days or 0)
        balance = plan.on_hand
        for m in sorted(plan.movements, key=lambda m: (m.day, m.kind != 'supply')):
            if m.kind == 'supply':
                balance += m.quantity
                plan.supply += m.quantity
                continue
            balance -= m.quantity
            plan.demand += m.quantity
            if balance < plan.safety:
                short = plan.safety - balance
                order_by = m.day - lead
                order = {'quantity': short, 'need_by': m.day, 'order_by': order_by, 'late': order_by < today, 'for': m.source}
                plan.orders.append(order)
                balance += short
                if plan.action == 'make' and plan.bom is not None:
                    per = short / plan.bom.output_quantity
                    for c in plan.bom.components.all():
                        add(c.item_id, order_by, c.quantity * per, 'demand', f"planned {plan.item.code}")
        # Below the reorder level with nothing else to trigger an order.
        if balance < plan.safety:
            short = plan.safety - balance
            plan.orders.append({'quantity': short, 'need_by': today + lead, 'order_by': today, 'late': False, 'for': 'reorder level'})
            if plan.action == 'make' and plan.bom is not None:
                per = short / plan.bom.output_quantity
                for c in plan.bom.components.all():
                    add(c.item_id, today, c.quantity * per, 'demand', f"planned {plan.item.code}")
    if horizon_days:
        limit = today + timedelta(days=horizon_days)
        for plan in plans.values():
            plan.orders = [o for o in plan.orders if o['need_by'] <= limit]
    return {pk: p for pk, p in plans.items() if p.movements or p.orders}


def last_supplier(company, item):
    line = (PurchaseOrderLine.objects.filter(order__company=company, item=item)
            .exclude(order__status=PurchaseOrder.Status.DRAFT).select_related('order__supplier').order_by('-order__order_date', '-id').first())
    return line.order.supplier if line else None
