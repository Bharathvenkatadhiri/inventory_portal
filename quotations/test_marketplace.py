"""An ERP RFQ published on the marketplace: suppliers who aren't partners
quote there, their quotes sit in the RFQ's comparison, and the award flows
back to the marketplace."""
from datetime import timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.utils import timezone

from accounts.models import ConsumerProfile, ManufacturerProfile
from marketplace.models import Order, Quote
from organizations.models import BusinessRelationship
from organizations.tests import make_organization
from purchase.models import PurchaseOrder

from .models import Rfq
from .tests import RfqTestCase

MAHANADI_GSTIN = "27DDDDD0000D1Z5"  # Maharashtra


def maker(user, company, email):
    phone = f"90000{ManufacturerProfile.objects.count() + 10:05d}"
    return ManufacturerProfile.objects.create(user=user, phone=phone, address="Pune", city="Pune", state="MH", country="India",
                                              amount_of_employees="10-20", turnover_per_year="<1", certificates="", email=email,
                                              company=company)


class MarketplaceRfqTestCase(RfqTestCase):
    """Vaigai's RFQ for bolts and bar goes on the marketplace; Mahanadi (not a partner) quotes there."""

    def setUp(self):
        super().setUp()
        self.mahanadi, self.mahanadi_admin = make_organization("Mahanadi", MAHANADI_GSTIN, "admin@mahanadi.example")
        self.maker = maker(self.mahanadi_admin.user, self.mahanadi, "admin@mahanadi.example")
        self.rfq = self.ok(self.api('post', f"/rfqs/{self.rfq['id']}/send"))

    def buyer_profile(self):
        return ConsumerProfile.objects.create(user=self.admin.user, Name="Vaigai", type_of_business="engineering", city="Madurai",
                                              state="TN", country="India", phone="9000000001", email="admin@vaigai.example",
                                              company=self.company)

    def publish(self):
        self.buyer_profile()
        self.rfq = self.ok(self.api('post', f"/rfqs/{self.rfq['id']}/publish"))
        return Rfq.objects.get(pk=self.rfq['id']).marketplace_requirement

    def market_quote(self, requirement, profile=None, price='5.50', **extra):
        return Quote.objects.create(requirement=requirement, supplier=profile or self.maker, quote_price=price,
                                    lead_time_value=2, lead_time_unit='weeks', **extra)

    def opened(self):
        self.rfq = self.ok(self.api('get', f"/rfqs/{self.rfq['id']}"))
        return self.rfq


class PublishTests(MarketplaceRfqTestCase):
    def test_publish_needs_a_sent_rfq_and_a_buyer_profile(self):
        draft = self.ok(self.api('post', '/rfqs', self.rfq_body()))
        self.assertIn("Send the RFQ first", self.refused(self.api('post', f"/rfqs/{draft['id']}/publish")))
        self.assertIn("buyer profile", self.refused(self.api('post', f"/rfqs/{self.rfq['id']}/publish")))
        self.assertTrue(self.rfq['actions']['publish'])
        requirement = self.publish()
        self.assertEqual((self.rfq['on_marketplace'], self.rfq['actions']['publish']), (True, False))
        self.assertEqual(sorted(requirement.requirement_parts.values_list('quantity', flat=True)), [250, 1000])
        self.assertEqual((requirement.title, requirement.end_date.date()), (self.rfq['title'], self.rfq_date('respond_by')))
        self.assertIn("already", self.refused(self.api('post', f"/rfqs/{self.rfq['id']}/publish")))

    def rfq_date(self, field):
        from datetime import date
        return date.fromisoformat(self.rfq[field])

    def test_marketplace_quotes_join_the_comparison(self):
        requirement = self.publish()
        self.market_quote(requirement)
        self.market_quote(requirement, is_draft=True)  # not sent yet: ignored
        nobody = get_user_model().objects.create_user(username='solo@example.com', email='solo@example.com', password='x')
        self.market_quote(requirement, profile=maker(nobody, None, 'solo@example.com'), price='4')
        rfq = self.opened()
        mine = next(s for s in rfq['suppliers'] if s['supplier']['id'] == self.mahanadi.pk)
        self.assertEqual((mine['status'], mine['via_marketplace'], mine['lines_quoted'], mine['delivery_days'], Decimal(mine['taxable_value'])),
                         ('quoted', True, 2, 14, Decimal('6875')))
        self.assertEqual(rfq['marketplace_quotes_skipped'], 1)
        self.assertFalse(any(s['via_marketplace'] for s in rfq['suppliers'] if s['supplier']['id'] != self.mahanadi.pk))
        # Opened again: nothing doubles up; a revised quote updates the rates.
        quote = Quote.objects.get(supplier=self.maker, is_draft=False)
        quote.quote_price = Decimal('5.20')
        quote.save()
        rfq = self.opened()
        self.assertEqual(len(rfq['suppliers']), 3)
        mine = next(s for s in rfq['suppliers'] if s['supplier']['id'] == self.mahanadi.pk)
        self.assertEqual(Decimal(mine['taxable_value']), Decimal('6500'))

    def test_only_purchasers_publish(self):
        from organizations.tests import add_member
        operator = add_member(self.company, 'op@vaigai.example', 'machine_operator')
        self.login(operator.user)
        self.assertEqual(self.api('post', f"/rfqs/{self.rfq['id']}/publish").status_code, 403)


class AwardTests(MarketplaceRfqTestCase):
    def test_award_to_a_marketplace_supplier(self):
        requirement = self.publish()
        quote = self.market_quote(requirement)
        rival = self.market_quote(requirement, profile=maker(self.tapti_admin.user, self.tapti, 'admin@tapti.example'), price='6')
        rfq = self.opened()
        invite = next(s['id'] for s in rfq['suppliers'] if s['supplier']['id'] == self.mahanadi.pk)
        self.assertFalse(BusinessRelationship.objects.filter(buyer=self.company, supplier=self.mahanadi).exists())
        result = self.ok(self.api('post', f"/rfqs/{rfq['id']}/award", {'invite_id': invite}))
        [order] = PurchaseOrder.objects.filter(pk__in=result['purchase_order_ids'])
        self.assertEqual((order.supplier, [l.rate for l in order.lines.all()]), (self.mahanadi, [Decimal('5.50'), Decimal('5.50')]))
        self.assertTrue(BusinessRelationship.objects.filter(buyer=self.company, supplier=self.mahanadi, status='active').exists())
        quote.refresh_from_db()
        rival.refresh_from_db()
        self.assertEqual((quote.is_selected, quote.status, rival.status), (True, 'Approved', 'Rejected'))
        self.assertEqual(Order.objects.get(quote=quote).erp_purchase_order, order)

    def test_award_to_partners_closes_the_marketplace_side(self):
        requirement = self.publish()
        quote = self.market_quote(requirement)
        bolt, bar = self.lines()
        self.opened()
        self.ok(self.api('post', f"/rfqs/{self.rfq['id']}/suppliers/{self.invite(self.tapti)}/quote", {
            'lines': [{'rfq_line_id': bolt, 'rate': '5.80'}, {'rfq_line_id': bar, 'rate': '74'}]}))
        self.ok(self.api('post', f"/rfqs/{self.rfq['id']}/award", {'invite_id': self.invite(self.tapti)}))
        quote.refresh_from_db()
        requirement.refresh_from_db()
        self.assertEqual(quote.status, 'Rejected')
        self.assertLessEqual(requirement.end_date, timezone.now())
        self.assertFalse(BusinessRelationship.objects.filter(buyer=self.company, supplier=self.mahanadi).exists())

    def test_cancel_closes_it_too(self):
        requirement = self.publish()
        self.ok(self.api('post', f"/rfqs/{self.rfq['id']}/cancel", {'reason': 'Design changed'}))
        requirement.refresh_from_db()
        self.assertEqual(requirement.status, 'Rejected')

    def test_one_marketplace_winner_and_no_blocked_partner(self):
        requirement = self.publish()
        self.market_quote(requirement)
        self.market_quote(requirement, profile=maker(self.tapti_admin.user, self.tapti, 'admin@tapti.example'), price='6')
        rfq = self.opened()
        bolt, bar = self.lines()
        by = {s['supplier']['id']: s['id'] for s in rfq['suppliers']}
        # Tapti is a partner but its quote came via the marketplace: two marketplace winners.
        self.assertIn("one marketplace supplier", self.refused(self.api('post', f"/rfqs/{rfq['id']}/award", {'awards': [
            {'rfq_line_id': bolt, 'invite_id': by[self.mahanadi.pk]}, {'rfq_line_id': bar, 'invite_id': by[self.tapti.pk]}]})))
        BusinessRelationship.objects.create(buyer=self.company, supplier=self.mahanadi, initiated_by=self.mahanadi, status='blocked')
        self.assertIn("sort that out under Partners", self.refused(self.api('post', f"/rfqs/{rfq['id']}/award", {'invite_id': by[self.mahanadi.pk]})))
        self.assertEqual(self.opened()['status'], 'sent')
