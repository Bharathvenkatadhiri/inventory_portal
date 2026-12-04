"""Sent via / to on outgoing documents (phase 4): purchase orders, sales
invoices and job work challans. Recorded only: nothing is emailed. A
document the other company sees on MakeSetu is marked MakeSetu by itself."""
from datetime import timedelta
from decimal import Decimal

from django.utils import timezone

from accounts.models import Company
from inventory.models import StockEntry
from organizations import naming
from organizations.models import BusinessRelationship

from .tests import SalesTestCase


class SentViaTestCase(SalesTestCase):
    def channel(self, company, name):
        return naming.channels(company).get(name=name).pk


class PurchaseOrderSentTests(SentViaTestCase):
    def test_issued_to_a_supplier_on_makesetu_goes_via_makesetu(self):
        po = self.issued()
        self.assertEqual((po['sent_via'], po['sent_to']), ('MakeSetu', 'Kaveri'))

    def test_recording_an_email_and_filtering(self):
        draft = self.draft()
        path = f"/purchase-orders/{draft['id']}/sent"
        email = self.channel(self.company, 'Email')
        self.assertIn("once the order is issued", self.refused(self.api('put', path, {'sent_via_id': email, 'sent_to': 'a@b.example'})))
        self.ok(self.api('post', f"/purchase-orders/{draft['id']}/submit"))
        self.assertIn("email address", self.refused(self.api('put', path, {'sent_via_id': email, 'sent_to': 'not an email'})))
        po = self.ok(self.api('put', path, {'sent_via_id': email, 'sent_to': 'sales@kaveri.example'}))
        self.assertEqual((po['sent_via'], po['sent_to']), ('Email', 'sales@kaveri.example'))
        self.assertIsNotNone(po['sent_at'])
        by_email = self.ok(self.api('get', f"/purchase-orders?sent_via_id={email}"))
        self.assertEqual([o['id'] for o in by_email], [po['id']])
        # Cleared: not recorded.
        self.assertEqual(self.ok(self.api('put', path, {}))['sent_via'], '')

    def test_makesetu_only_for_companies_on_makesetu(self):
        offline = Company.objects.create(name='Sundar Tools', legal_name='Sundar Tools', gstin='33AAACS1234B1Z5')
        self.connect(offline)
        po = self.issued(supplier=offline)
        self.assertEqual(po['sent_via'], '')  # they can't see it on MakeSetu
        path = f"/purchase-orders/{po['id']}/sent"
        self.assertIn("isn't on MakeSetu", self.refused(self.api('put', path, {'sent_via_id': self.channel(self.company, 'MakeSetu')})))
        phone = self.channel(self.company, 'Phone')
        self.assertIn("phone number", self.refused(self.api('put', path, {'sent_via_id': phone})))
        self.assertEqual(self.ok(self.api('put', path, {'sent_via_id': phone, 'sent_to': '98400 12345'}))['sent_to'], '98400 12345')


class InvoiceSentTests(SentViaTestCase):
    def test_an_invoice_on_a_makesetu_order_goes_via_makesetu(self):
        _po, order = self.accepted()
        self.ok(self.send(order, ['100', '10']))
        invoice = self.ok(self.invoice(order, ['100', '10']))
        self.assertEqual(invoice['sent_via'], '')  # a draft isn't sent
        posted = self.ok(self.api('post', f"/sales-invoices/{invoice['id']}/post"))
        self.assertEqual((posted['sent_via'], posted['sent_to']), ('MakeSetu', 'Vaigai'))

    def test_an_invoice_sent_with_the_goods(self):
        self.as_supplier()
        body = {'customer_id': self.company.pk, 'dispatch_from_id': self.fs.pk, 'lines': [{'item_id': self.s_bolt.pk, 'quantity': '10', 'rate': '10'}]}
        order = self.ok(self.api('post', '/sales-orders', body))
        order = self.ok(self.api('post', f"/sales-orders/{order['id']}/submit"))
        self.ok(self.send(order, ['10']))
        invoice = self.ok(self.invoice(order, ['10']))
        path = f"/sales-invoices/{invoice['id']}/sent"
        goods = self.channel(self.supplier, 'With the goods')
        self.assertIn("once the invoice is posted", self.refused(self.api('put', path, {'sent_via_id': goods})))
        posted = self.ok(self.api('post', f"/sales-invoices/{invoice['id']}/post"))
        self.assertEqual(posted['sent_via'], '')  # entered by hand: the customer doesn't see it on MakeSetu
        out = self.ok(self.api('put', path, {'sent_via_id': goods, 'sent_to': 'With challan DC-14'}))
        self.assertEqual((out['sent_via'], out['sent_to']), ('With the goods', 'With challan DC-14'))
        self.assertEqual(len(self.ok(self.api('get', f"/sales-invoices?sent_via_id={goods}"))), 1)

    def test_incoming_only_sources_cant_be_used(self):
        _po, order = self.accepted()  # signed in as the supplier
        inbound = self.ok(self.api('post', '/settings/channels', {'name': 'Walk-in', 'asks_for': 'note', 'direction': 'in'}))
        self.ok(self.send(order, ['100', '10']))
        invoice = self.ok(self.invoice(order, ['100', '10']))
        self.ok(self.api('post', f"/sales-invoices/{invoice['id']}/post"))
        self.assertIn("one of your sources", self.refused(self.api('put', f"/sales-invoices/{invoice['id']}/sent", {'sent_via_id': inbound['id']})))


class ChallanSentTests(SentViaTestCase):
    def test_a_challan_emailed_to_the_job_worker(self):
        from plans import erp
        self.company.erp_plan = erp.GROWTH
        self.company.save(update_fields=['erp_plan'])
        StockEntry.objects.create(company=self.company, item=self.bar, warehouse=self.store, kind='opening', quantity=100,
                                  rate=Decimal('80'), entry_date=timezone.localdate() - timedelta(days=1))
        challan = self.ok(self.api('post', '/job-work', {'job_worker_id': self.supplier.pk, 'process': 'Zinc plating',
                                                         'from_warehouse_id': self.store.pk, 'lines': [{'item_id': self.bar.pk, 'quantity': '40'}]}))
        self.assertEqual(challan['sent_via'], '')
        out = self.ok(self.api('put', f"/job-work/{challan['id']}/sent",
                               {'sent_via_id': self.channel(self.company, 'Email'), 'sent_to': 'stores@kaveri.example'}))
        self.assertEqual((out['sent_via'], out['sent_to']), ('Email', 'stores@kaveri.example'))
        self.assertTrue(BusinessRelationship.objects.filter(buyer=self.company, supplier=self.supplier).exists())
