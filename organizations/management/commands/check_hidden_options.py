"""Find organizations with open work in options that are (or would be) hidden.

Hiding is display only, but work left open behind a hidden page is easy to
forget: goods waiting for QC, documents waiting for approval, work orders
still running. Run this before a release that hides more:

    python manage.py check_hidden_options            # the configured list
    python manage.py check_hidden_options --all      # every option that can be hidden
    python manage.py check_hidden_options --fail     # exit 1 if anything is open (for CI/deploys)

It only reads. Close the work, or turn the rule off, with the organization
first, or leave that option visible.
"""
from django.core.management.base import BaseCommand, CommandError

from organizations import hidden_options


def _open_work():
    """For each option key: (what's open, a queryset of it with company_id)."""
    from approvals.models import ApprovalRequest, ApprovalRule
    from inventory.models import Item
    from maintenance.models import MaintenancePlan
    from production.models import WorkOrder
    from quality.models import InspectionLot
    from quotations.models import Rfq

    return {
        'qc': [("lots waiting for inspection",
                InspectionLot.objects.filter(status__in=[InspectionLot.Status.PENDING, InspectionLot.Status.PARTLY]))],
        'approvals': [("documents waiting for approval", ApprovalRequest.objects.filter(status=ApprovalRequest.Status.PENDING))],
        'settings.approval_rules': [("active approval rules", ApprovalRule.objects.filter(is_active=True))],
        'production.work_orders': [("open work orders", WorkOrder.objects.filter(
            status__in=[WorkOrder.Status.DRAFT, WorkOrder.Status.RELEASED, WorkOrder.Status.IN_PROGRESS]))],
        'production.maintenance': [("active maintenance plans", MaintenancePlan.objects.filter(is_active=True))],
        'inventory.batches': [("items tracked by batch or serial number", Item.objects.exclude(tracking='none'))],
        'purchase.rfqs': [("RFQs waiting for quotes", Rfq.objects.filter(status=Rfq.Status.SENT))],
    }


def find_open_work(keys):
    """[(key, what, company_id, count)] for the given option keys, busiest first."""
    from django.db.models import Count

    rows = []
    checks = _open_work()
    for key in keys:
        for what, queryset in checks.get(key, []):
            for row in queryset.values('company_id').annotate(n=Count('id')).order_by('-n'):
                rows.append((key, what, row['company_id'], row['n']))
    return rows


class Command(BaseCommand):
    help = "List organizations with open work in hidden options (reads only)."

    def add_arguments(self, parser):
        parser.add_argument('--all', action='store_true', help="Check every option that can be hidden, not just the configured list.")
        parser.add_argument('--fail', action='store_true', help="Exit with an error if anything is open.")

    def handle(self, *args, all=False, fail=False, **options):
        from accounts.models import Company

        keys = sorted(hidden_options.OPTIONS) if all else hidden_options.hidden()
        rows = find_open_work(keys)
        if not rows:
            self.stdout.write(self.style.SUCCESS(f"No open work in the {len(keys)} options checked."))
            return
        names = {c.pk: c.name or c.legal_name for c in Company.objects.filter(pk__in={r[2] for r in rows})}
        for key, what, company_id, n in rows:
            self.stdout.write(f"{hidden_options.OPTIONS[key]}: {names.get(company_id, company_id)} (#{company_id}) has {n} {what}")
        if fail:
            raise CommandError(f"{len(rows)} organization/option pairs have open work.")
