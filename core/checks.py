"""Pre-launch checks: `python manage.py check --deploy`.

They run only with --deploy (Django's own deploy checks run too), so dev and
CI's plain `check` aren't affected. docker-compose.prod.yml runs them before
starting the app with --fail-level ERROR: an Error stops the deploy, a
Warning is printed and the app starts.

Errors are settings that would hurt real customers (fake tax documents, mail
that never leaves, a guessable webhook secret). Warnings are things a launch
should have but can run without for a while.
"""
from django.conf import settings
from django.core.checks import Error, Tags, Warning, register

PLACEHOLDER_SECRETS = {'', 'change-me-to-a-long-random-string', 'dev-only-billing-webhook-secret'}
NON_DELIVERING_EMAIL = {'django.core.mail.backends.console.EmailBackend', 'django.core.mail.backends.locmem.EmailBackend',
                        'django.core.mail.backends.dummy.EmailBackend', 'django.core.mail.backends.filebased.EmailBackend'}


@register(Tags.security, deploy=True)
def launch_checks(app_configs, **kwargs):
    out = []
    if settings.DEBUG:
        return out  # Django's own deploy checks already say DEBUG must be off

    if getattr(settings, 'EINVOICE_PROVIDER', 'mock') == 'mock':
        out.append(Error(
            "EINVOICE_PROVIDER is 'mock': IRNs and e-way bill numbers would be made up, and printed on real invoices.",
            hint="Connect a GSP (einvoice/providers.py), or set EINVOICE_PROVIDER=none until then so e-invoicing is refused.",
            id='launch.E001'))
    if settings.EMAIL_BACKEND in NON_DELIVERING_EMAIL:
        out.append(Error(f"EMAIL_BACKEND is {settings.EMAIL_BACKEND}: sign-up OTPs and password resets would never arrive.",
                         hint="Use core.email_backends.SESEmailBackend (or SMTP).", id='launch.E002'))
    if getattr(settings, 'BILLING_WEBHOOK_SECRET', '') in PLACEHOLDER_SECRETS or len(settings.BILLING_WEBHOOK_SECRET) < 32:
        out.append(Error("BILLING_WEBHOOK_SECRET is a placeholder or too short: anyone could fake a payment notification.",
                         hint='python -c "import secrets; print(secrets.token_urlsafe(48))"', id='launch.E003'))
    if getattr(settings, 'BILLING_GATEWAY', 'mock') == 'mock':
        out.append(Warning("BILLING_GATEWAY is 'mock': no real payments are taken, and the mock marks checkouts paid.",
                           hint="Fine for a free pilot; connect a payment gateway before charging.", id='launch.W001'))
    if not settings.CELERY_BROKER_URL:
        out.append(Warning("CELERY_BROKER_URL is empty: background jobs run inside web requests and nothing is scheduled "
                           "(renewals, RFQ digests, backups).",
                           hint="Point it at Redis and run the worker and beat services, or run the commands from cron "
                                "(docs/DEPLOYMENT.md).", id='launch.W002'))
    if not getattr(settings, 'SENTRY_DSN', ''):
        out.append(Warning("SENTRY_DSN is empty: server errors are only in the logs; nobody is told.",
                           hint="Create a Sentry project and set SENTRY_DSN.", id='launch.W003'))
    if not getattr(settings, 'BACKUP_BUCKET', ''):
        out.append(Warning("BACKUP_BUCKET is empty: no off-site database backups are taken.",
                           hint="Set BACKUP_BUCKET (S3) so backup_database runs nightly; keep the managed database's own "
                                "backups on as well.", id='launch.W004'))
    if getattr(settings, 'SECURE_PROXY_SSL_HEADER', None) and not getattr(settings, 'AUDIT_TRUSTED_PROXY_HOPS', 0):
        out.append(Warning("Behind a proxy, but AUDIT_TRUSTED_PROXY_HOPS is 0: the audit log records the proxy's address.",
                           hint="Set AUDIT_TRUSTED_PROXY_HOPS to the number of proxies in front of the app (usually 1).",
                           id='launch.W005'))
    if getattr(settings, 'GST_PROVIDER', 'mock') == 'mock':
        out.append(Warning("GST_PROVIDER is 'mock': GSTINs aren't checked against the GST records at sign-up.",
                           hint="Connect a GST verification provider (gst/services/providers/).", id='launch.W006'))
    return out
