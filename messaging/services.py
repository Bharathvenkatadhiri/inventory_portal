"""Conversations between a buyer and a supplier, and notifications.

Who can see a conversation follows the document it's about: on the buyer's
side, anyone who can see purchase documents (purchase.api.VIEW_PERMISSIONS);
on the supplier's side, anyone who can see sales documents
(sales.api.VIEW_PERMISSIONS). They can all read and write in it.

- An RFQ's conversation (one per supplier) can start once the RFQ is sent,
  with a supplier asked to quote; while it's on the marketplace, any
  organization that sells can also start one with the buyer.
- A purchase order's conversation can start once it's issued.
"""
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from organizations import access
from organizations.models import Membership

from .models import Message, Notification, Thread, ThreadRead

BUYER, SUPPLIER = 'buyer', 'supplier'
BUYER_ROLES = ('po.create', 'po.approve', 'grn.post', 'purchase_bill.create', 'purchase_bill.approve',
               'payment.record', 'ledger.view')
SUPPLIER_ROLES = ('so.create', 'so.approve', 'quotation.create', 'invoice.create', 'dispatch.post',
                  'payment.record', 'ledger.view')
# Who a new message is announced to (the bell): the people who buy or sell, not
# everyone who may read the conversation (accounts staff can open it, but
# aren't told about every message).
BUYER_NOTIFY = ('po.create', 'po.approve')
SUPPLIER_NOTIFY = ('so.create', 'so.approve', 'quotation.create')
MAX_BODY = 5000
ATTACHMENT_MAX_BYTES = 10 * 1024 * 1024


class MessagingError(Exception):
    """Not allowed; the message says why."""


def _sees(membership, codes):
    return any(access.check(membership, code) for code in codes)


def side(membership, thread):
    """'buyer' or 'supplier' if this person can see the thread, else None."""
    if thread.buyer_id == membership.company_id and _sees(membership, BUYER_ROLES):
        return BUYER
    if thread.supplier_id == membership.company_id and _sees(membership, SUPPLIER_ROLES):
        return SUPPLIER
    return None


def visible_threads(membership):
    """The threads this person can see, in this organization."""
    company = membership.company
    q = Q(pk__in=[])
    if _sees(membership, BUYER_ROLES):
        q |= Q(buyer=company)
    if _sees(membership, SUPPLIER_ROLES):
        q |= Q(supplier=company)
    return Thread.objects.filter(q)


def name(company):
    return company.name or company.legal_name


# --- starting a conversation ----------------------------------------------------------------


@transaction.atomic
def thread_for_rfq(membership, rfq, supplier):
    """The conversation between the RFQ's buyer and `supplier`, started if need be."""
    from quotations.models import Rfq

    buyer = rfq.company
    if membership.company_id == buyer.pk:
        if not _sees(membership, BUYER_ROLES):
            raise MessagingError("Your role doesn't include purchase documents.")
    elif membership.company_id == supplier.pk:
        if not _sees(membership, SUPPLIER_ROLES):
            raise MessagingError("Your role doesn't include sales documents.")
    else:
        raise MessagingError("This conversation isn't yours.")
    if supplier.pk == buyer.pk:
        raise MessagingError("Choose a supplier.")
    existing = Thread.objects.filter(rfq=rfq, supplier=supplier).first()
    if existing:
        return existing
    from quotations import marketplace as market
    if market.blocked(buyer, supplier):
        raise MessagingError("You can't message this company.")
    asked = rfq.suppliers.filter(supplier=supplier).exists()
    # On the marketplace, a supplier who wasn't asked may ask the buyer about it; the buyer can't
    # start conversations with organizations it didn't ask (that would be unsolicited messages).
    by_supplier = membership.company_id == supplier.pk
    open_on_marketplace = (by_supplier and bool(rfq.published_at) and rfq.status == Rfq.Status.SENT
                           and supplier.selling_enabled)
    if rfq.status == Rfq.Status.DRAFT or not (asked or open_on_marketplace):
        raise MessagingError("You can message about an RFQ once it's sent, with a supplier who's been asked "
                             "(or anyone, while it's on the marketplace).")
    return Thread.objects.create(buyer=buyer, supplier=supplier, rfq=rfq, subject=f"{rfq.number}: {rfq.title}"[:200])


@transaction.atomic
def thread_for_order(membership, order):
    from purchase.models import PurchaseOrder

    if membership.company_id == order.company_id:
        if not _sees(membership, BUYER_ROLES):
            raise MessagingError("Your role doesn't include purchase documents.")
    elif membership.company_id == order.supplier_id:
        if not _sees(membership, SUPPLIER_ROLES):
            raise MessagingError("Your role doesn't include sales documents.")
    else:
        raise MessagingError("This conversation isn't yours.")
    existing = Thread.objects.filter(purchase_order=order).first()
    if existing:
        return existing
    if order.status in (PurchaseOrder.Status.DRAFT, PurchaseOrder.Status.PENDING_APPROVAL):
        raise MessagingError("You can message the supplier about an order once it's issued.")
    return Thread.objects.create(buyer_id=order.company_id, supplier_id=order.supplier_id, purchase_order=order,
                                 subject=f"Purchase order {order.number}"[:200])


# --- messages -------------------------------------------------------------------------------


def _check_attachment(upload):
    from core.validators import DOCUMENT_EXTENSIONS, IMAGE_EXTENSIONS, validate_upload

    try:
        validate_upload(upload, DOCUMENT_EXTENSIONS | IMAGE_EXTENSIONS, max_bytes=ATTACHMENT_MAX_BYTES)
    except ValidationError as exc:
        raise MessagingError(' '.join(exc.messages))


@transaction.atomic
def post(membership, thread, body, attachment=None):
    from billing import erp as erp_billing

    thread = Thread.objects.select_for_update().select_related('buyer', 'supplier').get(pk=thread.pk)
    mine = side(membership, thread)
    if mine is None:
        raise MessagingError("This conversation isn't yours.")
    if not erp_billing.writes_allowed(membership.company):
        raise MessagingError("Your subscription has lapsed, so changes are off. Renew it under Settings, Billing.")
    if thread.closed_at:
        raise MessagingError("This conversation is closed.")
    body = (body or '').strip()
    if not body and attachment is None:
        raise MessagingError("Write a message or attach a file.")
    if len(body) > MAX_BODY:
        raise MessagingError(f"Keep a message under {MAX_BODY} characters.")
    if attachment is not None:
        _check_attachment(attachment)
    message = Message(thread=thread, company=membership.company, sender=membership.user, body=body)
    if attachment is not None:
        message.attachment_name = attachment.name[-255:]
        message.attachment.save(attachment.name, attachment, save=False)
    message.save()
    thread.last_message_at = message.created_at
    thread.save(update_fields=['last_message_at'])
    mark_read(membership.user, thread)
    other = thread.supplier if mine == BUYER else thread.buyer
    notify(other, SUPPLIER_NOTIFY if mine == BUYER else BUYER_NOTIFY, 'message',
           f"Message from {name(membership.company)}", body[:200] or f"Sent a file: {message.attachment_name}",
           f"/messages/{thread.pk}", merge=True)
    return message


def mark_read(user, thread):
    ThreadRead.objects.update_or_create(thread=thread, user=user, defaults={'read_at': timezone.now()})
    Notification.objects.filter(user=user, kind='message', link=f"/messages/{thread.pk}", read_at__isnull=True) \
        .update(read_at=timezone.now())


def unread_counts(membership, threads):
    """{thread id: messages from the other side since this person last read it}."""
    threads = list(threads)
    reads = dict(ThreadRead.objects.filter(user=membership.user, thread__in=threads).values_list('thread_id', 'read_at'))
    counts = {}
    for thread in threads:
        since = reads.get(thread.pk)
        if thread.last_message_at is None or (since and since >= thread.last_message_at):
            counts[thread.pk] = 0
            continue
        mine = Message.objects.filter(thread=thread).exclude(company=membership.company)
        counts[thread.pk] = (mine.filter(created_at__gt=since) if since else mine).count()
    return counts


# --- notifications --------------------------------------------------------------------------


def people(company, codes):
    """Active members of `company` who may do any of `codes` there."""
    memberships = (Membership.objects.filter(company=company, is_active=True, user__is_active=True,
                                             role__permissions__code__in=codes)
                   .select_related('company', 'role', 'user').distinct())
    return [m.user for m in memberships if _sees(m, codes)]


def notify(company, codes, kind, title, body='', link='', merge=False):
    """Tells everyone in `company` who may do any of `codes`. With `merge`, an
    unread notification with the same kind and link is refreshed instead of
    adding another (a busy conversation is one line in the bell)."""
    now = timezone.now()
    for user in people(company, codes):
        if merge:
            updated = Notification.objects.filter(user=user, company=company, kind=kind, link=link, read_at__isnull=True) \
                .update(title=title[:200], body=body[:500], created_at=now)
            if updated:
                continue
        Notification.objects.create(company=company, user=user, kind=kind, title=title[:200], body=body[:500], link=link[:300])
