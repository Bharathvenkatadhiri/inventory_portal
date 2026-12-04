"""Regression tests for the code reviews of 30 Nov 2026 (approvals on
accepted POs, the GST split, audit, job costing, the RFQ marketplace link)
and for per-part prices on marketplace quotes."""
from decimal import Decimal
from types import SimpleNamespace

from django.test import TestCase
from django.utils import timezone

from audit.models import AuditEvent
from gstreturns.services import _line_split
from inventory.models import Item
from jobs.models import Job
from jobs.tests import JobTestCase
from organizations.models import BusinessRelationship
from organizations.tests import add_member, make_organization
from plans import erp
from sales.tests import SalesTestCase

TODAY = timezone.localdate()


class RejectedAcceptedPoTests(SalesTestCase):
    supplier_plan = erp.PRO

    def test_rejecting_an_order_from_a_customer_po_declines_the_po(self):
        approver = add_member(self.supplier, 'sm@kaveri.example', 'sales_manager')
        po = self.issued()
        self.as_supplier()
        roles = {r.key: r.pk for r in self.supplier.roles.all()}
        self.ok(self.api('post', '/approval-rules', {'document_type': 'so', 'name': 'All', 'min_amount': '0',
                                                     'levels': [{'role_id': roles['sales_manager']}]}))
        order_id = self.ok(self.accept(po))['sales_order_id']
        self.login(approver.user)
        order = self.ok(self.api('post', f"/sales-orders/{order_id}/reject", {'reason': 'Price too low'}))
        self.assertEqual(order['status'], 'cancelled')
        self.login(self.admin.user)
        mine = self.ok(self.api('get', f"/purchase-orders/{po['id']}"))
        self.assertEqual(mine['supplier_response'], 'declined')
        self.assertIn("Price too low", mine['decline_reason'])


class GstSplitTests(TestCase):
    def test_the_remainder_never_lands_on_a_nil_rated_line(self):
        lines = [SimpleNamespace(pk=n, tax_amount=Decimal(t), invoice_id=9) for n, t in ((1, '0.05'), (2, '0.05'), (3, '0'))]
        doc = SimpleNamespace(is_interstate=False, cgst=Decimal('0.05'), sgst=Decimal('0.05'), lines=SimpleNamespace(all=lambda: lines))
        for line in lines:
            line.invoice = doc
        splits = {l.pk: _line_split(l, False) for l in lines}
        self.assertEqual(splits[3], (Decimal('0'), Decimal('0'), Decimal('0')))
        self.assertTrue(all(s[1] >= 0 and s[2] >= 0 for s in splits.values()))
        self.assertEqual(sum(s[1] for s in splits.values()), Decimal('0.05'))


class AuditOutsideRequestsTests(JobTestCase):
    def test_a_partnership_made_by_an_import_is_logged_to_the_company_that_made_it(self):
        from organizations import partners
        before = AuditEvent.objects.filter(object_type='organizations.businessrelationship').count()
        other, _ = make_organization("Narmada", "24NNNNN0000N1Z5", "admin@narmada.example")
        relationship, _sent = partners.connect(self.company, self.admin.user, partners.SUPPLIER, gstin=other.gstin)
        events = AuditEvent.objects.filter(object_type='organizations.businessrelationship', object_id=str(relationship.pk))
        self.assertGreater(AuditEvent.objects.filter(object_type='organizations.businessrelationship').count(), before)
        self.assertEqual({e.company_id for e in events}, {self.company.pk})


class JobFixTests(JobTestCase):
    def test_editing_a_job_keeps_its_lines_and_the_costs_on_them(self):
        line = self.job['lines'][0]
        cost = self.ok(self.cost(line_id=line['id']))['costs'][0]
        self.assertEqual(cost['line_id'], line['id'])
        job = self.ok(self.api('put', f"/jobs/{self.job['id']}", {
            'title': 'Gear shafts, revised', 'customer_id': self.customer.pk,
            'lines': [{**{k: line[k] for k in ('id', 'item_id', 'description', 'quantity', 'unit_price')}, 'quantity': '120'},
                      {'description': 'Spacer', 'quantity': '10', 'unit_price': '40'}]}))
        self.assertEqual(job['lines'][0]['id'], line['id'])
        self.assertEqual(job['costs'][0]['line_id'], line['id'])
        self.assertEqual(Decimal(job['value']), Decimal('102400'))
        self.assertIn("isn't on this job", self.refused(self.api('put', f"/jobs/{self.job['id']}", {
            'title': 'x', 'lines': [{'id': 999999, 'description': 'y'}]})))

    def test_a_cancelled_job_is_fixed(self):
        cost = self.ok(self.cost())['costs'][0]
        self.ok(self.api('post', f"/jobs/{self.job['id']}/cancel", {'reason': 'Withdrawn'}))
        self.assertIn("cancelled", self.refused(self.api('delete', f"/jobs/{self.job['id']}/costs/{cost['id']}")))
        self.assertIn("cancelled", self.refused(self.api('post', f"/jobs/{self.job['id']}/cancel", {'reason': 'Again'})))

    def test_only_active_partners(self):
        BusinessRelationship.objects.filter(buyer=self.customer, supplier=self.company).update(status='blocked')
        self.assertIn("one of your customers", self.refused(self.api('post', '/jobs', {'title': 'x', 'customer_id': self.customer.pk})))

    def test_list_and_report_figures_match_the_sheet(self):
        self.ok(self.cost(amount='12000'))
        [row] = self.ok(self.api('get', '/jobs'))
        self.assertEqual((Decimal(row['cost']), row['sales_order_id']), (Decimal('12000'), None))
        report = self.ok(self.api('get', '/jobs/report'))
        self.assertEqual((report['truncated'], Decimal(report['total']['cost'])), (False, Decimal('12000')))


class WorkOrderJobTests(JobTestCase):
    def setUp(self):
        super().setUp()
        self.shaft = Item.objects.create(company=self.company, code="GS-120", name="Gear shaft", kind="finished_good", unit="NOS",
                                         hsn_code="8483")
        self.ok(self.api('post', '/boms', {'item_id': self.shaft.pk, 'name': 'Standard', 'output_quantity': '1',
                                           'components': [{'item_id': self.bar.pk, 'quantity': '2.4'}]}))
        order = self.issued(job_id=self.job['id'], lines=[{'item_id': self.bar.pk, 'quantity': '240', 'rate': '80'}])
        self.ok(self.receive(order, ['240']))
        bill = self.ok(self.api('post', '/purchase-bills', self.bill_body(order, ['240'])))
        self.ok(self.api('post', f"/purchase-bills/{bill['id']}/submit"))

    def body(self, **extra):
        return {'item_id': self.shaft.pk, 'quantity': '100', 'source_warehouse_id': self.store.pk, **extra}

    def test_the_bill_gives_way_only_to_what_production_used(self):
        wo = self.ok(self.api('post', '/work-orders', self.body(job_id=self.job['id'])))
        self.ok(self.api('post', f"/work-orders/{wo['id']}/release", {'make_subassemblies': False}))
        self.ok(self.api('post', '/production/entries', {'work_order_id': wo['id'], 'quantity_produced': '50', 'quantity_rejected': '0'}))
        job = self.ok(self.api('get', f"/jobs/{self.job['id']}"))
        [bill] = job['bills']
        # 120 kg used (₹9,600 in production); the other 120 kg still counts from the bill.
        self.assertEqual((Decimal(bill['into_stock']), Decimal(bill['amount'])), (Decimal('9600'), Decimal('9600')))
        self.assertEqual(Decimal(job['cost']), Decimal('19200'))

    def test_updating_without_job_id_keeps_the_job_and_rules(self):
        wo = self.ok(self.api('post', '/work-orders', self.body(job_id=self.job['id'])))
        wo = self.ok(self.api('put', f"/work-orders/{wo['id']}", self.body(quantity='90')))
        self.assertEqual(wo['job_id'], self.job['id'])
        Job.objects.filter(pk=self.job['id']).update(status='completed')
        other = self.ok(self.api('post', '/jobs', {'title': 'Other'}))
        Job.objects.filter(pk=other['id']).update(status='completed')
        self.assertIn("open jobs", self.refused(self.api('post', '/work-orders', self.body(job_id=other['id']))))

    def test_charging_a_work_order_to_a_job_needs_job_costing_rights(self):
        operator = add_member(self.company, 'wo@vaigai.example', 'production_planner')
        operator.role.permissions.remove(operator.role.permissions.get(code='job.manage'))
        self.login(operator.user)
        self.assertIn("doesn't allow", self.refused(self.api('post', '/work-orders', self.body(job_id=self.job['id']))))
