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
import os
import uuid

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from accounts.models import ManufacturingTech, MaterialCapability

from .models import Rfq, RfqDelivery, RfqNdaAcceptance, RfqSupplier

TECHNOLOGIES = dict(ManufacturingTech.TECH_CHOICES)
MATERIALS = dict(MaterialCapability.MATERIAL_CHOICES)
DRAWING_MAX_BYTES = 20 * 1024 * 1024


class MarketplaceError(Exception):
    """Can't publish or award; the message says why."""


@transaction.atomic
def publish(membership, rfq):
    from plans import erp, usage

    from organizations import access

    decision = access.check(membership, 'marketplace.rfq')
    if not decision:
        raise MarketplaceError(decision.reason)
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
    recommend(rfq)
    return rfq


RECOMMEND_SCORE = 50
RECOMMEND_LIMIT = 200


def matching_on(company):
    """Match scores, match details and recommendations are on the company's plan."""
    from plans import erp
    return erp.includes(company.erp_plan, erp.MARKETPLACE_MATCHING)


def recommend(rfq):
    """Tells manufacturers whose profile fits the RFQ well (and whose plan includes
    matching) that it's on the marketplace. The RFQ needs processes or materials named."""
    from messaging.services import notify
    from organizations.models import MarketplaceProfile

    lines = list(rfq.lines.all())
    wanted_tech = {l.technology for l in lines if l.technology}
    wanted_mat = {l.material for l in lines if l.material}
    if not (wanted_tech or wanted_mat):
        return 0
    profiles = (MarketplaceProfile.objects.filter(company__selling_enabled=True, listed=True)
                .filter(Q(capabilities__technology_type__in=wanted_tech) | Q(materials__material_type__in=wanted_mat))
                .exclude(company=rfq.company).exclude(company__rfqs_received__rfq=rfq)  # already asked
                .select_related('company').distinct()[:RECOMMEND_LIMIT])
    buyer = rfq.company.name or rfq.company.legal_name
    told = 0
    for profile in profiles:
        if not matching_on(profile.company):
            continue
        score = match_score(rfq, *profile_keys(profile.company))
        if score >= RECOMMEND_SCORE:
            notify(profile.company, ('marketplace.quote',), 'rfq_matched', f"A {score}% match: {rfq.title}",
                   f"{buyer} put {rfq.number} on the marketplace.", '/sales/find-work')
            told += 1
    return told


def line_match(line, capabilities, materials):
    """(process matched, material matched): None where the line names none."""
    return (line.technology in capabilities if line.technology else None,
            line.material in materials if line.material else None)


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


# --- drawings, NDA, who may see an RFQ ----------------------------------------------------------

def drawing_name(filename):
    """A random storage name: drawings are only ever downloaded through the API."""
    return f"{uuid.uuid4().hex}{os.path.splitext(filename)[1].lower()[:10]}"


def nda_accepted(rfq, company):
    return RfqNdaAcceptance.objects.filter(rfq=rfq, company=company).exists()


def discoverable(company):
    """A company buyers can find and ask through the marketplace."""
    profile = getattr(company, 'marketplace_profile', None)
    return bool(profile and profile.listed and company.selling_enabled and company.memberships.filter(is_active=True).exists())


def blocked(a, b):
    """Either company has blocked the other (as buyer or supplier)."""
    from organizations.models import BusinessRelationship
    return BusinessRelationship.objects.filter(
        Q(buyer=a, supplier=b) | Q(buyer=b, supplier=a), status=BusinessRelationship.Status.BLOCKED).exists()


def open_rfqs(company):
    """Marketplace RFQs another company can still quote on (not from buyers it's blocked with)."""
    from organizations.models import BusinessRelationship

    today = timezone.localdate()
    blocked_with = (BusinessRelationship.objects.filter(status=BusinessRelationship.Status.BLOCKED)
                    .filter(Q(buyer=company) | Q(supplier=company)))
    others = {r.supplier_id if r.buyer_id == company.pk else r.buyer_id for r in blocked_with}
    return (Rfq.objects.filter(published_at__isnull=False, status=Rfq.Status.SENT)
            .filter(Q(respond_by__isnull=True) | Q(respond_by__gte=today)).exclude(company=company)
            .exclude(company_id__in=others))


def sees(rfq, company):
    """Whether `company`, a supplier, may see this RFQ's lines: it was asked, or it
    opened it from Find work while it's on the marketplace."""
    if rfq.status == Rfq.Status.DRAFT:
        return False
    if RfqSupplier.objects.filter(rfq=rfq, supplier=company).exists():
        return True
    return bool(rfq.published_at) and RfqDelivery.objects.filter(rfq=rfq, company=company).exists()


def may_see_drawings(rfq, company):
    return sees(rfq, company) and (not rfq.nda_required or nda_accepted(rfq, company))


def match_score(rfq, capabilities, materials):
    """0-100: how many of the processes and materials the RFQ's lines name the
    company has. 0 when the RFQ names none."""
    asked = hits = 0
    for line in rfq.lines.all():
        if line.technology:
            asked += 1
            hits += line.technology in capabilities
        if line.material:
            asked += 1
            hits += line.material in materials
    return round(100 * hits / asked) if asked else 0


def profile_keys(company):
    profile = getattr(company, 'marketplace_profile', None)
    if profile is None:
        return set(), set()
    return (set(profile.capabilities.values_list('technology_type', flat=True)),
            set(profile.materials.values_list('material_type', flat=True)))


def _quoter(membership, write=True):
    from billing import erp as erp_billing
    from organizations import access

    decision = access.check(membership, 'marketplace.quote')
    if not decision:
        raise MarketplaceError(decision.reason)
    if write and not erp_billing.writes_allowed(membership.company):
        raise MarketplaceError("Your subscription has lapsed, so changes are off. Renew it under Settings, Billing.")


@transaction.atomic
def open_rfq(membership, rfq):
    """Find work: the supplier opens a marketplace RFQ to see its lines. The first
    time counts against the plan's matched RFQs for the month."""
    from plans import erp, usage

    _quoter(membership, write=False)
    company = membership.company
    rfq = open_rfqs(company).filter(pk=rfq.pk).first()
    if rfq is None:
        raise MarketplaceError("This RFQ isn't open on the marketplace any more.")
    delivery = RfqDelivery.objects.filter(rfq=rfq, company=company).first()
    if delivery is None:
        allowed = usage.check(company, erp.RFQS_RECEIVED)
        if not allowed:
            raise MarketplaceError(allowed.reason)
        capabilities, materials = profile_keys(company)
        delivery = RfqDelivery.objects.create(rfq=rfq, company=company, match_score=match_score(rfq, capabilities, materials))
    return delivery


@transaction.atomic
def accept_nda(membership, rfq):
    company = membership.company
    if not rfq.nda_required:
        raise MarketplaceError("This RFQ has no NDA.")
    if not sees(rfq, company):
        raise MarketplaceError("Open the RFQ first.")
    acceptance, _ = RfqNdaAcceptance.objects.get_or_create(rfq=rfq, company=company, defaults={'accepted_by': membership.user})
    return acceptance


@transaction.atomic
def join(membership, rfq):
    """Find work → Quote: the supplier joins the RFQ through the marketplace, so it
    can quote like a partner (RFQs received). Returns the invite."""
    _quoter(membership)
    company = membership.company
    rfq = open_rfqs(company).select_for_update().filter(pk=rfq.pk).first()
    if rfq is None:
        raise MarketplaceError("This RFQ isn't open on the marketplace any more.")
    if not RfqDelivery.objects.filter(rfq=rfq, company=company).exists():
        raise MarketplaceError("Open the RFQ first.")
    if rfq.nda_required and not nda_accepted(rfq, company):
        raise MarketplaceError("Accept the buyer's NDA first.")
    invite = RfqSupplier.objects.filter(rfq=rfq, supplier=company).first()
    return invite or RfqSupplier.objects.create(rfq=rfq, supplier=company, via_marketplace=True)


@transaction.atomic
def decline(membership, rfq, reason=''):
    """Find work: not for us (it stays out of the list's top)."""
    _quoter(membership, write=False)
    delivery = RfqDelivery.objects.filter(rfq=rfq, company=membership.company).first()
    if delivery is None:
        raise MarketplaceError("Open the RFQ first.")
    delivery.declined_at, delivery.decline_reason = timezone.now(), (reason or '').strip()[:300]
    delivery.save(update_fields=['declined_at', 'decline_reason'])
    return delivery
