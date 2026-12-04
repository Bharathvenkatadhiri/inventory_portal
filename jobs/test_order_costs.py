"""Order costs (phase 3): vendor invoice transactions with operations,
asset utilization, delivery challans and For part on purchase order lines,
all on the customer order's job. They are job costs only: payables, TDS
and MSME still come from Purchase → Bills."""
from datetime import timedelta
from decimal import Decimal

from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone

from inventory.models import Item, StockEntry
from organizations import naming
from purchase.models import PurchaseBill

from .models import JobCost
from .tests import JobTestCase


class OrderCostTestCase(JobTestCase):
    def setUp(self):
        super().setUp()
        self.turning = self.ok(self.api('post', '/processes', {'name': 'CNC turning', 'rate_per_hour': '450'}))
        self.grinding = self.ok(self.api('post', '/processes', {'name': 'Grinding'}))
        self.part = self.job['lines'][0]['id']


class ProcessTests(OrderCostTestCase):
    def test_processes_are_named_once_and_can_be_switched_off(self):
        self.assertIn("already", self.refused(self.api('post', '/processes', {'name': 'cnc turning'})))
        self.ok(self.api('put', f"/processes/{self.grinding['id']}", {'name': 'Grinding', 'is_active': False}))
        active = [p['name'] for p in self.ok(self.api('get', '/processes?active=true'))]
        self.assertEqual(active, ['CNC turning'])


class VendorInvoiceTests(OrderCostTestCase):
    def test_a_vendor_invoice_with_operations_and_how_it_came_in(self):
        email = naming.channels(self.company).get(name='Email')
        job = self.ok(self.cost(vendor_id=self.supplier.pk, reference='KC-INV-12', line_id=self.part, gst_amount='3600',
                                received_via_id=email.pk, received_from='accounts@kaveri.example',
                                operations=[{'process_id': self.turning['id'], 'quantity': '100', 'production_hours': '30',
                                             'non_production_hours': '4'},
                                            {'process_id': self.grinding['id'], 'quantity': '100', 'production_hours': '10'}]))
        cost = job['costs'][0]
        self.assertEqual((cost['received_via'], cost['received_from'], cost['line_id']), ('Email', 'accounts@kaveri.example', self.part))
        self.assertEqual([o['process'] for o in cost['operations']], ['CNC turning', 'Grinding'])
        # The invoice's hours are its operations' totals.
        self.assertEqual((Decimal(cost['production_hours']), Decimal(cost['non_production_hours'])), (Decimal('40'), Decimal('4')))
        self.assertEqual(Decimal(job['cost']), Decimal('20000'))

        # Edited without operations: they're kept; with an empty list: removed.
        path = f"/jobs/{self.job['id']}/costs/{cost['id']}"
        body = {'kind': 'vendor', 'amount': '21000', 'vendor_id': self.supplier.pk}
        self.assertEqual(len(self.ok(self.api('put', path, body))['costs'][0]['operations']), 2)
        self.assertEqual(self.ok(self.api('put', path, {**body, 'operations': []}))['costs'][0]['operations'], [])
        self.assertIn("one of your processes", self.refused(self.api('put', path, {**body, 'operations': [{'process_id': 99999}]})))
        # An update that leaves out how it came in keeps it.
        self.assertEqual(self.ok(self.api('put', path, body))['costs'][0]['received_via'], 'Email')

    def test_the_invoice_file(self):
        job = self.ok(self.cost(vendor_id=self.supplier.pk))
        path = f"/api/v1/jobs/{self.job['id']}/costs/{job['costs'][0]['id']}/document"
        out = self.ok(self.client.post(path, {'file': SimpleUploadedFile('KC-INV-12.pdf', b'%PDF-1.4 inv', 'application/pdf')}))
        self.assertEqual((out['costs'][0]['document_name'], out['costs'][0]['document_url']), ('KC-INV-12.pdf', path))
        self.assertEqual(b''.join(self.client.get(path).streaming_content), b'%PDF-1.4 inv')
        self.refused(self.client.post(path, {'file': SimpleUploadedFile('x.exe', b'MZ')}))
        self.assertEqual(self.ok(self.client.delete(path))['costs'][0]['document_name'], '')

    def test_job_costs_only_no_payable(self):
        self.ok(self.cost(vendor_id=self.supplier.pk, reference='KC-INV-12'))
        self.assertFalse(PurchaseBill.objects.filter(company=self.company).exists())


class AssetUtilizationTests(OrderCostTestCase):
    def test_a_fixture_used_on_the_order(self):
        fixture = self.ok(self.api('post', '/items', {'code': 'FX-01', 'name': 'Turning fixture', 'kind': 'asset', 'unit': 'NOS',
                                                      'hsn_code': '8466', 'gst_rate': '18'}))
        self.assertEqual(fixture['tracking'], 'none')
        self.assertFalse(Item.objects.get(pk=fixture['id']).tracks_stock)  # assets aren't stock
        job = self.ok(self.cost(kind='asset', amount='3000', item_id=fixture['id'], returnable=True))
        cost = job['costs'][0]
        self.assertEqual((cost['item'], cost['returnable'], cost['description']), ('FX-01 · Turning fixture', True, 'Turning fixture'))
        self.assertEqual(Decimal(job['costs_by_kind']['asset']), Decimal('3000'))
        self.assertEqual(JobCost.objects.get(pk=cost['id']).item_id, fixture['id'])


class ChallanTests(OrderCostTestCase):
    def test_a_job_work_challan_for_the_order(self):
        StockEntry.objects.create(company=self.company, item=self.bar, warehouse=self.store, kind='opening', quantity=100,
                                  rate=Decimal('80'), entry_date=timezone.localdate() - timedelta(days=1))
        challan = self.ok(self.api('post', '/job-work', {
            'job_worker_id': self.supplier.pk, 'process': 'Zinc plating', 'from_warehouse_id': self.store.pk, 'job_id': self.job['id'],
            'lines': [{'item_id': self.bar.pk, 'quantity': '40'}]}))
        self.assertEqual(challan['job_number'], self.job['number'])
        job = self.ok(self.api('get', f"/jobs/{self.job['id']}"))
        self.assertEqual([(c['number'], c['process'], Decimal(c['value'])) for c in job['challans']],
                         [(challan['number'], 'Zinc plating', Decimal('3200'))])
        self.assertIn("open jobs", self.refused(self.api('post', '/job-work', {
            'job_worker_id': self.supplier.pk, 'process': 'Plating', 'from_warehouse_id': self.store.pk, 'job_id': 99999,
            'lines': [{'item_id': self.bar.pk, 'quantity': '1'}]})))


class ForPartTests(OrderCostTestCase):
    def test_purchase_order_lines_name_the_part_they_are_for(self):
        order = self.draft(job_id=self.job['id'], lines=[{'item_id': self.bar.pk, 'quantity': '240', 'rate': '80', 'job_line_id': self.part}])
        self.assertEqual((order['lines'][0]['job_line_id'], order['lines'][0]['job_line']), (self.part, 'Gear shaft GS-120'))
        self.assertIn("after choosing the job", self.refused(self.api('post', '/purchase-orders', self.order_body(
            lines=[{'item_id': self.bar.pk, 'quantity': '1', 'rate': '80', 'job_line_id': self.part}]))))
        # The supplier doesn't see the buyer's costing.
        issued = self.ok(self.api('post', f"/purchase-orders/{order['id']}/submit"))
        self.login(self.supplier_admin.user)
        seen = next(o for o in self.ok(self.api('get', '/sales/orders-received')) if o['id'] == issued['id'])
        self.assertEqual((seen['lines'][0]['job_line_id'], seen['lines'][0]['job_line']), (None, ''))
