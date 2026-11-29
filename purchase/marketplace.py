"""The marketplace in the ERP: a marketplace award becomes the buyer's ERP
purchase order.

When a buyer awards a marketplace quote, both sides already agreed price
and terms there. This lets the buyer's organization raise its draft ERP
purchase order from that award: each requirement part is mapped to one of
the buyer's own items, at the quoted unit price (the marketplace quotes
one unit price across the parts), plus the quote's tooling charge on a
service item if the buyer picks one. Companies that weren't partners
become active partners (the award is their agreement); a partnership
already waiting for someone's acceptance has to be accepted first. Issued, the PO
reaches the supplier under Orders received, to accept into a sales order
like any other.

Only orders in rupees can come across: ERP documents are in INR.
"""
from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from inventory.models import Item
from organizations.models import BusinessRelationship

from .models import PurchaseOrder
from .services import PurchaseError, save_order

LIVE = ('quote_selected', 'in_production', 'payment_pending', 'paid')


def awards_for(company):
    """Marketplace orders this company's buyer accounts awarded, newest first."""
    from marketplace.models import Order

    return (Order.objects.filter(customer__company=company, status__in=LIVE + ('completed',))
            .select_related('requirement', 'quote', 'supplier__company', 'erp_purchase_order').order_by('-pk'))


def _connect(buyer, supplier, user):
    relationship = BusinessRelationship.objects.filter(buyer=buyer, supplier=supplier).first()
    if relationship is None:
        return BusinessRelationship.objects.create(buyer=buyer, supplier=supplier, initiated_by=buyer, created_by=user,
                                                   status=BusinessRelationship.Status.ACTIVE, activated_at=timezone.now())
    if relationship.status == BusinessRelationship.Status.BLOCKED:
        raise PurchaseError("This supplier is blocked on your partner list.")
    if relationship.status != BusinessRelationship.Status.ACTIVE:
        # An invitation or approval request is waiting on someone: the award isn't their answer to it.
        raise PurchaseError("Your partnership with this supplier is still waiting to be accepted. "
                            "Once it's active under Partners, raise the purchase order.")
    return relationship


@transaction.atomic
def raise_purchase_order(membership, order, data):
    from marketplace.models import Order

    company = membership.company
    order = Order.objects.select_for_update(of=('self',)).select_related('requirement', 'quote', 'supplier__company', 'customer').get(pk=order.pk)
    if order.customer.company_id != company.pk:
        raise PurchaseError("This award isn't yours.")
    if order.status not in LIVE:
        raise PurchaseError(f"This marketplace order is {order.get_status_display().lower()}.")
    if order.erp_purchase_order_id and PurchaseOrder.objects.filter(pk=order.erp_purchase_order_id).exclude(status='cancelled').exists():
        raise PurchaseError("You've already raised a purchase order for this award.")
    supplier = order.supplier.company
    if supplier is None:
        raise PurchaseError("The supplier hasn't set up their company on MakeSetu yet, so there's no one to send a PO to.")
    if (order.requirement.quote_currency or 'INR') != 'INR':
        raise PurchaseError("This award is in a foreign currency; ERP purchase orders are in rupees.")
    mapping = {row.get('part_id'): row.get('item_id') for row in data.get('lines') or []}
    lines = []
    for part in order.requirement.requirement_parts.all():
        item = Item.objects.filter(company=company, pk=mapping.get(part.pk), is_active=True).first()
        if item is None:
            raise PurchaseError(f"Choose one of your items for {part.part_name}.")
        lines.append({'item_id': item.pk, 'quantity': part.quantity, 'rate': order.quote.quote_price,
                      'description': ' · '.join(p for p in (part.part_name, part.Material, part.technology) if p)[:200]})
    tooling = order.quote.tooling_cost or 0
    if tooling and data.get('tooling_item_id'):
        item = Item.objects.filter(company=company, pk=data['tooling_item_id'], is_active=True).first()
        if item is None:
            raise PurchaseError("Choose one of your items for the tooling charge.")
        lines.append({'item_id': item.pk, 'quantity': 1, 'rate': tooling, 'description': 'Tooling (one-time)'})
    _connect(company, supplier, membership.user)
    days = order.quote.lead_time_value or 0
    days = days * 7 if order.quote.lead_time_unit == 'weeks' else days
    po = save_order(membership, PurchaseOrder(), {
        'supplier_id': supplier.pk, 'ship_to_id': data.get('ship_to_id'), 'order_date': timezone.localdate(),
        'expected_date': timezone.localdate() + timedelta(days=days) if days else None,
        'supplier_reference': f"Marketplace quote #{order.quote.pk}"[:100],
        'notes': ' '.join(p for p in (f"Awarded on the MakeSetu marketplace: {order.requirement.title}.",
                                      f"Tooling ₹{tooling} not included." if tooling and not data.get('tooling_item_id') else '') if p),
        'lines': lines,
    })
    order.erp_purchase_order = po
    order.save(update_fields=['erp_purchase_order'])
    return po
