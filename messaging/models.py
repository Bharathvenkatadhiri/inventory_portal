"""Conversations and notifications (marketplace unification).

A Thread is a conversation between a buyer organization and a supplier
organization about one thing: an RFQ, or a purchase order (both sides see
it: the supplier's sales order is accepted from it).
Everyone in either organization who can see that thing can read and write
in it. A Notification tells one person in one organization that something
needs them (a quote came in, they were awarded, a message arrived), with a
link into the app.
"""
from django.conf import settings
from django.db import models


class Thread(models.Model):
    buyer = models.ForeignKey('accounts.Company', on_delete=models.CASCADE, related_name='+')
    supplier = models.ForeignKey('accounts.Company', on_delete=models.CASCADE, related_name='+')
    subject = models.CharField(max_length=200)
    # What it's about: exactly one of these.
    rfq = models.ForeignKey('quotations.Rfq', on_delete=models.CASCADE, null=True, blank=True, related_name='threads')
    purchase_order = models.ForeignKey('purchase.PurchaseOrder', on_delete=models.CASCADE, null=True, blank=True,
                                       related_name='threads')
    closed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    last_message_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-last_message_at', '-id']
        constraints = [
            models.UniqueConstraint(fields=['rfq', 'supplier'], condition=models.Q(rfq__isnull=False), name='thread_once_per_rfq_supplier'),
            models.UniqueConstraint(fields=['purchase_order'], condition=models.Q(purchase_order__isnull=False),
                                    name='thread_once_per_order'),
        ]

    def __str__(self):
        return self.subject


def attachment_path(instance, filename):
    """A random name, so the file's storage address can't be guessed: it's
    only ever downloaded through the API, which checks the person can see
    the conversation (the original name is kept in attachment_name)."""
    import os
    import uuid
    return f"messages/{uuid.uuid4().hex}{os.path.splitext(filename)[1].lower()[:10]}"


class Message(models.Model):
    thread = models.ForeignKey(Thread, on_delete=models.CASCADE, related_name='messages')
    company = models.ForeignKey('accounts.Company', on_delete=models.CASCADE, related_name='+')  # the side that wrote it
    sender = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name='+')
    body = models.TextField(blank=True)
    attachment = models.FileField(upload_to=attachment_path, blank=True)
    attachment_name = models.CharField(max_length=255, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['created_at', 'id']


class ThreadRead(models.Model):
    """When a person last read a thread (for unread counts)."""
    thread = models.ForeignKey(Thread, on_delete=models.CASCADE, related_name='reads')
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='+')
    read_at = models.DateTimeField()

    class Meta:
        constraints = [models.UniqueConstraint(fields=['thread', 'user'], name='thread_read_once')]


class Notification(models.Model):
    company = models.ForeignKey('accounts.Company', on_delete=models.CASCADE, related_name='notifications')
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='notifications')
    kind = models.CharField(max_length=40)          # quote_received, awarded, message, rfq_matched...
    title = models.CharField(max_length=200)
    body = models.CharField(max_length=500, blank=True)
    link = models.CharField(max_length=300, blank=True)  # an /app/ path
    created_at = models.DateTimeField(auto_now_add=True)
    read_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-created_at', '-id']
        indexes = [models.Index(fields=['user', 'company', 'read_at'], name='notification_unread')]
