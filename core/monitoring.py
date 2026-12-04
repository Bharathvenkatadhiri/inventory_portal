"""Error monitoring: Sentry, switched on by SENTRY_DSN (core/settings.py)."""
from django.core.exceptions import ImproperlyConfigured

# Never sent to Sentry, wherever they turn up (headers, cookies, variables).
SCRUB = ['authorization', 'cookie', 'csrftoken', 'sessionid', 'password', 'otp', 'token', 'secret', 'api_key',
         'gstin', 'pan', 'account_number', 'ifsc']


def _scrub(event, hint):
    """Drops request bodies and query strings: they can carry business data."""
    request = event.get('request') or {}
    request.pop('data', None)
    request.pop('query_string', None)
    request.pop('cookies', None)
    return event


def init_sentry(dsn, environment, traces_sample_rate=0.0):
    try:
        import sentry_sdk
        from sentry_sdk.integrations.celery import CeleryIntegration
        from sentry_sdk.integrations.django import DjangoIntegration
        from sentry_sdk.scrubber import DEFAULT_DENYLIST, EventScrubber
    except ImportError as exc:  # pragma: no cover - only when the package is missing
        raise ImproperlyConfigured("SENTRY_DSN is set but sentry-sdk isn't installed (pip install -r requirements.txt).") from exc

    sentry_sdk.init(
        dsn=dsn,
        environment=environment,
        integrations=[DjangoIntegration(), CeleryIntegration()],
        traces_sample_rate=traces_sample_rate,
        send_default_pii=False,
        max_request_body_size='never',
        event_scrubber=EventScrubber(denylist=DEFAULT_DENYLIST + SCRUB),
        before_send=_scrub,
    )
