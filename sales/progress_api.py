"""/api/v1 order progress (the supplier's sales order, as the customer sees it on
their purchase order), shipment tracking and supplier ratings. Rules: sales.progress."""
from datetime import date, datetime
from typing import List, Optional

from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404
from ninja import File, Form, Router, Schema
from ninja.errors import HttpError
from ninja.files import UploadedFile

from organizations import access
from organizations.app_api import membership_for

from . import progress
from .models import Dispatch, SalesOrder

router = Router(tags=['order progress'])
BUYER_ROLES = ('po.create', 'po.approve', 'grn.post', 'purchase_bill.create', 'purchase_bill.approve', 'payment.record', 'ledger.view')
SUPPLIER_ROLES = ('so.create', 'so.approve', 'quotation.create', 'invoice.create', 'dispatch.post', 'order.progress',
                  'payment.record', 'ledger.view')


def _run(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except progress.ProgressError as exc:
        raise HttpError(400, str(exc))


def _viewer(request, roles):
    membership = membership_for(request)
    if not any(access.check(membership, code) for code in roles):
        raise HttpError(403, "Your role doesn't include this.")
    return membership


class StageOut(Schema):
    key: str
    label: str


class UpdateOut(Schema):
    id: int
    note: str
    stage: str
    stage_label: str
    photo_url: str
    by: str  # '' for the ones MakeSetu wrote (dispatch, receipt)
    created_at: datetime


class ShipmentOut(Schema):
    id: int
    number: str
    dispatch_date: date
    vehicle_number: str
    transporter: str
    courier: str
    tracking_number: str


class RatingOut(Schema):
    stars: int
    comment: str
    rated_at: datetime


class ProgressOut(Schema):
    available: bool  # False: the supplier hasn't accepted the order on MakeSetu
    stage: str
    stage_label: str
    stages: List[StageOut]
    updates: List[UpdateOut]
    shipments: List[ShipmentOut]
    can_post: bool
    # The buyer's side only:
    rating: Optional[RatingOut] = None
    can_rate: bool = False


def _person(user):
    return (user.get_full_name() or user.email) if user else ''


def _progress(order, photo_url, can_post):
    return {
        'available': True, 'stage': order.stage, 'stage_label': order.get_stage_display(),
        'stages': [{'key': k, 'label': v} for k, v in SalesOrder.Stage.choices],
        'updates': [{'id': u.pk, 'note': u.note, 'stage': u.stage,
                     'stage_label': SalesOrder.Stage(u.stage).label if u.stage in SalesOrder.Stage.values else '',
                     'photo_url': photo_url(u) if u.photo else '', 'by': _person(u.created_by), 'created_at': u.created_at}
                    for u in order.updates.select_related('created_by')],
        'shipments': [{'id': d.pk, 'number': d.number, 'dispatch_date': d.dispatch_date, 'vehicle_number': d.vehicle_number,
                       'transporter': d.transporter, 'courier': d.courier, 'tracking_number': d.tracking_number}
                      for d in order.dispatches.order_by('dispatch_date', 'id')],
        'can_post': can_post,
    }


def _photo(update):
    if not update.photo:
        raise Http404
    return FileResponse(update.photo.open('rb'), filename=f"update-{update.pk}{update.photo.name[update.photo.name.rfind('.'):]}")


# --- the supplier ------------------------------------------------------------------------------

def _own_order(membership, order_id):
    return get_object_or_404(SalesOrder.objects.select_related('purchase_order'), pk=order_id, company=membership.company)


def _supplier_out(order, membership):
    from billing import erp as erp_billing
    can_post = (bool(access.check(membership, 'order.progress')) and erp_billing.writes_allowed(membership.company)
                and order.status not in (SalesOrder.Status.DRAFT, SalesOrder.Status.CANCELLED))
    return _progress(order, lambda u: f"/api/v1/sales-orders/{order.pk}/progress/{u.pk}/photo", can_post)


@router.get('/sales-orders/{order_id}/progress', response=ProgressOut)
def sales_order_progress(request, order_id: int):
    membership = _viewer(request, SUPPLIER_ROLES)
    return _supplier_out(_own_order(membership, order_id), membership)


@router.post('/sales-orders/{order_id}/progress', response=ProgressOut)
def post_progress(request, order_id: int, note: str = Form(''), stage: str = Form(''),
                  photo: Optional[UploadedFile] = File(None)):
    """A progress update the customer sees on their PO: a note, the stage reached, a photo."""
    membership = membership_for(request)
    order = _own_order(membership, order_id)
    _run(progress.post_update, membership, order, note, stage, photo)
    return _supplier_out(_own_order(membership, order_id), membership)


@router.get('/sales-orders/{order_id}/progress/{update_id}/photo')
def sales_order_progress_photo(request, order_id: int, update_id: int):
    membership = _viewer(request, SUPPLIER_ROLES)
    return _photo(get_object_or_404(_own_order(membership, order_id).updates, pk=update_id))


class TrackingIn(Schema):
    courier: str = ''
    tracking_number: str = ''


@router.post('/dispatches/{dispatch_id}/tracking', response=ShipmentOut)
def set_tracking(request, dispatch_id: int, payload: TrackingIn):
    """The courier and consignment number, for the customer to track."""
    membership = membership_for(request)
    d = _run(progress.set_tracking, membership, get_object_or_404(Dispatch, pk=dispatch_id, company=membership.company),
             payload.courier, payload.tracking_number)
    return {'id': d.pk, 'number': d.number, 'dispatch_date': d.dispatch_date, 'vehicle_number': d.vehicle_number,
            'transporter': d.transporter, 'courier': d.courier, 'tracking_number': d.tracking_number}


# --- the customer (on their purchase order) ------------------------------------------------------

def _their_order(membership, po_id):
    from purchase.models import PurchaseOrder
    po = get_object_or_404(PurchaseOrder, pk=po_id, company=membership.company)
    return po, getattr(po, 'sales_order', None)


def _buyer_out(po, order, membership):
    from billing import erp as erp_billing
    from purchase.models import PurchaseOrder

    rating = getattr(po, 'rating', None)
    can_rate = ((bool(access.check(membership, 'po.create')) or bool(access.check(membership, 'po.approve')))
                and erp_billing.writes_allowed(membership.company)
                and po.status in (PurchaseOrder.Status.PARTIALLY_RECEIVED, PurchaseOrder.Status.RECEIVED, PurchaseOrder.Status.CLOSED))
    extra = {'rating': {'stars': rating.stars, 'comment': rating.comment, 'rated_at': rating.created_at} if rating else None,
             'can_rate': can_rate}
    if order is None:
        return {'available': False, 'stage': '', 'stage_label': '', 'stages': [], 'updates': [], 'shipments': [],
                'can_post': False, **extra}
    return {**_progress(order, lambda u: f"/api/v1/purchase-orders/{po.pk}/progress/{u.pk}/photo", False), **extra}


@router.get('/purchase-orders/{order_id}/progress', response=ProgressOut)
def purchase_order_progress(request, order_id: int):
    """The supplier's progress on our order, their shipments, and our rating of them."""
    membership = _viewer(request, BUYER_ROLES)
    po, order = _their_order(membership, order_id)
    return _buyer_out(po, order, membership)


@router.get('/purchase-orders/{order_id}/progress/{update_id}/photo')
def purchase_order_progress_photo(request, order_id: int, update_id: int):
    membership = _viewer(request, BUYER_ROLES)
    _po, order = _their_order(membership, order_id)
    if order is None:
        raise Http404
    return _photo(get_object_or_404(order.updates, pk=update_id))


class RatingIn(Schema):
    stars: int
    comment: str = ''


@router.post('/purchase-orders/{order_id}/rating', response=ProgressOut)
def rate_supplier(request, order_id: int, payload: RatingIn):
    membership = membership_for(request)
    po, _order = _their_order(membership, order_id)
    _run(progress.rate_supplier, membership, po, payload.stars, payload.comment)
    po, order = _their_order(membership, order_id)
    return _buyer_out(po, order, membership)
