"""Multi-level approvals (Pro): rules that send documents above an amount
through a chain of approvers, in order. Changes go through
approvals.flow."""
from django.conf import settings
from django.db import models


class DocumentType(models.TextChoices):
    PURCHASE_ORDER = 'po', 'Purchase order'
    SALES_ORDER = 'so', 'Sales order'
    PURCHASE_BILL = 'bill', 'Purchase bill'
    PAYMENT = 'payment', 'Payment made'


class ApprovalRule(models.Model):
    """Documents of `document_type` worth at least `min_amount` need each
    level's approval in turn. Where several rules apply, the one with the
    highest amount wins."""
    company = models.ForeignKey('accounts.Company', on_delete=models.CASCADE, related_name='approval_rules')
    document_type = models.CharField(max_length=8, choices=DocumentType.choices)
    name = models.CharField(max_length=80)
    min_amount = models.DecimalField(max_digits=16, decimal_places=2, default=0)
    is_active = models.BooleanField(default=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['company', 'document_type', 'min_amount']

    def __str__(self):
        return self.name


class ApprovalLevel(models.Model):
    """One approver in a rule's chain: anyone with a role, or one person."""
    rule = models.ForeignKey(ApprovalRule, on_delete=models.CASCADE, related_name='levels')
    position = models.PositiveSmallIntegerField()
    role = models.ForeignKey('organizations.Role', on_delete=models.CASCADE, null=True, blank=True, related_name='+')
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, null=True, blank=True, related_name='+')

    class Meta:
        ordering = ['rule', 'position']
        constraints = [models.UniqueConstraint(fields=['rule', 'position'], name='approval_level_position_unique')]


class ApprovalRequest(models.Model):
    """A document going through a rule's chain."""

    class Status(models.TextChoices):
        PENDING = 'pending', 'Waiting'
        APPROVED = 'approved', 'Approved'
        REJECTED = 'rejected', 'Sent back'
        WITHDRAWN = 'withdrawn', 'Withdrawn'

    company = models.ForeignKey('accounts.Company', on_delete=models.CASCADE, related_name='approval_requests')
    document_type = models.CharField(max_length=8, choices=DocumentType.choices)
    object_id = models.PositiveBigIntegerField()
    document_number = models.CharField(max_length=40)
    amount = models.DecimalField(max_digits=16, decimal_places=2)
    rule = models.ForeignKey(ApprovalRule, on_delete=models.SET_NULL, null=True, related_name='requests')
    rule_name = models.CharField(max_length=80)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PENDING)
    submitted_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)
    closed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-created_at', '-id']
        indexes = [models.Index(fields=['company', 'document_type', 'object_id'])]

    def __str__(self):
        return f"{self.get_document_type_display()} {self.document_number}"

    @property
    def current_step(self):
        return self.steps.filter(decision='').order_by('position').first() if self.status == self.Status.PENDING else None


class ApprovalStep(models.Model):
    class Decision(models.TextChoices):
        WAITING = '', 'Waiting'
        APPROVED = 'approved', 'Approved'
        REJECTED = 'rejected', 'Sent back'

    request = models.ForeignKey(ApprovalRequest, on_delete=models.CASCADE, related_name='steps')
    position = models.PositiveSmallIntegerField()
    role = models.ForeignKey('organizations.Role', on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    approver_label = models.CharField(max_length=150)  # "Purchase Manager" or a person's name, as it was
    decision = models.CharField(max_length=8, choices=Decision.choices, blank=True, default='')
    decided_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    decided_at = models.DateTimeField(null=True, blank=True)
    note = models.CharField(max_length=300, blank=True)

    class Meta:
        ordering = ['request', 'position']
