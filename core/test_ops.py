"""Operations: scheduled jobs, background PDFs, health checks, pre-launch
checks, backups and restores, and the Sentry scrubber."""
import io
from datetime import timedelta
from types import SimpleNamespace
from unittest import mock

from django.core.cache import cache
from django.core.management import CommandError, call_command
from django.test import SimpleTestCase, TestCase, override_settings
from django.utils import timezone

from core import tasks
from core.checks import launch_checks
from core.monitoring import _scrub

GOOD = dict(DEBUG=False, EINVOICE_PROVIDER='none', EMAIL_BACKEND='core.email_backends.SESEmailBackend',
            BILLING_WEBHOOK_SECRET='x' * 48, BILLING_GATEWAY='razorpay', CELERY_BROKER_URL='redis://r:6379/0',
            SENTRY_DSN='https://k@o.ingest.sentry.io/1', BACKUP_BUCKET='backups', AUDIT_TRUSTED_PROXY_HOPS=1,
            GST_PROVIDER='setu')


class ScheduledJobTests(TestCase):
    def tearDown(self):
        cache.clear()

    def test_only_scheduled_commands_run(self):
        with self.assertRaises(ValueError):
            tasks.run_scheduled('flush')

    def test_runs_the_command_and_skips_while_the_last_run_is_going(self):
        with mock.patch.object(tasks, 'call_command') as run:
            tasks.run_scheduled('process_subscriptions')
            run.assert_called_once()
            self.assertEqual(run.call_args.args[0], 'process_subscriptions')
            cache.add('scheduled:send_rfq_digests', 'running', 60)
            self.assertIsNone(tasks.run_scheduled('send_rfq_digests'))
            self.assertEqual(run.call_count, 1)
        self.assertTrue(cache.add('scheduled:process_subscriptions', 'x', 1))  # released after the run

    def test_the_schedule_names_real_commands(self):
        from django.conf import settings
        from django.core.management import get_commands
        for entry in settings.CELERY_BEAT_SCHEDULE.values():
            self.assertEqual(entry['task'], 'core.tasks.run_scheduled')
            self.assertIn(entry['args'][0], tasks.SCHEDULED_COMMANDS)
            self.assertIn(entry['args'][0], get_commands())


class OrderDocumentQueueTests(SimpleTestCase):
    def test_renders_inline_when_the_broker_is_down(self):
        with mock.patch.object(tasks.render_order_document, 'delay', side_effect=ConnectionError), \
                mock.patch.object(tasks.render_order_document, 'run') as run:
            tasks.queue_order_document(7)
        run.assert_called_once_with(7)


class HealthTests(TestCase):
    def test_liveness_answers_any_host_over_http(self):
        response = self.client.get('/healthz', HTTP_HOST='10.0.0.5')
        self.assertEqual((response.status_code, response.json()), (200, {'status': 'ok'}))

    def test_readiness(self):
        response = self.client.get('/readyz', HTTP_HOST='10.0.0.5')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['checks'], {'database': 'ok', 'migrations': 'ok', 'cache': 'ok', 'broker': 'not used'})
        self.assertEqual(self.client.get('/api/v1/health/ready').status_code, 200)

    def test_not_ready_says_what_not_why(self):
        with mock.patch('django.core.cache.cache.set', side_effect=RuntimeError("redis://secret-host refused")):
            response = self.client.get('/readyz')
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()['checks']['cache'], 'down')
        self.assertNotIn(b'secret-host', response.content)


class LaunchCheckTests(SimpleTestCase):
    def ids(self):
        return {c.id for c in launch_checks(None)}

    def test_a_good_production_configuration_passes(self):
        with override_settings(**GOOD, SECURE_PROXY_SSL_HEADER=('HTTP_X_FORWARDED_PROTO', 'https')):
            self.assertEqual(self.ids(), set())

    def test_unsafe_settings_are_errors_and_gaps_are_warnings(self):
        with override_settings(**{**GOOD, 'EINVOICE_PROVIDER': 'mock', 'EMAIL_BACKEND': 'django.core.mail.backends.console.EmailBackend',
                                  'BILLING_WEBHOOK_SECRET': 'change-me-to-a-long-random-string', 'BILLING_GATEWAY': 'mock',
                                  'CELERY_BROKER_URL': '', 'SENTRY_DSN': '', 'BACKUP_BUCKET': '', 'AUDIT_TRUSTED_PROXY_HOPS': 0,
                                  'GST_PROVIDER': 'mock'}, SECURE_PROXY_SSL_HEADER=('HTTP_X_FORWARDED_PROTO', 'https')):
            self.assertEqual(self.ids(), {'launch.E001', 'launch.E002', 'launch.E003', 'launch.W001', 'launch.W002',
                                          'launch.W003', 'launch.W004', 'launch.W005', 'launch.W006'})

    def test_only_with_deploy(self):
        from django.core.checks import registry
        self.assertIn(launch_checks, registry.registry.get_checks(include_deployment_checks=True))
        self.assertNotIn(launch_checks, registry.registry.get_checks(include_deployment_checks=False))


class FakeS3:
    def __init__(self, objects=()):
        self.objects = list(objects)
        self.uploaded, self.deleted = [], []

    def upload_file(self, path, bucket, key, ExtraArgs=None):
        self.uploaded.append((bucket, key, ExtraArgs))

    def get_paginator(self, name):
        return SimpleNamespace(paginate=lambda **kw: [{'Contents': self.objects}])

    def delete_objects(self, Bucket, Delete):
        self.deleted.extend(o['Key'] for o in Delete['Objects'])

    def download_file(self, bucket, key, path):
        open(path, 'wb').write(b'dump')
        self.downloaded = key


class BackupTests(TestCase):
    def run_backup(self, client):
        out = io.StringIO()
        with mock.patch('core.management.commands.backup_database.s3', return_value=client), \
                mock.patch('core.management.commands.backup_database.subprocess.run',
                           return_value=SimpleNamespace(returncode=0, stderr='')) as dump:
            call_command('backup_database', stdout=out)
        return out.getvalue(), dump

    def test_nothing_without_a_bucket(self):
        with override_settings(BACKUP_BUCKET=''):
            self.assertIn("isn't set", self.run_backup(FakeS3())[0])

    @override_settings(BACKUP_BUCKET='backups', BACKUP_PREFIX='db/', BACKUP_KEEP_DAYS=30)
    def test_dumps_uploads_encrypted_and_prunes_but_keeps_the_newest(self):
        now = timezone.now()
        client = FakeS3([{'Key': 'db/old.dump', 'LastModified': now - timedelta(days=40)},
                         {'Key': 'db/recent.dump', 'LastModified': now - timedelta(days=2)}])
        output, dump = self.run_backup(client)
        args, kwargs = dump.call_args
        self.assertEqual(args[0][:2], ['pg_dump', '--format=custom'])
        self.assertNotIn(kwargs['env'].get('PGPASSWORD', '§'), ' '.join(args[0]))  # the password isn't on the command line
        [(bucket, key, extra)] = client.uploaded
        self.assertEqual((bucket, key[:3], extra), ('backups', 'db/', {'ServerSideEncryption': 'AES256'}))
        self.assertEqual(client.deleted, ['db/old.dump'])
        self.assertIn("removed 1", output)
        # A lone old backup is never pruned.
        client = FakeS3([{'Key': 'db/only.dump', 'LastModified': now - timedelta(days=90)}])
        self.run_backup(client)
        self.assertEqual(client.deleted, [])

    @override_settings(BACKUP_BUCKET='backups')
    def test_a_failed_dump_is_an_error(self):
        with mock.patch('core.management.commands.backup_database.s3', return_value=FakeS3()), \
                mock.patch('core.management.commands.backup_database.subprocess.run',
                           return_value=SimpleNamespace(returncode=1, stderr='server version mismatch')):
            with self.assertRaisesMessage(CommandError, 'server version mismatch'):
                call_command('backup_database', stdout=io.StringIO())


class RestoreTests(TestCase):
    def test_refuses_the_live_database_without_the_flag(self):
        from django.conf import settings
        db = settings.DATABASES['default']
        live = f"postgres://{db['USER']}:x@{db.get('HOST') or 'localhost'}:{db.get('PORT') or 5432}/{db['NAME']}"
        with self.assertRaisesMessage(CommandError, "database this app is using"):
            call_command('restore_database', '--file', '/tmp/x.dump', '--into', live, stdout=io.StringIO())

    @override_settings(BACKUP_BUCKET='backups', BACKUP_PREFIX='db/')
    def test_the_drill_restores_the_latest_into_a_scratch_database(self):
        now = timezone.now()
        client = FakeS3([{'Key': 'db/a.dump', 'LastModified': now - timedelta(days=1)},
                         {'Key': 'db/b.dump', 'LastModified': now}])
        out = io.StringIO()
        with mock.patch('core.management.commands.restore_database.s3', return_value=client), \
                mock.patch('core.management.commands.restore_database.subprocess.run',
                           return_value=SimpleNamespace(returncode=0, stderr='', stdout='12')) as run:
            call_command('restore_database', '--latest', '--into', 'postgres://u:p@scratch-host:5432/drill', stdout=out)
        self.assertEqual(client.downloaded, 'db/b.dump')
        restore = run.call_args_list[0]
        self.assertEqual(restore.args[0][:2], ['pg_restore', '--clean'])
        self.assertEqual((restore.kwargs['env']['PGHOST'], restore.kwargs['env']['PGDATABASE']), ('scratch-host', 'drill'))
        self.assertIn("accounts_company", out.getvalue())


class SentryScrubTests(SimpleTestCase):
    def test_request_bodies_and_query_strings_never_leave(self):
        event = {'request': {'url': 'https://x/api', 'data': {'gstin': '33AAA'}, 'query_string': 'q=1', 'cookies': {'s': '1'}}}
        self.assertEqual(_scrub(event, None)['request'], {'url': 'https://x/api'})
