"""Billing pages outside the app: the payment gateway's return and webhook,
and the mock gateway's checkout page. Choosing and changing the plan
happens in the app (Settings \u2192 Billing, billing.api); the lifecycle
rules are in billing.erp."""
import logging

from django.conf import settings
from django.contrib.auth.decorators import login_not_required
from django.contrib.auth.mixins import LoginRequiredMixin
from django.http import Http404, HttpResponse, HttpResponseBadRequest
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.decorators import method_decorator
from django.views import View
from django.views.decorators.csrf import csrf_exempt

from plans import erp as erp_plans

from . import erp
from .gateways import get_gateway
from .gateways.base import FAILED, PENDING, SUCCEEDED, InvalidWebhook
from .models import OrganizationPayment

logger = logging.getLogger(__name__)


@method_decorator(csrf_exempt, name='dispatch')
@method_decorator(login_not_required, name='dispatch')
class WebhookView(View):
    """POST /billing/webhook/<gateway>/: authenticated by the gateway's
    signature, never by session; each event processed once."""
    http_method_names = ['post']

    def post(self, request, gateway):
        # Only the configured gateway's webhooks are accepted.
        if gateway != settings.BILLING_GATEWAY:
            raise Http404
        adapter = get_gateway(gateway)
        try:
            event = adapter.parse_webhook(request)
        except InvalidWebhook as exc:
            logger.warning("Rejected %s webhook: %s", gateway, exc)
            return HttpResponseBadRequest("invalid webhook")
        return HttpResponse(erp.process_event(adapter.name, event))


def _erp_payment(request, pk):
    """A payment of an organization the user manages billing for, else 404."""
    from organizations import access
    from organizations.models import Membership

    payment = get_object_or_404(OrganizationPayment.objects.select_related('subscription__company'), pk=pk)
    membership = Membership.objects.filter(user=request.user, company=payment.subscription.company,
                                           is_active=True).select_related('role', 'company', 'user').first()
    if not access.check(membership, 'billing.manage'):
        raise Http404
    return payment


class MockCheckoutView(LoginRequiredMixin, View):
    """The mock gateway's checkout page (BILLING_GATEWAY=mock only)."""
    OUTCOMES = {
        'pay': (SUCCEEDED, True), 'pay_delay_webhook': (SUCCEEDED, False),
        'fail': (FAILED, True), 'close': (PENDING, False),
    }

    def _payment(self, request, order_id):
        if get_gateway().name != 'mock':
            raise Http404
        return _erp_payment(request, get_object_or_404(OrganizationPayment, gateway='mock', gateway_order_id=order_id).pk)

    def get(self, request, order_id):
        payment = self._payment(request, order_id)
        return render(request, 'billing/mock_checkout_erp.html', {'payment': payment, 'plan_label': erp_plans.PLANS[payment.plan]['label']})

    def post(self, request, order_id):
        payment = self._payment(request, order_id)
        status, deliver_webhook = self.OUTCOMES.get(request.POST.get('outcome'), (PENDING, False))
        gateway = get_gateway()
        if status != PENDING and payment.status == OrganizationPayment.PENDING:
            gateway.record(order_id, status, "Card declined (mock)." if status == FAILED else '')
            if deliver_webhook:
                # As the gateway would: a signed POST to our webhook endpoint.
                body, signature = gateway.webhook_body(order_id)
                erp.process_event(gateway.name, gateway.parse_webhook(_SignedRequest(body, signature)))
        if request.POST.get('outcome') == 'close':
            return redirect('/app/settings/billing?checkout=closed')
        return redirect(reverse('billing-erp-return', kwargs={'pk': payment.pk}))


class ERPPaymentReturnView(LoginRequiredMixin, View):
    """Back from the gateway: find out where the payment stands, then show
    the billing page in the app."""

    def get(self, request, pk):
        payment = _erp_payment(request, pk)
        outcome = erp.reconcile(payment)
        status = {'applied': 'paid', 'already applied': 'paid', 'failed': 'failed'}.get(outcome, 'pending')
        if outcome.startswith('stale'):
            status = 'stale'
        return redirect(f'/app/settings/billing?payment={payment.pk}&status={status}')


class _SignedRequest:
    """The minimum of a request that MockGateway.parse_webhook reads."""
    def __init__(self, body, signature):
        self.body = body
        self.META = {'HTTP_X_MOCK_SIGNATURE': signature}
