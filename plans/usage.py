"""Marketplace use against the plan's monthly limits (plans.erp.MARKETPLACE_LIMITS).

A month is the calendar month in India time. Each limit is counted from the
records that make it up, so there's no counter to drift:

- RFQs posted: the organization's RFQs put on the marketplace this month.
- Matched RFQs in Find work: marketplace RFQs delivered to it this month.
- Quotes sent: quotes it submitted on the marketplace this month.

The counting lives here only, on the ERP's own records: Rfq.published_at,
RfqDelivery and RfqSupplier.via_marketplace.
"""
from dataclasses import dataclass

from django.utils import timezone

from . import erp


@dataclass
class Decision:
    allowed: bool
    reason: str = ''
    upgrade_to: str = ''

    def __bool__(self):
        return self.allowed


def month_start(now=None):
    now = timezone.localtime(now or timezone.now())
    return now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)


def used(company, key, now=None):
    start = month_start(now)
    if key == erp.RFQS_POSTED:
        from quotations.models import Rfq
        return Rfq.objects.filter(company=company, published_at__gte=start).count()
    if key == erp.RFQS_RECEIVED:
        from quotations.models import RfqDelivery
        return RfqDelivery.objects.filter(company=company, delivered_at__gte=start).count()
    if key == erp.QUOTES_SENT:
        from quotations.models import RfqSupplier
        return RfqSupplier.objects.filter(supplier=company, via_marketplace=True, quoted_at__gte=start).count()
    raise ValueError(f"Unknown marketplace limit {key!r}")


def usage(company, now=None):
    """[{key, label, used, limit, left}] for the Billing page."""
    plan = company.erp_plan or erp.DEFAULT_PLAN
    out = []
    for key, label in erp.LIMIT_LABELS.items():
        limit = erp.marketplace_limit(plan, key)
        count = used(company, key, now)
        out.append({'key': key, 'label': label, 'used': count, 'limit': limit,
                    'left': None if limit is None else max(limit - count, 0)})
    return out


def check(company, key, now=None):
    """Whether one more of `key` fits in this month's limit."""
    plan = company.erp_plan or erp.DEFAULT_PLAN
    limit = erp.marketplace_limit(plan, key)
    if limit is None:
        return Decision(True)
    count = used(company, key, now)
    if count < limit:
        return Decision(True)
    upgrade = erp.first_plan_above(plan, key, count)
    hint = f" {erp.PLANS[upgrade]['label']} includes more." if upgrade else ''
    return Decision(False, f"Your {erp.PLANS[plan]['label']} plan includes {limit} {erp.LIMIT_LABELS[key].lower()} "
                           f"a month, and this month's are used.{hint}", upgrade or '')
