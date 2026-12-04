"""Health checks for containers and load balancers.

/healthz  liveness: the process answers (touches nothing else, so a slow
          database doesn't get healthy containers restarted).
/readyz   readiness: the database answers and is fully migrated, the cache
          works, and the job broker (if any) is up. 503 otherwise.

HealthCheckMiddleware answers both before anything else runs: probes come by
IP over plain HTTP, which ALLOWED_HOSTS and the HTTPS redirect would refuse.
They say what's wrong, never why (no errors, hostnames or versions).
/api/v1/health and /api/v1/health/ready give the same answers through the API.
"""
import json

from django.http import HttpResponse


def readiness():
    """(healthy, {check: 'ok' | 'down' | 'pending' | 'not used'})"""
    from django.conf import settings
    from django.core.cache import cache
    from django.db import connection
    from django.db.migrations.executor import MigrationExecutor

    checks = {}
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
        checks['database'] = 'ok'
        executor = MigrationExecutor(connection)
        checks['migrations'] = 'pending' if executor.migration_plan(executor.loader.graph.leaf_nodes()) else 'ok'
    except Exception:
        checks['database'] = 'down'
    try:
        cache.set('health:ready', '1', 10)
        checks['cache'] = 'ok' if cache.get('health:ready') == '1' else 'down'
    except Exception:
        checks['cache'] = 'down'
    if settings.CELERY_BROKER_URL and not settings.CELERY_TASK_ALWAYS_EAGER:
        try:
            from core.celery import app
            with app.connection_for_write() as conn:
                conn.ensure_connection(max_retries=1, timeout=2)
            checks['broker'] = 'ok'
        except Exception:
            checks['broker'] = 'down'
    else:
        checks['broker'] = 'not used'
    return all(v in ('ok', 'not used') for v in checks.values()), checks


def _json(body, status=200):
    response = HttpResponse(json.dumps(body), content_type='application/json', status=status)
    response['Cache-Control'] = 'no-store'
    return response


class HealthCheckMiddleware:
    """First in MIDDLEWARE."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.method in ('GET', 'HEAD'):
            if request.path == '/healthz':
                return _json({'status': 'ok'})
            if request.path == '/readyz':
                healthy, checks = readiness()
                return _json({'status': 'ok' if healthy else 'unavailable', 'checks': checks}, 200 if healthy else 503)
        return self.get_response(request)
