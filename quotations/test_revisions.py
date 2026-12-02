"""Phase 3b: asking a supplier to revise, rejecting a quote, the revision
history, and changing an RFQ after it's sent."""
from decimal import Decimal

from django.core.files.uploadedfile import SimpleUploadedFile

from messaging.models import Notification

from .models import RfqSupplier
from .test_find_work import STORAGE, MarketplaceRfqCase
from .tests import RfqTestCase


class QuotedRfqCase(RfqTestCase):
    """Vaigai's RFQ, sent; Kaveri has quoted on MakeSetu."""

    def setUp(self):
        super().setUp()
        self.rfq = self.ok(self.api('post', f"/rfqs/{self.rfq['id']}/send"))
        self.bolt_line, self.bar_line = self.lines()
        self.kaveri = self.invite(self.supplier)
        self.as_supplier()
        self.quote('6.00', '75')
        self.login(self.admin.user)

    def quote(self, bolt, bar):
        return self.api('post', f"/sales/rfqs-received/{self.kaveri}/quote", {
            'delivery_days': 7, 'lines': [{'rfq_line_id': self.bolt_line, 'rate': bolt}, {'rfq_line_id': self.bar_line, 'rate': bar}]})

    def mine(self, rfq=None):
        rfq = rfq or self.ok(self.api('get', f"/rfqs/{self.rfq['id']}"))
        return next(s for s in rfq['suppliers'] if s['id'] == self.kaveri)

    def path(self, action):
        return f"/rfqs/{self.rfq['id']}/suppliers/{self.kaveri}/{action}"


class RevisionTests(QuotedRfqCase):
    def test_ask_revise_and_the_history(self):
        self.assertIn("Say what", self.refused(self.api('post', self.path('request-revision'), {'reason': ' '})))
        rfq = self.ok(self.api('post', self.path('request-revision'), {'reason': 'Can you match 5.60 on the bolts?'}))
        self.assertEqual((self.mine(rfq)['revision_requested'], self.mine(rfq)['revision_note']), (True, 'Can you match 5.60 on the bolts?'))
        told = Notification.objects.get(user=self.supplier_admin.user, kind='revision_requested')
        self.assertIn("revise your quote", told.title)

        self.as_supplier()
        received = self.ok(self.api('get', f"/sales/rfqs-received/{self.kaveri}"))
        self.assertEqual((received['revision_requested'], received['revisions']), (True, 0))
        self.ok(self.quote('5.60', '75'))
        received = self.ok(self.api('get', f"/sales/rfqs-received/{self.kaveri}"))
        self.assertEqual((received['revision_requested'], received['revisions']), (False, 1))
        [older] = self.ok(self.api('get', f"/sales/rfqs-received/{self.kaveri}/revisions"))
        self.assertEqual([(l['item_name'], Decimal(l['rate'])) for l in older['lines']], [('Hex bolt', Decimal('6')), ('EN8 bar', Decimal('75'))])

        self.login(self.admin.user)
        mine = self.mine()
        self.assertEqual((mine['revision_requested'], mine['revisions'], bool(mine['revised_at'])), (False, 1, True))
        self.assertTrue(Notification.objects.filter(user=self.admin.user, title__startswith="Revised quote from Kaveri").exists())
        self.assertEqual(len(self.ok(self.api('get', self.path('revisions')))), 1)

    def test_only_a_quote_can_be_asked_to_revise(self):
        tapti = self.invite(self.tapti)
        self.assertIn("hasn't quoted", self.refused(self.api('post', f"/rfqs/{self.rfq['id']}/suppliers/{tapti}/request-revision", {'reason': 'x'})))


class RejectTests(QuotedRfqCase):
    def test_a_rejected_quote_cant_win_or_change(self):
        self.ok(self.api('post', f"/rfqs/{self.rfq['id']}/suppliers/{self.invite(self.tapti)}/quote", {
            'lines': [{'rfq_line_id': self.bolt_line, 'rate': '6.50'}]}))
        self.assertIn("Say why", self.refused(self.api('post', self.path('reject'), {'reason': ''})))
        rfq = self.ok(self.api('post', self.path('reject'), {'reason': 'No radiography on castings'}))
        self.assertEqual((self.mine(rfq)['status'], self.mine(rfq)['rejection_reason']), ('rejected', 'No radiography on castings'))
        # It no longer counts as the lowest, and can't be awarded.
        bolt_offers = next(l['offers'] for l in rfq['lines'] if l['line']['id'] == self.bolt_line)
        self.assertEqual([o['invite_id'] for o in bolt_offers], [self.invite(self.tapti)])
        self.assertIn("turned down", self.refused(self.api('post', f"/rfqs/{self.rfq['id']}/award", {'invite_id': self.kaveri})))
        self.as_supplier()
        received = self.ok(self.api('get', f"/sales/rfqs-received/{self.kaveri}"))
        self.assertEqual((received['rejection_reason'], received['can_quote']), ('No radiography on castings', False))
        self.assertIn("turned this quote down", self.refused(self.quote('5', '70')))
        self.assertTrue(Notification.objects.filter(user=self.supplier_admin.user, kind='quote_rejected').exists())


class AmendTests(QuotedRfqCase):
    def test_change_a_sent_rfq_and_everyone_is_told(self):
        self.assertIn("Say why", self.refused(self.api('post', f"/rfqs/{self.rfq['id']}/amend", {'reason': ''})))
        self.assertIn("Nothing changed", self.refused(self.api('post', f"/rfqs/{self.rfq['id']}/amend", {'reason': 'x'})))
        rfq = self.ok(self.api('post', f"/rfqs/{self.rfq['id']}/amend", {
            'reason': 'Customer raised the order', 'required_by': '2027-01-20',
            'lines': [{'id': self.bolt_line, 'quantity': '1500'}, {'id': self.bar_line, 'description': 'EN8, bright drawn'}]}))
        [change] = rfq['amendments']
        self.assertEqual((change['number'], change['reason']), (1, 'Customer raised the order'))
        self.assertIn("Hex bolt: quantity 1000 → 1500 NOS", change['changes'])
        self.assertIn("EN8 bar: specification changed", change['changes'])
        self.assertTrue(self.mine(rfq)['quoted_before_change'])
        for user in (self.supplier_admin.user, self.tapti_admin.user):
            self.assertTrue(Notification.objects.filter(user=user, kind='rfq_changed').exists())
        # Kaveri sees it, and revising clears the flag.
        self.as_supplier()
        received = self.ok(self.api('get', f"/sales/rfqs-received/{self.kaveri}"))
        self.assertEqual((received['quoted_before_change'], len(received['amendments'])), (True, 1))
        self.ok(self.quote('6.00', '75'))
        self.assertFalse(self.ok(self.api('get', f"/sales/rfqs-received/{self.kaveri}"))['quoted_before_change'])

    def test_only_a_sent_rfq_is_amended(self):
        draft = self.ok(self.api('post', '/rfqs', self.rfq_body()))
        self.assertIn("draft", self.refused(self.api('post', f"/rfqs/{draft['id']}/amend", {'reason': 'x', 'notes': 'y'})))
        self.assertFalse(draft['actions']['amend'])


@STORAGE
class MarketplaceChangeTests(MarketplaceRfqCase):
    def test_a_new_drawing_is_a_change_and_marketplace_openers_are_told(self):
        body = self.rfq_body(title='Turned bushes', supplier_ids=[], audience='marketplace')
        rfq = self.ok(self.api('post', '/rfqs', body))
        rfq = self.ok(self.api('post', f"/rfqs/{rfq['id']}/send"))
        self.login(self.mahanadi_admin.user)
        self.ok(self.api('post', f"/sales/find-work/{rfq['id']}/open"))
        self.login(self.admin.user)
        line_id = rfq['lines'][0]['line']['id']
        rfq = self.ok(self.client.post(f"/api/v1/rfqs/{rfq['id']}/lines/{line_id}/drawing",
                                       {'file': SimpleUploadedFile('rev-b.pdf', b'%PDF-1.4 b', 'application/pdf')}))
        self.assertEqual(rfq['amendments'][0]['changes'], ['Hex bolt: new drawing'])
        self.assertTrue(Notification.objects.filter(user=self.mahanadi_admin.user, kind='rfq_changed').exists())
        self.login(self.mahanadi_admin.user)
        detail = self.ok(self.api('get', f"/sales/find-work/{rfq['id']}"))
        self.assertEqual(detail['changes'][0]['changes'], ['Hex bolt: new drawing'])
        self.assertFalse(RfqSupplier.objects.filter(rfq_id=rfq['id']).exists())
