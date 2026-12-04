"""The typed API, /api/v1 (Django Ninja). The React web app and the mobile
app use it; the TypeScript client is generated from its OpenAPI schema.

Every endpoint needs a signed-in session (TabSessionAuth, which also checks
CSRF) unless it says auth=None. Django's LoginRequiredMiddleware is turned
off for these URLs in core/urls.py, because the API answers 401 itself
instead of redirecting to the login page.

All tabs of a browser share one session, so each tab of the web app also
says who it was loaded for (X-User-Id) and which organization it's showing
(X-Organization, see organizations.workspace). When the session no longer
matches (someone else signed in from another tab, or the person lost
access to that organization) the API answers 409 with a `code`, and the
tab reloads instead of acting for the wrong person or organization.
"""
from django.contrib.admin.views.decorators import staff_member_required
from ninja import NinjaAPI
from ninja.security import SessionAuth

from inventory.batches import BatchError

from .api_errors import SessionConflict, SignedInAsSomeoneElse

USER_HEADER = 'HTTP_X_USER_ID'


class TabSessionAuth(SessionAuth):
    """Django session auth (CSRF included), refusing a request from a tab
    that was loaded for a different user than the session now holds."""

    def authenticate(self, request, key):
        user = super().authenticate(request, key)
        expected = request.META.get(USER_HEADER)
        if user is not None and expected and expected != str(user.pk):
            raise SignedInAsSomeoneElse()
        return user


api = NinjaAPI(
    title="MakeSetu API",
    version="1",
    urls_namespace="api-v1",
    auth=TabSessionAuth(),
    docs_decorator=staff_member_required,
)


@api.exception_handler(SessionConflict)
def session_conflict(request, exc):
    return api.create_response(request, {'detail': exc.message, 'code': exc.code}, status=409)


@api.exception_handler(BatchError)
def batch_error(request, exc):
    """Batches entered or picked on any document that don't add up."""
    return api.create_response(request, {'detail': str(exc)}, status=400)


@api.get("/health", auth=None, tags=["platform"])
def health(request):
    """Liveness: the process answers. Touches nothing else, so a slow database
    doesn't get healthy web containers restarted."""
    return {"status": "ok"}


@api.get("/health/ready", auth=None, tags=["platform"])
def ready(request):
    """Readiness (core.health): database up and migrated, cache, job broker. 200, else 503."""
    from core.health import readiness

    healthy, checks = readiness()
    return api.create_response(request, {'status': 'ok' if healthy else 'unavailable', 'checks': checks},
                               status=200 if healthy else 503)


api.add_router("/", "organizations.api.router")
api.add_router("/", "organizations.app_api.router")
api.add_router("/", "organizations.naming_api.router")
api.add_router("/", "billing.api.router")
api.add_router("/", "inventory.api.router")
api.add_router("/", "purchase.api.router")
api.add_router("/", "sales.api.router")
api.add_router("/", "finance.api.router")
api.add_router("/", "printouts.api.router")
api.add_router("/", "adjustments.api.router")
api.add_router("/", "gstreturns.api.router")
api.add_router("/", "tds.api.router")
api.add_router("/", "production.api.router")
api.add_router("/", "quality.api.router")
api.add_router("/", "jobwork.api.router")
api.add_router("/", "quotations.api.router")
api.add_router("/", "einvoice.api.router")
api.add_router("/", "audit.api.router")
api.add_router("/", "approvals.api.router")
api.add_router("/", "maintenance.api.router")
api.add_router("/", "mrp.api.router")
api.add_router("/", "jobs.api.router")
api.add_router("/", "organizations.marketplace_api.router")
api.add_router("/", "messaging.api.router")
api.add_router("/", "quotations.find_work_api.router")
api.add_router("/", "sales.progress_api.router")
api.add_router("/", "quotations.reports_api.router")
