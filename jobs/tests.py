"""Job costing through /api/v1: a customer order as a job, its costs (by
hand and from bills against its purchase orders) and margin."""
from decimal import Decimal

from django.utils import timezone

from accounts.models import Company
from organizations.models import BusinessRelationship
from organizations.tests import add_member
from plans import erp
from purchase.tests import PurchaseTestCase

from .models import Job

TODAY = timezone.localdate()


class JobTestCase(PurchaseTestCase):
    """Vaigai (Growth) machines 100 shafts at ₹850 for Tejas; Kaveri does the turning."""
    plan = erp.GROWTH

    def setUp(self):
        super().setUp()
        self.customer = Company.objects.create(name='Tejas', legal_name='Tejas Pvt Ltd', gstin='36AAHCT9753L1Z4')
        BusinessRelationship.objects.create(buyer=self.customer, supplier=self.company, initiated_by=self.company, status='active')
        self.job = self.ok(self.api('post', '/jobs', {
            'title': 'Gear shafts for Tejas', 'customer_id': self.customer.pk, 'customer_po_number': 'TE/PO/88',
            'lines': [{'description': 'Gear shaft GS-120', 'quantity': '100', 'unit_price': '850', 'material_kg': '240'}]}))

    def cost(self, **body):
        return self.api('post', f"/jobs/{self.job['id']}/costs", {'kind': 'vendor', 'amount': '20000', **body})


class JobCostTests(JobTestCase):
    def test_value_costs_and_margin(self):
        self.assertEqual((self.job['number'][:4], Decimal(self.job['value'])), ('JOB-', Decimal('85000')))
        self.ok(self.cost(vendor_id=self.supplier.pk, reference='KC-INV-9', gst_amount='3600', production_hours='40'))
        self.ok(self.cost(kind='material', amount='19200', description='EN8 bar 240 kg'))
        job = self.ok(self.cost(kind='labour', amount='6000', description='Inspection and packing'))
        self.assertEqual((Decimal(job['cost']), Decimal(job['margin']), Decimal(job['margin_percent'])),
                         (Decimal('45200'), Decimal('39800'), Decimal('46.82')))
        self.assertEqual((Decimal(job['costs_by_kind']['vendor']), Decimal(job['production_hours'])), (Decimal('20000'), Decimal('40')))
        self.assertIn("one of your suppliers", self.refused(self.cost(vendor_id=self.customer.pk)))
        self.assertIn("kind of cost", self.refused(self.cost(kind='x')))

    def test_bills_against_the_jobs_purchase_orders_count(self):
        order = self.issued(job_id=self.job['id'], lines=[{'item_id': self.bar.pk, 'quantity': '240', 'rate': '80'}])
        self.ok(self.receive(order, ['240']))
        bill = self.ok(self.api('post', '/purchase-bills', self.bill_body(order, ['240'])))
        self.ok(self.api('post', f"/purchase-bills/{bill['id']}/submit"))
        job = self.ok(self.api('get', f"/jobs/{self.job['id']}"))
        self.assertEqual([(b['purchase_order'], Decimal(b['amount'])) for b in job['bills']], [(order['number'], Decimal('19200'))])
        self.assertEqual(Decimal(job['cost']), Decimal('19200'))

    def test_access_and_plan(self):
        operator = add_member(self.company, 'op@vaigai.example', 'machine_operator')
        self.login(operator.user)
        self.assertEqual(self.api('get', '/jobs').status_code, 403)
        self.login(self.admin.user)
        self.company.erp_plan = erp.STARTER
        self.company.save(update_fields=['erp_plan'])
        self.assertEqual(self.api('get', '/jobs').status_code, 403)
        self.assertTrue(Job.objects.exists())
