"""An RFQ on the MakeSetu marketplace: its audience includes the marketplace,
so any manufacturer whose profile matches can find it (Sales → Find work)
and quote. Quotes that come in that way are ordinary quotes on the RFQ
(RfqSupplier.via_marketplace) and sit in the same comparison as partners'.

- publish(): puts a sent RFQ on the marketplace, within the plan's monthly
  RFQs (plans.usage).
- When the award goes to a marketplace supplier, they become an active
  partner (unless a partnership with them is waiting on someone, or
  blocked): check_award before the purchase orders are raised,
  connect_winners after the checks, so the orders can be raised to them.
"""
from django.db import transaction
from django.utils import timezone

from .models import Rfq


class MarketplaceError(Exception):
    """Can't publish or award; the message says why."""


@transaction.atomic
def publish(membership, rfq):
    from plans import erp, usage

    rfq = Rfq.objects.select_for_update().get(pk=rfq.pk)
    if rfq.status != Rfq.Status.SENT:
        raise MarketplaceError("Send the RFQ first; then it can go on the marketplace as well.")
    if rfq.published_at:
        raise MarketplaceError("This RFQ is already on the marketplace.")
    allowed = usage.check(rfq.company, erp.RFQS_POSTED)
    if not allowed:
        raise MarketplaceError(allowed.reason)
    rfq.audience = Rfq.Audience.BOTH if rfq.suppliers.filter(via_marketplace=False).exists() else Rfq.Audience.MARKETPLACE
    rfq.published_at = timezone.now()
    rfq.save(update_fields=['audience', 'published_at'])
    return rfq


def check_award(rfq, winners):
    """Before awarding: the partnerships marketplace winners need can be made."""
    from organizations.models import BusinessRelationship

    for invite in winners:
        if not invite.via_marketplace:
            continue
        relationship = BusinessRelationship.objects.filter(buyer=rfq.company, supplier=invite.supplier).first()
        if relationship and relationship.status != BusinessRelationship.Status.ACTIVE:
            raise MarketplaceError(f"Your partnership with {invite.supplier.name or invite.supplier.legal_name} is "
                                   f"{relationship.get_status_display().lower()}; sort that out under Partners first.")


def connect_winners(membership, rfq, winners):
    """Marketplace winners who weren't partners become active partners (the award is the agreement)."""
    from organizations.models import BusinessRelationship

    for invite in winners:
        if invite.via_marketplace and not BusinessRelationship.objects.filter(buyer=rfq.company, supplier=invite.supplier).exists():
            BusinessRelationship.objects.create(buyer=rfq.company, supplier=invite.supplier, initiated_by=rfq.company,
                                                created_by=membership.user, status=BusinessRelationship.Status.ACTIVE,
                                                activated_at=timezone.now())
