"""Restores a backup taken by backup_database into a database you name.

    # The restore drill: the latest backup into a scratch database, then check it.
    python manage.py restore_database --latest --into postgres://user:pass@host:5432/makesetu_drill

    # A real restore over the live database (after stopping the app):
    python manage.py restore_database --key db-backups/makesetu-20261201-023000.dump \\
        --into "$DATABASE_URL" --overwrite-live

Restoring over the database this app is configured with needs --overwrite-live;
anything else is refused, so a drill can't wipe production by mistake. After
restoring it prints row counts of key tables, to compare with the live ones.
"""
import os
import subprocess
import tempfile

import environ
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from .backup_database import pg_env, s3

# Tables whose row counts are printed after a restore, to compare with the live database.
CHECK_TABLES = ['accounts_company', 'organizations_membership', 'inventory_item', 'purchase_purchaseorder',
                'sales_salesinvoice', 'finance_payment', 'jobs_job', 'audit_auditevent']


def _same_database(a, b):
    key = lambda d: ((d.get('HOST') or 'localhost').lower(), str(d.get('PORT') or 5432), d.get('NAME'))  # noqa: E731
    return key(a) == key(b)


class Command(BaseCommand):
    help = "Restore a backup_database backup into a database (a scratch one for a drill, or the live one)."

    def add_arguments(self, parser):
        which = parser.add_mutually_exclusive_group(required=True)
        which.add_argument('--latest', action='store_true', help="The newest backup in BACKUP_BUCKET.")
        which.add_argument('--key', help="An S3 key under BACKUP_PREFIX.")
        which.add_argument('--file', help="A local .dump file.")
        parser.add_argument('--into', required=True, help="postgres:// URL of the database to restore into.")
        parser.add_argument('--overwrite-live', action='store_true',
                            help="Allow restoring over the database this app uses. Stop the app first.")

    def handle(self, *args, latest=False, key=None, file=None, into='', overwrite_live=False, **options):
        target = environ.Env.db_url_config(into)
        if not target.get('ENGINE', '').endswith('postgresql'):
            raise CommandError("--into must be a postgres:// URL.")
        if _same_database(target, settings.DATABASES['default']) and not overwrite_live:
            raise CommandError("That's the database this app is using. Restore into a scratch database for a drill, "
                               "or pass --overwrite-live (with the app stopped) to replace it.")
        with tempfile.TemporaryDirectory() as tmp:
            path = file or self.download(latest, key, tmp)
            if not os.path.exists(path):
                raise CommandError(f"No such file: {path}")
            result = subprocess.run(['pg_restore', '--clean', '--if-exists', '--no-owner', '--no-privileges',
                                     '--dbname', target['NAME'], path], env=pg_env(target), capture_output=True, text=True)
            if result.returncode != 0:
                # pg_restore exits 1 for warnings too (e.g. extensions it can't drop); show them and carry on to the counts.
                self.stderr.write(f"pg_restore reported: {result.stderr.strip()[-1500:]}")
        self.stdout.write(self.style.SUCCESS(f"Restored into {target['NAME']} on {target.get('HOST') or 'localhost'}."))
        for table, count in self.counts(target):
            self.stdout.write(f"  {table:<32} {count}")

    def download(self, latest, key, tmp):
        bucket = settings.BACKUP_BUCKET
        if not bucket:
            raise CommandError("BACKUP_BUCKET isn't set; pass --file instead.")
        client = s3()
        if latest:
            backups = [o for page in client.get_paginator('list_objects_v2').paginate(Bucket=bucket, Prefix=settings.BACKUP_PREFIX)
                       for o in page.get('Contents', []) if o['Key'].endswith('.dump')]
            if not backups:
                raise CommandError(f"No backups in s3://{bucket}/{settings.BACKUP_PREFIX}")
            key = max(backups, key=lambda o: o['LastModified'])['Key']
        path = os.path.join(tmp, 'restore.dump')
        self.stdout.write(f"Downloading s3://{bucket}/{key}")
        client.download_file(bucket, key, path)
        return path

    def counts(self, target):
        out = []
        for table in CHECK_TABLES:
            result = subprocess.run(['psql', '--no-psqlrc', '--tuples-only', '--no-align', '--command',
                                     f'SELECT count(*) FROM "{table}"'], env=pg_env(target), capture_output=True, text=True)
            out.append((table, result.stdout.strip() if result.returncode == 0 else 'missing'))
        return out
