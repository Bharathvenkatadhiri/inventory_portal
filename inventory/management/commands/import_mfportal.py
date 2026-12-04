"""Imports part masters (as items), vendors (as supplier partners) and, on
Growth and Pro, purchase orders with their costs (as jobs) from an
mfportal database into one organization.

    python manage.py import_mfportal /path/to/db.sqlite3 --gstin 33AABCS1234K1Z7 --user admin@example.com
    python manage.py import_mfportal postgresql://user:pass@host/mfportal --gstin ... --user ... --dry-run
    python manage.py import_mfportal db.sqlite3 --gstin ... --user ... --customer-gstin 36AAHCT9753L1Z4

See inventory.mfportal for what's mapped to what."""
from django.core.management.base import BaseCommand, CommandError

from django.contrib.auth import get_user_model

from accounts.models import Company
from organizations.models import BusinessRelationship, Membership

from inventory import mfportal


class Command(BaseCommand):
    help = "Import mfportal part masters and vendors into an organization."

    def add_arguments(self, parser):
        parser.add_argument('source', help="An mfportal SQLite file, or a postgresql:// URL.")
        parser.add_argument('--gstin', required=True, help="The organization to import into.")
        parser.add_argument('--user', required=True, help="Email of a member of it, recorded as having made the changes.")
        parser.add_argument('--dry-run', action='store_true', help="Show what would happen; change nothing.")
        parser.add_argument('--customer-gstin', default='',
                            help="The customer the mfportal orders are from (one of the organization's customers); "
                                 "mfportal doesn't record it.")

    def handle(self, source, gstin, user, dry_run=False, customer_gstin='', **options):
        company = Company.objects.filter(gstin=gstin.strip().upper()).first()
        if company is None:
            raise CommandError(f"No organization with GSTIN {gstin}.")
        person = get_user_model().objects.filter(email__iexact=user.strip()).first()
        if person is None or not Membership.objects.filter(company=company, user=person, is_active=True).exists():
            raise CommandError(f"{user} isn't an active member of {company.name or company.legal_name}.")
        customer = None
        if customer_gstin.strip():
            customer = Company.objects.filter(gstin=customer_gstin.strip().upper()).first()
            if customer is None or not BusinessRelationship.objects.filter(supplier=company, buyer=customer).exists():
                raise CommandError(f"{customer_gstin} isn't one of {company.name or company.legal_name}'s customers.")
        try:
            report = mfportal.run(company, person, source, dry_run=dry_run, customer=customer)
        except ValueError as exc:
            raise CommandError(str(exc))
        title = "Would import (dry run, nothing saved)" if dry_run else "Imported"
        self.stdout.write(self.style.SUCCESS(f"{title} into {company.name or company.legal_name}:"))
        self.stdout.write(f"  Items: {len(report['items_created'])} created, {len(report['items_skipped'])} skipped")
        for line in report['items_skipped']:
            self.stdout.write(f"    - {line}")
        self.stdout.write(f"  Suppliers: {len(report['vendors_connected'])} added, {len(report['vendors_skipped'])} skipped")
        for line in report['vendors_connected']:
            self.stdout.write(f"    + {line}")
        for line in report['vendors_skipped']:
            self.stdout.write(f"    - {line}")
        if 'jobs_created' in report:
            self.stdout.write(f"  Jobs: {len(report['jobs_created'])} created with {report['costs_created']} costs, "
                              f"{len(report['jobs_skipped'])} skipped")
            for line in report['jobs_skipped'] + report['costs_skipped']:
                self.stdout.write(f"    - {line}")
        if report['not_imported']:
            counts = ', '.join(f"{n} {table}" for table, n in report['not_imported'].items())
            why = "" if 'jobs_created' in report else " (job costing is on Growth and Pro)"
            self.stdout.write(f"  Not imported{why}: {counts}")
