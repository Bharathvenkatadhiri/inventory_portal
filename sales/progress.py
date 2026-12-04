"""Order progress, shipment tracking and supplier ratings (marketplace phase 3c).

- The supplier posts progress on a sales order (a note, a photo, the stage it
  reached); the customer sees it on their purchase order. Dispatching all of
  it moves the stage to Dispatched, and the customer receiving all of it to
  Delivered, on their own.
- A dispatch can carry a courier and tracking number, added when it's posted
  or later.
- Once goods have come in, the customer rates the supplier on the order;
  the average shows in Discover and on the supplier's marketplace profile.
"""
import os
import uuid

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Avg, Count

from organizations import access

from .models import Dispatch, OrderUpdate, SalesOrder

Stage = SalesOrder.Stage
STAGE_ORDER = [s for s, _label in Stage.choices]
PHOTO_MAX_BYTES = 5 * 1024 * 1024
BUYER_PEOPLE = ('po.create', 'po.approve')
SUPPLIER_PEOPLE = ('so.create', 'so.approve', 'quotation.create')


class ProgressError(Exception):
    """Not allowed; the message says why."""


def _check(membership, code):
    decision = access.check(membership, code)
    if not decision:
        raise ProgressError(decision.reason)


def _writes(membership):
    from billing import erp as erp_billing
    if not erp_billing.writes_allowed(membership.company):
        raise ProgressError("Your subscription has lapsed, so changes are off. Renew it under Settings, Billing.")


def _name(company):
    return company.name or company.legal_name


def photo_name(filename):
    return f"{uuid.uuid4().hex}{os.path.splitext(filename)[1].lower()[:10]}"


def _tell_customer(order, title, body=''):
    """The customer's buyers hear about it on their PO (when the order came from one)."""
    from messaging.services import notify
    if order.purchase_order_id:
        notify(order.customer, BUYER_PEOPLE, 'order_progress', title, body,
               f"/purchase/orders/{order.purchase_order_id}", merge=True)


@transaction.atomic
def post_update(membership, order, note='', stage='', photo=None):
    order = SalesOrder.objects.select_for_update(of=('self',)).select_related('customer', 'purchase_order').get(pk=order.pk)
    if order.company_id != membership.company_id:
        raise ProgressError("This isn't your order.")
    _check(membership, 'order.progress')
    _writes(membership)
    if order.status in (SalesOrder.Status.DRAFT, SalesOrder.Status.CANCELLED):
        raise ProgressError(f"This order is {order.get_status_display().lower()}.")
    note = (note or '').strip()
    if stage and stage not in STAGE_ORDER:
        raise ProgressError("Choose a stage from the list.")
    if not (note or stage or photo):
        raise ProgressError("Write an update, choose a stage or add a photo.")
    if len(note) > 2000:
        raise ProgressError("Keep an update under 2,000 characters.")
    update = OrderUpdate(order=order, note=note, stage=stage or '', created_by=membership.user)
    if photo is not None:
        from core.validators import IMAGE_EXTENSIONS, validate_upload
        try:
            validate_upload(photo, IMAGE_EXTENSIONS, max_bytes=PHOTO_MAX_BYTES, verify_image=True)
        except ValidationError as exc:
            raise ProgressError(' '.join(exc.messages))
        update.photo.save(photo_name(photo.name), photo, save=False)
    update.save()
    if stage and stage != order.stage:
        order.stage = stage
        order.save(update_fields=['stage', 'updated_at'])
    supplier = _name(membership.company)
    po = order.purchase_order
    what = Stage(stage).label if stage else ("New photo" if photo is not None and not note else "Update")
    if po:
        _tell_customer(order, f"{supplier} on {po.number}: {what}", note[:200])
    return update


def advance(order, stage, note):
    """Moves the order on by itself (dispatch, receipt, production, QC), never back.
    Returns whether it moved."""
    if STAGE_ORDER.index(stage) <= STAGE_ORDER.index(order.stage):
        return False
    order.stage = stage
    order.save(update_fields=['stage', 'updated_at'])
    OrderUpdate.objects.create(order=order, note=note, stage=stage)
    return True


def sales_order_of(work_order):
    """The sales order a work order is for: through its job, when the job came from one."""
    job = work_order.job if work_order is not None and work_order.job_id else None
    if job is None or not job.sales_order_id:
        return None
    return SalesOrder.objects.select_for_update(of=('self',)).select_related('company', 'customer').get(pk=job.sales_order_id)


def from_production(work_order, stage, note):
    """Production and QC move the order on; the customer hears about it on their PO."""
    order = sales_order_of(work_order)
    if order is None or order.status in (SalesOrder.Status.DRAFT, SalesOrder.Status.CANCELLED):
        return
    if advance(order, stage, note) and order.purchase_order_id:
        _tell_customer(order, f"{_name(order.company)}: {Stage(stage).label}", note)


@transaction.atomic
def set_tracking(membership, dispatch, courier, tracking_number):
    dispatch = Dispatch.objects.select_for_update().select_related('order__customer').get(pk=dispatch.pk)
    if dispatch.company_id != membership.company_id:
        raise ProgressError("This isn't your dispatch.")
    if not (access.check(membership, 'dispatch.post') or access.check(membership, 'order.progress')):
        raise ProgressError("Your role doesn't include dispatches.")
    _writes(membership)
    dispatch.courier, dispatch.tracking_number = (courier or '').strip()[:60], (tracking_number or '').strip()[:60]
    dispatch.save(update_fields=['courier', 'tracking_number'])
    order = dispatch.order
    if dispatch.tracking_number and order.purchase_order_id:
        _tell_customer(order, f"{_name(dispatch.company)} shipped {dispatch.number}",
                       f"{dispatch.courier} {dispatch.tracking_number}".strip())
    return dispatch


# --- ratings -------------------------------------------------------------------------------------

@transaction.atomic
def rate_supplier(membership, purchase_order, stars, comment=''):
    """The buyer rates the supplier on an order once goods have come in (and can change it)."""
    from messaging.services import notify
    from purchase.models import PurchaseOrder, SupplierRating

    po = PurchaseOrder.objects.select_for_update().select_related('supplier').get(pk=purchase_order.pk)
    if po.company_id != membership.company_id:
        raise ProgressError("This isn't your order.")
    if not (access.check(membership, 'po.create') or access.check(membership, 'po.approve')):
        raise ProgressError("Your role doesn't include purchase orders.")
    _writes(membership)
    if po.status not in (PurchaseOrder.Status.PARTIALLY_RECEIVED, PurchaseOrder.Status.RECEIVED, PurchaseOrder.Status.CLOSED):
        raise ProgressError("Rate the supplier once goods have come in.")
    try:
        stars = int(stars)
    except (TypeError, ValueError):
        stars = 0
    if not 1 <= stars <= 5:
        raise ProgressError("Choose 1 to 5 stars.")
    comment = (comment or '').strip()[:500]
    rating, created = SupplierRating.objects.update_or_create(
        order=po, defaults={'supplier': po.supplier, 'stars': stars, 'comment': comment, 'rated_by': membership.user})
    if created:
        notify(po.supplier, SUPPLIER_PEOPLE, 'rated', f"{_name(po.company)} rated you {stars} of 5 on {po.number}",
               comment[:200], '/settings/marketplace')
    return rating


def rating_of(company):
    """(average stars rounded to one decimal, or None; number of ratings)."""
    from purchase.models import SupplierRating
    row = SupplierRating.objects.filter(supplier=company).aggregate(avg=Avg('stars'), n=Count('pk'))
    return (round(row['avg'], 1) if row['avg'] is not None else None, row['n'])


def ratings_of(company_ids):
    """{company id: (average, count)} for several suppliers at once (Discover)."""
    from purchase.models import SupplierRating
    rows = (SupplierRating.objects.filter(supplier_id__in=company_ids).values('supplier_id')
            .annotate(avg=Avg('stars'), n=Count('pk')))
    return {r['supplier_id']: (round(r['avg'], 1), r['n']) for r in rows}
