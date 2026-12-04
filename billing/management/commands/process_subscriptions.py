"""Trial reminders, renewals, retries, the end of grace periods, scheduled
plan changes (including moves to Free) and abandoned checkouts
(billing.erp.run_due). Scheduled hourly by Celery beat (CELERY_BEAT_SCHEDULE),
or from cron:

    5 * * * *  cd /app && python manage.py process_subscriptions
"""
from django.core.management.base import BaseCommand

from billing import erp


class Command(BaseCommand):
    help = "Send trial reminders and process subscription renewals, retries, expiries and stale checkouts."

    def handle(self, *args, **options):
        counts = erp.run_due()
        self.stdout.write(", ".join(f"{key.replace('_', ' ')}: {value}" for key, value in counts.items()))
