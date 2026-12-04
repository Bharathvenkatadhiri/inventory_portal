"""Jobs joined up with the rest of the ERP: made from or linked to a sales
order, work orders raised for them, and the profitability report."""
from decimal import Decimal

from inventory.models import Item
from plans import erp
from sales.tests import SalesTestCase

from .tests import JobTestCase


class SalesOrderJobTests(SalesTestCase):
    """Kaveri (Growth) accepts Vaigai's PO and runs it as a job."""
    supplier_plan = erp.GROWTH

    def setUp(self):
        super().setUp()
        self.po, self.order = self.accepted()  # signed in as Kaveri

    def auto_job(self):
        from .models import Job
        return self.ok(self.api('get', f"/jobs/{Job.objects.get(sales_order_id=self.order['id']).pk}"))

    def test_accepting_the_order_opens_its_job(self):
        job = self.auto_job()
        self.assertEqual((job['customer_id'], job['sales_order_number'], job['customer_po_number'], len(job['lines'])),
                         (self.company.pk, self.order['number'], self.order['customer_po_number'], 2))
        self.assertEqual(Decimal(job['value']), Decimal(self.order['taxable_value']))
        self.assertIn("already has a job", self.refused(self.api('post', '/jobs/from-sales-order', {'sales_order_id': self.order['id']})))

        # What's dispatched and invoiced on the order shows on the job.
        self.ok(self.send(self.order, ['400', '100']))
        invoice = self.ok(self.invoice(self.order, ['400', '100']))
        self.ok(self.api('post', f"/sales-invoices/{invoice['id']}/post"))
        job = self.ok(self.api('get', f"/jobs/{job['id']}"))
        rates = [Decimal(l['rate']) for l in self.order['lines']]
        expected = 400 * rates[0] + 100 * rates[1]
        self.assertEqual((Decimal(job['delivered_value']), Decimal(job['invoiced'])), (expected, expected))

    def test_link_and_unlink(self):
        first = self.auto_job()
        blank = self.ok(self.api('post', '/jobs', {'title': 'Bolts for Vaigai'}))
        path = f"/jobs/{blank['id']}/sales-order"
        self.assertIn("already has a job", self.refused(self.api('post', path, {'sales_order_id': self.order['id']})))
        self.ok(self.api('post', f"/jobs/{first['id']}/sales-order", {'sales_order_id': None}))
        linked = self.ok(self.api('post', path, {'sales_order_id': self.order['id']}))
        self.assertEqual((linked['sales_order_id'], linked['customer_id'], len(linked['lines'])), (self.order['id'], self.company.pk, 2))
        self.ok(self.api('post', path, {'sales_order_id': None}))
        made = self.ok(self.api('post', '/jobs/from-sales-order', {'sales_order_id': self.order['id']}))
        self.assertEqual((made['sales_order_number'], len(made['lines'])), (self.order['number'], 2))

    def test_only_confirmed_orders_of_ours(self):
        self.login(self.admin.user)  # Vaigai, on Growth too, has no such sales order
        self.company.erp_plan = erp.GROWTH
        self.company.save(update_fields=['erp_plan'])
        self.assertIn("one of your sales orders", self.refused(self.api('post', '/jobs/from-sales-order', {'sales_order_id': self.order['id']})))


class ProductionJobTests(JobTestCase):
    """Vaigai buys 240 kg of bar for the job and turns it into 100 shafts on a work order."""

    def setUp(self):
        super().setUp()
        self.shaft = Item.objects.create(company=self.company, code="GS-120", name="Gear shaft", kind="finished_good", unit="NOS",
                                         hsn_code="8483")
        self.bom = self.ok(self.api('post', '/boms', {'item_id': self.shaft.pk, 'name': 'Standard', 'output_quantity': '1',
                                                      'components': [{'item_id': self.bar.pk, 'quantity': '2.4'}]}))
        order = self.issued(job_id=self.job['id'], lines=[{'item_id': self.bar.pk, 'quantity': '240', 'rate': '80'}])
        self.ok(self.receive(order, ['240']))
        bill = self.ok(self.api('post', '/purchase-bills', self.bill_body(order, ['240'])))
        self.ok(self.api('post', f"/purchase-bills/{bill['id']}/submit"))

    def test_production_counts_and_the_bar_isnt_counted_twice(self):
        job = self.ok(self.api('get', f"/jobs/{self.job['id']}"))
        self.assertEqual(Decimal(job['cost']), Decimal('19200'))  # the bill, until production uses the bar
        wo = self.ok(self.api('post', '/work-orders', {'item_id': self.shaft.pk, 'quantity': '100', 'source_warehouse_id': self.store.pk,
                                                       'job_id': self.job['id']}))
        self.assertEqual(wo['job_number'], self.job['number'])
        self.ok(self.api('post', f"/work-orders/{wo['id']}/release", {'make_subassemblies': False}))
        self.ok(self.api('post', '/production/entries', {'work_order_id': wo['id'], 'quantity_produced': '100', 'quantity_rejected': '0'}))
        job = self.ok(self.api('get', f"/jobs/{self.job['id']}"))
        self.assertEqual((Decimal(job['production']['material']), Decimal(job['costs_by_kind']['production'])),
                         (Decimal('19200'), Decimal('19200')))
        [bill] = job['bills']
        self.assertEqual((Decimal(bill['amount']), Decimal(bill['into_stock'])), (Decimal('0'), Decimal('19200')))
        self.assertEqual(Decimal(job['cost']), Decimal('19200'))
        self.assertEqual([(w['number'], Decimal(w['good'])) for w in job['work_orders']], [(wo['number'], Decimal('100'))])

    def test_a_work_order_for_a_cancelled_job(self):
        self.ok(self.api('post', f"/jobs/{self.job['id']}/cancel", {'reason': 'Order withdrawn'}))
        self.assertIn("open jobs", self.refused(self.api('post', '/work-orders', {
            'item_id': self.shaft.pk, 'quantity': '1', 'source_warehouse_id': self.store.pk, 'job_id': self.job['id']})))


class ReportTests(JobTestCase):
    def test_by_customer_and_month_and_csv(self):
        self.ok(self.cost(amount='50000'))
        other = self.ok(self.api('post', '/jobs', {'title': '=HYPERLINK("x") spares', 'lines': [
            {'description': 'Bush', 'quantity': '10', 'unit_price': '100'}]}))
        cancelled = self.ok(self.api('post', '/jobs', {'title': 'Withdrawn', 'lines': [{'description': 'X', 'quantity': '1', 'unit_price': '5'}]}))
        self.ok(self.api('post', f"/jobs/{cancelled['id']}/cancel", {'reason': 'Withdrawn'}))
        r = self.ok(self.api('get', '/jobs/report'))
        self.assertEqual(sorted(j['number'] for j in r['jobs']), sorted([self.job['number'], other['number']]))
        groups = {g['label']: (g['jobs'], Decimal(g['value']), Decimal(g['cost'])) for g in r['by_customer']}
        self.assertEqual(groups, {'Tejas': (1, Decimal('85000'), Decimal('50000')), 'No customer set': (1, Decimal('1000'), Decimal('0'))})
        self.assertEqual((r['total']['jobs'], Decimal(r['total']['margin'])), (2, Decimal('36000')))
        self.assertEqual(len(r['by_month']), 1)
        csv = self.api('get', '/jobs/report.csv')
        self.assertEqual(csv.status_code, 200)
        text = csv.content.decode()
        self.assertIn("Cost: production", text.splitlines()[0])
        self.assertIn("'=HYPERLINK", text)
        self.assertEqual(self.api('get', '/jobs/report?start=2030-01-01&end=2029-01-01').status_code, 400)
