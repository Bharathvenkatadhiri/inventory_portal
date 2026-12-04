"""/api/v1 marketplace reports: Purchase → RFQ report and Sales → Quote report.
The figures: quotations.reports. They need the plan's marketplace_reports
feature (Growth and Pro); other plans get `allowed: false` and the plan that has it."""
from datetime import date, timedelta
from decimal import Decimal
from typing import List, Optional

from django.utils import timezone
from ninja import Router, Schema
from ninja.errors import HttpError

from organizations import access
from organizations.app_api import membership_for
from plans import erp

from . import reports

router = Router(tags=['marketplace reports'])
BUYER_ROLES = ('po.create', 'po.approve', 'purchase_bill.approve', 'ledger.view')
SUPPLIER_ROLES = ('quotation.create', 'marketplace.quote', 'so.approve', 'ledger.view')
DEFAULT_DAYS = 90


class SupplierWonOut(Schema):
    supplier: str
    via_marketplace: bool
    lines_won: int
    value: Decimal


class BuyerReportOut(Schema):
    rfqs_sent: int
    rfqs_on_marketplace: int
    rfqs_awarded: int
    quotes_received: int
    marketplace_quotes: int
    average_quotes_per_rfq: float
    awarded_value: Decimal
    savings_vs_average: Decimal   # (average quote − awarded rate) × quantity, on lines with 2+ quotes
    new_suppliers_from_marketplace: int
    suppliers: List[SupplierWonOut]


class SupplierReportOut(Schema):
    rfqs_opened: int
    quotes_sent: int
    marketplace_quotes: int
    won: int
    lost: int
    waiting: int
    win_rate: Optional[int]
    value_won: Decimal
    lines_lost_on_price: int
    average_price_gap_percent: Optional[float]  # how far above the winning rate, on lines lost


class Period(Schema):
    start: date
    end: date


class BuyerReportPage(Schema):
    allowed: bool
    needs_plan: str
    period: Period
    report: Optional[BuyerReportOut]


class SupplierReportPage(Schema):
    allowed: bool
    needs_plan: str
    period: Period
    report: Optional[SupplierReportOut]


def _setup(request, roles, start, end):
    membership = membership_for(request)
    if not any(access.check(membership, code) for code in roles):
        raise HttpError(403, "Your role doesn't include this.")
    end = end or timezone.localdate()
    start = start or end - timedelta(days=DEFAULT_DAYS)
    if start > end:
        raise HttpError(400, "The start can't be after the end.")
    allowed = erp.includes(membership.company.erp_plan, erp.MARKETPLACE_REPORTS)
    needs = '' if allowed else erp.PLANS[erp.first_plan_with(erp.MARKETPLACE_REPORTS)]['label']
    return membership, start, end, allowed, needs


@router.get('/purchase/rfq-report', response=BuyerReportPage)
def rfq_report(request, start: Optional[date] = None, end: Optional[date] = None):
    """RFQs dated in the period (the last 90 days by default)."""
    membership, start, end, allowed, needs = _setup(request, BUYER_ROLES, start, end)
    return {'allowed': allowed, 'needs_plan': needs, 'period': {'start': start, 'end': end},
            'report': reports.buyer_report(membership.company, start, end) if allowed else None}


@router.get('/sales/quote-report', response=SupplierReportPage)
def quote_report(request, start: Optional[date] = None, end: Optional[date] = None):
    membership, start, end, allowed, needs = _setup(request, SUPPLIER_ROLES, start, end)
    return {'allowed': allowed, 'needs_plan': needs, 'period': {'start': start, 'end': end},
            'report': reports.supplier_report(membership.company, start, end) if allowed else None}
