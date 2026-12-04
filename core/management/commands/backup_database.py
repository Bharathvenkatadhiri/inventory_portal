"""Dumps the database to S3: pg_dump in custom format, uploaded to
BACKUP_BUCKET/BACKUP_PREFIX, then removes backups older than BACKUP_KEEP_DAYS.
Scheduled nightly by Celery beat (CELERY_BEAT_SCHEDULE), or from cron:

    30 2 * * *  cd /app && python manage.py backup_database

Restore with restore_database. pg_dump must match the server's major version
(the Docker image installs postgresql-client-16)."""
import os
import subprocess
import tempfile
from datetime import timedelta

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import connection
from django.utils import timezone


def pg_env(db):
    """Connection settings for the PostgreSQL client tools, password via the environment (never argv)."""
    env = {**os.environ, 'PGHOST': db.get('HOST') or 'localhost', 'PGPORT': str(db.get('PORT') or 5432),
           'PGUSER': db.get('USER') or '', 'PGDATABASE': db.get('NAME') or ''}
    if db.get('PASSWORD'):
        env['PGPASSWORD'] = db['PASSWORD']
    sslmode = (db.get('OPTIONS') or {}).get('sslmode')
    if sslmode:
        env['PGSSLMODE'] = sslmode
    return env


def s3():
    import boto3
    return boto3.client('s3', region_name=getattr(settings, 'AWS_S3_REGION_NAME', None) or None,
                        endpoint_url=getattr(settings, 'AWS_S3_ENDPOINT_URL', None) or None)


def backup_key(now=None):
    now = now or timezone.now()
    return f"{settings.BACKUP_PREFIX}{settings.DATABASES['default']['NAME']}-{now:%Y%m%d-%H%M%S}.dump"


class Command(BaseCommand):
    help = "Back up the database to S3 (BACKUP_BUCKET), and prune old backups."

    def add_arguments(self, parser):
        parser.add_argument('--keep-days', type=int, default=None, help="Override BACKUP_KEEP_DAYS.")

    def handle(self, *args, keep_days=None, **options):
        bucket = settings.BACKUP_BUCKET
        if not bucket:
            self.stdout.write("BACKUP_BUCKET isn't set; no backup taken.")
            return
        if connection.vendor != 'postgresql':
            raise CommandError("Backups need PostgreSQL.")
        db = settings.DATABASES['default']
        key = backup_key()
        client = s3()
        with tempfile.NamedTemporaryFile(suffix='.dump') as dump:
            result = subprocess.run(['pg_dump', '--format=custom', '--no-owner', '--no-privileges', '--file', dump.name],
                                    env=pg_env(db), capture_output=True, text=True)
            if result.returncode != 0:
                raise CommandError(f"pg_dump failed: {result.stderr.strip()[-500:]}")
            size = os.path.getsize(dump.name)
            client.upload_file(dump.name, bucket, key, ExtraArgs={'ServerSideEncryption': 'AES256'})
        pruned = self.prune(client, bucket, settings.BACKUP_KEEP_DAYS if keep_days is None else keep_days)
        self.stdout.write(f"Backed up to s3://{bucket}/{key} ({size // 1024} KB); removed {pruned} older than the retention.")

    def prune(self, client, bucket, keep_days):
        cutoff = timezone.now() - timedelta(days=keep_days)
        backups = [o for page in client.get_paginator('list_objects_v2').paginate(Bucket=bucket, Prefix=settings.BACKUP_PREFIX)
                   for o in page.get('Contents', []) if o['Key'].endswith('.dump')]
        if not backups:
            return 0
        newest = max(backups, key=lambda o: o['LastModified'])['Key']  # never pruned, whatever its age
        old = [{'Key': o['Key']} for o in backups if o['LastModified'] < cutoff and o['Key'] != newest]
        for start in range(0, len(old), 1000):  # S3 deletes up to 1000 at a time
            client.delete_objects(Bucket=bucket, Delete={'Objects': old[start:start + 1000]})
        return len(old)
