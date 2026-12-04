"""An ERP plan picked on the pricing page (register?plan=) is remembered
through sign-up and preselected at the organization step."""
from django.core import mail
from django.core.cache import cache
from django.test import TestCase

from organizations.tests import TEST_STORAGES
from django.urls import reverse


@TEST_STORAGES
class SignupPlanTests(TestCase):
    def setUp(self):
        cache.clear()
        mail.outbox.clear()

    def register(self, query):
        self.client.get(reverse('register') + query)
        self.client.post(reverse('register') + query, {
            "first_name": "Plan", "last_name": "Picker",
            "password1": "A-strong-passw0rd", "password2": "A-strong-passw0rd",
            "email": "planpick@example.com",
        })
        code = next(l.strip() for l in mail.outbox[-1].body.splitlines() if l.strip().isdigit() and len(l.strip()) == 6)
        self.client.post(reverse('verify-email'), {"code": code})
        return self.client.get(reverse('register-organization'))

    def test_chosen_plan_is_preselected_at_the_organization_step(self):
        page = self.register('?plan=growth')
        self.assertContains(page, 'value="growth" class="border-gray-300 text-accent-500 focus:ring-accent-500" checked')

    def test_free_can_be_chosen(self):
        page = self.register('?plan=free')
        self.assertContains(page, 'value="free" class="border-gray-300 text-accent-500 focus:ring-accent-500" checked')

    def test_unknown_plan_falls_back_to_the_default(self):
        page = self.register('?plan=platinum')
        self.assertContains(page, 'value="starter" class="border-gray-300 text-accent-500 focus:ring-accent-500" checked')
