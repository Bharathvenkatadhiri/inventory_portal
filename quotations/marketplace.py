"""Publishing an RFQ to the MakeSetu marketplace, so suppliers who aren't
partners yet can quote.

- publish(): the RFQ becomes a marketplace requirement from the
  organization's marketplace buyer profile, each line a requirement part
  (quantities rounded up to whole numbers; the marketplace counts parts).
- sync(): marketplace quotes come back into the RFQ as quotes from their
  suppliers' companies, so they sit in the same comparison as partners'.
  Each line gets the quote's price for its part (QuotePartPrice), or the
  quote's one unit price when it has none per part; tooling is noted in
  the remarks. A supplier who also quoted directly as a partner keeps that
  quote. A marketplace quote withdrawn since shows as declined. It runs
  whenever the RFQ is opened, one at a time per RFQ.
- When the award goes to a marketplace supplier, they become an active
  partner (unless a partnership with them is waiting on someone, or
  blocked), their marketplace quote is awarded there too, and the
  marketplace order is linked to the purchase order (award_marketplace).
  Only one marketplace supplier can win an RFQ (the marketplace awards a
  requirement to one quote); they can win some of its lines, and the
  marketplace order is for just those parts.
"""
import math
from datetime import datetime, time, timedelta

from django.db import transaction
from django.utils import timezone

from .models import Rfq, RfqQuoteLine, RfqSupplier


class MarketplaceError(Exception):
    """Can't publish or award; the message says why."""


def buyer_profile(company):
    from accounts.models import ConsumerProfile
    return ConsumerProfile.objects.filter(company=company, is_deleted=False).select_related('user').first()


@transaction.atomic
def publish(membership, rfq):
    from marketplace.models import Requirement, RequirementPart

    rfq = Rfq.objects.select_for_update().get(pk=rfq.pk)
    if rfq.status != Rfq.Status.SENT:
        raise MarketplaceError("Send the RFQ first; then it can go on the marketplace as well.")
    if rfq.marketplace_requirement_id:
        raise MarketplaceError("This RFQ is already on the marketplace.")
    from plans import erp, usage
    allowed = usage.check(rfq.company, erp.RFQS_POSTED)
    if not allowed:
        raise MarketplaceError(allowed.reason)
    profile = buyer_profile(rfq.company)
    if profile is None:
        raise MarketplaceError("Your organization has no marketplace buyer profile yet. Set one up on the marketplace first.")
    today = timezone.localdate()
    # A respond-by date that has passed would close the requirement before anyone saw it.
    closes = rfq.respond_by if rfq.respond_by and rfq.respond_by >= today else today + timedelta(days=7)
    requirement = Requirement.objects.create(
        user=profile.user, title=rfq.title[:200], rfq_desc=(rfq.notes or rfq.title)[:400], quote_currency='INR',
        request_reason='other', parts=rfq.lines.count(),
        end_date=timezone.make_aware(datetime.combine(closes, time(23, 59))),
    )
    for line in rfq.lines.select_related('item'):
        part = RequirementPart.objects.create(
            requirement=requirement, part_name=line.item.name[:100],
            Part_desc=' · '.join(p for p in (line.item.code, f"HSN {line.item.hsn_code}" if line.item.hsn_code else '',
                                             line.description, f"{line.quantity.normalize():f} {line.unit}") if p)[:200],
            technology='', Material='', quantity=max(1, math.ceil(line.quantity)),
        )
        line.marketplace_part = part
        line.save(update_fields=['marketplace_part'])
    rfq.marketplace_requirement = requirement
    rfq.published_at = timezone.now()
    rfq.audience = Rfq.Audience.BOTH
    rfq.save(update_fields=['marketplace_requirement', 'published_at', 'audience'])
    return requirement


def _live_quotes(requirement):
    return (requirement.quote.filter(is_draft=False, is_deleted=False).exclude(status='Rejected')
            .exclude(approval_status__in=['pending', 'rejected']).select_related('supplier__company'))


def _rates(quote, lines):
    """{RFQ line: unit price} from the quote: its price for each part, else its one price."""
    per_part = {p.part_id: p.unit_price for p in quote.part_prices.all()}
    return {l: per_part.get(l.marketplace_part_id, quote.quote_price) for l in lines
            if per_part.get(l.marketplace_part_id, quote.quote_price) is not None}


def sync(rfq):
    """Brings marketplace quotes into the RFQ. Returns how many quotes came
    from suppliers without a company on MakeSetu (they can't be compared)."""
    if not rfq.marketplace_requirement_id or rfq.status != Rfq.Status.SENT:
        return 0
    skipped = 0
    with transaction.atomic():
        rfq = Rfq.objects.select_for_update(of=('self',)).select_related('marketplace_requirement').get(pk=rfq.pk)  # one sync at a time
        if rfq.status != Rfq.Status.SENT:
            return 0
        lines = list(rfq.lines.select_related('item').exclude(marketplace_part=None))
        live = set()
        for quote in _live_quotes(rfq.marketplace_requirement).prefetch_related('part_prices'):
            supplier = quote.supplier.company
            if supplier is None or supplier.pk == rfq.company_id:
                skipped += supplier is None
                continue
            invite, _created = RfqSupplier.objects.get_or_create(rfq=rfq, supplier=supplier)
            if invite.status not in (RfqSupplier.Status.INVITED, RfqSupplier.Status.QUOTED):
                continue
            if invite.status == RfqSupplier.Status.QUOTED and invite.marketplace_quote_id is None:
                continue  # they quoted directly, as a partner: that quote stands
            live.add(invite.pk)
            stamp = quote.updated_at
            if invite.marketplace_quote_id == quote.pk and invite.quoted_at and stamp and invite.quoted_at >= stamp:
                continue  # already in, and unchanged
            invite.quote_lines.all().delete()
            RfqQuoteLine.objects.bulk_create([RfqQuoteLine(invite=invite, line=l, rate=rate, gst_rate=l.item.gst_rate)
                                              for l, rate in _rates(quote, lines).items()])
            days = quote.lead_time_value or None
            if days and quote.lead_time_unit == 'weeks':
                days *= 7
            invite.marketplace_quote, invite.via_marketplace = quote, True
            invite.their_reference = f"Marketplace quote #{quote.pk}"
            invite.valid_until, invite.delivery_days = quote.valid_until, days
            invite.remarks = (f"Via the marketplace. Tooling ₹{quote.tooling_cost} extra." if quote.tooling_cost else "Via the marketplace.")
            invite.status, invite.entered_by_supplier, invite.quoted_at = RfqSupplier.Status.QUOTED, True, timezone.now()
            invite.save()
        # Withdrawn, deleted or turned down on the marketplace since it came in.
        for invite in (rfq.suppliers.filter(status=RfqSupplier.Status.QUOTED, marketplace_quote__isnull=False)
                       .exclude(pk__in=live)):
            invite.quote_lines.all().delete()
            invite.status, invite.remarks = RfqSupplier.Status.DECLINED, "The quote was withdrawn on the marketplace."
            invite.save(update_fields=['status', 'remarks'])
    return skipped


def check_award(rfq, winners, chosen):
    """Before awarding (`chosen`: {RFQ line id: invite}): at most one
    marketplace winner; their quote still stands there; and the partnership
    it needs can be made."""
    from organizations.models import BusinessRelationship

    market = [i for i in winners if i.marketplace_quote_id]
    if len(market) > 1:
        raise MarketplaceError("The marketplace awards a requirement to one quote: give its lines to one marketplace supplier.")
    for invite in market:
        if not _live_quotes(rfq.marketplace_requirement).filter(pk=invite.marketplace_quote_id).exists():
            raise MarketplaceError(f"{invite.supplier.name or invite.supplier.legal_name}'s marketplace quote has been "
                                   "withdrawn. Open the RFQ again to see the quotes as they are now.")
        relationship = BusinessRelationship.objects.filter(buyer=rfq.company, supplier=invite.supplier).first()
        if relationship and relationship.status != BusinessRelationship.Status.ACTIVE:
            raise MarketplaceError(f"Your partnership with {invite.supplier.name or invite.supplier.legal_name} is "
                                   f"{relationship.get_status_display().lower()}; sort that out under Partners first.")


def connect_winners(membership, rfq, winners):
    """Marketplace winners who weren't partners become active partners (the award is the agreement)."""
    from organizations.models import BusinessRelationship

    for invite in winners:
        if invite.marketplace_quote_id and not BusinessRelationship.objects.filter(buyer=rfq.company, supplier=invite.supplier).exists():
            BusinessRelationship.objects.create(buyer=rfq.company, supplier=invite.supplier, initiated_by=rfq.company,
                                                created_by=membership.user, status=BusinessRelationship.Status.ACTIVE,
                                                activated_at=timezone.now())


def award_marketplace(rfq, winners):
    """After the POs are raised: the marketplace side of the award, for the
    parts of the lines the marketplace supplier won. When no marketplace
    supplier won, the requirement is closed instead."""
    from marketplace import services as market

    if not rfq.marketplace_requirement_id:
        return
    won = [i for i in winners if i.marketplace_quote_id]
    if not won:
        close(rfq)
        return
    for invite in won:
        parts = [l.marketplace_part for l in rfq.lines.filter(awarded_to=invite).exclude(marketplace_part=None)
                 .select_related('marketplace_part')]
        order, _rejected = market.award_quote(rfq.marketplace_requirement, invite.marketplace_quote, parts)
        if order is not None and invite.purchase_order_id:
            order.erp_purchase_order_id = invite.purchase_order_id
            order.save(update_fields=['erp_purchase_order'])


def close(rfq):
    """The RFQ was awarded to partners only, or cancelled: the marketplace
    quotes still open are turned down and the requirement stops taking more."""
    from marketplace.models import Quote

    if not rfq.marketplace_requirement_id:
        return
    now = timezone.now()
    Quote.objects.filter(requirement_id=rfq.marketplace_requirement_id, status__isnull=True).update(status='Rejected', decided_at=now)
    requirement = rfq.marketplace_requirement
    # Past its end date, it leaves suppliers' inboxes (marketplace.services.open_requirements_for).
    requirement.end_date = min(requirement.end_date or now, now)
    fields = ['end_date', 'updated_at']
    if rfq.status == Rfq.Status.CANCELLED:
        requirement.status = 'Rejected'
        fields.append('status')
    requirement.save(update_fields=fields)
