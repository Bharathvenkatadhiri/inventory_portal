"""/api/v1 endpoints for conversations (Messages in the app header) and
notifications (the bell). Who can see a conversation: messaging.services."""
from datetime import datetime
from typing import List, Optional

from django.db.models import F, OuterRef, Q, Subquery
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404
from django.utils import timezone
from ninja import File, Form, Router, Schema
from ninja.errors import HttpError
from ninja.files import UploadedFile

from organizations.app_api import membership_for

from . import services
from .models import Message, Notification, ThreadRead

router = Router(tags=['messages'])
THREAD_LIMIT = 200
MESSAGE_LIMIT = 500
NOTIFICATION_LIMIT = 50


def _run(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except services.MessagingError as exc:
        raise HttpError(400, str(exc))


class CounterpartyOut(Schema):
    id: int
    name: str


class AboutOut(Schema):
    kind: str          # 'rfq' or 'order'
    id: int
    number: str
    link: str          # where it is in the app, for this side


class ThreadOut(Schema):
    id: int
    subject: str
    side: str          # 'buyer' or 'supplier': which side we're on
    counterparty: CounterpartyOut
    about: AboutOut
    last_message_at: Optional[datetime]
    preview: str
    unread: int
    closed: bool


class MessageOut(Schema):
    id: int
    mine: bool         # written by our organization
    sender_name: str
    company_name: str
    body: str
    attachment_name: str
    attachment_url: str
    created_at: datetime


class ThreadDetailOut(ThreadOut):
    messages: List[MessageOut]


class ThreadStartIn(Schema):
    rfq_id: Optional[int] = None
    supplier_id: Optional[int] = None  # the buyer starting an RFQ's conversation with one supplier
    purchase_order_id: Optional[int] = None


def _about(thread, side):
    if thread.rfq_id:
        link = f"/purchase/rfqs/{thread.rfq_id}" if side == services.BUYER else '/sales/rfqs-received'
        return {'kind': 'rfq', 'id': thread.rfq_id, 'number': thread.rfq.number, 'link': link}
    order = thread.purchase_order
    link = f"/purchase/orders/{order.pk}" if side == services.BUYER else '/sales/orders-received'
    return {'kind': 'order', 'id': order.pk, 'number': order.number, 'link': link}


def _thread_out(thread, membership, unread):
    side = services.side(membership, thread)
    other = thread.supplier if side == services.BUYER else thread.buyer
    last = thread.messages.order_by('-created_at', '-id').first()
    preview = (last.body[:140] or f"File: {last.attachment_name}") if last else ''
    return {'id': thread.pk, 'subject': thread.subject, 'side': side,
            'counterparty': {'id': other.pk, 'name': services.name(other)}, 'about': _about(thread, side),
            'last_message_at': thread.last_message_at, 'preview': preview, 'unread': unread,
            'closed': bool(thread.closed_at)}


def _message_out(message, membership):
    sender = message.sender
    return {'id': message.pk, 'mine': message.company_id == membership.company_id,
            'sender_name': (sender.get_full_name() or sender.email) if sender else 'Someone who has left',
            'company_name': services.name(message.company), 'body': message.body,
            'attachment_name': message.attachment_name if message.attachment else '',
            'attachment_url': (f"/api/v1/messages/threads/{message.thread_id}/messages/{message.pk}/attachment"
                               if message.attachment else ''),
            'created_at': message.created_at}


def _threads(membership):
    return services.visible_threads(membership).select_related('buyer', 'supplier', 'rfq', 'purchase_order')


def _thread(membership, thread_id):
    thread = _threads(membership).filter(pk=thread_id).first()
    if thread is None or services.side(membership, thread) is None:
        raise Http404
    return thread


def _detail(thread, membership):
    messages = list(thread.messages.select_related('sender', 'company').order_by('-created_at', '-id')[:MESSAGE_LIMIT])
    messages.reverse()
    out = _thread_out(thread, membership, 0)
    out['messages'] = [_message_out(m, membership) for m in messages]
    return out


@router.get('/messages/threads', response=List[ThreadOut])
def list_threads(request):
    """Every conversation this person can see, newest first."""
    membership = membership_for(request)
    threads = list(_threads(membership).exclude(last_message_at__isnull=True)[:THREAD_LIMIT])
    unread = services.unread_counts(membership, threads)
    return [_thread_out(t, membership, unread[t.pk]) for t in threads]


@router.post('/messages/threads', response=ThreadDetailOut)
def start_thread(request, payload: ThreadStartIn):
    """The conversation about an RFQ (with one supplier) or a purchase order,
    started if there isn't one yet. Nothing is sent until a message is."""
    from accounts.models import Company
    from purchase.models import PurchaseOrder
    from purchase.services import orders_received
    from quotations.models import Rfq

    membership = membership_for(request)
    company = membership.company
    if payload.purchase_order_id:
        order = (PurchaseOrder.objects.filter(pk=payload.purchase_order_id, company=company).first()
                 or orders_received(company).filter(pk=payload.purchase_order_id).first())
        if order is None:
            raise Http404
        thread = _run(services.thread_for_order, membership, order)
    elif payload.rfq_id:
        rfq = Rfq.objects.filter(pk=payload.rfq_id).filter(
            Q(company=company) | Q(suppliers__supplier=company) | Q(published_at__isnull=False)).distinct().first()
        if rfq is None:
            raise Http404
        if rfq.company_id == company.pk:
            supplier = get_object_or_404(Company, pk=payload.supplier_id or 0)
        else:
            supplier = company
        thread = _run(services.thread_for_rfq, membership, rfq, supplier)
    else:
        raise HttpError(400, "Say which RFQ or order the conversation is about.")
    services.mark_read(membership.user, thread)
    return _detail(_thread(membership, thread.pk), membership)


@router.get('/messages/threads/{thread_id}', response=ThreadDetailOut)
def get_thread(request, thread_id: int):
    """The conversation, oldest message first; opening it marks it read."""
    membership = membership_for(request)
    thread = _thread(membership, thread_id)
    services.mark_read(membership.user, thread)
    return _detail(thread, membership)


@router.post('/messages/threads/{thread_id}/messages', response=ThreadDetailOut)
def send_message(request, thread_id: int, body: str = Form(''), file: Optional[UploadedFile] = File(None)):
    membership = membership_for(request)
    thread = _thread(membership, thread_id)
    _run(services.post, membership, thread, body, file)
    return _detail(_thread(membership, thread_id), membership)


@router.get('/messages/threads/{thread_id}/messages/{message_id}/attachment')
def download_attachment(request, thread_id: int, message_id: int):
    membership = membership_for(request)
    thread = _thread(membership, thread_id)
    message = get_object_or_404(Message, pk=message_id, thread=thread)
    if not message.attachment:
        raise Http404
    return FileResponse(message.attachment.open('rb'), as_attachment=True,
                        filename=message.attachment_name or 'attachment')


# --- notifications --------------------------------------------------------------------------


class NotificationOut(Schema):
    id: int
    kind: str
    title: str
    body: str
    link: str
    created_at: datetime
    read: bool


class NotificationsOut(Schema):
    unread: int
    unread_messages: int  # conversations with something new
    items: List[NotificationOut]


class NotificationsReadIn(Schema):
    ids: List[int] = []
    all: bool = False


def _unread_conversations(membership):
    last_read = ThreadRead.objects.filter(thread=OuterRef('pk'), user=membership.user).values('read_at')[:1]
    # Sending a message marks the thread read, so one's own last message never counts.
    return (services.visible_threads(membership).exclude(last_message_at__isnull=True)
            .annotate(last_read=Subquery(last_read))
            .filter(Q(last_read__isnull=True) | Q(last_read__lt=F('last_message_at')))
            .count())


def _mine(membership):
    return Notification.objects.filter(user=membership.user, company=membership.company)


@router.get('/notifications', response=NotificationsOut)
def list_notifications(request):
    """The bell: newest first, with how many are unread (the app polls this)."""
    membership = membership_for(request)
    mine = _mine(membership)
    items = [{'id': n.pk, 'kind': n.kind, 'title': n.title, 'body': n.body, 'link': n.link, 'created_at': n.created_at,
              'read': n.read_at is not None} for n in mine[:NOTIFICATION_LIMIT]]
    return {'unread': mine.filter(read_at__isnull=True).count(), 'unread_messages': _unread_conversations(membership),
            'items': items}


@router.post('/notifications/read', response={204: None})
def mark_notifications_read(request, payload: NotificationsReadIn):
    membership = membership_for(request)
    unread = _mine(membership).filter(read_at__isnull=True)
    if not payload.all:
        unread = unread.filter(pk__in=payload.ids)
    unread.update(read_at=timezone.now())
    return 204, None
