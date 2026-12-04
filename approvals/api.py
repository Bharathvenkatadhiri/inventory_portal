"""/api/v1 endpoints for multi-level approvals: the rules (org.manage), each
document's approval chain, and "waiting for me"."""
from datetime import datetime
from decimal import Decimal
from typing import List, Optional

from django.shortcuts import get_object_or_404
from ninja import Router, Schema
from ninja.errors import HttpError

from organizations import access
from organizations.app_api import membership_for

from . import flow
from .models import ApprovalRequest, ApprovalRule, DocumentType

router = Router(tags=['approvals'])


def _run(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except flow.ApprovalError as exc:
        raise HttpError(400, str(exc))


class ApprovalLevelIn(Schema):
    role_id: Optional[int] = None
    user_id: Optional[int] = None


class ApprovalRuleIn(Schema):
    document_type: str
    name: str
    min_amount: Decimal = Decimal('0')
    is_active: Optional[bool] = None
    levels: List[ApprovalLevelIn]


class ApprovalLevelOut(Schema):
    position: int
    role_id: Optional[int]
    user_id: Optional[int]
    label: str


class ApprovalRuleOut(Schema):
    id: int
    document_type: str
    document_type_label: str
    name: str
    min_amount: Decimal
    is_active: bool
    levels: List[ApprovalLevelOut]


def _rule_out(r):
    return {'id': r.pk, 'document_type': r.document_type, 'document_type_label': r.get_document_type_display(), 'name': r.name,
            'min_amount': r.min_amount, 'is_active': r.is_active,
            'levels': [{'position': l.position, 'role_id': l.role_id, 'user_id': l.user_id, 'label': flow._label(l)}
                       for l in r.levels.select_related('role', 'user')]}


class ApprovalRulesOut(Schema):
    available: bool
    rules: List[ApprovalRuleOut]


@router.get('/approval-rules', response=ApprovalRulesOut)
def list_rules(request):
    company = membership_for(request, 'org.manage').company
    return {'available': flow.available(company),
            'rules': [_rule_out(r) for r in ApprovalRule.objects.filter(company=company)]}


@router.post('/approval-rules', response=ApprovalRuleOut)
def create_rule(request, payload: ApprovalRuleIn):
    membership = membership_for(request, 'org.manage', write=True)
    return _rule_out(_run(flow.save_rule, membership, ApprovalRule(), payload.dict()))


@router.put('/approval-rules/{rule_id}', response=ApprovalRuleOut)
def update_rule(request, rule_id: int, payload: ApprovalRuleIn):
    membership = membership_for(request, 'org.manage', write=True)
    rule = get_object_or_404(ApprovalRule, pk=rule_id, company=membership.company)
    return _rule_out(_run(flow.save_rule, membership, rule, payload.dict()))


@router.delete('/approval-rules/{rule_id}', response={204: None})
def delete_rule(request, rule_id: int):
    membership = membership_for(request, 'org.manage', write=True)
    get_object_or_404(ApprovalRule, pk=rule_id, company=membership.company).delete()
    return 204, None


class ApprovalStepOut(Schema):
    position: int
    approver_label: str
    decision: str
    decision_label: str
    decided_by: str
    decided_at: Optional[datetime]
    note: str


class ApprovalRequestOut(Schema):
    id: int
    document_type: str
    document_type_label: str
    object_id: int
    document_number: str
    amount: Decimal
    rule_name: str
    status: str
    status_label: str
    submitted_by: str
    created_at: datetime
    steps: List[ApprovalStepOut]
    my_turn: bool


def _name(user):
    return (user.get_full_name() or user.email) if user else ''


def _request_out(r, membership):
    return {
        'id': r.pk, 'document_type': r.document_type, 'document_type_label': r.get_document_type_display(), 'object_id': r.object_id,
        'document_number': r.document_number, 'amount': r.amount, 'rule_name': r.rule_name, 'status': r.status,
        'status_label': r.get_status_display(), 'submitted_by': _name(r.submitted_by), 'created_at': r.created_at,
        'steps': [{'position': s.position, 'approver_label': s.approver_label, 'decision': s.decision,
                   'decision_label': s.get_decision_display(), 'decided_by': _name(s.decided_by), 'decided_at': s.decided_at,
                   'note': s.note} for s in r.steps.select_related('decided_by')],
        'my_turn': flow.is_my_turn(membership, r),
    }


@router.get('/approvals/document', response=Optional[ApprovalRequestOut])
def document_approval(request, document_type: str, object_id: int):
    """The latest approval chain for one document, if it has one."""
    membership = membership_for(request)
    if document_type not in DocumentType.values:
        raise HttpError(400, "Unknown document type.")
    if not access.check(membership, flow.APPROVE_PERMISSION[document_type]) and not any(
            access.check(membership, c) for c in ('po.create', 'so.create', 'purchase_bill.create', 'payment.record')):
        raise HttpError(403, "Your role doesn't include this.")
    r = (ApprovalRequest.objects.filter(company=membership.company, document_type=document_type, object_id=object_id)
         .select_related('submitted_by').first())
    return _request_out(r, membership) if r else None


@router.get('/approvals/inbox', response=List[ApprovalRequestOut])
def inbox(request):
    """Documents waiting for this person's approval."""
    membership = membership_for(request)
    waiting = ApprovalRequest.objects.filter(company=membership.company, status=ApprovalRequest.Status.PENDING).select_related('submitted_by')
    return [_request_out(r, membership) for r in waiting if flow.is_my_turn(membership, r)
            and access.check(membership, flow.APPROVE_PERMISSION[r.document_type])]
