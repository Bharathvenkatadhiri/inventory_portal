"""Phase 4a: tooling and a quote file on quotes, quote templates, match details
and recommendations for plans with matching."""
from decimal import Decimal

from django.core.files.uploadedfile import SimpleUploadedFile

from messaging.models import Notification
from plans import erp
from purchase.models import PurchaseOrder

from .test_find_work import STORAGE, MarketplaceRfqCase, profile
from .tests import RfqTestCase


@STORAGE
class ToolingAndFileTests(RfqTestCase):
    def setUp(self):
        super().setUp()
        self.rfq = self.ok(self.api('post', f"/rfqs/{self.rfq['id']}/send"))
        self.bolt_line, self.bar_line = self.lines()
        self.kaveri = self.invite(self.supplier)
        self.as_supplier()

    def test_tooling_and_the_quote_file_reach_the_buyer_and_the_po(self):
        self.assertIn("can't be negative", self.refused(self.api('post', f"/sales/rfqs-received/{self.kaveri}/quote", {
            'tooling_cost': '-1', 'lines': [{'rfq_line_id': self.bolt_line, 'rate': '6'}]})))
        received = self.ok(self.api('post', f"/sales/rfqs-received/{self.kaveri}/quote", {
            'tooling_cost': '18000', 'lines': [{'rfq_line_id': self.bolt_line, 'rate': '6'}, {'rfq_line_id': self.bar_line, 'rate': '75'}]}))
        self.assertEqual(Decimal(received['tooling_cost']), Decimal('18000'))
        received = self.ok(self.client.post(f"/api/v1/sales/rfqs-received/{self.kaveri}/quote-file",
                                            {'file': SimpleUploadedFile('KC-Q-88.pdf', b'%PDF-1.4 our quote', 'application/pdf')}))
        self.assertTrue(received['quote_file_url'])
        self.refused(self.client.post(f"/api/v1/sales/rfqs-received/{self.kaveri}/quote-file", {'file': SimpleUploadedFile('a.exe', b'MZ')}))

        self.login(self.admin.user)
        rfq = self.ok(self.api('get', f"/rfqs/{self.rfq['id']}"))
        mine = next(s for s in rfq['suppliers'] if s['id'] == self.kaveri)
        self.assertEqual(Decimal(mine['tooling_cost']), Decimal('18000'))
        download = self.client.get(mine['quote_file_url'])
        self.assertEqual(b''.join(download.streaming_content), b'%PDF-1.4 our quote')
        result = self.ok(self.api('post', f"/rfqs/{self.rfq['id']}/award", {'invite_id': self.kaveri}))
        order = PurchaseOrder.objects.get(pk=result['purchase_order_ids'][0])
        self.assertIn("One-time tooling quoted: ₹18,000.00", order.notes)

    def test_another_supplier_cant_attach_or_download(self):
        self.login(self.tapti_admin.user)
        self.assertEqual(self.client.post(f"/api/v1/sales/rfqs-received/{self.kaveri}/quote-file",
                                          {'file': SimpleUploadedFile('q.pdf', b'%PDF', 'application/pdf')}).status_code, 404)


class QuoteTemplateTests(RfqTestCase):
    def test_templates_need_starter_and_are_per_company(self):
        self.as_supplier()
        listing = self.ok(self.api('get', '/sales/quote-templates'))
        self.assertTrue(listing['allowed'])
        made = self.ok(self.api('post', '/sales/quote-templates', {
            'name': 'Standard castings', 'delivery_days': 21, 'payment_terms_days': 30, 'validity_days': 30,
            'tooling_cost': '15000', 'remarks': 'Ex-works Chakan; radiography by NABL lab'}))
        self.assertIn("already a template", self.refused(self.api('post', '/sales/quote-templates', {'name': 'standard castings'})))
        self.ok(self.api('put', f"/sales/quote-templates/{made['id']}", {'name': 'Standard castings', 'delivery_days': 28}))
        self.assertEqual(self.ok(self.api('get', '/sales/quote-templates'))['templates'][0]['delivery_days'], 28)
        # Another company can't see or change it.
        self.login(self.tapti_admin.user)
        self.assertEqual(self.ok(self.api('get', '/sales/quote-templates'))['templates'], [])
        self.assertEqual(self.api('delete', f"/sales/quote-templates/{made['id']}").status_code, 404)
        # Free has no templates.
        self.tapti.erp_plan = erp.FREE
        self.tapti.save(update_fields=['erp_plan'])
        listing = self.ok(self.api('get', '/sales/quote-templates'))
        self.assertEqual((listing['allowed'], listing['needs_plan']), (False, 'Starter'))
        self.assertIn("Starter plan", self.refused(self.api('post', '/sales/quote-templates', {'name': 'x'})))


class MatchingTests(MarketplaceRfqCase):
    def test_match_details_and_recommendations_need_matching_on_the_plan(self):
        body = self.rfq_body(title='Turned bushes', supplier_ids=[], audience='marketplace')
        body['lines'][0].update(technology='cnc_turning', material='aluminium')
        rfq = self.ok(self.api('post', '/rfqs', body))
        self.ok(self.api('post', f"/rfqs/{rfq['id']}/send"))
        # Mahanadi (Growth, turning) is told; Godavari (Starter) isn't, whatever it makes.
        told = Notification.objects.filter(kind='rfq_matched')
        self.assertEqual([n.company_id for n in told], [self.mahanadi.pk])
        self.assertEqual(told.get().title, "A 50% match: Turned bushes")

        self.login(self.mahanadi_admin.user)
        found = self.ok(self.api('get', '/sales/find-work'))
        self.assertTrue(found['matching'])
        detail = self.ok(self.api('post', f"/sales/find-work/{rfq['id']}/open"))
        line = detail['detail_lines'][0]
        self.assertEqual((line['process_match'], line['material_match']), (True, False))
        self.login(self.godavari_admin.user)
        found = self.ok(self.api('get', '/sales/find-work'))
        self.assertEqual((found['matching'], found['matching_plan']), (False, 'Growth'))
        detail = self.ok(self.api('post', f"/sales/find-work/{rfq['id']}/open"))
        self.assertEqual(detail['detail_lines'][0]['process_match'], None)

    def test_suppliers_already_asked_arent_alerted(self):
        from organizations.models import BusinessRelationship
        BusinessRelationship.objects.create(buyer=self.company, supplier=self.mahanadi, initiated_by=self.company,
                                            status='active')
        body = self.rfq_body(title='Turned bushes', supplier_ids=[self.mahanadi.pk], audience='both')
        body['lines'][0].update(technology='cnc_turning')
        rfq = self.ok(self.api('post', '/rfqs', body))
        self.ok(self.api('post', f"/rfqs/{rfq['id']}/send"))
        self.assertFalse(Notification.objects.filter(kind='rfq_matched').exists())
        self.assertTrue(Notification.objects.filter(kind='rfq_received', company=self.mahanadi).exists())

    def test_an_rfq_naming_nothing_recommends_nobody(self):
        profile(self.company, ['cnc_turning'])
        rfq = self.ok(self.api('post', '/rfqs', self.rfq_body(title='Plain', supplier_ids=[], audience='marketplace')))
        self.ok(self.api('post', f"/rfqs/{rfq['id']}/send"))
        self.assertFalse(Notification.objects.filter(kind='rfq_matched').exists())
