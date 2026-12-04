"""Multi-level approvals for purchase orders, sales orders, purchase bills
and payments made (Pro plan: MULTI_LEVEL_APPROVALS).

Without a matching rule a document follows the single-level flow it
always has (Growth): someone who can approve it confirms it, or it waits
for one such person. With a matching rule:

- submitting always sends it for approval (start), whoever submits it;
- each level approves in turn (approve). A level is anyone with a role,
  or one named person, and they must also hold the document's approve
  permission (the API checks it). Nobody approves their own document, and
  nobody approves two levels of the same document;
- any level can send it back (reject); it goes back to draft, and
  submitting it again starts a new request from the first level.

The document services call these and only change the document's status
when approve() says the last level has approved.
"""
from django.db import transaction
from django.utils import timezone

from plans import erp

from .models import ApprovalLevel, ApprovalRequest, ApprovalRule, ApprovalStep, DocumentType

APPROVE_PERMISSION = {
    DocumentType.PURCHASE_ORDER: 'po.approve', DocumentType.SALES_ORDER: 'so.approve',
    DocumentType.PURCHASE_BILL: 'purchase_bill.approve', DocumentType.PAYMENT: 'payment.approve',
}
MAX_LEVELS = 5


class ApprovalError(Exception):
    """Not this person's turn, or a rule that doesn't hold together."""


def available(company):
    return erp.includes(company.erp_plan, erp.MULTI_LEVEL_APPROVALS)


def rule_for(company, document_type, amount):
    if not available(company):
        return None
    return (ApprovalRule.objects.filter(company=company, document_type=document_type, is_active=True, min_amount__lte=amount)
            .order_by('-min_amount', '-id').first())


def _label(level):
    if level.user_id:
        return (level.user.get_full_name() or level.user.email)[:150]
    return level.role.name[:150]


def pending_request(company, document_type, object_id):
    return (ApprovalRequest.objects.filter(company=company, document_type=document_type, object_id=object_id,
                                           status=ApprovalRequest.Status.PENDING).first())


def start(membership, document_type, document, amount, number):
    """Called on submit. Returns True when a rule applies (the document must
    wait for approval), having opened a request; False for the usual flow."""
    company = membership.company
    rule = rule_for(company, document_type, amount)
    for old in ApprovalRequest.objects.filter(company=company, document_type=document_type, object_id=document.pk,
                                              status=ApprovalRequest.Status.PENDING):
        old.status, old.closed_at = ApprovalRequest.Status.WITHDRAWN, timezone.now()
        old.save(update_fields=['status', 'closed_at'])
    if rule is None:
        return False
    levels = list(rule.levels.select_related('role', 'user'))
    if not levels:
        return False
    request = ApprovalRequest.objects.create(company=company, document_type=document_type, object_id=document.pk,
                                             document_number=number or f"#{document.pk}", amount=amount, rule=rule,
                                             rule_name=rule.name, submitted_by=membership.user)
    ApprovalStep.objects.bulk_create([ApprovalStep(request=request, position=l.position, role=l.role, user=l.user,
                                                   approver_label=_label(l)) for l in levels])
    return True


def _may_decide(membership, request, step):
    if not step.role_id and not step.user_id:
        raise ApprovalError(f"Level {step.position}'s approver ({step.approver_label}) has been removed. "
                            "Send it back, fix the rule under Settings, Approvals, and submit it again.")
    user = membership.user
    if request.submitted_by_id == user.pk:
        raise ApprovalError("You submitted this, so someone else has to approve it.")
    if request.steps.filter(decided_by=user, decision=ApprovalStep.Decision.APPROVED).exists():
        raise ApprovalError("You've already approved one level of this; the next level needs someone else.")
    if step.user_id and step.user_id != user.pk:
        raise ApprovalError(f"It's waiting for {step.approver_label}.")
    if step.role_id and membership.role_id != step.role_id:
        raise ApprovalError(f"It's waiting for someone in the {step.approver_label} role.")


@transaction.atomic
def approve(membership, document_type, document, note=''):
    """True when the document is now fully approved (or had no multi-level
    request); False when it moves on to the next level."""
    request = pending_request(membership.company, document_type, document.pk)
    if request is None:
        return True
    request = ApprovalRequest.objects.select_for_update().get(pk=request.pk)
    step = request.current_step
    _may_decide(membership, request, step)
    step.decision, step.decided_by, step.decided_at = ApprovalStep.Decision.APPROVED, membership.user, timezone.now()
    step.note = (note or '').strip()[:300]
    step.save()
    if request.current_step is not None:
        return False
    request.status, request.closed_at = ApprovalRequest.Status.APPROVED, timezone.now()
    request.save(update_fields=['status', 'closed_at'])
    return True


@transaction.atomic
def reject(membership, document_type, document, reason):
    request = pending_request(membership.company, document_type, document.pk)
    if request is None:
        return
    request = ApprovalRequest.objects.select_for_update().get(pk=request.pk)
    step = request.current_step
    if step.role_id or step.user_id:
        _may_decide(membership, request, step)
    step.decision, step.decided_by, step.decided_at = ApprovalStep.Decision.REJECTED, membership.user, timezone.now()
    step.note = (reason or '').strip()[:300]
    step.save()
    request.status, request.closed_at = ApprovalRequest.Status.REJECTED, timezone.now()
    request.save(update_fields=['status', 'closed_at'])


def withdraw(company, document_type, document):
    """The document was cancelled or deleted while waiting."""
    ApprovalRequest.objects.filter(company=company, document_type=document_type, object_id=document.pk,
                                   status=ApprovalRequest.Status.PENDING).update(status=ApprovalRequest.Status.WITHDRAWN,
                                                                                  closed_at=timezone.now())


def is_my_turn(membership, request):
    step = request.current_step
    if step is None or request.submitted_by_id == membership.user_id or not (step.role_id or step.user_id):
        return False
    if request.steps.filter(decided_by=membership.user, decision=ApprovalStep.Decision.APPROVED).exists():
        return False
    return (step.user_id == membership.user_id) if step.user_id else (step.role_id == membership.role_id)


# --- Rules ---------------------------------------------------------------------------------------

@transaction.atomic
def save_rule(membership, rule, data):
    from decimal import Decimal, InvalidOperation

    from organizations.models import Membership, Role

    company = membership.company
    if not available(company):
        raise ApprovalError("Multi-level approvals are on the Pro plan.")
    if data.get('document_type') not in DocumentType.values:
        raise ApprovalError("Choose which documents the rule is for.")
    name = (data.get('name') or '').strip()[:80]
    if not name:
        raise ApprovalError("Give the rule a name, e.g. 'POs over 1 lakh'.")
    try:
        amount = Decimal(str(data.get('min_amount') or 0))
    except InvalidOperation:
        raise ApprovalError("Enter the amount as a number.")
    if amount < 0:
        raise ApprovalError("The amount can't be negative.")
    rows = data.get('levels') or []
    if not rows:
        raise ApprovalError("Add at least one approver.")
    if len(rows) > MAX_LEVELS:
        raise ApprovalError(f"A rule can have up to {MAX_LEVELS} levels.")
    permission = APPROVE_PERMISSION[data['document_type']]
    levels, seen = [], set()
    for position, row in enumerate(rows, start=1):
        role_id, user_id = row.get('role_id'), row.get('user_id')
        if bool(role_id) == bool(user_id):
            raise ApprovalError(f"Level {position}: choose a role or a person.")
        if role_id:
            role = Role.objects.filter(company=company, pk=role_id).first()
            if role is None:
                raise ApprovalError(f"Level {position}: choose one of your roles.")
            if not role.permissions.filter(code=permission).exists():
                raise ApprovalError(f"Level {position}: the {role.name} role can't approve these ({permission}).")
            key = ('role', role.pk)
            levels.append(ApprovalLevel(position=position, role=role))
        else:
            member = Membership.objects.filter(company=company, user_id=user_id, is_active=True).select_related('role', 'user').first()
            if member is None:
                raise ApprovalError(f"Level {position}: choose someone in your organization.")
            if not member.role.permissions.filter(code=permission).exists():
                raise ApprovalError(f"Level {position}: {member.user.get_full_name() or member.user.email}'s role can't approve these.")
            key = ('user', member.user_id)
            levels.append(ApprovalLevel(position=position, user=member.user))
        if key in seen:
            raise ApprovalError("The same approver is in the chain twice.")
        seen.add(key)
    rule.company, rule.document_type, rule.name, rule.min_amount = company, data['document_type'], name, amount
    if 'is_active' in data and data['is_active'] is not None:
        rule.is_active = bool(data['is_active'])
    if rule.pk is None:
        rule.created_by = membership.user
    rule.save()
    rule.levels.all().delete()
    for level in levels:
        level.rule = rule
    ApprovalLevel.objects.bulk_create(levels)
    return rule
