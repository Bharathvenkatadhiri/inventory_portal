"""An RFQ on the marketplace: suppliers who aren't partners quote on it
(RfqSupplier.via_marketplace), their quotes sit in the RFQ's comparison
with everyone else's, and winning makes them a partner."""
from decimal import Decimal

from organizations.models import BusinessRelationship
from organizations.tests import make_organization
from purchase.models import PurchaseOrder

from .models import Rfq, RfqQuoteLine, RfqSupplier
from .tests import RfqTestCase

MAHANADI_GSTIN = "27DDDDD0000D1Z5"  # Maharashtra


class MarketplaceRfqTestCase(RfqTestCase):
    """Vaigai's RFQ for bolts and bar goes on the marketplace; Mahanadi (not a partner) quotes there."""

    def setUp(self):
        super().setUp()
        self.mahanadi, self.mahanadi_admin = make_organization("Mahanadi", MAHANADI_GSTIN, "admin@mahanadi.example")
        self.rfq = self.ok(self.api('post', f"/rfqs/{self.rfq['id']}/send"))

    def publish(self):
        self.rfq = self.ok(self.api('post', f"/rfqs/{self.rfq['id']}/publish"))
        return Rfq.objects.get(pk=self.rfq['id'])

    def market_quote(self, supplier=None, rates=('5.50', '5.50')):
        """A quote made from Find work: the supplier joins the RFQ through the marketplace."""
        rfq = Rfq.objects.get(pk=self.rfq['id'])
        invite = RfqSupplier.objects.create(rfq=rfq, supplier=supplier or self.mahanadi, via_marketplace=True,
                                            status=RfqSupplier.Status.QUOTED, entered_by_supplier=True, delivery_days=14)
        for line, rate in zip(rfq.lines.select_related('item').order_by('position'), rates):
            RfqQuoteLine.objects.create(invite=invite, line=line, rate=Decimal(rate), gst_rate=line.item.gst_rate)
        return invite

    def opened(self):
        self.rfq = self.ok(self.api('get', f"/rfqs/{self.rfq['id']}"))
        return self.rfq


class PublishTests(MarketplaceRfqTestCase):
    def test_publish_needs_a_sent_rfq_and_happens_once(self):
        draft = self.ok(self.api('post', '/rfqs', self.rfq_body()))
        self.assertIn("Send the RFQ first", self.refused(self.api('post', f"/rfqs/{draft['id']}/publish")))
        self.assertTrue(self.rfq['actions']['publish'])
        rfq = self.publish()
        self.assertEqual((self.rfq['on_marketplace'], self.rfq['actions']['publish']), (True, False))
        self.assertEqual(rfq.audience, Rfq.Audience.BOTH)  # its invited partners still have it
        self.assertIsNotNone(rfq.published_at)
        self.assertIn("already", self.refused(self.api('post', f"/rfqs/{self.rfq['id']}/publish")))

    def test_marketplace_quotes_join_the_comparison(self):
        self.publish()
        self.market_quote()
        rfq = self.opened()
        mine = next(s for s in rfq['suppliers'] if s['supplier']['id'] == self.mahanadi.pk)
        self.assertEqual((mine['status'], mine['via_marketplace'], mine['lines_quoted'], mine['delivery_days'], Decimal(mine['taxable_value'])),
                         ('quoted', True, 2, 14, Decimal('6875')))
        self.assertFalse(any(s['via_marketplace'] for s in rfq['suppliers'] if s['supplier']['id'] != self.mahanadi.pk))

    def test_only_purchasers_publish(self):
        from organizations.tests import add_member
        operator = add_member(self.company, 'op@vaigai.example', 'machine_operator')
        self.login(operator.user)
        self.assertEqual(self.api('post', f"/rfqs/{self.rfq['id']}/publish").status_code, 403)


class AwardTests(MarketplaceRfqTestCase):
    def test_award_to_a_marketplace_supplier_makes_them_a_partner(self):
        self.publish()
        invite = self.market_quote()
        self.assertFalse(BusinessRelationship.objects.filter(buyer=self.company, supplier=self.mahanadi).exists())
        result = self.ok(self.api('post', f"/rfqs/{self.rfq['id']}/award", {'invite_id': invite.pk}))
        [order] = PurchaseOrder.objects.filter(pk__in=result['purchase_order_ids'])
        self.assertEqual((order.supplier, [l.rate for l in order.lines.all()]), (self.mahanadi, [Decimal('5.50'), Decimal('5.50')]))
        self.assertTrue(BusinessRelationship.objects.filter(buyer=self.company, supplier=self.mahanadi, status='active').exists())

    def test_a_marketplace_winner_can_win_some_of_the_lines(self):
        self.publish()
        mahanadi = self.market_quote()
        bolt, bar = self.lines()
        self.ok(self.api('post', f"/rfqs/{self.rfq['id']}/suppliers/{self.invite(self.tapti)}/quote", {
            'lines': [{'rfq_line_id': bolt, 'rate': '5.80'}, {'rfq_line_id': bar, 'rate': '74'}]}))
        result = self.ok(self.api('post', f"/rfqs/{self.rfq['id']}/award", {'awards': [
            {'rfq_line_id': bolt, 'invite_id': mahanadi.pk}, {'rfq_line_id': bar, 'invite_id': self.invite(self.tapti)}]}))
        self.assertEqual(len(result['purchase_order_ids']), 2)
        order = PurchaseOrder.objects.get(pk__in=result['purchase_order_ids'], supplier=self.mahanadi)
        self.assertEqual([(l.quantity, l.rate) for l in order.lines.all()], [(Decimal('1000'), Decimal('5.50'))])

    def test_a_partnership_waiting_or_blocked_stops_the_award(self):
        self.publish()
        invite = self.market_quote()
        BusinessRelationship.objects.create(buyer=self.company, supplier=self.mahanadi, initiated_by=self.company, status='invited')
        self.assertIn("sort that out under Partners", self.refused(self.api('post', f"/rfqs/{self.rfq['id']}/award", {'invite_id': invite.pk})))
        self.assertEqual(BusinessRelationship.objects.get(buyer=self.company, supplier=self.mahanadi).status, 'invited')
        self.assertEqual(self.opened()['status'], 'sent')
