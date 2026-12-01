"""Marketplace unification, phase 1: the marketplace as a feature of the ERP
plans (a Free plan, marketplace features and monthly limits), and billing
on Free."""
from datetime import timedelta
from unittest import mock

from django.test import TestCase
from django.utils import timezone

from billing import erp as billing
from billing.models import OrganizationSubscription as Sub
from organizations import access
from organizations.catalog import DEFAULT_ROLES
from organizations.models import Membership
from organizations.tests import make_organization
from homepage.tests import DASHBOARD_TEST_STORAGES
from quotations.test_marketplace import MarketplaceRfqTestCase

from . import erp, usage


class PlanCatalogueTests(TestCase):
    def test_free_is_the_marketplace_and_orders_only(self):
        self.assertEqual(erp.PLAN_ORDER, ['free', 'starter', 'growth', 'pro'])
        self.assertEqual(erp.PLANS[erp.FREE]['monthly'], 0)
        for feature in (erp.MARKETPLACE, erp.PURCHASE, erp.SALES, erp.MASTERS):
            self.assertTrue(erp.includes(erp.FREE, feature), feature)
        for feature in (erp.INVENTORY, erp.GST_INVOICING, erp.BOM, erp.QUOTE_TEMPLATES, erp.EWAY_BILL):
            self.assertFalse(erp.includes(erp.FREE, feature), feature)

    def test_every_plan_has_the_marketplace_with_growing_limits(self):
        for plan in erp.PLAN_ORDER:
            self.assertTrue(erp.includes(plan, erp.MARKETPLACE))
        self.assertEqual([erp.marketplace_limit(p, erp.RFQS_POSTED) for p in erp.PLAN_ORDER], [5, 25, 100, None])
        self.assertEqual([erp.marketplace_limit(p, erp.QUOTES_SENT) for p in erp.PLAN_ORDER], [10, 50, None, None])
        self.assertTrue(erp.includes(erp.STARTER, erp.QUOTE_TEMPLATES))
        self.assertFalse(erp.includes(erp.STARTER, erp.MARKETPLACE_MATCHING))
        self.assertTrue(erp.includes(erp.GROWTH, erp.MARKETPLACE_REPORTS))
        self.assertEqual(erp.first_plan_above(erp.FREE, erp.RFQS_POSTED, 5), erp.STARTER)
        self.assertIsNone(erp.first_plan_above(erp.PRO, erp.RFQS_POSTED, 10 ** 6))

    @DASHBOARD_TEST_STORAGES
    def test_the_pricing_page_shows_four_plans_with_the_marketplace(self):
        page = self.client.get('/pricing/')
        self.assertEqual(page.status_code, 200)
        text = page.content.decode()
        for words in ('Free', 'Marketplace: find suppliers and work', 'RFQs posted to the marketplace / month',
                      'Marketplace: 5 RFQs, 10 quotes a month', 'Most popular'):
            self.assertIn(words, text)

    def test_default_roles_get_the_marketplace_permissions(self):
        self.assertIn('marketplace.rfq', DEFAULT_ROLES['purchase_executive'][2])
        self.assertIn('marketplace.quote', DEFAULT_ROLES['sales_manager'][2])
        self.assertIn('order.progress', DEFAULT_ROLES['production_planner'][2])


class FreeOrganizationTests(TestCase):
    def setUp(self):
        self.company, self.admin = make_organization("Vega", "29AAFCV2468P1Z9", "admin@vega.example", plan=erp.FREE)

    def test_free_can_order_and_use_the_marketplace_but_not_stock_or_gst(self):
        for code in ('po.create', 'so.create', 'items.manage', 'warehouses.manage', 'marketplace.rfq', 'marketplace.quote'):
            self.assertTrue(access.check(self.admin, code), code)
        for code in ('grn.post', 'purchase_bill.create', 'invoice.create', 'dispatch.post', 'bom.manage'):
            decision = access.check(self.admin, code)
            self.assertFalse(decision, code)
            self.assertIn("Starter", decision.reason)

    def test_free_is_active_for_good_and_moves_up_by_subscribing(self):
        subscription = billing.subscription_for(self.company)
        self.assertEqual((subscription.plan, subscription.status, subscription.expires_at), ('free', Sub.ACTIVE, None))
        self.assertTrue(billing.writes_allowed(self.company, timezone.now() + timedelta(days=400)))
        self.assertEqual(billing.quote(subscription, erp.FREE).action, 'current')
        upgrade = billing.quote(subscription, erp.STARTER)
        self.assertEqual((upgrade.action, upgrade.amount), ('new', 1500))
        with self.assertRaises(billing.BillingError):
            billing.cancel(self.company, self.admin.user)
        self.assertEqual(billing.run_due()['erp_lapsed'], 0)


class MovingToFreeTests(TestCase):
    def setUp(self):
        self.company, self.admin = make_organization("Tapti", "29CCCCC0000C1Z5", "admin@tapti.example", plan=erp.STARTER)

    def test_a_trial_moves_to_free_at_once(self):
        subscription = billing.subscription_for(self.company)
        self.assertEqual(billing.quote(subscription, erp.FREE).action, 'free')
        _url, message = billing.change_plan(self.company, self.admin.user, erp.FREE, lambda p: '/')
        self.assertEqual(message, "You're now on Free.")
        self.company.refresh_from_db()
        subscription.refresh_from_db()
        self.assertEqual((self.company.erp_plan, subscription.status, subscription.trial_ends_at), ('free', Sub.ACTIVE, None))

    def test_a_paid_plan_moves_to_free_when_its_period_ends(self):
        now = timezone.now()
        Sub.objects.filter(company=self.company).update(status=Sub.ACTIVE, current_period_start=now - timedelta(days=20),
                                                        expires_at=now + timedelta(days=10), auto_renew=True)
        subscription = billing.subscription_for(self.company)
        self.assertEqual(billing.quote(subscription, erp.FREE).action, 'schedule')
        billing.change_plan(self.company, self.admin.user, erp.FREE, lambda p: '/')
        subscription.refresh_from_db()
        self.assertEqual(subscription.scheduled_plan, 'free')
        self.assertEqual(billing.quote(subscription, erp.FREE).action, 'current')
        counts = billing.run_due(now + timedelta(days=11))
        subscription.refresh_from_db()
        self.assertEqual((counts['erp_moved_to_free'], subscription.plan, subscription.status, subscription.expires_at),
                         (1, 'free', Sub.ACTIVE, None))
        self.assertFalse(subscription.payments.exists())  # nothing charged


class MarketplaceUsageTests(MarketplaceRfqTestCase):
    def test_rfqs_put_on_the_marketplace_count_against_the_plan(self):
        self.publish()
        [posted] = [u for u in usage.usage(self.company) if u['key'] == erp.RFQS_POSTED]
        self.assertEqual((posted['used'], posted['limit']), (1, erp.marketplace_limit(self.company.erp_plan, erp.RFQS_POSTED)))
        second = self.ok(self.api('post', '/rfqs', self.rfq_body(title='Second RFQ')))
        self.ok(self.api('post', f"/rfqs/{second['id']}/send"))
        with mock.patch.dict(erp.MARKETPLACE_LIMITS[self.company.erp_plan], {erp.RFQS_POSTED: 1}):
            refused = self.refused(self.api('post', f"/rfqs/{second['id']}/publish"))
        self.assertIn("this month's are used", refused)
        billing_page = self.ok(self.api('get', '/billing'))
        self.assertEqual(billing_page['marketplace_usage'][0]['used'], 1)
        self.assertTrue(all(p['marketplace_label'].startswith('Marketplace:') for p in billing_page['plans']))

    def test_putting_an_rfq_on_the_marketplace_needs_the_permission(self):
        self.buyer_profile()
        member = Membership.objects.get(company=self.company, user=self.admin.user)
        member.role.permissions.remove(member.role.permissions.get(code='marketplace.rfq'))
        self.assertTrue(access.check(member, 'po.create'))
        self.assertEqual(self.api('post', f"/rfqs/{self.rfq['id']}/publish").status_code, 403)
